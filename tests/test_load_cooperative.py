# SPDX-License-Identifier: AGPL-3.0-only
"""#134 D1: the checkpoint read, its validation and the deficit replay are cooperative.

One step reads at most four rows and at most 4 KiB; a single row above 4 KiB
is a step of its own and is counted. The start-up runner yields to the event
loop after every step, so no load phase holds the loop for longer than one
step: on 2026-11-11 one synchronous validation held it for about 18 s and the
watchdog reset the device in a loop. The validation result is the rc11 one:
the synchronous wrappers drive the same steps, and the steps agree with the
rc11 code over the fixture stores.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import contextlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import fsutil
import pointstore
import tracking
from fakes import FIX
from restore_power_cut_fixtures import close, fix
from maintenance_fixtures import (LoopYieldProbe, compaction_survey, file_snapshot,
                                  micropython_binary, mutation_trace, survey_of)
from source_checks import repository_files
from rc11_load_reference import rc11_load
from load_equality_fixtures import (KIB4, ROWS, CooperativeLoadFixture, asset_store,
                                    deficit_store, load_outcome, micropython_runtime,
                                    rc10_store, rc11_corpus, undo_deficit_store)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def reactivated_store(t, assets=30):
    """A compacted store whose journal tail reactivates an archive of many assets."""
    active = t.create_project("Active")["id"]
    t.start_line("Active line", .2)
    for index in range(5): t.add_vertex(fix(index, 1))
    t.set_line_state("finish")
    archived = t.create_project("Archived")["id"]
    t.start_line("Retained path", .2)
    for index in range(10): t.add_vertex(fix(50 + index, 2))
    t.set_line_state("finish")
    for index in range(assets):
        t.add_asset("tree", "Reference tree %d" % index, "synthetic", fix(200 + index, 5),
                    link_to_active_line=False)
    metadata = t.archive_project(archived)
    t.select_project(active)
    t.compact()
    return metadata


def tagged(probe, name, owner, attribute):
    """Attribute the work of owner.attribute to phase name (a generator or a function)."""
    import inspect
    original = getattr(owner, attribute)

    def steps(*args, **kwargs):
        inner = original(*args, **kwargs)
        probe.enter(name)
        try:
            result = yield from inner
        finally:
            probe.leave(name)
        return result

    def call(*args, **kwargs):
        probe.enter(name)
        try:
            return original(*args, **kwargs)
        finally:
            probe.leave(name)
    return mock.patch.object(owner, attribute,
                             steps if inspect.isgeneratorfunction(original) else call)


def drive(steps):
    """Run steps outside any loop: (markers seen, return value)."""
    markers = []
    try:
        while True:
            markers.append(next(steps))
    except StopIteration as stop:
        return markers, stop.value


class CooperativeCheckpointTests(CooperativeLoadFixture):
    def test_failing_validation_yields_after_every_four_records_or_four_kib(self):
        path, _gone = self.store(deficit_store)
        probe = LoopYieldProbe()
        _tracker, error = self.boot(path, probe, tagged(probe, "checkpoint", tracking.Tracker,
                                                         "_load_checkpoint_steps"))
        self.assertRegex(str(error), "No usable survey checkpoint")
        gaps = probe.phase_gaps("checkpoint")
        # The deficit replay read every row of the point store, four at a time.
        self.assertGreaterEqual(sum(gap[0] for gap in gaps), 24)
        self.assert_bounded(gaps, "failing validation")

    def test_an_oversized_row_is_one_step_and_counted(self):
        from state import app
        def builder(t):
            t.create_project("Oversized")
            t.compact()
        path, _ = self.store(builder)
        checkpoint = path + ".checkpoint.json"
        with open(checkpoint) as source: rows = [json.loads(raw) for raw in source]
        for row in rows:
            if row["record"] == "project": row["project"]["notes"] = "n" * 5000
        with open(checkpoint, "w") as target:
            target.write("".join(json.dumps(row) + "\n" for row in rows))
        probe = LoopYieldProbe()
        before = fsutil.STEP_OVERSIZED[0]
        with mock.patch.dict(app.stats, {"tracking_load_oversized_rows": None}):
            tracker, error = self.boot(path, probe, tagged(probe, "checkpoint", tracking.Tracker,
                                                            "_load_checkpoint_steps"))
            counted = app.stats.get("tracking_load_oversized_rows")
        self.assertIsNone(error)
        self.assertEqual(tracker.projects[0]["notes"], "n" * 5000)
        big = [gap for gap in probe.phase_gaps("checkpoint") if gap[1] > KIB4]
        self.assertEqual([gap[0] for gap in big], [1])
        self.assertEqual(counted, before + 1)

    def notes_store(self, *notes):
        """A checkpoint whose projects carry the given notes, written as raw UTF-8."""
        def builder(t):
            for index in range(len(notes)): t.create_project("Notes %d" % index)
            t.compact()
        path, _ = self.store(builder)
        checkpoint = path + ".checkpoint.json"
        with open(checkpoint, encoding="utf-8") as source:
            rows = [json.loads(raw) for raw in source]
        projects = [row for row in rows if row["record"] == "project"]
        for row, text in zip(projects, notes): row["project"]["notes"] = text
        with open(checkpoint, "w", encoding="utf-8") as target:
            target.write("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
        return path

    def test_multibyte_rows_are_budgeted_in_utf8_bytes(self):
        # 1,500 accented characters: about 1,550 characters but 3,050 bytes a row.
        path = self.notes_store("\u00e9" * 1500, "\u00e9" * 1500)
        probe = LoopYieldProbe()
        tracker, error = self.boot(path, probe, tagged(probe, "checkpoint", tracking.Tracker,
                                                        "_load_checkpoint_steps"))
        self.assertIsNone(error)
        self.assertEqual(tracker.projects[1]["notes"], "\u00e9" * 1500)
        gaps = probe.phase_gaps("checkpoint")
        self.assertGreaterEqual(sum(gap[1] for gap in gaps), 6000)
        self.assert_bounded(gaps, "multibyte checkpoint rows")

    def test_a_multibyte_row_is_oversized_by_its_bytes(self):
        from state import app
        # 3,000 accented characters: 3,000 characters, 6,000 bytes.
        path = self.notes_store("\u00e9" * 3000)
        probe = LoopYieldProbe()
        before = fsutil.STEP_OVERSIZED[0]
        with mock.patch.dict(app.stats, {"tracking_load_oversized_rows": None}):
            tracker, error = self.boot(path, probe, tagged(probe, "checkpoint", tracking.Tracker,
                                                            "_load_checkpoint_steps"))
            counted = app.stats.get("tracking_load_oversized_rows")
        self.assertIsNone(error)
        self.assertEqual(counted, before + 1)
        big = [gap for gap in probe.phase_gaps("checkpoint") if gap[1] > KIB4]
        self.assertEqual([gap[0] for gap in big], [1])

    def test_checkpoint_read_yields_per_step(self):
        path, _ = self.store(asset_store)
        with open(path + ".checkpoint.json") as source: rows = len(source.readlines())
        probe = LoopYieldProbe()
        tracker, error = self.boot(path, probe, tagged(probe, "checkpoint", tracking.Tracker,
                                                        "_load_checkpoint_steps"))
        self.assertIsNone(error)
        self.assertEqual(len(tracker.projects[0]["points"]), 40)
        gaps = probe.phase_gaps("checkpoint")
        self.assert_bounded(gaps, "checkpoint read")
        # Every row read and every asset validated: at least one gap per four.
        self.assertGreaterEqual(len(gaps), (rows + 40) // ROWS)

    def test_sync_wrappers_match_the_steps(self):
        for name, builder in (("deficit", deficit_store), ("assets", asset_store),
                              ("undo", undo_deficit_store), ("rc10", rc10_store)):
            with self.subTest(store=name):
                path, _ = self.store(builder, name)
                checkpoint = path + ".checkpoint.json"
                outcomes = []
                for wrapped in (True, False):
                    tracker = tracking.Tracker(path, autoload=False, point_store_autoload=False)
                    self.addCleanup(close, tracker)
                    tracker.point_store.load()
                    if wrapped:
                        loaded = tracker._read_checkpoint(checkpoint, False)
                    else:
                        markers, loaded = drive(tracker._read_checkpoint_steps(checkpoint, False))
                        self.assertTrue(all(item is tracking.journal._STEP for item in markers))
                    try:
                        if wrapped: tracker._validate_checkpoint(*loaded)
                        else: drive(tracker._validate_checkpoint_steps(*loaded))
                        verdict = None
                    except ValueError as error:
                        verdict = (type(error).__name__, str(error))
                    store = tracker.point_store
                    deficits = dict((line, count + 1) for line, count in loaded[2].items())
                    counts = (store.checkpoint_counts_match(deficits, loaded[0]["order"])
                              if wrapped else
                              drive(store.checkpoint_counts_steps(deficits, loaded[0]["order"]))[1])
                    outcomes.append((json.dumps(loaded, sort_keys=True), verdict, counts,
                                     json.dumps(tracker.profiles, sort_keys=True)))
                self.assertEqual(outcomes[0], outcomes[1])


class CooperativeCallerTests(CooperativeLoadFixture):
    """Compaction verification, reactivation validation, the journal origin proof
    and the digests before them run in the same bounded steps."""

    def run_under(self, probe, coroutine, *patches):
        with contextlib.ExitStack() as stack:
            for patch in patches: stack.enter_context(patch)
            stack.enter_context(probe)
            return asyncio.run(coroutine())

    def test_compaction_verification_yields_per_step(self):
        path, _ = self.store(asset_store)
        tracker = tracking.Tracker(path)
        self.addCleanup(close, tracker)
        tracker.add_asset("tree", "after", "", FIX, link_to_active_line=False)
        probe = LoopYieldProbe()
        self.run_under(probe, tracker.compact_async,
                       tagged(probe, "verify", tracking.Tracker, "_load_checkpoint_steps"))
        gaps = probe.phase_gaps("verify")
        self.assertGreaterEqual(sum(gap[0] for gap in gaps), 41)
        self.assert_bounded(gaps, "compaction verification")

    def test_constructed_deficit_in_readonly_verification_yields_per_step(self):
        def builder(t):
            t.create_project("Undo")
            t.start_line("U", .2)
            for index in range(30): t.add_vertex(fix(index, 6))
            t.compact()
            t.undo_last(); t.undo_last()
        path, _ = self.store(builder)
        tracker = tracking.Tracker(path)
        self.addCleanup(close, tracker)
        probe = LoopYieldProbe()
        # The checkpoint of 30 points stays; the store holds 30 points and two
        # later removes: the verification explains the deficit by replay.
        self.run_under(probe, tracker.compact_async,
                       mock.patch.object(tracker, "_write_checkpoint"),
                       tagged(probe, "verify", tracking.Tracker, "_load_checkpoint_steps"),
                       tagged(probe, "deficit", pointstore.FlashPointStore,
                              "checkpoint_counts_steps"))
        self.assertGreaterEqual(sum(gap[0] for gap in probe.phase_gaps("deficit")), 32)
        self.assert_bounded(probe.phase_gaps("verify"), "readonly deficit replay")

    def test_reactivation_replay_validates_cooperatively(self):
        def builder(t):
            metadata = reactivated_store(t)
            asyncio.run(t.reactivate_archive_async(metadata["id"]))
        path, _ = self.store(builder)
        probe = LoopYieldProbe()
        tracker, error = self.boot(path, probe, tagged(probe, "replay", tracking.Tracker,
                                                        "_replay_segment_steps"))
        self.assertIsNone(error)
        self.assertEqual(len(tracker._project(tracker.active_project_id)["points"]), 30)
        gaps = probe.phase_gaps("replay")
        # The metadata digest and its 30 assets, read and validated.
        self.assertGreaterEqual(sum(gap[1] for gap in gaps), 12 * 1024)
        self.assertGreaterEqual(sum(gap[0] for gap in gaps), 60)
        self.assert_bounded(gaps, "reactivation replay")

    def test_staged_reactivation_metadata_validates_cooperatively(self):
        path, metadata = self.store(reactivated_store)
        tracker = tracking.Tracker(path)
        self.addCleanup(close, tracker)
        probe = LoopYieldProbe()
        self.run_under(probe, lambda: tracker.reactivate_archive_async(metadata["id"]),
                       tagged(probe, "metadata", tracking.reactivation,
                              "_validate_staged_metadata_steps"),
                       tagged(probe, "record", tracking.reactivation, "_record_steps"))
        self.assertEqual(len(tracker._project(tracker.active_project_id)["points"]), 30)
        # The staged validation reads and checks the metadata in steps; the
        # live adoption keeps rc11's synchronous check (#134 R-62, issue #94).
        self.assertGreaterEqual(sum(gap[0] for gap in probe.phase_gaps("metadata")), 60)
        self.assert_bounded(probe.phase_gaps("metadata"), "metadata validation")
        self.assertGreaterEqual(sum(gap[1] for gap in probe.phase_gaps("record")), 12 * 1024)
        self.assert_bounded(probe.phase_gaps("record"), "metadata digest")

    def test_asset_only_reactivation_starts_its_digest_in_a_new_gap(self):
        def builder(t):
            active = t.create_project("Active")["id"]
            archived = t.create_project("Reference trees")["id"]
            for index in range(32):
                t.add_asset("tree", "Asset %d" % index, "synthetic", fix(300 + index, 5),
                            link_to_active_line=False)
            metadata = t.archive_project(archived)
            t.select_project(active)
            t.compact()
            return metadata
        path, metadata = self.store(builder)
        tracker = tracking.Tracker(path)
        self.addCleanup(close, tracker)
        probe = LoopYieldProbe()
        self.run_under(probe, lambda: tracker.reactivate_archive_async(metadata["id"]),
                       tagged(probe, "metadata", tracking.reactivation,
                              "_validate_staged_metadata_steps"),
                       tagged(probe, "record", tracking.reactivation, "_record_steps"))
        self.assertEqual(len(tracker._project(tracker.active_project_id)["points"]), 32)
        self.assert_bounded(probe.phase_gaps("metadata"), "staged validation, complete gaps")
        self.assert_bounded(probe.phase_gaps("record"), "staged digest, complete gaps")

    def test_journal_origin_proof_yields_per_step(self):
        def builder(t):
            t.create_project("Unmarked")
            t.start_line("J", .2)
            for index in range(30): t.add_vertex(fix(index, 1))
            t.set_line_state("finish")
            os.remove(t.journal_history_path)
        path, _ = self.store(builder)
        probe = LoopYieldProbe()
        tracker, error = self.boot(path, probe, tagged(probe, "origin", tracking.Tracker,
                                                        "_journal_fallback_allowed_steps"))
        self.assertIsNone(error)
        self.assertEqual(len(tracker.projects[0]["lines"][0]["coordinates"]), 30)
        gaps = probe.phase_gaps("origin")
        self.assertGreaterEqual(sum(gap[0] for gap in gaps), 33)
        self.assert_bounded(gaps, "journal origin proof")

    def test_origin_proof_with_overlapping_orders_keeps_both_limits(self):
        import cfg

        def builder(t):
            t.create_project("Profiles")
            t.start_line("P", .2)
            # A new profile per vertex: a journal row and a point row share each order.
            for index in range(30):
                with mock.patch.dict(cfg.CONFIG, {"measurement_max_hdop": 2.0 + index / 100}):
                    t.add_vertex(fix(index, 1))
            t.set_line_state("finish")
            os.remove(t.journal_history_path)
        path, _ = self.store(builder)
        probe = LoopYieldProbe()
        tracker, error = self.boot(path, probe, tagged(probe, "origin", tracking.Tracker,
                                                        "_journal_origin_proven_steps"))
        self.assertIsNone(error)
        self.assertEqual(len(tracker.profiles), 30)
        gaps = probe.phase_gaps("origin")
        self.assertGreaterEqual(sum(gap[0] for gap in gaps), 60)
        self.assert_bounded(gaps, "origin proof, overlapping orders")

    def test_marked_history_fallback_hashes_per_step(self):
        def builder(t):
            t.create_project("Marked")
            for index in range(30):
                t.add_asset("tree", "Asset %d" % index, "synthetic", fix(index, 3),
                            link_to_active_line=False)
            # A cut after the history publication of a first compaction and
            # before its checkpoint: complete history, every segment digested.
            t._sync_journal(close=False)
            t._checkpoint_history()
        path, _ = self.store(builder)
        with open(path + ".journal-history.json") as source:
            self.assertTrue(json.load(source)["complete"])
        probe = LoopYieldProbe()
        tracker, error = self.boot(path, probe, tagged(probe, "fallback", tracking.Tracker,
                                                        "_journal_fallback_allowed_steps"))
        self.assertIsNone(error)
        self.assertEqual(len(tracker.projects[0]["points"]), 30)
        gaps = probe.phase_gaps("fallback")
        self.assertGreaterEqual(sum(gap[1] for gap in gaps), 12 * 1024)
        self.assert_bounded(gaps, "marked history digests")


def store_tables(store):
    """The tables adoption publishes, as plain values."""
    return {"offsets": dict((key, list(values)) for key, values in store.offsets.items()),
            "legacy_skipped": dict((key, list(values))
                                   for key, values in store.legacy_skipped.items()),
            "segment_lines": dict((key, sorted(values))
                                  for key, values in store.segment_lines.items()),
            "generation": store.generation, "segments": list(store.segments),
            "strings": list(store.strings), "codes": dict(store._string_codes),
            "max_order": store.max_order, "valid_bytes": store.valid_bytes,
            "segment_bytes": store.segment_bytes, "manifest_bytes": store.manifest_bytes,
            "writer": (store._writer_segment, store._writer_bytes),
            "flags": (store.writer_uncertain, store.end_unknown, store.bytes_uncertain)}


# Two runs compared with each other on one fixture: the clock is pinned for the
# whole test (fixture included), else a second tick between the runs changes the
# identifiers and time-stamped names the runs write (#138 R-69).
@mock.patch("tracking.core.time.time", new=lambda: 1_800_000_000)
class LiveAdoptionEqualityTests(CooperativeLoadFixture):
    """The live adoption of a reactivation is rc11's (#134 R-62): it extends the
    store, validates synchronously, advances the revision and adds the project
    in rc11's order, so every state a reader can see is one rc11 showed."""

    def reactivation(self, name="react"):
        def builder(t):
            active = t.create_project("Active")["id"]
            archived = t.create_project("Archived")["id"]
            for line in range(3):
                t.start_line("Archived %d" % line, .2)
                for index in range(20): t.add_vertex(fix(50 * line + index, 2))
                t.set_line_state("finish")
            t.add_asset("tree", "Reference tree", "synthetic", FIX, link_to_active_line=False)
            metadata = t.archive_project(archived)
            t.select_project(active)
            t.compact()
            return metadata
        return self.store(builder, name)

    def adopt(self, path, metadata, rc11, number, *patches):
        """Reactivate on a copy; (observed states, tables, survey, revision, flags, files)."""
        from rc11_load_reference import rc11_live_adoption
        copy = os.path.join(self.tmp.name, "adopt-%d" % number)
        shutil.copytree(os.path.dirname(path), copy)
        tracker = tracking.Tracker(os.path.join(copy, "survey"))
        self.addCleanup(close, tracker)
        seen = []

        def state():
            return (tracker.event_sequence, tuple(p["id"] for p in tracker.projects),
                    tuple(tracker.point_store.segments))

        async def sleep_ms(ms):
            if not seen or seen[-1] != state(): seen.append(state())
            await asyncio.sleep(0)
        error = None
        with contextlib.ExitStack() as stack:
            if rc11: stack.enter_context(rc11_live_adoption())
            for patch in patches: stack.enter_context(patch)
            stack.enter_context(mock.patch("uasyncio.sleep_ms", sleep_ms))
            try: asyncio.run(tracker.reactivate_archive_async(metadata["id"]))
            except Exception as raised: error = type(raised).__name__
        seen.append(state())
        return (seen, store_tables(tracker.point_store), survey_of(tracker), error,
                (tracker.is_loaded(), tracker.is_install_pending()), file_snapshot(copy))

    def test_live_adoption_shows_the_states_tables_and_files_of_rc11(self):
        path, metadata = self.reactivation()
        rc11, head = (self.adopt(path, metadata, rc11, number)
                      for number, rc11 in enumerate((True, False)))
        self.assertIsNone(head[3])
        self.assertEqual(rc11, head)

    def test_a_failed_live_validation_leaves_the_state_rc11_left(self):
        path, metadata = self.reactivation()
        validated = tracking.reactivation._validated_steps

        def failing(tracker, event, store):
            if not tracker._replaying:
                raise ValueError("injected metadata failure")
            return (yield from validated(tracker, event, store))
        results = [self.adopt(path, metadata, rc11, number,
                              mock.patch.object(tracking.reactivation, "_validated_steps",
                                                failing))
                   for number, rc11 in enumerate((True, False))]
        self.assertEqual(results[0][3], "ReactivationUnavailable")
        self.assertEqual(results[0][4], (False, True))
        self.assertEqual(results[0], results[1])


