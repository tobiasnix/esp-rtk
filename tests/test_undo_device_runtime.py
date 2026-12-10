# SPDX-License-Identifier: AGPL-3.0-only
"""#141: the undo of a line vertex on the device runtime (MicroPython 1.28).

MicroPython's array has no pop(): rc15's remove_last wrote its tombstone and
raised, and every later scan stopped at that tombstone. The native classes
run the real firmware modules in the MicroPython 1.28 unix port on a LittleFS
RAM volume (native_store_driver.py) and check each step against its reload;
the files of every step also pass the host reload invariant
(maintenance_fixtures.assert_store_reloads). The rc15 classes prove that on
CPython, where array.pop exists, the scan and the undo write the same bytes
in the same order and build the same RAM index as rc15 did.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import base64
import json
import os
import random
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest import mock

import pointstore
import tracking
from maintenance_fixtures import (MICROPYTHON, assert_store_reloads, file_snapshot,
                                  mutation_trace, survey_of)
from rc15_pointstore_reference import rc15_pointstore
from restore_power_cut_fixtures import close, fix

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER = os.path.join(REPO, "tests", "native_store_driver.py")
EXTMOD = os.path.normpath(os.path.join(os.path.dirname(MICROPYTHON), "..", "..", "..", "extmod"))
# The boot refreshes the index; nothing else may appear, grow or move away.
BOOT_FILES = {"survey.index.json"}
# Point segments of about two vertex records (one is 333 to 349 bytes).
ROTATION_BYTES = 700


def coordinates(survey, line=0):
    return [point[:2] for point in survey["projects"][0]["lines"][line]["coordinates"]]


def native(scenario, arg=None, cwd=None):
    """The JSON result of one driver scenario in the native binary.

    The process runs in cwd, by default a fresh empty folder (never the
    caller's working directory)."""
    if not os.path.exists(MICROPYTHON):
        raise unittest.SkipTest("MicroPython 1.28 unix port not built: %s" % MICROPYTHON)
    folder = tempfile.mkdtemp(prefix="esp-rtk-native-undo-")
    try:
        out = os.path.join(folder, "out.json")
        work = cwd or os.path.join(folder, "cwd")
        if cwd is None: os.mkdir(work)
        command = [MICROPYTHON, "-X", "heapsize=256M", DRIVER, REPO, EXTMOD, scenario, out]
        if arg is not None: command.append(str(arg))
        result = subprocess.run(command, capture_output=True, text=True, timeout=600, cwd=work)
        if result.returncode != 0:
            raise AssertionError("native %s failed: %s" % (scenario, result.stderr[-2000:]))
        with open(out) as source: return json.load(source)
    finally:
        shutil.rmtree(folder, True)


_RESULTS = {}


def cached(scenario, arg=None):
    key = (scenario, arg)
    if key not in _RESULTS: _RESULTS[key] = native(scenario, arg)
    return _RESULTS[key]


class _NativeSteps(unittest.TestCase):
    def assert_step_reloads(self, step):
        """Every boot sees the live survey; boots neither grow nor quarantine files."""
        label = step["step"]
        for index, survey in enumerate(step["boots"]):
            self.assertEqual(survey, step["live"], "%s: boot %d" % (label, index + 1))
        before = step["listing"]
        for index, names in enumerate(step["listings"]):
            boot = "%s: boot %d" % (label, index + 1)
            self.assertFalse([name for name in names if name.endswith((".corrupt", ".oversize"))],
                             boot)
            self.assertEqual(set(names) - set(before), set(names) & BOOT_FILES - set(before), boot)
            for name, size in before.items():
                self.assertEqual(names.get(name), size, "%s: %s" % (boot, name))
            self.assertEqual(names, step["listings"][0], boot)

    def assert_host_reloads(self, step):
        """The step's files on the host: the reload invariant of maintenance_fixtures."""
        folder = tempfile.mkdtemp(prefix="esp-rtk-native-files-")
        self.addCleanup(shutil.rmtree, folder, True)
        for name, data in step["files"].items():
            with open(os.path.join(folder, name), "wb") as target:
                target.write(base64.b64decode(data))
        holder = types.SimpleNamespace(path=os.path.join(folder, "survey"))
        assert_store_reloads(self, holder, step["live"])

    def assert_steps(self, steps):
        for step in steps:
            with self.subTest(step=step["step"]):
                self.assertEqual(step["outcome"], "ok")
                self.assert_step_reloads(step)
                self.assert_host_reloads(step)


class NativeUndoTests(_NativeSteps):
    """(a)-(d): record, undo the last vertex, record again; MicroPython 1.28 on LittleFS."""

    def setUp(self):
        self.steps = dict((step["step"], step) for step in cached("undo"))

    def test_a_the_undo_returns_normally(self):
        self.assertEqual(self.steps["undo"]["outcome"], "ok")

    def test_b_a_reload_after_the_undo_has_every_vertex_but_the_undone_one(self):
        recorded, undone = self.steps["recorded"]["live"], self.steps["undo"]["live"]
        self.assertEqual(coordinates(undone), coordinates(recorded)[:4])
        for survey in self.steps["undo"]["boots"]:
            self.assertEqual(survey, undone)

    def test_c_vertices_after_the_undo_survive_reloads(self):
        more = self.steps["more"]
        expected = coordinates(self.steps["recorded"]["live"])[:4] + [
            [800000000 + index * 2000, 5000000000] for index in (10, 11)]
        self.assertEqual(coordinates(more["live"]), expected)
        for survey in more["boots"]:
            self.assertEqual(survey, more["live"])

    def test_d_reloads_grow_no_file_and_quarantine_nothing(self):
        for step in self.steps.values():
            with self.subTest(step=step["step"]):
                self.assert_step_reloads(step)

    def test_every_step_passes_the_host_reload_invariant(self):
        self.assert_steps(self.steps.values())


class NativeUndoMaintenanceTests(_NativeSteps):
    """(e)-(g): compaction, undo to an empty line, undo across point segments."""

    def test_e_compaction_after_the_undo_succeeds_and_reloads_to_the_same_survey(self):
        steps = cached("compact")
        self.assert_steps(steps)
        undo, compact, after = steps
        self.assertEqual(compact["live"], undo["live"])
        self.assertEqual(len(coordinates(compact["live"])), 4)
        # The compaction published its checkpoint and retired the journal segment;
        # its strict point-store probe read the tombstone row (rc15: ValueError).
        self.assertIn("survey.checkpoint.json", compact["listing"])
        self.assertIn("survey.segment-000001.jsonl", undo["listing"])
        self.assertNotIn("survey.segment-000001.jsonl", compact["listing"])
        self.assertEqual(len(coordinates(after["live"])), 5)

    def test_f_undo_every_vertex_down_to_an_empty_line(self):
        steps = cached("undo_all")
        for count, step in zip((3, 2, 1, 0), steps[:4]):
            with self.subTest(step=step["step"]):
                self.assertEqual(step["outcome"], "ok")
                self.assertEqual(len(coordinates(step["live"])), count)
                self.assert_step_reloads(step)
                self.assert_host_reloads(step)
        empty, again = steps[4:]
        self.assertEqual(empty["outcome"], "ValueError: No recorded point can be undone.")
        self.assertEqual(empty["live"], steps[3]["live"])
        self.assert_step_reloads(empty)
        self.assertEqual(again["outcome"], "ok")
        self.assertEqual(coordinates(again["live"]), [[800000000 + 30 * 2000, 5000000000]])
        self.assert_step_reloads(again)
        self.assert_host_reloads(again)

    def test_g_undo_across_point_segment_boundaries(self):
        steps = cached("rotation", ROTATION_BYTES)
        self.assert_steps(steps)
        recorded = dict((step["step"], step) for step in steps)
        first = coordinates(recorded["recorded"]["live"])
        self.assertEqual(len(first), 5)
        for index in range(3):
            self.assertEqual(coordinates(recorded["undo %d" % (index + 1)]["live"]),
                             first[:4 - index])
        added = [[800000000 + index * 2000, 5000000000] for index in (40, 41)]
        self.assertEqual(coordinates(recorded["undo 4"]["live"]), first[:2] + added)
        self.assertEqual(recorded["compact"]["live"], recorded["undo 4"]["live"])
        # The undos crossed segments: more than two point segments.
        segments = [set(name for name in step["listing"] if name.endswith(".pjs"))
                    for step in steps]
        self.assertGreater(max(len(names) for names in segments), 2, segments)
        # "undo 4" opened a segment that holds its tombstone and nothing else.
        index = [step["step"] for step in steps].index("undo 4")
        opened = segments[index] - segments[index - 1]
        self.assertEqual(len(opened), 1, segments)
        data = base64.b64decode(steps[index]["files"][opened.pop()])
        rows = [json.loads(row) for row in data.decode().splitlines()]
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(len(rows[0]), 3, rows)           # [marker, order, line]: a tombstone
        self.assertTrue(data.endswith(b"\n"))
        # Its reloads (assert_steps) and the compaction after it see the same survey.
        self.assertEqual(steps[index + 1]["step"], "compact")


class NativePowerCutTests(unittest.TestCase):
    """(h): a power cut before every LittleFS block write of one undo."""

    def test_every_cut_loads_to_before_or_after_the_undo(self):
        result = cached("cuts")
        self.assertEqual(result["outcome"], "ok")
        before, after = result["before"], result["after"]
        self.assertIsInstance(before, dict); self.assertIsInstance(after, dict)
        self.assertEqual(len(coordinates(before)), 5)
        self.assertEqual(coordinates(after), coordinates(before)[:4])
        self.assertGreater(len(result["runs"]), 1)
        outcomes = []
        for index, run in enumerate(result["runs"]):
            label = "cut before block write %d of %d" % (index, len(result["runs"]) - 1)
            self.assertIn(run["first"], (before, after), label)
            self.assertEqual(run["second"], run["first"], label)
            outcomes.append(run["first"] == after)
        self.assertFalse(outcomes[0]); self.assertTrue(outcomes[-1])
        self.assertEqual(outcomes, sorted(outcomes))


class NativeTombstoneLoadTests(unittest.TestCase):
    """A host-written store with tombstone rows loads natively to the CPython survey."""

    def test_host_written_tombstones_load_natively_as_on_cpython(self):
        folder = tempfile.mkdtemp(prefix="esp-rtk-tombstones-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "survey")
        with mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", ROTATION_BYTES):
            tracker = tracking.Tracker(path)
            try:
                tracker.create_project("Alpha")
                tracker.start_line("Line A", .2)
                for index in range(6): tracker.add_vertex(fix(index))
                tracker.undo_last(); tracker.undo_last()
                tracker.add_vertex(fix(9))
                tracker.set_line_state("finish")
                tracker.start_line("Line B", .2)
                for index in range(3): tracker.add_vertex(fix(20 + index, 1))
                tracker.undo_last()
            finally: close(tracker)
        rows = [json.loads(row) for name, data in file_snapshot(folder).items()
                if name.endswith(".pjs") for row in data.decode().splitlines()]
        self.assertEqual(sum(1 for row in rows if len(row) == 3), 3)   # the tombstones
        fresh = tracking.Tracker(path)
        try: expected = survey_of(fresh)
        finally: close(fresh)
        result = native("load", folder)
        self.assertEqual(result["boots"], [expected, expected])
        self.assertEqual(len(coordinates(expected)), 5)
        self.assertEqual(len(coordinates(expected, 1)), 2)


class NativeIsolationTests(unittest.TestCase):
    """The driver never touches the files of the folder it runs in (R-74)."""

    def test_a_pending_configuration_in_the_working_directory_stays_untouched(self):
        folder = tempfile.mkdtemp(prefix="esp-rtk-native-cwd-")
        self.addCleanup(shutil.rmtree, folder, True)
        # A valid replacement without its final file: the firmware's import
        # would promote it to config.json in its working directory.
        with open(os.path.join(folder, "config.json.tmp"), "w") as target: target.write("{}")
        native("alloc", cwd=folder)
        self.assertEqual(sorted(os.listdir(folder)), ["config.json.tmp"])
        with open(os.path.join(folder, "config.json.tmp")) as source:
            self.assertEqual(source.read(), "{}")


class NativeAllocationTests(unittest.TestCase):
    """_drop_last allocates nothing that grows with the line.

    MicroPython 1.28 (64-bit unix port) allocates one 32-byte block for any
    length: the slice object of points[-1:]; the shrink itself is in place."""

    def test_drop_last_allocation_does_not_grow_with_the_line(self):
        result = cached("alloc")
        self.assertTrue(result["helper"])
        for count in ("5", "500", "5000"):
            row = result[count]
            self.assertEqual(row["removed"], int(count) - 1)
            self.assertEqual(row["length"], int(count) - 1)
            self.assertEqual(row["bytes"], result["5"]["bytes"], result)
            self.assertLessEqual(row["bytes"], 64, result)
        # A copy of the line would cost about four bytes per vertex.
        self.assertGreater(result["5000"]["copy_bytes"], 4 * 4990)


class DropLastTests(unittest.TestCase):
    """_drop_last on CPython: what pop() returned and left, for arrays and the list fallback."""

    def test_drop_last_returns_and_removes_what_pop_did(self):
        from array import array
        for values in ([7], [1, 2, 3], list(range(5000)), [0xFFFFFFFF, 0]):
            for kind in (lambda v: array("I", v), list):
                with self.subTest(kind=kind, length=len(values)):
                    expected, actual = kind(values), kind(values)
                    self.assertEqual(pointstore._drop_last(actual), expected.pop())
                    self.assertEqual(actual, expected)
                    self.assertIs(type(actual), type(expected))

    def test_without_the_array_module_a_list_shrinks_the_same_way(self):
        with mock.patch.object(pointstore, "_NO_OFFSETS", []):
            points = [4, 5, 6]
            self.assertEqual(pointstore._drop_last(points), 6)
            self.assertEqual(points, [4, 5])

    def test_an_empty_line_raises_as_pop_did(self):
        from array import array
        with self.assertRaises(IndexError):
            pointstore._drop_last(array("I"))


def _ops(seed, count=10):
    """A reproducible operation sequence over two lines and one unknown line."""
    rnd = random.Random(seed)
    return [rnd.choice(("a", "a", "b", "b", "-a", "-a", "-b", "-c", "sync", "reload",
                        "stale"))
            for _ in range(count)]


class Rc15EqualityTests(unittest.TestCase):
    """On CPython (array.pop exists) the scan and the undo equal rc15 byte for byte.

    Both run with CPython's array, not the device model of support: rc15
    needs pop(), and the equality is the one CPython shows."""

    def setUp(self):
        from array import array
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-rc15-undo-")
        self.addCleanup(self.tmp.cleanup)
        for patch in (mock.patch.object(pointstore, "array", array),
                      mock.patch.object(pointstore.time, "time", return_value=1800000000),
                      mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", ROTATION_BYTES)):
            patch.start(); self.addCleanup(patch.stop)

    @staticmethod
    def index(store):
        return {"offsets": {key: (type(value).__name__, list(value))
                            for key, value in store.offsets.items()},
                "max_order": store.max_order, "valid_bytes": store.valid_bytes,
                "segment_bytes": store.segment_bytes,
                "segment_lines": {key: sorted(value) for key, value in store.segment_lines.items()},
                "segments": list(store.segments), "generation": store.generation,
                "cache": sorted(store._cache), "cache_order": list(store._cache_order),
                "pending": store._pending_writes, "writer": (store._writer_segment,
                                                             store._writer_bytes),
                "writer_open": store._writer is not None,
                "legacy_skipped": store.legacy_skipped, "clean": store._last_scan_clean
                if hasattr(store, "_last_scan_clean") else None}

    def run_ops(self, folder, ops):
        """(per-op results, final index, files, mutation trace) of ops on a fresh store."""
        path = os.path.join(folder, "points")
        os.mkdir(folder)
        trace = mutation_trace(folder)
        results = []
        with trace:
            store = pointstore.FlashPointStore(path)
            order = 0
            for op in ops:
                order += 1
                try:
                    if op in ("a", "b"):
                        value = store.append(order, "line-" + op, [800000000 + order,
                                                                  5000000000, order], {})
                        # A read fills the cache, so the undo's cache handling shows.
                        list(store.iter_line("line-" + op))
                    elif op.startswith("-"):
                        value = store.remove_last(order, "line-" + op[1:])
                    elif op == "stale":
                        value = store.remove_last(1, "line-a")
                    elif op == "sync":
                        value = store.sync()
                    else:
                        store.close()
                        store = pointstore.FlashPointStore(path)
                        value = None
                    results.append((op, repr(value), self.index(store)))
                except Exception as error:
                    results.append((op, "%s: %s" % (type(error).__name__, error),
                                    self.index(store)))
            store.close()
            final = pointstore.FlashPointStore(path)
            strict = pointstore.FlashPointStore(path, autoload=False)
            strict._load_manifest()
            try:
                for _ in strict._scan_generation_steps(strict=True): pass
                verified = ("ok", self.index(strict))
            except Exception as error:
                verified = ("%s: %s" % (type(error).__name__, error),)
            final.close(); strict.close()
        log = [entry[:1] + tuple(os.path.relpath(item, folder) for item in entry[1:])
               for entry in trace.log]
        return results, self.index(final), verified, file_snapshot(folder), log

    def assert_same(self, ops, label):
        expected_folder = os.path.join(self.tmp.name, label + "-rc15")
        with rc15_pointstore():
            expected = self.run_ops(expected_folder, ops)
        actual = self.run_ops(os.path.join(self.tmp.name, label + "-now"), ops)
        names = ("results", "final index", "strict scan", "files", "mutation trace")
        for name, left, right in zip(names, actual, expected):
            self.assertEqual(left, right, "%s: %s" % (label, name))
        return expected

    def test_a_corpus_without_tombstones_equals_rc15(self):
        for index, ops in enumerate((["a"] * 6, ["a", "b", "a", "reload", "b", "sync"],
                                     ["a", "a", "reload", "a", "b", "b", "reload"])):
            with self.subTest(ops=ops):
                results = self.assert_same(ops, "plain-%d" % index)[0]
                self.assertNotIn("remove", repr(results))

    def test_a_corpus_with_tombstones_equals_rc15(self):
        fixed = (["a", "a", "a", "-a", "-a", "reload", "a", "-a", "reload"],
                 ["a", "b", "-a", "-a", "-a", "-b", "-b", "-c", "reload"],
                 ["a", "a", "a", "a", "-a", "b", "-b", "-a", "a", "reload", "-a", "stale"])
        for index, ops in enumerate(fixed + tuple(_ops(seed) for seed in range(60))):
            with self.subTest(ops=ops):
                self.assert_same(ops, "undo-%d" % index)

    def test_the_load_corpus_loads_as_rc15_did(self):
        from load_equality_fixtures import load_outcome, rc11_corpus
        for name, builder in rc11_corpus():
            with self.subTest(name):
                folder = os.path.join(self.tmp.name, name.replace(" ", "-"))
                os.mkdir(folder)
                if getattr(builder, "files", None) is not None:
                    for file_name, text in builder.files.items():
                        with open(os.path.join(folder, file_name), "w") as target:
                            target.write(text)
                else:
                    tracker = tracking.Tracker(os.path.join(folder, "survey"))
                    try: builder(tracker)
                    finally: close(tracker)
                reference = folder + ".rc15"
                shutil.copytree(folder, reference)
                with rc15_pointstore():
                    expected = load_outcome(reference)
                self.assertEqual(load_outcome(folder), expected)


if __name__ == "__main__":
    unittest.main()
