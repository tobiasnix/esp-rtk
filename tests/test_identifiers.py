# SPDX-License-Identifier: AGPL-3.0-only
"""#133 (#138 batch 3, D7): survey identifiers never repeat what is in evidence.

Identifiers keep the format prefix-<second>-<counter> (%08x-%04x). rc13 took
the second from the clock and a counter that restarted at 1 every boot; after
a power cycle the clock counts from 2000-01-01 until GNSS or NTP sets it, so
two boots issued the same identifiers. The high-water rule issues every new
identifier above the largest one in evidence (projects, lines, assets,
archive-index entries, reactivation receipts, point-store line keys and
stakeout project folders), whatever the clock says. The tests compare
identifiers as strings only: within one prefix and the fixed-width format,
string order is (second, counter) order, so no test parses the time out of
an identifier (D7).

Host tests pin the random counter start to rc13's next counter
(tests/support.py); the tests of the random start unpin it.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import state
import tracking
import tracking.archive
import tracking.core
from restore_power_cut_fixtures import close, fix
from maintenance_fixtures import assert_store_reloads, micropython_binary, survey_of
from rc13_identifier_reference import rc13_identifiers

UNSYNCED = 946_684_800 + 42          # 2000-01-01, 42 s after power-on
SYNCED = 1_800_000_000               # 2027-01-15, a clock set by GNSS or NTP
AHEAD = 1_900_000_000                # evidence ahead of every clock in the tests
FORMAT = re.compile(r"(project|line|point|archive|reactivation)-[0-9a-f]{8}-[0-9a-f]{4}")
RECOVERY_HINT = ("%s; no project was created. Restart the device; if it persists, "
                 "download a backup and contact support.")


def ident(prefix, second, counter):
    """The identifier the format gives (built, never parsed)."""
    return "%s-%08x-%04x" % (prefix, second, counter)


def latest(ids):
    """The identifier with the largest second and counter; prefixes aside, by string order."""
    return max(ids, key=lambda value: value[-14:])


def every_id(tracker):
    """Project, line and asset identifiers in survey order, then the archive ids."""
    ids = []
    for project in tracker.projects:
        ids.append(project["id"])
        ids.extend(line["id"] for line in project["lines"])
        ids.extend(point["id"] for point in project["points"])
    return ids + [entry["id"] for entry in tracker.archives]


class IdentifierFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-ids-")
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "survey")
        self.now = UNSYNCED
        self.log = support.patch_module_global("tracking", "log").start()
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch.object(time, "time", lambda: self.now),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0))):
            patch.start(); self.addCleanup(patch.stop)
        self.addCleanup(mock.patch.stopall)

    def boot(self, path=None, reconcile=None):
        """One device start: initialize_async as main.py runs it."""
        tracker = tracking.Tracker(path or self.path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, tracker)
        asyncio.run(tracker.initialize_async(reconcile))
        return tracker

    def sync_boot(self, path=None):
        tracker = tracking.Tracker(path or self.path)
        self.addCleanup(close, tracker)
        return tracker

    def inject(self, values):
        """A start-up reconcile that adds evidence to the loaded survey, then lists names."""
        async def reconcile(tracker):
            values(tracker)
            return []
        return reconcile

    def assert_reloads(self, tracker):
        assert_store_reloads(self, tracker, survey_of(tracker))


class HighWaterRuleTests(IdentifierFixture):
    def test_ids_continue_above_the_high_water_mark_when_the_clock_is_behind(self):
        self.now = SYNCED
        first = self.boot()
        first.create_project("Synced")
        first.start_line("L", .2); first.add_vertex(fix(1)); first.set_line_state("finish")
        first.add_asset("tree", "A", "", fix(2), link_to_active_line=False)
        highest = latest(every_id(first))
        close(first)
        self.now = UNSYNCED                      # power cycle: the clock restarts in 2000
        second = self.boot()
        project = second.create_project("Unsynced")["id"]
        self.assertEqual(highest, ident("point", SYNCED, 3))
        self.assertEqual(project, ident("project", SYNCED, 4))
        self.assert_reloads(second)

    def test_counter_wrap_carries_into_the_next_second(self):
        self.now = AHEAD
        tracker = self.boot(reconcile=self.inject(
            lambda t: t.projects.append({"id": ident("project", AHEAD, 0xfffe), "name": "x",
                                         "lines": [], "points": []})))
        tracker.projects.pop()
        self.assertEqual(tracker.create_project("Last")["id"], ident("project", AHEAD, 0xffff))
        self.assertEqual(tracker.create_project("Next")["id"], ident("project", AHEAD + 1, 0))
        self.assertEqual(tracker.create_project("Then")["id"], ident("project", AHEAD + 1, 1))
        self.assert_reloads(tracker)

    def test_random_start_only_when_now_is_above_the_high_water_mark(self):
        starts = iter((0x1234, 0x0abc))
        with mock.patch.object(tracking.Tracker, "_id_start",
                               side_effect=lambda: next(starts)) as start:
            self.now = SYNCED
            tracker = self.boot()
            ids = [tracker.create_project("A")["id"], tracker.create_project("B")["id"]]
            self.assertEqual(start.call_count, 1)
            self.now = SYNCED - 30                 # a backward jump: no new start
            ids.append(tracker.create_project("C")["id"])
            self.assertEqual(start.call_count, 1)
            self.now = SYNCED + 1                  # a new second above the mark
            ids.append(tracker.create_project("D")["id"])
            self.assertEqual(start.call_count, 2)
        self.assertEqual(ids, [ident("project", SYNCED, 0x1234), ident("project", SYNCED, 0x1235),
                               ident("project", SYNCED, 0x1236),
                               ident("project", SYNCED + 1, 0x0abc)])
        self.assert_reloads(tracker)

    def test_the_random_start_takes_two_bytes_of_os_urandom(self):
        start = support.REAL_ID_START
        with mock.patch.object(tracking.core.os, "urandom", return_value=b"\xbe\xef") as urandom:
            self.assertEqual(start(None), 0xbeef)
        urandom.assert_called_once_with(2)
        values = set(start(None) for _ in range(64))
        self.assertTrue(all(0 <= value <= 0xffff for value in values))
        self.assertGreater(len(values), 1)

    def test_high_water_covers_every_evidence_class(self):
        def project(t, value):
            t.projects.append({"id": value, "name": "p", "lines": [], "points": []})

        def line(t, value):
            t.projects[0]["lines"].append({"id": value})

        def asset(t, value):
            t.projects[0]["points"].append({"id": value})

        def archive(t, value):
            t.archives.append({"id": value, "project_id": "project-00000000-0001"})

        def archived_project(t, value):
            t.archives.append({"id": "archive-00000000-0001", "project_id": value})

        def receipt_key(t, value):
            t._reactivation_receipts[value] = "project-00000000-0001"

        def receipt_value(t, value):
            t._reactivation_receipts["archive-00000000-0001"] = value

        def point_offsets(t, value):
            t.point_store.offsets[value] = []

        def segment_lines(t, value):
            t.point_store.segment_lines[99] = {"line-00000000-0001", value}

        classes = (("project", project), ("line", line), ("point", asset),
                   ("archive", archive), ("project", archived_project),
                   ("archive", receipt_key), ("project", receipt_value),
                   ("line", point_offsets), ("line", segment_lines))
        for index, (prefix, injector) in enumerate(classes):
            with self.subTest(injector.__name__):
                folder = os.path.join(self.tmp.name, injector.__name__); os.mkdir(folder)
                self.now = UNSYNCED
                seeded = self.boot(os.path.join(folder, "survey"))
                seeded.create_project("Base"); close(seeded)
                value = ident(prefix, AHEAD + index, 7)
                tracker = self.boot(os.path.join(folder, "survey"),
                                    self.inject(lambda t, f=injector, v=value: f(t, v)))
                self.assertEqual(tracker._id("point"), ident("point", AHEAD + index, 8))
        with self.subTest("stakeout folder"):
            folder = os.path.join(self.tmp.name, "stakeout"); os.mkdir(folder)
            names = [ident("project", AHEAD + 20, 3), ident("project", AHEAD + 21, 5) + ".deleting",
                     "README"]

            async def listed(_tracker):
                return names
            tracker = self.boot(os.path.join(folder, "survey"), listed)
            self.assertEqual(tracker._id("line"), ident("line", AHEAD + 21, 6))

    def test_stakeout_reconcile_returns_the_root_names_it_listed(self):
        import stakeout
        root = os.path.join(self.tmp.name, "stakeout.sets")
        os.mkdir(root)
        for name in (ident("project", AHEAD, 1), ident("project", AHEAD, 2) + ".deleting"):
            os.mkdir(os.path.join(root, name))
        store = stakeout.TargetStore(root)
        survey = tracking.Tracker(self.path)
        self.addCleanup(close, survey)
        before = sorted(os.listdir(root))
        listed = asyncio.run(store.reconcile_deletions(survey))
        self.assertEqual(sorted(listed), before)
        self.assertEqual(sorted(os.listdir(root)), [ident("project", AHEAD, 1)])
        self.assertEqual(asyncio.run(stakeout.TargetStore(root + ".missing")
                                     .reconcile_deletions(survey)), ())

    def test_non_format_ids_are_ignored(self):
        valid = ident("project", AHEAD, 1)
        invalid = ["project-%08x-zzzz" % (AHEAD + 5), "PROJECT-%08X-0001" % (AHEAD + 5),
                   "project-%08x-00001" % (AHEAD + 5), "%08x-0001" % (AHEAD + 5),
                   ident("project", AHEAD + 5, 1) + " ", "project-+%07x-0001" % (AHEAD + 5),
                   "project-7_%06x-0001" % (AHEAD + 5), "project-%08x_0001" % (AHEAD + 5),
                   ident("", AHEAD + 5, 1), 12345, None, ["list"]]

        def evidence(t):
            t.projects.append({"id": valid, "name": "p", "lines": [], "points": []})
            t._reactivation_receipts.update(("archive-%d" % index, value)
                                            for index, value in enumerate(invalid))
            t.archives.extend(["not an index entry", {"id": invalid[0]}])
            t.point_store.offsets.update({12345: [], None: []})
        tracker = self.boot(reconcile=self.inject(evidence))
        self.assertEqual(tracker._id("project"), ident("project", AHEAD, 2))

    def test_high_water_is_computed_after_archives_and_reconcile_before_captures(self):
        self.now = AHEAD
        archived = self.boot()
        archived.create_project("Keep")
        gone = archived.create_project("Archived")["id"]
        archived.archive_project(gone)
        archive_id = archived.archives[0]["id"]
        close(archived)
        self.now = UNSYNCED
        order = []
        tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, tracker)
        steps = tracker._high_water_steps

        def high_water(*args, **kwargs):
            order.append(("high_water", tracker.is_loaded(),
                          [entry["id"] for entry in tracker.archives]))
            return steps(*args, **kwargs)

        async def reconcile(t):
            order.append(("reconcile", t.is_loaded()))
            return [ident("project", AHEAD + 1, 9)]
        with mock.patch.object(tracker, "_high_water_steps", high_water):
            asyncio.run(tracker.initialize_async(reconcile))
        self.assertEqual(order, [("reconcile", False), ("high_water", False, [archive_id])])
        self.assertTrue(tracker.is_loaded())
        self.assertEqual(tracker.create_project("New")["id"], ident("project", AHEAD + 1, 10))
        self.assert_reloads(tracker)

    def test_sync_initialize_computes_the_mark_after_the_archives(self):
        self.now = AHEAD
        archived = self.sync_boot()
        archived.create_project("Keep")
        archived.archive_project(archived.create_project("Archived")["id"])
        self.assertEqual(archived.archives[0]["id"], ident("archive", AHEAD, 3))
        close(archived)
        self.now = UNSYNCED
        tracker = self.sync_boot()
        self.assertEqual(tracker._id("archive"), ident("archive", AHEAD, 4))

    def test_ids_of_this_boot_never_repeat_across_backward_clock_jumps(self):
        self.now = SYNCED + 100
        tracker = self.boot()
        ids = []
        for now in (SYNCED + 100, SYNCED + 100, SYNCED, SYNCED - 3600, SYNCED + 100,
                    SYNCED + 101, SYNCED + 50, SYNCED + 102):
            self.now = now
            ids.append(tracker.create_project("P%d" % len(ids))["id"])
        self.assertEqual(len(set(ids)), len(ids))
        self.assertEqual(ids, sorted(ids))
        self.assert_reloads(tracker)

    def test_backward_clock_jump_within_a_boot(self):
        """#100: an RMC sets the clock back while a line records; nothing is reused."""
        self.now = SYNCED + 600
        tracker = self.boot()
        tracker.create_project("Jump")
        tracker.start_line("Before", .2)
        tracker.add_vertex(fix(1)); tracker.add_vertex(fix(2))
        tracker.set_line_state("finish")
        before = tracker.add_asset("tree", "Before", "", fix(3), link_to_active_line=False)
        self.now = SYNCED                      # the receiver's clock is ten minutes behind
        line = tracker.start_line("After", .2)
        tracker.add_vertex(fix(10))
        tracker.set_line_state("finish")
        after = tracker.add_asset("tree", "After", "", fix(11), link_to_active_line=False)
        ids = every_id(tracker)
        self.assertEqual(len(set(ids)), len(ids))
        self.assertGreater(line["id"], tracker.projects[0]["lines"][0]["id"])
        self.assertGreater(after["id"], before["id"])
        self.assertEqual(len(tracker._line(tracker._project(), line["id"])["coordinates"]), 1)
        tracker.undo_last()
        self.assertEqual([point["id"] for point in tracker.projects[0]["points"]], [before["id"]])
        self.assert_reloads(tracker)

    def test_corrupt_evidence_near_the_second_limit_falls_back_once(self):
        def evidence(second):
            return self.inject(lambda t: t.projects.append(
                {"id": ident("project", second, 1), "name": "p", "lines": [], "points": []}))
        self.now = SYNCED
        normal = self.boot(os.path.join(self.tmp.name, "normal"), evidence(0xfffffffc))
        self.assertEqual(normal._id("point"), ident("point", 0xfffffffc, 2))
        self.log.reset_mock()
        tracker = self.boot(reconcile=evidence(0xfffffffe))
        first, second = tracker._id("point"), tracker._id("line")
        self.assertEqual(first[:-4], ident("point", SYNCED, 0)[:-4])
        self.assertEqual(second[:-4], ident("line", SYNCED, 0)[:-4])
        errors = [call for call in self.log.call_args_list if call.args[0] == "ERROR"]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("high-water", errors[0].args[2])

    def test_after_the_limit_fallback_ids_stay_monotonic_within_a_second(self):
        def evidence(t):
            t.projects.append({"id": ident("project", 0xfffffffe, 1), "name": "p",
                               "lines": [], "points": []})
            t.projects.append({"id": ident("project", SYNCED - 10, 4), "name": "q",
                               "lines": [], "points": []})
        with mock.patch.object(tracking.Tracker, "_id_start", support.REAL_ID_START):
            self.now = SYNCED
            tracker = self.boot(reconcile=self.inject(evidence))
            self.log.reset_mock()
            issued = [tracker._id("point") for _ in range(2000)]
        self.assertEqual(len(set(issued)), 2000)
        self.assertEqual(issued, sorted(issued))
        self.assertTrue(all(value[:-4] <= ident("point", SYNCED + 1, 0)[:-4]
                            for value in issued))
        errors = [call for call in self.log.call_args_list if call.args[0] == "ERROR"]
        self.assertEqual(len(errors), 1, errors)

    def test_the_counter_never_carries_into_the_ignored_range(self):
        """R-69: from the mark fffffffc-ffff the next id would enter the ignored range;
        the fallback starts before it, once, and stays monotonic for the boot."""
        self.now = SYNCED
        tracker = self.boot(reconcile=self.inject(lambda t: t.projects.append(
            {"id": ident("project", 0xfffffffc, 0xffff), "name": "p", "lines": [],
             "points": []})))
        self.log.reset_mock()
        with mock.patch.object(tracking.Tracker, "_id_start", support.REAL_ID_START):
            issued = [tracker._id("point") for _ in range(500)]
            tracker._raise_high_water({"id": ident("project", 0xfffffffc, 1),
                                       "lines": [{"id": ident("line", SYNCED + 50, 9)}]})
            issued += [tracker._id("point") for _ in range(500)]
        self.assertEqual(issued[0][:-4], ident("point", SYNCED, 0)[:-4])
        self.assertFalse([value for value in issued if value[6:14] >= "fffffffd"])
        self.assertEqual(issued, sorted(issued))
        self.assertEqual(len(set(issued)), len(issued))
        errors = [call for call in self.log.call_args_list if call.args[0] == "ERROR"]
        self.assertEqual(len(errors), 1, errors)

    def test_ids_keep_the_existing_format(self):
        with mock.patch.object(tracking.Tracker, "_id_start", support.REAL_ID_START):
            self.now = SYNCED
            tracker = self.boot(reconcile=self.inject(lambda t: t.projects.append(
                {"id": ident("project", SYNCED, 0xfffe), "name": "p", "lines": [],
                 "points": []})))
            issued = [tracker._id(prefix) for prefix in
                      ("project", "line", "point", "archive", "reactivation")]
            self.now = SYNCED + 5
            issued += [tracker._id("point") for _ in range(3)]
        for value in issued:
            self.assertRegex(value, FORMAT)
            self.assertTrue(FORMAT.fullmatch(value), value)


