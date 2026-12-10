# SPDX-License-Identifier: AGPL-3.0-only
"""Stakeout confirmations, undo and survey persistence contracts."""
from tracking_fixtures import (
    TrackingFixture,
    STAKEOUT_CMD,
    STAKEOUT_ONLY,
    STAKEOUT_TID,
    StakeoutTrackerCase,
    _Sink,
    stakeout_confirmation,
    tracking_progress_limit
)
from fakes import FIX
import asyncio
import json
import os
import copy
from unittest import mock
import tracking

class TestStakeoutPoint(StakeoutTrackerCase):
    def test_verified_point_carries_target_generation_and_command(self):
        self.tracker.create_project("Stakeout")
        point = self.add_stakeout()
        self.assertEqual(point["object_type"], "stakeout")
        self.assertEqual(point["name"], "Line A / P001")
        self.assertEqual(point["stakeout_tid"], STAKEOUT_TID)
        self.assertEqual(point["stakeout_gen"], 2)
        self.assertEqual(point["stakeout_cmd"], STAKEOUT_CMD)
        self.assertEqual(point["stakeout_tolerance_m"], 0.1)
        self.assertEqual((point["stakeout_dn_m"], point["stakeout_de_m"], point["stakeout_dist_m"]),
                         (0.012, -0.004, 0.013))
        self.assertEqual(point["measurement"]["source"], "stakeout_verified")
        self.assertTrue(point["measurement"]["quality"]["accepted"])
        self.assertIsNone(point["line_id"])
        self.assertEqual(point["coordinate"], [FIX["lon_e8"], FIX["lat_e8"], FIX["alt_mm"]])
        self.assertEqual(self.tracker._project()["points"][-1], point)

    def test_manual_point_keeps_a_rejected_fix_honestly(self):
        self.tracker.create_project("Manual")
        rejected = dict(FIX, qual=1, fix_status_text="GPS")
        point = self.add_stakeout(rejected, mode="manual", tolerance_m=None)
        self.assertIs(point["measurement"]["quality"]["accepted"], False)
        self.assertEqual(point["measurement"]["source"], "stakeout_manual")
        self.assertIsNone(point["stakeout_tolerance_m"])
        before = (self.tracker.event_sequence, self.tracker.feature_count())
        with self.assertRaises(tracking.MeasurementRejected):
            self.add_stakeout(rejected, gen=3)
        self.assertEqual((self.tracker.event_sequence, self.tracker.feature_count()), before)

    def test_stakeout_type_needs_a_confirmation(self):
        self.tracker.create_project("Refused")
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        before = (self.tracker.event_sequence, self.tracker.feature_count(),
                  [point["id"] for point in self.tracker._project()["points"]])
        cases = [("stakeout", None), ("valve", stakeout_confirmation()),
                 ("stakeout", "verified"),
                 ("stakeout", stakeout_confirmation(gen=-1)),
                 ("stakeout", stakeout_confirmation(gen=True)),
                 ("stakeout", stakeout_confirmation(gen="1")),
                 ("stakeout", stakeout_confirmation(gen=tracking_progress_limit())),
                 ("stakeout", stakeout_confirmation(mode="x")),
                 ("stakeout", stakeout_confirmation(tid=7)),
                 ("stakeout", stakeout_confirmation(cmd="0123456789ABCDEF")),
                 ("stakeout", stakeout_confirmation(dist_m=-0.1))]
        for object_type, confirmation in cases:
            with self.subTest(object_type=object_type, confirmation=confirmation):
                with self.assertRaisesRegex(ValueError, STAKEOUT_ONLY):
                    self.tracker.add_asset(object_type, "P", "", FIX, False, confirmation)
                self.assertEqual((self.tracker.event_sequence, self.tracker.feature_count(),
                                  [point["id"] for point in self.tracker._project()["points"]]),
                                 before)
        # A linked stakeout point fails the field check (line_id must be None).
        self.tracker.start_line("L", 0, fix=FIX)
        sequence = self.tracker.event_sequence
        with self.assertRaisesRegex(ValueError, STAKEOUT_ONLY):
            self.tracker.add_asset("stakeout", "P", "", FIX, True, stakeout_confirmation())
        self.assertEqual(self.tracker.event_sequence, sequence)

    def test_tracking_post_refuses_a_stakeout_object_point(self):
        import measurement
        from support import web
        self.tracker.create_project("Dispatcher")
        count = self.tracker.feature_count()
        raw = _Sink()
        writer = web._HttpAnswer(raw)
        payload = {"action": "add_asset", "object_type": "stakeout", "name": "P"}

        async def run():
            try:
                await web._handle_tracking_request(
                    writer, "/api/tracking", "POST", "", json.dumps(payload).encode(), False, {})
            except Exception as error:
                await web._answer_failure(writer, error)
        with mock.patch.object(web, "tracker", self.tracker), \
                mock.patch.object(web, "_admin_allowed", return_value=True), \
                mock.patch.object(web, "log"), \
                mock.patch.object(measurement.measurement_session, "collect",
                                  mock.AsyncMock(return_value=dict(FIX))):
            asyncio.run(run())
        header, body = bytes(raw.buf).split(b"\r\n\r\n", 1)
        self.assertIn(b"400 Bad Request", header.split(b"\r\n", 1)[0])
        self.assertEqual(json.loads(body)["message"],
                         "Stakeout points come only from a stakeout confirmation.")
        self.assertEqual(self.tracker.feature_count(), count)

    def test_stakeout_fields_survive_reload_checkpoint_backup_and_archive(self):
        project = self.tracker.create_project("Durable")
        point = self.add_stakeout()
        expected = self.stakeout_fields(point)
        reloaded = self.reopen(self.tracker)
        self.assertEqual(self.stakeout_fields(self.find_point(reloaded, point["id"])), expected)
        reloaded.compact()
        reloaded = self.reopen(reloaded)
        self.assertEqual(self.stakeout_fields(self.find_point(reloaded, point["id"])), expected)
        tracking.validate_backup(reloaded.backup())
        fresh = self.open_tracker(os.path.join(self.tmp.name, "fresh.jsonl"))
        fresh.restore_ndjson(list(reloaded.iter_backup_ndjson()))
        self.assertEqual(self.stakeout_fields(self.find_point(fresh, point["id"])), expected)
        archived = reloaded.archive_project(project["id"])
        self.assertEqual(reloaded.projects, [])
        reloaded.reactivate_archive(archived["id"])
        self.assertEqual(self.stakeout_fields(self.find_point(reloaded, point["id"])), expected)


