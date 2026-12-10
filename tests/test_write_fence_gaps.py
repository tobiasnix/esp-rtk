# SPDX-License-Identifier: AGPL-3.0-only
"""Acceptance flows of the write fence (#138 batch 2a; R-86 flow (a), issue #147).

The flows run in the MicroPython 1.28 unix port on a LittleFS RAM volume
(tests/native_store_driver.py, scenario "fence_gaps") with the production
wiring of main.py (Tracker.set_storage_trip(cfg.storage_trip)); the reset is
simulated, and the volume freezes at it. The same driver also runs the flows
with the rc17 tree extracted from git, which has no fence.

(a) ENOSPC between two capacity samples: a valid sample, the volume filled
    through another file, captures until one fails, three more captures, two
    start-ups. rc17 accepts the three captures behind a partial row and loses
    them at the next start-up; the fence restarts at the failed capture.
(#147) A project action fails on a full volume; the next project action is
    acknowledged after space was freed. rc17 loses that acknowledged event at
    the next start-up; the fence restarts at the failed action.

Flow (b) of R-86 (a live strict refusal) waits for batch 7-A, which adds it
here. How (a) is reached on a device is described in docs/known-limitations.md
(full flash). Names are synthetic.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import os
import shutil
import subprocess
import tempfile
import unittest

from maintenance_fixtures import native_store
from source_checks import has_internal_sources

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RC17 = "cf3eb8a"
FENCED = "OSError: Survey writes are stopped after a storage error; restart the device."
_RESULT = {}


def gaps(tree):
    """The driver's "fence_gaps" result with this tree ("now") or rc17's ("rc17")."""
    if tree not in _RESULT:
        if tree == "now":
            _RESULT[tree] = native_store("fence_gaps")
        else:
            folder = tempfile.mkdtemp(prefix="esp-rtk-rc17-tree-")
            try:
                archive = subprocess.run(["git", "-C", REPO, "archive", RC17],
                                         capture_output=True, check=True).stdout
                subprocess.run(["tar", "-x", "-C", folder], input=archive, check=True)
                _RESULT[tree] = native_store("fence_gaps", repo=folder)
            finally:
                shutil.rmtree(folder, True)
    return _RESULT[tree]


def every_acknowledged_capture_loads(test, run):
    """Both start-ups load exactly the captures the tracker acknowledged."""
    for boot in run["boots"]:
        test.assertEqual(boot["state"], "ready")
        test.assertEqual(boot["lines"], {"Line A": run["live"]})


def every_acknowledged_event_loads(test, run):
    """Both start-ups load exactly the project state the tracker acknowledged."""
    for boot in run["boots"]:
        test.assertEqual(boot["state"], "ready")
        test.assertEqual(boot["projects"], run["live"])
        test.assertEqual(boot["lines"], {"Line A": 3})


class EnospcBetweenSamplesTests(unittest.TestCase):
    """(a): the point writer fails with ENOSPC between two capacity samples."""

    def test_the_failed_capture_restarts_and_the_trip_image_loads_its_twelve_acknowledged_captures(self):
        run = gaps("now")["enospc"]
        self.assertTrue(run["wired"])
        total, free, block = run["sample"]
        self.assertEqual((total, block), (128 * 4096, 4096))
        self.assertGreater(free, total * 4 // 5)
        self.assertEqual(run["attempts"][-1], "reset")
        self.assertEqual(set(run["attempts"][:-1]), {"ok"})
        failure = run["failure"]
        self.assertEqual((failure["resets"], failure["slot"]), (1, [1, 1, 1, 28]))
        self.assertEqual((failure["latch"], failure["store_latch"]), ([1, 28], [1, 28]))
        self.assertEqual(failure["writes_after_trip"], [0, 0])
        self.assertEqual(failure["acknowledged"], 3 + len(run["attempts"]) - 1)
        self.assertEqual(failure["acknowledged"], 12)
        self.assertEqual(run["live"], 12)
        every_acknowledged_capture_loads(self, run)

    def test_captures_after_the_failure_are_refused_and_write_no_block(self):
        run = gaps("now")["enospc"]
        self.assertEqual(run["after"], [FENCED] * 3)
        # programs, erases; then those attempted after the reset (all discarded)
        self.assertEqual(run["writes_after_failure"], [0, 0, 0, 0])

    @unittest.skipUnless(has_internal_sources(REPO), "Requires internal RC history")
    def test_rc17_accepts_three_captures_after_the_failure_and_loses_them(self):
        run = gaps("rc17")["enospc"]
        self.assertFalse(run["wired"])
        self.assertEqual(run["attempts"][-1], "OSError: 28")
        self.assertEqual(run["after"], ["ok", "ok", "ok"])
        self.assertEqual(run["live"], 15)
        with self.assertRaises(AssertionError):
            every_acknowledged_capture_loads(self, run)
        for boot in run["boots"]:
            self.assertEqual(boot["lines"], {"Line A": 12})


class JournalEnospcTests(unittest.TestCase):
    """#147: after a full volume the next acknowledged journal event is lost (rc17)."""

    def test_the_failed_project_action_restarts_and_the_journal_loads_every_acknowledged_event(self):
        run = gaps("now")["journal"]
        self.assertTrue(run["wired"])
        self.assertGreater(run["renames"], 0)
        self.assertEqual(run["failed"], "reset")
        self.assertEqual((run["resets"], run["slot"]), (1, [1, 1, 4, 28]))
        self.assertEqual((run["latch"], run["store_latch"]), ([4, 28], [4, 28]))
        self.assertEqual(run["writes_after_trip"], [0, 0])
        self.assertEqual(run["following"], FENCED)
        self.assertEqual(run["live"], run["acknowledged"])
        every_acknowledged_event_loads(self, run)

    @unittest.skipUnless(has_internal_sources(REPO), "Requires internal RC history")
    def test_rc17_drops_the_first_acknowledged_event_after_enospc(self):
        run = gaps("rc17")["journal"]
        self.assertFalse(run["wired"])
        self.assertEqual(run["failed"], "OSError: 28")
        self.assertEqual(run["following"], "ok")
        self.assertEqual(run["live"], ["Gamma"])
        # The regression above fails on rc17: the acknowledged rename is not on flash.
        with self.assertRaises(AssertionError):
            every_acknowledged_event_loads(self, run)
        for boot in run["boots"]:
            self.assertEqual(boot["projects"], run["acknowledged"])


if __name__ == "__main__":
    unittest.main()
