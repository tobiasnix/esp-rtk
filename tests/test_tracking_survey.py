# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking survey contracts through the real store."""
from tracking_fixtures import (
    TrackingFixture
)
from fakes import FIX, FIX_E8
import os
import copy
from unittest import mock
import support
import tracking
import cfg

class TestTrackingSurvey(TrackingFixture):
    def test_status_and_live_status_read_the_kept_tally_without_scanning_lines(self):
        project = self._frame_project()
        expected = {"ETRS89 (synthetic)": 2, "WGS84/ITRF": 1, "unknown": 1}
        self.assertEqual(self.tracker.status()["projects"][0]["frames"], expected)
        self.tracker._status_cache = None
        with mock.patch.object(self.tracker, "_iter_line_summary",
                               side_effect=AssertionError("line scan")), \
                mock.patch.object(self.tracker, "_line_length",
                                  side_effect=AssertionError("line scan")):
            summary = self.tracker._project_summary(self.tracker._project(project["id"]))
            live = self.tracker.live_status()["active_project"]
        self.assertEqual(summary["frames"], expected)
        self.assertTrue(summary["mixed_frames"]); self.assertFalse(summary["unknown_frames"])
        self.assertEqual((live["frames"], live["mixed_frames"], live["unknown_frames"]),
                         (expected, True, False))
        # The answer is a copy: a caller cannot change the kept tally.
        summary["frames"]["unknown"] = 99
        self.assertEqual(self.tracker._project_frames[project["id"]], expected)

    def test_vertex_undo_decrements_the_tally_and_drops_zero_keys(self):
        project = self._frame_project()
        self.tracker.undo_last()                                     # the unknown asset
        self.tracker.undo_last()                                     # the DGPS vertex
        self.assertEqual(self.tracker._project_frames[project["id"]], {"ETRS89 (synthetic)": 2})
        self.assertEqual(self.tracker.status()["projects"][0]["frames"], {"ETRS89 (synthetic)": 2})
        self.assertFalse(self.tracker.status()["projects"][0]["mixed_frames"])
        # The line summary was dropped by the undo; the next vertex rebuilds it once.
        with mock.patch.dict(cfg.CONFIG, {"reference_frame": "ETRS89 (synthetic)"}):
            self.tracker.add_vertex(dict(FIX, lon_e8=800006000))
        line = self.tracker.projects[0]["lines"][0]
        self.assertEqual(line["_summary"]["frames"], {"ETRS89 (synthetic)": 3})
        self.assertEqual(self.tracker.status()["projects"][0]["frames"], {"ETRS89 (synthetic)": 3})

    def test_records_line_and_parallel_asset(self):
        project = self.tracker.create_project("Water line")
        line = self.tracker.start_line("WL-01", 1, {"material": "PE"}, FIX)
        moved = dict(FIX, lon=8.00002, lon_e8=800002000)
        self.assertTrue(self.tracker.on_fix(moved))
        point = self.tracker.add_asset("tap", "T-01", "Pasture", moved)
        self.assertEqual(point["line_id"], line["id"])
        self.assertGreater(point["chainage_m"], 1)
        self.assertEqual(self.tracker.status()["active_project_id"], project["id"])

    def test_asset_can_be_recorded_independently_while_line_is_active(self):
        self.tracker.create_project("Markers")
        self.tracker.start_line("Optional relation", 0, fix=FIX)
        point = self.tracker.add_asset("other", "Tree", "", FIX,
                                       link_to_active_line=False)
        self.assertIsNone(point["line_id"])
        self.assertIsNone(point["chainage_m"])

    def test_automatic_queue_deduplicates_epochs_and_is_bounded(self):
        self.tracker.create_project("Test")
        self.tracker.start_line("Line", 1, fix=dict(FIX, utc="1"))
        first = dict(FIX, utc="2", lon=8.00002, lon_e8=800002000)
        self.assertTrue(self.tracker.enqueue_fix(first))
        self.assertFalse(self.tracker.enqueue_fix(dict(first)))
        for index in range(3, 66):
            self.assertTrue(self.tracker.enqueue_fix(
                dict(FIX, utc=str(index), lon=8.0 + index * 0.00002,
                     lon_e8=800000000 + index * 2000)))
        self.assertEqual(len(self.tracker._pending_fixes), 64)
        self.assertIsNone(self.tracker.enqueue_fix(
            dict(FIX, utc="overflow", lon=8.01, lon_e8=801000000)))

    def test_flash_query_is_cached_for_configured_append_window(self):
        self.storage_patch.stop()
        try:
            with mock.patch.object(tracking.os, "statvfs",
                    return_value=(4096, 4096, 1000, 800, 800, 0, 0, 0, 0, 255)) as stat:
                for _ in range(tracking.FLASH_RECHECK_WRITES + 1):
                    self.tracker._require_write_capacity()
                self.assertEqual(stat.call_count, 1)
                self.tracker._require_write_capacity()
                self.assertEqual(stat.call_count, 2)
        finally:
            self.storage_patch.start()

    def test_index_waits_for_recording_idle_but_each_point_is_durable(self):
        self.tracker.create_project("Idle index")
        self.tracker.start_line("Line", 0, fix=FIX)
        with mock.patch.object(self.tracker, "_write_index") as index, \
                mock.patch.object(self.tracker.point_store, "sync",
                                  wraps=self.tracker.point_store.sync) as flush:
            for n in range(1, 21):
                with mock.patch.object(tracking.time, "ticks_ms", return_value=n * 1000):
                    self.tracker.add_vertex(dict(FIX, lon=8.0 + n * 0.00002,
                                                 lon_e8=800000000 + n * 2000))
                self.assertEqual(flush.call_count, n)
            index.assert_not_called()
        restored = tracking.Tracker(self.path)
        try:
            self.assertEqual(restored.feature_count(), 21)
            self.assertEqual(restored.map_data()["lines"][0]["coordinates"],
                             self.tracker.map_data()["lines"][0]["coordinates"])
        finally:
            restored.point_store.close()

    def test_pause_resume_finish(self):
        self.tracker.create_project("Test")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.set_line_state("pause")
        self.assertEqual(self.tracker.status()["active_line"]["state"], "paused")
        self.tracker.set_line_state("resume")
        self.tracker.set_line_state("finish")
        self.assertIsNone(self.tracker.status()["active_line"])

    def test_recorded_at_is_seconds_since_2000_on_every_platform(self):
        with mock.patch("tracking.time.time", return_value=1_777_000_000):   # host clock: 2026-04-24T03:06:40Z
            self.tracker.create_project("Time")
            self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        stored = self.tracker.projects[0]["points"][0]["measurement"]["recorded_at"]
        self.assertEqual(stored, 1_777_000_000 - 946_684_800)
        self.assertEqual(tracking._utc_fields(stored)[0], "2026-04-24T03:06:40Z")
        self.assertEqual(tracking._utc_fields(841057764)[0], "2026-08-26T11:09:24Z")   # a device value
        self.assertFalse(tracking._utc_fields(841057764)[1])
        self.assertEqual(self.tracker.projects[0]["created_at"], stored)
        with mock.patch("tracking.time.time", return_value=1_777_000_060):
            self.assertEqual(tracking._now_seconds(), stored + 60)
            self.assertEqual(self.tracker.status()["device_time"], stored + 60)
            self.assertEqual(self.tracker.live_status()["device_time"], stored + 60)
            self.assertEqual(self.tracker.status()["projects"][0]["updated_at"], stored)

    def test_utc_formatting_from_a_micropython_style_tuple(self):
        with support.patch_module_global("tracking", "_utc_tuple", return_value=(2026, 8, 26, 11, 9, 24, 2, 238)):
            self.assertEqual(tracking._utc_fields(841057764)[0], "2026-08-26T11:09:24Z")

    def test_status_ages_ignore_a_non_integer_recorded_at(self):
        self.tracker.create_project("Time")
        self.tracker.start_line("Line", 0, fix=FIX)
        line = self.tracker.projects[0]["lines"][0]
        for bad in ("abc", 1.5, True):
            with self.subTest(bad=bad):
                line["measurements"] = [dict(line["measurements"][0], recorded_at=bad)]
                self.tracker._status_cache = None
                self.assertIsNone(self.tracker.status()["active_line"]["last_point"]["age_sec"])
                # The cached branch recomputes the age from the remembered value.
                self.assertIsNone(self.tracker.status()["active_line"]["last_point"]["age_sec"])
                self.assertIsNone(self.tracker.live_status()["active_line"]["last_point"]["age_sec"])

    def test_last_point_is_removed_by_undo(self):
        self.tracker.create_project("Undo")
        self.tracker.start_line("Line", 0)
        self.assertIsNone(self.tracker.status()["active_line"]["last_point"])
        self.tracker.add_vertex(FIX)
        self.tracker.undo_last()
        self.assertIsNone(self.tracker.status()["active_line"]["last_point"])

    def test_project_activity_uses_events_and_survives_replay(self):
        base = tracking._EPOCH_OFFSET   # host clock values; stored times count from 2000
        with mock.patch.object(tracking.time, "time", return_value=base + 100):
            project = self.tracker.create_project("Activity")
        with mock.patch.object(tracking.time, "time", return_value=base + 120):
            self.tracker.start_line("Line", 0)
        self.assertEqual(self.tracker.status()["projects"][0]["updated_at"], 120)
        restored = tracking.Tracker(self.path)
        project_status = next(item for item in restored.status()["projects"]
                              if item["id"] == project["id"])
        self.assertEqual(project_status["updated_at"], 120)

    def test_name_availability_is_scoped_and_normalized(self):
        self.assertEqual(self.tracker.name_available("V-01", "point"),
                         {"available": True, "existing": None})
        self.tracker.create_project("Names")
        self.tracker.start_line(" Main line ", 0)
        self.tracker.add_asset("valve", " V-01 ", "", FIX)
        self.assertEqual(self.tracker.name_available("V-01", "point"),
                         {"available": False, "existing": "V-01"})
        self.assertEqual(self.tracker.name_available(" Main line ", "line"),
                         {"available": False, "existing": "Main line"})
        self.assertTrue(self.tracker.name_available("v-01", "point")["available"])
        with self.assertRaises(ValueError):
            self.tracker.name_available("", "point")
        with self.assertRaises(ValueError):
            self.tracker.name_available("V-01", "project")

    def test_rejects_position_without_fix(self):
        self.tracker.create_project("Test")
        with self.assertRaisesRegex(ValueError, "Measurement quality rejected"):
            self.tracker.start_line("Line", 1, fix={"lat": None, "lon": None})

    def test_survey_mode_still_rejects_bad_automatic_fix(self):
        self.tracker.create_project("Survey")
        self.tracker.start_line("Precise", 1, recording_mode="survey")
        rejected = dict(FIX, qual=1, fix_status_text="GPS_FIX")
        self.assertFalse(self.tracker.enqueue_fix(rejected))
        with self.assertRaisesRegex(ValueError, "Measurement quality rejected"):
            self.tracker.add_vertex(rejected, source="automatic")

    def test_averaging_respects_configured_fix_level(self):
        saved = dict(cfg.CONFIG)
        try:
            cfg.CONFIG["measurement_required_fix"] = "DGPS"
            fixes = [dict(FIX, qual=5, fix_status_text="RTK_FLOAT")
                     for _index in range(3)]
            averaged = tracking.average_fixes(fixes)
            self.assertEqual(averaged["accuracy_observation"]["rtk_fixed_samples"], 0)
            self.assertEqual(averaged["accuracy_observation"]["accepted_fix_samples"], 3)
            self.assertTrue(tracking.quality_check(averaged)["accepted"])
        finally:
            cfg.CONFIG.clear()
            cfg.CONFIG.update(saved)

    def test_field_setup_validation(self):
        clean, error = tracking.validate_field_setup({"antenna_height_m": 2.005})
        self.assertIsNone(error); self.assertEqual(clean, {"antenna_height_m": 2.01})
        self.assertEqual(tracking.validate_field_setup({"antenna_height_m": "1.995"})[0], {"antenna_height_m": 2.0})
        self.assertEqual(tracking.validate_field_setup({"antenna_height_m": 3})[0], {"antenna_height_m": 3.0})
        self.assertEqual(tracking.validate_field_setup({"antenna_height_m": "-0.004"})[0], {"antenna_height_m": 0.0})
        self.assertIsNone(tracking.validate_field_setup({"antenna_height_m": "-0.005"})[0])
        for bad in ({"antenna_height_m": 3.005}, {"antenna_height_m": -0.01}, {"antenna_height_m": "abc"},
                    {"antenna_height_m": True}, {"antenna_height_m": None}, {"antenna_height_m": float("nan")},
                    {"antenna_height_m": float("inf")}, {"reference_frame": "x" * 41}, {"reference_frame": "a\tb"},
                    {"reference_frame": "a\x00b"}, {"reference_frame": "a\x7fb"}, {"reference_frame": 5},
                    {"reference_frame": None}, {"reference_frame_epoch": "2010.0000000000001"},
                    {"reference_frame_epoch": "a\nb"}, {"unknown": 1}, "nope", None):
            clean, error = tracking.validate_field_setup(bad)
            self.assertIsNone(clean, repr(bad)); self.assertTrue(error, repr(bad))
        clean, error = tracking.validate_field_setup({"reference_frame": "ETRS89 (synthetic)", "reference_frame_epoch": ""})
        self.assertIsNone(error); self.assertEqual(clean, {"reference_frame": "ETRS89 (synthetic)", "reference_frame_epoch": ""})

    def test_field_setup_reads_config_and_defaults(self):
        self.assertEqual(tuple(tracking.field_setup()), tracking.FIELD_SETUP_KEYS)
        self.assertEqual(tracking.field_setup(True)["antenna_height_m"], 0.0)

    def test_asset_is_projected_to_line_with_offset(self):
        line = [[800000000, 5000000000, 0], [800100000, 5000000000, 0]]
        relation = tracking.project_to_line(line, [800050000, 5000001000, 0])
        self.assertGreater(relation["chainage_m"], 30)
        self.assertGreater(relation["lateral_offset_m"], 1)
        self.assertEqual(relation["side"], "left")

    def test_vertical_step_and_gap_use_millimetres(self):
        self.tracker.create_project("Steps")
        self.tracker.start_line("L", 0.5, fix=FIX)
        moved = dict(FIX, lon=8.00004, lon_e8=800004000, alt=124.2, alt_mm=124200)
        self.tracker.add_vertex(moved)
        summary = self.tracker.status()["active_project_lines"][0]
        self.assertEqual(summary["large_vertical_step_count"], 1)
        self.assertAlmostEqual(summary["max_vertical_step_m"], 0.8, places=3)
        self.assertGreater(summary["max_gap_m"], 2.0)

    def test_receiver_sigma_stats_matches_independent_values(self):
        fixes = [{"receiver_accuracy": {"horizontal_sigma_m": .01, "altitude_sigma_m": .02}},
                 {"receiver_accuracy": {"semi_major_sigma_m": .03, "altitude_sigma_m": 0}},
                 {"lat": 50.0}]
        self.assertEqual(tracking.receiver_sigma_stats(fixes),
                         {"samples": 2, "horizontal_sigma_mean_m": .02,
                          "horizontal_sigma_max_m": .03, "vertical_sigma_mean_m": .02,
                          "vertical_sigma_max_m": .02})
        receiver = tracking.average_fixes([dict(FIX), dict(FIX), dict(FIX)])["receiver_accuracy"]
        self.assertEqual(list(receiver), ["source", "samples", "expected_samples",
                                          "horizontal_sigma_mean_m", "horizontal_sigma_max_m",
                                          "vertical_sigma_mean_m", "vertical_sigma_max_m"])
        self.assertEqual(receiver["expected_samples"], 3)

    def test_e8_mean_is_within_a_millimetre_of_the_double_reference(self):
        fixes = [dict(FIX_E8, lat_e8=5000000000 + i * 3, lon_e8=800000000 + i * 5,
                      alt_mm=123400 + i) for i in range(5)]
        averaged = tracking.average_fixes(fixes)
        self.assertEqual(averaged["lat_e8"], 5000000006)
        self.assertEqual(averaged["lon_e8"], 800000010)
        self.assertEqual(averaged["alt_mm"], 123402)
        reference_lat = sum(f["lat_e8"] for f in fixes) / 5 / 1e8
        self.assertLess(abs(averaged["lat"] - reference_lat) * 111320, 0.001)
        self.assertEqual(averaged["lon"], 8.0000001)
        self.assertLess(averaged["accuracy_observation"]["horizontal_max_deviation_m"], 0.02)
        self.assertGreater(averaged["accuracy_observation"]["horizontal_max_deviation_m"], 0.0)

    def test_float_valued_exact_fields_are_not_exact(self):
        # A float is no exact integer, even one with an integral value, and it
        # refuses the average whichever sample carries it.
        for bad in (dict(FIX_E8, alt_mm=123400.0), dict(FIX_E8, lat_e8=5000000000.0)):
            for order in ((dict(FIX_E8), bad), (bad, dict(FIX_E8))):
                with self.assertRaisesRegex(ValueError, "no exact position"):
                    tracking.average_fixes(list(order))
        # A bool is an int in Python but never a millimetre value; the geoid
        # separation is optional, so the mean just carries none.
        self.assertNotIn("geoid_sep_mm", tracking.average_fixes(
            [dict(FIX_E8, geoid_sep_mm=True), dict(FIX_E8, geoid_sep_mm=45600)]))

    def test_object_points_receive_stable_automatic_names(self):
        self.tracker.create_project("Names")
        first = self.tracker.add_asset("tap", "", "", FIX)
        second = self.tracker.add_asset("tap", "", "", FIX)
        control = self.tracker.add_asset("control", "", "", FIX)
        self.assertEqual((first["name"], second["name"], control["name"]),
                         ("O-1", "O-2", "K-1"))

    def test_live_status_names_exact_undo_candidate(self):
        self.tracker.create_project("Undo candidate")
        point = self.tracker.add_asset("tap", "Valve A", "", FIX)
        candidate = self.tracker.live_status()["undo_candidate"]
        self.assertEqual(candidate["kind"], "asset")
        self.assertEqual(candidate["feature_id"], point["id"])
        self.assertEqual(candidate["label"], "Valve A")

    def test_map_data_contains_lines_and_assets(self):
        self.tracker.create_project("Test")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_asset("valve", "V-01", "", FIX)
        preview = self.tracker.map_data()
        self.assertEqual(len(preview["lines"]), 1)
        self.assertEqual(preview["points"][0]["type"], "valve")
        self.assertEqual(preview["lines"][0]["vertex_count"], 1)
        self.assertEqual(preview["points"][0]["note"], "")
        measurement = preview["points"][0]["measurement"]
        self.assertEqual(measurement["fix_status"], "RTK_FIXED")
        self.assertEqual(measurement["satellites"], 24)
        self.assertEqual(measurement["hdop"], .6)
        self.assertEqual(measurement["correction_age_sec"], .5)
        self.assertEqual(measurement["station_id"], "0054")
        self.assertTrue(measurement["quality"]["accepted"])
        self.assertIn("receiver_accuracy", measurement)
        self.assertIn("accuracy_observation", measurement)
        self.assertFalse(preview["truncated"])
        self.assertNotIn("map", self.tracker.status())

    def test_map_and_line_detail_can_read_an_inactive_project(self):
        first = self.tracker.create_project("First")
        line = self.tracker.start_line("Line one", 0, fix=FIX)
        self.tracker.create_project("Second")
        preview = self.tracker.map_data(project_id=first["id"])
        self.assertEqual(preview["project_id"], first["id"])
        self.assertEqual(preview["lines"][0]["name"], "Line one")
        self.assertEqual(self.tracker.line_detail(
            line["id"], project_id=first["id"])["name"], "Line one")

    def test_status_describes_finished_lines_and_geometry_warnings(self):
        self.tracker.create_project("Test")
        self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, alt=123.5, alt_mm=123500))
        self.tracker.set_line_state("finish")
        status = self.tracker.status()
        summary = status["active_project_lines"][0]
        self.assertIsNotNone(status["projects"][0]["created_at"])
        self.assertIsNotNone(summary["created_at"])
        self.assertIsNotNone(summary["finished_at"])
        self.assertEqual(summary["vertex_count"], 2)
        self.assertEqual(summary["quality_accepted_count"], 2)
        self.assertEqual(summary["quality_total_count"], 2)
        self.assertIn("overlapping_line_points", summary["warnings"])
        self.assertIn("line_has_no_horizontal_length", summary["warnings"])
        detail = self.tracker.line_detail(summary["id"])
        self.assertEqual(len(detail["vertices"]), 2)
        self.assertEqual(detail["vertices"][1]["segment_length_m"], 0.0)
        for vertex in detail["vertices"]:
            self.assertEqual(set(vertex), {
                "number", "coordinate", "precision", "segment_length_m", "vertical_step_m",
                "source", "fix_status", "satellites", "hdop", "correction_age_sec",
                "receiver_accuracy", "accuracy_observation", "quality",
                "recorded_at_utc", "clock_unsynced"})
            self.assertRegex(vertex["recorded_at_utc"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
            self.assertFalse(vertex["clock_unsynced"])
        self.assertNotIn("vertices", summary)
        first = self.tracker.line_detail(summary["id"], 0, 1)
        second = self.tracker.line_detail(summary["id"], 1, 1)
        self.assertTrue(first["has_more_vertices"])
        self.assertEqual(first["vertices"][0]["number"], 1)
        self.assertFalse(second["has_more_vertices"])
        self.assertEqual(second["vertices"][0]["number"], 2)

    def test_line_summary_flags_large_horizontal_and_vertical_steps(self):
        self.tracker.create_project("Test")
        line = self.tracker.start_line("Line", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon=8.00004, lon_e8=800004000, alt=124.2, alt_mm=124200))
        summary = self.tracker.status()["active_project_lines"][0]
        self.assertIn("large_line_gaps", summary["warnings"])
        self.assertIn("large_vertical_steps", summary["warnings"])
        self.assertGreater(summary["max_gap_m"], 2)
        self.assertGreater(summary["max_vertical_step_m"], 0.5)
        # Millimetres in the store, metres in the report.
        self.assertAlmostEqual(summary["max_vertical_step_m"], 0.8, places=3)
        detail = self.tracker.line_detail(line["id"])
        self.assertEqual(detail["vertex_count"], 2)
        self.assertAlmostEqual(detail["vertices"][1]["vertical_step_m"], 0.8, places=3)
        self.assertAlmostEqual(detail["vertices"][1]["segment_length_m"], 2.868, delta=0.005)

    def test_repeated_named_control_reports_before_after_delta(self):
        self.tracker.create_project("Test")
        self.tracker.add_asset("control", "CP-01", "before", FIX)
        self.tracker.add_asset("control", "CP-01", "after",
                               dict(FIX, lon=8.000001, lon_e8=800000100, alt=123.45, alt_mm=123450))
        check = self.tracker.status()["control_checks"][0]
        self.assertEqual(check["name"], "CP-01")
        self.assertEqual(check["measurements"], 2)
        self.assertGreater(check["horizontal_delta_m"], 0)
        self.assertAlmostEqual(check["vertical_delta_m"], 0.05, places=3)

    def test_mismatched_cached_summary_is_rebuilt_not_zeroed(self):
        # The reset branch in _apply is reachable: restores pass the backup's
        # cached _summary into line_started. With earlier vertices present it
        # must rebuild the counters instead of zeroing them.
        self.tracker.create_project("Cache")
        self.tracker.start_line("L", 0, fix=FIX)
        self.tracker.add_vertex(dict(FIX, lon_e8=800010000))
        line = self.tracker.projects[0]["lines"][0]
        line["_summary"]["vertex_count"] = 7
        self.tracker.add_vertex(dict(FIX, lon_e8=800020000))
        cached = dict(line["_summary"])
        line.pop("_summary")
        rebuilt = self.tracker._line_summary(line)
        self.assertEqual(cached["vertex_count"], 3)
        self.assertEqual(cached["quality_accepted_count"], rebuilt["quality_accepted_count"])
        self.assertEqual(cached["large_gap_count"], rebuilt["large_gap_count"])
        self.assertAlmostEqual(cached["length_m"], rebuilt["length_m"], delta=0.001)
        # The restore path itself ends with a consistent summary.
        other = tracking.Tracker(os.path.join(self.tmp.name, "restored"))
        other.restore_ndjson(list(self.tracker.iter_backup_ndjson()))
        restored = other.projects[0]["lines"][0]
        self.assertEqual(restored["_summary"]["vertex_count"], 3)
        self.assertEqual(restored["_summary"]["quality_accepted_count"],
                         rebuilt["quality_accepted_count"])

    def test_upgrade_event_leaves_current_events_untouched(self):
        event = {"event": "vertex_added", "order": 9, "schema_version": 5,
                 "coordinate": [800000000, 5000000000, 123400],
                 "measurement": {"precision": "e8"}}
        before = copy.deepcopy(event)
        with mock.patch.object(tracking.geo, "legacy_coordinate_to_e8",
                               side_effect=AssertionError("converted twice")):
            self.assertIs(tracking._upgrade_event(event), event)
        self.assertEqual(event, before)
        legacy = {"event": "asset_added", "order": 9, "schema_version": 4,
                  "point": {"coordinate": [8, 50, 100], "projected_coordinate": None,
                            "measurement": {"source": "asset"}}}
        tracking._upgrade_event(legacy)
        self.assertEqual(legacy["schema_version"], 5)
        self.assertEqual(legacy["point"]["coordinate"], [800000000, 5000000000, 100000])
        self.assertIsNone(legacy["point"]["projected_coordinate"])
        self.assertEqual(legacy["point"]["measurement"]["precision"], "legacy_float32")
        converted = copy.deepcopy(legacy)
        tracking._upgrade_event(legacy)  # now schema 5: a second call is a no-op
        self.assertEqual(legacy, converted)

    def test_map_delta_contains_only_changes_after_revision(self):
        project = self.tracker.create_project("Delta")
        baseline = self.tracker.map_data(project_id=project["id"])
        self.tracker.start_line("L-1", 0, fix=FIX)
        delta = self.tracker.map_data(project_id=project["id"],
                                      since_revision=baseline["revision"])
        self.assertTrue(delta["delta"])
        self.assertEqual([item["op"] for item in delta["changes"]],
                         ["line", "vertex"])
        self.assertNotIn("points", delta)

    def test_repeated_status_without_a_mutation_uses_cached_summaries(self):
        self.tracker.create_project("Cached")
        first = self.tracker.status()
        cached = self.tracker._status_cache
        second = self.tracker.status()
        self.assertIs(cached, self.tracker._status_cache)
        self.assertEqual(first["projects"], second["projects"])
