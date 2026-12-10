# SPDX-License-Identifier: AGPL-3.0-only
"""#41 F1: a power cut inside a journal-only project or line event (§2.1).

Every cut leaves the survey as it was before the action or as it is after
it; a second boot agrees with the first; the boot leaves a fresh index; and
the action itself never reaches _write_index. The first class cuts at every
mutating file operation (powercut.Injector), the second at every LittleFS
block write of the action on a crowded synthetic root (lfs_image.Volume).
"""
import functools
import json
import os
import shutil
import tempfile
import unittest
import warnings
from unittest import mock

import support
import pointstore
from support import state  # noqa: F401 - MicroPython compatibility
import tracking
from fakes import FIX
from powercut import Injector, PowerCut
from restore_power_cut_fixtures import close, fix, littlefs
from frame_assignment_fixtures import EXAMPLE, FrameFixture

FROZEN = 800000000


def _second(tracker):
    return next(p["id"] for p in tracker.projects if p["name"] == "Second")


# (name, needs an open line, action(tracker)); every action is one journal-only append.
ACTIONS = (
    ("create_project", False, lambda t: t.create_project("Third")),
    ("select_project", False, lambda t: t.select_project(_second(t))),
    ("rename_project", False, lambda t: t.rename_project(_second(t), "Second renamed")),
    ("delete_project", False, lambda t: t.delete_project(_second(t))),
    ("start_line", False, lambda t: t.start_line("New line", .2)),
    ("pause_line", True, lambda t: t.set_line_state("pause")),
    ("finish_line", True, lambda t: t.set_line_state("finish")),
)


def prepare(tracker, open_line=False):
    """Two projects, closed lines, a compaction (fresh index) and a journal tail (stale index).

    With open_line the first project also has a recording line without points."""
    tracker.create_project("First")
    tracker.start_line("First line", .2)
    for index in range(4): tracker.add_vertex(fix(index))
    tracker.set_line_state("finish")
    tracker._sequence = 50
    tracker.create_project("Second")
    tracker.add_asset("tree", "Second asset", "", FIX, link_to_active_line=False)
    tracker.compact()
    tracker.select_project(tracker.projects[0]["id"])
    if open_line:
        tracker.start_line("Open line", .2)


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
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)

    def run_action(self, tracker, action):
        """action(tracker) with _write_index forbidden; boot steps are outside."""
        tracker._sequence = 100  # a fresh id that no prepared record uses
        with mock.patch.object(tracker, "_write_index",
                               side_effect=AssertionError("index written inside the action")):
            action(tracker)

    def check_boot(self, tracker, read_index):
        """The index after a boot equals the state the boot replayed."""
        found = read_index()
        self.assertEqual({key: found.get(key) for key in tracker._index_state()},
                         tracker._index_state())


