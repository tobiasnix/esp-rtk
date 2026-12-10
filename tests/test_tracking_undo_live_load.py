# SPDX-License-Identifier: AGPL-3.0-only
"""#56 host criterion: the live snapshot's undo candidate costs no flash reads at 5000 points.

The tracker keeps 5000 recorded points in two projects (a route line and object points each).
live_status() builds the tracking part of every /api/ui/live poll, including undo_candidate.
Operation counts are asserted; timings are measured robustly (warmup, median) and only bounded
by a generous absolute ceiling, because a CI machine's noise must not fail the suite. Set
ESP_RTK_BENCH_REPORT=1 to print the measured numbers.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import builtins
import dis
import os
import random
import statistics
import sys
import tempfile
import time
import tracemalloc
import unittest
from unittest import mock

from fakes import FIX
import tracking
from pointstore import FlashPointStore
from tracking.recording import RecordingMixin

PROJECTS, VERTICES, ASSETS = 2, 1800, 700  # 2 x (1800 + 700) = 5000 points
POLLS, RUNS = 40, 9
CEILING_MS = 25.0  # host median per live_status(); about 200 times the measured value


def fix_at(index):
    lon_e8 = FIX["lon_e8"] + index * 2000
    return dict(FIX, lon=lon_e8 / 1e8, lon_e8=lon_e8)


def median_ms(call):
    """Median per-call milliseconds over RUNS batches of POLLS calls after one warmup batch."""
    for _ in range(POLLS):
        call()
    runs = []
    for _ in range(RUNS):
        started = time.perf_counter()
        for _ in range(POLLS):
            call()
        runs.append((time.perf_counter() - started) * 1000 / POLLS)
    return statistics.median(runs)


class ReadCounter:
    """Counts flash access of the point store: file opens (every seek/read follows one) and decodes.

    read() calls are counted separately: a read() served from the 32-record point cache touches no flash."""
    def __init__(self, tracker):
        self.tracker, self.root = tracker, tracker.point_store.path
        self.reads = self.decodes = self.opens = 0  # reads: record fetches, flash or cache

    def __enter__(self):
        store, counter = self.tracker.point_store, self
        read, decode, opener = FlashPointStore.read, store._decode, builtins.open

        def counted_read(this, *args, **kwargs):
            counter.reads += 1
            return read(this, *args, **kwargs)

        def counted_decode(*args, **kwargs):
            counter.decodes += 1
            return decode(*args, **kwargs)

        def counted_open(path, *args, **kwargs):
            if str(path).startswith(os.path.dirname(counter.root)):
                counter.opens += 1
            return opener(path, *args, **kwargs)

        self.patches = [mock.patch.object(FlashPointStore, "read", counted_read),
                        mock.patch.object(store, "_decode", counted_decode),
                        mock.patch.object(builtins, "open", counted_open)]
        for patch in self.patches:
            patch.start()
        return self

    def __exit__(self, *exc):
        for patch in self.patches:
            patch.stop()

    @property
    def total(self):
        """Flash accesses only."""
        return self.decodes + self.opens


def reference_undo_candidate(self, project, detail=False):
    """The selection before #56's allocation-free scan: one key tuple per object point (copied verbatim)."""
    candidate, coordinate, selected, owner = None, None, None, None
    for point in project["points"]:
        key = (point["measurement"].get("record_order", 0),
               "asset", point["id"], None)
        if candidate is None or key > candidate:
            candidate, coordinate = key, point["coordinate"]
            selected, owner = point["measurement"], point
    for line in project["lines"]:
        if line.get("state") != "finished" and line["measurements"]:
            measurement = line["measurements"][-1]
            key = (measurement.get("record_order", 0),
                   "vertex", line["id"], line["id"])
            if candidate is None or key > candidate:
                candidate, coordinate = key, line["coordinates"][-1]
                selected, owner = measurement, line
    if candidate is None:
        return None
    record_order, kind, feature_id, line_id = candidate
    index = None
    if kind == "asset":
        label = owner.get("name") or "Object point"
    else:
        index = len(owner["measurements"])
        label = "%s \u00b7 V-%d" % (owner.get("name", "Line"), index)
    return {"kind": kind, "feature_id": feature_id, "line_id": line_id, "label": label,
            "index": index, "record_order": record_order, "coordinate": list(coordinate),
            "measurement": selected}


class CandidateHost:
    """The attributes _undo_candidate reads from the tracker."""
    _request_tags = ()
    inventory_epoch = "epoch"


