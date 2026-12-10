# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    PID,
    SAMPLE_SET_ID,
    _CostModel,
    _ReadSpy,
    _StoreCase,
    _failing_open,
    _real_open,
    compact,
    make_package,
    run,
    sample_package,
    set_doc
)
import asyncio
import contextlib
import hashlib
import json
import os
from unittest import mock
import stakeout

class TestFindTarget(_StoreCase):
    """find_target: one target by a line scan from targets_offset, the body
    checked once per set and boot, counted as a reader."""

    OUTPUT_KEYS = ("tid", "part_id", "seq", "name", "lat_e8", "lon_e8", "alt_import")

    def setUp(self):
        super().setUp()
        clock = mock.patch.object(stakeout, "now_seconds", return_value=845000000)
        clock.start()
        self.addCleanup(clock.stop)

    def find(self, tid, store=None, fingerprint=FP, project_id=PID, check=None):
        return run((store or self.store).find_target(project_id, fingerprint, tid, check))

    def stored(self, set_id=SAMPLE_SET_ID):
        """The stored set document, its trailer summary as "summary"."""
        return json.loads(self.read(self.path(set_id)))

    def expected(self, target, set_id=SAMPLE_SET_ID):
        result = {key: target[key] for key in self.OUTPUT_KEYS}
        result["set_id"] = set_id
        return result

    def spied(self, reads, fail=None):
        """builtins.open whose files record their reads (_ReadSpy)."""
        def spy_open(path, mode="r", *args, **kwargs):
            return _ReadSpy(_real_open(path, mode, *args, **kwargs), reads, fail)
        return mock.patch("builtins.open", spy_open)

    @contextlib.contextmanager
    def no_file_access(self):
        with mock.patch("builtins.open", side_effect=AssertionError("open")), \
                mock.patch.object(stakeout.os, "stat", side_effect=AssertionError("stat")), \
                mock.patch.object(stakeout.os, "ilistdir",
                                  side_effect=AssertionError("ilistdir")):
            yield

    def test_parse_tid(self):
        self.assertEqual(stakeout.parse_tid("so-3a4739b9/1/1"), ("so-3a4739b9", 1, 1))
        self.assertEqual(stakeout.parse_tid("so-3a4739b9/500/2000"),
                         ("so-3a4739b9", 500, 2000))
        for tid in ("so-3a4739b9/0/1", "so-3a4739b9/501/1", "so-3a4739b9/1/0",
                    "so-3a4739b9/1/1000001", "so-3A4739b9/1/1", "so-3a4739b9/01/1",
                    "so-3a4739b9/1/01", "so-3a4739b9/+1/1", "so-3a4739b9/1/ 1",
                    "so-3a4739b9/1", "so-3a4739b9/1/1/1", "so-3a4739b9//1", "x", "",
                    5, None, b"so-3a4739b9/1/1", ["so-3a4739b9/1/1"]):
            with self.subTest(tid=tid):
                self.assertIsNone(stakeout.parse_tid(tid))
        self.assertEqual(stakeout.SCAN_PIECE, 2048)

    def test_finds_first_middle_and_last_target(self):
        self.add()
        targets = self.stored()["targets"]
        tids = ("so-3a4739b9/1/1", "so-3a4739b9/2/1", targets[-1]["tid"])
        by_tid = {target["tid"]: target for target in targets}
        self.assertEqual(self.find("so-3a4739b9/2/1", store=self.fresh()), {
            "tid": "so-3a4739b9/2/1", "set_id": SAMPLE_SET_ID,
            "part_id": "so-3a4739b9/2", "seq": 1, "name": "Point 2",
            "lat_e8": 5100000027, "lon_e8": 999999943, "alt_import": 412300})
        # Each one first on a fresh store (the checking pass), then on one
        # store again and again (the scan from targets_offset).
        for tid in tids:
            with self.subTest(tid=tid, first=True):
                store = self.fresh()
                self.assertEqual(self.find(tid, store=store), self.expected(by_tid[tid]))
                self.assertEqual(store.readers(PID), 0)
        for _ in range(2):
            for tid in tids:
                with self.subTest(tid=tid, first=False):
                    self.assertEqual(self.find(tid), self.expected(by_tid[tid]))
        self.assertEqual(self.store.readers(PID), 0)

    def test_unknown_target_part_or_set(self):
        self.add()
        error = self.refused("target_not_found", self.find, "so-3a4739b9/1/9")
        self.assertEqual(error.status, "404 Not Found")
        self.assertEqual(self.store.readers(PID), 0)
        # A part beyond the summary's count is refused before any file is opened.
        self.sets()
        opened = []

        def counting_open(path, mode="r", *args, **kwargs):
            opened.append(path)
            return _real_open(path, mode, *args, **kwargs)

        with mock.patch("builtins.open", counting_open):
            self.refused("target_not_found", self.find, "so-3a4739b9/9/1")
            self.refused("target_not_found", self.find, "so-3a4739b9/6/1")
        self.assertEqual(opened, [])
        error = self.refused("set_not_found", self.find, "so-00000000/1/1")
        self.assertEqual(error.status, "404 Not Found")
        for tid in ("so-3a4739b9/0/1", "so-3a4739b9/1/1000001", "so-3A4739b9/1/1", "x", 5):
            with self.subTest(tid=tid):
                error = self.refused("invalid_request", self.find, tid)
                self.assertEqual(error.status, "400 Bad Request")

    def test_first_access_verifies_the_body_then_scans_from_the_offset(self):
        self.add(make_package(targets=64))
        set_id = self.store.sets(PID, FP)
        set_id = run(set_id)[0]["set_id"]
        doc = self.stored(set_id)
        summary = doc["summary"]
        body, offset = summary["body_bytes"], summary["targets_offset"]
        tid = doc["targets"][3]["tid"]
        store = self.fresh()
        self.sets(store)  # the listing reads the trailer, outside the spy
        reads = []
        for attempt in ("first", "after invalidate"):
            with self.subTest(attempt):
                del reads[:]
                with self.spied(reads):
                    self.assertEqual(self.find(tid, store=store),
                                     self.expected(doc["targets"][3], set_id))
                # From byte 0 to the body's end in a row, never a trailer byte.
                self.assertEqual(reads[0][0], 0)
                self.assertTrue(all(at + count <= body for at, _, count in reads), reads)
                self.assertEqual(sum(count for _, _, count in reads), body)
                self.assertEqual([at for at, _, _ in reads[1:]],
                                 [at + count for at, _, count in reads[:-1]])
                self.assertTrue(all(size <= stakeout.SCAN_PIECE for _, size, _ in reads))
                # Later lookups start at targets_offset.
                for _ in range(2):
                    del reads[:]
                    with self.spied(reads):
                        self.assertEqual(self.find(tid, store=store)["tid"], tid)
                    self.assertEqual(reads[0][0], offset)
                    self.assertTrue(all(at + count <= body for at, _, count in reads))
                    self.assertLess(sum(count for _, _, count in reads), body - offset)
                store.invalidate(PID)
                self.sets(store)
        self.assertEqual(store.readers(PID), 0)

    def test_digest_mismatch_marks_the_set_damaged(self):
        self.add()
        data = self.read(self.path())
        at = data.index(b'"lat_e8": 5100000027') + len(b'"lat_e8": 510000002')
        self.assertEqual(data[at:at + 1], b"7")
        self.write(self.path(), data[:at] + b"8" + data[at + 1:])
        store = self.fresh()
        self.assertEqual(self.states(store)[SAMPLE_SET_ID], "ok")
        self.log.reset_mock()
        error = self.refused("set_damaged", self.find, "so-3a4739b9/2/1", store=store)
        self.assertEqual((error.status, error.set_id), ("409 Conflict", SAMPLE_SET_ID))
        self.assertEqual(self.log.call_args[0][0], "ERROR")
        self.assertEqual(store.readers(PID), 0)
        self.assertEqual(self.states(store)[SAMPLE_SET_ID], "damaged")
        with self.no_file_access():
            self.assertIs(store.is_damaged(PID, SAMPLE_SET_ID), True)
            self.assertIs(store.is_damaged(PID, "so-00000000"), False)
            # Refused from the cached state, before the file.
            self.refused("set_damaged", self.find, "so-3a4739b9/1/1", store=store)

    def test_is_damaged_sees_a_cached_damage_marker(self):
        self.add()
        store = self.fresh()
        self.sets(store)
        with self.no_file_access():
            self.assertIs(store.is_damaged(PID, SAMPLE_SET_ID), False)
        data = self.read(self.path())
        self.write(self.path(), data[:-8] + b"x" * 8)
        self.assertIsNone(stakeout._read_trailer(self.path(), PID, SAMPLE_SET_ID))
        store.invalidate(PID)
        with self.no_file_access():
            # A cold cache knows nothing and does not list.
            self.assertIs(store.is_damaged(PID, SAMPLE_SET_ID), False)
        self.assertEqual(self.states(store), {SAMPLE_SET_ID: "damaged"})
        self.assertNotIn(store.set_path(PID, SAMPLE_SET_ID), store._damaged)
        with self.no_file_access():
            self.assertIs(store.is_damaged(PID, SAMPLE_SET_ID), True)
            self.assertIs(store.is_damaged(PID, "so-00000000"), False)
            self.assertIs(store.is_damaged("project-other", SAMPLE_SET_ID), False)

    def test_target_line_over_the_limit_is_damage(self):
        plan = run(stakeout.validate_import(sample_package(PID)))
        doc = set_doc(plan, project_created_at=FP, imported_at=845000000)
        # Twice the limit: the scan stops long before the line's end.
        doc["targets"][0]["props"] = {"note": "x" * (2 * stakeout.TARGET_LINE_MAX)}
        os.makedirs(os.path.dirname(self.path()))
        summary = run(stakeout._store_set_file(self.path(), doc))
        data = self.read(self.path())
        body = data[:-stakeout.TRAILER_BYTES]
        marker = b'\n"targets": [\n'
        self.assertEqual(summary["targets_offset"], body.index(marker) + len(marker))
        self.assertEqual(summary["body_sha256"], hashlib.sha256(body).hexdigest())
        self.assertEqual(summary["body_bytes"], len(body))
        lines = body[summary["targets_offset"]:].split(b"\n")
        self.assertGreater(len(lines[0]), 2 * stakeout.TARGET_LINE_MAX)
        for tid in ("so-3a4739b9/1/1", "so-3a4739b9/2/1"):
            with self.subTest(tid=tid):
                store = self.fresh()
                self.assertEqual(self.states(store)[SAMPLE_SET_ID], "ok")
                reads = []
                with self.spied(reads):
                    self.refused("set_damaged", self.find, tid, store=store)
                # Never more than a line limit and a piece buffered.
                self.assertLessEqual(max(at + count for at, _, count in reads),
                                     summary["targets_offset"] + stakeout.TARGET_LINE_MAX
                                     + stakeout.SCAN_PIECE)
                self.assertEqual(self.states(store)[SAMPLE_SET_ID], "damaged")
                self.assertEqual(store.readers(PID), 0)

    def test_a_target_line_of_wrong_types_is_damage(self):
        plan = run(stakeout.validate_import(sample_package(PID)))
        os.makedirs(os.path.dirname(self.path()))
        for key, value in (("lat_e8", "5100000027"), ("lat_e8", True),
                           ("lat_e8", 9000000001), ("lon_e8", 999999943.0),
                           ("lon_e8", -18000000001), ("name", 5), ("name", None),
                           ("alt_import", 412.3), ("alt_import", "412300")):
            with self.subTest(key=key, value=value):
                doc = set_doc(plan, project_created_at=FP, imported_at=845000000)
                doc["targets"][4][key] = value
                run(stakeout._store_set_file(self.path(), doc))
                store = self.fresh()
                self.refused("set_damaged", self.find, "so-3a4739b9/2/1", store=store)
                self.assertEqual(self.states(store)[SAMPLE_SET_ID], "damaged")
                os.remove(self.path())
        # The same line intact is found; another target never looks at it.
        doc = set_doc(plan, project_created_at=FP, imported_at=845000000)
        run(stakeout._store_set_file(self.path(), doc))
        self.assertEqual(self.find("so-3a4739b9/2/1", store=self.fresh())["name"], "Point 2")

    def test_prop_named_tid_does_not_fool_the_scan(self):
        pkg = sample_package(PID)
        pkg["targets"][0]["props"] = {"tid": "so-3a4739b9/1/2"}
        self.add(pkg)
        doc = self.stored()
        self.assertEqual(doc["targets"][0]["props"], {"tid": "so-3a4739b9/1/2"})
        store = self.fresh()
        for _ in range(2):  # the checking pass, then the scan
            found = self.find("so-3a4739b9/1/2", store=store)
            self.assertEqual(found, self.expected(doc["targets"][1]))
            self.assertEqual(found["name"], "Line A / P002")

    def test_scan_counts_as_reader(self):
        set_id = self.add(make_package(targets=64))["set_id"]
        tid = self.stored(set_id)["targets"][-1]["tid"]
        real_pause = stakeout._pause

        async def scenario(store, fail):
            entered, release = asyncio.Event(), asyncio.Event()

            async def held(meter):
                entered.set()
                await release.wait()
                await real_pause(meter)

            with mock.patch.object(stakeout, "_pause", held):
                task = asyncio.ensure_future(store.find_target(PID, FP, tid))
                await asyncio.wait_for(entered.wait(), 5)
                self.assertEqual(store.readers(PID), 1)
                with self.assertRaises(stakeout.StakeoutError) as caught:
                    await store.delete_set(PID, FP, set_id, 0)
                self.assertEqual(caught.exception.code, "storage_busy")
                failing["on"] = fail
                release.set()
                try:
                    return await task
                finally:
                    failing["on"] = False

        for fail in (True, False):
            with self.subTest(fail=fail):
                store = self.fresh()
                self.sets(store)
                failing = {"on": False}
                with self.spied([], failing):
                    if fail:
                        error = self.refused("stakeout_read_failed", run,
                                             scenario(store, True))
                        self.assertEqual(error.status, "507 Insufficient Storage")
                    else:
                        self.assertEqual(run(scenario(store, False))["tid"], tid)
                self.assertEqual(store.readers(PID), 0)
        self.delete(set_id, store=store)
        self.assertEqual(self.files(), [])

    def test_io_and_memory_errors(self):
        self.add()
        store = self.fresh()
        self.sets(store)
        with mock.patch("builtins.open", _failing_open(lambda path, mode: True,
                                                       OSError(5, "io"))):
            error = self.refused("stakeout_read_failed", self.find, "so-3a4739b9/1/1",
                                 store=store)
        self.assertEqual(error.status, "507 Insufficient Storage")
        self.assertNotIn(PID, store._cache)
        self.assertEqual(store.readers(PID), 0)
        self.sets(store)
        with mock.patch.object(stakeout.hashlib, "sha256", side_effect=MemoryError):
            error = self.refused("stakeout_busy", self.find, "so-3a4739b9/1/1", store=store)
        self.assertEqual(error.status, "503 Service Unavailable")
        self.assertEqual(store.readers(PID), 0)
        self.assertEqual(self.states(store)[SAMPLE_SET_ID], "ok")
        # A file gone meanwhile is no damage: the cache is listed again.
        os.remove(self.path())
        error = self.refused("set_not_found", self.find, "so-3a4739b9/1/1", store=store)
        self.assertEqual(error.status, "404 Not Found")
        self.assertNotIn(PID, store._cache)
        self.assertEqual(store.readers(PID), 0)

    def test_orphaned_and_damaged_sets_are_refused(self):
        self.add()
        error = self.refused("set_not_found", self.find, "so-3a4739b9/1/1",
                             fingerprint=FP + 1)
        self.assertEqual(error.status, "404 Not Found")
        # check_project runs after the lookup; what it raises propagates.
        opened = []

        def counting_open(path, mode="r", *args, **kwargs):
            opened.append(path)
            return _real_open(path, mode, *args, **kwargs)

        def gone(pid):
            raise RuntimeError("project check")

        self.sets()
        with mock.patch("builtins.open", counting_open):
            with self.assertRaises(RuntimeError):
                self.find("so-3a4739b9/1/1", check=gone)
            self.refused("project_not_found", self.find, "so-3a4739b9/1/1",
                         check=lambda pid: FP + 1)
        self.assertEqual(opened, [])
        self.assertEqual(self.store.readers(PID), 0)
        self.assertEqual(self.find("so-3a4739b9/1/1", check=lambda pid: FP)["tid"],
                         "so-3a4739b9/1/1")
        # A damaged and an incomplete set are refused from their entry.
        data = self.read(self.path())
        self.write(self.path(), data[:-8] + b"x" * 8)
        self.write(self.path("so-0000000e") + ".tmp", b'{"kind"')
        store = self.fresh()
        for set_id in (SAMPLE_SET_ID, "so-0000000e"):
            with self.subTest(set_id=set_id):
                error = self.refused("set_damaged", self.find, set_id + "/1/1",
                                     store=store)
                self.assertEqual((error.status, error.set_id), ("409 Conflict", set_id))

    def test_scan_of_a_large_set_is_paced(self):
        pkg = make_package(targets=496, lines=4, coords_per_line=500, offset=0)
        self.assertLessEqual(len(compact(pkg)), stakeout.MAX_IMPORT_BYTES)
        set_id = self.add(pkg)["set_id"]
        doc = self.stored(set_id)
        body = doc["summary"]["body_bytes"]
        last = doc["targets"][-1]
        real_pause = stakeout._pause
        pauses = [0]

        async def counted(meter):
            pauses[0] += 1
            await real_pause(meter)

        reads = []
        store = self.fresh()
        with self.spied(reads), mock.patch.object(stakeout, "_pause", counted):
            self.assertEqual(self.find(last["tid"], store=store),
                             self.expected(last, set_id))
        self.assertGreaterEqual(pauses[0], body // stakeout.SCAN_PIECE)
        limit = max(stakeout.SCAN_PIECE, stakeout.TARGET_LINE_MAX)
        self.assertTrue(all(size <= limit and 0 < size and count <= limit
                            for _, size, count in reads))
        # On the device cost model, cold (listing and checking pass) and warm.
        model = _CostModel()
        store = self.fresh()
        with model.installed():
            for label in ("cold", "warm"):
                with self.subTest(label):
                    model.begin()
                    self.assertEqual(self.find(last["tid"], store=store)["tid"], last["tid"])
                    worst, _ = model.end()
                    self.assertGreater(store.last_scan_block_ms, 0)
                    self.assertLess(store.last_scan_block_ms, 250)
                    self.assertLess(worst, 250)
                    self.assertGreater(store.last_scan_ms, store.last_scan_block_ms)
