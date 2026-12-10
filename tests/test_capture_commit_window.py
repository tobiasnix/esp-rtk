# SPDX-License-Identifier: AGPL-3.0-only
"""#138 T8.1 (#135): a capture that commits while a compaction is in its
post-publication phase keeps the store loadable.

The idle checkpoint runs with allow_recording=True, so a waiting capture
admitted before it may reach its commit boundary while the compaction runs.
Its post-publication phase starts when the checkpoint, the history fence and
the journal retirement are durable: the point-store rewrite (verification of
the replacement, then its manifest publication) and the cleanup of the old
point segments. Every cooperative yield of that phase is enumerated from a
reference run, by the production frame that yields (never by a hand-picked
count). For each yield, for an object point and for a line vertex, and for a
store whose rewrite keeps its segments and one whose rewrite starts a new
generation, the real waiting capture (POST /api/tracking with wait_sec) is
released at that yield. At that yield and at every later one, and after the
compaction, the store is copied as it is on disk without syncing (a power
cut) and a fresh tracker loads the copy: the copy must load without a cause,
every checkpoint candidate must be usable, and the survey must be the one
before the compaction plus exactly the capture. The same enumeration runs on
a LittleFS image, where the copy is the flash image at that instant.
"""
from wait_capture_fixtures import FIXED_EPOCH, FIXED_TIME, answer, good_fix, post
import asyncio
import contextlib
import copy
import os
import shutil
import sys
import tempfile
import time
import unittest
import warnings
from unittest import mock

import support
from support import state, web
from measurement import MeasurementSession
from measurement_fixtures import FakeReceiver
import pointstore
import tracking
import tracking.core
from restore_power_cut_fixtures import SEGMENT_BYTES, close, fix, littlefs
from maintenance_fixtures import (MICROPYTHON, assert_store_reloads,
                                  checkpoint_candidate_problems, journal_audit,
                                  mutation_trace, survey_of)

WRITABLE = {"free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
            "estimated_temporary_bytes": 16_384, "writable": True}
# Vertices of the recording line before the compaction. With some, the rewrite
# keeps their segments in place; with none, no segment holds an active line
# and the rewrite publishes a new generation.
SHAPES = (("kept segments", 4), ("new generation", 0))
KINDS = ("point", "vertex")
DROPPED_VERTICES = 6                 # one segment each: one cleanup yield each
BODIES = {"point": {"action": "add_asset", "object_type": "tree", "name": "Window point",
                    "note": "", "samples": 1, "request_id": "window-point", "wait_sec": 30},
          "vertex": {"action": "add_vertex", "samples": 1, "request_id": "window-vertex",
                     "wait_sec": 30}}
CLOSED, OPEN = good_fix(40, sats=3), good_fix(41, lon=8.0001)
STORE = "survey"

_REWRITE = pointstore.FlashPointStore.rewrite_async.__code__
_COMPACT_REWRITE = tracking.Tracker._compact_rewrite_async.__code__
_RETIRE_METADATA = tracking.Tracker._retire_reactivation_metadata.__code__
_COMPACT = tracking.Tracker.compact_async.__code__
_SURVEY_CHANGED = ("Checkpoint changed; remaining journal retained.",
                   "Survey changed during metadata retirement.")


def window_phase(frame):
    """The post-publication phase of a compaction yield made by frame, or None.

    "rewrite": the point-store rewrite before its manifest publication (also
    the yield that precedes it); "cleanup": after the publication, while old
    point segments are removed (rewrite_async's committed is set); "metadata":
    the reactivation metadata retirement; None: earlier compaction steps."""
    phase = None
    while frame is not None:
        code = frame.f_code
        if code is _REWRITE:
            return "cleanup" if frame.f_locals.get("committed") else "rewrite"
        if code is _COMPACT_REWRITE:
            phase = phase or "rewrite"
        elif code is _RETIRE_METADATA:
            phase = phase or "metadata"
        elif code is _COMPACT:
            return phase
        frame = frame.f_back
    return phase


def build(tracker, vertices):
    """Dropped (a finished line) and Kept (a recording line, an object point);
    checkpoint C lists both; then Dropped is deleted, so the next compaction
    writes a checkpoint without its line and the rewrite drops its segments."""
    dropped = tracker.create_project("Dropped")["id"]
    tracker.start_line("Dropped line", .2)
    for index in range(DROPPED_VERTICES):
        tracker.add_vertex(fix(10 + index, 3))
    tracker.set_line_state("finish")
    tracker.create_project("Kept")
    tracker.start_line("Kept line", .2)
    for index in range(vertices):
        tracker.add_vertex(fix(index, 1))
    tracker.add_asset("tree", "Kept point", "", fix(50, 2))
    tracker.compact()
    tracker.delete_project(dropped)


def without_capture(survey, kind):
    """(survey without the captured object, the captured coordinate)."""
    survey = copy.deepcopy(survey)
    project = [item for item in survey["projects"] if item["name"] == "Kept"][0]
    if kind == "point":
        return survey, project["points"].pop()["coordinate"]
    line = [item for item in project["lines"] if item["name"] == "Kept line"][0]
    line["measurements"].pop()
    return survey, line["coordinates"].pop()


