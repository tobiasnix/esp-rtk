# SPDX-License-Identifier: AGPL-3.0-only
"""#41 review finding 6: a storage leaf that fails still records its time.

The clock advances inside the failing call; the original exception reaches
the caller unchanged and the leaf's elapsed time is in fsutil.STORAGE_STEP
and in the per-sample maxima.
"""
import errno
import os
import tempfile
import time
import unittest
from unittest import mock

import support
from support import state  # noqa: F401 - MicroPython compatibility
import fsutil
import pointstore
import field_diagnostics
import tracking
from fakes import FIX


class _Clock:
    def __init__(self): self.now = 50000
    def ticks_ms(self): return self.now


class _Failing:
    """A file whose named call takes `cost` ms and raises EIO."""

    def __init__(self, clock, name, cost, inner=None):
        self.clock, self.name, self.cost, self.inner = clock, name, cost, inner

    def _maybe_fail(self, name):
        if name == self.name:
            self.clock.now += self.cost
            raise OSError(errno.EIO, "io")

    def write(self, data):
        self._maybe_fail("write")
        return self.inner.write(data) if self.inner else len(data)

    def flush(self):
        self._maybe_fail("flush")
        if self.inner: self.inner.flush()

    def close(self):
        self._maybe_fail("close")
        if self.inner: self.inner.close()


class FailingLeafTests(unittest.TestCase):
    def setUp(self):
        self.clock = _Clock()
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-failing-leaf-")
        self.addCleanup(self.tmp.cleanup)
        for patch in (mock.patch.object(time, "ticks_ms", self.clock.ticks_ms),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        fsutil.STORAGE_STEP[:] = [None, 0, 0, 0]

    def assert_step(self, name, elapsed):
        self.assertEqual(fsutil.STORAGE_STEP[:2], [name, elapsed])
        self.assertEqual(fsutil.STORAGE_STEP[2], elapsed)

    def test_a_failing_recorder_write_is_timed(self):
        recorder = field_diagnostics.FieldRecorder(os.path.join(self.tmp.name, "field"))
        handle = _Failing(self.clock, "write", 1500)
        with mock.patch.object(field_diagnostics, "open", lambda path, mode: handle,
                               create=True):
            with self.assertRaises(OSError) as raised:
                recorder._append_file("segment", "ab", b"x" * 10)
        self.assertEqual(raised.exception.args[0], errno.EIO)
        self.assertEqual(fsutil.STORAGE_STEP[:2], ["recorder_write", 1500])
        self.assertEqual(recorder._io_max[1], 1500)
        self.assertEqual(recorder._io_max[2], 0)          # the close still ran and is timed

    def test_a_failing_index_replacement_is_timed(self):
        with mock.patch.object(tracking.Tracker, "storage_capacity",
                               return_value={"writable": True}):
            tracker = tracking.Tracker(os.path.join(self.tmp.name, "tracking.jsonl"))
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        tracker.create_project("Leaf")
        fsutil.STORAGE_STEP[:] = [None, 0, 0, 0]

        def replace(*args, **kwargs):
            self.clock.now += 700
            raise OSError(errno.EIO, "io")
        with mock.patch.object(tracking.journal, "replace_json", replace), \
                self.assertRaises(OSError):
            tracker._write_index()
        self.assert_step("index_replace", 700)
        self.assertEqual(tracker._io_window[tracking.common.IO_INDEX_REPLACE], 700)

    def test_a_failing_journal_flush_is_timed(self):
        with mock.patch.object(tracking.Tracker, "storage_capacity",
                               return_value={"writable": True}):
            tracker = tracking.Tracker(os.path.join(self.tmp.name, "tracking.jsonl"))
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        tracker.create_project("Leaf")
        real = tracker._journal_writer
        tracker._journal_writer = _Failing(self.clock, "flush", 900, real)
        fsutil.STORAGE_STEP[:] = [None, 0, 0, 0]
        with self.assertRaises(OSError):
            tracker._sync_journal(close=False)
        tracker._journal_writer = real
        self.assert_step("journal_flush", 900)
        self.assertEqual(tracker._io_window[tracking.common.IO_JOURNAL_FLUSH], 900)

    def test_a_failing_point_write_is_timed(self):
        with mock.patch.object(tracking.Tracker, "storage_capacity",
                               return_value={"writable": True}):
            tracker = tracking.Tracker(os.path.join(self.tmp.name, "tracking.jsonl"))
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        tracker.create_project("Leaf")
        tracker.start_line("Line", 0, fix=FIX)
        store = tracker.point_store
        real = store._writer
        store._writer = _Failing(self.clock, "write", 400, real)
        fsutil.STORAGE_STEP[:] = [None, 0, 0, 0]
        with self.assertRaises(OSError):
            store.append(store.max_order + 1, tracker.active_line_id,
                         [800002000, 5000000000, 100000], {"record_order": 9})
        store._writer = real
        self.assert_step("point_write", 400)

    def test_a_failing_statvfs_is_timed(self):
        tracker = tracking.Tracker(os.path.join(self.tmp.name, "tracking.jsonl"))
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        fsutil.STORAGE_STEP[:] = [None, 0, 0, 0]

        def statvfs(path):
            self.clock.now += 1100
            raise OSError(errno.EIO, "io")
        with mock.patch.object(tracking.core.os, "statvfs", statvfs):
            tracker.storage_capacity(force=True)
        self.assert_step("statvfs", 1100)
        self.assertEqual(tracker._io_window[tracking.common.IO_STATVFS], 1100)


class FlushHookTests(unittest.TestCase):
    """#41 review r2, B4: the diagnostic flush hook never changes a storage outcome."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-flush-hook-")
        self.addCleanup(self.tmp.cleanup)
        self.store = pointstore.FlashPointStore(os.path.join(self.tmp.name, "points"))
        self.addCleanup(self.store.close)
        self.store.append(1, "line-a", [800000000, 5000000000, 100000], {"record_order": 1})

    def broken_hook(self, elapsed):
        raise RuntimeError("diagnostics")

    def test_a_failing_hook_after_a_successful_flush_is_counted_not_raised(self):
        self.store.flush_hook = self.broken_hook
        self.store.sync()
        self.assertEqual(self.store._pending_writes, 0)
        self.assertEqual(self.store.flush_hook_errors, 1)

    def test_a_failing_hook_never_replaces_the_flush_error(self):
        self.store.flush_hook = self.broken_hook
        real = self.store._writer
        self.store._writer = _Failing(_Clock(), "flush", 0, real)
        with self.assertRaises(OSError):
            self.store.sync()
        self.store._writer = real
        self.assertEqual(self.store.flush_hook_errors, 1)


if __name__ == "__main__":
    unittest.main()
