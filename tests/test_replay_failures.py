# SPDX-License-Identifier: AGPL-3.0-only
"""#41 review r2, B1 (R-49): journal replay is never truncated silently.

An error raised while applying a replayed event (for example a point-store
write refused at an unknown end of file) fails the load: the survey does not
become ready, the journal stays byte-identical, nothing is quarantined and no
index or checkpoint is written; the next boot retries. A scan that ends with
an unknown end of file is resolved by one measurement before the replay.
"""
from tracking_fixtures import TrackingFixture
from restore_power_cut_fixtures import fix
from fakes import FIX
import asyncio
import errno
import os
from unittest import mock

import support
import pointstore
import tracking
from storage_budget_fixtures import failing_final_stat


def snapshot(folder):
    result = {}
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), "rb") as source:
            result[name] = source.read()
    return result


class ReplayFailureTests(TrackingFixture):
    def setUp(self):
        super().setUp()
        patch = support.patch_module_global("tracking", "log")
        patch.start(); self.addCleanup(patch.stop)
        tracker = self.tracker
        tracker.create_project("Replay")
        tracker.start_line("Line", .2, fix=FIX)
        for index in range(1, 5):
            tracker.add_vertex(fix(index))
        # A journaled undo whose point-store tombstone never reached flash,
        # followed by an acknowledged asset.
        with mock.patch.object(tracker.point_store, "remove_last", return_value=False):
            tracker.undo_last()
        tracker.add_asset("tap", "After the undo", "", FIX, link_to_active_line=False)
        tracker._sync_journal(close=True); tracker.point_store.close()
        store = tracker.point_store
        self.writer_path = store._segment_path(store.segments[-1])

    def boot(self, stat=None):
        tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        if stat is None:
            tracker.initialize()
        else:
            with mock.patch.object(pointstore.os, "stat", stat), \
                    mock.patch.object(tracking.journal.os, "stat", stat):
                tracker.initialize()
        return tracker

    def assert_complete(self, tracker):
        project = tracker.projects[0]
        self.assertEqual([point["name"] for point in project["points"]], ["After the undo"])
        self.assertEqual(len(project["lines"][0]["coordinates"]), 4)
        self.assertEqual(len(list(tracker.point_store.iter_line(project["lines"][0]["id"]))), 4)

    def test_unknown_end_is_resolved_before_the_replay(self):
        tracker = self.boot(failing_final_stat(self.writer_path))
        self.assertFalse(tracker.point_store.end_unknown)
        self.assert_complete(tracker)

    def test_a_failing_resolution_fails_the_load_and_the_next_boot_loads_everything(self):
        before = snapshot(self.tmp.name)
        with self.assertRaises(Exception):
            self.boot(failing_final_stat(self.writer_path, persistent=True))
        self.assertEqual(snapshot(self.tmp.name), before)
        self.assert_complete(self.boot())

    def test_an_apply_error_fails_the_load_without_touching_the_journal(self):
        before = snapshot(self.tmp.name)
        original = tracking.Tracker._apply

        def apply(tracker, event):
            if event.get("event") == "line_started":
                raise OSError(errno.EIO, "io")
            return original(tracker, event)
        with mock.patch.object(tracking.Tracker, "_apply", apply), \
                mock.patch.object(tracking.Tracker, "_write_index") as index, \
                mock.patch.object(tracking.Tracker, "_write_checkpoint") as checkpoint:
            with self.assertRaises(Exception) as raised:
                self.boot()
        self.assertNotIsInstance(raised.exception, (ValueError, TypeError, AttributeError))
        index.assert_not_called(); checkpoint.assert_not_called()
        self.assertEqual(snapshot(self.tmp.name), before)
        self.assertFalse([name for name in before if name.endswith(".corrupt")])
        self.assert_complete(self.boot())

    def test_the_start_up_task_reports_a_failed_replay(self):
        from support import main
        from state import app
        tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        original = tracking.Tracker._apply

        def apply(tracker, event):
            if event.get("event") == "asset_added":
                raise OSError(errno.EIO, "io")
            return original(tracker, event)
        stop = asyncio.Event(); stop.set()
        with mock.patch.object(tracking.Tracker, "_apply", apply), \
                mock.patch.object(main, "tracker", tracker), \
                mock.patch.object(main, "shutdown_event", stop), \
                mock.patch.object(tracker, "run_worker", mock.AsyncMock()) as worker, \
                mock.patch.object(main, "log"), \
                mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)):
            asyncio.run(main.tracking_startup_task())
        self.assertEqual(app.stats["tracking_startup"]["state"], "error")
        self.assertEqual(app.stats["tracking_startup"]["code"], "survey_recovery_failed")
        self.assertEqual(app.stats["tracking_startup"]["cause"], "journal_replay_failed")
        self.assertIn("Journal replay failed", app.stats["tracking_startup"]["message"])
        self.assertFalse(tracker.is_loaded())
        worker.assert_not_called()
