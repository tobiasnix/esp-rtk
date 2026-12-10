# SPDX-License-Identifier: AGPL-3.0-only
"""rc21 Part M (#153): point data without a usable point-file list fails the load.

The list of point files (survey.points-v1.jsonl.segments.json, its .tmp and
.previous) names the point files of the survey and holds the table of repeated
texts. When no candidate is accepted completely while a point file of the store
holds data, the start fails with point_manifest_unusable: nothing is written,
no writer is opened, every point file stays byte-identical, a capture is
refused and the raw download is offered. A store whose point files are all
absent or empty is a valid empty store and loads as in rc20.

The native tests run the real firmware under MicroPython 1.28 on a LittleFS RAM
volume (tests/native_store_driver.py, scenarios fence_m, fence_m_cuts,
fence_m_make_image, fence_m_load_image) with the production trip wired; every
start is one initialize_async as main.tracking_startup_task runs it, and every
start counts the calls of the check, so each test proves it reached it. The
stated limits are recorded with today's outcome. Names are synthetic.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import ast
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import warnings
from unittest import mock

import pointstore
import tracking
from maintenance_fixtures import native_store
from source_checks import has_internal_sources
from restore_power_cut_fixtures import close, fix

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAUSE = "point_manifest_unusable"
MESSAGE = ("Point-store file list is missing or unreadable while point files exist; "
           "survey storage remains unavailable; files retained.")
NO_LINE = "refused: ValueError: No line is currently recording."
REFUSAL_KINDS = ("missing", "empty", "cut", "cut_last_byte", "not_json", "ff_bytes",
                 "unknown_schema", "wrong_kind", "generation_0", "names_a_missing_segment",
                 "segments_not_a_list")
LATE_KINDS = ("strings_entry_a_list", "strings_entry_an_object")
RELEASES = {"rc17": "cf3eb8a", "rc18": "4400c0d", "rc20": "625c820"}
CUT_OPERATIONS = ("first", "rotation", "strings", "kept", "full", "restore", "reactivation")
_NATIVE = {}


def native(scenario, arg=None, repo=None):
    key = (scenario, arg, repo)
    if key not in _NATIVE:
        _NATIVE[key] = native_store(scenario, arg, repo=repo)
    return _NATIVE[key]


def group(name):
    return native("fence_m", name)


class RefusalAssertions(unittest.TestCase):
    def assert_refused(self, start, label):
        """A start that refuses: Part M's cause and message, nothing written, no reset."""
        self.assertEqual((start["state"], start.get("code"), start.get("cause")),
                         ("error", "survey_recovery_failed", CAUSE), label)
        self.assertEqual(start["message"], MESSAGE, label)
        self.assertEqual(start["type"], "SurveyLoadError", label)
        self.assertEqual(start["resets"], 0, label)
        self.assertFalse(start["survey_loaded"], label)
        self.assertEqual(start["capture"], NO_LINE, label)
        self.assertEqual(start["capture_block_writes"], [0, 0], label)
        self.assertFalse(start["writer_open"], label)
        self.assert_files_kept(start, label)
        self.assertEqual(start["m_checks"], 1, label)

    def assert_files_kept(self, start, label):
        self.assertTrue(start["point_files_byte_identical"], label)
        self.assertIsNone(start["raw_export_refusal"], label)
        self.assertTrue(start["raw_round_trip"], label)

    def assert_three_refusals(self, case, label):
        self.assertEqual(len(case["starts"]), 3)
        self.assertTrue(case["point_files_before"])
        self.assertTrue(any(case["point_files_before"].values()), label)
        for index, start in enumerate(case["starts"]):
            self.assert_refused(start, "%s, start %d" % (label, index + 1))
            self.assertEqual(start["point_files"], case["point_files_before"], label)
            self.assertEqual(start["raw_point_members"],
                             sorted("survey.points-v1.jsonl." + name
                                    for name in case["point_files_before"]), label)

    def assert_loads_and_records(self, case, label):
        """Valid-empty and listed cases: ready at every start, the capture of each start
        accepted and present at the next one."""
        starts = case["starts"]
        for index, start in enumerate(starts):
            where = "%s, start %d" % (label, index + 1)
            self.assertEqual(start["state"], "ready", where)
            self.assertEqual(start["resets"], 0, where)
            self.assertEqual(start["capture"], "ok", where)
            self.assertEqual(sum(start["lines_after_capture"].values()),
                             sum(start["lines"].values()) + 1, where)
            if index:
                self.assertEqual(start["lines"], starts[index - 1]["lines_after_capture"], where)
        for index, start in enumerate(starts):
            self.assertEqual(start["m_checks"], 1, "%s, start %d" % (label, index + 1))


