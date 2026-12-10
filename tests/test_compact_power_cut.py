# SPDX-License-Identifier: AGPL-3.0-only
"""A reset at any write step of a compaction leaves the same survey.

A compaction writes the checkpoint and the index, reads the checkpoint back,
removes the covered journal segments and rewrites the point store. It never
changes the survey, so every crash point (see powercut.py) must boot to the
survey as it was before, and a second boot must agree.
"""
import asyncio
import os
import shutil
import tempfile
import unittest
import warnings
from unittest import mock

import support
from support import state  # noqa: F401 - MicroPython compatibility
import tracking
from pointstore import FlashPointStore
from powercut import Injector, PowerCut
from restore_power_cut_fixtures import SEGMENT_BYTES, close, fix, littlefs
from maintenance_fixtures import (checkpoint_candidate_problems, compaction_survey,
                                  rc10_survey)

# Entered at most once per phase of a compaction; the first entry after the
# compaction started marks where that phase begins.
PHASES = (("checkpoint", tracking.Tracker, "_write_checkpoint"),
          ("index", tracking.Tracker, "_write_index"),
          ("verification", tracking.Tracker, "_load_checkpoint_async"),
          ("rewrite", FlashPointStore, "rewrite_async"),
          ("rewrite", FlashPointStore, "rewrite"))


class CompactPowerCutTests(unittest.TestCase):
    SURVEY = staticmethod(compaction_survey)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-compact-powercut-")
        self.addCleanup(self.tmp.cleanup)
        # Handles abandoned at a cut are closed by the collector, by design.
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("pointstore.POINT_SEGMENT_BYTES", SEGMENT_BYTES),
                      # Yield to the loop without waiting: hundreds of runs.
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        self.initial = os.path.join(self.tmp.name, "initial")
        os.mkdir(self.initial)
        t = tracking.Tracker(os.path.join(self.initial, "survey"))
        self.SURVEY(t)
        close(t)
        self.reference = self.boot(self.initial)

    def copy(self, name):
        target = os.path.join(self.tmp.name, name)
        if os.path.exists(target): shutil.rmtree(target)
        shutil.copytree(self.initial, target)
        return target

    def boot(self, folder, asynchronous=False):
        tracker = tracking.Tracker(os.path.join(folder, "survey"), autoload=False,
                                   point_store_autoload=False)
        try:
            if asynchronous: asyncio.run(tracker.initialize_async())
            else: tracker.initialize()
            return tracker.backup()
        finally: close(tracker)

    def compact(self, kind, folder):
        tracker = tracking.Tracker(os.path.join(folder, "survey"))
        try:
            if kind == "compact_async": asyncio.run(tracker.compact_async())
            else: tracker.compact()
            return tracker.backup()
        finally:
            try: close(tracker)
            except BaseException: pass

    def phases(self, kind, folder):
        """Compact once without a cut; return the first crash point of each phase."""
        marks, started = [], []
        patches = []
        def marker(name, original, start=False):
            def wrapper(*args, **kwargs):
                if start: started.append(len(marks))
                marks.append((name, injector.count))
                return original(*args, **kwargs)
            return wrapper
        entry = getattr(tracking.Tracker, kind)
        patches.append(mock.patch.object(tracking.Tracker, kind, marker("start", entry, True)))
        for name, owner, attribute in PHASES:
            patches.append(mock.patch.object(owner, attribute,
                                             marker(name, getattr(owner, attribute))))
        with Injector(folder) as injector:
            for patch in patches: patch.start()
            try: result = self.compact(kind, folder)
            finally:
                for patch in reversed(patches): patch.stop()
        self.assertEqual(result, self.reference)
        self.assertEqual(self.boot(folder), self.reference)
        self.assertTrue(started)
        first = {}
        for name, count in marks[started[0]:]:
            first.setdefault(name, count)
        return first, injector.count

    def replay(self, kind):
        first, total = self.phases(kind, self.copy("count"))
        # Every phase holds at least one crash point; the points between the
        # verification and the rewrite are the journal removals (the
        # verification itself writes nothing).
        self.assertLess(first["checkpoint"], first["index"])
        self.assertLess(first["index"], first["verification"])
        self.assertLess(first["verification"], first["rewrite"])
        self.assertLess(first["rewrite"], total)
        for crash_at in range(1, total + 1):
            label = "%s crash at %d of %d" % (kind, crash_at, total)
            folder, image = self.copy("run"), os.path.join(self.tmp.name, "image")
            if os.path.exists(image): shutil.rmtree(image)
            with Injector(folder, image, crash_at):
                with self.assertRaises(PowerCut, msg=label):
                    self.compact(kind, folder)
            self.assertEqual(self.boot(image, asynchronous=crash_at % 2 == 0),
                             self.reference, label)
            # Recovery is complete: a second boot sees the same survey.
            self.assertEqual(self.boot(image), self.reference, label)
            # No checkpoint the load could select is ahead of the point store
            # (#41 R-51, rc10 device incident).
            self.assertEqual(checkpoint_candidate_problems(os.path.join(image, "survey")),
                             [], label)

    def test_a_reset_at_any_write_of_compact_async_keeps_the_survey(self):
        self.replay("compact_async")

    def test_a_reset_at_any_write_of_compact_keeps_the_survey(self):
        self.replay("compact")

    def test_failures_after_checkpoint_publication_keep_the_store_loadable(self):
        # The checkpoint is already published when these fail (R-53).
        failures = (
            ("verification", mock.patch.object(FlashPointStore, "load_async",
                                               side_effect=ValueError("verification"))),
            ("journal removal", mock.patch.object(
                tracking.journal.os, "remove",
                side_effect=lambda path, remove=os.remove: (_ for _ in ()).throw(
                    OSError(5, "io", path)) if ".segment-" in path else remove(path))),
            ("rewrite", mock.patch.object(FlashPointStore, "rewrite_async",
                                          side_effect=OSError(5, "io"))))
        for name, failure in failures:
            with self.subTest(failure=name):
                folder = self.copy("failure")
                tracker = tracking.Tracker(os.path.join(folder, "survey"))
                try:
                    with failure:
                        try: tracker.compact()
                        except (OSError, ValueError): pass
                finally: close(tracker)
                self.assertEqual(checkpoint_candidate_problems(
                    os.path.join(folder, "survey")), [], name)
                self.assertEqual(self.boot(folder), self.reference, name)
                self.assertEqual(self.boot(folder), self.reference, name)


