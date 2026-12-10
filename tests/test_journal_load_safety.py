# SPDX-License-Identifier: AGPL-3.0-only
"""#136 (batch 6a of #138, R-64): journal load safety and index evidence.

The journal is the replay authority. A listing, stat, open or read error on
a journal segment the load needs, and an oversize segment, fail the load
cleanly with a named cause and keep every file: none of them is skipped and
later retired by a compaction. Listings that decide replay, retirement or
installation are strict. Unmarked stores keep their index candidates and a
marked store refreshes its index best-effort. Malformed, unterminated and
foreign rows are handled exactly as rc12 handled them (#137 is batch 6b).
Everything else loads exactly as rc12 did (Rc12EqualityTests, against the
verbatim rc12 functions).
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import json
import os
import shutil
import tempfile
import contextlib
import unittest
import warnings
from unittest import mock

import tracking
from fakes import FIX
from restore_power_cut_fixtures import close, fix, survey
from maintenance_fixtures import (FaultyOs, assert_load_fails_cleanly, assert_store_reloads,
                                  compaction_survey, failing_boot, file_snapshot, incident_state,
                                  listed_by, mutation_trace, recovery_prefix_class, survey_of)
from rc12_load_reference import rc12_load
import journal_tail_fixtures
from journal_tail_fixtures import legacy_two_segments
from load_equality_fixtures import (CooperativeLoadFixture, load_outcome, micropython_runtime,
                                    rc11_corpus)


def journal_files(folder):
    """file_snapshot without the index: a stale index is refreshed by every successful
    load of a marked store, as in rc12; everything else must stay byte-identical."""
    return {name: data for name, data in file_snapshot(folder).items()
            if ".index.json" not in name}


class JournalSafetyFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-journal-safety-")
        self.addCleanup(self.tmp.cleanup)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        for patch in (mock.patch.object(tracking.Tracker, "storage_capacity",
                                        return_value={"writable": True}),
                      mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0))):
            patch.start(); self.addCleanup(patch.stop)
        log = support.patch_module_global("tracking", "log")
        self.log = log.start(); self.addCleanup(log.stop)

    def store(self, builder, name="store"):
        """(tracker path, survey_of the built tracker, builder's result) of a new store."""
        folder = os.path.join(self.tmp.name, name)
        os.mkdir(folder)
        tracker = tracking.Tracker(os.path.join(folder, "survey"))
        try:
            extra = builder(tracker)
            expected = survey_of(tracker)
        finally: close(tracker)
        return os.path.join(folder, "survey"), expected, extra

    def loaded(self, path):
        tracker = tracking.Tracker(path)
        self.addCleanup(close, tracker)
        return tracker

    def segments(self, path):
        folder, base = os.path.dirname(path), os.path.basename(path)
        return sorted(name for name in os.listdir(folder)
                      if name.startswith(base + ".segment-") and name.endswith(".jsonl"))


def journal_only(t):
    """An unmarked journal-only store without points or index: project events only."""
    t.create_project("Journal one")
    t.create_project("Journal two")
    os.remove(t.journal_history_path)


def tail_project(t):
    """A compacted store whose journal tail creates a project after the checkpoint."""
    survey(t, "Old", (6, 4), 2, 0)
    t.create_project("Tail project")


class StrictListingTests(JournalSafetyFixture):
    def test_load_history_fallback_and_retirement_listings_are_strict(self):
        with self.subTest("replay listing"):
            path, expected, _ = self.store(compaction_survey, "replay")
            faults = FaultyOs(("listdir", listed_by("_journal_segments"), None))
            assert_load_fails_cleanly(self, path, "journal_unreadable", "af",
                                      repair=lambda folder: None, expected=expected,
                                      patches=(faults,))
            self.assertTrue(faults.raised)
        with self.subTest("unmarked fallback listing"):
            path, expected, _ = self.store(journal_only, "fallback")
            faults = FaultyOs(("listdir", listed_by("_journal_fallback_allowed_steps"), None))
            results = assert_load_fails_cleanly(self, path, "journal_unreadable", "a",
                                                repair=lambda folder: None, expected=expected,
                                                patches=(faults,))
            self.assertEqual([entry for entry in results[0]["trace"]
                              if "journal-history" in entry[-1] and entry[0] != "rename"], [])
        with self.subTest("retirement listing"):
            path, expected, _ = self.store(compaction_survey, "retirement")
            tracker = self.loaded(path)
            before = self.segments(path)
            with FaultyOs(("listdir", listed_by("compact_async"), None)) as faults:
                with self.assertRaises(OSError):
                    tracker.compact()
            self.assertTrue(faults.raised)
            self.assertEqual(self.segments(path), before)
            assert_store_reloads(self, tracker, expected)

    def test_history_never_records_a_complete_journal_without_segments(self):
        def marked_journal(t):
            # A virgin load published a complete fence; the journal grew since.
            t.create_project("Marked")
            t.start_line("M", .2)
            for index in range(3): t.add_vertex(fix(index, 1))
        path, expected, _ = self.store(marked_journal)
        tracker = self.loaded(path)
        self.assertTrue(tracker._read_journal_history()["complete"])
        published = []
        original = tracking.Tracker._write_journal_history_steps

        def recording(self, complete, order=0, segments=None):
            published.append((complete, order, list(segments or [])))
            return original(self, complete, order, segments)
        before = file_snapshot(os.path.dirname(path))
        with mock.patch.object(tracking.Tracker, "_write_journal_history_steps", recording), \
                FaultyOs(("listdir", listed_by("_checkpoint_history"), None)) as faults:
            with self.assertRaises(OSError):
                tracker.compact()
        self.assertTrue(faults.raised)
        self.assertEqual([call for call in published if call[0] and call[1] and not call[2]], [])
        self.assertEqual(file_snapshot(os.path.dirname(path)), before)
        assert_store_reloads(self, tracker, expected)

    def restore_store(self):
        """(old store path, its survey, the payload of a different survey, the restored survey)."""
        path, old, _ = self.store(tail_project, "old")
        _new_path, _new, payload = self.store(
            lambda t: (survey(t, "New", (2,), 1, 0), t.backup())[1], "new")
        reference = os.path.join(self.tmp.name, "reference")
        shutil.copytree(os.path.dirname(path), reference)
        tracker = tracking.Tracker(os.path.join(reference, "survey"))
        try: tracker.restore(json.loads(json.dumps(payload)))
        finally: close(tracker)
        fresh = tracking.Tracker(os.path.join(reference, "survey"))
        try: restored = survey_of(fresh)
        finally: close(fresh)
        self.assertNotEqual(restored, old)
        self.assertEqual([project["name"] for project in restored["projects"]], ["New"])
        return path, old, payload, restored

    def test_restore_roll_forward_fails_on_a_listing_error_and_retries(self):
        path, _old, payload, restored = self.restore_store()
        tracker = self.loaded(path)
        faults = FaultyOs(("listdir", listed_by("_restore_roll_forward_steps"), None))
        with faults:
            with self.assertRaises(OSError):
                tracker.restore(json.loads(json.dumps(payload)))
        self.assertTrue(faults.raised)
        self.assertTrue(os.path.exists(tracker.restore_commit_path))
        close(tracker)
        result = failing_boot(path, faults)
        self.assertEqual((result["state"]["state"], result["state"]["code"]),
                         ("error", "restore_install_failed"))
        self.assertTrue(os.path.exists(tracker.restore_commit_path))
        fresh = tracking.Tracker(path)
        try: self.assertEqual(survey_of(fresh), restored)
        finally: close(fresh)
        self.assertFalse(os.path.exists(tracker.restore_commit_path))

    def test_restore_staging_commit_never_names_an_empty_journal_list_after_a_listing_error(self):
        path, old, payload, _restored = self.restore_store()
        tracker = self.loaded(path)
        before = file_snapshot(os.path.dirname(path))
        with FaultyOs(("listdir", listed_by("_write_restore_commit"), None)) as faults:
            with self.assertRaises(OSError):
                tracker.restore(json.loads(json.dumps(payload)))
        self.assertTrue(faults.raised)
        self.assertFalse(os.path.exists(tracker.restore_commit_path))
        self.assertEqual(file_snapshot(os.path.dirname(path)), before)
        assert_store_reloads(self, tracker, old)

    def test_reactivation_numbering_fails_on_a_listing_error(self):
        from archive_reactivation_fixtures import seed

        def archived(t):
            return seed(t)[0]
        path, expected, metadata = self.store(archived)
        tracker = self.loaded(path)
        with FaultyOs(("listdir", listed_by("_record_steps"), None)) as faults:
            with self.assertRaises(Exception):
                asyncio.run(tracker.reactivate_archive_async(metadata["id"]))
        self.assertTrue(faults.raised)
        self.assertEqual([item["id"] for item in tracker.archives], [metadata["id"]])
        self.assertEqual([name for name in os.listdir(os.path.dirname(path))
                          if ".reactivat" in name], [])
        assert_store_reloads(self, tracker, expected)


def tail_segment(path):
    """The journal segment after the checkpoint of a compaction_survey store."""
    folder, base = os.path.dirname(path), os.path.basename(path)
    names = sorted(name for name in os.listdir(folder)
                   if name.startswith(base + ".segment-") and name.endswith(".jsonl"))
    assert len(names) == 1, names
    return os.path.join(folder, names[0])


def oversize_tail(t):
    """A compacted store whose journal tail is above 64 KiB (#138 §7 oversize_segment)."""
    survey(t, "Oversize", (3,), 1, 0)
    t.create_project("Many assets")
    index = 0
    while os.path.getsize(t._segment_path()) <= 65536:
        t.add_asset("tree", "Asset %d" % index, "n" * 200, fix(index, 3),
                    link_to_active_line=False)
        index += 1


class ReadErrorTests(JournalSafetyFixture):
    def test_stat_open_or_read_error_on_a_required_segment_fails_with_journal_unreadable(self):
        path, expected, _ = self.store(compaction_survey)
        tail = os.path.basename(tail_segment(path))
        for call in ("stat", "open", "read"):
            with self.subTest(call):
                faults = FaultyOs((call, tail, None))
                assert_load_fails_cleanly(self, path, "journal_unreadable", "af",
                                          repair=lambda folder: None, expected=expected,
                                          patches=(faults,))
                self.assertTrue(faults.raised)

    def test_transient_read_error_then_compaction_cannot_retire_unreplayed_events(self):
        path, expected, _ = self.store(compaction_survey)
        tail = os.path.basename(tail_segment(path))
        tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        failure = None
        try:
            with FaultyOs(("read", tail, None)):
                try: tracker.initialize()
                except tracking.guards.SurveyLoadError as error: failure = error
            if failure is None:
                tracker.compact()                     # rc12: retires the unread tail
        finally: close(tracker)
        fresh = tracking.Tracker(path)
        try: self.assertEqual(survey_of(fresh), expected)
        finally: close(fresh)
        self.assertEqual(failure.cause, "journal_unreadable")

    def test_origin_proof_and_history_digest_read_errors_fail_with_journal_unreadable(self):
        def unmarked(t):
            t.create_project("Origin")
            t.start_line("O", .2)
            for index in range(4): t.add_vertex(fix(index, 1))
            t.set_line_state("finish")
            t.create_project("Origin two")
            os.remove(t.journal_history_path)

        def marked(t):
            for name in ("History", "History two", "History three"): t.create_project(name)
            t._sync_journal(close=False)
            t._checkpoint_history()          # a complete fence with segment digests
        for label, builder in (("origin proof", unmarked), ("history digest", marked)):
            with self.subTest(label):
                path, expected, _ = self.store(builder, label.replace(" ", "-"))
                self.assertFalse(os.path.exists(path + ".checkpoint.json"))
                faults = FaultyOs(("read", "segment-000001.jsonl", None))
                assert_load_fails_cleanly(self, path, "journal_unreadable", "a",
                                          repair=lambda folder: None, expected=expected,
                                          patches=(faults,))
                self.assertTrue(faults.raised)
        # A segment the history names but flash lacks is not proven, as in rc12.
        path, _expected, _ = self.store(marked, "history-missing")
        os.rename(path + ".segment-000001.jsonl", path + ".moved")
        assert_load_fails_cleanly(self, path, "checkpoint_unusable", "a")

    def late_failure(self, name, fault):
        """A failure at segment 2 after segment 1 replayed schema-4 vertices (#138 D3)."""
        path, _expected, _ = self.store(legacy_two_segments, name)
        sizes = [os.path.getsize(path + ".segment-%06d.jsonl" % number) for number in (1, 2)]
        self.assertLess(sizes[0], sizes[1])
        patch = (mock.patch.object(tracking.journal, "SEGMENT_HARD_LIMIT_BYTES", sum(sizes) // 2)
                 if fault == "oversize" else FaultyOs((fault, "segment-000002.jsonl", None)))
        before = file_snapshot(os.path.dirname(path))
        boots = [failing_boot(path, patch) for _boot in range(2)]
        return path, before, boots

    def test_a_late_replay_failure_writes_nothing_after_detection(self):
        for fault, cause in (("stat", "journal_unreadable"), ("open", "journal_unreadable"),
                             ("read", "journal_unreadable"),
                             ("oversize", "journal_segment_oversize")):
            with self.subTest(fault):
                path, before, boots = self.late_failure("late-" + fault, fault)
                first, second = boots
                self.assertEqual(first["state"]["cause"], cause)
                written = [entry for entry in first["trace"] if entry[0] in ("write", "flush")]
                self.assertTrue(written)
                classes = {recovery_prefix_class(path, entry) for entry in written}
                self.assertIn("h", classes)
                self.assertLessEqual(classes, {"e", "h"})     # a new point store and its records
                # No write call after the failure was first raised (R-65).
                self.assertEqual(first["trace"][first["detected"]:], [])
                if fault == "oversize":
                    # Found by a successful stat: the replay's records were flushed
                    # before the failure, so a later close commits nothing.
                    self.assertEqual(first["files_collected"], first["files_at_end"])
                    self.assertEqual([entry for entry in first["finalised"]
                                      if entry[0] != "close"], [])
                self.assertEqual(sorted(set(before) - set(first["files_at_end"])), [])
                # The second boot fails the same way; after an oversize segment it
                # finds the flushed records and writes nothing.
                self.assertEqual(second["state"], first["state"])
                self.assertEqual(second["trace"][second["detected"]:], [])
                if fault == "oversize":
                    self.assertEqual([entry for entry in second["trace"]
                                      if entry[0] in ("write", "flush")], [])
                    self.assertEqual(second["files_collected"], first["files_collected"])

    @mock.patch("tracking.core.time.time", new=lambda: 1_800_000_000)   # see Rc12EqualityTests
    def test_a_replay_error_after_legacy_vertices_keeps_rc12s_path(self):
        # A fault-caused failure (here journal_replay_failed of batch 1; the
        # same holds for journal_unreadable): nothing is flushed after a
        # file-system error (R-65, AM-6), so a later close may commit the
        # buffered replay records, exactly as in rc12. Residual until the
        # block-device choke point of the redesigned batch 2.
        path, _expected, _ = self.store(legacy_two_segments)
        original = tracking.Tracker._apply

        def apply(tracker, event):
            if event.get("event") == "line_paused":
                raise OSError(5, "io")
            return original(tracker, event)
        outcomes = []
        for rc12 in (True, False):
            copy = os.path.join(self.tmp.name, "replay-error-%d" % rc12)
            shutil.copytree(os.path.dirname(path), copy)
            with contextlib.ExitStack() as stack:
                if rc12: stack.enter_context(rc12_load())
                result = failing_boot(os.path.join(copy, "survey"),
                                      mock.patch.object(tracking.Tracker, "_apply", apply))
            def names(entries):
                return [(entry[0],) + tuple(os.path.basename(item) for item in entry[1:])
                        for entry in entries]
            state = dict(result["state"], message=result["state"]["message"].replace(copy, ""))
            outcomes.append((state, names(result["trace"]), names(result["finalised"]),
                             result["files_collected"]))
        self.assertEqual(outcomes[0][0]["cause"], "journal_replay_failed")
        self.assertEqual(outcomes[0], outcomes[1])

    def test_oversize_segment_fails_and_is_not_renamed(self):
        limit = mock.patch.object(tracking.journal, "SEGMENT_HARD_LIMIT_BYTES", 65536)
        path, expected, _ = self.store(oversize_tail)
        self.assertGreater(os.path.getsize(tail_segment(path)), 65536)
        assert_load_fails_cleanly(self, path, "journal_segment_oversize", "af",
                                  repair=lambda folder: None, expected=expected,
                                  patches=(limit,))
        self.assertFalse([name for name in os.listdir(os.path.dirname(path))
                          if name.endswith(".oversize")])


def incident_with_complete_history(t):
    """The incident state (a checkpoint candidate behind the point store) whose
    journal history claims completeness: the fallback reads the journal."""
    before = incident_state(t)
    t._sync_journal(close=True)
    segments = [[number, *t._journal_digest(path)] for number, path in t._segment_files()]
    assert segments
    t._write_journal_history(True, t._event_sequence, segments)
    return before


class CausePrecedenceTests(JournalSafetyFixture):
    """#134 D2: a deficit found during checkpoint selection names the failure."""

    def test_deficit_then_a_journal_read_error_fails_with_point_store_behind_checkpoint(self):
        path, _expected, _ = self.store(incident_with_complete_history)
        segment = os.path.basename(tracking.Tracker(path, autoload=False,
                                                    point_store_autoload=False)
                                   ._segment_files()[-1][1])
        for call in ("open", "read"):
            with self.subTest(call):
                faults = FaultyOs((call, segment, None))
                results = []
                for rc12 in (True, False):
                    with contextlib.ExitStack() as stack:
                        if rc12: stack.enter_context(rc12_load())
                        results.append(failing_boot(path, faults))
                self.assertTrue(faults.raised)
                self.assertEqual([result["state"]["cause"] for result in results],
                                 ["point_store_behind_checkpoint"] * 2)

    def test_deficit_then_an_oversize_segment_fails_with_point_store_behind_checkpoint(self):
        path, _expected, _ = self.store(incident_with_complete_history)
        tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        size = os.path.getsize(tracker._segment_files()[-1][1])
        close(tracker)
        limit = mock.patch.object(tracking.journal, "SEGMENT_HARD_LIMIT_BYTES", size - 1)
        results = assert_load_fails_cleanly(self, path, "point_store_behind_checkpoint", "af",
                                            patches=(limit,))
        self.assertIn("more than", results[0]["state"]["message"])

def superseded_deficit(t):
    """A deficient main checkpoint next to a usable .tmp candidate with the same order.

    The main checkpoint claims more points on a line than the point store
    holds; the load rejects it (the deficit flag) and adopts the .tmp copy."""
    compaction_survey(t)
    shutil.copy(t.checkpoint_path, t.checkpoint_path + ".tmp")
    with open(t.checkpoint_path) as source: records = source.read().splitlines(True)
    for index, raw in enumerate(records):
        record = json.loads(raw)
        if record.get("record") == "line" and record["line"].get("point_count"):
            record["line"]["point_count"] += 5
            records[index] = json.dumps(record) + "\n"
            break
    with open(t.checkpoint_path, "w") as target: target.write("".join(records))


class SupersededDeficitTests(JournalSafetyFixture):
    """R-66: a deficit of a candidate the load did not use names no later failure."""

    def tail(self, path):
        names = sorted(name for name in os.listdir(os.path.dirname(path))
                       if name.endswith(".jsonl"))
        return os.path.join(os.path.dirname(path), names[-1])

    def test_superseded_deficit_then_a_read_error_fails_with_journal_unreadable(self):
        path, expected, _ = self.store(superseded_deficit)
        faults = FaultyOs(("open", os.path.basename(self.tail(path)), None))
        self.assert_cause(path, faults, "journal_unreadable")
        self.assertTrue(faults.raised)

    def test_superseded_deficit_then_an_oversize_segment_fails_with_journal_segment_oversize(self):
        path, expected, _ = self.store(superseded_deficit)
        limit = mock.patch.object(tracking.journal, "SEGMENT_HARD_LIMIT_BYTES",
                                  os.path.getsize(self.tail(path)) - 1)
        self.assert_cause(path, limit, "journal_segment_oversize")

    def assert_cause(self, path, patch, cause):
        """The first boot adopts .tmp (promotion g) and fails with cause, writing
        nothing after the failure; the rejected candidate's deficit names nothing."""
        result = failing_boot(path, patch)
        self.assertEqual(result["state"]["cause"], cause)
        self.assertEqual(result["trace"][result["detected"]:], [])
        self.assertIn(("rename", "g"), [(entry[0], recovery_prefix_class(path, entry))
                                        for entry in result["trace"]])

def unmarked_checkpoint(t):
    """compaction_survey without a history marker: its stale index is evidence (Review 6, 8)."""
    compaction_survey(t)
    os.remove(t.journal_history_path)


def index_evidence(t):
    """No checkpoint any more; only an index candidate still says one existed."""
    unmarked_checkpoint(t)
    os.rename(t.index_path, t.index_path + ".previous")
    os.remove(t.checkpoint_path)


def index_files(folder):
    return {name: data for name, data in file_snapshot(folder).items() if ".index.json" in name}


class IndexEvidenceTests(JournalSafetyFixture):
    def traced_load(self, path):
        tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, tracker)
        with mutation_trace(os.path.dirname(path)) as trace:
            tracker.initialize()
        return tracker, [entry for entry in trace.log
                         if any(".index.json" in name for name in entry[1:])]

    def test_unmarked_store_recovers_the_index_without_promoting_or_discarding(self):
        path, expected, _ = self.store(unmarked_checkpoint)
        index = path + ".index.json"
        with open(index) as source: value = json.load(source)
        os.rename(index, index + ".previous")
        with open(index + ".tmp", "w") as target: target.write("{torn")
        before = index_files(os.path.dirname(path))
        tracker, calls = self.traced_load(path)
        self.assertEqual(survey_of(tracker), expected)
        self.assertEqual(calls, [])
        self.assertEqual(tracker._index_on_flash, None)         # consumed by the load
        self.assertEqual(index_files(os.path.dirname(path)), before)
        probe = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, probe)
        probe._recover_index()
        self.assertEqual(probe._index_on_flash, value)          # selected in RAM

    def test_index_refresh_failure_does_not_fail_the_load(self):
        path, expected, _ = self.store(compaction_survey)
        tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        self.addCleanup(close, tracker)
        with FaultyOs(("open", ".index.json.tmp", None)) as faults:
            tracker.initialize()
        self.assertTrue(faults.raised)
        self.assertTrue(tracker.is_loaded())
        self.assertEqual(survey_of(tracker), expected)
        self.assertTrue([call for call in self.log.call_args_list
                         if call.args[0] == "WARN" and "index" in call.args[2]])
        assert_store_reloads(self, tracker, expected)

    def test_unmarked_store_does_not_refresh_the_index_at_load(self):
        path, expected, _ = self.store(unmarked_checkpoint)
        before = index_files(os.path.dirname(path))
        tracker, calls = self.traced_load(path)
        self.assertTrue(tracker._index_stale())             # the journal tail is newer
        self.assertEqual(survey_of(tracker), expected)
        self.assertEqual(calls, [])
        self.assertEqual(index_files(os.path.dirname(path)), before)
        # A marked store refreshes its stale index after a successful load, as before.
        marked, _, _ = self.store(compaction_survey, "marked")
        _tracker, calls = self.traced_load(marked)
        self.assertTrue(calls)

    def test_a_kept_index_candidate_is_outside_the_storage_byte_counter(self):
        # Review finding 9: rc12 promoted .previous to the index and counted it;
        # an unmarked store keeps it as evidence, outside the counter's components
        # (journal segments, the index, the point store), so the value differs.
        path, _expected, _ = self.store(unmarked_checkpoint)
        os.rename(path + ".index.json", path + ".index.json.previous")
        kept = os.path.getsize(path + ".index.json.previous")
        counters = []
        for rc12 in (True, False):
            copy = os.path.join(self.tmp.name, "counter-%d" % rc12)
            shutil.copytree(os.path.dirname(path), copy)
            with contextlib.ExitStack() as stack:
                if rc12: stack.enter_context(rc12_load())
                tracker = self.loaded(os.path.join(copy, "survey"))
            self.assertTrue(tracker.storage_bytes_valid())
            journal, index, points = tracker._measure_storage_bytes()
            self.assertEqual(tracker.storage_bytes(), sum(journal.values()) + index +
                             tracker.point_store.storage_bytes())
            counters.append((tracker.storage_bytes(), index))
            close(tracker)
        self.assertEqual(counters[0][1], kept)            # rc12: the promoted index
        self.assertEqual(counters[1][1], 0)               # head: no index file
        self.assertEqual(counters[0][0] - counters[1][0], kept)

    def test_unmarked_store_fallback_decision_is_unchanged_by_a_load(self):
        def journal_with_index_evidence(t):
            # The checkpoint is gone; only an index candidate still says it existed.
            unmarked_checkpoint(t)
            os.rename(t.index_path, t.index_path + ".previous")
            os.rename(t.checkpoint_path, t.path + ".kept")
        path, expected, _ = self.store(journal_with_index_evidence)

        def decision():
            probe = tracking.Tracker(path, autoload=False, point_store_autoload=False)
            try:
                probe.point_store.load(); probe._recover_index()
                return probe._journal_fallback_allowed(None, False)
            finally: close(probe)
        with mutation_trace(os.path.dirname(path)) as trace:
            first = decision()
        self.assertFalse(first)
        self.assertEqual(trace.log, [])
        assert_load_fails_cleanly(
            self, path, "checkpoint_unusable", "a", expected=expected,
            repair=lambda folder: os.rename(path + ".kept", path + ".checkpoint.json"))