class CooperativeEvidenceTests(IdentifierFixture):
    """The evidence pass runs in the load's loop turns and reads no flash (#134 D1)."""

    def test_the_evidence_pass_reads_nothing_and_yields_every_sixteen_identifiers(self):
        from collections import Counter
        from maintenance_fixtures import LoopYieldProbe
        self.now = SYNCED
        seeded = self.boot()
        seeded.create_project("Archived")
        seeded.start_line("A", .2); seeded.add_vertex(fix(1)); seeded.set_line_state("finish")
        seeded.archive_project(seeded.projects[0]["id"])
        seeded.create_project("Many")
        for line in range(12):
            seeded.start_line("L%d" % line, .2)
            for index in range(3): seeded.add_vertex(fix(index, line))
            seeded.set_line_state("finish")
        for index in range(150):
            seeded.add_asset("tree", "A%d" % index, "", fix(index, 40), link_to_active_line=False)
        seeded.compact()
        close(seeded)
        probe = LoopYieldProbe()
        tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, tracker)
        steps, turns = tracker._high_water_steps, []

        def high_water(*args, **kwargs):
            probe.enter("high_water")
            try:
                for item in steps(*args, **kwargs):
                    turns.append(probe.sleeps)
                    yield item
            finally:
                probe.leave("high_water")
        with mock.patch.object(tracker, "_high_water_steps", high_water), probe:
            asyncio.run(tracker.initialize_async())
        per_turn = Counter(turns)
        self.assertGreaterEqual(len(turns), 1 + 12 + 150 + 1 + 12)
        self.assertLessEqual(max(per_turn.values()), 16, per_turn)
        self.assertEqual(probe.phase_gaps("high_water"), [])     # no row, no byte
        self.assertLessEqual(probe.max_records, 4)
        self.assertLessEqual(probe.max_bytes, 4096)
        highest = latest(every_id(tracker))
        self.assertGreater(tracker.create_project("Next")["id"][-14:], highest[-14:])


