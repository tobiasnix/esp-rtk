# SPDX-License-Identifier: AGPL-3.0-only
"""#146 P-T (§15.2.1, §15.3, §15.5 P-T1, P-T2): the restore commit boundary.

From the commit rename attempt (a preallocated flag set immediately before
the rename) through completed RAM adoption, every failure of a restore latches
op 11 and restarts the device without allocating; the next start-up completes
a published restore (the record exists) or drops the unpublished staging (the
rename never happened). There is no installation retry in the same boot and
no commitment probe. Before the attempt nothing is published and rc18's
cleanup drops the staging. The exempt handlers of §15.3 (H1, H2, H4, H7, H8,
H9) keep their best-effort or settled outcome.

The native runs (tests/native_store_driver.py, scenario pub_restore) drive the
real firmware under MicroPython 1.28 on a LittleFS RAM volume through
restore_ndjson and restore_ndjson_async, with the production trip (the real
cfg.storage_trip with a simulated reset). Faults come from the os and open of
tracking.restore, tracking.journal and pointstore at their real calls, and
from the live tracker's adoption calls; "install:N" fails the N-th rename or
remove after the commit, for every N the restore reaches. Every resulting
image is started twice, the second start-up on the image the first left.
Names are synthetic.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import ast
import os
import shutil
import subprocess
import tempfile
import unittest

from maintenance_fixtures import native_store
from source_checks import has_internal_sources

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RC18 = "4400c0d"
RECORD = "survey.restore.commit.json"
FENCED = "OSError: Survey writes are stopped after a storage error; restart the device."
_NATIVE = {}

BEFORE = ("stat", "tmp_write", "verify")
REFUSAL = ("commit_io", "commit_due", "commit_locked_before", "commit_locked_after", "adopt_profile",
           "adopt_inventory")
# install:N calls of the restore that must refuse (installs, manifest, journal, stale
# candidate, index, checkpoint, history fence, record removal), counted per entry.
EXPECTED_REFUSAL_SITES = 12
EXEMPT = ("h1", "h2_remove", "h2_list", "h4_journal", "h4_points", "h7", "h8", "h9")


def native(arg, repo=None):
    key = (arg, repo)
    if key not in _NATIVE:
        _NATIVE[key] = native_store("pub_restore", arg, repo=repo)
    return _NATIVE[key]


def extract(commit, target):
    archive = subprocess.run(["git", "-C", REPO, "archive", commit], capture_output=True,
                             check=True).stdout
    subprocess.run(["tar", "-x", "-C", target], input=archive, check=True)


def projects(boot):
    return sorted(project["name"] for project in boot["survey"]["projects"])


def lines(boot):
    return dict((line["name"], len(line["coordinates"]))
                for project in boot["survey"]["projects"] for line in project["lines"])


def exempt_call(call):
    """Whether a failed call after the commit is one of the §15.3 B/S handlers."""
    label, operation, name = call[0], call[1], call[2]
    if operation != "remove":
        return False
    if label == "restore":
        if name == RECORD:
            return False                                 # record removal: class R
        if ".restore." in name:
            return True                                  # H2: staging removal
        if not call[3]:
            return True                                  # H7: confirmed absent (S)
        return name.endswith(".pjs")                     # H1: old-generation segment
    return bool(call[3]) and name.endswith(".previous")  # H8: after a verified publication


def retry_violations(runs):
    """install:N runs whose failed call is an expected refusal site, classified from
    the call itself (never from the observed reset): (count, the runs among them that
    did not end in exactly one installation pass and one reset)."""
    expected, bad = 0, []
    for run in runs:
        if run["site"] != "install" or not run["reached"]:
            continue
        call = run["trace"][run["n"] - 1]
        if exempt_call(call):
            continue
        expected += 1
        if (run["passes"], run["resets"]) != (1, 1):
            bad.append((run["n"], call[:4], run["passes"], run["resets"]))
    return expected, bad


class RestoreCommitBoundaryNativeTests(unittest.TestCase):

    def runs(self, entry):
        return native(entry)

    def named(self, entry):
        return dict((run["site"], run) for run in self.runs(entry) if run["site"] != "install")

    def installs(self, entry):
        return [run for run in self.runs(entry) if run["site"] == "install"]

    def assert_restored(self, boots, run, extra=None):
        for boot in boots:
            self.assertEqual(boot["state"], "ready", (run["site"], run["n"], boot))
            self.assertEqual(projects(boot), ["Source"], (run["site"], run["n"]))
            expected = {"Line S": 4}
            expected.update(extra or {})
            self.assertEqual(lines(boot), expected, (run["site"], run["n"]))
        self.assertEqual(boots[0]["survey"], boots[1]["survey"])

    def assert_original(self, boots, run, extra=None):
        for boot in boots:
            self.assertEqual(boot["state"], "ready", (run["site"], run["n"], boot))
            if extra is None:
                self.assertEqual(boot["survey"], run["acknowledged"], (run["site"], run["n"]))
            else:
                expected = {"Line B": 3}
                expected.update(extra)
                self.assertEqual(lines(boot), expected, (run["site"], run["n"]))
        self.assertEqual(boots[0]["survey"], boots[1]["survey"])

    def assert_no_collection_before_the_latch(self, run):
        """The fault left an unreachable dirty LittleFS writer and a collection due at
        the next heap allocation (heap unlocked). The handler's first statement is the
        built-in gc.disable(): no block is programmed between the fault and the reset;
        collected afterwards, the orphan writes (it was there and dirty)."""
        label = (run.get("entry"), run["site"])
        self.assertEqual((run["outcome"], run["resets"]), ("reset", 1), label)
        self.assertEqual(run["due"]["writes_fault_to_reset"], [0, 0], label)
        self.assertEqual(run["due"]["gc_enabled_at_reset"], 0, label)
        self.assertGreater(run["due"]["orphan_flushed_after"], 0, label)

    def assert_refusal(self, run):
        label = (run["entry"], run["site"], run["n"])
        self.assertEqual(run["reached"], 1, label)
        # One reset, the GC off, no block written between the trip and its catch.
        self.assertEqual((run["outcome"], run["resets"]), ("reset", 1), label)
        self.assertEqual(run["gc_enabled_at_reset"], 0, label)
        self.assertEqual(run["writes_after_trip"], [0, 0], label)
        self.assertEqual((run["tracker_latch"], run["store_latch"]), ([11, 0], [11, 0]), label)
        self.assertEqual(run["slot"], [1, 1, 11, 0], label)
        self.assertEqual((run["loaded"], run["install_pending"], run["pending_fixes"]),
                         (False, True, 0), label)
        # No installation retry in this boot.
        self.assertLessEqual(run["passes"], 1, label)
        self.assertEqual(run["adopted"], 0, label)
        # The continuation (select, start line, capture) is attempted and refused.
        self.assertNotEqual(run["continuation"], "ok", label)
        self.assertEqual(run["continuation_writes"], [0, 0], label)
        # The staging is kept for the boot, which completes a published restore
        # (record kept, or installation complete before a failed adoption) or
        # drops an unpublished one (no record, staging kept).
        if run["record"] is not None or not run["staging"]:
            if run["record"] is None:
                self.assertIn(run["site"], ("adopt_profile", "adopt_inventory"), label)
            self.assert_restored(run["trip"], run)
            self.assert_restored(run["final"], run)
        else:
            self.assert_original(run["trip"], run)
            self.assert_original(run["final"], run)

    def assert_exempt(self, run, reached=1):
        label = (run["entry"], run["site"], run["n"])
        self.assertEqual(run["reached"], reached, label)
        self.assertEqual((run["outcome"], run["resets"]), ("ok", 0), label)
        self.assertEqual((run["tracker_latch"], run["store_latch"]), ([0, 0], [0, 0]), label)
        self.assertEqual(run["slot"], [0, 0, 0, 0], label)
        self.assertEqual((run["passes"], run["adopted"], run["loaded"]), (1, 1, True), label)
        self.assertIsNone(run["record"], label)
        # A later acknowledged capture is accepted and present in both reloads.
        self.assertEqual(run["continuation"], "ok", label)
        self.assert_restored(run["trip"], run)
        self.assert_restored(run["final"], run, {"Line N": 1})

    def assert_before_attempt(self, run):
        label = (run["entry"], run["site"], run["n"])
        self.assertEqual(run["reached"], 1, label)
        self.assertEqual((run["outcome"], run["resets"], run["phase"]), ("error", 0, 0), label)
        self.assertEqual((run["tracker_latch"], run["store_latch"]), ([0, 0], [0, 0]), label)
        self.assertEqual(run["slot"], [0, 0, 0, 0], label)
        self.assertEqual((run["passes"], run["loaded"]), (0, True), label)
        # Nothing published: no record, the point manifest as before, staging dropped.
        self.assertIsNone(run["record"], label)
        self.assertTrue(run["manifest_unchanged"], label)
        self.assertEqual(run["staging"], [], label)
        self.assertEqual(run["continuation"], "ok", label)
        self.assert_original(run["trip"], run)
        self.assert_original(run["final"], run, {"Line N": 1})

    def check_named(self, entry):
        named = self.named(entry)
        self.assert_exempt(named["none"], reached=0)
        for site in BEFORE:
            with self.subTest(entry=entry, site=site):
                self.assert_before_attempt(named[site])
        for site in REFUSAL:
            with self.subTest(entry=entry, site=site):
                self.assert_refusal(named[site])
        for site in EXEMPT:
            with self.subTest(entry=entry, site=site):
                self.assert_exempt(named[site])

    def test_commit_and_adoption_sites_through_the_synchronous_restore(self):
        """P-T1 and P-T2 (adoption, exemptions) through restore_ndjson."""
        self.check_named("sync")

    def test_commit_and_adoption_sites_through_the_asynchronous_restore(self):
        """P-T1 and P-T2 (adoption, exemptions) through restore_ndjson_async."""
        self.check_named("async")

    def test_no_collection_runs_between_the_commit_fault_and_the_latch(self):
        for entry in ("sync", "async"):
            run = self.named(entry)["commit_due"]
            with self.subTest(entry=entry):
                self.assertIsNotNone(run["record"])
                self.assert_no_collection_before_the_latch(run)

    def test_commit_rename_outcomes_decide_the_boot(self):
        for entry in ("sync", "async"):
            named = self.named(entry)
            with self.subTest(entry=entry):
                # The rename happened, then OSError: the record stays, boot completes.
                self.assertIsNotNone(named["commit_io"]["record"])
                self.assertEqual(named["commit_io"]["error"], None)
                # Flag set, heap locked before the rename: no record, boot drops staging.
                self.assertIsNone(named["commit_locked_before"]["record"])
                self.assertEqual(named["commit_locked_before"]["phase"], 0)
                # The rename succeeded, then heap lock and MemoryError: refusal.
                self.assertIsNotNone(named["commit_locked_after"]["record"])

    def check_installs(self, entry):
        runs = self.installs(entry)
        reached = [run for run in runs if run["reached"]]
        self.assertGreater(len(reached), 15)
        self.assertFalse(runs[-1]["reached"])
        self.assert_exempt(runs[-1], reached=0)
        refused = []
        for run in reached:
            call = run["trace"][run["n"] - 1]
            with self.subTest(entry=entry, n=run["n"], call=call):
                if exempt_call(call):
                    self.assert_exempt(run)
                else:
                    self.assert_refusal(run)
                    self.assertIsNotNone(run["record"])
                    refused.append(call)
        # Every installation step class was a refusal site.
        names = [(call[0], call[1], call[2]) for call in refused]
        operations = set((label, operation) for label, operation, _name in names)
        self.assertIn(("restore", "rename"), operations)            # _install_file
        self.assertIn(("points", "rename"), operations)             # the manifest
        self.assertIn(("journal", "rename"), operations)            # the history fence
        self.assertIn(("restore", "remove", RECORD), names)          # record removal
        self.assertIn(("restore", "remove", "survey.index.json.previous"), names)  # stale, H7 R
        targets = [call[3] for call in refused if call[1] == "rename"]
        for target in ("survey.index.json", "survey.checkpoint.json",
                       "survey.segment-000001.jsonl", "survey.points-v1.jsonl.segments.json",
                       "survey.journal-history.json"):
            self.assertIn(target, targets)
        self.assertTrue(any(target.endswith(".pjs") for target in targets))

    def test_every_installation_step_refuses_through_the_synchronous_restore(self):
        self.check_installs("sync")

    def test_every_installation_step_refuses_through_the_asynchronous_restore(self):
        self.check_installs("async")

    def test_no_in_boot_installation_retry(self):
        """An installation fault at an expected refusal site: exactly one counted
        installation pass and one reset (rc18 retried the installation once in the
        same boot and did not reset). The sites are classified from the failed call,
        so a firmware that retries instead of resetting cannot pass by not resetting."""
        for entry in ("sync", "async"):
            with self.subTest(entry=entry):
                expected, bad = retry_violations(self.installs(entry))
                self.assertGreaterEqual(expected, EXPECTED_REFUSAL_SITES)
                self.assertEqual(bad, [])

    def test_cancellation_restarts_only_between_the_attempt_and_completed_adoption(self):
        named = self.named("async")
        before, between, after = (named["cancel_before"], named["cancel_between"],
                                  named["cancel_after"])
        for run in (before, between, after):
            self.assertEqual(run["reached"], 1, run["site"])
        # Before the attempt: no reset, the staging dropped, the original survey.
        self.assertEqual((before["outcome"], before["resets"], before["phase"]),
                         ("cancelled", 0, 0))
        self.assertEqual((before["tracker_latch"], before["staging"]), ([0, 0], []))
        self.assertIsNone(before["record"])
        self.assertEqual(before["continuation"], "ok")
        self.assert_original(before["final"], before, {"Line N": 1})
        # Between the attempt and the adoption: one reset; the boot completes.
        self.assert_refusal(between)
        self.assertIsNotNone(between["record"])
        # After the adoption, in the asynchronous runner: no reset, work goes on.
        self.assertEqual((after["outcome"], after["resets"], after["adopted"]),
                         ("cancelled", 0, 1))
        self.assertEqual(after["tracker_latch"], [0, 0])
        self.assertEqual(after["continuation"], "ok")
        self.assert_restored(after["final"], after, {"Line N": 1})


@unittest.skipUnless(has_internal_sources(REPO), "Requires internal RC history")
class Issue146RestoreRegressionTests(unittest.TestCase):
    """#146, case 2: a restore fails between its commit and its adoption; rc18 keeps
    working on the old survey in RAM, and the next start-up installs the restore
    over everything recorded since. This tree refuses and restarts instead."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="esp-rtk-rc18-restore-")
        extract(RC18, cls.folder)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, True)

    def test_the_no_retry_check_fails_against_rc18s_installation_retry(self):
        """Fix round 1: the no-retry check of the native matrix, applied to rc18's runs
        of the same installation fault, reports the retry (two passes, no reset)."""
        for entry in ("sync", "async"):
            with self.subTest(entry=entry):
                runs = native("%s:install:2" % entry, self.folder)
                expected, bad = retry_violations(runs)
                self.assertEqual(expected, 1)
                self.assertEqual([(item[2], item[3]) for item in bad], [(2, 0)])
                fixed = native("%s:install:2" % entry)
                self.assertEqual(retry_violations(fixed), (1, []))

    def test_rc18_loses_work_after_a_failed_commit_and_this_tree_refuses_it(self):
        for site in ("commit_io",):
            with self.subTest(site=site):
                rc18 = native("sync:" + site, self.folder)[0]
                self.assertEqual((rc18["reached"], rc18["resets"]), (1, 0))
                self.assertEqual(rc18["continuation"], "ok")     # acknowledged ...
                for boot in rc18["final"]:
                    self.assertEqual(boot["state"], "ready")
                    self.assertNotIn("Line N", lines(boot))       # ... and lost
                fixed = native("sync:" + site)[0]
                self.assertEqual((fixed["reached"], fixed["resets"]), (1, 1))
                self.assertNotEqual(fixed["continuation"], "ok")
                for boot in fixed["final"]:
                    self.assertEqual(projects(boot), ["Source"])


