# SPDX-License-Identifier: AGPL-3.0-only
"""One point capture (#128): its lifecycle, its result by storage stage and the duplicate guard."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import json
import unittest
from unittest import mock

import capture
import measurement
from wait_capture_fixtures import deterministic_tracker, good_fix
from tracking import MeasurementRejected, StorageBusy, StorageReserveError


EVENT_KEYS = ["action", "result", "method", "n", "wait_sec", "request_id", "phase",
              "limit_sec", "collected", "rejected", "waited_ms", "measure_ms", "prepare_ms",
              "storage_ms", "run_ms", "accept_wait_ms", "request_read_ms", "dispatch_ms",
              "admit_ms", "reasons", "fix_quality", "fix_age_ms",
              "correction_age_sec", "gst_h", "gate_open", "line"]


def timeout_error(last=("too_few_satellites",), reasons=("too_few_satellites",)):
    error = MeasurementRejected("Not enough valid GNSS samples were received.", reasons)
    error.measurement_refusal = ("timeout", 60, 0, 1, tuple(last), "waiting_fix")
    return error


def stored_run(action="add_asset", stage="stored", seq0=None, seq1=None):
    run = capture.CaptureRun(action, 0, 1, 1000)
    run.stage = stage
    run.seq0, run.seq1 = seq0, seq1
    return run


class Receiver:
    def __init__(self, fix=None, age=412, gate=False):
        self.last_fix = fix
        self.age, self.gate = age, gate

    def fix_age_ms(self, now_ms=None):
        return self.age

    def quality_streaks(self, now_ms=None):
        return {"gate_accepted": self.gate}


class Tracker:
    def __init__(self, line=None):
        self.line = line

    def active_line(self):
        return self.line


class CaptureLifecycle(unittest.TestCase):
    def test_open_attempt_never_raises(self):
        class Hostile(dict):
            def get(self, *args):
                raise RuntimeError("hostile body")
        for supplied in (None, [], "x", 3, {"action": ["list"]}, {"action": {}},
                         {"action": "add_asset", "samples": {"x": 1}, "wait_sec": []},
                         Hostile(action="add_asset")):
            with self.subTest(supplied=supplied):
                attempt = capture.open_capture_attempt(supplied)
                if supplied == {"action": "add_asset", "samples": {"x": 1}, "wait_sec": []}:
                    self.assertEqual((attempt.method, attempt.n, attempt.wait_sec),
                                     (None, None, None))
                else:
                    self.assertIsNone(attempt)
        self.assertIsNone(capture.open_capture_attempt({"action": "start_line",
                                                        "recording_mode": "route"}))
        self.assertIsNone(capture.open_capture_attempt({"action": "undo"}))
        for action in ("add_asset", "add_vertex", "start_line"):
            attempt = capture.open_capture_attempt({"action": action})
            self.assertEqual((attempt.action, attempt.wait_sec, attempt.method, attempt.n,
                              attempt.request_id), (action, 0, "single", 1, None))
        self.assertEqual(capture.open_capture_attempt(
            {"action": "add_vertex", "wait_sec": 60, "samples": 5}).wait_sec, 60)
        self.assertIsNone(capture.open_capture_attempt(
            {"action": "start_line", "wait_sec": 5}).wait_sec)
        with mock.patch.object(capture.time, "ticks_ms", side_effect=RuntimeError("clock")):
            self.assertIsNone(capture.open_capture_attempt({"action": "add_asset"}))

    def test_result_table(self):
        uncertain = stored_run(stage="storing", seq0=5, seq1=6)
        partial = stored_run("start_line", stage="storing", seq0=5, seq1=6)
        definite = stored_run(stage="storing", seq0=5, seq1=5)
        cases = [
            (stored_run(), None, "saved"),
            (stored_run(), ValueError("after return"), "saved"),
            (uncertain, ValueError("apply failed"), "uncertain"),
            (uncertain, OSError("flush failed"), "uncertain"),
            (partial, ValueError("Tracking point limit reached."), "partial"),
            (definite, ValueError("Tracking point limit reached."), "capacity"),
            (definite, MeasurementRejected("Measurement quality rejected: x.", ["x"]), "refused"),
            (None, timeout_error(), "timeout"),
            (None, MeasurementRejected("Measurement quality rejected: x.", ["x"]), "refused"),
            (None, measurement.MeasurementCancelled(), "cancelled"),
            (None, measurement.FixStale("GNSS position is stale (no GGA for 12 s)."), "stale"),
            (None, measurement.MeasurementBusy(exclusive=True), "busy"),
            (None, measurement.MeasurementBusy(), "busy"),
            (None, StorageReserveError("reserve"), "capacity"),
            (None, ValueError("Line limit reached."), "capacity"),
            (None, measurement.CaptureTargetChanged("m", "capacity"), "capacity"),
            (None, measurement.CaptureTargetChanged("m"), "target"),
            (None, ValueError("Select a project first."), "target"),
            (None, ValueError("No line is currently recording."), "target"),
            (None, ValueError("Finish the active line first."), "target"),
            (None, StorageBusy("storage_busy", "busy"), "unavailable"),
            (None, ValueError("Unknown object type."), "invalid"),
            (None, TypeError("bad"), "invalid"),
            (None, RuntimeError("bug"), "error"),
            (None, OSError("statvfs"), "error"),
            (stored_run(stage="measuring"), asyncio.CancelledError(), "error"),
        ]
        for run, error, expected in cases:
            with self.subTest(run=run and run.stage, error=repr(error)):
                self.assertEqual(capture.capture_result(run, error), expected)
                attempt = capture.open_capture_attempt({"action": run.action if run else "add_asset"})
                attempt.run, attempt.error = run, error
                self.assertEqual(capture.capture_result(attempt, error), expected)
        attempt = capture.open_capture_attempt({"action": "add_asset"})
        attempt.refuse("unavailable")
        self.assertEqual(capture.capture_result(attempt, None), "unavailable")
        attempt.refuse("duplicate")
        self.assertEqual(capture.capture_result(attempt, None), "duplicate")
        self.assertEqual(len(capture.RESULTS), 14)
        self.assertTrue(all(expected in capture.RESULTS for _run, _error, expected in cases))

    def test_facts_are_frozen_request_locally(self):
        progress = measurement.idle_progress()
        progress.update(phase="waiting_fix", limit_sec=60, collected=0, rejected_samples=4)
        run = capture.CaptureRun("add_asset", 60, 1, 1000)
        run.measured(1500, progress, 7, 7, 500)
        self.assertEqual(run.facts, ("waiting_fix", 60, 0, 4, 500))
        progress.update(phase="complete", collected=1)          # a later run's progress
        self.assertEqual(run.facts, ("waiting_fix", 60, 0, 4, 500))
        superseded = capture.CaptureRun("add_asset", 60, 1, 1000)
        superseded.measured(1500, progress, 7, 8, 500)
        self.assertIsNone(superseded.facts)
        with mock.patch.dict(capture.CONFIG, {"measurement_quality_window_samples": 5}):
            attempt = capture.open_capture_attempt({"action": "add_asset", "samples": "quality"})
            admitted = capture.admit(attempt, 2000)
        with mock.patch.dict(capture.CONFIG, {"measurement_quality_window_samples": 9}):
            self.assertEqual((attempt.n, admitted.n, attempt.method), (5, 5, "quality"))
            data = capture.capture_event_data(attempt, Receiver(), Tracker(), 3000)
        self.assertEqual(data["n"], 5)
        self.assertIsNone(data["phase"])

    def test_admission_intervals_follow_their_formulas(self):
        # #41 D22: accept -> handler -> tracking route -> attempt opened -> admitted.
        keys = ("accept_wait_ms", "request_read_ms", "dispatch_ms", "admit_ms")
        with mock.patch.object(capture.time, "ticks_ms", return_value=1700):
            attempt = capture.open_capture_attempt({"action": "add_asset"}, (1000, 1100, 1450))
        capture.admit(attempt, 1900)
        data = capture.capture_event_data(attempt, object(), object(), 2500)
        self.assertEqual([data[key] for key in keys], [100, 350, 250, 200])
        self.assertEqual(data["run_ms"], 800)
        for stamps, expected in (((None, 1100, 1450), [None, 350, 250, 200]),
                                 ((1000, None, 1450), [None, None, 250, 200]),
                                 ((1000, 1100, None), [100, None, None, 200]),
                                 (None, [None, None, None, 200])):
            with self.subTest(stamps=stamps):
                with mock.patch.object(capture.time, "ticks_ms", return_value=1700):
                    attempt = capture.open_capture_attempt({"action": "add_asset"}, stamps)
                capture.admit(attempt, 1900)
                data = capture.capture_event_data(attempt, object(), object(), 2500)
                self.assertEqual([data[key] for key in keys], expected)
        with mock.patch.object(capture.time, "ticks_ms", return_value=1700):
            refused = capture.open_capture_attempt({"action": "add_asset"}, (1000, 1100, 1450))
        data = capture.capture_event_data(refused, object(), object(), 2500)
        self.assertEqual([data[key] for key in keys], [100, 350, 250, None])

    def test_event_fields_and_null_rules(self):
        attempt = capture.open_capture_attempt({"action": "add_vertex", "samples": 5,
                                                "wait_sec": 60})
        attempt.request_id = "r1abc"
        attempt.error = timeout_error(last=("rtk_fixed_required", "corrections_too_old"))
        data = capture.capture_event_data(attempt, object(), object(), attempt.started + 30)
        self.assertEqual(list(data), EVENT_KEYS)
        self.assertEqual(data["reasons"], ["rtk_fixed_required", "corrections_too_old"])
        for key in ("phase", "limit_sec", "collected", "rejected", "waited_ms", "measure_ms",
                    "prepare_ms", "storage_ms", "fix_quality", "fix_age_ms",
                    "correction_age_sec", "gst_h", "gate_open", "line"):
            self.assertIsNone(data[key], key)
        self.assertEqual((data["action"], data["result"], data["method"], data["n"],
                          data["wait_sec"], data["request_id"], data["run_ms"]),
                         ("add_vertex", "timeout", "fixed", 5, 60, "r1abc", 30))
        fix = {"qual": 5, "correction_age_sec": 7.0,
               "receiver_accuracy": {"horizontal_sigma_m": 0.08449}}
        data = capture.capture_event_data(attempt, Receiver(fix), Tracker({"state": "recording"}),
                                          attempt.started)
        self.assertEqual((data["fix_quality"], data["fix_age_ms"], data["correction_age_sec"],
                          data["gst_h"], data["gate_open"], data["line"]),
                         (5, 412, 7.0, 0.084, False, "recording"))
        attempt.error = timeout_error(last=(), reasons=("no_position",))
        self.assertEqual(capture.capture_event_data(attempt, None, None, 0)["reasons"],
                         ["no_position"])
        attempt.error = MeasurementRejected("Measurement quality rejected.", ["r%d" % i for i in range(20)])
        self.assertEqual(len(capture.capture_event_data(attempt, None, None, 0)["reasons"]), 13)
        attempt.error = measurement.MeasurementCancelled()
        self.assertEqual(capture.capture_event_data(attempt, None, None, 0)["reasons"], [])
        broken = Receiver({"qual": 4})
        broken.fix_age_ms = mock.Mock(side_effect=RuntimeError("x"))
        broken.quality_streaks = mock.Mock(return_value={})
        data = capture.capture_event_data(attempt, broken, Tracker(None), 0)
        self.assertEqual((data["fix_quality"], data["fix_age_ms"], data["gate_open"],
                          data["line"]), (4, None, None, None))
        unparsed = capture.open_capture_attempt({"action": "add_asset", "samples": "many",
                                                 "wait_sec": True})
        data = capture.capture_event_data(unparsed, None, None, 0)
        self.assertEqual((data["method"], data["n"], data["wait_sec"], data["request_id"]),
                         (None, None, None, None))
        self.assertLessEqual(len(json.dumps(data)), 1024)

    def test_durations_are_split(self):
        with mock.patch.object(capture.time, "ticks_ms", return_value=100):
            attempt = capture.open_capture_attempt({"action": "add_vertex", "wait_sec": 20,
                                                    "samples": 1})
        run = capture.admit(attempt, 110)
        progress = dict(measurement.idle_progress(), phase="complete", limit_sec=20,
                        collected=1, rejected_samples=2)
        run.measured(5110, progress, 3, 3, 4000)
        run.storing(41, 5300)
        run.raised(41, 5340)
        data = capture.capture_event_data(attempt, None, None, 5400)
        self.assertEqual((data["measure_ms"], data["prepare_ms"], data["storage_ms"],
                          data["run_ms"], data["waited_ms"]), (5000, 190, 40, 5300, 4000))
        self.assertEqual((data["phase"], data["limit_sec"], data["collected"], data["rejected"]),
                         ("complete", 20, 1, 2))
        run.stored(5350)
        self.assertEqual(capture.capture_event_data(attempt, None, None, 5400)["storage_ms"], 50)
        self.assertEqual(capture.capture_event_data(attempt, None, None, 5400)["result"], "saved")
        early = capture.open_capture_attempt({"action": "add_asset"})
        data = capture.capture_event_data(early, None, None, early.started + 3)
        self.assertEqual((data["measure_ms"], data["prepare_ms"], data["storage_ms"],
                          data["run_ms"]), (None, None, None, 3))



class DuplicateGuard(unittest.TestCase):
    """D50: the request id of the current same-kind undo candidate, nothing else."""

    def setUp(self):
        context = deterministic_tracker(self)
        self.tracker = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def asset(self, request_id=None, index=1):
        point = self.tracker.add_asset("tap", "", "", good_fix(index))
        if request_id:
            self.assertTrue(self.tracker.tag_request(request_id, "asset", point["id"]))
        return point

    def vertex(self, request_id=None, index=1, source="manual"):
        self.tracker.add_vertex(good_fix(index), source=source)
        if request_id:
            self.assertTrue(self.tracker.tag_request(request_id, "vertex"))

    def test_matches_the_current_tagged_candidate_of_the_same_kind(self):
        point = self.asset("r1")
        feature = capture.duplicate_feature(self.tracker, "add_asset", "r1")
        self.assertEqual(feature["feature_id"], point["id"])
        self.tracker.start_line("L", 0, None, good_fix(2))
        self.vertex("v1", 3)
        self.assertEqual(capture.duplicate_feature(self.tracker, "add_vertex", "v1")["kind"],
                         "vertex")
        self.assertIsNone(capture.duplicate_feature(self.tracker, "add_asset", "v1"))
        self.assertIsNone(capture.duplicate_feature(self.tracker, "add_vertex", "other"))
        self.assertIsNone(capture.duplicate_feature(self.tracker, "add_vertex", None))

    def test_other_kind_does_not_match(self):
        self.asset("r1")
        self.assertIsNone(capture.duplicate_feature(self.tracker, "add_vertex", "r1"))
        self.assertIsNone(capture.duplicate_feature(self.tracker, "start_line", "r1"))

    def test_no_match_after_undo(self):
        self.asset("r0", 1)
        self.asset("r1", 2)
        self.tracker.undo_last()
        self.assertIsNone(capture.duplicate_feature(self.tracker, "add_asset", "r1"))
        self.assertIsNotNone(capture.duplicate_feature(self.tracker, "add_asset", "r0"))

    def test_no_match_after_another_capture_or_an_automatic_vertex(self):
        self.asset("r1", 1)
        self.asset(None, 2)
        self.assertIsNone(capture.duplicate_feature(self.tracker, "add_asset", "r1"))
        self.tracker.start_line("L", 0, None, good_fix(3))
        self.vertex("v1", 4)
        self.vertex(None, 5, source="automatic")
        self.assertIsNone(capture.duplicate_feature(self.tracker, "add_vertex", "v1"))

    def test_no_match_without_a_tag(self):
        self.asset(None)
        self.assertIsNone(capture.duplicate_feature(self.tracker, "add_asset", "r1"))
        self.tracker.select_project(self.tracker.projects[0]["id"])
        empty = self.tracker.create_project("Empty")
        self.assertIsNotNone(empty)
        self.assertIsNone(capture.duplicate_feature(self.tracker, "add_asset", "r1"))

    def test_feature_identity_has_the_undo_identity_fields(self):
        self.asset("r1")
        candidate = self.tracker.undo_candidate()
        feature = capture.duplicate_feature(self.tracker, "add_asset", "r1")
        self.assertEqual(feature, {key: candidate[key] for key in
                                   ("inventory_epoch", "kind", "feature_id", "index",
                                    "record_order")})
        self.assertEqual(list(feature), ["inventory_epoch", "kind", "feature_id", "index",
                                         "record_order"])
        self.assertEqual(feature["inventory_epoch"], "a1b2c3d4")
        with mock.patch.object(self.tracker, "undo_candidate", side_effect=RuntimeError("x")):
            self.assertIsNone(capture.feature_of(self.tracker))
        self.assertEqual(capture.feature_of(self.tracker), feature)


if __name__ == "__main__":
    unittest.main()
