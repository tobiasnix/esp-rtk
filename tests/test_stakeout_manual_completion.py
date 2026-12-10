# SPDX-License-Identifier: AGPL-3.0-only
"""Explicit manual completion without a measured position, persistence and APIs."""
import asyncio
import json
import unittest
from unittest import mock

from stakeout_confirm_fixtures import CMD, ConfirmFixture, PowerCut, failing_append
from stakeout_session_http_fixtures import SET_ID, TID
from http_fixtures import _real_open
import stakeout_progress
import web


class TestManualCompletion(ConfirmFixture, unittest.TestCase):
    def complete(self, **fields):
        return self.confirm_target("manual", record_position=False, **fields)

    def test_no_position_creates_no_point_and_replays_after_restart_and_new_fix(self):
        with mock.patch.object(self.tracker, "add_asset", side_effect=AssertionError), \
                mock.patch.object(web, "current_fix_view", side_effect=AssertionError):
            status, answer = self.complete()
        self.assertEqual(status, 200, answer)
        self.assertTrue(answer["persisted"])
        self.assertEqual((answer["status"], answer["mode"]), ("confirmed", "manual"))
        for field in ("point_id", "actual", "quality", "dn_m", "de_m", "dist_m", "tolerance_m"):
            self.assertIsNone(answer[field], field)
        self.assertEqual(self.points(), [])
        self.assertEqual(self.row(), [TID, "confirmed", 0, "manual", None, None, None, None])
        saved = self.file_bytes(self.progress_path())
        self.reboot()
        self.fresh_fix()
        status, retry = self.complete()
        self.assertEqual(status, 200, retry)
        self.assertEqual(retry, dict(answer, repeated=True))
        self.assertEqual(self.file_bytes(self.progress_path()), saved)
        self.assertEqual(self.points(), [])
        self.assert_error(self.confirm_target("manual"), 409, "target_not_open")
        other = self.action_body("confirm", mode="manual", record_position=False)
        other["cmd"] = "fedcba9876543210"
        self.assert_error(self.post(other), 409, "target_not_open")

    def test_default_manual_and_verified_never_bypass_position_checks(self):
        self.assert_error(self.confirm_target("manual"), 409, "no_position")
        self.assert_error(self.confirm_target("verified", record_position=False), 400, "invalid_request")
        for flag in (0, 1, None, "false", []):
            with self.subTest(flag=flag):
                self.assert_error(self.confirm_target("manual", record_position=flag), 400, "invalid_request")
        self.assert_error(self.act("skip", record_position=False), 400, "invalid_request")
        self.assertIsNone(self.row())

    def test_reopen_floors_and_generation_prevent_replaying_old_completion(self):
        self.assertEqual(self.complete()[0], 200)
        self.assertEqual(self.reopen()[0], 200)
        self.assert_error(self.complete(), 409, "target_changed")
        self.assertEqual(self.complete(expect_gen=1)[0], 200)
        self.assertEqual(self.row()[2], 1)
        self.append(stakeout_progress.restored_event(2))
        self.assertIsNone(self.row())
        self.assert_error(self.complete(expect_gen=1), 409, "target_changed")
        self.assertEqual(self.complete(expect_gen=2)[0], 200)
        self.append(stakeout_progress.set_removed_event(SET_ID, None, 3))
        self.assertEqual(self.fold().state(TID, self.points()), ("open", None, 3, None))

    def test_project_switch_and_concurrent_completion_are_rechecked(self):
        request = self.action_body("confirm", mode="manual", record_position=False)
        first, (second,) = self.race(request, ("/api/stakeout", request), hold="find")
        self.assertEqual(first[0], 200, first)
        self.assert_error(second, 409, "storage_busy")
        self.assertEqual(self.reopen()[0], 200)
        other = self.other_project()
        request["expect_gen"] = 1
        result, (switched,) = self.race(
            request, ("/api/tracking", {"action": "select_project", "project_id": other}),
            hold="find")
        self.assertEqual(switched[0], 200, switched)
        self.assertEqual(result[0], 409, result)
        self.assertIn(result[1]["error"], ("project_changed", "project_not_active"))
        self.assertEqual(self.points(), [])

    def test_compaction_preserves_command_and_null_reference(self):
        self.assertEqual(self.complete()[0], 200)
        fold = self.fold()
        for _ in range(4):
            self.append(stakeout_progress.manual_event(TID, 0, CMD))
        with mock.patch.object(stakeout_progress, "COMPACT_BYTES", 1):
            self.assertTrue(asyncio.run(self.progress._compact(fold, lambda size: True)))
        events = self.events()
        manual, = [event for event in events if event["ev"] == "manual"]
        self.assertEqual(manual, {"ev": "manual", "schema": 1, "tid": TID, "gen": 0,
                                  "cmd": CMD, "point_id": None})
        self.restart()
        self.assertEqual(self.complete()[1]["repeated"], True)

    def test_append_errors_latch_and_restart_has_only_durable_completion(self):
        for stage in ("write", "flush", "close"):
            with self.subTest(stage=stage):
                self.restart()
                # A fresh generation for each independently injected failure.
                gen = {"write": 0, "flush": 1, "close": 2}[stage]
                if gen:
                    self.append(stakeout_progress.reopen_event(TID, gen))
                with failing_append(stage):
                    self.assert_error(self.complete(expect_gen=gen), 503, "stakeout_write_uncertain")
                self.assertIsNotNone(self.store.uncertain)
                self.restart()
                row = self.row()
                self.assertEqual(row and row[1], None if stage == "write" else "confirmed")
                self.assertEqual(self.points(), [])
                self.assertEqual(self.complete(expect_gen=gen)[0], 200)

    def test_short_append_never_acknowledges_and_power_cut_recovery(self):
        for complete, cut in ((False, False), (False, True), (True, True)):
            with self.subTest(complete=complete, power_cut=cut):
                self.restart()
                if self.progress_size():
                    with _real_open(self.progress_path(), "wb") as handle:
                        handle.write(b"")
                    self.restart()

                def opened(path, mode="r", *args):
                    handle = _real_open(path, mode, *args)
                    if "a" not in mode:
                        return handle

                    class Handle:
                        def write(self, data):
                            count = len(data) if complete else len(data) // 2
                            handle.write(data[:count])
                            handle.flush()
                            if cut:
                                raise PowerCut()
                            return count

                        def close(self):
                            handle.close()
                    return Handle()

                with mock.patch("stakeout_progress.open", opened, create=True):
                    if cut:
                        with self.assertRaises(PowerCut):
                            self.complete()
                    else:
                        self.assert_error(self.complete(), 503, "stakeout_write_uncertain")
                self.restart()
                row = self.row()
                self.assertEqual(row and row[1], "confirmed" if complete else None)
                self.assertEqual(self.points(), [])
                self.assertEqual(self.complete()[0], 200)

    def test_reserve_and_http_authorization_remain_required(self):
        with mock.patch.object(web, "_stakeout_capacity", return_value=False):
            self.assert_error(self.complete(), 507, "storage_reserve")
        self.assertIsNone(self.row())
        request = json.dumps(self.action_body("confirm", mode="manual", record_position=False)).encode()
        self.assertEqual(self.call("POST", "/api/stakeout", request, cookie=False)[0], 401)
        self.assertEqual(self.call("POST", "/api/stakeout", request, csrf=False)[0], 403)
        self.assertEqual(self.points(), [])