class DuplicateTests(IdentifierFixture):
    """Duplicates rc13 wrote load as rc13 loaded them (D7).

    Counted are only those the replay meets anyway (R-68): a project_created
    of a project that exists and a line_started of a line its project has.
    Lines and assets that repeat an identifier of another project are not
    counted: the boot pass computes the maximum and nothing else."""

    def duplicate_store(self):
        """Two rc13 boots with the clock at the same second (the #133 field case)."""
        self.now = UNSYNCED
        with rc13_identifiers():
            first = tracking.Tracker(self.path)
            first.create_project("P")                                # project-…-0001
            first.start_line("L", .2); first.add_vertex(fix(1))      # line-…-0002
            first.add_vertex(fix(2)); first.set_line_state("finish")
            first.add_asset("tree", "A", "", fix(3), link_to_active_line=False)  # point-…-0003
            first.compact()
            close(first)
            second = tracking.Tracker(self.path)
            second._sequence = 0
            second.create_project("Q")        # the id of P: rc13 drops it, P stays active
            second._sequence = 9
            second.create_project("R")
            second._sequence = 1
            second.start_line("L in R", .2)   # the id of L in another project
            second.add_vertex(fix(4)); second.set_line_state("finish")
            second._sequence = 2
            second.add_asset("tree", "A in R", "", fix(5), link_to_active_line=False)
            second.select_project(first.projects[0]["id"])
            second._sequence = 1
            second.start_line("L again", .2)  # the id of L in its own project
            close(second)

    def test_existing_duplicates_load_as_before_and_are_counted(self):
        from load_equality_fixtures import load_outcome
        self.duplicate_store()
        folder = os.path.dirname(self.path)
        with rc13_identifiers():
            expected = load_outcome(folder)
        self.assertEqual(load_outcome(folder), expected)
        with mock.patch.dict(state.app.stats):
            tracker = self.boot()
            counted = state.app.stats.get("tracking_duplicate_ids")
            live = json.dumps(__import__("web").ui_live_snapshot(), default=str)
        # Q (the replay drops it) and L again (its project has L); L in R and
        # A in R repeat identifiers of P and are not counted.
        self.assertEqual(counted, 2)
        self.assertNotIn("tracking_duplicate_ids", live)
        self.assertEqual(tracker.duplicate_ids, 2)
        self.assert_reloads(tracker)

    def test_an_unhashable_asset_id_loads_as_rc13_did(self):
        from load_equality_fixtures import load_outcome
        tracker = tracking.Tracker(self.path)
        tracker.create_project("P")
        tracker.add_asset("tree", "A", "", fix(1), link_to_active_line=False)
        tracker.add_asset("tree", "B", "", fix(2), link_to_active_line=False)
        tracker.compact(); close(tracker)
        checkpoint = self.path + ".checkpoint.json"
        with open(checkpoint) as source: rows = [json.loads(raw) for raw in source]
        for row in rows:
            if row.get("record") == "asset" and row["point"]["name"] == "A":
                row["point"]["id"] = ["not", "a", "string"]
        with open(checkpoint, "w") as target:
            target.write("".join(json.dumps(row) + "\n" for row in rows))
        folder = os.path.dirname(self.path)
        with rc13_identifiers():
            expected = load_outcome(folder)
        self.assertEqual(expected[0][0], "loaded")
        self.assertEqual(load_outcome(folder), expected)
        self.assertEqual(self.boot().projects[0]["points"][0]["id"], ["not", "a", "string"])

    def test_a_store_without_duplicates_counts_zero(self):
        tracker = self.boot()
        tracker.create_project("P"); tracker.start_line("L", .2); tracker.add_vertex(fix(1))
        close(tracker)
        with mock.patch.dict(state.app.stats):
            self.boot()
            self.assertEqual(state.app.stats.get("tracking_duplicate_ids"), 0)


