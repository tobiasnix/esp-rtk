# SPDX-License-Identifier: AGPL-3.0-only
"""#41 F2: survey storage bytes as a running counter of physical file sizes.

The point store counts its segment and manifest bytes as they are on flash
(D7, D27): MicroPython files have no truncate(), so a torn tail that a scan
cannot cut stays on flash and in the counter. storage_bytes() does no I/O.
"""
import asyncio
import errno
import os
import tempfile
import unittest
import warnings
from unittest import mock

import support  # noqa: F401 - MicroPython compatibility
from support import state  # noqa: F401
import pointstore
from pointstore import FlashPointStore
from restore_power_cut_fixtures import fix, littlefs
from storage_budget_fixtures import physical, tracker_physical
from tracking_fixtures import TrackingFixture
from fakes import FIX
import json
import tracking

MEASUREMENT = {"record_order": 1, "source": "automatic", "precision": "e8",
               "station_id": "0054"}


def append(store, order, line="line-a"):
    store.append(order, line, [800000000 + order * 100000, 5000000000, 100000],
                 dict(MEASUREMENT, record_order=order))


class PointStoreCounterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-counter-")
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "points.jsonl")
        patch = mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", 600)
        patch.start(); self.addCleanup(patch.stop)

    def physical(self, store):
        store.sync()
        return physical(store, os.listdir, os.stat)

    def test_point_store_counter_matches_physical_files(self):
        store = FlashPointStore(self.path)
        self.addCleanup(store.close)
        self.assertEqual(store.storage_bytes(), 0)
        for order in range(1, 30):
            append(store, order, "line-a" if order < 20 else "line-b")
            self.assertEqual(store.storage_bytes(), self.physical(store), order)
        self.assertGreater(len(store.segments), 2)
        store.remove_last(30, "line-b")
        self.assertEqual(store.storage_bytes(), self.physical(store))
        asyncio.run(store.rewrite_async(["line-b"]))
        self.assertEqual(store.storage_bytes(), self.physical(store))
        store.close()
        reloaded = FlashPointStore(self.path)
        self.addCleanup(reloaded.close)
        self.assertEqual(reloaded.storage_bytes(), self.physical(reloaded))
        self.assertEqual(reloaded.measured_storage_bytes(),
                         (reloaded.segment_bytes, reloaded.manifest_bytes,
                          os.stat(reloaded._segment_path(reloaded.segments[-1]))[6]))

    def test_point_store_counter_does_no_io(self):
        store = FlashPointStore(self.path)
        self.addCleanup(store.close)
        for order in range(1, 5):
            append(store, order)
        store.sync()
        expected = self.physical(store)
        class NoFileSystem:
            def __getattr__(self, name):
                raise AssertionError("file-system call: os.%s" % name)

        def no_open(*args, **kwargs):
            raise AssertionError("file-system call: open")
        with mock.patch.object(pointstore, "os", NoFileSystem()), \
                mock.patch.object(pointstore, "open", no_open, create=True):
            self.assertEqual(store.storage_bytes(), expected)

    def test_swallowed_scan_stat_marks_bytes_uncertain(self):
        store = FlashPointStore(self.path)
        for order in range(1, 5):
            append(store, order)
        store.close()
        reloaded = FlashPointStore(self.path, autoload=False)
        self.addCleanup(reloaded.close)
        real_stat = os.stat

        def stat(path):
            if path.endswith(".pjs"):
                raise OSError(errno.EIO, "io", path)
            return real_stat(path)
        reloaded._load_manifest()
        self.assertFalse(reloaded.bytes_uncertain)
        with mock.patch.object(pointstore.os, "stat", stat):
            reloaded._scan_generation()
        self.assertTrue(reloaded.bytes_uncertain)


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class RetainedTailTests(unittest.TestCase):
    """A torn tail on a device without truncate() (D27, issue #132)."""

    def setUp(self):
        import lfs_image
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        self.volume = lfs_image.Volume(truncate=False)
        self.volume.__enter__(); self.addCleanup(self.volume.__exit__, None, None, None)
        store = FlashPointStore("points")
        for order in range(1, 4):
            append(store, order)
        store.close()
        self.tail = b'[3,9,"line-a",'
        with self.volume.open(store._segment_path(store.segments[-1]), "ab") as target:
            target.write(self.tail)

    def physical(self, store):
        store.sync()
        return physical(store, self.volume.listdir, self.volume.stat)

    def test_counter_follows_a_retained_tail_without_truncate(self):
        store = FlashPointStore("points")
        self.assertEqual(store.storage_bytes(), self.physical(store))
        self.assertGreater(store.segment_bytes, store.valid_bytes)
        append(store, 4)
        self.assertEqual(store.storage_bytes(), self.physical(store))
        store.close()
        rebooted = FlashPointStore("points")
        self.addCleanup(rebooted.close)
        self.assertEqual(rebooted.storage_bytes(), self.physical(rebooted))

    @unittest.expectedFailure  # issue #132: recovery without truncate, not in this wave
    def test_point_after_a_retained_tail_survives_a_reboot(self):
        store = FlashPointStore("points")
        append(store, 4)
        store.close()
        rebooted = FlashPointStore("points")
        self.addCleanup(rebooted.close)
        self.assertEqual(rebooted.max_order, 4)


