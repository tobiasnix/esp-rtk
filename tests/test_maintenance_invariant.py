# SPDX-License-Identifier: AGPL-3.0-only
"""#41 rc10 device incident (ruling R-51): the point store may lose a line's
records only when a checkpoint without that line is already durable.

A checkpoint C lists two projects; the journal after C deletes one, whose line
sits alone in its own point segments. After a restart the idle worker may run
for ten minutes; the next restart must load the store, keep every point of
the remaining project, and either still hold the dead segments or a newer
checkpoint without the deleted line.
"""
from fakes import FIX
import asyncio
import json
import os
import tempfile
import unittest
import warnings
from unittest import mock

import support
from support import state  # noqa: F401 - MicroPython compatibility
import tracking
from restore_power_cut_fixtures import close, fix, littlefs
from maintenance_fixtures import (VirtualClock, assert_store_reloads,
                                  checkpoint_candidate_problems, run_worker, survey_of)

TEN_MINUTES = 600000
WRITABLE = {"free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
            "estimated_temporary_bytes": 16_384, "writable": True}


def build(tracker):
    """Projects Keep and Gone, one line each in its own segment; C; then Gone is deleted."""
    keep = tracker.create_project("Keep")
    tracker.start_line("Keep line", .2, fix=FIX)
    for index in range(1, 6):
        tracker.add_vertex(fix(index))
    tracker.set_line_state("finish")
    tracker._sequence = 300
    gone = tracker.create_project("Gone")
    tracker.start_line("Gone line", .2)
    for index in range(1, 6):
        tracker.add_vertex(fix(index, 4))
    tracker.set_line_state("finish")
    tracker.compact()                         # checkpoint C lists both projects
    gone_line = tracker._project(gone["id"])["lines"][0]["id"]
    tracker.select_project(keep["id"])
    tracker.delete_project(gone["id"])
    return keep["id"], gone_line


def checkpoint_lines(read):
    """Line ids of the main checkpoint stream (read(path) -> text)."""
    lines = set()
    for raw in read().splitlines():
        record = json.loads(raw)
        if record.get("record") == "line":
            lines.add(record["line"]["id"])
    return lines


class RewriteInvariantTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-invariant-")
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "tracking.jsonl")
        self.clock = VirtualClock()
        for patch in self.clock.patches() + [
                mock.patch.object(tracking.Tracker, "storage_capacity", return_value=WRITABLE),
                support.patch_module_global("tracking", "log")]:
            patch.start(); self.addCleanup(patch.stop)
        tracker = tracking.Tracker(self.path)
        self.keep, self.gone_line = build(tracker)
        self.keep_points = len(tracker.projects[0]["lines"][0]["coordinates"])
        self.dead = [n for n in tracker.point_store.segments
                     if self.gone_line in tracker.point_store.segment_lines.get(n, ())]
        self.assertTrue(self.dead)
        self.assertGreaterEqual(len(tracker.point_store.segments), 2)
        close(tracker)

    def test_rewrite_never_runs_without_a_fresh_checkpoint(self):
        tracker = tracking.Tracker(self.path)
        run_worker(tracker, self.clock, TEN_MINUTES)
        assert_store_reloads(self, tracker, survey_of(tracker))
        dead_left = all(n in tracker.point_store.segments for n in self.dead)
        close(tracker)
        reloaded = tracking.Tracker(self.path)
        self.addCleanup(close, reloaded)
        self.assertEqual(len(reloaded.projects[0]["lines"][0]["coordinates"]), self.keep_points)
        self.assertEqual(len(list(reloaded.point_store.iter_line(
            reloaded.projects[0]["lines"][0]["id"]))), self.keep_points)

        def read():
            with open(reloaded.checkpoint_path) as source:
                return source.read()
        self.assertTrue(dead_left or self.gone_line not in checkpoint_lines(read))

    def test_point_store_never_behind_any_checkpoint_candidate(self):
        tracker = tracking.Tracker(self.path)
        self.addCleanup(close, tracker)
        for _ in range(4):
            run_worker(tracker, self.clock, 150000)
            tracker._sync_journal(close=False); tracker.point_store.sync()
            self.assertEqual(checkpoint_candidate_problems(self.path), [])


class RewriteGuardTests(RewriteInvariantTests):
    def test_the_rewrite_keeps_exactly_the_lines_of_the_verified_checkpoint(self):
        tracker = tracking.Tracker(self.path)
        self.addCleanup(close, tracker)
        stale = mock.Mock(projects=[{"lines": [{"id": self.gone_line}]}] + tracker.projects)
        with mock.patch.object(tracker.point_store, "rewrite_async") as rewrite, \
                self.assertRaisesRegex(ValueError, "verified checkpoint"):
            asyncio.run(tracker._compact_rewrite_async(stale, lambda: None,
                                                       tracker.event_sequence))
        rewrite.assert_not_called()

    test_rewrite_never_runs_without_a_fresh_checkpoint = None
    test_point_store_never_behind_any_checkpoint_candidate = None