class RefusalTests(RefusalAssertions):
    """Refusal cases: the twelve kinds of list damage, never maintained and maintained,
    with the clock giving a first segment the old generation and another one."""

    def test_each_unusable_list_fails_the_load_in_both_generation_cases(self):
        result = group("kinds")
        for base in ("plain", "compacted"):
            for kind in REFUSAL_KINDS:
                for clock in ("same", "other"):
                    label = "%s/%s/%s" % (base, kind, clock)
                    with self.subTest(label):
                        self.assert_three_refusals(result[label], label)

    def test_schema_2_keeps_its_own_refusal(self):
        result = group("kinds")
        for base in ("plain", "compacted"):
            for clock in ("same", "other"):
                case = result["%s/schema_2/%s" % (base, clock)]
                for start in case["starts"]:
                    self.assertEqual((start["state"], start["cause"], start["message"]),
                                     ("error", "unexpected", "Unsupported private point-store "
                                      "manifest schema 2."))
                    self.assertEqual(start["m_checks"], 0)       # the load fails before it
                    self.assertEqual(start["capture_block_writes"], [0, 0])
                    self.assert_files_kept(start, "schema 2")

    def test_the_refused_survey_offers_the_raw_download_and_keeps_every_point_file(self):
        """Three start-ups: each download is complete and holds every point file with
        exactly the bytes on flash; the files never change."""
        case = group("kinds")["plain/not_json/same"]
        for start in case["starts"]:
            self.assertIsNone(start["raw_export_refusal"])
            self.assertTrue(start["raw_round_trip"])
            self.assertTrue(start["point_files_byte_identical"])
            self.assertEqual(start["point_files"], case["point_files_before"])

    def test_a_list_rejected_after_it_was_parsed_fails_the_load(self):
        """"strings": [[]] and [{}]: the lookup of the string table rejects the list after
        rc20 had assigned its generation; never maintained and maintained."""
        result = group("late")
        for maintained in ("never_maintained", "maintained"):
            for kind in LATE_KINDS:
                label = "%s/%s" % (maintained, kind)
                with self.subTest(label):
                    self.assert_three_refusals(result[label], label)


class RejectedCandidateTests(unittest.TestCase):
    def test_a_rejected_candidate_leaves_the_store_as_it_was(self):
        """After _load_manifest() returned False, generation, segments, strings, lookup,
        schema, list size and both flags equal those of a fresh store (native)."""
        result = group("fields")
        for base in ("plain", "compacted"):
            for kind in REFUSAL_KINDS + LATE_KINDS + ("schema_2",):
                label = "%s/%s" % (base, kind)
                with self.subTest(label):
                    value = result[label]
                    if kind == "schema_2":
                        self.assertEqual(value["returned"], "ValueError: Unsupported private "
                                         "point-store manifest schema 2.")
                    else:
                        self.assertIs(value["returned"], False)
                    self.assertEqual(value["differ"], [])
                    self.assertEqual(value["flags"], [False, False])
            # The control: an accepted list sets every field and the result.
            control = result["%s/None" % base]
            self.assertIs(control["returned"], True)
            self.assertEqual(control["flags"], [True, True])
            self.assertIn("generation", control["differ"])