def leftovers(t):
    """Quarantine names of earlier firmware next to a healthy store: left alone (#137)."""
    compaction_survey(t)
    for suffix in (".corrupt", ".oversize"):
        with open(t._segment_path(1, suffix), "w") as target: target.write('{"event": "x"\n')


def index_candidates(marked):
    def builder(t):
        compaction_survey(t)
        for suffix in (".tmp", ".previous"):
            shutil.copy(t.index_path, t.index_path + suffix)
        if not marked: os.remove(t.journal_history_path)
    return builder


def pending_restore(t):
    """A published restore whose installation never ran: the next boot completes it."""
    tail_project(t)
    other = tracking.Tracker(t.path + "-other")
    try:
        survey(other, "New", (2,), 1, 0)
        payload = other.backup()
    finally: close(other)

    def interrupted(self, record):
        raise RuntimeError("installation interrupted")
        yield
    with mock.patch.object(tracking.Tracker, "_restore_roll_forward_steps", interrupted):
        try: t.restore(payload)
        except RuntimeError: pass
    assert os.path.exists(t.restore_commit_path)
    for name in os.listdir(os.path.dirname(t.path)):
        if name.startswith("survey-other"):
            os.remove(os.path.join(os.path.dirname(t.path), name))


def receipts(t):
    from archive_reactivation_fixtures import seed
    metadata, _wanted = seed(t)
    asyncio.run(t.reactivate_archive_async(metadata["id"]))
    t.compact()
    t.add_asset("tree", "after receipts", "", FIX, link_to_active_line=False)