class TestStakeoutBackupValidation(StakeoutTrackerCase):
    def strip_integrity(self, rows):
        return [row for row in rows if json.loads(row).get("record") != "integrity"]

    def test_restore_refuses_invalid_stakeout_points(self):
        self.tracker.create_project("Backup")
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        point = self.add_stakeout()
        payload = self.tracker.backup()
        rows = list(self.tracker.iter_backup_ndjson())
        target = self.open_tracker(os.path.join(self.tmp.name, "target.jsonl"))
        target.restore(copy.deepcopy(payload))
        self.assertEqual(self.stakeout_fields(self.find_point(target, point["id"])),
                         self.stakeout_fields(point))
        before = (target.feature_count(),
                  [item["id"] for project in target.projects for item in project["points"]])

        def remove(key):
            return lambda item: item.pop(key)

        def assign(key, value):
            return lambda item: item.__setitem__(key, value)
        cases = [("no tid", remove("stakeout_tid")), ("gen text", assign("stakeout_gen", "0")),
                 ("gen bool", assign("stakeout_gen", True)), ("gen negative", assign("stakeout_gen", -1)),
                 ("tid leading zero", assign("stakeout_tid", "so-3a4739b9/1/01")),
                 ("no source", lambda item: item["measurement"].pop("source")),
                 ("survey source", lambda item: item["measurement"].__setitem__("source", "survey"))]
        for label, change in cases:
            with self.subTest(case=label):
                bad = copy.deepcopy(payload)
                stored = next(item for item in bad["projects"][0]["points"]
                              if item["id"] == point["id"])
                change(stored)
                with self.assertRaisesRegex(ValueError, "^A stakeout point is invalid\\.$"):
                    tracking.validate_backup(bad)
                with self.assertRaisesRegex(ValueError, "^A stakeout point is invalid\\.$"):
                    target.restore(bad)
                lines = []
                for raw in self.strip_integrity(rows):
                    value = json.loads(raw)
                    if value.get("record") == "asset" and value["point"]["id"] == point["id"]:
                        change(value["point"])
                        raw = json.dumps(value) + "\n"
                    lines.append(raw)
                text = TrackingFixture._with_integrity(lines)
                with self.assertRaisesRegex(ValueError, "^A stakeout point is invalid\\.$"):
                    target.restore_ndjson(text.splitlines(keepends=True))
                self.assertEqual((target.feature_count(),
                                  [item["id"] for project in target.projects
                                   for item in project["points"]]), before)


