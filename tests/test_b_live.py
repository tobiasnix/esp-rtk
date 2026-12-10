# SPDX-License-Identifier: AGPL-3.0-only
"""M3 shared wire budget and stored undo-quality regressions."""
import support  # noqa: F401 - initializes host fakes
import asyncio
import copy
import json
from pathlib import Path
import unittest
from unittest import mock
from support import web, state, FakeStreamWriter
from live_snapshot_fixtures import contract_env
from b_live_fixtures import (common_live_worst_case, encoding_stress,
                             live_wire_fixture, running_live_snapshot)
from events_fixtures import BufferedWriter
from tracking.recording import _record_quality
import events
import tracking
from http_fixtures import MeasurementEndpointsFixture
from support import exact_fix
from fakes import FIX


class WireFixtureOwnerTests(unittest.TestCase):
    def test_generated_protocols_share_inventory_and_boot_identity(self):
        fixture = live_wire_fixture()
        self.assertEqual(fixture["http"]["undo_candidate"]["inventory_epoch"],
                         fixture["wire"]["undo_candidate"]["inventory_epoch"])
        self.assertEqual(fixture["http"]["system"]["boot_id"],
                         fixture["wire"]["system"]["boot_id"])


class UndoQualityTests(unittest.TestCase):
    def test_stored_averaged_asset_and_single_vertex(self):
        with contract_env():
            tracker = web.tracker
            self.assertEqual(tracker.undo_candidate()["quality"],
                             {"f": 4, "h": .01, "v": .02, "n": 1, "r": 1, "a": True})
            fix = tracking.average_fixes([state.app.last_fix] * 5)
            tracker.add_asset("tap", "Stored", "", fix)
            selected = tracker.undo_candidate()
            self.assertEqual((selected["kind"], selected["quality"]["n"], selected["quality"]["r"]),
                             ("asset", 5, 5))
            with mock.patch.dict(web.CONFIG, measurement_max_hdop=.1):
                self.assertEqual(tracker.undo_candidate()["quality"], selected["quality"])
            detail = tracker.undo_candidate(detail=True)
            self.assertEqual(detail["object_type"], "tap")
            self.assertEqual(detail["quality"]["samples"], 5)
            self.assertEqual(detail["record_order"], selected["record_order"])
            tracker.undo_last(selected)
            self.assertEqual(tracker.undo_candidate()["kind"], "vertex")
            tracker.set_line_state("finish")
            self.assertIsNone(tracker.undo_candidate())

    def test_quality_unknown_and_mean_precedence(self):
        measurement = {"fix_quality": 5, "receiver_accuracy": {
            "horizontal_sigma_mean_m": .123456, "horizontal_sigma_m": 9,
            "vertical_sigma_mean_m": .234567, "altitude_sigma_m": 8},
            "quality": {"accepted": False}}
        self.assertEqual(_record_quality(measurement),
                         {"f": 5, "h": .123, "v": .235, "n": 1, "r": 0, "a": False})
        self.assertIsNone(_record_quality({})["a"])
        measurement.update(fix_quality="legacy", accuracy_observation={"samples": 999, "rtk_fixed_samples": -1})
        measurement["receiver_accuracy"] = {"horizontal_sigma_m": float("nan"), "altitude_sigma_m": "legacy"}
        compact = _record_quality(measurement)
        self.assertEqual(compact, {"a": False, "x": 31})
        self.assertEqual(_record_quality(measurement, True)["samples"], 999)
        self.assertLessEqual(events.json_bytes({"quality": compact}) - 1, 96)

    def test_automatic_route_rejection_quality_is_stored_and_unknown_sigma_stays_null(self):
        with contract_env():
            tracker = web.tracker
            tracker.set_line_state("finish")
            tracker.start_line("Route", 0, recording_mode="route")
            tracker.add_vertex(dict(state.app.last_fix, qual=5, receiver_accuracy=None), source="automatic")
            quality = tracker.undo_candidate()["quality"]
            self.assertEqual(quality, {"f": 5, "h": None, "v": None, "n": 1, "r": 0, "a": False})

    def test_progress_http_detail_and_live_quality_share_identity(self):
        with contract_env():
            writer = FakeStreamWriter()
            with mock.patch.object(web, "_admin_allowed", return_value=True):
                asyncio.run(web._handle_tracking_request(
                    writer, "/api/tracking", "GET", "view=progress", b"", False, {}))
            body = json.loads(bytes(writer.buf).split(b"\r\n\r\n", 1)[1])
            detail = body["undo_candidate_detail"]
            live = web.ui_live_snapshot()["undo_candidate"]
            for key in ("kind", "feature_id", "line_id", "index", "record_order", "inventory_epoch"):
                self.assertEqual(detail[key], live[key])
            self.assertNotIn("undo_candidate_detail", web.ui_live_snapshot())


