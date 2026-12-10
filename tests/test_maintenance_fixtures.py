# SPDX-License-Identifier: AGPL-3.0-only
"""The shared store states and strict oracles of the #138 data-safety wave (§7).

The incident state reproduces the store of 2026-11-11: a point store behind
its only checkpoint. The reload oracle copies the files as they are on disk
and never syncs the tracker under test first; checkpoint candidates that
cannot be read count as problems, because such a candidate fails the load.
The loop-yield probe and the mutation trace measure what the load does
between two event-loop yields and which mutating calls it makes.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import errno
import json
import os
import tempfile
import unittest
import warnings
from unittest import mock

import pointstore
import tracking
from restore_power_cut_fixtures import SEGMENT_BYTES, close
from maintenance_fixtures import (FaultyOs, LoopYieldProbe, assert_store_reloads,
                                  checkpoint_candidate_problems, compaction_survey, copy_store,
                                  file_snapshot, incident_state, journal_audit, micropython_binary, mutation_trace,
                                  survey_of)

MANIFEST = "survey.points-v1.jsonl.segments.json"


class NativeRuntimeConfigurationTests(unittest.TestCase):
    def test_missing_runtime_fails(self):
        with mock.patch.dict(os.environ, {"ESP_RTK_MICROPYTHON": ""}), \
                self.assertRaisesRegex(AssertionError, "must name"):
            micropython_binary()

    def test_unusable_and_wrong_version_fail(self):
        with tempfile.TemporaryDirectory() as folder:
            binary = os.path.join(folder, "micropython")
            with open(binary, "w") as output:
                output.write("#!/bin/sh\nprintf 'micropython 1 27 0\\n'\n")
            with mock.patch.dict(os.environ, {"ESP_RTK_MICROPYTHON": binary}):
                with self.assertRaisesRegex(AssertionError, "executable file"):
                    micropython_binary()
                os.chmod(binary, 0o700)
                with self.assertRaisesRegex(AssertionError, "must be MicroPython 1.28.0"):
                    micropython_binary()

    def test_configured_real_runtime_accepts_the_version_triplet(self):
        self.assertEqual(micropython_binary(), os.path.abspath(os.environ["ESP_RTK_MICROPYTHON"]))


class MaintenanceFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-fixtures-")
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

    def test_incident_state_reproduces_the_unloadable_device_store(self):
        tracker = tracking.Tracker(self.path)
        before = incident_state(tracker)
        close(tracker)
        self.assertEqual(checkpoint_candidate_problems(self.path),
                         ["survey.checkpoint.json: Point store is behind checkpoint."])
        fresh = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        try:
            with self.assertRaisesRegex(ValueError, "No usable survey checkpoint"):
                fresh.initialize()
        finally: close(fresh)
        # The pre-incident image keeps the dropped segments and the manifest
        # naming them: a repair restores exactly those files.
        now = file_snapshot(self.tmp.name)
        dropped = sorted(set(before) - set(now))
        self.assertTrue(dropped)
        self.assertTrue(all(name.endswith(".pjs") for name in dropped), dropped)
        self.assertEqual(sorted(set(now) - set(before)), [])
        named = json.loads(before[MANIFEST])["segments"]
        self.assertEqual(len(named), len(json.loads(now[MANIFEST])["segments"]) + len(dropped))
        # Built under the 600-byte segment patch: every line spans several segments.
        self.assertTrue(all(len(before[name]) <= SEGMENT_BYTES + 400 for name in dropped))
        self.assertGreaterEqual(len(dropped), 2)

    def test_reload_copies_without_syncing_the_subject(self):
        tracker = tracking.Tracker(self.path)
        self.addCleanup(close, tracker)
        tracker.create_project("Synced")
        # An acknowledged event whose journal row is still in the writer buffer.
        with mock.patch.object(tracking.Tracker, "_sync_journal"):
            tracker.create_project("Buffered only")
        segment = tracker._journal_writer_path
        on_disk = os.path.getsize(segment)
        copy = copy_store(self, tracker)
        self.assertEqual(os.path.getsize(segment), on_disk)
        self.assertEqual(os.path.getsize(os.path.join(copy, os.path.basename(segment))), on_disk)
        self.assertTrue(tracker._journal_pending)
        # The reload sees what flash holds, so the buffered project is missing.
        with self.assertRaises(AssertionError):
            assert_store_reloads(self, tracker, survey_of(tracker))
        self.assertEqual(os.path.getsize(segment), on_disk)

    def test_candidate_problems_require_a_readable_candidate(self):
        tracker = tracking.Tracker(self.path)
        tracker.create_project("Checkpointed")
        tracker.compact()
        close(tracker)
        self.assertEqual(checkpoint_candidate_problems(self.path), [])
        checkpoint = tracker.checkpoint_path
        real_open = open

        def failing_open(path, mode="r", *args, **kwargs):
            if path == checkpoint:
                raise OSError(errno.EIO, "io", path)
            return real_open(path, mode, *args, **kwargs)
        with support.patch_module_global("tracking", "open", failing_open, create=True):
            problems = checkpoint_candidate_problems(self.path)
            # The load fails on such a candidate instead of skipping it.
            fresh = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
            try:
                with self.assertRaisesRegex(ValueError, "Cannot read survey checkpoint"):
                    fresh.initialize()
            finally: close(fresh)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("survey.checkpoint.json: unreadable"), problems)
        os.remove(checkpoint)
        self.assertEqual(checkpoint_candidate_problems(self.path), ["no checkpoint candidate"])
        self.assertEqual(checkpoint_candidate_problems(self.path, require_candidate=False), [])

    def test_loop_yield_probe_counts_records_bytes_and_gaps(self):
        blob = os.path.join(self.tmp.name, "blob")
        with open(blob, "wb") as target: target.write(b"x" * 5000)

        async def work():
            import uasyncio
            for raw in ('{"a":1}', '{"b":22}', '{"c":333}'):
                tracking.journal.ujson.loads(raw)
            await uasyncio.sleep_ms(1)
            pointstore.ujson.loads("[1]")
            with tracking.journal.open(blob, "rb") as source:
                source.read(4096)
            await uasyncio.sleep_ms(1)
        probe = LoopYieldProbe()
        with probe:
            asyncio.run(work())
        self.assertEqual([gap[:2] for gap in probe.gaps], [[3, 24], [1, 4099]])
        self.assertAlmostEqual(probe.gaps[0][2], 3 * probe.RECORD_MS)
        self.assertAlmostEqual(probe.gaps[1][2], probe.RECORD_MS + 4 * probe.KIB_MS)
        self.assertEqual((probe.sleeps, probe.max_records, probe.max_bytes), (2, 3, 4099))
        self.assertAlmostEqual(probe.now, probe.work_ms + 2)

    def test_mutation_trace_orders_every_write_kind(self):
        first = os.path.join(self.tmp.name, "first")
        second = os.path.join(self.tmp.name, "second")
        folder = os.path.join(self.tmp.name, "folder")
        with mutation_trace(self.tmp.name) as trace:
            with tracking.journal.open(first, "w") as target:
                target.write("x"); target.flush()
            with pointstore.open(first, "a"):
                pass
            with tracking.journal.open(first, "r") as source:
                source.read()
            tracking.journal.os.rename(first, second)
            pointstore.os.mkdir(folder)
            tracking.journal.os.remove(second)
        self.assertEqual(trace.log, [
            ("open_w", first), ("write", first), ("flush", first), ("close", first),
            ("open_a", first), ("close", first), ("rename", first, second),
            ("mkdir", folder), ("remove", second)])

    def test_faulty_os_raises_only_on_the_chosen_calls(self):
        folder = os.path.join(self.tmp.name, "store"); os.mkdir(folder)
        other = os.path.join(self.tmp.name, "other"); os.mkdir(other)
        paths = {}
        for name in ("a.jsonl", "b.jsonl", "c.jsonl", "d.jsonl"):
            paths[name] = os.path.join(folder, name)
            with open(paths[name], "w") as target: target.write("row 1\nrow 2\n")
        journal_os = tracking.journal.os

        def raises(function, *args):
            with self.assertRaises(OSError) as raised: function(*args)
            self.assertEqual(raised.exception.args[0], errno.EIO)
        with mutation_trace(self.tmp.name) as trace, \
                FaultyOs(("listdir", folder, None), ("stat", "b.jsonl", 1),
                         ("open", "c.jsonl", None), ("read", "d.jsonl", None)) as faults:
            fs, fopen = tracking.journal.os, tracking.journal.open
            raises(fs.listdir, folder)
            self.assertEqual(fs.listdir(other), [])
            raises(fs.stat, paths["b.jsonl"])
            self.assertEqual(fs.stat(paths["b.jsonl"])[6], 12)       # once only
            self.assertEqual(fs.stat(paths["a.jsonl"])[6], 12)
            raises(fopen, paths["c.jsonl"], "r")
            raises(fopen, paths["c.jsonl"], "rb")
            for mode in ("r", "rb"):
                with fopen(paths["d.jsonl"], mode) as source:
                    raises(source.readline)
                    raises(source.read)
                    raises(lambda: [row for row in source])
            with fopen(paths["a.jsonl"], "r") as source:
                self.assertEqual([row for row in source], ["row 1\n", "row 2\n"])
            with fopen(paths["d.jsonl"], "a") as target:
                target.write("row 3\n")                   # writing is not a read
            # Other modules keep their bindings; tracking's are the injector's.
            self.assertEqual(sorted(pointstore.os.listdir(folder)), sorted(paths))
            self.assertIs(tracking.restore.os, fs)
        self.assertIs(tracking.journal.os, journal_os)
        self.assertEqual(faults.raised, [
            ("listdir", folder), ("stat", paths["b.jsonl"]), ("open", paths["c.jsonl"]),
            ("open", paths["c.jsonl"])] + [("read", paths["d.jsonl"])] * 6)
        # The mutation trace below the injector still sees every write.
        self.assertEqual(trace.log, [("open_a", paths["d.jsonl"]), ("write", paths["d.jsonl"]),
                                     ("close", paths["d.jsonl"])])
        self.assertEqual(sorted(os.listdir(folder)), sorted(paths))

    def test_journal_audit_reports_rc12_replay_outcomes_with_the_native_parser(self):
        import maintenance_fixtures
        if not os.path.exists(maintenance_fixtures.MICROPYTHON):
            self.skipTest("MicroPython 1.28 unix port not built: %s" % maintenance_fixtures.MICROPYTHON)

        def store(name, damage=None, compact=True):
            folder = os.path.join(self.tmp.name, name); os.mkdir(folder)
            tracker = tracking.Tracker(os.path.join(folder, "tracking"))
            try:
                if compact: compaction_survey(tracker)
                else: tracker.create_project("Fresh")
                tracker._sync_journal(close=True)
                segment = tracker._segment_path()
            finally: close(tracker)
            if damage: damage(segment)
            return folder

        def append(data):
            def damage(segment):
                with open(segment, "ab") as target: target.write(data)
            return damage
        healthy = store("healthy")
        before = file_snapshot(healthy)
        report = journal_audit(healthy)
        self.assertEqual(file_snapshot(healthy), before)         # read-only
        self.assertTrue(report["native"])
        self.assertEqual((report["load"], report["healthy"]),
                         ({"state": "ready", "cause": None}, True))
        totals = report["totals"]
        self.assertGreater(totals["replay"], 0)
        self.assertEqual(sum(count for key, count in totals.items() if key != "replay"), 0)
        self.assertEqual(report["load_effects"]["journal"], 0)
        self.assertFalse([word for word in ("Old", "Second", "Gone", "synthetic")
                          if word in json.dumps(report)])
        # A fresh store without an index gains one at load: permitted, still healthy.
        fresh = journal_audit(store("fresh", compact=False))
        self.assertTrue(fresh["healthy"])
        self.assertGreater(fresh["load_effects"]["permitted"], 0)
        # rc12 replays a valid row without its newline; a torn row is quarantined.
        valid = journal_audit(store("valid", append(
            b'{"event": "project_renamed", "project_id": "x", "name": "n", "order": 99, '
            b'"schema_version": 5}')))
        self.assertEqual((valid["totals"]["unterminated_parseable"], valid["healthy"]), (1, True))
        torn = journal_audit(store("torn", append(b'{"event": "proj')))
        self.assertEqual((torn["totals"]["unterminated_unparseable"],
                          torn["totals"]["quarantine"], torn["healthy"]), (1, 1, False))
        self.assertEqual(torn["load_effects"]["journal"], 2)   # renamed and rewritten
        # The device parser stops at NUL: an event followed by NUL is replayed.
        nul = journal_audit(store("nul", append(
            b'{"event": "project_renamed", "project_id": "x", "name": "n", "order": 99, '
            b'"schema_version": 5}\x00\n')))
        self.assertEqual((nul["totals"]["replay"] - totals["replay"], nul["healthy"]), (1, True))
        unknown = journal_audit(store("unknown", append(b'{"order": 99}\n')))
        self.assertEqual((unknown["totals"]["skip_unknown_schema"], unknown["healthy"]), (1, True))
        private = journal_audit(store("private", append(
            b'{"schema_version": 3, "event": "project_created", "order": 99}\n')))
        self.assertEqual((private["load"]["cause"], private["totals"]["unsupported"],
                          private["healthy"]), ("journal_unsupported_format", 1, False))
        undecodable = journal_audit(store("undecodable", append(b'{"name": "\xff"}\n')))
        self.assertEqual((undecodable["totals"]["undecodable"], undecodable["healthy"]),
                         (1, False))

        def leftovers(segment):
            for suffix in (".corrupt", ".oversize"):
                with open(segment + suffix, "w") as target: target.write("earlier")
        left = journal_audit(store("leftovers", leftovers))
        self.assertEqual((left["leftovers"], left["healthy"]), ({"corrupt": 1, "oversize": 1}, True))
        with mock.patch.object(tracking.journal, "SEGMENT_HARD_LIMIT_BYTES", 100):
            big = journal_audit(healthy)
        self.assertEqual((big["oversize_segments"], big["load"]["cause"], big["healthy"]),
                         (1, "journal_segment_oversize", False))
        missing = journal_audit(healthy, binary=os.path.join(self.tmp.name, "absent"))
        self.assertEqual((missing["native"], missing["totals"], missing["healthy"]),
                         (False, None, False))


    def audit_store(self, name, compact=True):
        folder = os.path.join(self.tmp.name, name); os.mkdir(folder)
        tracker = tracking.Tracker(os.path.join(folder, "tracking"))
        try:
            if compact: compaction_survey(tracker)
            tracker._sync_journal(close=True)
        finally: close(tracker)
        return folder

    def test_journal_audit_never_writes_its_input(self):
        import hashlib
        folder = self.audit_store("input")

        def digest():
            return hashlib.sha256(json.dumps(sorted(
                (name, data.hex()) for name, data in file_snapshot(folder).items())).encode()
            ).hexdigest()
        before = digest()
        for name in ("", ".", "..", "../tracking", "a/tracking", "/tracking",
                     os.path.join(folder, "tracking"), "tracking/..", "trac\\king"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    journal_audit(folder, name)
                self.assertEqual(digest(), before)
        with mutation_trace(self.tmp.name) as trace:
            report = journal_audit(folder)
        self.assertEqual(report["load"]["state"], "ready")
        self.assertEqual([entry for entry in trace.log
                          if any(str(item).startswith(folder + os.sep) for item in entry[1:])], [])
        self.assertEqual(digest(), before)

    def test_journal_audit_fails_on_what_the_firmware_would_quarantine_or_fail(self):
        import maintenance_fixtures
        if not os.path.exists(maintenance_fixtures.MICROPYTHON):
            self.skipTest("MicroPython 1.28 unix port not built: %s" % maintenance_fixtures.MICROPYTHON)
        # (a) A schema-4 project whose lines cannot be converted: rc12 quarantines.
        legacy = os.path.join(self.tmp.name, "legacy"); os.mkdir(legacy)
        events = [{"event": "project_created", "order": 1, "schema_version": 4,
                   "project": {"id": "p", "name": "Legacy", "description": "", "created_at": 1,
                               "lines": 5, "points": []}},
                  {"event": "project_renamed", "order": 2, "schema_version": 4,
                   "project_id": "p", "name": "Renamed"}]
        # A synthetic store name: device file names are harvested by the export gate.
        with open(os.path.join(legacy, "synthetic.segment-000001.jsonl"), "w") as target:
            target.write("".join(json.dumps(event) + "\n" for event in events))
        report = journal_audit(legacy, name="synthetic")
        self.assertIn("quarantine", report["reasons"])
        self.assertIn("journal_mutation", report["reasons"])
        self.assertFalse(report["healthy"])
        # (b) A checkpoint offset inside a row: rc12 seeks there and quarantines.
        inside = os.path.join(self.tmp.name, "inside"); os.mkdir(inside)
        tracker = tracking.Tracker(os.path.join(inside, "tracking"))
        try:
            tracker.create_project("Before"); tracker._sync_journal(close=False)
            tracker._write_checkpoint(); tracker._sync_journal(close=True)
            segment, offset = tracker._checkpoint_segment, tracker._checkpoint_offset
        finally: close(tracker)
        journal = os.path.join(inside, "tracking.segment-%06d.jsonl" % segment)
        with open(journal, "a") as target:
            target.write(json.dumps({"event": "project_renamed", "order": 99,
                                     "schema_version": 5, "project_id": "x",
                                     "name": "n"}) + "\n")
        checkpoint = os.path.join(inside, "tracking.checkpoint.json")
        with open(checkpoint) as source: records = source.read().splitlines(True)
        header = json.loads(records[0]); header["offset"] = offset + 10
        records[0] = json.dumps(header) + "\n"
        with open(checkpoint, "w") as target: target.write("".join(records))
        report = journal_audit(inside)
        self.assertIn("quarantine", report["reasons"])
        self.assertFalse(report["healthy"])
        # (c) An EIO during the copy's replay: the observed load decides.
        healthy = self.audit_store("eio")
        segment = sorted(name for name in os.listdir(healthy) if name.endswith(".jsonl"))[-1]
        with FaultyOs(("read", segment, None)):
            report = journal_audit(healthy)
        self.assertEqual(report["load"]["cause"], "journal_unreadable")
        self.assertIn("load_failed", report["reasons"])
        self.assertFalse(report["healthy"])


class NativeFenceFixtureTests(unittest.TestCase):
    """The locked-heap fault wrapper and the bounded fake RTC of the native driver (#138 2a-1)."""

    @classmethod
    def setUpClass(cls):
        from maintenance_fixtures import native_store
        cls.result = native_store("fence_selftest")

    def test_faulty_wrapper_locks_once_and_raises_the_preallocated_error(self):
        faulty = self.result["faulty"]
        for call in ("write", "flush", "close"):
            with self.subTest(call=call):
                run = faulty[call]
                # The chosen call raised the very preallocated object with the heap locked:
                # an allocation inside the handler would have raised MemoryError.
                self.assertEqual(run["first"], {"identical": True, "locked": True,
                                                "alloc_while_locked": "MemoryError",
                                                "real_calls": 0})
                # One unlock restores the heap; a second unlock call does nothing.
                self.assertEqual(run["unlocks"], [1, 0])
                self.assertTrue(run["alloc_after_unlock"])
                # A later call on the fired handle raises again without locking and is counted.
                self.assertEqual(run["second"], {"identical": True, "locked": False,
                                                 "after_fire": 1})
                # The other calls pass through to the real handle until it fires.
                self.assertEqual(run["passthrough"], run["expected_passthrough"])

    def test_fake_rtc_refuses_buffers_above_2048_before_copying(self):
        rtc = self.result["rtc"]
        self.assertEqual(rtc["accepted_2048"], [2048, True])
        # A 2 049-byte buffer is refused and the memory keeps the previous content.
        self.assertEqual(rtc["refused_2049"], ["ValueError", True])
        # The write copies byte by byte: no allocation under a locked heap.
        self.assertEqual(rtc["locked_write"], "ok")
        self.assertEqual(rtc["read_after_locked_write"], "FSTRIP0000000000")
        # The simulated reset is one preallocated BaseException, counted.
        self.assertEqual(rtc["reset"], {"identical": True, "count": 2, "base_only": True})
        # The counting RAM device counts programs and erases, and after the trip
        # it counts and discards them (the image stays the trip image). A whole-block
        # write without offset is an erase and a program.
        self.assertEqual(rtc["device"], {"counted": True, "after_trip_counted": [1, 2],
                                         "image_unchanged_after_trip": True})


if __name__ == "__main__":
    unittest.main()