class Rc11EqualityTests(CooperativeLoadFixture):
    """The cooperative load selects, rejects and adopts what rc11 did (R1)."""

    def corpus(self):
        return rc11_corpus()

    def outcome(self, rc11, folder, micropython=False):
        """(result, files after the load, mutating calls by file name) of one load."""
        with contextlib.ExitStack() as stack:
            if rc11: stack.enter_context(rc11_load())
            trace = stack.enter_context(mutation_trace(folder))
            if micropython: stack.enter_context(micropython_runtime())
            result, files = self.load(folder)
        return result, files, [(entry[0],) + tuple(os.path.basename(path) for path in entry[1:])
                               for entry in trace.log]

    def load(self, folder):
        return load_outcome(folder)

    def test_cooperative_load_matches_rc11_over_the_fixture_stores(self):
        for name, builder in self.corpus():
            with self.subTest(store=name):
                path, _ = self.store(builder, name.replace(" ", "-"))
                folder = os.path.dirname(path)
                results = []
                for index, rc11 in enumerate((True, False)):
                    copy = os.path.join(self.tmp.name, "%s-%d" % (name.replace(" ", "-"), index))
                    shutil.copytree(folder, copy)
                    results.append(self.outcome(rc11, copy))
                self.assert_same(results[0], results[1], name)

    def assert_same(self, rc11, head, label):
        """Same result, inventory and candidate; same files; same mutating calls."""
        self.assertEqual(rc11[0], head[0], label)
        self.assertEqual(rc11[1], head[1], label)
        self.assertEqual(rc11[2], head[2], label)

    # Damaged bytes (#134 R-61): each turns one row (or the file's end) of a path.
    DAMAGE = {
        "nul": lambda row: row.rstrip(b"\n") + b"\x00\n",
        "nul then invalid utf-8": lambda row: row.rstrip(b"\n") + b"\x00\xff\n",
        "invalid utf-8": lambda row: row.replace(b'"', b'"\xff', 1),
        "lone continuation byte": lambda row: row.replace(b'"', b'"\x80', 1),
        "overlong sequence": lambda row: row.replace(b'"', b'"\xc0\xaf', 1),
        "byte order mark": lambda row: b"\xef\xbb\xbf" + row,
        "crlf": lambda row: row.rstrip(b"\n") + b"\r\n",
        "missing final newline": None,
        "row above 4 KiB": lambda row: (row.rstrip(b"\n")[:-1] + b',"' + b"p" * 5000 + b'"' +
                                        row.rstrip(b"\n")[-1:] + b"\n"),
    }

    @staticmethod
    def damage(path, index, kind):
        """Damage row index of path (negative: from the end) in the way kind names."""
        with open(path, "rb") as source: rows = source.read().splitlines(True)
        if kind == "missing final newline":
            rows[-1] = rows[-1].rstrip(b"\n")
        else:
            rows[index] = Rc11EqualityTests.DAMAGE[kind](rows[index])
        with open(path, "wb") as target: target.write(b"".join(rows))

    def damaged_paths(self):
        """(path name, builder, (file of the store, row index)) for each read path."""
        def with_previous(t):
            # A newer main checkpoint and a usable older one as .previous.
            compaction_survey(t)
            older = os.path.join(os.path.dirname(t.path), "older")
            shutil.copy(t.checkpoint_path, older)
            t.add_asset("tree", "after", "", FIX, link_to_active_line=False)
            t.compact()
            os.rename(older, t.checkpoint_path + ".previous")
            os.remove(t.journal_history_path)      # no fence: .previous stays eligible

        def unmarked(t):
            t.create_project("Unmarked")
            t.start_line("J", .2)
            for index in range(6): t.add_vertex(fix(index, 1))
            t.set_line_state("finish")
            t.add_asset("tree", "tail", "", FIX, link_to_active_line=False)
            os.remove(t.journal_history_path)

        def checkpoint(path): return path + ".checkpoint.json"

        def segment(path): return path + ".segment-%06d.jsonl" % 1

        def points(path):
            folder = os.path.dirname(path)
            return os.path.join(folder, sorted(name for name in os.listdir(folder)
                                               if name.endswith(".pjs"))[-1])
        return (("checkpoint header", with_previous, checkpoint, 0),
                ("checkpoint row", with_previous, checkpoint, 1),
                ("deficit replay row", undo_deficit_store, points, 2),
                ("origin journal stream", unmarked, segment, -1),
                ("origin point stream", unmarked, points, 2))

    def test_damaged_bytes_load_as_rc11_did(self):
        for path_name, builder, target, index in self.damaged_paths():
            for kind in self.DAMAGE:
                for micropython in (False, True):
                    label = "%s / %s / %s" % (path_name, kind,
                                             "MicroPython runtime" if micropython else "host")
                    if (path_name, kind, micropython) == ("deficit replay row", "crlf", False):
                        # CPython's text reader turns CRLF into LF for the oracle's
                        # scan and replay (and the host scan truncates the row);
                        # MicroPython never does: compared under its runtime only.
                        continue
                    with self.subTest(label):
                        name = ("%s-%s-%d" % (path_name, kind, micropython)).replace(" ", "-")
                        path, _ = self.store(builder, name)
                        self.damage(target(path), index, kind)
                        results = []
                        for number, rc11 in enumerate((True, False)):
                            copy = os.path.join(self.tmp.name, "%s-%d" % (name, number))
                            shutil.copytree(os.path.dirname(path), copy)
                            results.append(self.outcome(rc11, copy, micropython))
                        self.assert_same(results[0], results[1], label)

    def test_checkpoint_with_nul_and_invalid_bytes_selects_the_rc11_candidate(self):
        # The review case: valid JSON, then b"\x00\xff\n", in a main checkpoint
        # row next to a usable .previous; MicroPython's parser stops at the NUL.
        path_name, builder, target, index = self.damaged_paths()[1]
        path, _ = self.store(builder, "nul-ff")
        self.damage(target(path), index, "nul then invalid utf-8")
        results = []
        for number, rc11 in enumerate((True, False)):
            copy = os.path.join(self.tmp.name, "nul-ff-%d" % number)
            shutil.copytree(os.path.dirname(path), copy)
            results.append(self.outcome(rc11, copy, micropython=True))
        self.assertEqual(results[0][0][0], "loaded", results[0][0][1:3])
        self.assertIn(("rename", "survey.checkpoint.json.previous", "survey.checkpoint.json"),
                      results[0][2])                    # rc11 promotes .previous
        self.assert_same(results[0], results[1], path_name)

    def test_malformed_packed_measurement_fails_as_rc11_did(self):
        # A point row whose packed measurement is [-1, 0], after a valid prefix:
        # rc11 decoded every measurement and stopped the boot with IndexError.
        def malformed(row):
            value = json.loads(row); value[4] = [-1, 0]
            return (json.dumps(value) + "\n").encode()
        for path_name, builder, target, index in (self.damaged_paths()[2],
                                                  self.damaged_paths()[4]):
            with self.subTest(path_name):
                name = "measurement-" + path_name.replace(" ", "-")
                path, _ = self.store(builder, name)
                with open(target(path), "rb") as source: rows = source.read().splitlines(True)
                rows[index] = malformed(rows[index])
                with open(target(path), "wb") as destination: destination.write(b"".join(rows))
                results = []
                for number, rc11 in enumerate((True, False)):
                    copy = os.path.join(self.tmp.name, "%s-%d" % (name, number))
                    shutil.copytree(os.path.dirname(path), copy)
                    results.append(self.outcome(rc11, copy, micropython=True))
                if path_name == "deficit replay row":
                    self.assertEqual(results[0][0][:2], ("failed", "IndexError"))
                self.assert_same(results[0], results[1], path_name)

    def test_invalid_utf8_journal_tail_publishes_no_history_marker(self):
        path_name, builder, target, index = self.damaged_paths()[3]
        path, _ = self.store(builder, "tail")
        self.damage(target(path), index, "invalid utf-8")
        results = []
        for number, rc11 in enumerate((True, False)):
            copy = os.path.join(self.tmp.name, "tail-%d" % number)
            shutil.copytree(os.path.dirname(path), copy)
            results.append(self.outcome(rc11, copy, micropython=True))
        self.assertEqual(results[0][0][0], "failed")
        self.assertFalse([entry for entry in results[0][2]
                          if "journal-history" in entry[-1] and entry[0] != "rename"])
        self.assert_same(results[0], results[1], path_name)