def rotated(t):
    """Many journal segments: rotation at a small segment size, a checkpoint in between."""
    with mock.patch.object(tracking.journal, "SEGMENT_MAX_BYTES", 700):
        survey(t, "Rotated", (5,), 3, 4)
        for index in range(6): t.create_project("Rotated %d" % index)
    assert len([name for name in os.listdir(os.path.dirname(t.path))
                if name.endswith(".jsonl")]) >= 3


def schema4_journal(skip=False):
    from tracking_fixtures import TrackingFixture
    events = TrackingFixture._legacy_events(4)
    if skip:
        # A vertex whose coordinate cannot be converted: one feature is left out.
        bad = json.loads(json.dumps(events[2])); bad["coordinate"] = [8.0, 95.0, 123.4]
        good = json.loads(json.dumps(events[2])); good["order"] = 4
        good["coordinate"] = [8.00002, 50.0, 123.4]
        events = events[:2] + [bad, good]
    return mock.Mock(files={"survey.segment-000001.jsonl": "".join(
        json.dumps(event) + "\n" for event in events)})


class Rc12EqualityTests(CooperativeLoadFixture):
    """Outside the six intended changes the load is the rc12 load (#138 AM-5).

    Same result (survey, checkpoint position, sequence, profiles), the same
    files afterwards and the same mutating calls in the same order. Stores
    without a history marker are compared without their index files and
    index calls: intended change 5 keeps their index candidates."""

    def corpus(self):
        return rc11_corpus() + (
            ("schema4 journal", schema4_journal()),
            ("legacy conversion skip", schema4_journal(skip=True)),
            ("leftovers", leftovers),
            ("marked index candidates", index_candidates(True)),
            ("unmarked index candidates", index_candidates(False)),
            ("pending restore", pending_restore), ("receipts", receipts),
            ("rotated", rotated), ("unmarked checkpoint", unmarked_checkpoint),
            ("unmarked index evidence", index_evidence),
            ("legacy two segments", legacy_two_segments)) + journal_tail_fixtures.CORPUS

    def outcome(self, rc12, folder, micropython=False):
        with contextlib.ExitStack() as stack:
            if rc12: stack.enter_context(rc12_load())
            trace = stack.enter_context(mutation_trace(folder))
            if micropython: stack.enter_context(micropython_runtime())
            result, files = load_outcome(folder)
        return result, files, [(entry[0],) + tuple(os.path.basename(path) for path in entry[1:])
                               for entry in trace.log]

    def compare(self, name, builder, micropython=False):
        path, _ = self.store(builder, "%s-%d" % (name.replace(" ", "-"), micropython))
        folder = os.path.dirname(path)
        unmarked = not os.path.exists(path + ".journal-history.json")
        results = []
        for index, rc12 in enumerate((True, False)):
            copy = os.path.join(self.tmp.name, "%s-%d-%d" % (name.replace(" ", "-"), index,
                                                             micropython))
            shutil.copytree(folder, copy)
            results.append(self.outcome(rc12, copy, micropython))
        self.assert_same(results[0], results[1], name, unmarked)
        return results

    def assert_same(self, rc12, head, label, unmarked=False):
        def files(outcome):
            return {name: data for name, data in outcome[1].items()
                    if not (unmarked and name.startswith("survey.index.json"))}

        def calls(outcome):
            return [entry for entry in outcome[2] if not (unmarked and any(
                name.startswith("survey.index.json") for name in entry[1:]))]
        self.assertEqual(rc12[0], head[0], label)
        self.assertEqual(files(rc12), files(head), label)
        self.assertEqual(calls(rc12), calls(head), label)
        if unmarked and "survey.journal-history.json" not in head[1]:
            # Still unmarked after the load: no index call at all (change 5).
            self.assertEqual([entry for entry in head[2] if any(
                name.startswith("survey.index.json") for name in entry[1:])], [], label)

    def test_the_oracle_is_the_rc12_code(self):
        # rc12 swallowed a failed replay listing and loaded an empty journal.
        path, _ = self.store(compaction_survey, "oracle")
        tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
        try:
            with rc12_load(), FaultyOs(("listdir", listed_by("_journal_segments"), None)):
                tracker.initialize()
            self.assertTrue(tracker.is_loaded())
        finally: close(tracker)

    def operation(self, rc12, folder, action):
        """(survey after, files, mutating calls) of action(tracker) on a loaded copy."""
        tracker = tracking.Tracker(os.path.join(folder, "survey"))
        try:
            tracker._sequence = 100
            with contextlib.ExitStack() as stack:
                if rc12: stack.enter_context(rc12_load())
                trace = stack.enter_context(mutation_trace(folder))
                try: action(tracker); result = ("done", json.dumps(survey_of(tracker),
                                                                    sort_keys=True))
                except Exception as error: result = ("failed", type(error).__name__, str(error))
        finally: close(tracker)
        return result, file_snapshot(folder), [
            (entry[0],) + tuple(os.path.basename(path) for path in entry[1:])
            for entry in trace.log]

    def test_compaction_restore_and_reactivation_match_rc12(self):
        from archive_reactivation_fixtures import seed
        other = tracking.Tracker(os.path.join(self.tmp.name, "payload"))
        try:
            survey(other, "New", (2,), 1, 0)
            payload = other.backup()
        finally: close(other)

        def seeded(t):
            seed(t)
        cases = (("compact", compaction_survey, lambda t: t.compact()),
                 ("compact rotated", rotated, lambda t: t.compact()),
                 ("compact receipts", receipts, lambda t: t.compact()),
                 ("restore", tail_project, lambda t: t.restore(json.loads(json.dumps(payload)))),
                 ("reactivate", seeded, lambda t: asyncio.run(
                     t.reactivate_archive_async(t.archives[0]["id"]))))
        for name, builder, action in cases:
            with self.subTest(name), mock.patch.object(tracking.time, "time",
                                                       return_value=1800000000), \
                    support.patch_module_global("tracking", "_now_seconds",
                                                return_value=1800000000):
                path, _ = self.store(builder, name.replace(" ", "-"))
                results = []
                for index, rc12 in enumerate((True, False)):
                    copy = os.path.join(self.tmp.name, "%s-op-%d" % (name.replace(" ", "-"),
                                                                     index))
                    shutil.copytree(os.path.dirname(path), copy)
                    results.append(self.operation(rc12, copy, action))
                self.assertEqual(results[0][0][0], "done", results[0][0])
                self.assertEqual(results[0], results[1], name)

    # Two runs compared with each other on one fixture: the clock is pinned for the
    # whole test (fixture included), else a second tick between the runs changes the
    # identifiers and time-stamped names the runs write (#138 R-69).
    @mock.patch("tracking.core.time.time", new=lambda: 1_800_000_000)
    def test_load_matches_rc12_over_the_fixture_stores(self):
        for name, builder in self.corpus():
            for micropython in (False, True):
                with self.subTest(store=name, micropython=micropython):
                    results = self.compare(name, builder, micropython)
                    if name in ("leftovers",):
                        self.assertIn("survey.segment-000001.jsonl.corrupt", results[1][1])
                    if name in self.QUARANTINED:
                        # rc12's quarantine runs in head too: rename, then the rewrite.
                        self.assertTrue([entry for entry in results[1][2] if entry[0] == "rename"
                                         and entry[2].endswith(".jsonl.corrupt")], name)
                    if name == "rc12 rotation behind unterminated row":
                        # Review finding 1: the replayed row's project and its asset.
                        inventory = json.loads(results[1][0][1])
                        self.assertEqual((len(inventory["projects"]),
                                          sum(len(p["points"]) for p in inventory["projects"])),
                                         (2, 1))

    QUARANTINED = ("torn tail", "malformed middle row", "not an object",
                   "malformed project with asset", "apply raises", "checkpoint inside segment",
                   "leftovers and torn tail", "rc12 append behind unterminated row")


if __name__ == "__main__":
    unittest.main()