class TestManualEventValidation(unittest.TestCase):
    def test_skip_at_new_restore_floor_replaces_older_manual_completion(self):
        fold = stakeout_progress.Fold("p", 1)
        fold.apply(stakeout_progress.manual_event(TID, 0, CMD))
        fold.apply(stakeout_progress.skip_event(TID, 0, CMD))
        self.assertEqual(fold.state(TID, []), ("confirmed", "manual", 0, None))
        fold.apply(stakeout_progress.restored_event(1))
        fold.apply(stakeout_progress.skip_event(TID, 1, CMD))
        self.assertEqual(fold.state(TID, []), ("skipped", None, 1, None))

    def test_complete_versioned_record_required_and_equal_generation_point_wins(self):
        good = stakeout_progress.manual_event(TID, 0, CMD)
        for key, value in (("schema", 2), ("schema", True), ("point_id", "point-1"),
                           ("cmd", "bad"), ("gen", True), ("tid", "bad"), ("t", -1),
                           ("coordinate", [0, 0, 0])):
            with self.subTest(key=key, value=value):
                self.assertFalse(stakeout_progress.Fold("p", 1).apply(dict(good, **{key: value})))
        for key in ("schema", "point_id", "cmd", "tid", "gen"):
            changed = dict(good)
            del changed[key]
            self.assertFalse(stakeout_progress.Fold("p", 1).apply(changed))
        self.assertEqual(stakeout_progress.derive((0, CMD), 0, None),
                         ("confirmed", "manual", 0, None))
        point = {"stakeout_gen": 0, "measurement": {"source": "stakeout_verified"}}
        self.assertEqual(stakeout_progress.derive((0, CMD), 0, point),
                         ("confirmed", "verified", 0, point))
