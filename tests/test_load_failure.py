# SPDX-License-Identifier: AGPL-3.0-only
"""#134 D2: a failed survey load names its cause in the start-up status.

tracking_startup = {"state": "error", "code": "survey_recovery_failed",
"cause", "message"}. The cause is that of the first failing step in load
order; within the checkpoint selection it is point_store_behind_checkpoint
when any candidate failed its deficit check, else checkpoint_unusable.
Nothing about the failure is persisted and the start-up task keeps beating.
The restore codes stay as they are.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import errno
import json
import os
import shutil
import tempfile
import unittest
import warnings
from unittest import mock

import pointstore
import tracking
from fakes import FIX
from restore_power_cut_fixtures import close, fix
from maintenance_fixtures import (assert_load_fails_cleanly, compaction_survey, failing_boot,
                                  file_snapshot, incident_state, recovery_prefix_class,
                                  require_littlefs, survey_of)

CODE = "survey_recovery_failed"


def startup(path, *patches, beats=1):
    """Run main.tracking_startup_task on a fresh tracker for path.

    Returns (tracking_startup, heartbeats after the failure, tracker); the
    shutdown event is set after the beats-th of those heartbeats."""
    from support import main
    from state import app
    tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
    stop, beaten = asyncio.Event(), []

    def beat(name):
        # Only the beats of the failed start-up task, after its error status.
        if name == "tracking" and app.stats["tracking_startup"].get("state") == "error":
            beaten.append(name)
            if len(beaten) >= beats: stop.set()

    async def sleep(seconds):
        await asyncio.sleep(0)
    with mock.patch.object(main, "tracker", tracker), \
            mock.patch.object(main, "shutdown_event", stop), \
            mock.patch.object(main, "log"), \
            mock.patch.object(app, "beat", beat), \
            mock.patch.object(tracker, "run_worker", mock.AsyncMock()), \
            mock.patch("uasyncio.sleep", sleep):
        for patch in patches: patch.start()
        try: asyncio.run(main.tracking_startup_task())
        finally:
            for patch in reversed(patches): patch.stop()
    return dict(app.stats["tracking_startup"]), len(beaten), tracker


class LoadFailureFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-load-failure-")
        self.addCleanup(self.tmp.cleanup)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        self.path = os.path.join(self.tmp.name, "survey")

    def build(self, builder):
        tracker = tracking.Tracker(self.path)
        try: return builder(tracker)
        finally: close(tracker)

    def failed(self, cause, *patches):
        state, _beats, tracker = startup(self.path, *patches)
        self.addCleanup(close, tracker)
        self.assertEqual((state["state"], state["code"], state.get("cause")),
                         ("error", CODE, cause), state)
        self.assertFalse(tracker.is_loaded())
        return state

    def checkpoint_rows(self, suffix=""):
        with open(self.path + ".checkpoint.json" + suffix) as source:
            return [json.loads(raw) for raw in source]

    def write_rows(self, rows, suffix=""):
        with open(self.path + ".checkpoint.json" + suffix, "w") as target:
            target.write("".join(json.dumps(row) + "\n" for row in rows))



class LoadFailureCauseTests(LoadFailureFixture):
    def test_incident_state_fails_with_point_store_behind_checkpoint(self):
        self.build(incident_state)
        state = self.failed("point_store_behind_checkpoint")
        self.assertIn("No usable survey checkpoint", state["message"])
        self.assertEqual(sorted(state), ["cause", "code", "message", "state"])

    def test_unusable_candidates_without_deficit_fail_with_checkpoint_unusable(self):
        self.build(compaction_survey)
        rows = self.checkpoint_rows()
        self.write_rows(rows[:-1])                     # no footer: the load skips it
        state = self.failed("checkpoint_unusable")
        self.assertIn("No usable survey checkpoint", state["message"])

    def test_invalid_history_marker_fails_with_history_marker_invalid(self):
        self.build(compaction_survey)
        with open(self.path + ".journal-history.json", "w") as target: target.write("{")
        state = self.failed("history_marker_invalid")
        self.assertIn("journal completeness marker", state["message"])

    def test_replay_error_fails_with_journal_replay_failed(self):
        self.build(compaction_survey)
        original = tracking.Tracker._apply

        def apply(tracker, event):
            if event.get("event") == "project_deleted":
                raise OSError(errno.EIO, "io")
            return original(tracker, event)
        state = self.failed("journal_replay_failed",
                            mock.patch.object(tracking.Tracker, "_apply", apply))
        self.assertIn("Journal replay failed", state["message"])

    def test_cause_is_that_of_the_first_failing_step(self):
        # The selection fails before the replay would.
        self.build(incident_state)
        def apply(tracker, event):
            raise OSError(errno.EIO, "io")
        self.failed("point_store_behind_checkpoint",
                    mock.patch.object(tracking.Tracker, "_apply", apply))
        # An unusable main candidate and a .previous behind the point store: behind.
        shutil.copy(self.path + ".checkpoint.json", self.path + ".checkpoint.json.previous")
        self.write_rows(self.checkpoint_rows()[:-1])
        self.failed("point_store_behind_checkpoint")
        # A history marker that cannot be read comes first.
        with open(self.path + ".journal-history.json", "w") as target: target.write("[")
        self.failed("history_marker_invalid")

    def test_unreadable_candidate_after_a_deficit_is_behind(self):
        self.build(incident_state)
        shutil.copy(self.path + ".checkpoint.json", self.path + ".checkpoint.json.tmp")
        real_open, unreadable = open, self.path + ".checkpoint.json.tmp"

        def failing_open(path, mode="r", *args, **kwargs):
            if path == unreadable: raise OSError(errno.EIO, "io", path)
            return real_open(path, mode, *args, **kwargs)
        state = self.failed("point_store_behind_checkpoint",
                            support.patch_module_global("tracking", "open", failing_open,
                                                        create=True))
        self.assertIn("Cannot read survey checkpoint", state["message"])

    def test_private_format_fails_with_journal_unsupported_format_and_the_old_message(self):
        message = "Unsupported private survey journal format; files retained."
        project = {"id": "private-project", "name": "Private", "lines": [], "points": []}
        for checkpoint in (True, False):
            with self.subTest(checkpoint=checkpoint):
                for name in os.listdir(self.tmp.name):
                    os.remove(os.path.join(self.tmp.name, name))
                order, segment = 1, 1
                if checkpoint:
                    # Replayed after a checkpoint, or read by the origin proof of
                    # an unmarked store; both keep the rejection and its message.
                    def builder(tracker):
                        tracker.create_project("Public")
                        tracker.compact()
                        return tracker._event_sequence + 1, tracker._segment_number
                    order, segment = self.build(builder)
                with open(self.path + ".segment-%06d.jsonl" % segment, "w") as target:
                    target.write(json.dumps({"schema_version": 3, "event": "project_created",
                                             "project": project, "order": order}) + "\n")
                state = self.failed("journal_unsupported_format")
                self.assertEqual(state["message"], message)

    def test_startup_task_reports_code_cause_and_message_and_keeps_beating(self):
        self.build(incident_state)
        state, beats, tracker = startup(self.path, beats=5)
        self.addCleanup(close, tracker)
        self.assertEqual(beats, 5)
        self.assertEqual(state, {"state": "error", "code": CODE,
                                 "cause": "point_store_behind_checkpoint",
                                 "message": state["message"]})
        self.assertTrue(state["message"].startswith("No usable survey checkpoint"))

    def test_unexpected_exception_reports_cause_unexpected(self):
        self.build(compaction_survey)
        state = self.failed("unexpected", mock.patch.object(
            tracking.Tracker, "_refresh_summaries_steps", side_effect=RuntimeError("bug")))
        self.assertEqual(state["message"], "bug")

    def test_point_store_read_error_reports_point_store_unreadable(self):
        self.build(compaction_survey)
        self.failed("point_store_unreadable", mock.patch.object(
            pointstore.FlashPointStore, "load_async", side_effect=OSError(errno.EIO, "io")))

    def test_restore_codes_are_unchanged(self):
        self.build(compaction_survey)
        with open(self.path + ".restore.commit.json", "w") as target: target.write("{")
        for _boot in range(2):
            state, _beats, tracker = startup(self.path)
            close(tracker)
            self.assertEqual(sorted(state), ["code", "message", "state"])
            self.assertEqual((state["state"], state["code"]),
                             ("error", "restore_commit_unreadable"))



class StartupFieldTests(unittest.TestCase):
    """The live frames keep the start-up fields they always had; whatever the
    load reports beyond them (cause, yield_ms) is in /status only."""
    ESTABLISHED = ("state", "code", "message", "duration_ms")

    def frames(self, startup):
        from support import web
        from live_snapshot_fixtures import _live_body, _status_body, contract_env
        with contract_env():
            web.app.stats["tracking_startup"] = startup
            sse = web.ui_live_snapshot(sse=True)["tracking_startup"]
            live = _live_body()["tracking_startup"]
            status = _status_body()["stats"]["tracking_startup"]
        return sse, live, status

    def test_error_state_live_frame_keeps_the_established_start_up_fields(self):
        startup = {"state": "error", "code": CODE, "cause": "point_store_behind_checkpoint",
                   "message": "No usable survey checkpoint."}
        sse, live, status = self.frames(dict(startup))
        established = dict((key, startup[key]) for key in self.ESTABLISHED if key in startup)
        self.assertEqual(sse, established)
        self.assertEqual(live, established)
        self.assertEqual(status, startup)

    def test_ready_live_frame_keeps_the_established_start_up_fields(self):
        startup = {"state": "ready", "duration_ms": 1200, "yield_ms": 300}
        sse, live, status = self.frames(dict(startup))
        self.assertEqual(sse, {"state": "ready", "duration_ms": 1200})
        self.assertEqual(live, {"state": "ready", "duration_ms": 1200})
        self.assertEqual(status, startup)


class YieldTimeTests(LoadFailureFixture):
    def test_yield_time_is_reported_separately(self):
        import sys
        from support import main
        from state import app
        self.build(compaction_survey)
        clock, runner = [1000], []

        async def sleep_ms(ms):
            if sys._getframe(1).f_code.co_name == "_run_steps_async":
                runner.append(ms)
            clock[0] += ms
            await asyncio.sleep(0)
        tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, tracker)
        with mock.patch.object(main.time, "ticks_ms", lambda: clock[0]), \
                mock.patch.object(tracking.core.time, "ticks_ms", lambda: clock[0]), \
                mock.patch("uasyncio.sleep_ms", sleep_ms), \
                mock.patch.object(main, "tracker", tracker), \
                mock.patch.object(main, "log"), \
                mock.patch.object(tracker, "run_worker", mock.AsyncMock()):
            asyncio.run(main.tracking_startup_task())
        startup = app.stats["tracking_startup"]
        self.assertEqual(sorted(startup), ["duration_ms", "state", "yield_ms"])
        self.assertEqual(startup["state"], "ready")
        # The runner's waits during the load, a part of the whole start-up.
        self.assertTrue(runner)
        self.assertEqual(startup["yield_ms"], sum(runner))
        self.assertLess(startup["yield_ms"], startup["duration_ms"])


class LoadFailureWriteTests(LoadFailureFixture):
    """#138 D3: S1 no survey mutation after detection, S2 names and bytes kept
    except the enumerated recovery prefix, S3 the next boot is identical."""
    # The incident boot's calls: the restore self-rename probe (a) and the
    # index recovery's discards of absent .tmp/.previous candidates (f).
    INCIDENT_PREFIX = ("a", "f")

    def incident(self):
        tracker = tracking.Tracker(self.path)
        try:
            before = incident_state(tracker)
            expected = survey_of(tracker)
        finally: close(tracker)
        return before, expected

    def test_failing_load_performs_no_survey_mutation_after_detection(self):
        self.incident()
        result = failing_boot(self.path)
        self.assertEqual(result["state"]["cause"], "point_store_behind_checkpoint")
        self.assertTrue(result["collected"])
        self.assertIsNotNone(result["detected"])
        self.assertTrue(result["trace"][:result["detected"]])     # the prefix ran before
        self.assertEqual(result["trace"][result["detected"]:], [])
        self.assertEqual(result["end"], result["detected"])
        # Nothing is open, so even a finalised tracker writes nothing.
        self.assertEqual(result["finalised"], [])

    def test_incident_boot_changes_no_names_or_bytes_beyond_the_self_rename_probe(self):
        self.incident()
        before = file_snapshot(self.tmp.name)
        result = failing_boot(self.path)
        self.assertEqual(file_snapshot(self.tmp.name), before)
        classes = [recovery_prefix_class(self.path, entry) for entry in result["trace"]]
        self.assertEqual(sorted(set(classes)), ["a", "f"])
        for entry, letter in zip(result["trace"], classes):
            if letter == "a":
                self.assertEqual(entry[1], entry[2])              # a rename onto itself
            else:
                self.assertEqual(entry[0], "remove")               # of an absent candidate
                self.assertNotIn(os.path.basename(entry[1]), before)

    def test_second_failing_boot_is_identical(self):
        self.incident()
        first, second = assert_load_fails_cleanly(
            self, self.path, "point_store_behind_checkpoint", self.INCIDENT_PREFIX)
        self.assertEqual(first["state"], second["state"])
        self.assertEqual(first["trace"], second["trace"])

    def test_repaired_incident_store_loads_to_the_pre_incident_inventory(self):
        before, expected = self.incident()
        manifest = os.path.basename(self.path) + ".points-v1.jsonl.segments.json"

        def repair(folder):
            # The dropped segments and the pre-incident manifest naming them.
            now = file_snapshot(folder)
            for name, data in before.items():
                if name not in now or name == manifest:
                    with open(os.path.join(folder, name), "wb") as target: target.write(data)
        assert_load_fails_cleanly(self, self.path, "point_store_behind_checkpoint",
                                  self.INCIDENT_PREFIX, repair=repair, expected=expected)
        self.assertEqual([project["name"] for project in expected["projects"]], ["Keep"])

    def test_replay_failure_after_a_durable_tombstone_retries_to_the_same_survey(self):
        def builder(tracker):
            tracker.create_project("Replay")
            tracker.start_line("Line", .2, fix=FIX)
            for index in range(1, 5): tracker.add_vertex(fix(index))
            # A journaled undo whose tombstone never reached flash, then an
            # acknowledged asset: the replay writes the tombstone (prefix h).
            with mock.patch.object(tracker.point_store, "remove_last", return_value=False):
                tracker.undo_last()
            tracker.add_asset("tap", "After the undo", "", FIX, link_to_active_line=False)
        self.build(builder)
        clean = os.path.join(self.tmp.name, "clean")
        shutil.copytree(self.tmp.name, clean, ignore=shutil.ignore_patterns("clean"))
        original = tracking.Tracker._apply

        def apply(tracker, event):
            if event.get("event") == "asset_added":
                raise OSError(errno.EIO, "io")
            return original(tracker, event)
        before = file_snapshot(self.tmp.name)
        failed = failing_boot(self.path, mock.patch.object(tracking.Tracker, "_apply", apply))
        self.assertEqual(failed["state"]["cause"], "journal_replay_failed")
        self.assertEqual(failed["trace"][failed["detected"]:], [])
        # A finaliser (only a soft reset runs one on the device, P8) closes the
        # synced point-store writer of the replayed tombstone: no byte changes.
        # On the host the file object may be finalised first, without a trace.
        self.assertTrue(failed["collected"])
        self.assertIn([(entry[0], recovery_prefix_class(self.path, entry))
                       for entry in failed["finalised"]], ([], [("close", "h")]))
        classes = set(recovery_prefix_class(self.path, entry) for entry in failed["trace"])
        self.assertEqual(classes, {"a", "h"})
        changed = sorted(name for name, data in file_snapshot(self.tmp.name).items()
                         if before.get(name) != data or name not in before)
        self.assertEqual(sorted(set(before) - set(file_snapshot(self.tmp.name))), [])
        self.assertTrue(changed and all(name.endswith(".pjs") for name in changed), changed)
        after_failure = file_snapshot(self.tmp.name)
        retried = tracking.Tracker(self.path)
        reference = tracking.Tracker(os.path.join(clean, "survey"))
        try:
            self.assertEqual(survey_of(retried), survey_of(reference))
            self.assertEqual([point["name"] for point in retried.projects[0]["points"]],
                             ["After the undo"])
        finally: close(retried); close(reference)
        # The clean boot wrote the same records: the retry is idempotent.
        clean_files = file_snapshot(clean)
        self.assertEqual(dict((name, clean_files[name]) for name in changed),
                         dict((name, after_failure[name]) for name in changed))

    def test_no_sweep_index_write_or_staged_removal_after_a_failed_load(self):
        self.incident()
        spies = [mock.patch.object(tracking.Tracker, name, side_effect=AssertionError(name))
                 for name in ("_write_index", "_remove_unreferenced_points_steps",
                              "_load_archives_at_start", "_write_checkpoint")]
        spies.append(mock.patch.object(pointstore.FlashPointStore, "remove_unreferenced_steps",
                                       side_effect=AssertionError("sweep")))
        result = failing_boot(self.path, *spies)
        self.assertEqual(result["state"]["cause"], "point_store_behind_checkpoint")
        self.assertFalse([entry for entry in result["trace"] if ".staged" in entry[1]])
        self.assertFalse([entry for entry in result["trace"] if entry[0] != "rename" and
                          recovery_prefix_class(self.path, entry) not in ("f",)])


class LittleFsLoadFailureTests(unittest.TestCase):
    """The incident state on a LittleFS image fails the same way twice (block level).

    Never skipped where the durability gate applies: without littlefs-python
    this fails, except in a frontend lane outside CI (test_littlefs_preflight)."""

    def setUp(self):
        require_littlefs(self)
        import lfs_image
        self.lfs_image = lfs_image
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)

    def test_incident_state_on_littlefs_fails_cleanly_twice(self):
        with self.lfs_image.Volume() as volume:
            tracker = tracking.Tracker("survey")
            try: incident_state(tracker)
            finally: close(tracker)
            image = volume.image()
        states = []
        for boot in range(2):
            volume = self.lfs_image.Volume(image)
            with volume:
                before = file_snapshot("")
                writes = lambda: volume.context.progs + volume.context.erases
                result = failing_boot("survey", mark=writes)
                self.assertEqual(file_snapshot(""), before, "boot %d" % (boot + 1))
            self.assertEqual(result["state"]["cause"], "point_store_behind_checkpoint")
            self.assertTrue(result["collected"])
            # S1 at block level: no program or erase after the failure.
            self.assertEqual(result["end"], result["detected"], "boot %d" % (boot + 1))
            self.assertEqual(result["finalised"], 0, "boot %d" % (boot + 1))
            states.append(result["state"])
            image = volume.image()
        self.assertEqual(states[0], states[1])


if __name__ == "__main__":
    unittest.main()
