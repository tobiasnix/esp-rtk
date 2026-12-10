# SPDX-License-Identifier: AGPL-3.0-only
"""The waiting capture (#128): today's wire, HTTP wiring, lifecycle, events and load."""

from wait_capture_fixtures import (ABSENT, FIXTURE, PLAIN_SCENARIOS, FakeWriter, WaitHttpFixture,
                                   answer, deterministic_tracker, good_fix, post, run_scenario)
import asyncio
import json
import os
import types
import unittest
from unittest import mock

from support import FakeStreamReader as FakeReader, state, web
from http_fixtures import ResetWriter
from host_fakes import temporary_directory
from field_diagnostics import FieldRecorder
import events
import capture
import measurement
import tracking
import tracking.common


class PlainWireGolden(unittest.TestCase):
    """Requests without wait_sec (or with 0) keep the wire of the base f3e6838 (D2)."""

    maxDiff = None

    def test_requests_without_wait_keep_todays_wire(self):
        transcripts = {}
        for name, scenario, point in PLAIN_SCENARIOS:
            absent = run_scenario(self, scenario)
            if point:
                with self.subTest(scenario=name, variant="wait_sec 0"):
                    self.assertEqual(run_scenario(self, scenario, wait=0), absent)
            transcripts[name] = absent
        if os.environ.get("ESP_RTK_PRINT_GOLDEN"):
            with open(FIXTURE, "w", encoding="utf-8") as handle:
                json.dump(transcripts, handle, indent=1, sort_keys=True, ensure_ascii=False)
                handle.write("\n")
            self.skipTest("golden written to %s" % FIXTURE)
        with open(FIXTURE, encoding="utf-8") as handle:
            golden = json.load(handle)
        self.assertEqual(sorted(transcripts), sorted(golden))
        for name in golden:
            with self.subTest(scenario=name):
                self.assertEqual(transcripts[name], golden[name])