class RestartTests(IdentifierFixture):
    def run_boot(self, label):
        """Project, line, asset and archive with the clock 42 s after power-on."""
        self.now = UNSYNCED
        tracker = self.boot()
        tracker.create_project("Archived " + label)
        tracker.start_line("Retained path " + label, .2); tracker.add_vertex(fix(50))
        tracker.set_line_state("finish")
        tracker.archive_project(tracker.projects[-1]["id"])
        project = tracker.create_project("Kept " + label)["id"]
        line = tracker.start_line("Line " + label, .2)
        tracker.add_vertex(fix(1)); tracker.add_vertex(fix(2))
        tracker.set_line_state("finish")
        asset = tracker.add_asset("tree", "Asset " + label, "", fix(3), link_to_active_line=False)
        return tracker, [project, line["id"], asset["id"], tracker.archives[-1]["id"]]

    def test_restart_with_unsynced_clock_never_repeats_any_id_class(self):
        first, first_ids = self.run_boot("one")
        archive_file = os.path.join(first.archive_dir, first_ids[3] + ".ndjson")
        with open(archive_file, "rb") as source: first_archive = source.read()
        close(first)
        second, second_ids = self.run_boot("two")
        self.assertEqual(len(set(first_ids + second_ids)), 8, (first_ids, second_ids))
        self.assertEqual(len(set(every_id(second))), len(every_id(second)))
        with open(archive_file, "rb") as source: self.assertEqual(source.read(), first_archive)
        lines = [line for project in second.projects for line in project["lines"]]
        self.assertEqual([len(line["coordinates"]) for line in lines], [2, 2])
        self.assertEqual([project["name"] for project in second.projects],
                         ["Kept one", "Kept two"])
        self.assert_reloads(second)