class _Window:
    """Numbers the compaction's post-publication yields and releases the capture.

    At yield `target` the gate opens and the loop runs until the waiting
    capture answered (it commits during this yield); at that yield and every
    later one check(phase) runs while the compaction is suspended."""

    def __init__(self, target, receiver, check):
        self.target, self.receiver, self.check = target, receiver, check
        self.task = self.capture = None
        self.phases = []
        self.trace, self.start = None, None     # mutation trace, its length at yield 0
        self.folder = None

    async def sleep_ms(self, ms):
        if self.task is not None and asyncio.current_task() is self.task:
            phase = window_phase(sys._getframe(1))
            if phase is not None:
                index = len(self.phases)
                self.phases.append(phase)
                if index == 0 and self.trace is not None:
                    self.start = len(self.trace)
                if index == self.target:
                    self.receiver.last_fix = OPEN
                    for _ in range(1000):
                        if self.capture.done(): break
                        await asyncio.sleep(0)
                if self.target is not None and index >= self.target:
                    self.check(phase)
        await asyncio.sleep(0)


class CaptureCommitWindowTests(unittest.TestCase):
    """On the host file system: a copy of the folder is the power cut."""

    maxDiff = None

    def setUp(self):
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(time, "time", return_value=FIXED_TIME),
                      mock.patch.object(tracking.core, "_new_inventory_epoch",
                                        return_value=FIXED_EPOCH),
                      mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value=WRITABLE),
                      mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", SEGMENT_BYTES),
                      mock.patch.dict(state.app.stats), mock.patch.object(state.app, "errors", []),
                      mock.patch.object(web, "_admin_allowed", return_value=True),
                      mock.patch.object(web, "log"),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-commit-window-")
        self.addCleanup(self.tmp.cleanup)
        self.native = os.path.exists(MICROPYTHON)

    # --- backend: a folder on the host file system ---------------------------

    def base(self, vertices):
        folder = os.path.join(self.tmp.name, "base-%d" % vertices)
        os.mkdir(folder)
        tracker = tracking.Tracker(os.path.join(folder, STORE))
        try: build(tracker, vertices)
        finally: close(tracker)
        return folder

    @contextlib.contextmanager
    def mounted(self, base):
        """The store path of a fresh copy of base; self.trace logs its mutations."""
        folder = os.path.join(self.tmp.name, "run")
        shutil.rmtree(folder, True)
        shutil.copytree(base, folder)
        with mutation_trace(folder) as trace:
            self.trace = trace.log
            yield os.path.join(folder, STORE)

    def assert_reloads(self, tracker, expected, label):
        """The power cut now: the folder as it is on disk loads to expected."""
        if self.audit:
            report = journal_audit(os.path.dirname(tracker.path), STORE)
            self.assertEqual(report["load"], {"state": "ready", "cause": None}, label)
            self.assertEqual(report["reasons"], [] if self.native else ["native_unavailable"],
                             label)
        with self.subTest(copy=label):
            assert_store_reloads(self, tracker, expected)

    # --- the enumeration -----------------------------------------------------

    audit = True
    backend = "host"

    def run_case(self, base, kind, target, label):
        """One compaction of a copy of base with the capture released at yield target.

        Returns (the window, outcome of the compaction)."""
        receiver = FakeReceiver(last_fix=CLOSED)
        session = MeasurementSession(receiver)
        box = {}

        def check(phase):
            tracker, index = box["tracker"], len(window.phases) - 1
            if index == target:
                # Released at this yield, it commits before the compaction resumes.
                self.assertTrue(window.capture.done(), label)
                box["after"] = self.saved(window.capture, tracker, box["before"], kind, label)
            self.assert_reloads(tracker, box.get("after", box["before"]),
                                "%s, cut at yield %d (%s)" % (label, index, phase))
        window = _Window(target, receiver, check)
        self.trace = None
        with self.mounted(base) as path, \
                mock.patch("uasyncio.sleep_ms", window.sleep_ms), \
                mock.patch.object(web, "measurement_session", session):
            tracker = box["tracker"] = tracking.Tracker(path)
            box["before"] = survey_of(tracker)
            window.trace, window.folder = self.trace, os.path.dirname(path)
            try:
                with mock.patch.object(web, "tracker", tracker):
                    outcome = asyncio.run(self.scenario(tracker, kind, window, session))
                # Released at a yield, the capture was saved there (check).
                self.assertEqual("after" in box, target is not None, label)
                self.assert_reloads(tracker, box.get("after", box["before"]),
                                    label + ", after the compaction")
            finally:
                close(tracker)
        return window, outcome

    async def scenario(self, tracker, kind, window, session):
        window.capture = asyncio.ensure_future(post([], BODIES[kind]))
        for _ in range(1000):
            if session.active(): break
            await asyncio.sleep(0)
        self.assertTrue(session.active())                  # admitted and waiting

        async def compaction():                            # as run_worker runs it
            async with tracker.maintenance("tracking_checkpoint", allow_recording=True):
                await tracker.compact_async()
        window.task = asyncio.ensure_future(compaction())
        try:
            await window.task
            outcome = "completed"
        except ValueError as error:
            self.assertIn(str(error), _SURVEY_CHANGED)
            outcome = "refused: survey changed"
        if window.target is None:
            cancelled = await post([], {"action": "cancel_measurement"})
            self.assertIn("200 OK", cancelled)
        await window.capture
        return outcome

    def saved(self, capture, tracker, before, kind, label):
        """The capture answered saved; the live survey is before plus exactly it."""
        status, payload, _body = answer(capture.result())
        self.assertEqual(status, "HTTP/1.0 200 OK", (label, payload))
        # A waiting capture answers the stored object: the point, or the vertex's measurement.
        if kind == "point":
            self.assertEqual(payload.get("name"), "Window point", (label, payload))
        else:
            self.assertEqual(payload.get("request_id"), "window-vertex", (label, payload))
        after = survey_of(tracker)
        rest, coordinate = without_capture(after, kind)
        self.assertEqual(rest, before, label)
        self.assertEqual(coordinate, [OPEN["lon_e8"], OPEN["lat_e8"], OPEN["alt_mm"]], label)
        return after

    def test_waiting_capture_during_post_publication_cleanup_survives_reload(self):
        for shape, vertices in SHAPES:
            base = self.base(vertices)
            for kind in KINDS:
                # The reference run: the capture waits through the whole compaction.
                window, outcome = self.run_case(base, kind, None, "reference")
                self.assertEqual(outcome, "completed")
                reference = window.phases
                self.assert_window(window, shape)
                for target in range(len(reference)):
                    label = "%s, %s, %s capture at yield %d of %d (%s)" % (
                        self.backend, shape, kind, target, len(reference), reference[target])
                    with self.subTest(case=label):
                        run, _outcome = self.run_case(base, kind, target, label)
                        # The window up to the release is the reference's.
                        self.assertEqual(run.phases[:target + 1], reference[:target + 1], label)

    def assert_window(self, window, shape):
        """The window holds rewrite yields, then cleanup yields, nothing else.

        On the host the mutation trace shows that the checkpoint publication,
        the history fence and the journal retirement all precede the window."""
        phases = window.phases
        if window.trace is not None:
            earlier, inside = window.trace[:window.start], window.trace[window.start:]

            def named(entries, kind, part):
                # The store's own files only: reload copies are traced too.
                return [entry for entry in entries
                        if entry[0] == kind and os.path.dirname(entry[-1]) == window.folder and
                        part in os.path.basename(entry[-1])]
            self.assertTrue(named(earlier, "rename", ".checkpoint.json"), shape)
            self.assertTrue(named(earlier, "rename", ".journal-history.json"), shape)
            self.assertTrue(named(earlier, "remove", ".segment-"), shape)
            for kind in ("open_w", "open_a", "rename", "remove"):
                for part in (".checkpoint.json", ".journal-history.json", ".segment-"):
                    self.assertEqual(named(inside, kind, part), [], shape)
        self.assertIn("rewrite", phases, shape)
        self.assertIn("cleanup", phases, shape)
        first_cleanup = phases.index("cleanup")
        self.assertEqual(set(phases[:first_cleanup]), {"rewrite"}, shape)
        self.assertEqual(set(phases[first_cleanup:]), {"cleanup"}, shape)
        self.assertEqual(phases.count("cleanup"), DROPPED_VERTICES, shape)