class TrackerCounterTests(TrackingFixture):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", 600),
                      mock.patch.object(tracking.journal, "SEGMENT_MAX_BYTES", 900)):
            patch.start(); self.addCleanup(patch.stop)

    def test_tracker_counter_matches_files_across_operations(self):
        tracker = self.tracker
        steps = [lambda: tracker.create_project("Counter"),
                 lambda: tracker.start_line("Line", .2, fix=FIX)]
        steps += [lambda index=index: tracker.add_vertex(fix(index)) for index in range(1, 25)]
        steps += [lambda: tracker.add_asset("tap", "A-1", "", FIX),
                  lambda: tracker.undo_last(),
                  lambda: tracker.set_line_state("finish"),
                  lambda: tracker.create_project("Other"),
                  lambda: tracker._write_index(),
                  lambda: tracker.compact(),
                  lambda: tracker.rename_project(tracker.projects[0]["id"], "Renamed")]
        for number, step in enumerate(steps):
            step()
            self.assertEqual(tracker.storage_bytes(), tracker_physical(tracker), number)
        self.assertGreater(len(tracker._segment_files()) + len(tracker.point_store.segments), 2)

    def test_status_storage_bytes_uses_no_filesystem_calls(self):
        tracker = self.tracker
        tracker.create_project("Counter")
        tracker.start_line("Line", .2, fix=FIX)
        tracker.add_vertex(fix(1))
        tracker.status()  # warm the point cache (last measurement per line)
        tracker.rename_project(tracker.projects[0]["id"], "Renamed")
        expected = tracker_physical(tracker)
        failing = mock.Mock(side_effect=AssertionError("file-system call"))
        with mock.patch.object(tracking.journal.os, "stat", failing), \
                mock.patch.object(tracking.journal.os, "listdir", failing), \
                mock.patch.object(pointstore.os, "stat", failing):
            self.assertEqual(tracker.status()["storage_bytes"], expected)

    def test_index_payload_point_store_bytes_without_stat(self):
        tracker = self.tracker
        tracker.create_project("Counter")
        tracker.start_line("Line", .2, fix=FIX)
        tracker.add_vertex(fix(1))
        tracker.point_store.sync()
        expected = physical(tracker.point_store, None, os.stat)
        real_stat = os.stat

        def stat(path):
            if ".pjs" in path or path.endswith(".segments.json"):
                raise AssertionError("point-store stat")
            return real_stat(path)
        with mock.patch.object(pointstore.os, "stat", stat):
            tracker._write_index()
        with open(tracker.index_path) as source:
            self.assertEqual(json.load(source)["point_store_bytes"], expected)


