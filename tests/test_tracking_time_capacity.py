# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking time capacity contracts through the real store."""
from tracking_fixtures import (
    TrackingFixture
)
from fakes import FIX, FIX_E8
import json
import os
import re
import copy
from unittest import mock
import support
from support import state
import tracking
import tracking_reference
import cfg

class TestTrackingTimeCapacity(TrackingFixture):
    def test_capacity_levels_and_automatic_limit_pause(self):
        with support.patch_module_global("tracking", "MAX_FEATURES", 2):
            self.tracker.create_project("Capacity")
            self.tracker.start_line("Line", 1, fix=FIX)
            self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000), source="automatic")
            capacity = self.tracker.capacity()
            self.assertEqual({key: capacity[key] for key in (
                "used", "limit", "remaining", "percent", "level")}, {
                "used": 2, "limit": 2, "remaining": 0,
                "percent": 100, "level": "full"})
            self.assertIn("required_flash_reserve_bytes", capacity)
            self.assertIn("estimated_temporary_bytes", capacity)
            with self.assertRaisesRegex(ValueError, "point limit"):
                self.tracker.add_vertex(dict(FIX, lon=8.00004, lon_e8=800004000),
                                        source="automatic")
            active = self.tracker.live_status()["active_line"]
            self.assertEqual(active["state"], "paused")
            self.assertEqual(active["pause_reason"], "capacity_limit")
            with self.assertRaisesRegex(ValueError, "Archive or delete"):
                self.tracker.set_line_state("resume")
            self.tracker.undo_last()
            self.tracker.set_line_state("resume")
            self.assertEqual(self.tracker.live_status()["active_line"]["state"],
                             "recording")

    def test_absolute_capacity_warning_boundaries_for_target_limit(self):
        expected = ((7999, "ok"), (8000, "notice"), (8999, "notice"),
                    (9000, "warning"), (9799, "warning"), (9800, "critical"),
                    (9999, "critical"), (10000, "full"))
        with support.patch_module_global("tracking", "MAX_FEATURES", 10000), \
                mock.patch.object(self.tracker, "feature_count") as count:
            for used, level in expected:
                count.return_value = used
                self.assertEqual(self.tracker.capacity()["level"], level)

    def test_flash_reserve_pauses_automatic_line_without_appending_point(self):
        self.tracker.create_project("Reserve")
        self.tracker.start_line("Line", 1, fix=FIX)
        low = {"free_flash_bytes": 100, "required_flash_reserve_bytes": 100,
               "estimated_temporary_bytes": 1, "writable": False}
        with mock.patch.object(self.tracker, "storage_capacity", return_value=low):
            with self.assertRaisesRegex(tracking.StorageReserveError, "Flash reserve"):
                self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000), "automatic")
        self.assertTrue(issubclass(tracking.StorageReserveError, ValueError))
        self.assertEqual(self.tracker.feature_count(), 1)
        self.assertEqual(self.tracker.live_status()["active_line"]["pause_reason"],
                         "storage_reserve")

    def test_flash_reserve_math_uses_available_blocks_and_temporary_space(self):
        self.storage_patch.stop()
        try:
            # 100 blocks total, 25 available: a six-block temporary write
            # would leave 19%, below the required 20% reserve.
            with mock.patch.object(tracking.os, "statvfs",
                                   return_value=(4096, 4096, 100, 30, 25,
                                                 0, 0, 0, 0, 255)):
                capacity = self.tracker.storage_capacity(6 * 4096)
            self.assertEqual(capacity["free_flash_bytes"], 25 * 4096)
            self.assertEqual(capacity["required_flash_reserve_bytes"], 20 * 4096)
            self.assertFalse(capacity["writable"])
        finally:
            self.storage_patch.start()

    def test_profile_separates_total_time_from_worst_single_operation(self):
        with mock.patch.object(self.tracker, "_ticks_us", side_effect=(110, 350)):
            self.tracker._profile_add("test_phase", 100)
            self.tracker._profile_add("test_phase", 100)
        profile = self.tracker.append_profile()
        self.assertEqual(profile["test_phase"], 260)
        self.assertEqual(profile["phase_max_us"]["test_phase"], 250)

    def test_profiles_are_deduplicated_and_historical_switch_is_preserved(self):
        saved = dict(cfg.CONFIG)
        try:
            self.tracker.create_project("Profiles")
            self.tracker.start_line("Line", 0, fix=FIX)
            first = self.tracker.projects[0]["lines"][0]["measurements"][0]
            cfg.CONFIG["measurement_max_hdop"] = 1.25
            self.tracker.add_vertex(dict(FIX, lon=8.00002, lon_e8=800002000))
            second = self.tracker.projects[0]["lines"][0]["measurements"][1]
            self.assertNotEqual(first["profile_id"], second["profile_id"])
            exported = self.tracker.backup()["projects"][0]["lines"][0]["measurements"]
            self.assertEqual(exported[0]["quality"]["limits"]["max_hdop"], 1.5)
            self.assertEqual(exported[1]["quality"]["limits"]["max_hdop"], 1.25)
        finally:
            cfg.CONFIG.clear(); cfg.CONFIG.update(saved)

    def test_invalid_or_unsynced_timestamps_do_not_crash(self):
        self.assertEqual(tracking._utc_fields(0)[0], "2000-01-01T00:00:00Z")
        self.assertTrue(tracking._utc_fields(0)[1])
        for bad in (None, True, -1, 1.5, "abc", 2 ** 40):
            self.assertIsNone(tracking._utc_fields(bad)[0], repr(bad))
            self.assertTrue(tracking._utc_fields(bad)[1], repr(bad))
        with support.patch_module_global("tracking", "_utc_tuple", side_effect=OverflowError):
            self.assertIsNone(tracking._utc_fields(841057764)[0])
            self.assertTrue(tracking._utc_fields(841057764)[1])
        with support.patch_module_global("tracking", "_utc_tuple", side_effect=OSError):
            self.assertIsNone(tracking._utc_fields(841057764)[0])

    def test_time_fields_are_added_in_place_on_the_fresh_copy(self):
        # One dict copy per backup row (D1): the expanded measurement is
        # already fresh, so the derived keys go onto it directly.
        measurement = {"recorded_at": 841057764, "fix_status": "RTK_FIXED"}
        self.assertIs(tracking._add_time_fields(measurement), measurement)
        self.assertEqual(list(measurement), ["recorded_at", "fix_status",
                                             "recorded_at_utc", "clock_unsynced"])
        self.assertEqual(measurement["recorded_at_utc"], "2026-08-26T11:09:24Z")
        self.tracker.create_project("Time")
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        stored = self.tracker.projects[0]["points"][0]["measurement"]
        list(self.tracker.iter_backup_ndjson()); self.tracker.backup()
        self.assertNotIn("recorded_at_utc", stored)

    def test_status_reports_server_timer_and_last_vertex(self):
        # Host clock values; stored and reported times are seconds since 2000.
        base = tracking._EPOCH_OFFSET
        with mock.patch.object(tracking.time, "time", return_value=base + 1_000):
            self.tracker.create_project("Timed")
            self.tracker.start_line("Line", 0)
        fix = copy.deepcopy(FIX)
        fix["receiver_accuracy"] = {"horizontal_sigma_m": .013,
                                     "altitude_sigma_m": .02}
        with mock.patch.object(tracking.time, "time", return_value=base + 1_005):
            self.tracker.add_vertex(fix)
        with mock.patch.object(tracking.time, "time", return_value=base + 1_012):
            status = self.tracker.status()
        self.assertEqual(status["device_time"], 1_012)
        self.assertEqual(status["projects"][0]["created_at"], 1_000)
        self.assertEqual(status["active_line"]["recording_sec"], 12)
        self.assertEqual(status["active_line"]["last_point"],
                         {"label": "V-1", "age_sec": 7, "h_sigma_m": .013})

    def test_route_starts_without_fix_and_preserves_rejected_positions(self):
        self.tracker.create_project("Route")
        line = self.tracker.start_line("Drive", 1, recording_mode="route")
        rejected = dict(FIX, utc="1", qual=1, fix_status_text="GPS_FIX",
                        receiver_accuracy=None, correction_age_sec=None)
        self.assertTrue(self.tracker.enqueue_fix(rejected))
        measurement = self.tracker.add_vertex(
            self.tracker._pending_fixes.pop(0), source="automatic")
        self.assertFalse(measurement["quality"]["accepted"])
        self.assertIn("rtk_fixed_required", measurement["quality"]["reasons"])
        self.assertIn("gst_required", measurement["quality"]["reasons"])
        self.assertEqual(line["recording_mode"], "route")
        self.assertEqual(self.tracker.live_status()["active_line"]["recording_mode"],
                         "route")
        restored = tracking.Tracker(self.path)
        restored_line = restored._line(restored._project())
        self.assertEqual(restored_line["recording_mode"], "route")
        self.assertFalse(restored_line["measurements"][0]["quality"]["accepted"])
        self.assertEqual(tracking_reference.geojson(restored)["features"][0]["properties"]
                         ["recording_mode"], "route")

    def test_projection_wraps_at_the_antimeridian(self):
        # A segment from 179.9999 E to 179.9999 W is 22 m long, not 360 degrees.
        line = [[17999990000, 0, 0], [-17999990000, 0, 1000]]
        east = tracking.project_to_line(line, [17999995000, 1000, 0])
        self.assertAlmostEqual(east["chainage_m"], 5.566, delta=0.005)
        self.assertAlmostEqual(east["lateral_offset_m"], 1.106, delta=0.005)
        self.assertEqual(east["side"], "left")
        self.assertEqual(east["projected_coordinate"], [17999995000, 0, 250])
        west = tracking.project_to_line(line, [-17999995000, -1000, 0])
        self.assertAlmostEqual(west["chainage_m"], 16.698, delta=0.005)
        self.assertEqual(west["side"], "right")
        self.assertEqual(west["projected_coordinate"], [-17999995000, 0, 750])
        # A projection beyond the meridian lands in the valid range again.
        across = tracking.project_to_line([[17999990000, 1000, 0], [-17999990000, -1000, 0]],
                                          [17999999000, -1000, 0])
        self.assertLessEqual(abs(across["projected_coordinate"][0]), 18000000000)
        tracking._validate_coordinate(across["projected_coordinate"])
        self.assertLess(across["chainage_m"], 25)

    def test_line_length_matches_vincenty_within_a_centimetre(self):
        path = os.path.join(os.path.dirname(__file__), "fixtures", "stakeout_geometry_vectors.json")
        with open(path, encoding="utf-8") as handle:
            line = json.load(handle)["line_1km"]
        vertices = line["vertices"]
        length = sum(tracking._distance_m(vertices[i - 1], vertices[i])
                     for i in range(1, len(vertices)))
        self.assertAlmostEqual(length, line["length_m"], delta=0.01)

    def test_e8_mean_across_the_antimeridian_stays_on_the_short_arc(self):
        lons = [17999999998, 17999999999, 18000000000, -17999999999, -17999999998]
        fixes = [dict(FIX_E8, lon=lon / 1e8, lon_e8=lon) for lon in lons]
        averaged = tracking.average_fixes(fixes)
        self.assertEqual(averaged["lon_e8"], 18000000000)
        self.assertEqual(averaged["lon"], 180.0)
        spread = averaged["accuracy_observation"]["horizontal_max_deviation_m"]
        self.assertLess(spread, 0.01)
        self.assertGreater(spread, 0.0)

    def test_queued_route_fix_keeps_the_setup_of_queue_time(self):
        self.tracker.create_project("Route")
        self.tracker.start_line("Drive", 1, recording_mode="route")
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 1.8, "reference_frame": "ETRS89 (synthetic)",
                                          "reference_frame_epoch": "2010.0", "ntrip_mount": "QUEUED1"}), \
                mock.patch.dict(state.app.stats, {"ntrip_state": "streaming", "ntrip_endpoint": "primary"}):
            self.assertTrue(self.tracker.enqueue_fix(self._route_fix(alt_mm=125200)))
        # The operator changes the setup before the worker gets to the fix.
        with mock.patch.dict(cfg.CONFIG, {"antenna_height_m": 2.0, "reference_frame": "OTHER",
                                          "reference_frame_epoch": "1999.0", "ntrip_mount": "LATER1"}), \
                mock.patch.dict(state.app.stats, {"ntrip_state": "disabled"}):
            measurement = self.tracker.add_vertex(self.tracker._pending_fixes.pop(0), source="automatic")
        self.assertEqual(measurement["antenna_height_mm"], 1800)
        self.assertEqual((measurement["reference_frame"], measurement["reference_frame_epoch"],
                          measurement["ntrip_mount"]), ("ETRS89 (synthetic)", "2010.0", "QUEUED1"))
        self.assertEqual([key for key in measurement if key.startswith("_")], [])
        stored = tracking_reference.geojson(self.tracker)["features"][0]["properties"]["measurements"][0]
        self.assertEqual((stored["antenna_height_m"], stored["ground_height_msl_m"]), (1.8, 123.4))
        self.assertNotIn("_stamps", json.dumps(tracking_reference.geojson(self.tracker)))
        self.assertNotIn("_stamps", self.tracker.csv())

    def test_integration_contract_documents_the_time_base(self):
        path = os.path.join(os.path.dirname(__file__), "..", "docs", "integration.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for needle in ("## Timestamps", "2000-01-01", "946684800", "recorded_at_utc", "clock_unsynced", "86400"):
            self.assertIn(needle, text)
        # The example line must state what the firmware computes.
        example = re.search(r"Example: `recorded_at` `(\d+)` is `([^`]+)`", text)
        self.assertIsNotNone(example)
        self.assertEqual(tracking._utc_fields(int(example.group(1)))[0], example.group(2))
        self.assertIn("non-negative integer below 2**40", " ".join(text.split()))


class TestTrackingDiagnosticEvents(TrackingFixture):
    """The observer hook main.py wires to the field recorder, and its sample block (#126)."""

    def observe(self):
        events = []
        self.tracker.on_event = lambda kind, data: events.append((kind, data))
        return events

    def full_line(self):
        """An automatic line that has just reached a limit of three points."""
        self.tracker.max_features = 3
        self.tracker.create_project("Capacity")
        line = self.tracker.start_line("Line", 1, fix=FIX)
        for step in (1, 2):
            self.tracker.add_vertex(dict(FIX, lon_e8=800000000 + step * 2000), source="automatic")
        return line

    def test_capacity_pause_emits_line_paused_event_with_reason(self):
        line = self.full_line()
        events = self.observe()
        # A manual point at the limit is refused, but the line keeps recording.
        with self.assertRaisesRegex(ValueError, "point limit"):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000), source="manual")
        self.assertEqual(events, [])
        with self.assertRaisesRegex(ValueError, "point limit"):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000), source="automatic")
        active = self.tracker.live_status()["active_line"]
        self.assertGreater(active["length_m"], 2)
        self.assertEqual(events, [("line_paused", {
            "reason": "capacity_limit", "used": 3, "limit": 3, "line_id": line["id"],
            "vertex_count": 3, "length_m": active["length_m"]})])
        # The paused line refuses further points without a second event.
        with self.assertRaisesRegex(ValueError, "No line"):
            self.tracker.add_vertex(dict(FIX, lon_e8=800008000), source="automatic")
        self.assertEqual(len(events), 1)

    def test_storage_reserve_pause_event(self):
        self.tracker.create_project("Reserve")
        line = self.tracker.start_line("Line", 1, fix=FIX)
        events = self.observe()
        low = {"free_flash_bytes": 100, "required_flash_reserve_bytes": 100,
               "estimated_temporary_bytes": 1, "writable": False}
        with mock.patch.object(self.tracker, "storage_capacity", return_value=low):
            with self.assertRaises(tracking.StorageReserveError):
                self.tracker.add_vertex(dict(FIX, lon_e8=800002000), "automatic")
        self.assertEqual(events, [("line_paused", {
            "reason": "storage_reserve", "used": 1, "limit": self.tracker.feature_limit(),
            "line_id": line["id"], "vertex_count": 1, "length_m": 0.0})])

    def test_resume_emits_line_resumed(self):
        line = self.full_line()
        events = self.observe()
        with self.assertRaises(ValueError):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000), source="automatic")
        # A refused resume at the limit changes nothing and reports nothing.
        with self.assertRaisesRegex(ValueError, "Archive or delete"):
            self.tracker.set_line_state("resume")
        self.tracker.undo_last()
        self.tracker.set_line_state("resume")
        self.tracker.set_line_state("pause")
        self.tracker.set_line_state("resume")
        self.tracker.set_line_state("finish")
        self.assertEqual([kind for kind, _ in events],
                         ["line_paused", "line_resumed", "line_paused", "line_resumed"])
        self.assertEqual(events[1], ("line_resumed", {"line_id": line["id"]}))
        manual = events[2][1]
        self.assertEqual((manual["reason"], manual["used"], manual["vertex_count"]),
                         ("manual", 2, 2))

    def test_hook_exception_does_not_break_tracking(self):
        self.full_line()
        hook = mock.Mock(side_effect=RuntimeError("recorder broken"))
        self.tracker.on_event = hook
        with self.assertRaisesRegex(ValueError, "point limit"):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000), source="automatic")
        self.assertEqual(self.tracker.live_status()["active_line"]["pause_reason"], "capacity_limit")
        self.tracker.undo_last()
        hook.side_effect = MemoryError()
        self.tracker.set_line_state("resume")
        self.assertEqual(self.tracker.live_status()["active_line"]["state"], "recording")
        self.assertEqual(hook.call_count, 2)
        self.assertEqual(self.tracker.event_hook_errors, 2)
        self.assertEqual(self.tracker.diagnostics_sample()["hook_errors"], 2)

    def test_a_failing_payload_does_not_break_tracking(self):
        # The payload is built inside the same boundary as the delivery.
        line = self.full_line()
        events = self.observe()
        count = self.tracker.feature_count

        def feature_count():
            if self.tracker._notifying:   # only while the report is built
                raise MemoryError
            return count()

        with mock.patch.object(self.tracker, "feature_count", feature_count), \
                self.assertRaisesRegex(ValueError, "point limit"):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000), source="automatic")
        self.assertEqual(events, [])
        self.assertEqual(self.tracker.event_hook_errors, 1)
        self.assertEqual(self.tracker._line(self.tracker._project(), line["id"])["pause_reason"],
                         "capacity_limit")

    def test_a_reentrant_observer_gets_no_nested_notification(self):
        # Policy: an observer must not change the tracker. If it does, the change
        # itself happens, but its notification is dropped and counted.
        self.full_line()
        self.tracker.max_features = 10
        events = []

        def observer(kind, data):
            events.append(kind)
            if kind == "line_resumed":
                self.tracker.set_line_state("pause")

        self.tracker.on_event = observer
        self.tracker.set_line_state("pause")
        with mock.patch.object(self.tracker, "_append", wraps=self.tracker._append) as append:
            self.tracker.set_line_state("resume")
        self.assertEqual(append.call_count, 2)
        self.assertEqual(events, ["line_paused", "line_resumed"])
        self.assertEqual(self.tracker.event_hook_errors, 1)
        self.assertEqual(self.tracker.live_status()["active_line"]["state"], "paused")
        # The guard is released again for the next notification.
        self.tracker.set_line_state("resume")
        self.assertEqual(events[-1], "line_resumed")

    def pause_failing_at(self, target, error=OSError("flash")):
        """A capacity pause whose journal append fails at target; returns the events."""
        self.full_line()
        events = self.observe()
        with mock.patch.object(self.tracker, target, side_effect=error), \
                self.assertRaises(OSError):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000), source="automatic")
        return events

    def test_a_pause_that_never_reached_the_journal_reports_nothing(self):
        self.assertEqual(self.pause_failing_at("_write_journal_event"), [])

    def test_a_pause_whose_journal_flush_failed_reports_nothing(self):
        self.assertEqual(self.pause_failing_at("_sync_journal"), [])

    def test_a_durable_pause_reports_even_if_the_index_write_fails(self):
        # The journal flush makes the pause durable; since #41 (D1) no index
        # write follows an event, so a failing index cannot affect it at all.
        self.full_line()
        events = self.observe()
        with mock.patch.object(self.tracker, "_write_index", side_effect=OSError("flash")) as index, \
                self.assertRaisesRegex(ValueError, "point limit"):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000), source="automatic")
        self.assertEqual(index.call_count, 0)
        self.assertEqual([(kind, data["reason"]) for kind, data in events],
                         [("line_paused", "capacity_limit")])

    def test_a_durable_resume_reports_even_if_the_index_write_fails(self):
        line = self.full_line()
        self.tracker.max_features = 10
        self.tracker.set_line_state("pause")
        events = self.observe()
        with mock.patch.object(self.tracker, "_write_index", side_effect=OSError("flash")) as index:
            self.tracker.set_line_state("resume")
        self.assertEqual(index.call_count, 0)  # #41 D1: no index write per event
        self.assertEqual(events, [("line_resumed", {"line_id": line["id"]})])

    def test_restarting_the_window_keeps_the_since_boot_counters(self):
        self.full_line()
        stats = {}
        self.tracker._note_append(stats, 1500)
        self.tracker._note_checkpoint(stats, 700)
        self.tracker.restart_diagnostics_window()
        sample = self.tracker.diagnostics_sample()
        self.assertEqual((sample["appends"], sample["max_append_ms"], sample["appends_over_1000ms"],
                          sample["background_checkpoint_ms"]), (0, None, 0, None))
        self.assertEqual(stats, {"tracking_max_append_ms": 1500, "tracking_appends_over_1000ms": 1,
                                 "tracking_background_checkpoint_ms": 700})

    def test_a_tracker_without_a_hook_reports_nothing(self):
        self.assertIsNone(self.tracker.on_event)
        self.full_line()
        with self.assertRaises(ValueError):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000), source="automatic")
        self.assertEqual(self.tracker.event_hook_errors, 0)

    def test_tracking_never_imports_the_field_recorder(self):
        folder = os.path.dirname(tracking.__file__)
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    self.assertNotIn("field_diagnostics", handle.read(), name)

    def test_diagnostics_sample_reports_state_and_resets_its_window(self):
        self.full_line()
        stats = {"tracking_max_append_ms": 5000, "tracking_appends_over_1000ms": 4}
        for elapsed in (40, 1200, 300):
            self.tracker._note_append(stats, elapsed)
        self.tracker._note_checkpoint(stats, 2500)
        self.tracker._note_checkpoint(stats, 900)
        self.tracker._pending_fixes.append(dict(FIX))

        def sample():
            # The #41 storage fields are covered by test_storage_repair.
            value = self.tracker.diagnostics_sample()
            for key in ("io_max_ms", "index_writes", "index_lag_events", "storage_bytes_valid",
                        "rewrite_pending"):
                value.pop(key)
            return value
        self.assertEqual(sample(), {
            "used": 3, "limit": 3, "line_state": "recording", "pause_reason": None,
            "queue_depth": 1, "appends": 3, "max_append_ms": 1200,
            "appends_over_1000ms": 1, "background_checkpoint_ms": 2500, "hook_errors": 0})
        # app.stats keeps its since-boot meaning; only the window is per sample.
        self.assertEqual(stats, {"tracking_max_append_ms": 5000,
                                 "tracking_appends_over_1000ms": 5,
                                 "tracking_background_checkpoint_ms": 900})
        self.tracker._pending_fixes = []
        with self.assertRaises(ValueError):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000), source="automatic")
        self.assertEqual(sample(), {
            "used": 3, "limit": 3, "line_state": "paused", "pause_reason": "capacity_limit",
            "queue_depth": 0, "appends": 0, "max_append_ms": None,
            "appends_over_1000ms": 0, "background_checkpoint_ms": None, "hook_errors": 0})
        self.tracker.set_line_state("finish")
        self.assertIsNone(self.tracker.diagnostics_sample()["line_state"])
        self.tracker._loaded = False
        self.assertIsNone(self.tracker.diagnostics_sample())

    def test_worker_feeds_the_window_with_automatic_appends(self):
        import asyncio
        from tracking import recording
        self.tracker.create_project("Worker")
        self.tracker.start_line("Line", 1, fix=FIX)
        self.assertTrue(self.tracker.enqueue_fix(dict(FIX, lon_e8=800002000)))
        stop = asyncio.Event()
        append = self.tracker.add_vertex

        def add(fix, source="manual"):
            result = append(fix, source=source)
            self.tracker.last_append_ms = 1500
            stop.set()
            return result

        async def run():
            await asyncio.wait_for(self.tracker.run_worker(), 2)

        with mock.patch.object(state, "shutdown_event", stop), \
                mock.patch.object(recording, "RECORD_IO_SERVICE_MS", 0), \
                mock.patch.object(self.tracker, "add_vertex", side_effect=add), \
                mock.patch.dict(state.app.stats, {"tracking_max_append_ms": 0,
                                                  "tracking_appends_over_1000ms": 0}):
            asyncio.run(run())
            self.assertEqual(state.app.stats["tracking_appends_over_1000ms"], 1)
        sample = self.tracker.diagnostics_sample()
        self.assertEqual((sample["appends"], sample["max_append_ms"],
                          sample["appends_over_1000ms"]), (1, 1500, 1))