class DeferredRewriteAfterReactivationTests(unittest.TestCase):
    """A compaction that defers its rewrite still retires the reactivation
    metadata; the store must reload after it (R-51 point 5)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-invariant-react-")
        self.addCleanup(self.tmp.cleanup)
        for patch in (mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)

    def test_metadata_retirement_with_a_deferred_rewrite_keeps_the_store_loadable(self):
        from archive_reactivation_fixtures import seed
        with mock.patch.object(tracking.Tracker, "storage_capacity", return_value=WRITABLE):
            tracker = tracking.Tracker(os.path.join(self.tmp.name, "survey"))
            self.addCleanup(close, tracker)
            metadata, _wanted = seed(tracker)
            asyncio.run(tracker.reactivate_archive_async(metadata["id"]))
            tracker._sequence = 500
            gone = tracker.create_project("Gone after reactivation")
            tracker.start_line("Gone", .2)
            for index in range(1, 4):
                tracker.add_vertex(fix(index, 8))
            tracker.set_line_state("finish")
            tracker.select_project(tracker.projects[0]["id"])
            tracker.delete_project(gone["id"])
        metadata_files = [name for name in os.listdir(self.tmp.name)
                          if name.startswith("survey.reactivate-") and
                          name.endswith(".checkpoint.json")]
        self.assertTrue(metadata_files)              # retired only by a compaction

        def capacity(temporary_bytes=16384, force=False):
            return dict(WRITABLE, writable=temporary_bytes < 10 ** 8)
        with mock.patch.object(tracking.Tracker, "storage_capacity", side_effect=capacity), \
                mock.patch.object(tracker.point_store, "rewrite_temporary_bytes",
                                  return_value=10 ** 9):
            tracker.compact()
        self.assertTrue(tracker._rewrite_pending)
        self.assertFalse([name for name in os.listdir(self.tmp.name)
                          if name.startswith("survey.reactivate-") and
                          name.endswith(".checkpoint.json")])
        with mock.patch.object(tracking.Tracker, "storage_capacity", return_value=WRITABLE):
            assert_store_reloads(self, tracker, survey_of(tracker))


class RewriteCleanupTests(unittest.TestCase):
    """#41 R-53 (incident review 1, second half): the rewrite's cleanup never
    unlinks a segment that the current manifest names again."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-cleanup-")
        self.addCleanup(self.tmp.cleanup)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value=WRITABLE),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        self.path = os.path.join(self.tmp.name, "tracking.jsonl")
        tracker = tracking.Tracker(self.path)
        self.addCleanup(close, tracker)
        ids = []
        for name, step in (("Deleted one", 1), ("Kept", 2), ("Deleted two", 3)):
            tracker._sequence = 100 * step
            ids.append(tracker.create_project(name)["id"])
            tracker.start_line(name + " line", .2)
            for index in range(1, 4):
                tracker.add_vertex(fix(index, step))
            tracker.set_line_state("finish")
        store = tracker.point_store
        self.line = tracker._project(ids[1])["lines"][0]["id"]
        self.assertEqual(len(store.segments), 3)
        self.assertEqual(store.segment_lines[store.segments[1]], {self.line})
        tracker.select_project(ids[1])
        tracker.delete_project(ids[0]); tracker.delete_project(ids[2])
        self.tracker = tracker

    def test_a_segment_recreated_during_cleanup_survives(self):
        tracker, store = self.tracker, self.tracker.point_store
        first, kept, last = store.segments
        first_path, last_path = store._segment_path(first), store._segment_path(last)
        measurement = store.read(store.offsets[self.line][-1])["measurement"]
        captured = []

        async def sleep_ms(ms):
            # The cleanup has removed the first dead segment and yields: an
            # already admitted capture commits now and rotates out of the full
            # kept segment into a new segment with the freed-up last number.
            if not captured and not os.path.exists(first_path) and store.segments == [kept]:
                with mock.patch("pointstore.POINT_SEGMENT_BYTES", 10):
                    store.append(store.max_order + 1, self.line,
                                 [800009000, 5000000000, 100000], dict(measurement))
                store.sync()
                captured.append(store.segments[-1])
            await asyncio.sleep(0)
        with mock.patch("uasyncio.sleep_ms", sleep_ms):
            tracker.compact()
        self.assertEqual(captured, [last])
        self.assertTrue(os.path.exists(last_path))
        with open(store.manifest_path) as source:
            self.assertEqual(json.load(source)["segments"], store.segments)
        self.assertTrue(all(os.path.exists(store._segment_path(n)) for n in store.segments))
        tracker._sync_journal(close=True); store.close()
        reloaded = tracking.Tracker(self.path)
        self.addCleanup(close, reloaded)
        self.assertEqual(len(list(reloaded.point_store.iter_line(self.line))), 4)


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class LittleFsRewriteInvariantTests(unittest.TestCase):
    def setUp(self):
        import lfs_image
        import storage_budget_fixtures
        self.lfs_image = lfs_image
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        self.clock = VirtualClock()
        for patch in self.clock.patches() + [support.patch_module_global("tracking", "log")]:
            patch.start(); self.addCleanup(patch.stop)
        with lfs_image.Volume(blocks=storage_budget_fixtures.SEEDED_BLOCKS) as volume:
            storage_budget_fixtures.seed_root(volume)
            tracker = tracking.Tracker("tracking")
            try:
                self.keep, self.gone_line = build(tracker)
                self.expected = survey_of(tracker)
            finally: close(tracker)
            self.image = volume.image()

    def test_rewrite_never_runs_without_a_fresh_checkpoint(self):
        volume = self.lfs_image.Volume(self.image)
        with volume:
            tracker = tracking.Tracker("tracking")
            try:
                run_worker(tracker, self.clock, TEN_MINUTES)
                live = survey_of(tracker)
            finally: close(tracker)
        self.assertEqual(live, self.expected)
        with self.lfs_image.Volume(volume.image()) as again:
            reloaded = tracking.Tracker("tracking")
            try:
                self.assertEqual(survey_of(reloaded), self.expected)

                def read():
                    with again.open(reloaded.checkpoint_path) as source:
                        return source.read()
                dead_left = any(self.gone_line in reloaded.point_store.segment_lines.get(n, ())
                                for n in reloaded.point_store.segments)
                self.assertTrue(dead_left or self.gone_line not in checkpoint_lines(read))
            finally: close(reloaded)


if __name__ == "__main__":
    unittest.main()