class TestUndoCandidate(StakeoutTrackerCase):
    def test_candidate_is_public(self):
        self.assertIsNone(self.tracker.undo_candidate())
        self.tracker.create_project("Undo")
        self.assertIsNone(self.tracker.undo_candidate())
        point = self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        candidate = self.tracker.undo_candidate()
        self.assertEqual((candidate["kind"], candidate["feature_id"]), ("asset", point["id"]))
        self.assertEqual(candidate, self.tracker.live_status()["undo_candidate"])
        stakeout_point = self.add_stakeout()
        self.assertEqual(self.tracker.undo_candidate()["feature_id"], stakeout_point["id"])


class TestEventSequence(StakeoutTrackerCase):
    def test_sequence_grows_only_with_an_append(self):
        self.tracker.create_project("Sequence")
        start = self.tracker.event_sequence
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        self.assertEqual(self.tracker.event_sequence, start + 1)
        self.add_stakeout()
        self.assertEqual(self.tracker.event_sequence, start + 2)
        with self.assertRaises(AttributeError):
            self.tracker.event_sequence = 0
        sequence = self.tracker.event_sequence
        low = {"free_flash_bytes": 100, "required_flash_reserve_bytes": 100,
               "estimated_temporary_bytes": 1, "writable": False}
        with mock.patch.object(self.tracker, "feature_limit", return_value=0):
            with self.assertRaisesRegex(ValueError, "Tracking point limit reached."):
                self.tracker.add_asset("tap", "T", "", FIX, False)
        with self.assertRaisesRegex(ValueError, "Unknown object type."):
            self.tracker.add_asset("pipe", "T", "", FIX, False)
        with self.assertRaises(tracking.MeasurementRejected):
            self.tracker.add_asset("tap", "T", "", dict(FIX, qual=1, fix_status_text="GPS"), False)
        with mock.patch.object(self.tracker, "storage_capacity", return_value=low):
            with self.assertRaises(tracking.StorageReserveError):
                self.tracker.add_asset("tap", "T", "", FIX, False)
            with self.assertRaises(tracking.StorageReserveError):
                self.add_stakeout(gen=3)
        with self.assertRaisesRegex(ValueError, STAKEOUT_ONLY):
            self.add_stakeout(gen=-1)
        self.assertEqual(self.tracker.event_sequence, sequence)
        with mock.patch.object(tracking.Tracker, "_write_journal_event",
                               side_effect=OSError(28, "no space")):
            with self.assertRaises(OSError):
                self.add_stakeout(gen=4)
        self.assertEqual(self.tracker.event_sequence, sequence + 1)