NATIVE_PROBE = r'''
import json
CASES = ((b"nul", b'{"a": "x"}\x00\n'), (b"nul-ff", b'{"a": "x"}\x00\xff\n'),
         (b"nul-abc", b'{"a": "x"}\x00abc\n'), (b"trailing", b'{"a": "x"} x\n'),
         (b"ff", b'{"a": "\xff"}\n'), (b"continuation", b'{"a": "\x80"}\n'),
         (b"overlong", b'{"a": "\xc0\xaf"}\n'), (b"bom", b'\xef\xbb\xbf{"a": 1}\n'),
         (b"crlf", b'{"a": 1}\r\n'), (b"no newline", b'{"a": 1}'),
         (b"cut sequence", b'{"a": "\xc3'))
def outcome(function):
    try: return "ok %r" % (function(),)
    except Exception as error:
        return "%s%s" % (type(error).__name__, " (ValueError)" if isinstance(error, ValueError) else "")
for name, row in CASES:
    with open(PATH, "wb") as target: target.write(b'{}\n' + row + b'\n{}\n')
    def text():
        with open(PATH) as source: return [line for line in source][1]
    def binary():
        with open(PATH, "rb") as source: return [line.decode("utf-8") for line in source][1]
    def text_json():
        with open(PATH) as source: return json.loads([line for line in source][1])
    def binary_json():
        with open(PATH, "rb") as source:
            return json.loads([line.decode("utf-8") for line in source][1])
    def bytes_json():
        with open(PATH, "rb") as source: return json.loads([line for line in source][1])
    print("|".join((name.decode(), outcome(text), outcome(binary), outcome(text_json),
                    outcome(binary_json), outcome(bytes_json))))
'''