class AdoptionTests(IdentifierFixture):
    def test_restore_adoption_recomputes_the_high_water_mark(self):
        self.now = AHEAD
        other = self.boot(os.path.join(self.tmp.name, "other"))
        other.create_project("Elsewhere")
        other.start_line("L", .2); other.add_vertex(fix(1)); other.set_line_state("finish")
        other.add_asset("tree", "A", "", fix(2), link_to_active_line=False)
        backup = other.backup()
        highest = latest(every_id(other))
        self.now = UNSYNCED
        tracker = self.boot()
        tracker.create_project("Before restore")
        tracker.restore(backup)
        created = tracker.create_project("After restore")["id"]
        self.assertEqual(created, ident("project", AHEAD, 4))
        self.assertGreater(created[len("project"):], highest[len("point"):])
        self.assert_reloads(tracker)

    def test_the_restored_mark_holds_when_a_later_adoption_step_fails(self):
        self.now = AHEAD
        other = self.boot(os.path.join(self.tmp.name, "other"))
        other.create_project("Elsewhere")
        backup = other.backup()
        self.now = UNSYNCED
        tracker = self.boot()
        with mock.patch.object(tracker, "_measure_storage_bytes",
                               side_effect=OSError(5, "synthetic")) as measured:
            with self.assertRaises(OSError):
                tracker.restore(backup)
        self.assertEqual(measured.call_args.kwargs, {"adopt": True})
        self.assertEqual([p["name"] for p in tracker.projects], ["Elsewhere"])
        self.assertEqual(tracker._id("project"), ident("project", AHEAD, 2))

    def test_a_failing_restore_pass_refuses_the_restore_before_publication(self):
        """R-68: the pass runs on the staged survey; a failure is a restore refused
        unpublished, exactly as rc13 refused one whose publish hook failed."""
        import shutil as files
        from maintenance_fixtures import file_snapshot
        self.now = AHEAD
        other = self.boot(os.path.join(self.tmp.name, "other"))
        other.create_project("Elsewhere")
        other.start_line("L", .2); other.add_vertex(fix(1)); other.set_line_state("finish")
        backup = other.backup()
        self.now = UNSYNCED
        base = os.path.join(self.tmp.name, "base"); os.mkdir(base)
        seeded = self.boot(os.path.join(base, "survey"))
        seeded.create_project("Before restore"); close(seeded)

        def failing(*_args, **_kwargs):
            raise MemoryError("synthetic")
            yield

        def outcome(name, rc13):
            folder = os.path.join(self.tmp.name, name)
            files.copytree(base, folder)
            tracker = self.boot(os.path.join(folder, "survey"))
            with contextlib.ExitStack() as stack:
                if rc13:
                    stack.enter_context(rc13_identifiers())
                    tracker.before_restore_publish = failing
                else:
                    # Only the live tracker's pass fails (a staging tracker loads with one too).
                    passes = tracking.Tracker._evidence_steps
                    stack.enter_context(mock.patch.object(
                        tracking.Tracker, "_evidence_steps",
                        lambda owner, *args, **kwargs: (failing() if owner is tracker else
                                                        passes(owner, *args, **kwargs))))
                with self.assertRaises(MemoryError):
                    tracker.restore(backup)
            state = (survey_of(tracker), tracker.is_loaded(), tracker.is_install_pending(),
                     tracker._event_sequence, tracker.operation_progress["state"])
            tracker.create_project("After the refusal")
            close(tracker)
            reloaded = self.sync_boot(os.path.join(folder, "survey"))
            return state, survey_of(reloaded), file_snapshot(folder)
        self.assertEqual(outcome("current", False), outcome("rc13", True))

    def test_reactivation_adoption_raises_the_high_water_mark(self):
        # rc13 boots: ids at a synced clock, then archived after a power cycle,
        # so the archive id lies below the line and asset ids it holds.
        self.now = AHEAD
        with rc13_identifiers():
            first = tracking.Tracker(self.path)
            first.create_project("Keep")
            archived = first.create_project("Archived")["id"]
            first.start_line("L", .2); first.add_vertex(fix(1)); first.set_line_state("finish")
            first.add_asset("tree", "A", "", fix(2), link_to_active_line=False)
            inner = latest(every_id(first))
            close(first)
            self.now = UNSYNCED
            second = tracking.Tracker(self.path)
            second.archive_project(archived)
            archive_id = second.archives[0]["id"]
            close(second)
        self.assertLess(archive_id[len("archive"):], inner[len("point"):])
        tracker = self.boot()
        tracker.reactivate_archive(archive_id)
        self.assertIn(inner, every_id(tracker))
        line = tracker.start_line("New", .2)["id"]
        self.assertEqual(line, ident("line", AHEAD, 5))
        self.assertEqual(len(tracker._line(tracker._project(), line)["coordinates"]), 0)
        self.assert_reloads(tracker)


class ArchiveNameTests(IdentifierFixture):
    def test_archive_never_replaces_an_existing_archive_file(self):
        self.now = SYNCED
        tracker = self.boot()
        tracker.create_project("Keep")
        target = tracker.create_project("Archived")["id"]
        tracker.start_line("L", .2); tracker.add_vertex(fix(1)); tracker.set_line_state("finish")
        before = survey_of(tracker)
        upcoming = ident("archive", SYNCED, tracker._sequence + 1)
        os.makedirs(tracker.archive_dir, exist_ok=True)
        existing = os.path.join(tracker.archive_dir, upcoming + ".ndjson")
        with open(existing, "w") as target_file: target_file.write("an archive of another day\n")
        listing = sorted(os.listdir(os.path.dirname(self.path)))
        with self.assertRaises(OSError) as raised:
            tracker.archive_project(target)
        self.assertNotIsInstance(raised.exception, ValueError)
        self.assertIn("exists", str(raised.exception))
        with open(existing) as source: self.assertEqual(source.read(), "an archive of another day\n")
        self.assertEqual(sorted(os.listdir(tracker.archive_dir)), [upcoming + ".ndjson"])
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.path))), listing)
        self.assertEqual(survey_of(tracker), before)
        self.assertEqual(tracker.archives, [])
        # The refusal used the identifier up: the next attempt gets a new name.
        metadata = tracker.archive_project(target)
        self.assertGreater(metadata["id"], upcoming)
        self.assert_reloads(tracker)

    def test_the_refusal_answers_as_an_archive_write_failure(self):
        """The answer of a failed archive file write: 507 tracking_storage_failed."""
        import web
        from support import FakeStreamWriter
        self.now = SYNCED
        tracker = self.boot()
        tracker.create_project("Keep")
        target = tracker.create_project("Archived")["id"]
        upcoming = ident("archive", SYNCED, tracker._sequence + 1)
        os.makedirs(tracker.archive_dir, exist_ok=True)
        with open(os.path.join(tracker.archive_dir, upcoming + ".ndjson"), "w") as handle:
            handle.write("an archive of another day\n")
        raw = FakeStreamWriter()
        body = json.dumps({"action": "archive_project", "project_id": target}).encode()
        with mock.patch.object(web, "tracker", tracker), \
                mock.patch.object(web, "_admin_allowed", return_value=True), \
                mock.patch.object(web, "log") as logged:
            asyncio.run(web._handle_tracking_request(web._HttpAnswer(raw), "/api/tracking",
                                                     "POST", "", body, False, {}))
        answer = bytes(raw.buf).decode("utf-8")
        self.assertIn("507 Insufficient Storage", answer.splitlines()[0])
        self.assertIn('"tracking_storage_failed"', answer)
        self.assertIn(upcoming, str(logged.call_args_list))
        self.assertEqual([p["id"] for p in tracker.projects][-1], target)