class CounterInitialisationTests(TrackingFixture):
    """D8: one complete measurement after load, restore and reactivation."""

    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", 600),
                      mock.patch.object(tracking.journal, "SEGMENT_MAX_BYTES", 900),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0))):
            patch.start(); self.addCleanup(patch.stop)

    def survey(self, tracker, name="Counter", count=12):
        tracker.create_project(name)
        tracker.start_line(name + " line", .2, fix=FIX)
        for index in range(1, count):
            tracker.add_vertex(fix(index))
        tracker.set_line_state("finish")
        tracker.add_asset("tap", name + " asset", "", FIX, link_to_active_line=False)

    def grow(self, tracker, station):
        """New interned strings (manifest rewrites) and segment rotations, no compaction."""
        tracker.start_line("Grown %s" % station, .2)
        for index in range(30, 52):
            tracker.add_vertex(dict(fix(index, 3), station_id=station))
        self.assertEqual(tracker.storage_bytes(), tracker_physical(tracker))

    def test_counter_is_measured_at_load(self):
        self.survey(self.tracker)
        self.tracker.compact()
        self.tracker.rename_project(self.tracker.projects[0]["id"], "Tail")
        self.tracker._sync_journal(close=True); self.tracker.point_store.close()
        reloaded = tracking.Tracker(self.path)
        self.addCleanup(reloaded.point_store.close)
        self.assertEqual(reloaded.storage_bytes(), tracker_physical(reloaded))
        self.assertGreater(reloaded._index_bytes, 0)
        self.assertTrue(reloaded._journal_sizes)

    def test_restore_then_interning_and_rotation_without_compaction(self):
        source = tracking.Tracker(os.path.join(self.tmp.name, "source.jsonl"))
        self.survey(source, "Source", 20)
        rows = list(source.iter_backup_ndjson())
        source.point_store.close()
        self.survey(self.tracker, "Old", 5)
        self.tracker.restore_ndjson(iter(rows))
        self.assertEqual(self.tracker.storage_bytes(), tracker_physical(self.tracker))
        self.grow(self.tracker, "0771")

    def test_reactivation_then_interning_and_rotation_without_compaction(self):
        from archive_reactivation_fixtures import seed
        with support.patch_module_global("tracking", "log"):
            metadata, _wanted = seed(self.tracker)
            asyncio.run(self.tracker.reactivate_archive_async(metadata["id"]))
        self.assertEqual(self.tracker.storage_bytes(), tracker_physical(self.tracker))
        self.tracker.select_project(self.tracker.projects[0]["id"])
        self.grow(self.tracker, "0772")

    def test_manifest_bytes_are_adopted_separately(self):
        self.survey(self.tracker)
        store = self.tracker.point_store
        store.segment_bytes += 5; store.manifest_bytes += 7
        self.tracker._measure_storage_bytes(adopt=True)
        store.sync()
        self.assertEqual(store.manifest_bytes, os.stat(store.manifest_path)[6])
        self.assertEqual(store.segment_bytes,
                         sum(os.stat(store._segment_path(n))[6] for n in store.segments))


class _Dropping:
    """A writer whose bytes never reach flash: a flush that failed earlier makes
    LittleFS mark the file errored, and a later sync returns without committing."""

    def __init__(self, handle): self.handle, self.closed = handle, False
    def write(self, data): return len(data)
    def flush(self): pass
    def close(self): self.closed = True; self.handle.close()


class _HalfWriter:
    """Writes the first `count` bytes of the next write, then raises."""

    def __init__(self, handle, count): self.handle, self.count = handle, count
    def write(self, data):
        self.handle.write(data[:self.count]); self.handle.flush()
        raise OSError(errno.EIO, "io")
    def flush(self): self.handle.flush()
    def close(self): self.handle.close()