class NativeMicroPythonTests(unittest.TestCase):
    """The MicroPython 1.28 facts the binary row reader relies on (#134 R-61).

    Skipped only when the unix-port binary is absent."""

    def run_probe(self):
        import subprocess
        binary = micropython_binary()
        folder = tempfile.mkdtemp(prefix="esp-rtk-native-")
        self.addCleanup(shutil.rmtree, folder, True)
        script = os.path.join(folder, "probe.py")
        with open(script, "w") as target:
            target.write("PATH = %r\n" % os.path.join(folder, "row") + NATIVE_PROBE)
        output = subprocess.run([binary, script], capture_output=True, text=True,
                                timeout=60, check=True, cwd=folder).stdout
        return dict((line.split("|")[0], line.split("|")[1:])
                    for line in output.splitlines())

    def test_a_decoded_binary_row_is_the_row_the_text_reader_gave(self):
        for name, (text, binary, text_json, binary_json, _bytes) in self.run_probe().items():
            with self.subTest(name):
                self.assertEqual(binary, text)
                self.assertEqual(binary_json, text_json)

    def test_invalid_utf8_raises_a_value_error_in_both_readers(self):
        rows = self.run_probe()
        for name in ("ff", "continuation", "nul-ff", "cut sequence"):
            self.assertEqual(rows[name][:2], ["UnicodeError (ValueError)"] * 2, name)
        # Not strict beyond that: an overlong form and a BOM decode in both readers.
        self.assertTrue(rows["overlong"][0].startswith("ok"))
        self.assertTrue(rows["bom"][0].startswith("ok"))

    def test_the_parser_stops_at_nul_and_parses_bytes_unchecked(self):
        rows = self.run_probe()
        self.assertEqual(rows["nul-abc"][3], "ok {'a': 'x'}")         # text: stops at NUL
        self.assertTrue(rows["trailing"][3].startswith("ValueError"))
        # Bytes reach the parser without the UTF-8 check: the damaged row passes.
        self.assertEqual(rows["nul-ff"][4], "ok {'a': 'x'}")
        self.assertTrue(rows["nul-ff"][3].startswith("UnicodeError"))