class Rc10CompactPowerCutTests(CompactPowerCutTests):
    """The same sweeps from the exact rc10 device starting state."""
    SURVEY = staticmethod(rc10_survey)


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class LittleFsCompactPowerCutTests(unittest.TestCase):
    """Actual LittleFS program/erase cuts include the durable pruning fence."""
    def setUp(self):
        from lfs_image import Volume
        self.Volume = Volume
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("pointstore.POINT_SEGMENT_BYTES", SEGMENT_BYTES),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)

    def base(self, first):
        with self.Volume() as volume:
            tracker = tracking.Tracker("survey")
            if first == "rc10":
                rc10_survey(tracker)
            elif first:
                tracker.create_project("First checkpoint")
                tracker.start_line("L", .2)
                for index in range(5): tracker.add_vertex(fix(index))
                tracker.set_line_state("finish")
                tracker.add_asset("tree", "A", "", fix(20))
            else:
                compaction_survey(tracker)
            expected = tracker.backup()
            close(tracker)
            return volume.image(), expected

    def boot(self, image, compact=False, asynchronous=False):
        with self.Volume(image) as volume:
            tracker = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
            try:
                if asynchronous: asyncio.run(tracker.initialize_async())
                else: tracker.initialize()
                if compact: tracker.compact()
                result = tracker.backup()
            finally: close(tracker)
            return result, volume.image()

    def compact(self, image, cuts=()):
        volume = self.Volume(image)
        volume.cut_before(*cuts)
        with volume:
            tracker = tracking.Tracker("survey")
            try: asyncio.run(tracker.compact_async())
            finally: close(tracker)
        return volume.context.writes, volume.images()

    def test_compaction_survives_every_littlefs_block_write(self):
        for first in (True, False, "rc10"):
            with self.subTest(first_checkpoint=first):
                base, expected = self.base(first)
                total, _images = self.compact(base)
                self.assertGreater(total, 30)
                _total, images = self.compact(base, range(total + 1))
                for write, image in images.items():
                    label = "first=%s, cut before block write %d/%d" % (first, write, total)
                    with self.Volume(image):
                        # Before its first publication a store has no candidate yet.
                        self.assertEqual(checkpoint_candidate_problems(
                            "survey", require_candidate=first is not True), [], label)
                    result, booted = self.boot(image, asynchronous=write % 2 == 0)
                    self.assertEqual(result, expected, label)
                    # Exercise the formerly destructive next compaction too.
                    result, compacted = self.boot(booted, compact=True)
                    self.assertEqual(result, expected, label)
                    self.assertEqual(self.boot(compacted)[0], expected, label)

    def test_corrupt_only_checkpoint_then_boot_and_compact_preserves_bytes(self):
        base, _expected = self.base(False)
        _result, compacted = self.boot(base, compact=True)
        for missing in (False, True):
            with self.subTest(missing=missing), self.Volume(compacted) as volume:
                checkpoint = "survey.checkpoint.json"
                if missing: volume.remove(checkpoint)
                else:
                    with volume.open(checkpoint, "w") as target: target.write("{broken")
                def snapshot():
                    result = {}
                    for name in volume.listdir("/"):
                        with volume.open(name, "rb") as source: result[name] = source.read()
                    return result
                before = snapshot()
                tracker = tracking.Tracker("survey", autoload=False, point_store_autoload=False)
                try:
                    with self.assertRaisesRegex(ValueError, "complete journal history"):
                        asyncio.run(tracker.initialize_async())
                    self.assertFalse(tracker.is_loaded())
                    with self.assertRaisesRegex(ValueError, "not loaded"):
                        tracker.compact()
                finally: close(tracker)
                self.assertEqual(snapshot(), before)


if __name__ == "__main__":
    unittest.main()
