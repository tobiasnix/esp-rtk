# SPDX-License-Identifier: AGPL-3.0-only
"""#146 P-T (§15.2.2, §15.3, §15.5 P-T3): the reactivation commit boundary.

From the commit rename attempt (a preallocated flag set immediately before the
rename of the commit record, never for the later "installed" update) through
completed RAM adoption, every failure of a reactivation latches op 12 and
restarts the device without allocating; the next start-up completes the
installation (the record exists) or drops the unpublished staging. The
post-error commitment probe is gone. A cancellation after the adoption (the
archive cleanup) keeps rc18's handling; the index refresh stays best effort
(H3).

The native runs (tests/native_store_driver.py, scenario pub_react) drive the
real firmware under MicroPython 1.28 on a LittleFS RAM volume through
reactivate_archive and reactivate_archive_async, with the production trip
(cfg.storage_trip with a simulated reset). "install:N" fails the N-th rename or
remove after the commit, for every N the reactivation reaches. Every resulting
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
_NATIVE = {}


def native(arg, repo=None):
    key = (arg, repo)
    if key not in _NATIVE:
        _NATIVE[key] = native_store("pub_react", arg, repo=repo)
    return _NATIVE[key]


def extract(commit, target):
    archive = subprocess.run(["git", "-C", REPO, "archive", commit], capture_output=True,
                             check=True).stdout
    subprocess.run(["tar", "-x", "-C", target], input=archive, check=True)


def shape(boot):
    return (sorted(project["name"] for project in boot["survey"]["projects"]),
            dict((line["name"], len(line["coordinates"]))
                 for project in boot["survey"]["projects"] for line in project["lines"]))


REACTIVATED = (["Alpha", "Other"], {"Line A": 3})
ARCHIVED = (["Other"], {})


class ReactivationCommitBoundaryNativeTests(unittest.TestCase):

    def named(self, entry):
        return dict((run["site"], run) for run in native(entry) if run["site"] != "install")

    def installs(self, entry):
        return [run for run in native(entry) if run["site"] == "install"]

    def assert_boots(self, boots, expected, continued, label):
        names, lines = expected
        lines = dict(lines)
        if continued: lines["Line N"] = 1
        for boot in boots:
            self.assertEqual(boot["state"], "ready", (label, boot))
            self.assertEqual(shape(boot), (names, lines), label)
        self.assertEqual(boots[0]["survey"], boots[1]["survey"], label)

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
        self.assertEqual((run["outcome"], run["resets"]), ("reset", 1), label)
        self.assertEqual(run["gc_enabled_at_reset"], 0, label)
        self.assertEqual(run["writes_after_trip"], [0, 0], label)
        self.assertEqual((run["tracker_latch"], run["store_latch"]), ([12, 0], [12, 0]), label)
        self.assertEqual(run["slot"], [1, 1, 12, 0], label)
        self.assertEqual((run["loaded"], run["install_pending"], run["pending_fixes"]),
                         (False, True, 0), label)
        self.assertEqual(run["adopted"], 0, label)
        # The continuation (select, start line, capture) is attempted and refused.
        self.assertNotEqual(run["continuation"], "ok", label)
        self.assertEqual(run["continuation_writes"], [0, 0], label)
        # The staging stays for the boot: completed with the record, dropped without.
        self.assertTrue(run["staging"], label)
        expected = REACTIVATED if run["record"] is not None else ARCHIVED
        self.assert_boots(run["trip"], expected, False, label)
        self.assert_boots(run["final"], expected, False, label)

    def assert_success(self, run, reached=1, cleanup_pending=False):
        label = (run["entry"], run["site"], run["n"])
        self.assertEqual(run["reached"], reached, label)
        self.assertEqual((run["outcome"], run["resets"]), ("ok", 0), label)
        self.assertEqual((run["tracker_latch"], run["store_latch"]), ([0, 0], [0, 0]), label)
        self.assertEqual(run["slot"], [0, 0, 0, 0], label)
        self.assertEqual((run["adopted"], run["loaded"]), (1, True), label)
        self.assertIsNotNone(run["answer"], label)
        self.assertEqual(run["progress"]["state"],
                         "cleanup_pending" if cleanup_pending else "complete", label)
        # A later acknowledged capture is accepted and present in both reloads.
        self.assertEqual(run["continuation"], "ok", label)
        self.assert_boots(run["trip"], REACTIVATED, False, label)
        self.assert_boots(run["final"], REACTIVATED, True, label)

    def check_named(self, entry):
        named = self.named(entry)
        self.assert_success(named["none"], reached=0)
        for site in ("commit_locked_after", "commit_due", "commit_locked_before",
                     "adopt_locked"):
            with self.subTest(entry=entry, site=site):
                self.assert_refusal(named[site])
        # The commit rename happened, then heap lock and MemoryError: completed at boot.
        self.assertIsNotNone(named["commit_locked_after"]["record"])
        # Flag set, heap locked before the rename: no record, the staging dropped.
        self.assertIsNone(named["commit_locked_before"]["record"])
        self.assertEqual(named["commit_locked_before"]["phase"], 0)

    def test_commit_and_adoption_sites_through_reactivate_archive(self):
        self.check_named("sync")

    def test_commit_and_adoption_sites_through_reactivate_archive_async(self):
        self.check_named("async")

    def test_no_collection_runs_between_the_commit_fault_and_the_latch(self):
        for entry in ("sync", "async"):
            run = self.named(entry)["commit_due"]
            with self.subTest(entry=entry):
                self.assertIsNotNone(run["record"])
                self.assert_no_collection_before_the_latch(run)

    def test_index_refresh_failure_is_exempt(self):
        """H3: the index is a hint; its failed refresh warns and counts, no reset."""
        for entry in ("sync", "async"):
            run = self.named(entry)["h3"]
            with self.subTest(entry=entry):
                self.assert_success(run)
                self.assertGreaterEqual(run["index_pending"], 1)

    def test_log_sinks_of_the_index_warning_are_best_effort(self):
        """Fix round 1 (R-109), class B: H3's warning reaches the flight recorder's RTC
        write (cfg_logging Logger.append) and the error-log file write
        (Logger.append_file), which swallow their failures. Each fails once at its real
        call: the reactivation succeeds, no reset, a later capture is kept twice."""
        for entry in ("sync", "async"):
            for site in ("h3_rtc", "h3_file"):
                run = self.named(entry)[site]
                with self.subTest(entry=entry, site=site):
                    self.assertEqual(run["sink"], [1, None])
                    self.assert_success(run)
                    self.assertGreaterEqual(run["index_pending"], 1)

    def check_installs(self, entry):
        runs = self.installs(entry)
        self.assertFalse(runs[-1]["reached"])
        self.assert_success(runs[-1], reached=0)
        refused = []
        for run in runs[:-1]:
            call = run["trace"][run["n"] - 1]
            tag, adopted = call[-2], call[-1]
            with self.subTest(entry=entry, n=run["n"], call=call):
                self.assertEqual(run["reached"], 1)
                if adopted:
                    # The archive cleanup after the adoption: rc18's handling.
                    self.assert_success(run, cleanup_pending=True)
                elif tag == "index":
                    self.assert_success(run)                       # H3
                elif call[1] == "remove" and call[3] and call[2].endswith(".previous"):
                    self.assert_success(run)                       # H8
                else:
                    self.assert_refusal(run)
                    self.assertIsNotNone(run["record"])
                    refused.append(call)
        # Every _install_steps step: both staged files, the manifest, the journal
        # segment and the "installed" record update.
        renames = [(call[0], call[3]) for call in refused if call[1] == "rename"]
        targets = [target for _label, target in renames]
        self.assertTrue(any(target.endswith(".pjs") for target in targets))
        self.assertTrue(any(target.endswith(".checkpoint.json") for target in targets))
        self.assertIn("survey.points-v1.jsonl.segments.json", targets)
        self.assertTrue(any(target.startswith("survey.segment-") for target in targets))
        self.assertIn("survey.reactivate.commit.json", targets)

    def test_every_installation_step_refuses_through_reactivate_archive(self):
        self.check_installs("sync")

    def test_every_installation_step_refuses_through_reactivate_archive_async(self):
        self.check_installs("async")

    def test_cancellation_restarts_only_between_the_attempt_and_completed_adoption(self):
        named = self.named("async")
        before, between, after = (named["cancel_before"], named["cancel_between"],
                                  named["cancel_after"])
        for run in (before, between, after):
            self.assertEqual(run["reached"], 1, run["site"])
        # Before the attempt: no reset, the staging dropped, the project stays archived.
        self.assertEqual((before["outcome"], before["resets"], before["phase"]),
                         ("cancelled", 0, 0))
        self.assertEqual((before["tracker_latch"], before["staging"]), ([0, 0], []))
        self.assertIsNone(before["record"])
        self.assertEqual(before["continuation"], "ok")
        self.assert_boots(before["final"], ARCHIVED, True, "cancel_before")
        # Between the attempt and the adoption: one reset; the boot completes it.
        self.assert_refusal(between)
        self.assertIsNotNone(between["record"])
        # During the cleanup after the adoption: no reset, the continuation accepted.
        self.assertEqual((after["outcome"], after["resets"], after["adopted"]),
                         ("cancelled", 0, 1))
        self.assertEqual(after["tracker_latch"], [0, 0])
        self.assertEqual(after["continuation"], "ok")
        self.assert_boots(after["final"], REACTIVATED, True, "cancel_after")


@unittest.skipUnless(has_internal_sources(REPO), "Requires internal RC history")
class ReactivationRegressionTests(unittest.TestCase):
    """rc18 (R15): an installation step fails after the commit; the tracker keeps
    accepting work on the old state, and the next start-up cannot replay it. This
    tree refuses and restarts; both start-ups load the reactivated survey."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="esp-rtk-rc18-react-")
        extract(RC18, cls.folder)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, True)

    def test_rc18_accepts_work_it_cannot_reload_and_this_tree_refuses_it(self):
        rc18 = native("sync:install:1", self.folder)[0]
        self.assertEqual((rc18["reached"], rc18["resets"], rc18["continuation"]), (1, 0, "ok"))
        for boot in rc18["final"]:
            self.assertEqual((boot["state"], boot["cause"]), ("error", "journal_replay_failed"))
        fixed = native("sync:install:1")[0]
        self.assertEqual((fixed["reached"], fixed["resets"]), (1, 1))
        self.assertNotEqual(fixed["continuation"], "ok")
        for boot in fixed["final"]:
            self.assertEqual(shape(boot), REACTIVATED)