@unittest.skipUnless(littlefs, "littlefs-python not installed")
class LittleFsCaptureCommitWindowTests(CaptureCommitWindowTests):
    """On a LittleFS image: the image at the yield is the power cut."""

    audit = False
    backend = "littlefs"

    def base(self, vertices):
        import lfs_image
        self.lfs_image = lfs_image
        with lfs_image.Volume() as volume:
            tracker = tracking.Tracker(STORE)
            try: build(tracker, vertices)
            finally: close(tracker)
            return volume.image()

    @contextlib.contextmanager
    def mounted(self, base):
        """The store path on a fresh mount of the image base; no mutation trace."""
        with self.lfs_image.Volume(base) as self.volume:
            yield STORE

    def assert_reloads(self, tracker, expected, label):
        with self.subTest(copy=label), self.lfs_image.Volume(self.volume.image()):
            self.assertEqual(checkpoint_candidate_problems(STORE), [], label)
            for boot in range(2):
                fresh = tracking.Tracker(STORE, autoload=False, point_store_autoload=False)
                try:
                    try: fresh.initialize()
                    except Exception as error:
                        self.fail("%s, boot %d: %s (%s)" % (label, boot + 1,
                                                           fresh.load_cause(error), error))
                    self.assertEqual(survey_of(fresh), expected, "%s, boot %d" % (label, boot + 1))
                finally: close(fresh)


if __name__ == "__main__":
    unittest.main()