class ValidEmptyTests(RefusalAssertions):
    def test_a_fresh_device_loads_empty_and_records(self):
        case = group("empty")["fresh_device"]
        self.assertEqual(case["starts"][0]["lines"], {})
        self.assert_loads_and_records(case, "fresh device")

    def test_a_first_capture_cut_before_its_list_loads_empty(self):
        """An empty segment; an empty segment and an empty .tmp list."""
        for label in ("first_segment_empty_no_list", "first_capture_cut_empty_tmp_list"):
            with self.subTest(label):
                case = group("empty")[label]
                self.assertEqual(case["point_files_before"], {"g00000007-0001.pjs": 0})
                self.assertEqual(case["starts"][0]["lines"], {})
                self.assert_loads_and_records(case, label)

    def test_a_survey_with_projects_and_no_line_points_loads(self):
        case = group("empty")["projects_without_line_points"]
        self.assertEqual(case["point_files_before"], {})
        self.assertEqual(case["starts"][0]["lines"], {"Line A": 0})
        self.assert_loads_and_records(case, "projects without line points")

    def test_a_late_rejected_list_with_only_empty_point_files_is_an_empty_store(self):
        """Ready; the capture publishes a fresh list and is present at two reloads (rc20
        appended to a file -0000 no list names, and every later start lost it)."""
        case = group("empty")["late_rejected_list_every_point_file_empty"]
        self.assertEqual(list(case["point_files_before"].values()), [0])
        self.assertEqual(case["starts"][0]["lines"], {"Line A": 0})
        self.assert_loads_and_records(case, "late rejected, empty point files")
        for start in case["starts"]:
            self.assertFalse([name for name in start["point_files"] if name.endswith("-0000.pjs")])


class FallbackTests(RefusalAssertions):
    def test_a_fallback_list_still_loads(self):
        """.previous or .tmp accepted while the main list is missing: as rc20."""
        result = group("fallback")
        for label in ("previous", "tmp"):
            with self.subTest(label):
                case = result[label]
                self.assertEqual(case["starts"][0]["lines"], {"Line A": 3, "Line B": 3})
                self.assert_loads_and_records(case, label)
        self.assert_loads_and_records(result["healthy"], "healthy")

    def test_a_late_rejected_main_list_with_a_valid_previous_list_loads_the_fallback(self):
        case = group("fallback")["late_main_previous_valid"]
        self.assertEqual(case["starts"][0]["lines"], {"Line A": 3, "Line B": 3})
        self.assert_loads_and_records(case, "late rejected main list")

    def test_a_restore_or_reactivation_cut_before_its_list_is_completed_not_refused(self):
        """The installation is completed by the start before the check looks, through
        initialize_async and through a tracker whose constructor loads the store."""
        result = group("installation")
        expected = {"restore": {"Line S": 4}, "reactivation": {"Line A": 3}}
        for which in ("restore", "reactivation"):
            for entry in ("async", "constructor"):
                label = which + "/" + entry
                with self.subTest(label):
                    case = result[label]
                    self.assertTrue(any(case["point_files"].values()))
                    for boot in case["boots"]:
                        self.assertEqual((boot["state"], boot["lines"]),
                                         ("ready", expected[which]), label)
                        self.assertEqual(boot["m_checks"], 1, label)
        # The restore case is the one without any list on flash.
        self.assertFalse(result["restore/async"]["list_present"])


class PowerCutTests(unittest.TestCase):
    def test_no_power_cut_image_fails_with_point_manifest_unusable(self):
        """A cut before every block write of the first capture, a rotation, a new text,
        the kept and the full-copy rewrite, a restore and a reactivation: every image
        starts twice ready with stable lines and loads the same survey through the
        constructor."""
        positions = 0
        for operation in CUT_OPERATIONS:
            with self.subTest(operation):
                result = native("fence_m_cuts", operation)
                self.assertGreater(result["positions"], 0)
                self.assertEqual(result["outcomes"], {"ready": result["positions"]})
                self.assertEqual(result["unstable"], [])
                self.assertEqual(result["constructor_failed"], [])
                # Same per-line point counts and projects as the asynchronous load.
                self.assertEqual(result["constructor_mismatch"], [])
                self.assertEqual(result["checks"], 3 * result["positions"])
                positions += result["positions"]
        self.assertGreater(positions, 400)


