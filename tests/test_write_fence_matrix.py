# SPDX-License-Identifier: AGPL-3.0-only
"""The write fence at every leaf call of each survey operation (#138 batch 2a, task 2a-5).

MicroPython 1.28 unix port, LittleFS RAM volume, production wiring
(tests/native_store_driver.py, scenario "fence_matrix"). Each operation runs
once without a fault to count its calls of the seven leaves; then, for every
call index, once with each fault kind at that call:

- enospc: the leaf raises OSError(28) with the heap locked (always reached);
- device_return_eio: the block device returns -5 while the call runs;
- device_raise: the block device raises OSError(-0x101) while the call runs.

A device fault is reached only when the call programs or erases a block;
otherwise the operation completes as without a fault. Every reached fault
latches its op and errno, writes the slot, resets once, programs and erases
nothing after the reset, and the image reloads twice (the second start-up on
what the first left) to the acknowledged survey or to the completed operation
(AHEAD1). Names are synthetic.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import unittest

from maintenance_fixtures import native_store

ERRNO = {"enospc": 28, "device_return_eio": 5, "device_raise": 0xfeff}
# The leaves each operation reaches (point: 1 write, 2 flush, 3 close; journal:
# 4 write, 5 flush, 6 close).
OPS = {"capture": {1, 2}, "undo": {1, 2, 4, 5}, "point_rotation": {1, 2, 3},
       "journal_rotation": {4, 5, 6}, "project_action": {4, 5},
       "compaction": {3, 5, 6}, "replay": {1, 2}}
_RESULT = {}


def matrix():
    if "matrix" not in _RESULT:
        _RESULT["matrix"] = native_store("fence_matrix")
    return _RESULT["matrix"]


def shape(survey):
    """The survey without identifiers and clock values: projects, lines, points, assets."""
    if survey is None:
        return None
    projects = []
    for project in survey["projects"]:
        lines = [(line["name"], line.get("state"), [point[:2] for point in line["coordinates"]])
                 for line in project["lines"]]
        assets = [point.get("name") for point in project.get("points", [])]
        projects.append((project["name"], lines, assets))
    return sorted(projects, key=repr)


class FenceMatrixTests(unittest.TestCase):
    def test_every_leaf_call_of_every_operation_restarts_or_completes(self):
        result = matrix()
        self.assertEqual(sorted(result), sorted(OPS))
        totals = {"runs": 0, "reached": 0}
        for op, data in result.items():
            clean = data["clean"]
            self.assertIsNone(clean["caught"], op)
            self.assertGreater(clean["calls"], 0, op)
            after = shape(clean["reloads"][0].get("survey"))
            self.assertEqual(shape(clean["reloads"][1].get("survey")), after, op)
            reached = set()
            for run in data["runs"]:
                label = "%s call %d %s" % (op, run["index"], run["kind"])
                with self.subTest(run=label):
                    totals["runs"] += 1
                    first, second = run["reloads"]
                    self.assertEqual((first["state"], second["state"]), ("ready", "ready"))
                    self.assertEqual(shape(first["survey"]), shape(second["survey"]))
                    if run["kind"] == "enospc":
                        self.assertEqual((run["resets"], run["heap_locked_at_reset"]), (1, 1))
                    if not run["resets"]:
                        # The call programmed nothing: no fault, the operation completed.
                        self.assertEqual(run["device_faults"], 0)
                        self.assertIsNone(run["caught"])
                        self.assertEqual(shape(first["survey"]), after)
                        continue
                    totals["reached"] += 1
                    latch_op = run["latch"][0]
                    reached.add(latch_op)
                    self.assertEqual(run["resets"], 1)
                    self.assertEqual(run["latch"], [latch_op, ERRNO[run["kind"]]])
                    self.assertEqual(run["store_latch"], run["latch"])
                    self.assertEqual(run["slot"], [1, 1, latch_op, ERRNO[run["kind"]]])
                    self.assertEqual(run["writes_fault_to_reset"], [0, 0])
                    self.assertEqual(run["writes_after_trip"], [0, 0])
                    before = shape(run.get("before")) if op != "replay" else after
                    self.assertIn(shape(first["survey"]), (before, after))
            self.assertEqual(reached, OPS[op], op)
        self.assertGreater(totals["reached"], totals["runs"] // 2)


if __name__ == "__main__":
    unittest.main()