class PlainRefusalLiteral(unittest.TestCase):
    """MicroPython dict order can follow construction; the plain facts keep the base literal (D2)."""

    def test_plain_refusal_facts_keep_todays_literal(self):
        with open(web.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn('''                extra["measurement_refusal"] = {
                    "request_id": request_id, "cause": refusal[0], "limit_sec": refusal[1],
                    "collected": refusal[2], "total": refusal[3],
                    "last_rejected_reasons": list(refusal[4])}''', source)


class CaptureTarget(unittest.TestCase):
    """Target generations, the admission precheck and the target guard (#128 T6, D17, D40)."""

    def setUp(self):
        context = deterministic_tracker(self)
        self.tracker = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def generations(self):
        return (self.tracker.project_generation, self.tracker.line_generation)

    def moved(self, step):
        before = self.generations()
        step()
        after = self.generations()
        return (after[0] - before[0], after[1] - before[1])

    def test_generations_move_on_project_and_line_events(self):
        tracker = self.tracker
        first = tracker.projects[0]["id"]
        self.assertEqual(self.moved(lambda: tracker.create_project("Second")), (1, 1))
        self.assertEqual(self.moved(lambda: tracker.select_project(first)), (1, 1))
        second = tracker.projects[1]["id"]
        self.assertEqual(self.moved(lambda: tracker.delete_project(second)), (1, 1))
        self.assertEqual(self.moved(lambda: tracker.start_line("L", 0, None, good_fix(1))),
                         (0, 1))       # line_started; its start vertex moves nothing
        line = tracker.active_line_id
        self.assertEqual(self.moved(lambda: tracker.set_line_state("pause")), (0, 1))
        self.assertEqual(self.moved(lambda: tracker.set_line_state("resume")), (0, 1))
        self.assertEqual(self.moved(lambda: tracker.add_vertex(good_fix(2))), (0, 0))
        self.assertEqual(self.moved(lambda: tracker.set_line_state("finish")), (0, 1))
        self.assertEqual(self.moved(lambda: tracker._append(
            {"event": "line_selected", "project_id": first, "line_id": line})), (0, 1))
        self.assertEqual(self.moved(tracker._renew_inventory), (1, 1))

    def test_generations_move_when_apply_raises_after_mutating(self):
        tracker = self.tracker
        tracker.start_line("L", 0, None, good_fix(1))
        real_apply = tracker._apply

        def failing_apply(event):
            real_apply(event)
            raise ValueError("map change failed")

        before = self.generations()
        with mock.patch.object(tracker, "_apply", failing_apply):
            with self.assertRaises(ValueError):
                tracker.set_line_state("pause")
        self.assertEqual(self.generations(), (before[0], before[1] + 1))

    def test_rename_and_undo_do_not_move_generations(self):
        tracker = self.tracker
        tracker.start_line("L", 0, None, good_fix(1))
        tracker.add_vertex(good_fix(2))
        tracker.add_asset("tap", "", "", good_fix(3))
        project = tracker.projects[0]["id"]
        self.assertEqual(self.moved(lambda: tracker.rename_project(project, "Renamed")), (0, 0))
        self.assertEqual(self.moved(tracker.undo_last), (0, 0))
        self.assertEqual(self.moved(tracker.undo_last), (0, 0))

    def test_precheck_raises_the_storage_messages(self):
        tracker = self.tracker
        with mock.patch.object(tracker, "active_project_id", None):
            with self.assertRaisesRegex(ValueError, r"^Select a project first\.$"):
                tracker.capture_target("add_asset", "tap")
            with self.assertRaisesRegex(ValueError, r"^No line is currently recording\.$"):
                tracker.capture_target("add_vertex")
        with self.assertRaisesRegex(ValueError, r"^No line is currently recording\.$"):
            tracker.capture_target("add_vertex")
        with self.assertRaisesRegex(ValueError, r"^Unknown object type\.$"):
            tracker.capture_target("add_asset", "spaceship")
        with self.assertRaises(ValueError) as caught:
            tracker.capture_target("add_asset", "stakeout")
        self.assertEqual(str(caught.exception), tracking.common._STAKEOUT_ONLY)
        tracker.start_line("L", 0, None, good_fix(1))
        tracker.set_line_state("pause")
        with self.assertRaisesRegex(ValueError, r"^No line is currently recording\.$"):
            tracker.capture_target("add_vertex")
        tracker.set_line_state("resume")
        self.assertEqual(tracker.capture_target("add_vertex"),
                         ("add_vertex", tracker.active_project_id, tracker.active_line_id,
                          tracker.project_generation, tracker.line_generation))
        self.assertEqual(tracker.capture_target("add_asset", "tap")[0], "add_asset")
        with mock.patch.object(tracker, "feature_limit", return_value=tracker.feature_count()):
            for action in ("add_asset", "add_vertex"):
                with self.assertRaisesRegex(ValueError, r"^Tracking point limit reached\.$"):
                    tracker.capture_target(action, "tap")

    def test_guard_catches_a_to_b_to_a_and_pause_resume(self):
        tracker = self.tracker
        first = tracker.projects[0]["id"]
        snapshot = tracker.capture_target("add_asset", "tap")
        guard = capture.target_guard(tracker, snapshot)
        guard()
        tracker.create_project("B")
        tracker.select_project(first)                  # A -> B -> A
        with self.assertRaises(measurement.CaptureTargetChanged) as caught:
            guard()
        self.assertEqual((caught.exception.result, str(caught.exception)),
                         ("target", "The active project changed while waiting. Nothing was stored."))
        tracker.start_line("L", 0, None, good_fix(1))
        snapshot = tracker.capture_target("add_vertex")
        guard = capture.target_guard(tracker, snapshot)
        tracker.set_line_state("pause")
        tracker.set_line_state("resume")
        with self.assertRaises(measurement.CaptureTargetChanged) as caught:
            guard()
        self.assertEqual((caught.exception.result, str(caught.exception)),
                         ("target", "The line was interrupted while waiting. Nothing was stored."))

    def test_guard_classification_order_and_messages(self):
        tracker = self.tracker
        first = tracker.projects[0]["id"]
        project_text = "The active project changed while waiting. Nothing was stored."
        snapshot = tracker.capture_target("add_asset", "tap")
        tracker.create_project("B")                    # row 1: another project
        self.assertEqual(tracker.capture_target_error(snapshot), ("target", project_text))
        tracker.select_project(first)                  # row 2: the same project again
        self.assertEqual(tracker.capture_target_error(snapshot), ("target", project_text))
        tracker.start_line("L1", 0, None, good_fix(1))
        snapshot = tracker.capture_target("add_vertex")
        tracker.set_line_state("finish")
        tracker.start_line("L2", 0, None, good_fix(2))  # row 3: another line
        self.assertEqual(tracker.capture_target_error(snapshot),
                         ("target", "The active line changed while waiting. Nothing was stored."))
        snapshot = tracker.capture_target("add_vertex")
        tracker.set_line_state("pause")                # row 4: manual pause
        stopped = "The line stopped recording while waiting. Nothing was stored."
        self.assertEqual(tracker.capture_target_error(snapshot), ("target", stopped))
        tracker.set_line_state("resume")
        snapshot = tracker.capture_target("add_vertex")
        tracker._pause_for_capacity()                  # row 4: a line-only capacity pause
        self.assertEqual(tracker.capture_target_error(snapshot), ("capacity", stopped))
        tracker.set_line_state("resume")
        snapshot = tracker.capture_target("add_vertex")
        tracker._pause_for_capacity("storage_reserve")
        self.assertEqual(tracker.capture_target_error(snapshot), ("capacity", stopped))
        tracker.set_line_state("resume")
        snapshot = tracker.capture_target("add_vertex")
        self.assertIsNone(tracker.capture_target_error(snapshot))
        tracker.set_line_state("pause")
        tracker.set_line_state("resume")               # row 5: recording again
        self.assertEqual(tracker.capture_target_error(snapshot),
                         ("target", "The line was interrupted while waiting. Nothing was stored."))

    def test_create_project_ends_a_waiting_vertex_run_as_project_changed(self):
        tracker = self.tracker
        tracker.start_line("L", 0, None, good_fix(1))
        snapshot = tracker.capture_target("add_vertex")
        tracker.set_line_state("pause")
        tracker.create_project("Other")                # allowed while a line is open
        self.assertEqual(tracker.capture_target_error(snapshot),
                         ("target", "The active project changed while waiting. Nothing was stored."))

    def test_asset_ignores_line_events_with_either_link_setting(self):
        tracker = self.tracker
        snapshot = tracker.capture_target("add_asset", "tap")
        guard = capture.target_guard(tracker, snapshot)
        tracker.start_line("L", 0, None, good_fix(1))
        tracker.set_line_state("pause")
        tracker.set_line_state("resume")
        tracker.set_line_state("finish")
        guard()
        self.assertIsNone(tracker.capture_target_error(snapshot))
        for link in (True, False):
            point = tracker.add_asset("tap", "", "", good_fix(2 + link), link)
            self.assertIsNone(point["line_id"])

    def test_guard_ok_path_compares_integers_only(self):
        tracker = self.tracker
        tracker.start_line("L", 0, None, good_fix(1))
        guard = capture.target_guard(tracker, tracker.capture_target("add_vertex"))
        forbidden = mock.Mock(side_effect=AssertionError("the ok path called the tracker"))
        with mock.patch.object(tracker, "capture_target_error", forbidden), \
                mock.patch.object(tracker, "_project", forbidden), \
                mock.patch.object(tracker, "_line", forbidden), \
                mock.patch.object(tracker, "undo_candidate", forbidden):
            for _ in range(3):
                self.assertIsNone(guard())
        tracker.add_vertex(good_fix(2), source="automatic")   # vertices move nothing
        self.assertIsNone(guard())


WAIT_SEC_TEXT = "wait_sec must be an integer from 0 to 120."
WAIT_ACTION_TEXT = "wait_sec is only allowed with add_asset and add_vertex."


class WaitHttp(WaitHttpFixture, unittest.TestCase):
    """wait_sec on POST /api/tracking, answered by storage stage (#128 T11)."""

    maxDiff = None

    def assert_refused(self, result, status, code, message):
        self.assertEqual(result[0], "HTTP/1.0 " + status)
        self.assertEqual((result[1]["error"], result[1]["message"]), (code, message))

    # --- validation (D1, D29, D33) ---------------------------------------------

    def test_wait_sec_accepts_0_to_120_on_point_actions(self):
        self.tracker.start_line("L", 0, None, good_fix(2))
        number = 0
        for wait_sec in (0, 1, 60, 120):
            for body in (self.asset, self.vertex):
                number += 1
                self.receiver.last_fix = good_fix(10 + number)
                status, payload, _text = self.call(body("id%d" % number, wait_sec))
                with self.subTest(wait_sec=wait_sec, action=body.__name__):
                    self.assertEqual(status, "HTTP/1.0 200 OK")
                    self.assertEqual(payload["request_id"], "id%d" % number)
        self.assertFalse(self.session.active())

    def test_wait_sec_rejects_out_of_range_bool_float_string_null_and_containers(self):
        for value in (-1, 121, True, False, 1.5, 5.0, "5", None, [], {}):
            for body in (self.asset("r1", value), self.vertex("v1", value)):
                with self.subTest(value=value, action=body["action"]):
                    result = self.call(body)
                    self.assert_refused(result, "400 Bad Request", "invalid_tracking_request",
                                        WAIT_SEC_TEXT)
        self.assertEqual(self.session.generation(), 0)
        self.assertEqual(self.tracker.feature_count(), 0)

    def test_wait_sec_on_start_line_and_other_actions_is_400(self):
        projects = len(self.tracker.projects)
        for body in ({"action": "start_line", "name": "L", "samples": 1, "wait_sec": 0},
                     {"action": "start_line", "name": "L", "samples": 1, "wait_sec": 5,
                      "request_id": "s1"},
                     {"action": "start_line", "name": "R", "recording_mode": "route",
                      "wait_sec": 5},
                     {"action": "cancel_measurement", "wait_sec": 0},
                     {"action": "create_project", "name": "P", "wait_sec": 10}):
            with self.subTest(body=body):
                self.assert_refused(self.call(body), "400 Bad Request",
                                    "invalid_tracking_request", WAIT_ACTION_TEXT)
        self.assertEqual(len(self.tracker.projects), projects)
        self.assertIsNone(self.tracker.active_line())
        self.assertEqual(self.session.generation(), 0)

    def test_wait_run_requires_a_request_id(self):
        self.assert_refused(self.call(self.asset(None, 5)), "400 Bad Request",
                            "invalid_tracking_request", "wait_sec requires a request_id.")
        self.assertEqual(self.session.generation(), 0)
        status, _payload, _text = self.call(self.asset(None, 0))    # plain: optional
        self.assertEqual(status, "HTTP/1.0 200 OK")

    def test_request_id_format_is_checked_before_wait_sec(self):
        self.assert_refused(self.call(self.asset("bad id", "x")), "400 Bad Request",
                            "invalid_tracking_request", "The request id is invalid.")

    # --- answers ------------------------------------------------------------------

    def test_wait_timeout_answer_carries_phase(self):
        self.close_gate()
        status, _payload, text = self.call(self.asset("r1abc", 2))
        self.assertEqual(status, "HTTP/1.0 400 Bad Request")
        self.assertEqual(text, json.dumps({
            "error": "invalid_tracking_request",
            "message": "Not enough valid GNSS samples were received: too_few_satellites.",
            "reasons": ["too_few_satellites"],
            "measurement_refusal": {"request_id": "r1abc", "cause": "timeout",
                                    "phase": "waiting_fix", "limit_sec": 2, "collected": 0,
                                    "total": 1, "last_rejected_reasons": ["too_few_satellites"]}}))
        self.assertEqual(self.clock.now - 100_000, 2000)
        self.assertEqual((self.session.active(), self.session.progress["phase"]), (False, "failed"))

    def test_precheck_refuses_before_waiting(self):
        self.close_gate()
        for body, message in ((self.vertex("v1", 60), "No line is currently recording."),
                              (self.asset("a1", 60, object_type="spaceship"),
                               "Unknown object type.")):
            with self.subTest(message=message):
                self.assert_refused(self.call(body), "400 Bad Request",
                                    "invalid_tracking_request", message)
                self.assertEqual(self.clock.now, 100_000)
        self.assertEqual(self.session.generation(), 0)
        self.assertIsNone(self.session.in_flight_request_id())
        self.tracker.select_project(self.tracker.projects[0]["id"])
        with mock.patch.object(self.tracker, "active_project_id", None):
            self.assert_refused(self.call(self.asset("a2", 60)), "400 Bad Request",
                                "invalid_tracking_request", "Select a project first.")

    def test_target_change_during_waiting_is_409(self):
        self.close_gate()

        async def scenario(clock):
            task = asyncio.ensure_future(self.post(self.asset("r1", 60)))
            await clock.advance(1000)
            self.tracker.create_project("Other")
            await clock.run_until(task.done, 1000)
            return task.result()

        result = self.run_clock(scenario)
        self.assert_refused(result, "409 Conflict", "capture_target_changed",
                            "The active project changed while waiting. Nothing was stored.")
        self.assertEqual(self.tracker.feature_count(), 0)
        self.assertFalse(self.session.active())

    # --- post-write and post-return (D35, D36) ------------------------------------

    def fail_apply_after_write(self):
        real_apply = self.tracker._apply

        def failing(event):
            if event.get("event") == "asset_added":
                raise ValueError("The point could not be applied.")
            return real_apply(event)
        return mock.patch.object(self.tracker, "_apply", failing)

    def test_wait_value_error_after_storage_entry_is_507(self):
        before = self.tracker.event_sequence
        with self.fail_apply_after_write():
            result = self.call(self.asset("r1", 30))
        self.assert_refused(result, "507 Insufficient Storage", "tracking_storage_failed",
                            "Could not store tracking data.")
        self.assertEqual(self.tracker.event_sequence, before + 1)
        self.assertFalse(self.session.active())

    def test_plain_value_error_after_storage_entry_stays_400(self):
        with self.fail_apply_after_write():
            result = self.call(self.asset("r1", ABSENT))
        self.assert_refused(result, "400 Bad Request", "invalid_tracking_request",
                            "The point could not be applied.")

    def test_wait_tag_failure_still_answers_200_with_request_tagged_false(self):
        for failure in (mock.Mock(side_effect=RuntimeError("tags")), mock.Mock(return_value=False)):
            with self.subTest(failure=failure), \
                    mock.patch.object(self.tracker, "tag_request", failure):
                self.receiver.last_fix = good_fix(len(self.tracker.projects[0]["points"]) + 5)
                status, payload, _text = self.call(self.asset("r%d" % failure.call_count, 30))
                self.assertEqual(status, "HTTP/1.0 200 OK")
                self.assertIs(payload["request_tagged"], False)
                self.assertIn("tracking_live", payload)
        self.assertEqual(self.tracker.feature_count(), 2)
        status, payload, _text = self.call(self.asset("r9", 30))
        self.assertNotIn("request_tagged", payload)

    def test_wait_body_failure_answers_the_degraded_200(self):
        with mock.patch.object(self.tracker, "live_status", side_effect=RuntimeError("live")):
            status, payload, _text = self.call(self.asset("r1", 30))
        candidate = self.tracker.undo_candidate()
        self.assertEqual(status, "HTTP/1.0 200 OK")
        self.assertEqual(payload, {"request_id": "r1", "saved": True, "degraded": True,
                                   "feature": {key: candidate[key] for key in (
                                       "inventory_epoch", "kind", "feature_id", "index",
                                       "record_order")}})
        # The duplicate guard reads the candidate first; the degraded body's read fails.
        with mock.patch.object(self.tracker, "live_status", side_effect=RuntimeError("live")), \
                mock.patch.object(self.tracker, "undo_candidate",
                                  side_effect=[None, RuntimeError("x")]):
            self.receiver.last_fix = good_fix(7)
            status, payload, _text = self.call(self.asset("r2", 30))
        self.assertEqual(payload, {"request_id": "r2", "saved": True, "degraded": True,
                                   "feature": None})
        self.assertEqual(self.tracker.feature_count(), 2)

    def test_a_saved_wait_capture_answers_200_whatever_fails_after_storage(self):
        class StatsFail(dict):
            def __setitem__(self, key, value):
                if key in ("last_tracking_action_ms", "max_tracking_action_ms"):
                    raise MemoryError()
                dict.__setitem__(self, key, value)

        real_dumps, real_send = web.ujson.dumps, web._http_send

        def failing_once(real):
            calls = []

            def call(*args, **kwargs):
                calls.append(1)
                if len(calls) == 1:
                    raise MemoryError()
                return real(*args, **kwargs)
            return call

        faults = {
            "stats update": (mock.patch.object(state.app, "stats", StatsFail(state.app.stats)),),
            "body build": (mock.patch.object(self.tracker, "live_status",
                                             side_effect=MemoryError),),
            # web's own ujson name only: the journal keeps serialising.
            "serialisation": (mock.patch.object(web, "ujson", types.SimpleNamespace(
                dumps=failing_once(real_dumps), loads=web.ujson.loads)),),
            "every serialisation": (mock.patch.object(web, "ujson", types.SimpleNamespace(
                dumps=mock.Mock(side_effect=MemoryError), loads=web.ujson.loads)),),
            "header write": (mock.patch.object(web, "_http_send", failing_once(real_send)),),
            "run bookkeeping": (mock.patch.object(capture.CaptureRun, "stored",
                                                  side_effect=MemoryError),),
            "tagging": (mock.patch.object(self.tracker, "tag_request",
                                               side_effect=MemoryError),),
        }
        for number, (name, patches) in enumerate(faults.items()):
            with self.subTest(fault=name):
                self.receiver.last_fix = good_fix(20 + number)
                count = self.tracker.feature_count()
                for patch in patches:
                    patch.start()
                try:
                    status, payload, _text = self.call(self.asset("m%d" % number, 30))
                finally:
                    for patch in patches:
                        patch.stop()
                self.assertEqual(status, "HTTP/1.0 200 OK", payload)
                self.assertEqual(self.tracker.feature_count(), count + 1)
                self.assertTrue(payload.get("saved") is True or "id" in payload, payload)
                if payload.get("degraded"):
                    self.assertIn(payload["request_id"], ("m%d" % number, None))
                self.assertEqual(self.released(), (None, 0, False))

    def memory_faults(self):
        """Every allocation-prone step after a waiting capture's storage call, by name."""
        class StatsFail(dict):
            def __setitem__(self, key, value):
                if key in ("last_tracking_action_ms", "max_tracking_action_ms"):
                    raise MemoryError()
                dict.__setitem__(self, key, value)

        return {
            "bookkeeping": mock.patch.object(state.app, "stats", StatsFail(state.app.stats)),
            "recovery state": mock.patch.object(capture.CaptureRun, "stored",
                                                side_effect=MemoryError),
            "answer builder": mock.patch.object(web, "_send_capture_answer",
                                                side_effect=MemoryError),
            "degraded-body build": mock.patch.object(capture, "feature_of",
                                                     side_effect=MemoryError),
            "serialisation": mock.patch.object(web, "ujson", types.SimpleNamespace(
                dumps=mock.Mock(side_effect=MemoryError), loads=web.ujson.loads)),
            "header build": mock.patch.object(web, "_http_send", side_effect=MemoryError),
        }

    def saved_answer(self, request_id, patches):
        count = self.tracker.feature_count()
        self.receiver.last_fix = good_fix(40 + count)
        for patch in patches:
            patch.start()
        try:
            raw = self.call_raw(self.asset(request_id, 30))
        finally:
            for patch in patches:
                patch.stop()
        self.assertEqual(self.tracker.feature_count(), count + 1)
        self.assertEqual(self.released(), (None, 0, False))
        return raw

    def call_raw(self, body):
        async def scenario(clock):
            task = asyncio.ensure_future(post([], body))
            await clock.run_until(task.done, 300_000)
            return task.result()
        return self.run_clock(scenario)

    def test_each_memory_fault_after_storage_still_answers_saved(self):
        for number, (name, patch) in enumerate(self.memory_faults().items()):
            with self.subTest(fault=name):
                status, payload, _text = answer(self.saved_answer("f%d" % number, [patch]))
                self.assertEqual(status, "HTTP/1.0 200 OK", payload)
                self.assertTrue(payload.get("saved") is True or "id" in payload, payload)

    def test_all_memory_faults_at_once_send_the_prebuilt_answer(self):
        raw = self.saved_answer("all1", list(self.memory_faults().values()))
        self.assertEqual(raw.encode(), web._SAVED_DEGRADED_ANSWER)
        status, payload, _text = answer(raw)
        self.assertEqual((status, payload), ("HTTP/1.0 200 OK", {
            "request_id": None, "saved": True, "degraded": True, "feature": None}))

    def test_the_recovery_state_is_prebuilt(self):
        seen = []
        real = web._send_capture_answer

        def spy(writer, result, captured, *args):
            seen.append(captured)
            return real(writer, result, captured, *args)

        with mock.patch.object(web, "_send_capture_answer", spy):
            self.saved_answer("r1", [mock.patch.object(capture.CaptureRun, "stored",
                                                       side_effect=MemoryError)])
        self.assertIs(seen[0], web._STORED_OUTCOME)

    def released(self):
        session = self.session
        return (session._wait_holder, session._plain_holders, session.active())

    def test_plain_post_return_value_error_stays_today(self):
        with mock.patch.object(self.tracker, "tag_request",
                               side_effect=ValueError("Tag failed.")):
            result = self.call(self.asset("r1", ABSENT))
        self.assert_refused(result, "400 Bad Request", "invalid_tracking_request", "Tag failed.")
        self.assertEqual(self.tracker.feature_count(), 1)

    def test_gate_change_during_preparation_refuses_definitely(self):
        self.tracker.start_line("L", 0, None, good_fix(2))
        before = self.tracker.event_sequence
        real_prepare = self.tracker.prepare_append_async

        async def prepare():
            await real_prepare()
            measurement.CONFIG["measurement_min_satellites"] = 30   # the gate changes
            await measurement.asyncio.sleep_ms(10)

        with mock.patch.dict(measurement.CONFIG), \
                mock.patch.object(self.tracker, "prepare_append_async", prepare):
            status, payload, _text = self.call(self.vertex("v1", 30))
        self.assertEqual(status, "HTTP/1.0 400 Bad Request")
        self.assertEqual(payload["reasons"], ["too_few_satellites"])
        self.assertTrue(payload["message"].startswith("Measurement quality rejected"))
        self.assertEqual(self.tracker.event_sequence, before)

    # --- the duplicate guard (D50, D51) -------------------------------------------

    def test_immediate_resubmit_after_save_is_200_already_saved_without_a_write(self):
        status, first, _text = self.call(self.asset("r1", 30))
        self.assertEqual(status, "HTTP/1.0 200 OK")
        before = (self.tracker.event_sequence, self.durable())
        status, again, _text = self.call(self.asset("r1", 30))
        candidate = self.tracker.undo_candidate()
        self.assertEqual(status, "HTTP/1.0 200 OK")
        self.assertEqual(sorted(again), ["already_saved", "feature", "request_id",
                                         "tracking_live", "tracking_performance"])
        self.assertIs(again["already_saved"], True)
        self.assertEqual(again["feature"]["feature_id"], first["id"])
        self.assertEqual(again["feature"]["record_order"], candidate["record_order"])
        self.assertEqual(again["tracking_performance"]["append_ms"], 0)
        self.assertEqual(again["tracking_performance"]["action"], "add_asset")
        self.assertEqual((self.tracker.event_sequence, self.durable()), before)
        self.assertEqual(self.session.generation(), 1)               # no second run

    def durable(self):
        reopened = tracking.Tracker(self.tracker.path)
        self.addCleanup(reopened.point_store.close)
        return reopened.feature_count()

    def test_reused_id_after_undo_runs_again(self):
        self.call(self.asset("r1", 30))
        self.tracker.undo_last()
        self.receiver.last_fix = good_fix(8)
        status, payload, _text = self.call(self.asset("r1", 30))
        self.assertNotIn("already_saved", payload)
        self.assertEqual(self.tracker.feature_count(), 1)

    def test_reused_id_after_another_capture_runs_again(self):
        self.call(self.asset("r1", 30))
        self.receiver.last_fix = good_fix(8)
        self.call(self.asset("r2", 30))
        self.receiver.last_fix = good_fix(9)
        status, payload, _text = self.call(self.asset("r1", 30))
        self.assertNotIn("already_saved", payload)
        self.assertEqual(self.tracker.feature_count(), 3)

    def test_reused_id_after_a_timeout_runs_again(self):
        self.close_gate()
        first = self.call(self.asset("r1", 1))
        again = self.call(self.asset("r1", 1))
        for result in (first, again):
            self.assertEqual(result[1]["measurement_refusal"]["phase"], "waiting_fix")
        self.assertEqual(self.session.generation(), 2)

    def test_every_post_body_is_parsed_once(self):
        real_loads = web.ujson.loads
        bodies = [json.dumps(self.asset("p1", 30)).encode(),
                  json.dumps(self.asset("p2", ABSENT)).encode(),
                  json.dumps({"action": "compact"}).encode(),
                  json.dumps(["add_asset"]).encode(), b"null", b"{not json", b"\xff\xfe"]
        for body in bodies:
            with self.subTest(body=body), \
                    mock.patch.object(web.ujson, "loads", side_effect=real_loads) as loads:
                self.receiver.last_fix = good_fix(len(self.tracker.projects[0]["points"]) + 3)
                raw = FakeWriter()

                async def scenario(clock, raw=raw, body=body):
                    task = asyncio.ensure_future(web._handle_tracking_request(
                        web._HttpAnswer(raw), "/api/tracking", "POST", "", body, False, {}))
                    await clock.run_until(task.done, 5000)
                    task.result()

                self.run_clock(scenario)
                text = body.decode("utf-8", "replace")
                parses = [call for call in loads.call_args_list if call.args[0] == text]
                # The journal's own reads do not count; an undecodable body never reaches loads.
                self.assertEqual(len(parses), 0 if body == b"\xff\xfe" else 1)
                self.assertTrue(bytes(raw.buf).startswith(b"HTTP/1.0 "), bytes(raw.buf))
        self.assertEqual(self.tracker.feature_count(), 2)

    def test_same_id_in_flight_wins_over_the_duplicate_guard(self):
        self.call(self.asset("X", 30))                      # A, tagged X
        self.receiver.last_fix = good_fix(8)
        self.call(self.asset("Y", 30))                      # B replaces the candidate
        self.close_gate()

        async def scenario(clock):
            fresh = asyncio.ensure_future(self.post(self.asset("X", 30)))
            await clock.advance(500)
            self.tracker.undo_last()                        # A, tagged X, is the candidate again
            again = await self.post(self.asset("X", 30))
            self.session.cancel()
            await clock.run_until(fresh.done, 1000)
            return again, fresh.result()

        again, fresh = self.run_clock(scenario)
        self.assert_refused(again, "409 Conflict", "measurement_active",
                            "A measurement is already running.")
        self.assertEqual(fresh[1]["message"], "Measurement cancelled.")
        self.assertEqual(self.tracker.feature_count(), 1)

    def test_same_id_in_flight_is_409_measurement_active(self):
        self.close_gate()

        async def scenario(clock):
            first = asyncio.ensure_future(self.post(self.asset("r1", 30)))
            await clock.advance(1000)
            same = await self.post(self.asset("r1", 30))
            other = await self.post(self.asset("r2", 30))
            plain = await self.post(self.asset("r3", ABSENT))
            self.session.cancel()
            await clock.run_until(first.done, 1000)
            return same, other, plain, first.result()

        same, other, plain, first = self.run_clock(scenario)
        for result in (same, other):
            self.assert_refused(result, "409 Conflict", "measurement_active",
                                "A measurement is already running.")
        self.assert_refused(plain, "400 Bad Request", "invalid_tracking_request",
                            "A measurement is already running.")
        self.assert_refused(first, "400 Bad Request", "invalid_tracking_request",
                            "Measurement cancelled.")

    def test_plain_requests_have_no_guard(self):
        self.call(self.asset("r1", ABSENT))
        self.receiver.last_fix = good_fix(8)
        status, payload, _text = self.call(self.asset("r1", ABSENT))
        self.assertNotIn("already_saved", payload)
        self.assertEqual(self.tracker.feature_count(), 2)

    def test_cancel_after_commit_keeps_saved(self):
        real_add = self.tracker.add_asset

        def add_and_cancel(*args, **kwargs):
            point = real_add(*args, **kwargs)
            self.session.cancel()              # arrives once the storage call has begun
            return point

        with mock.patch.object(self.tracker, "add_asset", add_and_cancel):
            status, payload, _text = self.call(self.asset("r1", 30))
        self.assertEqual(status, "HTTP/1.0 200 OK")
        self.assertEqual(self.tracker.feature_count(), 1)
        self.assertEqual((self.session.active(), self.session.progress["phase"]),
                         (False, "cancelled"))

    # --- bounded answer drains (D45) ----------------------------------------------

    def http_post(self, body, writer, cancel_after=None, bound=0.05, raw=None):
        if raw is None:
            raw = ("POST /api/tracking HTTP/1.1\r\nHost: x\r\nContent-Type: application/json"
                   "\r\nContent-Length: %d\r\n\r\n" % len(body)).encode() + body

        async def scenario():
            task = asyncio.ensure_future(web.handle_http_client(FakeReader(raw), writer))
            if cancel_after is not None:
                await asyncio.sleep(cancel_after)
                task.cancel()
            try:
                # An unbounded drain would block forever: fail instead of hanging.
                await asyncio.wait_for(asyncio.shield(task), 2)
            except asyncio.CancelledError:
                pass
            except asyncio.TimeoutError:
                task.cancel()
                self.fail("the answer drain was not bounded")

        with mock.patch.object(web, "CAPTURE_DRAIN_SEC", bound), \
                mock.patch.dict(state.app.stats):
            asyncio.run(scenario())
            return state.app.stats.get("capture_drain_timeouts")

    def test_answer_drain_is_bounded_and_its_task_is_reaped(self):
        self.assertEqual(web.CAPTURE_DRAIN_SEC, 10)
        writer = StalledWriter()
        timeouts = self.http_post(b'{"action": "cancel_measurement"}', writer)
        self.assertIn(b"200 OK", bytes(writer.buf))
        self.assertEqual(timeouts, 1)
        self.assertTrue(writer.closed)
        self.assertEqual(len(writer.drains), 1)
        self.assertTrue(writer.drains[0].done())
        self.assertTrue(writer.drains[0].cancelled())

    def test_failure_answer_drain_is_bounded(self):
        writer = StalledWriter()
        with mock.patch.object(web, "_dispatch_tracking_request",
                               side_effect=RuntimeError("broken")):
            timeouts = self.http_post(b'{"action": "cancel_measurement"}', writer)
        self.assertIn(b"500 Internal Server Error", bytes(writer.buf))
        self.assertEqual(timeouts, 1)
        self.assertTrue(writer.drains[0].cancelled())

    def test_external_cancellation_reaps_the_drain_task(self):
        writer = StalledWriter()
        self.http_post(b'{"action": "cancel_measurement"}', writer, cancel_after=0.05, bound=30)
        self.assertEqual(len(writer.drains), 1)
        self.assertTrue(writer.drains[0].done())
        self.assertTrue(writer.drains[0].cancelled())
        self.assertEqual(web._http_connections, 0)

    def test_early_refusals_drain_within_the_bound_and_free_the_slot(self):
        head = "POST /api/tracking HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
        cases = {
            "401": (b"401 Unauthorized", head + "Content-Length: 2\r\n\r\n{}"),
            "403": (b"403 Forbidden", head + "Content-Length: 2\r\n\r\n{}"),
            "413": (b"413 Payload Too Large", head + "Content-Length: %d\r\n\r\n" % 10 ** 7),
            "incomplete": (b"400 Bad Request", head + "Content-Length: 50\r\n\r\n{}"),
        }
        refusals = {"403": ("403 Forbidden", "csrf_rejected", "CSRF token rejected.")}
        for name, (status, raw) in cases.items():
            writer = StalledWriter()
            refusal = refusals.get(name, ("401 Unauthorized", "admin_session_required",
                                          "Sign in first."))
            with self.subTest(case=name), \
                    mock.patch.object(web, "_admin_allowed", return_value=False), \
                    mock.patch.object(web, "_auth_refusal", return_value=refusal):
                timeouts = self.http_post(b"", writer, raw=raw.encode())
                self.assertIn(status, bytes(writer.buf))
                self.assertEqual(timeouts, 1)
                self.assertTrue(writer.closed)
                self.assertTrue(writer.drains[0].cancelled())
                self.assertEqual(web._http_connections, 0)
        writer = StalledWriter()                        # other paths keep today's drain
        raw = b"GET /api/access HTTP/1.1\r\nHost: x\r\n\r\n"
        with mock.patch.object(web, "_drain_answer", wraps=web._drain_answer) as drained:
            self.http_post(b"", writer, raw=raw, cancel_after=0.1)
        self.assertIsNone(drained.call_args.args[0].drain_sec)
        self.assertEqual(web._http_connections, 0)


class StalledWriter(FakeWriter):
    """A client that never takes the answer: every drain blocks until cancelled."""

    def __init__(self):
        super().__init__()
        self.drains = []

    async def drain(self):
        self.drains.append(asyncio.current_task())
        await asyncio.Event().wait()


class DrainFailWriter(FakeWriter):
    """A client that took the bytes but resets during the drain."""

    async def drain(self):
        raise OSError(104, "reset")


def http_request(body):
    raw = ("POST /api/tracking HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
           "Content-Length: %d\r\n\r\n" % len(body)).encode() + body
    return FakeReader(raw)


class WaitLifecycle(WaitHttpFixture, unittest.TestCase):
    """A waiting capture holds the session until its storage call ended, on every path (#128 T12)."""

    def released(self):
        session = self.session
        return (session._wait_holder, session._plain_holders, session.active())

    def test_second_wait_request_is_409_while_the_first_waits(self):
        self.close_gate()

        async def scenario(clock):
            first = asyncio.ensure_future(self.post(self.asset("r1", 30)))
            await clock.advance(500)
            second = await self.post(self.asset("r2", 30))
            progress = dict(self.session.progress)
            self.open_gate()
            await clock.run_until(first.done, 1000)
            return second, progress, first.result()

        second, progress, first = self.run_clock(scenario)
        self.assertEqual((second[0], second[1]["error"]), ("HTTP/1.0 409 Conflict",
                                                           "measurement_active"))
        self.assertEqual((progress["active"], progress["phase"], progress["limit_sec"]),
                         (True, "waiting_fix", 30))
        self.assertEqual(first[0], "HTTP/1.0 200 OK")
        self.assertEqual(self.released(), (None, 0, False))

    def test_plain_request_is_400_busy_while_a_wait_run_holds(self):
        self.close_gate()

        async def scenario(clock):
            first = asyncio.ensure_future(self.post(self.asset("r1", 30)))
            await clock.advance(500)
            plain = [await self.post(self.asset("p1", ABSENT)),
                     await self.post({"action": "start_line", "name": "L", "samples": 1})]
            self.session.cancel()
            await clock.run_until(first.done, 1000)
            return plain

        for status, payload, _text in self.run_clock(scenario):
            self.assertEqual((status, payload), ("HTTP/1.0 400 Bad Request", {
                "error": "invalid_tracking_request",
                "message": "A measurement is already running."}))
        self.assertIsNone(self.tracker.active_line())
        self.assertEqual(self.released(), (None, 0, False))

    def slow_preparation(self, ms=1000):
        async def prepare():
            await measurement.asyncio.sleep_ms(ms)
        return mock.patch.object(self.tracker, "prepare_append_async", prepare)

    def test_wait_request_is_409_while_a_plain_add_vertex_prepares(self):
        self.tracker.start_line("L", 0, None, good_fix(2))

        async def scenario(clock):
            plain = asyncio.ensure_future(self.post(self.vertex("p1", ABSENT)))
            await clock.advance(500)
            self.assertFalse(self.session.active())       # today: inactive while preparing
            wait = await self.post(self.asset("r1", 30))
            await clock.run_until(plain.done, 2000)
            return wait, plain.result()

        with self.slow_preparation():
            wait, plain = self.run_clock(scenario)
        self.assertEqual((wait[0], wait[1]["error"]), ("HTTP/1.0 409 Conflict",
                                                       "measurement_active"))
        self.assertEqual(plain[0], "HTTP/1.0 200 OK")
        self.assertEqual(self.released(), (None, 0, False))

    def test_maintenance_and_stakeout_are_refused_through_wait_storage(self):
        self.close_gate()
        seen = []

        def probe():
            stakeout_error = None
            try:
                web._stakeout_commit({"action": "confirm", "tid": "t/1", "cmd": 1}, "p", "f",
                                     1, None, None)
            except web.StakeoutError as error:
                stakeout_error = error.code
            seen.append((self.session.active(), web.recording_active(), stakeout_error))

        async def scenario(clock):
            task = asyncio.ensure_future(self.post(self.asset("r1", 30)))
            await clock.advance(500)
            probe()
            compact = await self.post({"action": "compact"})
            self.session.cancel()
            await clock.run_until(task.done, 1000)
            return compact

        compact = self.run_clock(scenario)
        self.assertEqual((compact[0], compact[1]["error"]), ("HTTP/1.0 409 Conflict",
                                                             "recording_active"))
        self.tracker.start_line("L", 0, None, good_fix(2))
        self.open_gate()

        async def preparing(clock):
            task = asyncio.ensure_future(self.post(self.vertex("v1", 30)))
            await clock.advance(500)
            probe()
            await clock.run_until(task.done, 2000)
            return task.result()

        real_add = self.tracker.add_vertex

        def add_and_probe(fix, *args):
            probe()                                     # inside the storage call
            return real_add(fix, *args)

        with self.slow_preparation(), \
                mock.patch.object(self.tracker, "add_vertex", add_and_probe):
            stored = self.run_clock(preparing)
        self.assertEqual(stored[0], "HTTP/1.0 200 OK")
        self.assertEqual(seen, [(True, True, "measurement_active")] * 3)
        self.assertEqual(self.released(), (None, 0, False))

    def test_task_cancel_during_waiting_and_during_preparation(self):
        self.tracker.start_line("L", 0, None, good_fix(2))
        for body, prepare in ((self.vertex("v1", 30), False), (self.vertex("v2", 30), True)):
            if prepare:
                self.open_gate()
            else:
                self.close_gate()
            raw = FakeWriter()

            async def scenario(clock):
                task = asyncio.ensure_future(web._handle_tracking_request(
                    web._HttpAnswer(raw), "/api/tracking", "POST", "",
                    json.dumps(body).encode(), False, {}))
                await clock.advance(500)
                self.assertTrue(self.session.active())
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

            with self.subTest(prepare=prepare), self.slow_preparation():
                count = self.tracker.feature_count()
                self.run_clock(scenario)
                self.assertEqual(bytes(raw.buf), b"")
                self.assertEqual(self.released(), (None, 0, False))
                self.assertEqual(self.session.progress["phase"], "failed")
                self.assertEqual(self.tracker.feature_count(), count)

    def test_client_reset_while_waiting_keeps_the_outcome(self):
        self.close_gate()
        writer = web._HttpAnswer(ResetWriter())

        async def scenario(clock):
            async def handle():
                try:
                    await web._handle_tracking_request(writer, "/api/tracking", "POST", "",
                                                       json.dumps(self.asset("gone1", 60)).encode(),
                                                       False, {})
                except Exception as error:
                    await web._answer_failure(writer, error)
            task = asyncio.ensure_future(handle())
            await clock.advance(3000)
            self.open_gate()
            await clock.run_until(task.done, 1000)

        self.run_clock(scenario)
        self.assertEqual(self.tracker.feature_count(), 1)
        live = web.ui_live_snapshot()
        self.assertEqual(live["undo_candidate"]["request_id"], "gone1")
        self.assertIs(live["measurement_progress"]["active"], False)
        self.assertEqual(self.released(), (None, 0, False))

    def test_drain_failure_after_outcome_changes_nothing(self):
        writer = DrainFailWriter()
        body = json.dumps(self.asset("r1", 30)).encode()
        with mock.patch.dict(state.app.stats):
            asyncio.run(web.handle_http_client(http_request(body), writer))
        self.assertIn(b"200 OK", bytes(writer.buf))
        self.assertTrue(writer.closed)
        self.assertEqual(self.tracker.feature_count(), 1)
        self.assertEqual(self.tracker.undo_candidate()["request_id"], "r1")
        self.assertEqual(self.released(), (None, 0, False))

    def test_plain_successor_does_not_leak_into_the_first_runs_facts(self):
        self.close_gate()
        runs = []
        real_run = capture.CaptureRun

        def recorded(*args):
            runs.append(real_run(*args))
            return runs[-1]

        async def scenario(clock):
            first = asyncio.ensure_future(self.post(self.asset("r1", 30)))
            await clock.advance(1000)
            self.session.cancel()
            await clock.run_until(first.done, 1000)
            facts = runs[0].facts
            self.open_gate()
            second = await self.post(self.asset("p1", ABSENT, samples=1))
            return facts, first.result(), second

        with mock.patch.object(capture, "CaptureRun", recorded):
            facts, first, second = self.run_clock(scenario)
        self.assertEqual(first[1]["message"], "Measurement cancelled.")
        self.assertEqual(second[0], "HTTP/1.0 200 OK")
        self.assertEqual(runs[0].facts, facts)
        self.assertEqual(facts[:4], ("cancelled", None, 0, 1))
        self.assertEqual(facts[4], 1250)              # to the pass that saw the cancel
        self.assertEqual(runs[1].facts[:3], ("complete", None, 0))
        self.assertIsNone(runs[1].facts[4])

    def test_every_capture_path_releases_the_session(self):
        self.tracker.start_line("L", 0, None, good_fix(2))
        self.tracker.set_line_state("finish")
        failing_apply = self.tracker._apply

        def apply_failing(event):
            if event.get("event") == "asset_added":
                raise ValueError("apply failed")
            return failing_apply(event)

        def partial_line(*args, **kwargs):
            raise ValueError("Tracking point limit reached.")

        async def busy_storage():
            raise tracking.StorageBusy("storage_busy", "Storage maintenance in progress.")

        cases = [
            ("saved", self.asset("s1", 30), [], "200 OK"),
            ("uncertain", self.asset("u1", 30),
             [mock.patch.object(self.tracker, "_apply", apply_failing)], "507"),
            ("partial", {"action": "start_line", "name": "P", "samples": 1},
             [mock.patch.object(self.tracker, "add_vertex", partial_line)], "400"),
            ("duplicate", self.asset("s1", 30), [], "200 OK"),
            ("refused", self.asset("f1", ABSENT, samples=1), ["bare"], "400"),
            ("stale", self.asset("st1", ABSENT), ["stale"], "400"),
            ("timeout", self.asset("t1", 1), ["closed"], "400"),
            ("capacity", self.asset("c1", 30),
             [mock.patch.object(self.tracker, "feature_limit", return_value=0)], "400"),
            ("target", self.vertex("g1", 30), ["finish"], "400"),
            ("unavailable", self.vertex("n1", ABSENT), ["line",
             mock.patch.object(self.tracker, "prepare_append_async", busy_storage)], "400"),
            ("invalid", self.asset("i1", ABSENT, object_type="spaceship"), [], "400"),
            ("error", self.asset("e1", 30),
             [mock.patch.object(self.tracker, "add_asset", side_effect=RuntimeError("x"))],
             "500"),
        ]
        for result, body, setups, status in cases:
            with self.subTest(result=result):
                self.open_gate(70 + len(self.tracker.projects[0]["points"]))
                self.receiver.stale = False
                patches = []
                for setup in setups:
                    if setup == "bare":
                        self.receiver.last_fix = dict(good_fix(90), receiver_accuracy=None)
                    elif setup == "stale":
                        self.receiver.stale = True
                    elif setup == "finish":
                        if self.tracker.active_line() is not None:
                            self.tracker.set_line_state("finish")
                    elif setup == "closed":
                        self.close_gate()
                    elif setup == "line":
                        if self.tracker.active_line() is None:
                            self.tracker.start_line("L2", 0, None, good_fix(91))
                    else:
                        patches.append(setup)
                for patch in patches:
                    patch.start()
                try:
                    answer_status = self.call(body)[0]
                finally:
                    for patch in patches:
                        patch.stop()
                self.assertIn(status, answer_status)
                self.assertEqual(self.released(), (None, 0, False))

        async def busy(clock):
            self.close_gate()
            first = asyncio.ensure_future(self.post(self.asset("b1", 30)))
            await clock.advance(500)
            second = await self.post(self.asset("b2", 30))
            self.session.cancel()
            await clock.run_until(first.done, 1000)
            return second, first.result()

        second, first = self.run_clock(busy)
        self.assertIn("409", second[0])
        self.assertEqual(first[1]["message"], "Measurement cancelled.")
        self.assertEqual(self.released(), (None, 0, False))


class CaptureEvents(WaitHttpFixture, unittest.TestCase):
    """One capture_attempt per point capture attempt, in reserved field-log room (#128 T13)."""

    def setUp(self):
        super().setUp()
        folder = temporary_directory(self, prefix="esp-rtk-capture-events-")
        self.recorder = FieldRecorder(folder + "/diagnostic", segment_bytes=65536)
        with mock.patch.dict(state._instances, {}, clear=True):
            self.recorder.start()
        for patch in (mock.patch.object(web, "field_recorder", self.recorder),
                      mock.patch.object(self.recorder, "flush")):
            patch.start()
            self.addCleanup(patch.stop)

    def events(self):
        """Every capture_attempt so far; capture() moves them out of the 8-slot ring."""
        return getattr(self, "seen", []) + [record["data"] for _after, record
                                             in self.recorder.capture_events]

    def take(self):
        self.seen = self.events()
        del self.recorder.capture_events[:]

    def results(self):
        return [data["result"] for data in self.events()]

    def capture(self, body, setups=()):
        before = len(self.events())
        patches = [setup for setup in setups if not isinstance(setup, str)]
        for setup in setups:
            if setup == "bare":
                self.receiver.last_fix = dict(good_fix(90), receiver_accuracy=None)
            elif setup == "stale":
                self.receiver.stale = True
            elif setup == "closed":
                self.close_gate()
            elif setup == "line" and self.tracker.active_line() is None:
                self.tracker.start_line("L", 0, None, good_fix(91))
            elif setup == "finish" and self.tracker.active_line() is not None:
                self.tracker.set_line_state("finish")
        for patch in patches:
            patch.start()
        try:
            result = self.call(body)
        finally:
            for patch in patches:
                patch.stop()
            self.receiver.stale = False
            self.open_gate(70 + len(self.tracker.projects[0]["points"]))
        self.assertEqual(len(self.events()), before + 1, body)
        self.take()
        return result, self.events()[-1]

    def test_exactly_one_event_per_attempt_for_every_result(self):
        failing_apply = self.tracker._apply

        def apply_failing(event):
            if event.get("event") == "asset_added":
                raise ValueError("apply failed")
            return failing_apply(event)

        def partial_line(*args, **kwargs):
            raise ValueError("Tracking point limit reached.")

        async def busy_storage():
            raise tracking.StorageBusy("storage_busy", "Storage maintenance in progress.")

        cases = [
            ("saved", self.asset("s1", 30), ()),
            ("duplicate", self.asset("s1", 30), ()),
            ("uncertain", self.asset("u1", 30),
             (mock.patch.object(self.tracker, "_apply", apply_failing),)),
            ("partial", {"action": "start_line", "name": "P", "samples": 1},
             (mock.patch.object(self.tracker, "add_vertex", partial_line),)),
            ("refused", self.asset("f1", ABSENT), ("bare",)),
            ("stale", self.asset("st1", ABSENT), ("stale",)),
            ("timeout", self.asset("t1", 1), ("closed",)),
            ("capacity", self.asset("c1", 30),
             (mock.patch.object(self.tracker, "feature_limit", return_value=0),)),
            ("target", self.vertex("g1", 30), ("finish",)),
            ("unavailable", self.vertex("n1", ABSENT), ("line", mock.patch.object(
                self.tracker, "prepare_append_async", busy_storage))),
            ("unavailable", self.asset("m1", ABSENT),
             (mock.patch.object(self.tracker, "maintenance_active", return_value=True),)),
            ("invalid", self.asset("i1", ABSENT, object_type="spaceship"), ()),
            ("invalid", self.asset("i2", 500), ()),
            ("error", self.asset("e1", 30),
             (mock.patch.object(self.tracker, "add_asset", side_effect=RuntimeError("x")),)),
        ]
        for result, body, setups in cases:
            with self.subTest(result=result, body=body):
                _answer, data = self.capture(body, setups)
                self.assertEqual(data["result"], result)
                self.assertEqual(data["action"], body["action"])
        saved = self.events()[0]
        self.assertEqual((saved["request_id"], saved["wait_sec"], saved["method"], saved["n"],
                          saved["phase"], saved["collected"], saved["gate_open"]),
                         ("s1", 30, "single", 1, "complete", 1, False))
        self.assertIsNone(self.events()[12]["wait_sec"])           # wait_sec 500

        async def cancelled_and_busy(clock):
            self.close_gate()
            first = asyncio.ensure_future(self.post(self.asset("x1", 30)))
            await clock.advance(500)
            await self.post(self.asset("x2", 30))
            self.session.cancel()
            await clock.run_until(first.done, 1000)

        self.run_clock(cancelled_and_busy)
        self.assertEqual(self.results()[-2:], ["busy", "cancelled"])
        self.assertEqual(sorted(set(self.results())), sorted(capture.RESULTS))
        self.assertEqual(len(self.events()), len(cases) + 2)

    def test_capture_event_survives_a_full_event_queue_over_http(self):
        for index in range(32):
            self.recorder.event("marker", {"label": "m%d" % index})
        dropped = self.recorder.dropped_events
        self.capture(self.asset("q1", 30))
        self.assertEqual(self.results(), ["saved"])
        self.assertEqual(self.recorder.dropped_events, dropped)

    def test_no_event_without_authorisation_for_other_actions_route_start_and_bad_body(self):
        with mock.patch.object(web, "_admin_allowed", return_value=False):
            status, _payload, _text = self.call(self.asset("a1", 30))
        self.assertIn("401", status)
        for body in ({"action": "undo"}, {"action": "create_project", "name": "P"},
                     {"action": "start_line", "name": "R", "recording_mode": "route"},
                     {"action": "cancel_measurement"}, ["add_asset"], "add_asset"):
            self.call(body)
        raw = FakeWriter()
        asyncio.run(web._handle_tracking_request(web._HttpAnswer(raw), "/api/tracking", "POST",
                                                 "", b"{not json", False, {}))
        self.assertIn(b"400 Bad Request", bytes(raw.buf))
        self.assertEqual(self.events(), [])

    def test_no_data_is_built_while_the_recorder_is_off(self):
        self.recorder.enabled = False
        with mock.patch.object(capture, "open_capture_attempt") as opened, \
                mock.patch.object(capture, "capture_event_data") as built:
            status, _payload, _text = self.call(self.asset("o1", 30))
        self.assertEqual(status, "HTTP/1.0 200 OK")
        opened.assert_not_called()
        built.assert_not_called()
        self.assertEqual(self.recorder.capture_events, [])

    def test_line_paused_is_written_before_the_capture_outcome(self):
        self.tracker.start_line("L", 0, None, good_fix(2))
        self.tracker.on_event = self.recorder.event
        self.close_gate()

        async def scenario(clock):
            task = asyncio.ensure_future(self.post(self.vertex("v1", 30)))
            await clock.advance(1000)
            self.tracker._pause_for_capacity()
            await clock.run_until(task.done, 1000)
            return task.result()

        result = self.run_clock(scenario)
        self.assertEqual((result[0], result[1]["error"]), ("HTTP/1.0 409 Conflict",
                                                           "capture_target_changed"))
        self.assertEqual(self.results(), ["capacity"])
        mock.patch.stopall()
        self.recorder.flush()
        kinds = [record["kind"] for record in self.records()
                 if record["kind"] in ("line_paused", "capture_attempt")]
        self.assertEqual(kinds, ["line_paused", "capture_attempt"])

    def records(self):
        result = []
        for item in self.recorder.files:
            with open(item[1]) as handle:
                result += [json.loads(line) for line in handle if line.strip()]
        return result

    # --- non-throwing diagnostics (#128 T14, D49) ---------------------------------

    def timeout_answer(self):
        self.close_gate()
        answer = self.call(self.asset("d1", 1))
        self.assertEqual(self.released(), (None, 0, False))
        return answer

    def released(self):
        return (self.session._wait_holder, self.session._plain_holders, self.session.active())

    def test_event_failure_never_changes_the_answer(self):
        with mock.patch.dict(state.app.stats):
            baseline = self.timeout_answer()
            for failure in (RuntimeError("recorder"), MemoryError()):
                with self.subTest(failure=type(failure).__name__), \
                        mock.patch.object(self.recorder, "event", side_effect=failure):
                    self.assertEqual(self.timeout_answer(), baseline)
            with mock.patch.object(self.receiver, "quality_streaks",
                                   side_effect=RuntimeError("streaks")):
                self.assertEqual(self.timeout_answer(), baseline)
            self.assertEqual(state.app.stats["capture_event_errors"], 2)
        self.assertEqual(self.results()[-1], "timeout")
        self.assertIsNone(self.events()[-1]["gate_open"])

    def test_counter_failure_is_swallowed(self):
        class Refusing(dict):
            def __setitem__(self, key, value):
                raise RuntimeError("stats")

        baseline = self.timeout_answer()
        with mock.patch.object(state.app, "stats", Refusing(state.app.stats)), \
                mock.patch.object(self.recorder, "event", side_effect=RuntimeError("recorder")):
            self.assertEqual(self.timeout_answer(), baseline)

    def test_enqueue_then_raise_is_not_emitted_twice(self):
        real_event = self.recorder.event

        def enqueue_then_raise(kind, data=None):
            real_event(kind, data)
            raise RuntimeError("after queuing")

        with mock.patch.dict(state.app.stats), \
                mock.patch.object(self.recorder, "event", side_effect=enqueue_then_raise):
            self.timeout_answer()
            self.assertEqual(state.app.stats["capture_event_errors"], 1)
        self.assertEqual(self.results(), ["timeout"])
        attempt = capture.open_capture_attempt(self.asset("d2", 1))
        web._emit_capture_attempt(attempt)
        web._emit_capture_attempt(attempt)
        self.assertEqual(self.results(), ["timeout", "error"])


def moving_fix(index, accepted):
    """A fix 1.1 m north of the previous one; refused with too_few_satellites unless accepted."""
    fix = good_fix(index % 100, lat=50.0 + index * 1e-5, utc="14%04d.00" % index)
    if not accepted:
        fix["sats"] = 3
    return fix


class WaitLoad(WaitHttpFixture, unittest.TestCase):
    """Waiting adds no storage work beside a recording line (#128 T15, D26)."""

    maxDiff = None

    def setUp(self):
        super().setUp()
        self.appended = []
        real_append = self.tracker._append

        def counting(event, *args, **kwargs):
            self.appended.append(event.get("event"))
            return real_append(event, *args, **kwargs)

        patch = mock.patch.object(self.tracker, "_append", counting)
        patch.start()
        self.addCleanup(patch.stop)
        self.versions = 0

    async def publish(self, clock, every_ms=1000, accept_every=8, start=1):
        """The receiver and the queue as main.py feeds them: a new fix each second."""
        index = start
        while True:
            accepted = index % accept_every == 0
            fix = moving_fix(index, accepted)
            self.receiver.last_fix = fix
            self.versions += 1
            self.tracker.enqueue_fix(fix, tracking.quality_check(fix), index)
            index += 1
            await measurement.asyncio.sleep_ms(every_ms)

    def background(self, clock, publish=True):
        tasks = [asyncio.ensure_future(self.tracker.run_worker())]
        if publish:
            tasks.append(asyncio.ensure_future(self.publish(clock)))
        return tasks

    async def stop(self, clock, tasks):
        for task in tasks:
            task.cancel()
        await clock.barrier()

    def recording_line(self):
        self.tracker.start_line("L", 1.0, None, moving_fix(0, True))
        self.appended[:] = []

    def test_waiting_writes_no_flash_and_logs_nothing(self):
        self.close_gate()
        calls = []

        def spy(name):
            return lambda *args, **kwargs: calls.append(name)

        async def scenario(clock):
            tasks = self.background(clock, publish=False)
            task = asyncio.ensure_future(self.post(self.asset("w1", 30)))
            await clock.advance(250)
            patches = [mock.patch.object(self.tracker, "_write_journal_event",
                                         side_effect=spy("journal")),
                       mock.patch.object(self.tracker.point_store, "sync", side_effect=spy("sync")),
                       mock.patch.object(self.tracker, "_write_index", side_effect=spy("index")),
                       mock.patch.object(os, "statvfs", side_effect=spy("statvfs")),
                       mock.patch.object(FieldRecorder, "_write", spy("recorder")),
                       mock.patch.object(measurement, "log", spy("measurement.log"), create=True)]
            for patch in patches:
                patch.start()
            web.log.reset_mock()
            capacity = tracking.Tracker.storage_capacity
            capacity.reset_mock()
            try:
                await clock.advance(29_500)
                self.assertFalse(task.done())
                forced = [call for call in capacity.call_args_list if call.kwargs.get("force")]
                return calls, web.log.call_count, forced, self.session.progress["phase"]
            finally:
                for patch in patches:
                    patch.stop()
                await clock.run_until(task.done, 1000)
                await self.stop(clock, tasks)

        calls, logged, forced, phase = self.run_clock(scenario)
        self.assertEqual((calls, logged, forced, phase), ([], 0, [], "waiting_fix"))
        self.assertEqual(self.appended, [])

    def run_load(self, capture_body, seconds=60):
        """(appended event kinds, capture answer) of a recording line with or without a capture."""
        self.recording_line()

        async def scenario(clock):
            tasks = self.background(clock)
            task = None
            if capture_body is not None:
                await clock.advance(2000)
                task = asyncio.ensure_future(self.post(capture_body))
            await clock.advance(seconds * 1000 - (2000 if task else 0))
            await self.stop(clock, tasks)
            return task.result() if task is not None else None

        answer = self.run_clock(scenario)
        return list(self.appended), answer

    def test_fixed_and_quality_runs_leave_worker_appends_unchanged(self):
        with mock.patch.dict(measurement.CONFIG, {"measurement_quality_window_samples": 3,
                                                  "measurement_max_horizontal_spread_m": 100.0}):
            baseline, _none = self.run_load(None)
            self.assertGreater(baseline.count("vertex_added"), 3)
            for samples in (2, "quality"):
                with self.subTest(samples=samples):
                    self.tearDown_tracker()
                    appended, answer = self.run_load(self.asset("l%s" % samples, 60,
                                                                samples=samples))
                    self.assertEqual(answer[0], "HTTP/1.0 200 OK", answer[1])
                    self.assertEqual(sorted(appended), sorted(baseline + ["asset_added"]))

    def tearDown_tracker(self):
        """A fresh tracker and session for the next comparable run."""
        context = deterministic_tracker(self)
        self.tracker = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.receiver = type(self.receiver)(last_fix=good_fix(1))
        self.session = measurement.MeasurementSession(self.receiver)
        for patch in (mock.patch.object(web, "tracker", self.tracker),
                      mock.patch.object(web, "measurement_session", self.session)):
            patch.start()
            self.addCleanup(patch.stop)
        real_append = self.tracker._append

        def counting(event, *args, **kwargs):
            self.appended.append(event.get("event"))
            return real_append(event, *args, **kwargs)

        patch = mock.patch.object(self.tracker, "_append", counting)
        patch.start()
        self.addCleanup(patch.stop)
        self.appended[:] = []

    def test_checkpoint_during_a_quality_run(self):
        """The capture's append lands inside a background checkpoint of a recording line."""
        self.recording_line()
        real_compact, real_add = self.tracker.compact_async, self.tracker.add_asset
        seen = {"checkpoints": 0, "inside": None}

        async def slow_compact(service_ms=None):
            # Two 5 s service pauses: a checkpoint long enough to overlap the capture.
            seen["checkpoints"] += 1
            seen["running"] = True
            try:
                return await real_compact(service_ms=5000)
            finally:
                seen["running"] = False

        def add_asset(*args, **kwargs):
            seen["inside"] = seen.get("running", False)
            return real_add(*args, **kwargs)

        async def scenario(clock):
            with mock.patch.dict(state.app.stats):
                worker = asyncio.ensure_future(self.tracker.run_worker())
                publisher = asyncio.ensure_future(self.publish(clock, accept_every=2))
                await clock.advance(1500)
                task = asyncio.ensure_future(self.post(self.asset("k1", 60, samples="quality")))
                await clock.barrier()
                self.tracker._checkpoint_dirty_events = tracking.common.CHECKPOINT_BATCH_EVENTS
                await clock.run_until(task.done, 60_000)
                publisher.cancel()
                await clock.run_until(
                    lambda: self.tracker._checkpoint_dirty_events <
                    tracking.common.CHECKPOINT_BATCH_EVENTS, 120_000)
                await self.stop(clock, [worker])
                return (task.result(), state.app.stats.get("tracking_write_errors"),
                        state.app.stats.get("tracking_background_checkpoint_ms"))

        with mock.patch.dict(measurement.CONFIG, {"measurement_quality_window_samples": 3,
                                                  "measurement_max_horizontal_spread_m": 100.0}), \
                mock.patch.object(self.tracker, "compact_async", slow_compact), \
                mock.patch.object(self.tracker, "add_asset", add_asset):
            answer, write_errors, checkpoint_ms = self.run_clock(scenario)
        self.assertEqual(answer[0], "HTTP/1.0 200 OK", answer[1])
        self.assertIs(seen["inside"], True)                 # the append overlapped compaction
        # The overlapped checkpoint is retried (its journal is retained), then completes.
        self.assertGreaterEqual(seen["checkpoints"], 2)
        self.assertEqual(write_errors, seen["checkpoints"] - 1)
        self.assertIsNotNone(checkpoint_ms)
        # The worker appended the line's points around the checkpoint and drained its queue.
        self.assertGreaterEqual(self.appended.count("vertex_added"), 2)
        self.assertEqual(self.tracker._pending_fixes, [])
        self.assertEqual(self.appended.count("asset_added"), 1)
        reopened = tracking.Tracker(self.tracker.path)
        self.addCleanup(reopened.point_store.close)
        self.assertEqual(reopened.feature_count(), self.tracker.feature_count())
        self.assertEqual(len(reopened.projects[0]["points"]), 1)
        self.assertEqual(len(reopened.projects[0]["lines"][0]["coordinates"]),
                         len(self.tracker.active_line()["coordinates"]))

    def test_capacity_pause_during_a_fixed_vertex_run_is_409_capacity(self):
        self.recording_line()
        limit = self.tracker.feature_count() + 2

        async def scenario(clock):
            tasks = self.background(clock)
            task = asyncio.ensure_future(self.post(self.vertex("c1", 60, samples=5)))
            await clock.run_until(task.done, 60_000)
            await self.stop(clock, tasks)
            return task.result()

        with mock.patch.object(self.tracker, "feature_limit", return_value=limit):
            status, payload, _text = self.run_clock(scenario)
        self.assertEqual((status, payload), ("HTTP/1.0 409 Conflict", {
            "error": "capture_target_changed",
            "message": "The line stopped recording while waiting. Nothing was stored."}))
        self.assertIn("line_paused", self.appended)
        self.assertEqual(self.tracker.active_line()["pause_reason"], "capacity_limit")

    def test_waiting_judges_each_fix_version_once(self):
        async def scenario(clock):
            tasks = self.background(clock)
            await clock.advance(500)
            before = self.versions
            with mock.patch.object(measurement, "quality_check",
                                   wraps=measurement.quality_check) as judge:
                task = asyncio.ensure_future(self.post(self.asset("j1", 10)))
                await clock.run_until(task.done, 20_000)
                published = self.versions - before
            await self.stop(clock, tasks)
            return judge.call_count, published, task.result(), self.session.progress

        self.recording_line()
        judged, published, result, progress = self.run_clock(scenario)
        # Accepted at the first gate opening (fix 8, published 7.5 s after admission).
        self.assertEqual(result[0], "HTTP/1.0 200 OK")
        self.assertEqual((published, progress["rejected_samples"]), (7, 7))
        # The version present at admission plus every one published while waiting,
        # each judged once although about four passes saw it.
        self.assertEqual(judged, published + 1)

    def test_sse_limits_hold_in_every_phase(self):
        seen = {}

        def measure(name):
            snapshot = web.ui_live_snapshot(self.clock.now, sse=True)
            body = events.frame("live", json.dumps(snapshot, separators=(",", ":")))
            seen[name] = (len(body), events.new_field_bytes(snapshot),
                          len(snapshot["measurement_progress"]["samples"]))

        async def scenario(clock):
            self.close_gate()
            task = asyncio.ensure_future(self.post(self.asset("e1", 120, samples=30)))
            await clock.advance(250)
            measure("waiting_fix")
            for index in range(1, 30):
                self.receiver.last_fix = good_fix(index, utc="15%04d.00" % index)
                await clock.advance(250)
            measure("collecting_full_rows")
            self.close_gate(99)
            await clock.advance(250)
            measure("waiting_fix_after_open")
            self.session.cancel()
            await clock.run_until(task.done, 1000)
            measure("cancelled")

        self.run_clock(scenario)
        self.assertEqual(seen["collecting_full_rows"][2], 10)
        self.assertEqual(seen["waiting_fix"][2], 0)
        for name, (frame_bytes, added, _rows) in seen.items():
            with self.subTest(phase=name):
                self.assertLessEqual(frame_bytes, events.LIVE_FRAME_BUDGET_BYTES)
                self.assertLessEqual(added, 480)


if __name__ == "__main__":
    unittest.main()
