# SPDX-License-Identifier: AGPL-3.0-only
"""#146 P-R (§15.1, §15.5 P-R2, P-R3): rewrite publication.

A point-store rewrite publishes a new manifest. Everything that can raise is
prepared before that publication; once it was attempted (the hook of
replace_json, immediately before the first rename) the replacement segment
files are never removed, the store latches op 7 and the production trip resets
the device. The native runs (tests/native_store_driver.py, scenario
pub_rewrite) drive the real firmware under MicroPython 1.28 on a LittleFS RAM
volume: rewrite_async through a real compaction and the synchronous rewrite(),
each on the full-copy path (a mixed segment) and on the kept path (separate
segments, a deleted project). Every fault is raised at its real call site by a
shim of pointstore's os, open or ujson, by the probe's segment list or by the
live store's cache order; the trip is the real cfg.storage_trip with a
simulated reset. Every resulting image is started twice, the second start-up
on the image the first left. Names are synthetic.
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
FENCED = "OSError: Survey writes are stopped after a storage error; restart the device."
_NATIVE = {}

BEFORE = ("list", "dumps", "prefix", "tmp_write", "validate")
REFUSAL = ("main_previous", "tmp_main", "uncertain", "adopt", "adopt_due", "note", "scan",
           "close_cache")
EXEMPT = ("settled", "discard")             # H9 (settled by presence), H8 (housekeeping)
ERRNO = {"main_previous": 5, "tmp_main": 5, "scan": 5}


def native(arg, repo=None):
    key = (arg, repo)
    if key not in _NATIVE:
        _NATIVE[key] = native_store("pub_rewrite", arg, repo=repo)
    return _NATIVE[key]


def extract(commit, target):
    archive = subprocess.run(["git", "-C", REPO, "archive", commit], capture_output=True,
                             check=True).stdout
    subprocess.run(["tar", "-x", "-C", target], input=archive, check=True)


def lines(boot):
    return dict((line["name"], len(line["coordinates"]))
                for project in boot["survey"]["projects"] for line in project["lines"])


class RewritePublicationNativeTests(unittest.TestCase):

    def runs(self, entry):
        return dict(((run["path"], run["site"]), run) for run in native(entry))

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

    def assert_reloads(self, boots, expected, label):
        first, second = boots
        self.assertEqual((first["state"], second["state"]), ("ready", "ready"),
                         (label, first.get("message"), second.get("message")))
        self.assertEqual(first["survey"], second["survey"], label)
        self.assertEqual(first["survey"], expected, label)

    def assert_refusal(self, run):
        label = (run["entry"], run["path"], run["site"])
        self.assertEqual(run["path_taken"], run["path"], label)
        self.assertEqual(run["reached"], 1, label)
        # Exactly one reset, the GC off, no block written between the trip and its catch.
        self.assertEqual((run["outcome"], run["resets"]), ("reset", 1), label)
        self.assertEqual(run["gc_enabled_at_reset"], 0, label)
        self.assertEqual(run["writes_after_trip"], [0, 0], label)
        self.assertEqual(run["store_latch"], [7, ERRNO.get(run["site"], 0)], label)
        self.assertEqual(run["tracker_latch"], run["store_latch"], label)
        self.assertEqual(run["slot"], [1, 1, 7, ERRNO.get(run["site"], 0)], label)
        # The continuation (a new line and a capture) runs and is refused, writing nothing.
        self.assertEqual(run["continuation"], FENCED, label)
        self.assertEqual(run["continuation_writes"], [0, 0], label)
        # Every segment file of the old generation is kept; on the full path the
        # replacement generation too; on the kept path the dropped segment.
        self.assertLessEqual(set(run["files_before"]), set(run["files_after"]), label)
        if run["path"] == "full":
            self.assertGreater(len(run["files_after"]), len(run["files_before"]), label)
        else:
            self.assertEqual(run["files_after"], run["files_before"], label)
        # Two consumed start-ups of the trip image: the published or the original
        # state, which hold the same survey (the rewrite drops only deleted lines).
        self.assert_reloads(run["trip"], run["acknowledged"], label)

    def assert_accepted_continuation(self, run, label):
        self.assertEqual(run["continuation"], "ok", label)
        for boot in run["final"]:
            self.assertEqual(boot["state"], "ready", label)
            self.assertEqual(lines(boot), {"Line A": 3, "Line B": 3, "Line D": 1}, label)
        self.assertEqual(run["final"][0]["survey"], run["final"][1]["survey"], label)

    def assert_before_attempt(self, run):
        label = (run["entry"], run["path"], run["site"])
        self.assertEqual(run["path_taken"], run["path"], label)
        self.assertEqual(run["reached"], 1, label)
        self.assertEqual((run["outcome"], run["resets"]), ("error", 0), label)
        self.assertEqual((run["store_latch"], run["tracker_latch"]), ([0, 0], [0, 0]), label)
        self.assertEqual(run["slot"], [0, 0, 0, 0], label)
        # Nothing published; rc18's cleanup removed the replacement files.
        self.assertTrue(run["manifest_unchanged"], label)
        self.assertEqual(run["files_after"], run["files_before"], label)
        self.assert_reloads(run["trip"], run["acknowledged"], label)
        self.assert_accepted_continuation(run, label)

    def assert_success(self, run, reached):
        label = (run["entry"], run["path"], run["site"])
        self.assertEqual(run["path_taken"], run["path"], label)
        self.assertEqual(run["reached"], reached, label)
        self.assertEqual((run["outcome"], run["resets"]), ("ok", 0), label)
        self.assertEqual((run["store_latch"], run["tracker_latch"]), ([0, 0], [0, 0]), label)
        self.assertFalse(run["manifest_unchanged"], label)
        if run["path"] == "full":
            self.assertNotEqual(run["generation"], run["old_generation"], label)
            self.assertTrue(set(run["files_after"]).isdisjoint(run["files_before"]), label)
        else:
            self.assertEqual(len(run["files_after"]), len(run["files_before"]) - 1, label)
        self.assert_reloads(run["trip"], run["acknowledged"], label)
        self.assert_accepted_continuation(run, label)

    def check_entry(self, entry, expected):
        runs = self.runs(entry)
        self.assertEqual(sorted(runs), sorted(expected))
        for key in expected:
            run = runs[key]
            with self.subTest(entry=entry, path=key[0], site=key[1]):
                if key[1] == "none": self.assert_success(run, 0)
                elif key[1] in EXEMPT: self.assert_success(run, 1)
                elif key[1] in BEFORE: self.assert_before_attempt(run)
                else:
                    self.assertIn(key[1], REFUSAL)
                    self.assert_refusal(run)

    def test_rewrite_async_prepares_before_publication_and_refuses_after_the_attempt(self):
        """P-R2: the three preparation sites, the tmp write and validation are
        before-attempt cases; every publication fault and MemoryError in _adopt_index
        after the attempt refuse; settled and housekeeping outcomes are success."""
        sites = ("none", "list", "dumps", "prefix", "tmp_write", "validate",
                 "main_previous", "tmp_main", "uncertain", "adopt", "note", "settled",
                 "discard")
        expected = [(path, site) for path in ("full", "kept") for site in sites]
        self.check_entry("async", expected + [("full", "adopt_due")])

    def test_the_timing_call_after_the_publication_is_inside_the_boundary(self):
        """Fix round 1 (R-109): note_storage_step in _activate_manifest's finally runs
        after the publication; a fault there refuses on both asynchronous paths."""
        for path in ("full", "kept"):
            run = self.runs("async")[(path, "note")]
            with self.subTest(path=path):
                self.assert_refusal(run)
                self.assertFalse(run["manifest_unchanged"])
                self.assertEqual(run["error"], None)

    def test_no_collection_runs_between_a_fault_after_the_attempt_and_the_latch(self):
        self.assert_no_collection_before_the_latch(self.runs("async")[("full", "adopt_due")])

    def test_list_of_segments_is_iterated_once_before_the_publication(self):
        for path in ("full", "kept"):
            run = self.runs("async")[(path, "list")]
            with self.subTest(path=path):
                self.assertEqual(run["iterations"], 1)
                self.assertEqual(run["error"], "MemoryError: injected at a rewrite site")
                self.assertNotIn(["rename", "survey.points-v1.jsonl.segments.json",
                                  "survey.points-v1.jsonl.segments.json.previous"], run["trace"])

    def test_synchronous_rewrite_latches_after_its_publication_attempt(self):
        """P-R3: kept path faults at _scan_generation() after the publication, full path
        at close_cache() after it; the tmp write is a before-attempt case on both."""
        expected = [("kept", site) for site in ("none", "tmp_write", "main_previous",
                                                "tmp_main", "uncertain", "scan", "settled",
                                                "discard")]
        expected += [("full", site) for site in ("none", "tmp_write", "main_previous",
                                                 "tmp_main", "uncertain", "close_cache",
                                                 "settled", "discard")]
        self.check_entry("sync", expected)

    def test_helper_cleanup_after_the_attempt_touches_only_manifest_candidates(self):
        for entry in ("async", "sync"):
            for key, run in self.runs(entry).items():
                if key[1] not in REFUSAL: continue
                with self.subTest(entry=entry, path=key[0], site=key[1]):
                    for call in run["trace"]:
                        if call[0] == "remove":
                            self.assertTrue(call[1].startswith(
                                "survey.points-v1.jsonl.segments.json"), call)


@unittest.skipUnless(has_internal_sources(REPO), "Requires internal RC history")
class Issue146RewriteRegressionTests(unittest.TestCase):
    """#146, case 1: the new manifest was published, then the rewrite failed and its
    cleanup removed the replacement files the manifest names: no later start-up
    could load the survey. rc18 (4400c0d) shows it; this tree keeps the files."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp(prefix="esp-rtk-rc18-rewrite-")
        extract(RC18, cls.folder)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder, True)

    def test_rc18_removes_published_replacement_files_and_this_tree_keeps_them(self):
        for site in ("adopt_unlocked", "list"):
            with self.subTest(site=site):
                rc18 = native("async:full:" + site, self.folder)[0]
                self.assertEqual(rc18["reached"], 1)
                self.assertFalse(rc18["manifest_unchanged"])
                self.assertEqual(rc18["files_after"], rc18["files_before"])
                for boot in rc18["trip"]:
                    self.assertEqual((boot["state"], boot["cause"]),
                                     ("error", "point_store_behind_checkpoint"))
                self.assertEqual(rc18["continuation"], "ok")
                fixed = native("async:full:" + site)[0]
                self.assertEqual(fixed["reached"], 1)
                if site == "list":
                    # Prepared before the publication now: nothing was published.
                    self.assertTrue(fixed["manifest_unchanged"])
                    self.assertEqual(fixed["continuation"], "ok")
                else:
                    self.assertEqual((fixed["resets"], fixed["store_latch"][0]), (1, 7))
                    self.assertEqual(fixed["continuation"], FENCED)
                for boot in fixed["trip"]:
                    self.assertEqual(boot["state"], "ready")
                    self.assertEqual(boot["survey"], fixed["acknowledged"])


