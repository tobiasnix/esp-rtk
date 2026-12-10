# SPDX-License-Identifier: AGPL-3.0-only
"""#41 F5 (D21): storage time is attributed to disjoint leaf steps.

Only the leaves of the §3.5 table call fsutil.note_storage_step; containers
(a checkpoint, the index write of a compaction, a point-store write with its
rotation) never do, so a stall's sum_ms counts each storage call once.
"""
import asyncio
import os
import tempfile
import time
import unittest
from unittest import mock

import support
from support import state  # noqa: F401 - MicroPython compatibility
import fsutil
import tracking
from fakes import FIX
from restore_power_cut_fixtures import fix

LEAVES = frozenset((
    "journal_write", "journal_flush", "journal_open", "statvfs", "point_flush", "point_write",
    "point_segment_create", "point_writer_open", "point_manifest", "index_replace",
    "checkpoint_history", "checkpoint_write", "journal_segment_remove", "point_rewrite_open",
    "point_rewrite_close", "point_remove", "storage_measure", "recorder_open", "recorder_write",
    "recorder_close", "recorder_statvfs", "recorder_remove", "board_statvfs", "errorlog_write"))
CONTAINERS = ("checkpoint", "checkpoint_index", "pointstore_write", "ensure_writer",
              "compact_async", "checkpoint_verify", "checkpoint_rewrite")


class _Clock:
    """ticks_ms that advances 3 ms on every file-system call."""

    def __init__(self): self.now = 10000

    def ticks_ms(self): return self.now

    def tick(self, function):
        def call(*args, **kwargs):
            self.now += 3
            return function(*args, **kwargs)
        return call


class StorageStepTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-steps-")
        self.addCleanup(self.tmp.cleanup)
        self.clock = _Clock()
        self.intervals = []
        note = fsutil.note_storage_step

        def record(name, started):
            self.intervals.append((name, started, self.clock.now))
            return note(name, started)
        writable = {"free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
                    "estimated_temporary_bytes": 16_384, "writable": True}
        patches = [mock.patch.object(time, "ticks_ms", self.clock.ticks_ms),
                   mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                   support.patch_module_global("tracking", "log"),
                   mock.patch("builtins.open", self.clock.tick(open)),
                   mock.patch.object(os, "statvfs", self.clock.tick(
                       lambda path: (4096, 4096, 1000, 800, 800, 0, 0, 0, 0, 255)))]
        for name in ("stat", "listdir", "rename", "remove"):
            patches.append(mock.patch.object(os, name, self.clock.tick(getattr(os, name))))
        for module in self.note_sites():
            patches.append(mock.patch.object(module, "note_storage_step", record))
        for patch in patches:
            patch.start(); self.addCleanup(patch.stop)
        self.writable = writable
        fsutil.STORAGE_STEP[:] = [None, 0, 0, 0]

    @staticmethod
    def note_sites():
        import sys
        names = ("fsutil", "pointstore", "tracking.journal", "tracking.core", "field_diagnostics",
                 "cfg_logging", "web")
        return [sys.modules[name] for name in names
                if name in sys.modules and hasattr(sys.modules[name], "note_storage_step")]

    def tracker(self):
        tracker = tracking.Tracker(os.path.join(self.tmp.name, "tracking.jsonl"))
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        tracker.create_project("Steps")
        tracker.start_line("Line", .2, fix=FIX)
        for index in range(1, 4):
            tracker.add_vertex(fix(index))
        return tracker

    def assert_disjoint(self):
        """No tagged interval reaches into another one (touching ends are fine)."""
        for index, (name, start, end) in enumerate(self.intervals):
            self.assertIn(name, LEAVES)
            for other, (name2, start2, end2) in enumerate(self.intervals):
                if other <= index: continue
                overlap = max(start, start2) < min(end, end2)
                inside = (start < start2 < end) or (start2 < start < end2)
                self.assertFalse(overlap or inside, "%s %s overlaps %s %s" % (
                    name, (start, end), name2, (start2, end2)))

    def test_nested_phases_and_untagged_delay_sum_once(self):
        tracker = self.tracker()
        self.intervals.clear(); fsutil.STORAGE_STEP[:] = [None, 0, 0, 0]
        started = self.clock.now
        with mock.patch.object(tracker, "storage_capacity", return_value=self.writable):
            tracker._write_checkpoint()          # a container around several leaves
        self.clock.now += 30                     # an untagged delay
        elapsed = self.clock.now - started
        step = fsutil.STORAGE_STEP
        self.assertGreaterEqual(len(self.intervals), 2)
        self.assertEqual(step[2], sum(end - start for _n, start, end in self.intervals))
        self.assertEqual(step[3], len(self.intervals))
        self.assertLessEqual(step[2], elapsed - 30)
        self.assertEqual(step[1], max(end - start for _n, start, end in self.intervals))
        self.assert_disjoint()

    def test_tagged_leaves_never_overlap(self):
        tracker = self.tracker()
        with mock.patch.object(tracking.journal, "SEGMENT_MAX_BYTES", 400), \
                mock.patch("pointstore.POINT_SEGMENT_BYTES", 300):
            for index in range(10, 20):
                tracker.add_vertex(fix(index))      # appends with rotation
            tracker.set_line_state("finish")
            tracker.rename_project(tracker.projects[0]["id"], "Renamed")
            tracker._write_index()
            tracker.compact()
        import field_diagnostics
        recorder = field_diagnostics.FieldRecorder(os.path.join(self.tmp.name, "field"),
                                                   segment_bytes=1200, max_segments=2)
        recorder.enabled = True
        for index in range(30):
            recorder.event("bench", {"index": index, "pad": "x" * 60})
            recorder.flush()
        names = set(name for name, _s, _e in self.intervals)
        for leaf in ("journal_write", "journal_flush", "journal_open", "point_write",
                     "point_flush", "point_segment_create", "point_manifest", "index_replace",
                     "checkpoint_history", "checkpoint_write", "journal_segment_remove",
                     "storage_measure"):
            self.assertIn(leaf, names)
        for leaf in ("recorder_open", "recorder_write", "recorder_close", "recorder_statvfs",
                     "recorder_remove"):
            self.assertIn(leaf, names)
        self.assert_disjoint()

    def names_during(self, action):
        self.intervals.clear()
        action()
        return [name for name, _s, _e in self.intervals]

    def test_point_flushes_are_tagged_where_they_happen(self):
        tracker = self.tracker()
        store = tracker.point_store
        # Repair: the measurement flushes pending points before its stats.
        with mock.patch.object(store, "sync"):
            tracker.add_vertex(fix(9))       # the point stays pending in the writer
        self.assertTrue(store._pending_writes)
        tracker._storage_bytes_valid = False
        tracker._storage_repair_at = None
        names = self.names_during(tracker.status)
        self.assertIn("point_flush", names)
        self.assertIn("storage_measure", names)
        self.assertLess(names.index("point_flush"), names.index("storage_measure"))
        # Undo: the tombstone write and the store's own flush.
        names = self.names_during(tracker.undo_last)
        self.assertIn("point_write", names)
        self.assertIn("point_flush", names)
        # Batch: a restore stages points without a flush per point, so the
        # store flushes when its batch is full.
        tracker.set_line_state("finish")
        rows = list(tracker.iter_backup_ndjson())
        with mock.patch("pointstore.POINT_WRITE_BATCH", 2):
            names = self.names_during(lambda: tracker.restore_ndjson(iter(rows)))
        self.assertIn("point_flush", names)
        # The tracker's per-sample maximum is fed from the same leaf.
        tracker.restart_diagnostics_window()
        tracker.start_line("Window", .2)
        tracker.add_vertex(fix(40, 5))
        self.assertIsNotNone(tracker.diagnostics_sample()["io_max_ms"]["point_flush"])
        self.assert_disjoint()

    def test_restore_staging_flushes_reach_the_live_maximum(self):
        tracker = self.tracker()
        tracker.set_line_state("finish")
        rows = list(tracker.iter_backup_ndjson())
        stagings = []
        fresh = tracking.Tracker._fresh_restore_store

        def capture(live):
            staging = fresh(live)
            stagings.append(staging)
            return staging
        tracker.restart_diagnostics_window()
        with mock.patch.object(tracking.Tracker, "_fresh_restore_store", capture), \
                mock.patch.object(tracker, "_note_point_flush",
                                  wraps=tracker._note_point_flush) as live_hook, \
                mock.patch("pointstore.POINT_WRITE_BATCH", 2):
            tracker.restore_ndjson(iter(rows))
        self.assertEqual(len(stagings), 1)
        self.assertGreater(live_hook.call_count, 0)
        self.assertIsNotNone(tracker.diagnostics_sample()["io_max_ms"]["point_flush"])

    def test_containers_are_not_tagged(self):
        tracker = self.tracker()
        tracker.compact()
        tracker.add_vertex(fix(30))
        names = set(name for name, _s, _e in self.intervals)
        self.assertTrue(names)
        self.assertLessEqual(names, LEAVES)
        for container in CONTAINERS:
            self.assertNotIn(container, names)

    def test_board_statvfs_and_errorlog_are_tagged(self):
        import cfg_logging
        from support import web
        self.intervals.clear()
        web.board_metrics(fresh=True)
        names = [name for name, _s, _e in self.intervals]
        self.assertIn("board_statvfs", names)
        self.intervals.clear()
        logger = cfg_logging.Logger({}, {}, error_file=os.path.join(self.tmp.name, "errors.log"))
        logger.append_file("synthetic error line")
        self.assertEqual([name for name, _s, _e in self.intervals], ["errorlog_write"])


if __name__ == "__main__":
    unittest.main()