class ArchiveIndexEvidenceTests(IdentifierFixture):
    """R-68: an archive index read after the boot pass is evidence before the next id.

    The index names archive ids and the ids of archived projects. Project
    creation (and archiving, as before) waits for an index left unreadable at
    boot; lines and assets cannot meet an id the index names."""

    def unreadable_at_boot(self):
        """Keep, G archived (its file then lost), the index unreadable during the boot."""
        self.now = AHEAD
        seeded = self.boot()
        self.keep = seeded.create_project("Keep")["id"]                 # (AHEAD, 1)
        self.gone = seeded.create_project("Gone")["id"]                 # (AHEAD, 2)
        self.archived = seeded.archive_project(self.gone)["id"]         # (AHEAD, 3)
        os.remove(os.path.join(seeded.archive_dir, self.archived + ".ndjson"))
        close(seeded)
        with mock.patch.object(tracking.archive, "_read_archive_index",
                               side_effect=OSError(5, "synthetic read failure")):
            tracker = self.boot()
        self.assertTrue(tracker.archives_unverified)
        return tracker

    def test_a_late_index_read_raises_the_mark_before_the_next_project(self):
        tracker = self.unreadable_at_boot()
        project = tracker.create_project("New")["id"]
        self.assertFalse(tracker.archives_unverified)
        self.assertEqual(project, ident("project", AHEAD, 4))
        metadata = tracker.archive_project(project)
        ids = [entry["id"] for entry in tracker.archives]
        self.assertEqual(len(set(ids)), len(ids))
        self.assertNotEqual(metadata["id"], self.archived)
        self.assertEqual(tracker._archive_metadata(metadata["id"])["project_id"], project)
        self.assertEqual(tracker._archive_metadata(self.archived)["project_id"], self.gone)
        self.assert_reloads(tracker)

    def test_projects_wait_for_an_unreadable_index_and_lines_do_not(self):
        from tracking.guards import ArchiveIndexUnavailable
        tracker = self.unreadable_at_boot()
        with mock.patch.object(tracking.archive, "_read_archive_index",
                               side_effect=OSError(5, "synthetic read failure")):
            with self.assertRaises(ArchiveIndexUnavailable) as raised:
                tracker.create_project("Refused")
            self.assertEqual(str(raised.exception), RECOVERY_HINT % "Archive index is not readable")
            tracker.select_project(self.keep)
            line = tracker.start_line("L", .2)["id"]
            tracker.add_vertex(fix(1)); tracker.set_line_state("finish")
            asset = tracker.add_asset("tree", "A", "", fix(2), link_to_active_line=False)["id"]
        self.assertEqual([p["name"] for p in tracker.projects], ["Keep"])
        self.assertEqual((line, asset), (ident("line", AHEAD, 2), ident("point", AHEAD, 3)))
        project = tracker.create_project("Later")["id"]
        self.assertEqual(project, ident("project", AHEAD, 4))
        self.assert_reloads(tracker)

    def test_a_reread_index_after_an_unclear_publication_is_evidence(self):
        self.now = AHEAD
        tracker = self.boot()
        tracker.create_project("Keep")
        tracker.archives = []                          # the RAM list an unclear write kept
        os.makedirs(tracker.archive_dir, exist_ok=True)
        with open(tracker.archive_index_path, "w") as target:
            json.dump({"kind": "survey_archive_index", "schema_version": 5, "archives": [
                {"id": ident("archive", AHEAD + 9, 1), "project_id": ident("project", AHEAD, 7)}]},
                target)
        self.assertTrue(tracker._load_archives())
        self.assertEqual(tracker._id("archive"), ident("archive", AHEAD + 9, 2))


class StakeoutEvidenceTests(IdentifierFixture):
    """R-68: a stakeout root that cannot be listed at boot is unavailable evidence, not none.

    Stakeout folders are named by project ids only: before the next project id
    the listing is tried once more, and project creation is refused while it
    still fails. Lines and assets are unaffected."""

    def failing_boot(self):
        import stakeout
        self.root = os.path.join(self.tmp.name, "stakeout.sets")
        os.mkdir(self.root)
        self.folder = ident("project", AHEAD + 5, 3)
        os.mkdir(os.path.join(self.root, self.folder))
        self.store = stakeout.TargetStore(self.root)
        self.now = UNSYNCED
        seeded = self.boot()
        self.keep = seeded.create_project("Keep")["id"]
        close(seeded)
        listdir = os.listdir

        def failing(path="."):
            if path == self.root:
                raise OSError(5, "synthetic root read failure")
            return listdir(path)
        self.failing = mock.patch.object(stakeout.os, "listdir", failing)
        with self.failing:
            tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
            self.addCleanup(close, tracker)
            asyncio.run(tracker.initialize_async(self.store.reconcile_deletions,
                                                 self.store.root_names))
        self.assertTrue(tracker.is_loaded())
        return tracker

    def test_a_listing_that_recovers_is_read_before_the_next_project(self):
        tracker = self.failing_boot()
        self.assertEqual(tracker.create_project("New")["id"], ident("project", AHEAD + 5, 4))
        self.assertEqual(tracker.create_project("Next")["id"], ident("project", AHEAD + 5, 5))
        self.assert_reloads(tracker)

    def test_a_failure_while_adopting_the_listing_keeps_the_gate(self):
        """R-69: the gate opens only after the listing's evidence was adopted."""
        tracker = self.failing_boot()
        evidence = tracking.Tracker._evidence_steps
        calls = []

        def failing_once(owner, *args, **kwargs):
            calls.append(kwargs.get("names"))
            if len(calls) == 1:
                raise MemoryError("synthetic")
            return evidence(owner, *args, **kwargs)
        retry, listings = tracker._names_retry, []
        tracker._names_retry = lambda: listings.append(1) or retry()
        with mock.patch.object(tracking.Tracker, "_evidence_steps", failing_once):
            with self.assertRaises(MemoryError):
                tracker.create_project("Refused")
            self.assertEqual(tracker.create_project("New")["id"], ident("project", AHEAD + 5, 4))
            tracker.create_project("Third")
        self.assertEqual(len(listings), 2)
        self.assertEqual([p["name"] for p in tracker.projects], ["Keep", "New", "Third"])
        self.assert_reloads(tracker)

    def test_a_listing_that_keeps_failing_refuses_projects_only(self):
        tracker = self.failing_boot()
        with self.failing:
            with self.assertRaises(OSError) as raised:
                tracker.create_project("Refused")
            self.assertNotIsInstance(raised.exception, ValueError)
            self.assertEqual(str(raised.exception),
                             RECOVERY_HINT % "Stakeout folders cannot be listed")
            tracker.select_project(self.keep)
            tracker.start_line("L", .2); tracker.add_vertex(fix(1)); tracker.set_line_state("finish")
            tracker.add_asset("tree", "A", "", fix(2), link_to_active_line=False)
        self.assertEqual([p["name"] for p in tracker.projects], ["Keep"])
        self.assertEqual(tracker.create_project("Later")["id"], ident("project", AHEAD + 5, 4))
        self.assert_reloads(tracker)

    def test_root_names_lists_the_root(self):
        import stakeout
        store = stakeout.TargetStore(os.path.join(self.tmp.name, "missing"))
        self.assertEqual(store.root_names(), ())
        os.mkdir(store.root); os.mkdir(os.path.join(store.root, "a"))
        self.assertEqual(list(store.root_names()), ["a"])
        with mock.patch.object(stakeout.os, "listdir", side_effect=OSError(5, "synthetic")):
            self.assertIsNone(store.root_names())