class RewritePublicationSourceTests(unittest.TestCase):
    """§15.8: the shape of the boundary in the source."""

    def source(self, name):
        with open(os.path.join(REPO, "pointstore.py")) as source: tree = ast.parse(source.read())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return node
        raise AssertionError(name)

    def test_activate_manifest_prepares_before_and_only_stores_after_replace_json(self):
        node = self.source("_activate_manifest")
        body = node.body
        calls = [index for index, statement in enumerate(body)
                 if "replace_json" in ast.dump(statement)]
        self.assertEqual(len(calls), 1)
        publication = calls[0]
        before = "".join(ast.dump(statement) for statement in body[:publication])
        for name in ("'list'", "'dumps'", "'_prefix_matches'", "'encode'"):
            self.assertIn(name, before)
        for statement in body[publication + 1:]:
            self.assertIsInstance(statement, (ast.Assign, ast.If), ast.dump(statement))
            for sub in ast.walk(statement):
                self.assertNotIsInstance(sub, ast.Call, ast.dump(statement))
        # Fix round 1 (R-109): the publication's own try. Its body is the one call;
        # the handler only marks the counter uncertain; the finally holds exactly the
        # one timing call, which lies inside the rewrite boundary (native site "note").
        publish = body[publication]
        self.assertIsInstance(publish, ast.Try)
        self.assertEqual([ast.unparse(statement) for statement in publish.body],
                         ["replace_json(self.manifest_path, write, valid, fs=os, "
                          "on_publish=on_publish)"])
        handler, = publish.handlers
        self.assertEqual([ast.unparse(statement) for statement in handler.body],
                         ["self.bytes_uncertain = True", "raise"])
        self.assertEqual([ast.unparse(statement) for statement in publish.finalbody],
                         ["note_storage_step('point_manifest', step)"])
        self.assertEqual(publish.orelse, [])

    def handlers(self, name):
        """(try, handler) pairs of name whose handler latches op 7."""
        found = []
        for node in ast.walk(self.source(name)):
            if isinstance(node, ast.Try):
                for handler in node.handlers:
                    if "fence_leaf(self, 7, error)" in ast.unparse(handler):
                        found.append((node, handler))
        return found

    def assert_boundary_handler(self, handler):
        # Nothing that allocates before the built-in gc.disable(): the flag test reads
        # a preallocated list; then the latch, the trip and the original exception.
        self.assertEqual(ast.unparse(handler.type), "Exception")
        self.assertEqual(handler.name, "error")
        first = handler.body[0]
        self.assertIsInstance(first, ast.If)
        self.assertEqual(ast.unparse(first.test), "attempt[0]")
        self.assertEqual([ast.unparse(statement) for statement in first.body],
                         ["_gc_disable()", "fence_leaf(self, 7, error)", "raise"])

    def test_rewrite_async_publishes_and_adopts_in_one_boundary(self):
        (node, handler), = self.handlers("rewrite_async")
        self.assert_boundary_handler(handler)
        self.assertEqual([ast.unparse(statement.value.func) for statement in node.body],
                         ["self._activate_manifest", "self._adopt_index"])
        self.assertIn("on_publish=lambda: _mark(attempt)", ast.unparse(node.body[0]))
        text = ast.unparse(self.source("rewrite_async"))
        self.assertIn("if not committed and (not attempt[0]):", text)
        self.assertEqual(text.count("attempt = [0]"), 1)

    def test_synchronous_rewrite_boundaries_on_both_paths(self):
        pairs = self.handlers("rewrite")
        self.assertEqual(len(pairs), 2)
        (kept, kept_handler), = [pair for pair in pairs if len(pair[0].body) == 3]
        (full, full_handler), = [pair for pair in pairs if len(pair[0].body) != 3]
        for handler in (kept_handler, full_handler):
            self.assert_boundary_handler(handler)
        # Kept path: publication, rescan and cache reset in one try; the dropped
        # segments are removed only after it.
        self.assertEqual([ast.unparse(statement.value.func) for statement in kept.body],
                         ["self._activate_manifest", "self._scan_generation",
                          "self.close_cache"])
        # Full path: after the attempt no rescan of the old generation and no
        # removal of the new one; both stay in the rc18 rollback without it.
        rollback = [ast.unparse(statement) for statement in full_handler.body[1:]]
        self.assertTrue(any("self._scan_generation()" in line for line in rollback))
        self.assertTrue(any("os.remove" in line for line in rollback))
        self.assertNotIn("_scan_generation", ast.unparse(full_handler.body[0]))
        self.assertNotIn("os.remove", ast.unparse(full_handler.body[0]))

    def test_the_hook_is_passed_only_by_the_rewrite_paths(self):
        hooked = []
        with open(os.path.join(REPO, "pointstore.py")) as source: tree = ast.parse(source.read())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for sub in ast.walk(node):
                    if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and
                            sub.func.attr == "_activate_manifest" and
                            any(keyword.arg == "on_publish" for keyword in sub.keywords)):
                        hooked.append(node.name)
        self.assertEqual(sorted(hooked), ["rewrite", "rewrite", "rewrite_async"])


if __name__ == "__main__":
    unittest.main()
