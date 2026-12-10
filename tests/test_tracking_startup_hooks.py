# SPDX-License-Identifier: AGPL-3.0-only
"""Tracking StartupHook contracts."""
from host_fakes import temporary_directory
import asyncio
import os
import shutil
import unittest
from unittest import mock
import support
import tracking

class TestStartupHook(unittest.IsolatedAsyncioTestCase):
    """initialize_async awaits an optional hook before the survey is loaded."""

    def setUp(self):
        self.folder = temporary_directory(self, prefix="tracking-hook-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        first = tracking.Tracker(os.path.join(self.folder, "survey"))
        self.project_id = first.create_project("Hook")["id"]
        first._sync_journal(close=True)
        first.point_store.close()

    def tracker(self):
        tracker = tracking.Tracker(os.path.join(self.folder, "survey"), autoload=False,
                                   point_store_autoload=False)
        self.addCleanup(tracker.point_store.close)
        self.addCleanup(tracker._sync_journal, True)
        return tracker

    async def test_the_hook_runs_on_the_loaded_survey_before_it_counts_as_loaded(self):
        tracker, seen = self.tracker(), []

        async def hook(given):
            seen.append((given is tracker, given.is_loaded(),
                         [project["id"] for project in given.projects],
                         list(given.archives)))
            await asyncio.sleep(0)
            seen.append(given.is_loaded())

        with mock.patch.object(tracker, "_load_archives",
                               side_effect=lambda: setattr(tracker, "archives", ["a"])):
            self.assertIs(await tracker.initialize_async(hook), tracker)
        self.assertEqual(seen, [(True, False, [self.project_id], ["a"]), False])
        self.assertTrue(tracker.is_loaded())

    async def test_hook_errors_are_logged_and_never_prevent_loading(self):
        for error in (OSError(5, "io"), ValueError("bad"), MemoryError()):
            with self.subTest(error=type(error).__name__):
                tracker = self.tracker()

                async def hook(given):
                    raise error

                with support.patch_module_global("tracking", "log") as log:
                    await tracker.initialize_async(hook)
                self.assertTrue(tracker.is_loaded())
                self.assertEqual(log.call_args[0][:2], ("WARN", "TRACK"))
        tracker = self.tracker()
        await tracker.initialize_async()
        self.assertTrue(tracker.is_loaded())

    async def test_the_hook_does_not_run_when_the_recovery_fails(self):
        tracker = self.tracker()
        hook = mock.AsyncMock()
        with mock.patch.object(tracker, "_load_steps", side_effect=OSError(5, "io")):
            with self.assertRaises(OSError):
                await tracker.initialize_async(hook)
        hook.assert_not_called()
        self.assertFalse(tracker.is_loaded())

        def failing_recovery():
            raise OSError(5, "io")
            yield None

        tracker = self.tracker()
        with mock.patch.object(tracker, "_recover_restore_steps", failing_recovery):
            with self.assertRaises(OSError):
                await tracker.initialize_async(hook)
        hook.assert_not_called()
        self.assertFalse(tracker.is_loaded())

    def test_check_deletable_is_the_precondition_of_delete_project(self):
        tracker = tracking.Tracker(os.path.join(self.folder, "survey"))
        self.addCleanup(tracker.point_store.close)
        self.addCleanup(tracker._sync_journal, True)
        with self.assertRaisesRegex(ValueError, "Project not found"):
            tracker.check_deletable("project-none")
        tracker.check_deletable(self.project_id)
        tracker.select_project(self.project_id)
        tracker.start_line("Line", 1, {}, None, "route")
        with self.assertRaisesRegex(ValueError, "Finish the active line"):
            tracker.check_deletable(self.project_id)
        with self.assertRaisesRegex(ValueError, "Finish the active line"):
            tracker.delete_project(self.project_id)
