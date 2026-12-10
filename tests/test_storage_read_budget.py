# SPDX-License-Identifier: AGPL-3.0-only
"""#41: LittleFS read budget of project actions and status() on a crowded root.

On the device the cost of a storage call grows with its block-device read
calls (§1, finding 4). The synthetic root of storage_budget_fixtures has about
as many entries as the device root; these tests count the reads of the real
LittleFS C library through lfs_image.Volume.
"""
import unittest
import warnings

import support
from support import state  # noqa: F401 - MicroPython compatibility
from restore_power_cut_fixtures import littlefs

INDEX_READS_MIN = 3000
ACTION_READS_MAX = 1000
STATUS_READS_MAX = 50


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class StorageReadBudgetTests(unittest.TestCase):
    def setUp(self):
        import lfs_image
        import storage_budget_fixtures as fixtures
        self.fixtures = fixtures
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        patch = support.patch_module_global("tracking", "log")
        patch.start(); self.addCleanup(patch.stop)
        self.volume = lfs_image.Volume(blocks=fixtures.SEEDED_BLOCKS)
        self.volume.__enter__(); self.addCleanup(self.volume.__exit__, None, None, None)
        self.tracker = fixtures.seeded_tracker(self.volume)
        self.addCleanup(fixtures.close, self.tracker)
        # A fresh flash sample: the actions measure their own storage work only.
        self.tracker.storage_capacity(force=True)
        self.tracker._writes_until_flash_check = 50

    def reads(self, call):
        with self.fixtures.per_op_stats(self.volume) as stats:
            call()
        return stats, sum(entry["reads"] for entry in stats.values())

    def index_reads(self):
        """Reads of an index write as every event paid before #41 (§1 finding 1).

        _write_index plus one stat per named point segment and the manifest:
        before the running counter (A7) the payload's point_store_bytes
        stat-ed them all."""
        store = self.tracker.point_store

        def write():
            self.tracker._write_index()
            for number in store.segments:
                self.volume.stat(store._segment_path(number))
            self.volume.stat(store.manifest_path)
        return self.reads(write)[1]

    def test_fixture_reproduces_index_cost(self):
        self.assertGreaterEqual(self.index_reads(), INDEX_READS_MIN)

    def test_project_actions_stay_within_budget(self):
        tracker = self.tracker
        index = self.index_reads()
        second = tracker.projects[1]["id"]
        actions = (("create", lambda: tracker.create_project("Budget")),
                   ("select", lambda: tracker.select_project(second)),
                   ("rename", lambda: tracker.rename_project(second, "Budget renamed")),
                   ("delete", lambda: tracker.delete_project(second)))
        for name, action in actions:
            with self.subTest(action=name):
                _stats, reads = self.reads(action)
                self.assertLessEqual(reads, ACTION_READS_MAX, name)
                self.assertLessEqual(reads * 5, index, name)

    def test_status_after_a_change_reads_no_directory(self):
        tracker = self.tracker
        # Warm the point cache: status() reads the last measurement of every
        # line (tracking/summary.py _project_summary), which is not part of
        # the storage-bytes figure this test bounds.
        tracker.status()
        tracker.rename_project(tracker.projects[0]["id"], "Changed")
        stats, reads = self.reads(tracker.status)
        self.assertNotIn("listdir", stats)
        self.assertNotIn("stat", stats)
        self.assertLessEqual(reads, STATUS_READS_MAX)


if __name__ == "__main__":
    unittest.main()