class SourceCheckTests(unittest.TestCase):
    # Synchronous wrappers for tools and tests only (#134 D1).
    WRAPPERS = ("_load_checkpoint", "_read_checkpoint", "_validate_checkpoint",
                "checkpoint_counts_match", "_journal_origin_proven", "_journal_fallback_allowed",
                "_journal_digest", "apply_event")
    # The synchronous checkpoint write (B5 measures it, R7) and the live event
    # handler, whose work the replay and the adoption have done in steps.
    ALLOWED = {("tracking/journal.py", "_checkpoint_history"),
               ("tracking/model.py", "_on_project_reactivated")}

    def production_sources(self):
        for name in repository_files(REPO):
            if (name.endswith(".py") and not name.startswith(("tests/", "tools/")) and
                    os.path.isfile(os.path.join(REPO, name))):
                yield name

    def test_no_production_caller_uses_synchronous_checkpoint_wrappers(self):
        import ast
        found = set()
        for name in self.production_sources():
            with open(os.path.join(REPO, name), encoding="utf-8") as source:
                tree = ast.parse(source.read())
            for function in ast.walk(tree):
                if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for node in ast.walk(function):
                    if not isinstance(node, ast.Call):
                        continue
                    called = (node.func.attr if isinstance(node.func, ast.Attribute) else
                              node.func.id if isinstance(node.func, ast.Name) else None)
                    if (called in self.WRAPPERS and called != function.name and
                            (name, function.name) not in self.ALLOWED):
                        found.add((name, function.name, called, node.lineno))
        self.assertEqual(sorted(found), [])


if __name__ == "__main__":
    unittest.main()