class RestoreCommitBoundarySourceTests(unittest.TestCase):
    """§15.8: the shape of the boundary in tracking/restore.py."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(REPO, "tracking", "restore.py")) as source:
            cls.tree = ast.parse(source.read())

    def function(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return node
        return None

    def test_finish_published_restore_is_gone(self):
        self.assertIsNone(self.function("_finish_published_restore"))

    def test_flag_is_set_immediately_before_the_commit_rename(self):
        body = self.function("_write_restore_commit").body
        texts = [ast.unparse(statement) for statement in body]
        rename = texts.index("os.rename(temporary, self.restore_commit_path)")
        self.assertEqual(texts[rename - 1], "if attempt is not None:\n    attempt[0] = 1")

    def test_one_boundary_from_the_publication_call_through_adoption(self):
        node = self.function("_activate_staged_restore_steps")
        text = ast.unparse(node)
        texts = [ast.unparse(statement) for statement in node.body]
        tail = "\n".join(texts[texts.index("attempt = [0]"):])
        self.assertIn("done = False\ntry:\n    record = self._write_restore_commit(staging, "
                      "attempt)\n    installation = self._restore_roll_forward_steps(record)",
                      tail)
        self.assertIn("    self._adopt_restored_state(staging, record, verified_store)\n"
                      "    done = True\nfinally:\n    if attempt[0] and (not done):\n"
                      "        _gc_disable()\n        self._refuse_after_commit(11)\n"
                      "        self._report_refused_commit()", tail)
        self.assertNotIn("except", tail)
        self.assertEqual(text.count("_write_restore_commit"), 1)

    def test_refuse_after_commit_is_allocation_free_with_the_trip_in_finally(self):
        node = self.function("_refuse_after_commit")
        texts = [ast.unparse(statement) for statement in node.body
                 if not isinstance(statement, ast.Expr) or
                 not isinstance(statement.value, ast.Constant)]
        self.assertEqual(texts[:2], ["_gc_disable()", "trip = self._trip"])
        guarded = node.body[-1]
        self.assertIsInstance(guarded, ast.Try)
        inner = ast.unparse(guarded)
        for store in ("latch[1] = 0", "latch[0] = op", "platch[1] = 0", "platch[0] = op",
                      "self._loaded = False", "self._install_pending = True",
                      "self._pending_fixes.clear()"):
            self.assertIn(store, inner)
        self.assertEqual([ast.unparse(statement) for statement in guarded.finalbody],
                         ["if trip is not None:\n    trip(op, 0)", "_gc_enable()"])
        # No formatting, no new containers, no logging before the trip.
        for sub in ast.walk(guarded):
            self.assertNotIsInstance(sub, (ast.List, ast.Dict, ast.JoinedStr, ast.BinOp))
        self.assertNotIn("log(", inner)

    def test_staging_is_kept_while_latched_with_op_11(self):
        node = self.function("_drop_restore_staging")
        body = [statement for statement in node.body
                if not (isinstance(statement, ast.Expr) and
                        isinstance(statement.value, ast.Constant))]
        self.assertEqual(ast.unparse(body[0]), "if self._latch[0] == 11:\n    return")


if __name__ == "__main__":
    unittest.main()