class WireBudgetTests(unittest.TestCase):
    def setUp(self):
        stats = mock.patch.dict(state.app.stats)
        stats.start()
        self.addCleanup(stats.stop)

    def test_common_worst_case_includes_all_reserved_fields_and_sse_envelope(self):
        with common_live_worst_case() as now:
            snapshot = running_live_snapshot(now)
            self.assertIsNotNone(snapshot["frame_suggestion"])
            self.assertEqual(snapshot["measurement_progress"]["active"], True)
            self.assertEqual(len(snapshot["measurement_progress"]["samples"]), 10)
            self.assertIn("quality", snapshot["undo_candidate"])
            body = events.frame("live", json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")))
            self.assertLessEqual(len(body), 4608)
            self.assertLessEqual(events.new_field_bytes(snapshot), 480)
            base = copy.deepcopy(snapshot)
            base["undo_candidate"].pop("quality")
            for key in ("samples", "limit_sec", "last_reject_reason"):
                base["measurement_progress"].pop(key)
            for key in ("ntrip_trial", "ntrip_error_age_sec", "ntrip_attempt", "ntrip_config_loads", "msm_age_sec"):
                base["network"].pop(key)
            self.assertEqual(events.json_bytes(snapshot) - events.json_bytes(base),
                             events.new_field_bytes(snapshot))

    def test_all_actual_trial_states_share_the_frame_budget_with_diagnostic_maxima(self):
        for phase in (None, "running", "confirmed", "reverting", "reverted"):
            with self.subTest(phase=phase), common_live_worst_case(phase) as now:
                snapshot = running_live_snapshot(now)
                network = snapshot["network"]
                trial = network["ntrip_trial"]
                self.assertEqual(None if trial is None else trial["s"],
                                 "running" if phase == "reverting" else phase)
                self.assertLessEqual(events.json_bytes({"ntrip_trial": trial}) - 1, 120)
                added = {key: network[key] for key in ("ntrip_error_age_sec", "ntrip_attempt")}
                self.assertEqual(events.json_bytes(added) - 1, 58)
                self.assertLessEqual(events.new_field_bytes(snapshot), 480)
                self.assertLessEqual(len(events.frame("live", json.dumps(snapshot, ensure_ascii=False,
                                                                          separators=(",", ":")))), 4608)

    def test_numeric_encoding_stress_and_stable_reason_codes(self):
        with common_live_worst_case() as now:
            snapshot = encoding_stress(web.ui_live_snapshot(now, sse=True))
            snapshot["undo_candidate"]["quality"] = _record_quality({
                "fix_quality": 8, "receiver_accuracy": {
                    "horizontal_sigma_m": 1234567890123456., "altitude_sigma_m": 1234567890123456.},
                "accuracy_observation": {"samples": 30, "rtk_fixed_samples": 30},
                "quality": {"accepted": False}})
            self.assertEqual(events.new_field_bytes(snapshot), 480)
            self.assertLessEqual(events.json_bytes({"quality": snapshot["undo_candidate"]["quality"]}) - 1, 96)
            added = {key: snapshot["measurement_progress"][key]
                     for key in ("samples", "limit_sec", "last_reject_reason")}
            self.assertLessEqual(events.json_bytes(added) - 1, 204)
            self.assertLessEqual(len(events.frame("live", json.dumps(snapshot, ensure_ascii=False,
                                                                      separators=(",", ":")))), 4608)
        self.assertEqual(events.reason_code(None), 0)
        self.assertEqual(events.reason_code("future_reason"), 255)
        self.assertEqual([events.reason_code(reason) for reason in events.REJECTION_REASONS], list(range(1, 14)))

    def test_previews_bound_collections_and_preserve_http_and_identity(self):
        with common_live_worst_case():
            tracker = web.tracker
            project = tracker._project()
            project["name"] = "😀" * 80
            tracker._line(project)["name"] = '"' * 80
            frames = {"frame%d" % n: 1 for n in range(5000)}
            frames["unknown"] = 1
            tracker._project_frames[project["id"]] = frames
            with mock.patch.object(web, "CONFIG_WARNINGS", [{"key": "config_file", "message": "x" * 10000}]):
                full = web.ui_live_snapshot()
                wire = web.ui_live_snapshot(sse=True)
            self.assertEqual(full["active_project"]["name"], "😀" * 80)
            self.assertEqual(wire["active_project"]["frames"]["total"], 5001)
            self.assertEqual(wire["active_project"]["frames"]["preview"][0][0], "unknown")
            self.assertEqual(len(wire["active_project"]["frames"]["preview"]), 2)
            self.assertEqual(events.json_bytes(wire["active_project"]["name"]) <= 40, True)
            for key in ("feature_id", "line_id", "record_order", "inventory_epoch", "coordinate"):
                self.assertEqual(wire["undo_candidate"][key], full["undo_candidate"][key])
            self.assertEqual(len(full["active_project"]["frames"]), 5001)
            self.assertIsNone(wire["rtcm"]["messages"])
            self.assertIsNotNone(full["rtcm"]["messages"])
            self.assertEqual(wire["config_warnings"], [{"key": "config_file"}])

    def test_exact_frame_boundary_and_new_field_boundary_end_all_streams(self):
        for length, allowed in ((4608, True), (4609, False)):
            hub = events.EventHub()
            sub = hub.reserve(lambda: True)
            overhead = len(events.frame("live", '{"x":""}'))
            hub.tick(0, lambda now: {"x": "a" * (length - overhead)}, lambda: 1)
            self.assertEqual(sub.bye is None, allowed)
            if allowed:
                self.assertEqual(len(sub.live), length)
            else:
                self.assertIsNone(sub.live)
                self.assertEqual(sub.bye, "budget")
            hub.release(sub)
        for length, allowed in ((480, True), (481, False)):
            hub = events.EventHub()
            subs = [hub.reserve(lambda: True) for _ in range(3)]
            for sub in subs:
                sub.live = b"old frame"
            overhead = events.new_field_bytes({"network": {"ntrip_trial": ""}})
            snapshot = {"network": {"ntrip_trial": "x" * (length - overhead)}}
            source = mock.Mock(return_value=snapshot)
            hub.tick(0, source, lambda: 1)
            self.assertEqual(source.call_count, 1)
            self.assertEqual(subs[0].bye is None, allowed)
            if allowed:
                self.assertTrue(all(sub.live is subs[0].live for sub in subs))
            else:
                self.assertTrue(all(sub.live is None and sub.bye == "budget" for sub in subs))
                hub.tick(1000, source, lambda: 2)
                self.assertEqual(source.call_count, 1)
            for sub in subs:
                hub.release(sub)
            self.assertEqual(hub.open, 0)

    def test_legacy_restore_identity_and_expect_survive_wire_bounds(self):
        def reidentify(value, identities):
            if isinstance(value, str):
                return identities.get(value, value)
            if isinstance(value, list):
                return [reidentify(item, identities) for item in value]
            if isinstance(value, dict):
                return {identities.get(key, key): reidentify(item, identities)
                        for key, item in value.items()}
            return value
        fixture = Path(__file__).with_name("fixtures") / "public-v15.8.0-upgrade.json"
        for schema in (4, 5):
            for character in ("A", "😀", "\x00"):
                with self.subTest(schema=schema, character=repr(character)), contract_env():
                    tracker = web.tracker
                    payload = tracker.backup() if schema == 5 else json.loads(fixture.read_text())["backup"]
                    project = payload["projects"][0]
                    line = project["lines"][0]
                    line["state"] = "recording"
                    line["finished_at"] = None
                    payload.update(active_project_id=project["id"], active_line_id=line["id"])
                    identities = {project["id"]: character * 80, line["id"]: "L" + character * 79}
                    for index, point in enumerate(project["points"]):
                        identities[point["id"]] = str(index) + character * 79
                    tracker.restore(reidentify(payload, identities))
                    full = web.ui_live_snapshot()
                    wire = web.ui_live_snapshot(sse=True)
                    self.assertEqual(full["active_project"]["id"], character * 80)
                    self.assertEqual(wire["undo_candidate"]["feature_id"], full["undo_candidate"]["feature_id"])
                    hub = events.EventHub()
                    sub = hub.reserve(lambda: True)
                    hub.tick(0, lambda now: wire, lambda: 1)
                    self.assertTrue(sub.bye == "budget" or len(sub.live) <= 4608)
                    hub.release(sub)
                    http = MeasurementEndpointsFixture()
                    expected = full["undo_candidate"]
                    before = tracker.feature_count()
                    status, _ = http.post_real(tracker, {"action": "undo", "expect": expected})
                    self.assertIn(b"200 OK", status)
                    self.assertEqual(tracker.feature_count(), before - 1)
                    tracker.add_vertex(exact_fix(FIX))
                    before = tracker.feature_count()
                    status, answer = http.post_real(tracker, {"action": "undo", "expect": expected})
                    self.assertIn(b"409 Conflict", status)
                    self.assertEqual(answer["error"], "undo_candidate_changed")
                    self.assertEqual(tracker.feature_count(), before)

    def test_budget_bye_uses_existing_bounded_serve_release(self):
        async def run():
            hub = events.EventHub()
            subs = [hub.reserve(lambda: True) for _ in range(3)]
            writers = [BufferedWriter() for _ in subs]
            writers[1].drain_script = {2: "block"}
            hub.tick(0, lambda now: {"x": "x" * 5000}, lambda: 1)
            with mock.patch.object(events, "WRITE_TIMEOUT_SEC", .02):
                await asyncio.gather(*(hub.serve(writer, sub) for writer, sub in zip(writers, subs)))
            self.assertEqual((hub.open, len(hub.subs)), (0, 0))
            self.assertEqual(len(events.bye_frame("budget")), 39)
            self.assertNotIn(b"event: live", writers[0].sent)
            self.assertIn(events.bye_frame("budget"), writers[0].sent)
        asyncio.run(run())