class ReleaseImageTests(unittest.TestCase):
    def test_images_written_by_rc17_rc18_and_rc20_load(self):
        """A store written by each release (and by this tree) loads with every line, takes
        a capture and a compaction without a fence, and two more starts agree."""
        folder = tempfile.mkdtemp(prefix="esp-rtk-rc21-images-")
        try:
            trees = {"now": None}
            releases = RELEASES if has_internal_sources(REPO) else {}
            for name, commit in releases.items():
                tree = os.path.join(folder, name)
                os.mkdir(tree)
                archive = subprocess.run(["git", "-C", REPO, "archive", commit],
                                         capture_output=True, check=True).stdout
                subprocess.run(["tar", "-x", "-C", tree], input=archive, check=True)
                trees[name] = tree
            for name, tree in trees.items():
                with self.subTest(name):
                    made = native_store("fence_m_make_image", repo=tree)
                    job = os.path.join(folder, name + ".json")
                    with open(job, "w") as target: json.dump(made, target)
                    loaded = native_store("fence_m_load_image", job)
                    first = loaded["first"]
                    self.assertEqual((first["state"], first["lines"]), ("ready", made["lines"]))
                    self.assertEqual(loaded["steps"], {"capture": "ok", "compaction": "ok",
                                                       "capture after": "ok"})
                    self.assertEqual(loaded["latch"], [0, 0])
                    self.assertEqual(loaded["resets"], 0)
                    for later in loaded["later"]:
                        self.assertEqual((later["state"], later["lines"]),
                                         ("ready", loaded["live"]))
                    self.assertEqual(first["m_checks"], 1)
        finally:
            shutil.rmtree(folder, True)


class StatedLimitTests(unittest.TestCase):
    """Recorded with today's outcome: Part M does not cover them (O13 (a))."""

    def test_a_list_and_point_files_that_are_all_gone_load_empty(self):
        for label in ("list_and_point_files_gone", "garbage_list_every_point_file_empty"):
            with self.subTest(label):
                case = group("empty")[label]
                first = case["starts"][0]
                self.assertEqual((first["state"], first["lines"]), ("ready", {"Line A": 0}))
                self.assertEqual(first["capture"], "ok")
                self.assertEqual(case["starts"][1]["lines"], {"Line A": 1})
                self.assertEqual([start["m_checks"] for start in case["starts"]], [1, 1, 1])

    def test_a_valid_list_that_names_fewer_files_is_trusted(self):
        """The list still parses but names only the first point file: ready without the
        points of the others, which the start removes; the download is refused."""
        case = group("limits")["names_fewer"]
        self.assertEqual(len(case["point_files_before"]), 3)
        for start in case["starts"]:
            self.assertEqual((start["state"], start["lines"]),
                             ("ready", {"Line A": 3, "Line B": 0}))
            self.assertEqual(start["raw_export_refusal"], "survey_ready")
            self.assertEqual(len(start["point_files"]), 1)
            self.assertFalse(start["point_files_byte_identical"])
            self.assertEqual(start["m_checks"], 1)

    def test_one_byte_of_the_list_losing_bits_is_trusted(self):
        """The 3 of "segments": [1, 2, 3] becomes a space and the list reads [1, 2]. Never
        maintained, and after a maintenance that does not count the lost line: ready, the
        line at 0 points, its file removed, the download refused. After a maintenance that
        counts it: point_store_behind_checkpoint with every file kept."""
        limits = group("limits")
        for label, before, read_as in (("one_byte", "[1, 2, 3]", [1, 2]),
                                       ("one_byte_maintained_before", "[1, 2]", [1]),
                                       ("one_byte_maintained_after", "[1, 3]", [1])):
            with self.subTest(label):
                case = limits[label]
                self.assertEqual(case["found_in_image"], 1)
                self.assertEqual(case["segments_before"], '"segments": ' + before)
                self.assertEqual(case["read_as"], read_as)
                self.assertTrue(case["point_bytes_unchanged_before_the_load"])
                lost = sorted(case["point_files_before"])[-1]
                for start in case["starts"]:
                    if label == "one_byte_maintained_after":
                        self.assertEqual((start["state"], start["cause"]),
                                         ("error", "point_store_behind_checkpoint"))
                        self.assertTrue(start["point_files_byte_identical"])
                        self.assertIsNone(start["raw_export_refusal"])
                    else:
                        self.assertEqual((start["state"], start["lines"]),
                                         ("ready", {"Line A": 3, "Line B": 0}))
                        self.assertNotIn(lost, start["point_files"])
                        self.assertEqual(start["raw_export_refusal"], "survey_ready")
                    self.assertEqual(start["m_checks"], 1)