class ProjectEventOpCuts(_Frozen, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-project-cut-")
        self.addCleanup(self.tmp.cleanup)
        self.bases = {}
        for open_line in (False, True):
            base = os.path.join(self.tmp.name, "base-%d" % open_line); os.mkdir(base)
            tracker = tracking.Tracker(os.path.join(base, "survey"))
            try: prepare(tracker, open_line)
            finally: close(tracker)
            self.bases[open_line] = base

    def copy(self, name):
        target = os.path.join(self.tmp.name, name)
        if os.path.exists(target): shutil.rmtree(target)
        shutil.copytree(self.base, target)
        return target

    def boot(self, folder):
        tracker = tracking.Tracker(os.path.join(folder, "survey"))
        try:
            value = tracker.backup()
            value["active"] = [tracker.active_project_id, tracker.active_line_id]

            def read_index():
                with open(tracker.index_path) as source: return json.load(source)
            self.check_boot(tracker, read_index)
            return value
        finally: close(tracker)

    def test_every_operation_cut_leaves_before_or_after(self):
        for name, open_line, action in ACTIONS:
            with self.subTest(action=name):
                self.base = self.bases[open_line]
                before = self.boot(self.copy("before"))
                done = self.copy("after")
                tracker = tracking.Tracker(os.path.join(done, "survey"))
                try: self.run_action(tracker, action)
                finally: close(tracker)
                after = self.boot(done)
                self.assertNotEqual(after, before)
                probe = self.copy("probe")
                with Injector(probe) as injector:
                    tracker = tracking.Tracker(os.path.join(probe, "survey"))
                    start = injector.count
                    self.run_action(tracker, action)
                    total = injector.count
                    close(tracker)
                self.assertGreater(total, start)
                for crash_at in range(start + 1, total + 1):
                    label = "%s: crash at write %d (%d..%d)" % (name, crash_at, start + 1, total)
                    run, image = self.copy("run"), os.path.join(self.tmp.name, "image")
                    if os.path.exists(image): shutil.rmtree(image)
                    with Injector(run, image, crash_at):
                        tracker = tracking.Tracker(os.path.join(run, "survey"))
                        with self.assertRaises(PowerCut, msg=label):
                            self.run_action(tracker, action)
                    first = self.boot(image)
                    self.assertIn(first, (before, after), label)
                    self.assertEqual(self.boot(image), first, label)


class _BlockSweep:
    """Cut before every LittleFS block write of an action on a seeded image."""

    def build(self, prepare_store):
        """The image after prepare_store(tracker) and one boot (which refreshes the index)."""
        import lfs_image
        import storage_budget_fixtures
        self.lfs_image = lfs_image
        with lfs_image.Volume(blocks=storage_budget_fixtures.SEEDED_BLOCKS) as volume:
            storage_budget_fixtures.seed_root(volume)
            tracker = tracking.Tracker("tracking")
            try: prepare_store(tracker)
            finally: close(tracker)
            image = volume.image()
        return self.boot(image)[1]

    def boot(self, image):
        """(state, image after the boot)."""
        volume = self.lfs_image.Volume(image)
        with volume:
            tracker = tracking.Tracker("tracking", autoload=False, point_store_autoload=False)
            try:
                tracker.initialize()
                value = tracker.backup()
                value["active"] = [tracker.active_project_id, tracker.active_line_id]

                def read_index():
                    with volume.open(tracker.index_path) as source:
                        return json.loads(source.read())
                self.check_boot(tracker, read_index)
            finally: close(tracker)
        return value, volume.image()

    def act(self, action, cuts=()):
        volume = self.lfs_image.Volume(self.base)
        with volume:
            tracker = tracking.Tracker("tracking")
            start = volume.context.writes
            volume.cut_before(*(start + cut for cut in cuts))
            try: self.run_action(tracker, action)
            finally: close(tracker)
            total = volume.context.writes - start
        return total, {write - start: image for write, image in volume.images().items()}

    def sweep(self, name, action):
        before = self.boot(self.base)[0]
        total, _images = self.act(action)
        self.assertGreater(total, 0)
        _total, images = self.act(action, range(total + 1))
        after = self.boot(images[total])[0]
        self.assertNotEqual(after, before)
        outcomes = []
        for write in range(total + 1):
            label = "%s: cut before block write %d of %d" % (name, write, total)
            first, booted = self.boot(images[write])
            self.assertIn(first, (before, after), label)
            self.assertEqual(self.boot(booted)[0], first, label)
            outcomes.append(first == after)
        self.assertFalse(outcomes[0]); self.assertTrue(outcomes[-1])
        self.assertEqual(outcomes, sorted(outcomes))


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class ProjectEventBlockCuts(_Frozen, _BlockSweep, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.bases = {}
        for open_line in (False, True):
            self.bases[open_line] = self.build(lambda t, open_line=open_line: prepare(t, open_line))

    def test_every_block_write_cut_leaves_before_or_after(self):
        for name, open_line, action in ACTIONS:
            with self.subTest(action=name):
                self.base = self.bases[open_line]
                self.sweep(name, action)


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class FrameAssignmentBlockCuts(_Frozen, _BlockSweep, FrameFixture, unittest.TestCase):
    """Assigning and revoking a frame, cut at every block write including the
    ones after the journal flush (the operation-level injector cannot reach them)."""

    def setUp(self):
        super().setUp()
        self.bases = {}
        for assigned in (False, True):
            def prepare_frames(t, assigned=assigned):
                self.legacy_project(t)
                if assigned:
                    self.assign("p1", EXAMPLE, tracker=t)
            self.bases[assigned] = self.build(prepare_frames)

    def test_assign_and_revoke_leave_before_or_after_at_every_block_write(self):
        def assign(t):
            self.assign("p1", EXAMPLE, tracker=t)

        def revoke(t):
            t.revoke_frame_assignment("p1", t.status()["projects"][0]["frame_assignment"]["token"])
        for name, assigned, action in (("assign", False, assign), ("revoke", True, revoke)):
            with self.subTest(action=name):
                self.base = self.bases[assigned]
                self.sweep(name, action)


# --- #141: a power cut inside the undo of a line vertex ---------------------
# The host suite gives the firmware MicroPython's array (support.DeviceArray: no
# pop, no item deletion), so these sweeps exercise the undo as the board runs it:
# at every mutating file operation and at every LittleFS block write of an image
# whose files have no truncate(), like the board's. The same undo on the native
# MicroPython binary is test_undo_device_runtime.NativePowerCutTests.


def prepare_undo(tracker, segment_vertices):
    """A finished line, then an open line whose last vertex the undo removes."""
    tracker.create_project("Alpha")
    tracker.start_line("Line A", .2)
    for index in range(3): tracker.add_vertex(fix(index))
    tracker.set_line_state("finish")
    tracker.compact()
    tracker.start_line("Line B", .2)
    for index in range(segment_vertices): tracker.add_vertex(fix(10 + index, 1))


def undo(tracker):
    tracker.undo_last()


class UndoDeviceArrayTests(unittest.TestCase):
    def test_the_firmware_gets_the_device_array(self):
        store = pointstore._offsets()
        self.assertFalse(hasattr(store, "pop"))
        with self.assertRaises(AttributeError): store.pop()
        with self.assertRaises(TypeError): del pointstore._copy_offsets([1])[0]


class UndoOpCuts(_Frozen, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-undo-cut-")
        self.addCleanup(self.tmp.cleanup)
        self.base = os.path.join(self.tmp.name, "base"); os.mkdir(self.base)
        tracker = tracking.Tracker(os.path.join(self.base, "survey"))
        try: prepare_undo(tracker, 4)
        finally: close(tracker)

    def copy(self, name):
        target = os.path.join(self.tmp.name, name)
        if os.path.exists(target): shutil.rmtree(target)
        shutil.copytree(self.base, target)
        return target

    def boot(self, folder):
        tracker = tracking.Tracker(os.path.join(folder, "survey"))
        try:
            value = tracker.backup()

            def read_index():
                with open(tracker.index_path) as source: return json.load(source)
            self.check_boot(tracker, read_index)
            return value
        finally: close(tracker)

    def test_every_operation_cut_leaves_before_or_after(self):
        before = self.boot(self.copy("before"))
        done = self.copy("after")
        tracker = tracking.Tracker(os.path.join(done, "survey"))
        try: self.run_action(tracker, undo)
        finally: close(tracker)
        after = self.boot(done)
        self.assertNotEqual(after, before)
        self.assertEqual(len(after["projects"][0]["lines"][1]["coordinates"]), 3)
        probe = self.copy("probe")
        with Injector(probe) as injector:
            tracker = tracking.Tracker(os.path.join(probe, "survey"))
            start = injector.count
            self.run_action(tracker, undo)
            total = injector.count
            close(tracker)
        self.assertGreater(total, start)
        for crash_at in range(start + 1, total + 1):
            label = "crash at write %d (%d..%d)" % (crash_at, start + 1, total)
            run, image = self.copy("run"), os.path.join(self.tmp.name, "image")
            if os.path.exists(image): shutil.rmtree(image)
            with Injector(run, image, crash_at):
                tracker = tracking.Tracker(os.path.join(run, "survey"))
                with self.assertRaises(PowerCut, msg=label):
                    self.run_action(tracker, undo)
            first = self.boot(image)
            self.assertIn(first, (before, after), label)
            self.assertEqual(self.boot(image), first, label)


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class UndoBlockCuts(_Frozen, _BlockSweep, unittest.TestCase):
    def setUp(self):
        super().setUp()
        import lfs_image
        # The board's files have no truncate().
        patch = mock.patch.object(lfs_image, "Volume",
                                  functools.partial(lfs_image.Volume, truncate=False))
        patch.start(); self.addCleanup(patch.stop)

    def test_every_block_write_cut_leaves_before_or_after(self):
        for name, vertices in (("undo", 4), ("undo of the only vertex", 1)):
            with self.subTest(name):
                self.base = self.build(lambda t, count=vertices: prepare_undo(t, count))
                self.sweep(name, undo)


if __name__ == "__main__":
    unittest.main()