class Rc13EqualityTests(IdentifierFixture):
    """With the clock ahead of all evidence, batch 3 behaves as rc13 (#138 AM-5)."""

    def scenario(self, folder):
        """Load, capture, archive, reactivate, restore and reconcile under a synced clock."""
        import stakeout
        path = os.path.join(folder, "survey")
        self.now = SYNCED
        t = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        asyncio.run(t.initialize_async())
        keep = t.create_project("Keep")["id"]
        t.start_line("L", .2)
        for index in range(3): t.add_vertex(fix(index))
        t.set_line_state("finish")
        t.add_asset("tree", "A", "", fix(9), link_to_active_line=False)
        archived = t.create_project("Archived")["id"]
        t.start_line("M", .2); t.add_vertex(fix(20)); t.set_line_state("finish")
        self.now += 1
        archive = t.archive_project(archived)["id"]
        t.select_project(keep)
        self.now += 1
        t.reactivate_archive(archive)
        backup = t.backup()
        close(t)
        self.now += 5
        root = os.path.join(folder, "stakeout.sets"); os.mkdir(root)
        os.mkdir(os.path.join(root, keep + ".deleting"))
        u = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        asyncio.run(u.initialize_async(stakeout.TargetStore(root).reconcile_deletions))
        u.create_project("After")
        u.restore(backup)
        u.create_project("After restore")
        result = (survey_of(u), u._event_sequence, sorted(os.listdir(folder)),
                  sorted(os.listdir(u.archive_dir)), sorted(os.listdir(root)))
        close(u)
        from maintenance_fixtures import file_snapshot
        return result, file_snapshot(folder)

    def test_a_synced_clock_issues_the_ids_and_files_of_rc13(self):
        """Only the counter start differs: pinned here to rc13's per-boot counter."""
        current = os.path.join(self.tmp.name, "current"); os.mkdir(current)
        reference = os.path.join(self.tmp.name, "rc13"); os.mkdir(reference)
        issue = tracking.Tracker._id

        def counted(tracker, prefix):
            tracker._rc13_counter = getattr(tracker, "_rc13_counter", 0) + 1
            return issue(tracker, prefix)
        with mock.patch.dict(state.app.stats):
            with rc13_identifiers():
                expected = self.scenario(reference)
            with mock.patch.object(tracking.Tracker, "_id", counted), \
                    mock.patch.object(tracking.Tracker, "_id_start",
                                      lambda tracker: tracker._rc13_counter & 0xffff):
                self.assertEqual(self.scenario(current), expected)

    def test_the_load_corpus_loads_as_rc13_did(self):
        from load_equality_fixtures import load_outcome, rc11_corpus
        for name, builder in rc11_corpus():
            with self.subTest(name):
                folder = os.path.join(self.tmp.name, name); os.mkdir(folder)
                if getattr(builder, "files", None) is not None:
                    for file_name, text in builder.files.items():
                        with open(os.path.join(folder, file_name), "w") as target:
                            target.write(text)
                else:
                    self.now = SYNCED
                    tracker = tracking.Tracker(os.path.join(folder, "survey"))
                    try: builder(tracker)
                    finally: close(tracker)
                backup = os.path.join(self.tmp.name, name + ".copy")
                shutil.copytree(folder, backup)
                self.now = SYNCED + 10
                with rc13_identifiers():
                    expected = load_outcome(backup)
                self.assertEqual(load_outcome(folder), expected)


class CaptureHotPathTests(unittest.TestCase):
    """_id stays O(1): no loop, no scan, no store access (#133 proof obligation)."""

    def test_id_has_no_loop_and_reads_no_store(self):
        import ast
        from source_checks import source_tree
        tree = source_tree(tracking.Tracker._id)
        loops = [node for node in ast.walk(tree) if isinstance(
            node, (ast.For, ast.While, ast.ListComp, ast.SetComp, ast.DictComp,
                   ast.GeneratorExp))]
        self.assertEqual(loops, [])
        attributes = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        self.assertFalse(attributes & {"projects", "archives", "point_store",
                                       "_reactivation_receipts"}, attributes)

    def test_native_id_allocates_what_rc13_allocated_within_a_second(self):
        """MicroPython 1.28: bytes allocated by one _id, rc13 text vs current text."""
        import inspect
        import textwrap
        from rc13_identifier_reference import _CORE
        binary = micropython_binary()
        rc13 = _CORE[_CORE.index("    def _id(self, prefix):"):]
        current = inspect.getsource(tracking.Tracker._id)
        start = inspect.getsource(support.REAL_ID_START)
        script = NATIVE_ID_PROBE % {
            "rc13": textwrap.indent(textwrap.dedent(rc13), "    "),
            "current": textwrap.indent(textwrap.dedent(current), "    "),
            "start": textwrap.indent(textwrap.dedent(start), "    ")}
        folder = tempfile.mkdtemp(prefix="esp-rtk-native-ids-")
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "probe.py"), "w") as target: target.write(script)
        output = subprocess.run([binary, os.path.join(folder, "probe.py")],
                                capture_output=True, text=True, timeout=60, check=True,
                                cwd=folder).stdout
        rows = dict(line.split("|", 1) for line in output.splitlines())
        self.assertEqual(rows["format"], "ok")
        self.assertEqual(rows["same_second"].split(",")[0], rows["same_second"].split(",")[1])
        # A new second also draws os.urandom(2): one bytes object of two bytes
        # (64 bytes of heap blocks on the 64-bit unix port).
        rc13_new, current_new = map(int, rows["new_second"].split(","))
        self.assertLessEqual(current_new - rc13_new, 64)
        self.assertEqual(rows["urandom"], "bytes 2 True")