# --- host (CPython) -------------------------------------------------------------------
class HostFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-rc21-m-")
        self.addCleanup(self.tmp.cleanup)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        self.path = os.path.join(self.tmp.name, "survey")

    def survey(self):
        t = tracking.Tracker(self.path)
        t.create_project("Alpha")
        t.start_line("Line A", .2)
        for index in range(3): t.add_vertex(fix(index))
        close(t)

    def point_files(self):
        folder = self.tmp.name
        return dict((name, open(os.path.join(folder, name), "rb").read())
                    for name in sorted(os.listdir(folder)) if name.endswith(".pjs"))

    def start(self):
        t = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, t)
        try:
            asyncio.run(t.initialize_async())
            return t, None
        except Exception as error:
            return t, error


class HostTests(HostFixture):
    def test_on_the_host_an_unreadable_list_fails_the_load_and_keeps_the_point_file(self):
        self.survey()
        before = self.point_files()
        with open(self.path + ".points-v1.jsonl.segments.json", "w") as target:
            target.write("{broken")
        for _ in range(2):
            t, error = self.start()
            self.assertIsNotNone(error)
            self.assertEqual((t.load_cause(error), str(error)), (CAUSE, MESSAGE))
            self.assertFalse(t.is_loaded())
            self.assertIsNone(t.point_store._writer)
            self.assertEqual(self.point_files(), before)

    def test_on_the_host_a_fresh_store_loads_and_records(self):
        t, error = self.start()
        self.assertIsNone(error)
        t.create_project("Alpha"); t.start_line("Line A", .2); t.add_vertex(fix(1))
        close(t)
        t, error = self.start()
        self.assertIsNone(error)
        self.assertEqual(len(t.projects[0]["lines"][0]["coordinates"]), 1)

    def test_the_check_reads_nothing_when_a_list_was_loaded(self):
        """No listdir and no stat for a listed store; one listing and one stat per own
        point file without a list (counted at the real call in the start)."""
        self.survey()
        calls = []
        real_check = tracking.Tracker._refuse_unlisted_points
        real_os = pointstore.os

        class Counting:
            def __getattr__(self, name): return getattr(real_os, name)
            def listdir(self, *args): calls.append("listdir"); return real_os.listdir(*args)
            def stat(self, *args): calls.append("stat"); return real_os.stat(*args)

        def counted(tracker):
            calls.append("check")
            with mock.patch.object(pointstore, "os", Counting()):
                return real_check(tracker)
        with mock.patch.object(tracking.Tracker, "_refuse_unlisted_points", counted):
            _t, error = self.start()
            self.assertIsNone(error)
            self.assertEqual(calls, ["check"])
            del calls[:]
            os.remove(self.path + ".points-v1.jsonl.segments.json")
            _t, error = self.start()
        self.assertEqual(str(error), MESSAGE)
        self.assertEqual(calls, ["check", "listdir", "stat"])


class SourceContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(REPO, "pointstore.py")) as source:
            tree = ast.parse(source.read())
        cls.store = [node for node in tree.body if isinstance(node, ast.ClassDef) and
                     node.name == "FlashPointStore"][0]
        with open(os.path.join(REPO, "tracking", "core.py")) as source:
            core = ast.parse(source.read())
        cls.tracker = [node for node in core.body if isinstance(node, ast.ClassDef) and
                       node.name == "Tracker"][0]

    @staticmethod
    def method(cls_node, name):
        return [node for node in cls_node.body
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and
                node.name == name][0]

    @staticmethod
    def assigns(node, value):
        """Statements `self._manifest_accepted = value` below node."""
        return [item for item in ast.walk(node) if isinstance(item, ast.Assign) and
                len(item.targets) == 1 and isinstance(item.targets[0], ast.Attribute) and
                item.targets[0].attr == "_manifest_accepted" and
                isinstance(item.value, ast.Constant) and item.value.value is value]

    def test_the_accepted_result_is_set_in_one_place(self):
        load = self.method(self.store, "_load_manifest")
        init = self.method(self.store, "__init__")
        accepted = self.assigns(self.store, True)
        self.assertEqual(len(accepted), 1)
        # The statement right before `return True`, in the same block.
        blocks = [getattr(node, field) for node in ast.walk(load)
                  for field in ("body", "orelse", "finalbody")
                  if isinstance(getattr(node, field, None), list)]
        found = False
        for body in blocks:
            for index, statement in enumerate(body[:-1]):
                if statement is accepted[0]:
                    after = body[index + 1]
                    found = (isinstance(after, ast.Return) and
                             isinstance(after.value, ast.Constant) and after.value.value is True)
        self.assertTrue(found)
        self.assertEqual(len([n for n in ast.walk(load) if isinstance(n, ast.Return) and
                              isinstance(n.value, ast.Constant) and n.value.value is True]), 1)
        cleared = self.assigns(self.store, False)
        self.assertEqual(len(cleared), 2)
        self.assertEqual(len(self.assigns(init, False)), 1)
        self.assertIs(load.body[0], self.assigns(load, False)[0])
        # unlisted_data decides by the flag alone: before its listing it reads no other
        # field of the store, and it never reads the generation.
        unlisted = self.method(self.store, "unlisted_data")
        reads = [node.attr for node in ast.walk(unlisted) if isinstance(node, ast.Attribute)
                 and isinstance(node.value, ast.Name) and node.value.id == "self"]
        self.assertEqual(reads, ["_manifest_accepted", "_own_segment_files"])
        body = [node for node in unlisted.body if not (isinstance(node, ast.Expr) and
                                                       isinstance(node.value, ast.Constant))]
        self.assertIsInstance(body[0], ast.If)
        self.assertEqual(ast.unparse(body[0].test), "self._manifest_accepted")

    def test_a_rejection_assigns_nothing_before_the_first_store(self):
        """The list copy, the lookup and the size are built before self.generation is
        assigned; after it only stores, value.get("schema") and the path comparison."""
        load = self.method(self.store, "_load_manifest")
        body = None
        for node in ast.walk(load):
            if isinstance(node, ast.Try):
                for index, statement in enumerate(node.body):
                    if (isinstance(statement, ast.Assign) and
                            "self.generation" in ast.unparse(statement.targets[0])):
                        body = node.body[index:]
        self.assertIsNotNone(body)
        for statement in body:
            self.assertIsInstance(statement, ast.Assign)
            calls = [ast.unparse(node.func) for node in ast.walk(statement.value)
                     if isinstance(node, ast.Call)]
            self.assertIn(calls, ([], ["value.get"]), ast.unparse(statement))

    def test_the_check_runs_once_in_each_start_after_the_recovery_and_before_the_journal(self):
        for name, load_call, journal in (("initialize", "self.point_store.load()", "self._load()"),
                                         ("initialize_async",
                                          "await self.point_store.load_async()",
                                          "self._load_steps()")):
            with self.subTest(name):
                text = ast.unparse(self.method(self.tracker, name))
                self.assertEqual(text.count("self._refuse_unlisted_points()"), 1)
                check = text.index("self._refuse_unlisted_points()")
                self.assertLess(text.index("self._reopen_point_store_after(outcome)"), check)
                self.assertLess(text.index(load_call), check)
                self.assertLess(check, text.index(journal))
        with open(os.path.join(REPO, "tracking", "core.py")) as source: core = source.read()
        self.assertEqual(core.count("_refuse_unlisted_points()"), 2)


if __name__ == "__main__":
    unittest.main()