class ReactivationCommitBoundarySourceTests(unittest.TestCase):
    """§15.8: the shape of the boundary in tracking/reactivation.py."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(REPO, "tracking", "reactivation.py")) as source:
            cls.tree = ast.parse(source.read())

    def function(self, name):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return node
        raise AssertionError(name)

    def test_flag_is_set_immediately_before_the_commit_rename(self):
        texts = [ast.unparse(statement) for statement in self.function("_write_record").body]
        rename = texts.index("os.rename(path + '.tmp', path)")
        self.assertEqual(texts[rename - 1], "if attempt is not None:\n    attempt[0] = 1")

    def test_only_the_commit_passes_the_flag(self):
        calls = [ast.unparse(node) for node in ast.walk(self.tree)
                 if isinstance(node, ast.Call) and ast.unparse(node.func) == "_write_record"]
        self.assertEqual(sorted(calls), ["_write_record(tracker, record)",
                                         "_write_record(tracker, record, attempt)"])
        install = ast.unparse(self.function("_install_steps"))
        self.assertIn("_write_record(tracker, record)", install)

    def test_one_boundary_without_a_commitment_probe(self):
        node = self.function("reactivate_steps")
        text = ast.unparse(node)
        self.assertNotIn("committed", text)
        self.assertNotIn(".commit.json", text)
        self.assertIn("stage, adopted = (None, False)\nattempt = [0]\ntry:",
                      "\n".join(ast.unparse(statement) for statement in node.body))
        outer = [statement for statement in node.body if isinstance(statement, ast.Try)][-1]
        handler, = outer.handlers
        self.assertEqual(ast.unparse(handler.type), "BaseException")
        self.assertEqual(ast.unparse(handler.body[0]),
                         "if attempt[0] and (not adopted):\n    _gc_disable()\n"
                         "    tracker._refuse_after_commit(12)")
        self.assertIn("_write_record(tracker, record, attempt)", ast.unparse(outer.body))
        self.assertEqual(ast.unparse(outer.finalbody[-1]).split("\n")[0], "if not attempt[0]:")


if __name__ == "__main__":
    unittest.main()