class CounterValidityTests(TrackingFixture):
    """D9, D28, D32 (amended R-46): complete measurements, invalidation, writer rebase."""

    def assert_fenced(self, tracker, latch):
        """#138 2a: the failed leaf latched the tracker; it measures and writes nothing more.

        The rebase arithmetic these tests go on to prove serves bytes that diverge
        without a fenced leaf raising (#41 D28); the latches are cleared to reach it."""
        fenced = "Survey writes are stopped after a storage error; restart the device."
        self.assertEqual((tracker._latch, tracker.point_store._latch), (latch, latch))
        with self.assertRaisesRegex(OSError, fenced):
            tracker._measure_storage_bytes(adopt=True)
        with self.assertRaisesRegex(OSError, fenced):
            tracker.create_project("Refused")
        tracker._latch[:] = tracker.point_store._latch[:] = [0, 0]

    def setUp(self):
        super().setUp()
        patch = mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0))
        patch.start(); self.addCleanup(patch.stop)
        self.log = mock.MagicMock()
        patch = support.patch_module_global("tracking", "log", self.log)
        patch.start(); self.addCleanup(patch.stop)
        tracker = self.tracker
        tracker.create_project("Validity")
        tracker.start_line("Line", .2, fix=FIX)
        for index in range(1, 6):
            tracker.add_vertex(fix(index))

    def assert_matches(self):
        self.assertEqual(self.tracker.storage_bytes(), tracker_physical(self.tracker))

    def logged(self, level):
        return [call.args for call in self.log.call_args_list if call.args[0] == level]

    def test_compaction_verifies_the_counter(self):
        self.tracker.compact()
        self.assertTrue(self.tracker.storage_bytes_valid())
        self.assertEqual(self.tracker.storage_bytes_resyncs, 0)
        self.assert_matches()

    def test_drift_is_corrected_counted_and_logged(self):
        self.tracker.point_store.segment_bytes += 11
        self.tracker.compact()
        self.assert_matches()
        self.assertEqual(self.tracker.storage_bytes_resyncs, 1)
        self.assertEqual(len([args for args in self.logged("WARN") if "storage" in args[2]]), 1)

    def test_verification_is_skipped_when_not_quiescent(self):
        tracker = self.tracker
        tracker.point_store.segment_bytes += 11
        tracker._pending_fixes.append(dict(fix(50)))
        tracker.compact()
        self.assertEqual(tracker.storage_bytes(), tracker_physical(tracker) + 11)
        self.assertEqual(tracker.storage_bytes_resyncs, 0)

    def test_eio_on_a_required_segment_is_never_adopted(self):
        tracker = self.tracker
        tracker._storage_bytes_valid = False
        before = (dict(tracker._journal_sizes), tracker._index_bytes,
                  tracker.point_store.segment_bytes, tracker.point_store.manifest_bytes)
        real_stat = os.stat
        for kind in (".segment-", ".pjs", ".segments.json"):
            with self.subTest(kind=kind):
                def stat(path, kind=kind):
                    if kind in path: raise OSError(errno.EIO, "io", path)
                    return real_stat(path)
                with mock.patch.object(tracking.journal.os, "stat", stat), \
                        mock.patch.object(pointstore.os, "stat", stat):
                    self.assertIsNone(tracker._measure_storage_bytes(adopt=True))
                self.assertEqual((dict(tracker._journal_sizes), tracker._index_bytes,
                                  tracker.point_store.segment_bytes,
                                  tracker.point_store.manifest_bytes), before)
                self.assertFalse(tracker.storage_bytes_valid())
        with mock.patch.object(tracking.journal.os, "listdir",
                               side_effect=OSError(errno.EIO, "io")):
            self.assertIsNone(tracker._measure_storage_bytes(adopt=True))
        self.assertFalse(tracker.storage_bytes_valid())

    def test_missing_index_and_generation_zero_manifest_are_optional(self):
        fresh = tracking.Tracker(os.path.join(self.tmp.name, "fresh.jsonl"))
        fresh.create_project("Journal only")
        self.assertEqual(fresh.point_store.generation, 0)
        self.assertFalse(os.path.exists(fresh.index_path))
        fresh._storage_bytes_valid = False
        self.assertIsNotNone(fresh._measure_storage_bytes(adopt=True))
        self.assertTrue(fresh.storage_bytes_valid())
        self.assertEqual(fresh.storage_bytes(), tracker_physical(fresh))

    def test_point_write_that_raises_after_writing_invalidates_the_counter(self):
        store = self.tracker.point_store
        store._writer = _HalfWriter(store._writer, 7)
        with self.assertRaises(OSError):
            self.tracker.add_vertex(fix(20))
        self.assertFalse(self.tracker.storage_bytes_valid())

    def test_atomic_uncertain_index_publication_invalidates_the_counter(self):
        import fsutil
        with mock.patch.object(tracking.journal, "replace_json",
                               side_effect=fsutil.AtomicUncertain("unknown")), \
                self.assertRaises(fsutil.AtomicUncertain):
            self.tracker._write_index()
        self.assertFalse(self.tracker.storage_bytes_valid())

    def test_failed_segment_remove_in_compaction_invalidates_the_counter(self):
        real_remove = os.remove

        def remove(path):
            if ".segment-" in path: raise OSError(errno.EIO, "io", path)
            return real_remove(path)
        # No repair or check in the same compaction may hide the invalidation.
        with mock.patch.object(tracking.journal.os, "remove", remove), \
                mock.patch.object(self.tracker, "_repair_storage_bytes", return_value=False), \
                mock.patch.object(self.tracker, "_verify_storage_bytes"):
            self.tracker.compact()
        self.assertFalse(self.tracker.storage_bytes_valid())

    def test_swallowed_writer_stat_failure_invalidates(self):
        tracker = self.tracker
        real_stat = os.stat
        for code, valid in ((errno.ENOENT, True), (errno.EIO, False)):
            with self.subTest(code=code):
                tracker._measure_storage_bytes(adopt=True)
                self.assertTrue(tracker.storage_bytes_valid())
                tracker._sync_journal(close=True)
                tracker._segment_number += 1  # a new segment: :171 and :182 stat it

                def stat(path, code=code):
                    if ".segment-" in path: raise OSError(code, "stat", path)
                    return real_stat(path)
                with mock.patch.object(tracking.journal.os, "stat", stat):
                    tracker.rename_project(tracker.projects[0]["id"], "Renamed %d" % code)
                self.assertEqual(tracker.storage_bytes_valid(), valid)
        # pointstore.py:707, the writer stat at the end of a scan.
        store = tracker.point_store
        store.close()

        calls = []

        def stat(path):
            if path == store._segment_path(store.segments[-1]):
                calls.append(path)
                if len(calls) > 1:  # the manifest check passes, the scan's stats fail
                    raise OSError(errno.EIO, "stat", path)
            return real_stat(path)
        tracker._measure_storage_bytes(adopt=True)
        with mock.patch.object(pointstore.os, "stat", stat):
            store.load()
        self.assertFalse(tracker.storage_bytes_valid())

    def test_uncertain_journal_write_then_remeasure_then_append_matches_physical(self):
        tracker = self.tracker
        tracker.rename_project(tracker.projects[0]["id"], "Open writer")
        tracker._journal_writer = _HalfWriter(tracker._journal_writer, 10)
        with self.assertRaises(OSError):
            tracker.rename_project(tracker.projects[0]["id"], "Torn")
        self.assertFalse(tracker.storage_bytes_valid())
        self.assert_fenced(tracker, [4, errno.EIO])
        tracker._journal_writer = tracker._journal_writer.handle
        self.assertIsNotNone(tracker._measure_storage_bytes(adopt=True))
        self.assertTrue(tracker.storage_bytes_valid())
        self.assertEqual(tracker._journal_writer_bytes,
                         os.stat(tracker._journal_writer_path)[6])
        tracker._sequence = 300
        tracker.create_project("After")
        self.assert_matches()

    def test_point_writer_is_rebased_forward_only(self):
        tracker, store = self.tracker, self.tracker.point_store
        store._writer = _HalfWriter(store._writer, 9)
        with self.assertRaises(OSError):
            tracker.add_vertex(fix(30))
        self.assert_fenced(tracker, [1, errno.EIO])
        store._writer = store._writer.handle
        counted = store._writer_bytes
        self.assertIsNotNone(tracker._measure_storage_bytes(adopt=True))
        self.assertEqual(store._writer_bytes, counted + 9)
        self.assertTrue(tracker.storage_bytes_valid())
        self.assertFalse(store.writer_uncertain)
        before = [locator for values in store.offsets.values() for locator in values]
        tracker.add_vertex(fix(31))
        self.assertEqual(store.offsets[tracker.active_line_id][-1] & pointstore._OFFSET_MASK,
                         counted + 9)
        self.assertNotIn(store.offsets[tracker.active_line_id][-1], before)
        self.assert_matches()

    def test_measured_size_below_writer_length_keeps_locators_unique_and_the_counter_invalid(self):
        tracker, store = self.tracker, self.tracker.point_store
        line = tracker.active_line_id
        real = store._writer
        store._writer = _Dropping(real)
        tracker.add_vertex(fix(40))
        a_locator = store.offsets[line][-1]
        a_value = store.read(a_locator)
        cached = store._writer_bytes
        tracker._measure_storage_bytes(adopt=True)
        self.assertEqual(store._writer_bytes, cached)
        self.assertTrue(store.writer_uncertain)
        self.assertFalse(tracker.storage_bytes_valid())
        self.assertEqual(len([a for a in self.logged("ERROR") if "point" in a[2].lower()]), 1)
        tracker._measure_storage_bytes(adopt=True)
        self.assertEqual(len([a for a in self.logged("ERROR") if "point" in a[2].lower()]), 1)
        store._writer.close(); store._writer = None
        existing = [locator for values in store.offsets.values() for locator in values]
        tracker.add_vertex(fix(41))
        b_locator = store.offsets[line][-1]
        self.assertNotIn(b_locator, existing)
        self.assertEqual(store.read(a_locator), a_value)
        self.assertFalse(tracker.storage_bytes_valid())
        self.assertTrue(store.writer_uncertain)
        # A scan-based recovery clears the flag.
        store.close(); store.load()
        tracker._measure_storage_bytes(adopt=True)
        self.assertFalse(store.writer_uncertain)
        self.assertTrue(tracker.storage_bytes_valid())


if __name__ == "__main__":
    unittest.main()