class TestRestorePublishHook(StakeoutTrackerCase):
    def setUp(self):
        super().setUp()
        self.tracker.create_project("Restore")
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        self.ndjson = list(self.tracker.iter_backup_ndjson())
        self.payload = self.tracker.backup()
        self.target = self.open_tracker(os.path.join(self.tmp.name, "target.jsonl"))
        self.target.create_project("Before")
        self.target.add_asset("valve", "V", "", FIX, link_to_active_line=False)
        self.calls = []
        real = self.target._write_restore_commit

        def commit(staging, *attempt):
            self.calls.append("commit")
            return real(staging, *attempt)
        patcher = mock.patch.object(self.target, "_write_restore_commit", side_effect=commit)
        patcher.start()
        self.addCleanup(patcher.stop)

    def survey(self, tracker):
        return (tracker.feature_count(),
                [(project["name"], [point["id"] for point in project["points"]])
                 for project in tracker.projects])

    def hook(self, fail=False):
        def steps():
            self.calls.append(("hook", self.target._restore_published()))
            yield None
            self.calls.append("step")
            if fail:
                raise OSError(5, "io")
            yield None
            self.calls.append("end")
        return steps

    def test_hook_runs_between_verification_and_publication(self):
        self.target.before_restore_publish = self.hook()
        self.target.restore_ndjson(list(self.ndjson))
        self.assertEqual(self.calls, [("hook", False), "step", "end", "commit"])
        self.assertEqual(self.survey(self.target), self.survey(self.tracker))
        self.calls[:] = []
        asyncio.run(self.target.restore_async(copy.deepcopy(self.payload)))
        self.assertEqual(self.calls, [("hook", False), "step", "end", "commit"])

    def test_a_failing_hook_publishes_nothing(self):
        before = self.survey(self.target)
        self.target.before_restore_publish = self.hook(fail=True)
        with self.assertRaises(OSError):
            self.target.restore_ndjson(list(self.ndjson))
        self.assertEqual(self.calls, [("hook", False), "step"])
        self.assertFalse(self.target._restore_published())
        self.assertEqual(self.target._restore_staging_files(), [])
        self.assertEqual(self.survey(self.target), before)
        reloaded = self.reopen(self.target)
        self.assertEqual(self.survey(reloaded), before)

    def test_an_invalid_backup_never_calls_the_hook(self):
        self.target.before_restore_publish = self.hook()
        rows = [json.loads(raw) for raw in self.ndjson]
        rows[-1]["content_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.target.restore_ndjson([json.dumps(row) + "\n" for row in rows])
        self.assertEqual(self.calls, [])

    def test_without_a_hook_restore_works_as_before(self):
        self.assertIsNone(self.target.before_restore_publish)
        self.target.restore_ndjson(list(self.ndjson))
        self.assertEqual(self.calls, ["commit"])
        self.assertEqual(self.survey(self.target), self.survey(self.tracker))
        self.assertIsNone(self.target.before_restore_publish)


class TestArchiveExtra(StakeoutTrackerCase):
    def archive(self, name, extra=None):
        project = self.tracker.create_project(name)
        self.tracker.add_asset("tap", "T", "", FIX, link_to_active_line=False)
        if extra is None:
            return asyncio.run(self.tracker.archive_project_async(project["id"]))
        return asyncio.run(self.tracker.archive_project_async(project["id"], extra))

    def test_archive_metadata_takes_the_stakeout_flag(self):
        flagged = self.archive("Flagged", {"stakeout_data": True})
        self.assertIs(flagged["stakeout_data"], True)
        self.assertIs(self.tracker.archives[-1]["stakeout_data"], True)
        cleared = self.archive("Cleared", {"stakeout_data": False})
        self.assertIs(self.tracker.archives[-1]["stakeout_data"], False)
        plain = self.archive("Plain")
        self.assertNotIn("stakeout_data", self.tracker.archives[-1])
        other = self.archive("Other", {"x": 1})
        self.assertNotIn("x", self.tracker.archives[-1])
        self.assertNotIn("stakeout_data", self.tracker.archives[-1])
        reloaded = self.reopen(self.tracker)
        by_id = dict((item["id"], item) for item in reloaded.archives)
        self.assertIs(by_id[flagged["id"]]["stakeout_data"], True)
        self.assertIs(by_id[cleared["id"]]["stakeout_data"], False)
        self.assertNotIn("stakeout_data", by_id[plain["id"]])
        self.assertNotIn("x", by_id[other["id"]])