class LowMemoryTests(unittest.TestCase):
    """R-68: the boot pass computes the maximum only; it allocates nothing per identifier."""

    def test_native_evidence_pass_runs_under_a_heap_lock(self):
        rows = self.native_pass(NATIVE_HEAP_PROBE)
        self.assertEqual(rows["locked"], "completed %d" % (1 + 40 + 1504 + 2 + 2 + 40 + 20 * 40 + 3))
        self.assertEqual(rows["mark"], "%08x %04x" % (0x6b49d300, 0x0042))

    def native_pass(self, store_script):
        """Run the production pass source and store_script in a fresh MicroPython process."""
        import ast
        binary = micropython_binary()
        with open(tracking.core.__file__, encoding="utf-8") as handle:
            source = handle.read()
        tree = ast.parse(source)
        parts = [ast.get_source_segment(source, node) for node in tree.body
                 if (isinstance(node, ast.Assign) and node.targets[0].id.startswith("_HEX")) or
                 (isinstance(node, ast.Assign) and node.targets[0].id == "_ID_CHARS") or
                 (isinstance(node, ast.FunctionDef) and node.name.startswith("_hex"))]
        tracker_class = next(node for node in tree.body if isinstance(node, ast.ClassDef))
        methods = [ast.get_source_segment(source, node) for node in tracker_class.body
                   if isinstance(node, ast.FunctionDef) and
                   node.name in ("_note_id", "_evidence_steps", "_adopt_evidence")]
        script = ("import gc, micropython\n" + "\n".join(parts) +
                  "\nclass T:\n    _id_second = 0\n    _sequence = 0\n    _id_limit = 0\n" +
                  "\n".join("    " + line for method in methods
                            for line in method.splitlines()) + "\n" + store_script)
        folder = tempfile.mkdtemp(prefix="esp-rtk-native-cold-")
        self.addCleanup(shutil.rmtree, folder, True)
        with open(os.path.join(folder, "probe.py"), "w", encoding="utf-8") as target:
            target.write(script)
        result = subprocess.run([binary, os.path.join(folder, "probe.py")],
                                capture_output=True, text=True, timeout=60, cwd=folder)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return dict(line.split("|", 1) for line in result.stdout.splitlines())

    def test_native_malformed_ids_with_cold_characters_allocate_nothing(self):
        """R-69: characters never interned in the process, built from decoded bytes."""
        cold = [chr(code) for code in range(0x100, 0x100 + 400)] + list("!#%&()*+,;<=>?@[]^`{|}~")
        raws = []
        for index, char in enumerate(cold):
            position = index % 12
            digits = list("6b49d2000abc")
            digits[position] = char
            text = "point-%s-%s" % ("".join(digits[:8]), "".join(digits[8:]))
            raws.append(repr(text.encode("utf-8")))
        rows = self.native_pass(NATIVE_COLD_PROBE % ",\n    ".join(raws))
        self.assertEqual(rows["locked"], "completed %d" % (1 + len(cold) + 1))
        self.assertEqual(rows["mark"], "%08x %04x" % (0x6b49d200, 0x0001))


NATIVE_HEAP_PROBE = '''

class Store:
    pass

t = T()
store = Store()
store.offsets = {"line-6b49d200-%04x" % i: [] for i in range(40)}
store.segment_lines = {n: {"line-6b49d200-%04x" % i for i in range(40)} for n in range(1, 21)}
projects = [{"id": "project-6b49d200-0001",
             "lines": [{"id": "line-6b49d200-%04x" % i} for i in range(40)],
             "points": [{"id": "point-6b49d200-%04x" % (100 + i)} for i in range(1500)]
             + [{"id": ["not", "hashable"]}, {"id": 12345}, {"id": "p1"},
                {"id": "project-0000000-00001"}]}]
archives = [{"id": "archive-6b49d250-0007", "project_id": "project-6b49d240-0001"},
            "not an entry"]
receipts = {"archive-6b49d250-0007": "project-6b49d240-0001", "x": ["y"]}
names = ["project-6b49d300-0042.deleting", "README", "project-6b49d2ff-ffff"]
t._ev = [0, 0, 0]
steps = t._evidence_steps(projects, archives, receipts, store, names)

def drive(steps, counted):
    micropython.heap_lock()
    try:
        for _ in steps:
            counted[0] += 1
    except MemoryError:
        counted[1] = 1
    micropython.heap_unlock()

counted = [0, 0]
gc.collect()
drive(steps, counted)
print("locked|%s %d" % ("MemoryError after" if counted[1] else "completed", counted[0]))
t._adopt_evidence()
print("mark|%08x %04x" % (t._id_second, t._sequence))
'''


NATIVE_COLD_PROBE = '''
RAW = [
    %s]
values = [raw.decode() for raw in RAW]
projects = [{"id": "project-6b49d200-0001", "points": [{"id": value} for value in values]
             + [{"id": "point-6b49d200-0001"}]}]
t = T()
t._ev = [0, 0, 0]
steps = t._evidence_steps(projects)

def drive(steps, counted):
    micropython.heap_lock()
    try:
        for _ in steps:
            counted[0] += 1
    except MemoryError:
        counted[1] = 1
    micropython.heap_unlock()

counted = [0, 0]
gc.collect()
drive(steps, counted)
print("locked|%%s %%d" %% ("MemoryError after" if counted[1] else "completed", counted[0]))
t._adopt_evidence()
print("mark|%%08x %%04x" %% (t._id_second, t._sequence))
'''


NATIVE_ID_PROBE = '''
import gc, os, time
def log(*args): pass

class Rc13:
    _sequence = 0
%(rc13)s

class Current:
    _sequence = 0
    _id_second = 0
    _id_limit = 0
%(current)s
%(start)s

def allocated(tracker, prefix):
    gc.collect(); gc.disable()
    before = gc.mem_alloc()
    tracker._id(prefix)
    used = gc.mem_alloc() - before
    gc.enable()
    return used

old, new = Rc13(), Current()
old._id("point"); new._id("point")
same = (allocated(old, "point"), allocated(new, "point"))
new._id_second = 0
fresh = (allocated(old, "point"), allocated(new, "point"))
value = new._id("project")
ok = len(value) == len("project-") + 13 and value[-5] == "-"
print("format|" + ("ok" if ok else value))
print("same_second|%%d,%%d" %% same)
print("new_second|%%d,%%d" %% fresh)
raw = os.urandom(2)
print("urandom|%%s %%d %%s" %% (type(raw).__name__, len(raw), 0 <= (raw[0] << 8 | raw[1]) <= 0xffff))
'''


if __name__ == "__main__":
    unittest.main()