def synthetic_project(rng, points, lines):
    """Records with small id and record_order ranges, so ties, missing orders and open lines all occur."""
    def measurement():
        item = {"quality": {"accepted": True}, "fix_quality": 4}
        if rng.random() < 0.85:
            item["record_order"] = rng.randint(1, max(2, points // 2 + 2))
        return item
    return {"id": "p", "points": [
        {"id": "o%d" % rng.randint(0, 9), "name": rng.choice(["", "Tree", "Pole"]),
         "coordinate": [rng.randint(0, 99), 1, 2], "measurement": measurement()}
        for _ in range(points)],
        "lines": [{"id": "l%d" % rng.randint(0, 3), "name": "Line",
                   "state": rng.choice(["recording", "paused", "finished"]),
                   "measurements": [measurement() for _ in range(rng.randint(0, 3))],
                   "coordinates": [[1, 2, 3]] * 3} for _ in range(lines)]}


class TestUndoCandidateSelection(unittest.TestCase):
    def test_selection_equals_the_tuple_per_point_reference(self):
        rng, kinds = random.Random(56), set()
        for case in range(400):
            project = synthetic_project(rng, rng.randint(0, 12), rng.randint(0, 4))
            actual = RecordingMixin._undo_candidate(CandidateHost(), project)
            expected = reference_undo_candidate(None, project)
            if expected is None:
                self.assertIsNone(actual, case)
                continue
            kinds.add(expected["kind"])
            for key in ("kind", "feature_id", "line_id", "label", "index", "record_order", "coordinate"):
                self.assertEqual(actual[key], expected[key], (case, key))
            quality = tracking.recording._record_quality(expected["measurement"])
            self.assertEqual(actual["quality"], quality, case)
        self.assertEqual(kinds, {"asset", "vertex"})  # both outcomes were exercised

    def test_ties_keep_the_first_point_and_let_an_open_line_win_an_equal_order(self):
        host = CandidateHost()
        point = lambda ident, order: {"id": ident, "name": ident, "coordinate": [0, 0, 0],  # noqa: E731
                                      "measurement": {} if order is None else {"record_order": order}}
        project = {"id": "p", "points": [point("b", 5), point("a", 5), point("c", 5), point("z", None)],
                   "lines": []}
        self.assertEqual(RecordingMixin._undo_candidate(host, project)["feature_id"], "c")
        project["points"] = [point("a", 5), point("a", 5)]
        project["points"][1]["name"] = "second"
        self.assertEqual(RecordingMixin._undo_candidate(host, project)["label"], "a")  # first of equal keys
        project["lines"] = [{"id": "l", "name": "Line", "state": "recording", "coordinates": [[1, 1, 1]],
                             "measurements": [{"record_order": 5}]}]
        self.assertEqual(RecordingMixin._undo_candidate(host, project)["kind"], "vertex")
        project["lines"][0]["state"] = "finished"
        self.assertEqual(RecordingMixin._undo_candidate(host, project)["kind"], "asset")

    def test_point_scan_allocates_nothing_per_point(self):
        # Structural: the loop over the object points builds no tuple, list or dict.
        instructions = list(dis.get_instructions(RecordingMixin._undo_candidate))
        loop = next(item for item in instructions if item.opname == "FOR_ITER")
        body = [item.opname for item in instructions if loop.offset < item.offset < loop.argval]
        self.assertTrue(body)
        self.assertEqual([name for name in body if name.startswith("BUILD_")], [])
        # Dynamic: the traced peak does not grow with the number of points (freed temporaries would
        # not show here, hence also the check above).
        host, peaks = CandidateHost(), {}
        for count in (100, 2000):
            project = synthetic_project(random.Random(count), count, 2)
            RecordingMixin._undo_candidate(host, project)
            tracemalloc.start()
            try:
                RecordingMixin._undo_candidate(host, project)
                peaks[count] = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
        self.assertLess(peaks[2000], peaks[100] + 2048, peaks)


class TestUndoCandidateLiveLoad(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-undo-live-")
        cls.addClassCleanup(cls.tmp.cleanup)
        patcher = mock.patch.object(tracking.Tracker, "storage_capacity", return_value={
            "free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
            "estimated_temporary_bytes": 16_384, "writable": True})
        patcher.start()
        cls.addClassCleanup(patcher.stop)
        tracker = tracking.Tracker(os.path.join(cls.tmp.name, "tracking"))
        cls.addClassCleanup(tracker.point_store.close)
        cls.addClassCleanup(tracker._sync_journal, True)
        for number in range(PROJECTS):
            tracker.create_project("Project %d" % number)
            tracker.start_line("Route %d" % number, 0.2, recording_mode="route")
            for index in range(VERTICES):
                tracker.add_vertex(fix_at(index), "automatic")
            for index in range(ASSETS):
                tracker.add_asset("tree", "O-%d" % index, "", fix_at(index),
                                  link_to_active_line=False)
            if number < PROJECTS - 1:
                tracker.set_line_state("finish")
        cls.tracker = tracker

    def setUp(self):
        self.assertEqual(sum(len(p["points"]) + sum(len(l["coordinates"]) for l in p["lines"])
                             for p in self.tracker.projects), PROJECTS * (VERTICES + ASSETS))

    def reference_candidate(self, project):
        """Independent full scan over the stored records: the newest record order wins."""
        best = None
        for point in project["points"]:
            order = point["measurement"].get("record_order", 0)
            if best is None or order > best[0]:
                best = (order, "asset", point["id"])
        for line in project["lines"]:
            if line.get("state") != "finished" and line["measurements"]:
                order = line["measurements"][-1].get("record_order", 0)
                if best is None or order > best[0]:
                    best = (order, "vertex", line["id"])
        return best

    def test_live_status_has_no_flash_reads_in_both_candidate_positions(self):
        tracker = self.tracker
        limit = tracker.max_features
        tracker.max_features = PROJECTS * (VERTICES + ASSETS) + 1  # room for one more vertex
        self.addCleanup(setattr, tracker, "max_features", limit)
        for position in ("asset", "vertex"):
            if position == "vertex":
                tracker.add_vertex(fix_at(VERTICES), "automatic")  # newer than every object point
                self.addCleanup(tracker.undo_last)  # back to the shared 5000-point state
            tracker.live_status()  # the first call may fill the 32-record point cache
            with ReadCounter(tracker) as counter:
                for _ in range(POLLS):
                    live = tracker.live_status()
            self.assertEqual((counter.decodes, counter.opens), (0, 0), position)
            self.assertLessEqual(counter.reads, 4 * POLLS, position)  # cache hits, independent of the point count
            candidate = live["undo_candidate"]
            self.assertEqual(candidate["kind"], position)
            reference = self.reference_candidate(tracker._project())
            self.assertEqual((candidate["record_order"], candidate["kind"], candidate["feature_id"]),
                             reference)
            self.assertEqual(candidate["quality"]["a"], True)

    def test_cold_cache_costs_a_bounded_number_of_reads_then_none(self):
        tracker = self.tracker
        tracker.point_store.close_cache()
        with ReadCounter(tracker) as cold:
            tracker.live_status()
        # The active line's last_point reads one record from flash; nothing scales with the points.
        self.assertLessEqual(cold.total, 4)
        with ReadCounter(tracker) as warm:
            tracker.live_status()
        self.assertEqual(warm.total, 0)

    def test_candidate_scan_is_one_pass_over_the_active_project(self):
        tracker = self.tracker
        project = tracker._project()
        seen = []

        class Counting(list):
            def __iter__(self):
                for item in list.__iter__(self):
                    seen.append(1)
                    yield item

        original = project["points"]
        project["points"] = Counting(original)
        try:
            tracker._undo_candidate(project)
        finally:
            project["points"] = original
        # O(points of the active project) per poll: documented, never more than one pass.
        self.assertEqual(len(seen), len(original))

    def test_live_status_time_against_a_stub_without_undo_candidate(self):
        tracker = self.tracker
        real = median_ms(tracker.live_status)
        with mock.patch.object(tracker, "_undo_candidate", return_value=None):
            stub = median_ms(tracker.live_status)
        candidate = median_ms(lambda: tracker._undo_candidate(tracker._project()))
        project = tracker._project()
        before = median_ms(lambda: reference_undo_candidate(None, project))  # old scan, without the result tail
        ratio = real / stub if stub else float("inf")
        if os.environ.get("ESP_RTK_BENCH_REPORT"):
            print("\nundo-live-bench points=%d active_points=%d live_status=%.4f ms stub=%.4f ms "
                  "candidate=%.4f ms (old scan %.4f ms) ratio=%.2f" % (
                      PROJECTS * (VERTICES + ASSETS), len(tracker._project()["points"]),
                      real, stub, candidate, before, ratio), file=sys.stderr)
        # Timing is a reported metric; only a pathological regression fails.
        self.assertLess(real, CEILING_MS)
        self.assertLess(candidate, CEILING_MS)


if __name__ == "__main__":
    unittest.main()
