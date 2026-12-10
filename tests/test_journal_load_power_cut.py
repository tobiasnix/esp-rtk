# SPDX-License-Identifier: AGPL-3.0-only
"""#136 (batch 6a of #138): power cuts through a load and the next storage action.

The load lists its journal strictly and refreshes a stale index best-effort;
a compaction lists the segments it retires strictly. A cut at any point of
the load and of the following action (a journal-only event, an asset, a
compaction) leaves the survey as it was before the action or as it is after
it; a second boot agrees with the first and every checkpoint candidate the
boot could select validates. The first class cuts at every mutating file
operation (powercut.Injector), the second before every LittleFS block write
on a crowded synthetic root (lfs_image.Volume), compaction included.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import os
import shutil
import tempfile
import unittest
import warnings
from unittest import mock

import tracking
from fakes import FIX
from powercut import Injector, PowerCut
from restore_power_cut_fixtures import close
from maintenance_fixtures import (checkpoint_candidate_problems, compaction_survey,
                                  require_littlefs, survey_of)

FROZEN = 800000000

# (name, action(tracker)) after a load.
ACTIONS = (
    ("create_project", lambda t: t.create_project("After the tail")),
    ("add_asset", lambda t: t.add_asset("tree", "After the tail", "", FIX,
                                         link_to_active_line=False)),
    ("compact", lambda t: t.compact()),
)


def journal_store(tracker):
    """compaction_survey: a checkpoint, a stale index and a journal tail after it."""
    compaction_survey(tracker)


class _Frozen:
    def setUp(self):
        super().setUp()
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      support.patch_module_global("tracking", "_now_seconds",
                                                  return_value=FROZEN),
                      mock.patch.object(tracking.time, "time", return_value=FROZEN),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)

    @staticmethod
    def load_and_act(path, action):
        """One boot of the store, then the action: the sequence the sweeps cut."""
        tracker = tracking.Tracker(path)
        try:
            tracker._sequence = 100                 # an id no prepared record uses
            action(tracker)
        finally: close(tracker)


class JournalLoadOpCuts(_Frozen, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-load-cut-")
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.join(self.tmp.name, "base"); os.mkdir(self.base)
        tracker = tracking.Tracker(os.path.join(self.base, "survey"))
        try: journal_store(tracker)
        finally: close(tracker)

    def copy(self, name):
        target = os.path.join(self.tmp.name, name)
        if os.path.exists(target): shutil.rmtree(target)
        shutil.copytree(self.base, target)
        return target

    def boot(self, folder):
        """The survey after one boot of folder; the boot must accept every candidate."""
        path = os.path.join(folder, "survey")
        self.assertEqual(checkpoint_candidate_problems(path, require_candidate=False), [])
        tracker = tracking.Tracker(path)
        try:
            return survey_of(tracker)
        finally: close(tracker)

    def test_every_operation_cut_leaves_before_or_after(self):
        before = self.boot(self.copy("before"))
        self.sizes = {}
        for name, action in ACTIONS:
            with self.subTest(action=name):
                done = self.copy("after")
                self.load_and_act(os.path.join(done, "survey"), action)
                after = self.boot(done)
                probe = self.copy("probe")
                with Injector(probe) as injector:
                    self.load_and_act(os.path.join(probe, "survey"), action)
                total = injector.count
                self.assertGreater(total, 0)
                self.sizes[name] = total
                outcomes = []
                for crash_at in range(1, total + 1):
                    label = "%s: crash at write %d of %d" % (name, crash_at, total)
                    run, image = self.copy("run"), os.path.join(self.tmp.name, "image")
                    if os.path.exists(image): shutil.rmtree(image)
                    with Injector(run, image, crash_at):
                        with self.assertRaises(PowerCut, msg=label):
                            self.load_and_act(os.path.join(run, "survey"), action)
                    first = self.boot(image)
                    self.assertIn(first, (before, after), label)
                    self.assertEqual(self.boot(image), first, label + ": second boot")
                    outcomes.append(first == after)
                if before != after:
                    self.assertEqual(outcomes, sorted(outcomes), name)
                    self.assertTrue(outcomes[-1] or after == before, name)


class JournalLoadBlockCuts(_Frozen, unittest.TestCase):
    """Cut before every LittleFS block write of the load and the action; never skipped."""

    def setUp(self):
        super().setUp()
        require_littlefs(self)
        import lfs_image
        import storage_budget_fixtures
        self.lfs_image = lfs_image
        with lfs_image.Volume(blocks=storage_budget_fixtures.SEEDED_BLOCKS) as volume:
            storage_budget_fixtures.seed_root(volume)
            tracker = tracking.Tracker("tracking")
            try: journal_store(tracker)
            finally: close(tracker)
            self.base = volume.image()

    def boot(self, image):
        """(survey, image after the boot); every candidate validates."""
        volume = self.lfs_image.Volume(image)
        with volume:
            self.assertEqual(checkpoint_candidate_problems("tracking", require_candidate=False),
                             [])
            tracker = tracking.Tracker("tracking")
            try: value = survey_of(tracker)
            finally: close(tracker)
        return value, volume.image()

    def act(self, action, cuts=()):
        volume = self.lfs_image.Volume(self.base)
        with volume:
            start = volume.context.writes
            volume.cut_before(*(start + cut for cut in cuts))
            self.load_and_act("tracking", action)
            total = volume.context.writes - start
        return total, {write - start: image for write, image in volume.images().items()}

    def test_every_block_write_cut_leaves_before_or_after(self):
        before = self.boot(self.base)[0]
        self.sizes = {}
        for name, action in ACTIONS:
            with self.subTest(action=name):
                total, _images = self.act(action)
                self.assertGreater(total, 0)
                self.sizes[name] = total
                _total, images = self.act(action, range(total + 1))
                after = self.boot(images[total])[0]
                # A compaction changes no survey: every cut leaves it as it was.
                self.assertEqual(after == before, name == "compact")
                outcomes = []
                for write in range(total + 1):
                    label = "%s: cut before block write %d of %d" % (name, write, total)
                    first, booted = self.boot(images[write])
                    self.assertIn(first, (before, after), label)
                    self.assertEqual(self.boot(booted)[0], first, label + ": second boot")
                    outcomes.append(first == after)
                if name != "compact":
                    self.assertFalse(outcomes[0]); self.assertTrue(outcomes[-1])
                    self.assertEqual(outcomes, sorted(outcomes))


if __name__ == "__main__":
    unittest.main()
