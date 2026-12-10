# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    FakeClock,
    P128,
    P256,
    PID,
    SAMPLE_SET_ID,
    _MemoryLowFile,
    _StoreCase,
    _failing_open,
    _head,
    _real_open,
    _real_rename,
    canonical_set_id,
    compact,
    make_package,
    run,
    sample_package,
    wide_package
)
import asyncio
import builtins
import copy
import json
import os
import shutil
from unittest import mock
import stakeout

class TestTargetStore(_StoreCase):
    # --- writing ---------------------------------------------------------

    def test_a_project_fingerprint_the_trailer_cannot_hold_is_refused_up_front(self):
        # A restored survey may carry any created_at; the trailer holds an
        # unsigned 32-bit integer or null.
        for fingerprint in (1.5, -1, 2 ** 32, "x", True):
            with self.subTest(fingerprint=fingerprint), self.immutable_patches():
                error = self.refused_import("unsupported_project_fingerprint",
                                           check=lambda pid: fingerprint)
                self.assertEqual(error.status, "409 Conflict")
                self.assertFalse(os.path.exists(self.root))
                self.assertIs(self.store.busy, False)
        for fingerprint in (845000000, None, 0, 2 ** 32 - 1):
            with self.subTest(fingerprint=fingerprint):
                store = self.fresh()
                self.add(store=store, check=lambda pid: fingerprint)
                self.assertEqual([s["state"] for s in self.sets(self.fresh(), fingerprint)],
                                 ["ok"])
                shutil.rmtree(self.root)

    def test_import_writes_one_file_and_a_new_store_reads_it(self):
        answer = self.add()
        self.assertEqual(answer["set_id"], SAMPLE_SET_ID)
        self.assertEqual(answer["project_id"], PID)
        self.assertEqual((answer["targets"], answer["parts"], answer["coords"]), (12, 5, 9))
        self.assertEqual(answer["skipped_total"], 1)
        self.assertEqual(answer["skipped"], sample_package()["source"]["skipped"])
        self.assertEqual(self.files(), [self.name()])
        self.assertEqual(answer["bytes"], os.path.getsize(self.path()))
        self.assertEqual(set(answer["timing_ms"]), set(stakeout.TIMING_KEYS))
        for key, value in answer["timing_ms"].items():
            self.assertIs(type(value), int, key)
            self.assertGreaterEqual(value, 0, key)
        self.assertEqual(answer["timing_ms"]["size"], 0)

        store = self.fresh()
        listed = self.sets(store)
        self.assertEqual(listed, self.sets())
        data = self.download(store=store)
        self.assertEqual(data, self.read(self.path()))
        doc = json.loads(data)
        self.assertEqual(listed, [{
            "set_id": SAMPLE_SET_ID, "state": "ok", "imported_at": doc["imported_at"],
            "source": {"filename": "stakeout_sample.geojson", "bytes": 851,
                       "features": 5, "skipped_total": 1},
            "parts": 5, "targets": 12, "coords": 9,
            "reference_frame": None, "reference_frame_epoch": None}])
        self.assertIs(type(doc["imported_at"]), int)
        self.assertEqual(doc["targets"][4]["lat_e8"], 5100000027)
        self.assertIs(type(doc["targets"][4]["lat_e8"]), int)
        self.assertEqual(doc["project_created_at"], FP)
        self.assertEqual(doc["summary"], stakeout._read_trailer(self.path(), PID,
                                                                SAMPLE_SET_ID))
        self.assertEqual(doc["summary"]["body_bytes"] + stakeout.TRAILER_BYTES,
                         answer["bytes"])
        self.assertEqual(store.orphaned(PID, FP), 0)
        self.assertEqual(store.confirmed_count(PID, SAMPLE_SET_ID), 0)

    def test_overview_entries_are_copies(self):
        self.add()
        listed = self.sets()
        listed[0]["state"] = "changed"
        listed[0]["extra"] = 1
        self.assertEqual(self.sets(), self.sets(self.fresh()))

    def test_reimport_is_already_imported_and_leaves_the_file_unchanged(self):
        self.add()
        data, mtime = self.read(self.path()), os.stat(self.path()).st_mtime_ns
        for store in (self.store, self.fresh()):
            error = self.refused_import("already_imported", store=store)
            self.assertEqual(error.status, "409 Conflict")
            self.assertEqual(error.set_id, SAMPLE_SET_ID)
        self.assertEqual(self.read(self.path()), data)
        self.assertEqual(os.stat(self.path()).st_mtime_ns, mtime)
        self.assertEqual(self.files(), [self.name()])

    def test_a_set_file_appearing_before_the_rename_is_never_replaced(self):
        # Sets are immutable and a rename would replace the file: the last
        # check before it (no yield in between) refuses.
        data = self.stored_sample()
        real_rename = stakeout._commit
        written = []

        async def pause(meter):
            if (self.name() + ".tmp" in self.files() and not written
                    and not os.path.exists(self.path())):
                written.append(True)
                self.write(self.path(), b"outside")
            await asyncio.sleep(0)

        with mock.patch.object(stakeout, "_pause", pause), \
                mock.patch.object(stakeout, "_commit", side_effect=real_rename) as commit:
            error = self.refused_import("already_imported")
        self.assertEqual((error.status, error.set_id), ("409 Conflict", SAMPLE_SET_ID))
        self.assertFalse(commit.called)
        self.assertEqual(self.files(), [self.name()])
        self.assertEqual(self.read(self.path()), b"outside")
        self.assertNotEqual(data, b"outside")

    def test_import_over_a_damaged_set_of_the_same_id_is_set_damaged(self):
        self.write(self.path(), {"kind": "wrong"})
        data = self.read(self.path())
        for store in (self.store, self.fresh()):
            error = self.refused_import("set_damaged", store=store)
            self.assertEqual(error.status, "409 Conflict")
            self.assertEqual(error.set_id, SAMPLE_SET_ID)
            self.assertEqual(error.payload()["set_id"], SAMPLE_SET_ID)
            self.assertIn("delete the damaged set first", error.message)
        self.assertEqual(self.read(self.path()), data)
        self.assertEqual(self.files(), [self.name()])
        self.delete()
        self.assertEqual(self.add()["set_id"], SAMPLE_SET_ID)

    def test_fifth_set_is_refused(self):
        imported = []
        for k, at in zip((0, 10, 20, 30), (400, 300, 200, 100)):
            with mock.patch.object(stakeout, "now_seconds", return_value=at):
                imported.append(self.add(make_package(targets=3, offset=k))["set_id"])
        self.assertEqual(len(set(imported)), 4)
        # Overview order: oldest import first.
        self.assertEqual([s["set_id"] for s in self.sets()], list(reversed(imported)))
        self.assertEqual([s["set_id"] for s in self.sets(self.fresh())],
                         list(reversed(imported)))
        error = self.refused_import("too_many_sets", pkg=make_package(targets=3, offset=40))
        self.assertEqual(error.status, "409 Conflict")
        self.assertEqual(len(self.files()), 4)

    def test_reserve_asks_for_twice_the_file_limit_after_making_the_folders(self):
        asked = []

        def capacity(temporary_bytes):
            asked.append((temporary_bytes, os.path.isdir(os.path.join(self.root, PID))))
            return False

        error = self.refused_import("storage_reserve", capacity=capacity)
        self.assertEqual(error.status, "507 Insufficient Storage")
        self.assertEqual(asked, [(2 * 393216 + 32768, True)])
        self.assert_no_set()
        # The folders stay; an empty project folder lists as no sets.
        self.assertTrue(os.path.isdir(os.path.join(self.root, PID)))

    def test_folders_that_cannot_be_made_are_507(self):
        for error in (OSError(28, "no space"), OSError(5, "io")):
            with self.subTest(error=error), \
                    mock.patch.object(stakeout.os, "mkdir", side_effect=error):
                refused = self.refused_import("stakeout_write_failed")
                self.assertEqual(refused.status, "507 Insufficient Storage")
                self.assertFalse(os.path.exists(self.root))
        # An existing folder is no error.
        os.makedirs(os.path.join(self.root, PID))
        self.assertEqual(self.add()["set_id"], SAMPLE_SET_ID)

    def test_the_project_is_checked_again_before_the_folders_are_made(self):
        calls = []
        changed = []

        def check(pid):
            calls.append(pid)
            return FP + 1 if changed else FP

        real_pause = stakeout._pause

        async def pause(meter):
            # The validation's own checks are done after the second call.
            if len(calls) >= 2 and not changed:
                changed.append(True)
            await real_pause(meter)

        with mock.patch.object(stakeout, "_pause", pause), \
                mock.patch.object(stakeout.os, "mkdir", side_effect=AssertionError) as mkdir:
            error = self.refused_import("project_not_found", check=check)
        self.assertEqual(error.status, "404 Not Found")
        self.assertFalse(mkdir.called)
        self.assertFalse(os.path.exists(self.root))

    def test_a_failing_existence_check_before_the_rename_is_507(self):
        final = self.path()
        real_stat = os.stat

        def stat(path, *args, **kwargs):
            if path == final:
                raise OSError(5, "io")
            return real_stat(path, *args, **kwargs)

        with mock.patch.object(stakeout.os, "stat", stat), \
                mock.patch.object(stakeout, "_commit") as commit:
            error = self.refused_import("stakeout_write_failed")
        self.assertEqual(error.status, "507 Insufficient Storage")
        self.assertFalse(commit.called)
        self.assertEqual(self.files(), [])
        self.assertEqual(self.add()["set_id"], SAMPLE_SET_ID)

    def test_answer_bytes_are_the_file_size(self):
        unicode = sample_package("project-unicode")
        for target in unicode["targets"]:
            target["name"] = "Gr\u00f6\u00dfe \u2713 \U0001d11e"
            target["props"] = {"note": "Gr\u00f6\u00dfe \u2713 \U0001d11e"}
        p128 = copy.deepcopy(P128)
        p128["project_id"] = "project-p128"
        for pkg in (sample_package(PID), p128, unicode):
            with self.subTest(pkg["project_id"]):
                answer = self.add(pkg)
                path = self.path(answer["set_id"], pkg["project_id"])
                self.assertEqual(answer["bytes"], os.path.getsize(path))
                summary = stakeout._read_trailer(path, pkg["project_id"], answer["set_id"])
                self.assertEqual(summary["body_bytes"] + stakeout.TRAILER_BYTES,
                                 answer["bytes"])

    def test_wide_packages_have_the_pinned_sizes(self):
        self.assertEqual(len(compact(wide_package(0, 4))), 225450)
        self.assertEqual(len(compact(wide_package(80, 3))), 279450)

    def test_device_package_at_the_import_limit_fits_the_file_limit(self):
        answer = self.add(P128)
        size = os.path.getsize(self.path(answer["set_id"], P128["project_id"]))
        self.assertEqual(answer["bytes"], size)
        self.assertLessEqual(size, stakeout.MAX_SET_FILE_BYTES)

    def _padded(self, pkg, length):
        """compact(pkg) plus JSON whitespace up to exactly length bytes."""
        body = compact(pkg)
        self.assertLessEqual(len(body), length)
        return body + b" " * (length - len(body))

    def test_import_limit_is_131072_bytes(self):
        self.assertEqual(stakeout.MAX_IMPORT_BYTES, 131072)
        self.assertLessEqual(len(compact(P128)), stakeout.MAX_IMPORT_BYTES)
        self.assertGreater(len(compact(P256)), stakeout.MAX_IMPORT_BYTES)

    def test_import_of_exactly_the_limit_is_accepted(self):
        body = self._padded(P128, stakeout.MAX_IMPORT_BYTES)
        self.assertEqual(len(body), 131072)
        answer = self.add(body=body)
        self.assertEqual(answer["targets"], 500)
        self.assertIn(self.name(answer["set_id"], P128["project_id"]), self.files())

    def test_import_over_the_limit_is_refused_without_parsing_or_writing(self):
        too_big = self._padded(P128, stakeout.MAX_IMPORT_BYTES + 1)
        for label, body in (("one byte over", too_big), ("P256", compact(P256)),
                            ("wide", compact(wide_package(0, 4)))):
            with self.subTest(label):
                with mock.patch.object(stakeout.ujson, "loads") as parse, \
                        mock.patch.object(stakeout.gc, "collect") as collect, \
                        mock.patch.object(stakeout, "validate_import") as validate:
                    error = self.refused_import("import_too_large", body=body)
                self.assertEqual(error.status, "413 Payload Too Large")
                self.assertIn(str(stakeout.MAX_IMPORT_BYTES), error.message)
                for untouched in (parse, collect, validate):
                    self.assertFalse(untouched.called)
                self.assert_no_set()

    def test_import_limit_check_comes_after_busy_and_empty(self):
        self.assertEqual(self.refused_import("empty_import", body=b"").status,
                         "400 Bad Request")
        self.store.busy = True
        try:
            self.refused_import("storage_busy", body=compact(P256))
        finally:
            self.store.busy = False

    def test_unicode_heavy_package_never_exceeds_the_file_limit(self):
        def body(targets, name_length, length):
            pkg = make_package(targets=targets, props=8, prop_value="\U0001d11e" * length)
            for target in pkg["targets"]:
                target["name"] = "\u20ac" * name_length
            # The browser sends raw UTF-8 (JSON.stringify).
            return json.dumps(pkg, separators=(",", ":"), ensure_ascii=False).encode()

        # The heaviest properties that still fit the import limit, for many
        # short names and for fewer maximal ones.
        for targets, name_length in ((500, 1), (150, stakeout.MAX_NAME)):
            length = stakeout.MAX_PROP_VALUE
            while length and len(body(targets, name_length, length)) > stakeout.MAX_IMPORT_BYTES:
                length -= 1
            self.assertGreater(length, 0)
            with self.subTest(targets=targets):
                try:
                    answer = self.add(body=body(targets, name_length, length))
                except stakeout.StakeoutError as error:
                    self.assertEqual((error.code, error.path), ("too_many_targets", ""))
                    self.assertEqual(error.status, "400 Bad Request")
                else:
                    size = os.path.getsize(self.path(answer["set_id"]))
                    self.assertLessEqual(size, stakeout.MAX_SET_FILE_BYTES)

        # The limit is checked against the bytes written, exactly at the edge.
        with mock.patch.object(stakeout, "now_seconds", return_value=845000000):
            size = self.add()["bytes"]
            self.delete()
            with mock.patch.object(stakeout, "MAX_SET_FILE_BYTES", size - 1):
                error = self.refused_import("too_many_targets")
            self.assertEqual(error.path, "")
            self.assertNotIn(self.name(), self.files())
            self.assertNotIn(self.name() + ".tmp", self.files())
            with mock.patch.object(stakeout, "MAX_SET_FILE_BYTES", size):
                self.assertEqual(self.add()["bytes"], size)

    def test_write_phase_failures_leave_no_set(self):
        def tmp_write(path, mode):
            return path.endswith(".tmp") and "w" in mode

        def tmp_read(path, mode):
            return path.endswith(".tmp") and "r" in mode

        def wrapped_open(wrapper):
            def fake_open(path, mode="r", *args, **kwargs):
                handle = _real_open(path, mode, *args, **kwargs)
                return wrapper(handle) if tmp_write(str(path), mode) else handle
            return fake_open

        class Corrupting(_MemoryLowFile):
            """Flips one byte of the second piece on its way to the flash."""

            def write(self, data):
                self.writes += 1
                if self.writes == 2:
                    data = bytes([data[0] ^ 1]) + bytes(data[1:])
                return self.handle.write(data)

        class Losing(_MemoryLowFile):
            """Drops the second piece."""

            def write(self, data):
                self.writes += 1
                return len(data) if self.writes == 2 else self.handle.write(data)

        cases = [
            ("open fails", mock.patch("builtins.open",
                                      _failing_open(tmp_write, OSError(28, "no space")))),
            ("write runs out of memory", mock.patch("builtins.open",
                                                    wrapped_open(_MemoryLowFile))),
            ("verification unreadable", mock.patch("builtins.open",
                                                   _failing_open(tmp_read, OSError(5, "io")))),
            ("verification digest differs", mock.patch("builtins.open",
                                                       wrapped_open(Corrupting))),
            ("verification size differs", mock.patch("builtins.open",
                                                     wrapped_open(Losing))),
            ("rename fails", mock.patch.object(stakeout.os, "rename",
                                               side_effect=OSError(5, "io"))),
        ]
        # Three pieces, so a failure can hit the middle of the file.
        pkg = make_package(targets=64)
        for label, patch in cases:
            with self.subTest(label):
                with patch, mock.patch.object(stakeout.gc, "collect") as collect:
                    error = self.refused_import("stakeout_write_failed", pkg=pkg)
                self.assertEqual(error.status, "507 Insufficient Storage")
                if "memory" in label:
                    self.assertTrue(collect.called)
                self.assert_no_set()

    def test_verification_reads_the_file_back_without_parsing_it(self):
        with mock.patch.object(stakeout.ujson, "load", side_effect=AssertionError), \
                mock.patch.object(stakeout, "_read_trailer", side_effect=AssertionError):
            answer = self.add(make_package(targets=64))
        self.assertEqual(self.files(), [self.name(answer["set_id"])])

    def test_memory_error_while_verifying_is_busy_and_leaves_no_set(self):
        with mock.patch.object(stakeout, "_read_back", side_effect=MemoryError):
            error = self.refused_import("stakeout_busy")
        self.assertEqual(error.status, "503 Service Unavailable")
        self.assert_no_set()

    def test_rename_error_after_the_file_moved_counts_as_committed(self):
        def rename_then_fail(source, target):
            _real_rename(source, target)
            raise OSError(5, "io")

        with mock.patch.object(stakeout.os, "rename", rename_then_fail):
            answer = self.add()
        self.assertEqual(answer["set_id"], SAMPLE_SET_ID)
        self.assertEqual(self.files(), [self.name()])
        self.assertEqual(len(self.sets(self.fresh())), 1)

    def test_rename_error_with_the_tmp_still_there_is_not_committed(self):
        def copy_then_fail(source, target):
            self.write(target, self.read(source))
            raise OSError(5, "io")

        with mock.patch.object(stakeout.os, "rename", copy_then_fail):
            error = self.refused_import("stakeout_write_failed")
        self.assertEqual(error.status, "507 Insufficient Storage")
        self.assertNotIn(self.name() + ".tmp", self.files())

    def test_failure_after_commit_is_500_with_set_id(self):
        with mock.patch.object(stakeout.TargetStore, "_remember", side_effect=MemoryError):
            error = self.refused_import("import_committed_response_failed")
        self.assertEqual(error.status, "500 Internal Server Error")
        self.assertEqual(error.set_id, SAMPLE_SET_ID)
        self.assertEqual(error.payload()["set_id"], SAMPLE_SET_ID)
        self.assertEqual(self.files(), [self.name()])
        self.assertIs(self.store.busy, False)
        self.assertEqual([s["set_id"] for s in self.sets()], [SAMPLE_SET_ID])
        self.refused_import("already_imported")

    def test_failed_rename_with_undeletable_tmp_stays_incomplete(self):
        with mock.patch.object(stakeout.os, "rename", side_effect=OSError(5, "io")), \
                mock.patch.object(stakeout.os, "remove", side_effect=OSError(5, "io")):
            self.refused_import("stakeout_write_failed")
        self.assertEqual(self.files(), [self.name() + ".tmp"])
        self.assertTrue(self.log.called)
        staged = self.snapshot()
        # Never promoted: the same store and new ones list it as incomplete.
        for store in (self.store, self.fresh(), self.fresh()):
            self.assertEqual(self.sets(store), [{"set_id": SAMPLE_SET_ID,
                                                 "state": "incomplete"}])
            self.assertEqual(self.snapshot(), staged)
        # An import of the same set replaces it.
        self.assertEqual(self.add()["set_id"], SAMPLE_SET_ID)
        self.assertEqual(self.files(), [self.name()])
        self.assertEqual(self.states(), {SAMPLE_SET_ID: "ok"})

    def test_parse_and_validation_errors(self):
        for body, code, path in ((b"{", "invalid_stakeout_import", ""),
                                 (b"\xff\xfe", "invalid_stakeout_import", ""),
                                 (b"[]", "invalid_stakeout_import", ""),
                                 (b'{"project_id": "../x"}', "invalid_stakeout_import",
                                  "project_id"),
                                 (b"", "empty_import", None)):
            with self.subTest(body):
                error = self.refused_import(code, body=body)
                self.assertEqual(error.status, "400 Bad Request")
                self.assertEqual(error.path, path)
                self.assert_no_set()
        for label, target, name in (("parse", stakeout.ujson, "loads"),
                                    ("validation", stakeout, "validate_import")):
            with self.subTest(label):
                with mock.patch.object(target, name, side_effect=MemoryError), \
                        mock.patch.object(stakeout.gc, "collect") as collect:
                    error = self.refused_import("import_too_large")
                self.assertEqual(error.status, "413 Payload Too Large")
                self.assertTrue(collect.called)
                self.assert_no_set()

    def test_project_check_runs_before_and_after_validation(self):
        calls = []

        def check(project_id):
            calls.append(project_id)
            if len(calls) == 2:
                raise stakeout.StakeoutError("recording_active", "Recording.", "409 Conflict")
            return FP

        self.refused_import("recording_active", pkg=make_package(targets=64), check=check)
        self.assertEqual(calls, [PID, PID])
        self.assert_no_set()

    def test_busy_store_refuses_import_and_delete(self):
        self.add()
        self.store.busy = True
        self.refused_import("storage_busy", pkg=make_package(targets=3))
        error = self.refused("storage_busy", self.store.delete_set, PID, FP, SAMPLE_SET_ID, 0)
        self.assertEqual(error.status, "409 Conflict")
        self.assertEqual(self.files(), [self.name()])

    def test_import_holds_busy_across_validation(self):
        async def scenario():
            gate = asyncio.Event()
            paused = asyncio.Event()

            async def gated_pause(meter):
                paused.set()
                await gate.wait()

            with mock.patch.object(stakeout, "_pause", gated_pause):
                task = asyncio.ensure_future(self.store.import_package(
                    compact(make_package(targets=64)), self.check, self.ok))
                await paused.wait()
                self.assertIs(self.store.busy, True)
                with self.assertRaises(stakeout.StakeoutError) as caught:
                    await self.store.import_package(compact(sample_package(PID)),
                                                    self.check, self.ok)
                self.assertEqual(caught.exception.code, "storage_busy")
                with self.assertRaises(stakeout.StakeoutError) as caught:
                    await self.store.delete_set(PID, FP, SAMPLE_SET_ID, 0)
                self.assertEqual(caught.exception.code, "storage_busy")
                self.assertEqual(self.files(), [])
                gate.set()
                return await task

        answer = run(scenario())
        self.assertIs(self.store.busy, False)
        self.assertEqual(self.files(), [self.name(answer["set_id"])])
        self.assertEqual(self.add()["set_id"], SAMPLE_SET_ID)

    # --- listing errors ----------------------------------------------------

    def _two_sets(self):
        a = self.add()["set_id"]
        b = self.add(make_package(targets=3))["set_id"]
        self.store.invalidate(PID)
        return a, b

    def test_memory_error_while_listing_is_transient(self):
        a, b = self._two_sets()
        before = self.snapshot()
        loads = []
        real_loads = stakeout.ujson.loads

        # The first trailer parse fails, whichever set the listing reads first.
        def loads_once_low(data):
            loads.append(1)
            if len(loads) == 1:
                raise MemoryError
            return real_loads(data)

        with self.immutable_patches(), \
                mock.patch.object(stakeout.ujson, "loads", loads_once_low):
            error = self.refused("stakeout_busy", self.store.sets, PID, FP)
        self.assertEqual(error.status, "503 Service Unavailable")
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn(PID, self.store._cache)
        self.assertEqual(sorted((s["set_id"], s["state"]) for s in self.sets()),
                         sorted([(a, "ok"), (b, "ok")]))

    def test_listing_io_errors_are_507_without_cache(self):
        self._two_sets()
        before = self.snapshot()
        opened = []

        def first_read(path, mode):
            opened.append(path)
            return len(opened) == 1

        stats = []
        real_stat = os.stat

        def first_stat(path, *args, **kwargs):
            if str(path).endswith(".json"):
                stats.append(path)
                if len(stats) == 1:
                    raise OSError(5, "io")
            return real_stat(path, *args, **kwargs)

        cases = [
            ("ilistdir", mock.patch.object(stakeout.os, "ilistdir",
                                           side_effect=OSError(5, "io"))),
            ("open", mock.patch("builtins.open", _failing_open(first_read, OSError(5, "io")))),
            ("stat", mock.patch.object(stakeout.os, "stat", first_stat)),
        ]
        for label, patch in cases:
            with self.subTest(label):
                del opened[:], stats[:]
                with self.immutable_patches(), patch:
                    error = self.refused("stakeout_read_failed", self.store.sets, PID, FP)
                self.assertEqual(error.status, "507 Insufficient Storage")
                self.assertNotIn(PID, self.store._cache)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(sorted(s["state"] for s in self.sets()), ["ok", "ok"])
                self.store.invalidate(PID)

    # --- project fingerprint -------------------------------------------

    def test_reused_project_id_with_other_created_at_orphans_the_set(self):
        self.add()
        data = self.read(self.path())
        store = self.fresh()
        self.assertEqual(self.sets(store, FP + 1), [])
        self.assertEqual(store.orphaned(PID, FP + 1), 1)
        self.refused("set_not_found", self.download, store=store, fingerprint=FP + 1)
        error = self.refused("set_not_found", store.delete_set, PID, FP + 1, SAMPLE_SET_ID, 0)
        self.assertEqual(error.status, "404 Not Found")
        self.assertEqual(self.read(self.path()), data)
        error = self.refused_import("orphaned_set_conflict", store=store,
                                    check=lambda pid: FP + 1)
        self.assertEqual((error.status, error.set_id), ("409 Conflict", SAMPLE_SET_ID))
        self.assertEqual(self.read(self.path()), data)
        self.assertEqual([s["set_id"] for s in self.sets(store)], [SAMPLE_SET_ID])
        self.assertEqual(store.orphaned(PID, FP), 0)

    def test_same_second_id_reuse_is_not_detected(self):
        # Known limit (D19): a reused project ID with the same created_at
        # sees the old sets.
        self.add()
        self.assertEqual([s["set_id"] for s in self.sets(self.fresh())], [SAMPLE_SET_ID])

    # --- deleting, names -------------------------------------------------

    def test_delete_set_validates_required_fields(self):
        self.add()
        for set_id in (None, 5, "../x"):
            with self.subTest(set_id=set_id):
                error = self.refused("invalid_request", self.store.delete_set, PID, FP,
                                     set_id, 0)
                self.assertEqual(error.status, "400 Bad Request")
        for expected in (None, True, "0", 0.0):
            with self.subTest(expected=expected):
                self.refused("invalid_request", self.store.delete_set, PID, FP,
                             SAMPLE_SET_ID, expected)
        error = self.refused("confirmed_changed", self.store.delete_set, PID, FP,
                             SAMPLE_SET_ID, 1)
        self.assertEqual(error.status, "409 Conflict")
        self.assertEqual(self.files(), [self.name()])
        self.assertEqual(self.delete(), "done")
        self.assertEqual(self.files(), [])
        self.assertEqual(self.sets(), [])
        self.assertEqual(self.sets(self.fresh()), [])
        self.refused("set_not_found", self.store.delete_set, PID, FP, SAMPLE_SET_ID, 0)

    def test_delete_io_error_keeps_the_cache_and_file(self):
        self.add()
        before = self.sets()

        def remove(path):
            if path.endswith(".tmp"):
                raise OSError(2, "missing")
            raise OSError(5, "io")

        with mock.patch.object(stakeout.os, "remove", remove):
            error = self.refused("stakeout_delete_failed", self.store.delete_set, PID, FP,
                                 SAMPLE_SET_ID, 0)
        self.assertEqual(error.status, "507 Insufficient Storage")
        self.assertEqual(error.set_id, SAMPLE_SET_ID)
        self.assertEqual(self.sets(), before)
        self.assertEqual(self.files(), [self.name()])
        self.delete()
        self.assertEqual(self.files(), [])

    def test_a_removal_whose_outcome_cannot_be_told_is_507(self):
        data = self.stored_sample()
        for leftover in ("", ".tmp"):
            with self.subTest(failing=leftover or "file"):
                self.write(self.path(), data)
                self.write(self.path() + ".tmp", data)
                self.store.invalidate(PID)
                before = self.sets()
                failing = self.path() + leftover
                real_remove, real_stat = os.remove, os.stat

                def remove(path):
                    if path == failing:
                        raise OSError(5, "io")
                    real_remove(path)

                def stat(path, *args, **kwargs):
                    if path == failing:
                        raise OSError(5, "io")
                    return real_stat(path, *args, **kwargs)

                with mock.patch.object(stakeout.os, "remove", remove), \
                        mock.patch.object(stakeout.os, "stat", stat):
                    error = self.refused("stakeout_delete_failed", self.store.delete_set,
                                         PID, FP, SAMPLE_SET_ID, 0)
                self.assertEqual(error.status, "507 Insufficient Storage")
                self.assertEqual(error.set_id, SAMPLE_SET_ID)
                self.assertIn(os.path.basename(failing), [os.path.basename(name)
                                                          for name in self.files()])
                # The cache matches the files: listed again, as a new store does.
                self.assertEqual(self.sets(), self.sets(self.fresh()))
                if not leftover:
                    self.assertEqual(self.sets(), before)
                self.delete()
                self.assertEqual(self.files(), [])

    def test_delete_removes_the_file_before_a_tmp_beside_it(self):
        data = self.stored_sample()
        self.write(self.path(), data)
        self.write(self.path() + ".tmp", data[:100])
        removed = []
        real_remove = os.remove

        def remove(path):
            removed.append(os.path.basename(path))
            return real_remove(path)

        with mock.patch.object(stakeout.os, "remove", remove):
            self.delete(store=self.fresh())
        self.assertEqual(removed, [SAMPLE_SET_ID + ".json", SAMPLE_SET_ID + ".json.tmp"])
        self.assertEqual(self.files(), [])

    def test_delete_with_check_project_runs_it_after_the_lookup(self):
        self.add()
        store = self.fresh()
        calls = []

        def check(project_id):
            calls.append(PID in store._cache)
            raise stakeout.StakeoutError("recording_active", "Recording.", "409 Conflict")

        self.refused("recording_active", store.delete_set, PID, FP, SAMPLE_SET_ID, 0,
                     check)
        self.assertEqual(calls, [True])
        self.assertEqual(self.files(), [self.name()])
        self.refused("project_not_found", store.delete_set, PID, FP, SAMPLE_SET_ID, 0,
                     lambda pid: FP + 1)
        self.assertEqual(self.files(), [self.name()])

    def test_invalid_ids_never_reach_the_filesystem(self):
        with mock.patch.object(stakeout.os, "ilistdir", side_effect=AssertionError), \
                mock.patch.object(stakeout.os, "stat", side_effect=AssertionError), \
                mock.patch("builtins.open", side_effect=AssertionError):
            for call, args in ((self.store.set_path, ("../x", SAMPLE_SET_ID)),
                               (self.store.set_path, (PID, "../so")),
                               (self.download, ("so-3A4739B9",)),
                               (self.store.send_set, (None, "../x", FP, SAMPLE_SET_ID,
                                                      _head)),
                               (self.store.sets, ("a/b", FP)),
                               (self.store.orphaned, ("", FP)),
                               (self.store.delete_set, ("a.b", FP, SAMPLE_SET_ID, 0))):
                with self.subTest(args=args):
                    error = self.refused("invalid_request", call, *args)
                    self.assertEqual(error.status, "400 Bad Request")
        self.assertEqual(self.store.set_path(PID, SAMPLE_SET_ID),
                         "%s/%s/%s.json" % (self.root, PID, SAMPLE_SET_ID))

    # --- yields ------------------------------------------------------------

    def _slow_listing_clock(self):
        """Patches a clock that advances 1 ms per reading and 5000 ms per listing.

        Returns the list of listing calls.
        """
        clock = [1000]
        listings = []
        real_load = stakeout.TargetStore._load

        def ticks_ms():
            clock[0] += 1
            return clock[0]

        async def slow_load(store, *args):
            listings.append(args)
            clock[0] += 5000
            return await real_load(store, *args)

        for patch in (mock.patch.object(stakeout.time, "ticks_ms", ticks_ms),
                      mock.patch.object(stakeout.TargetStore, "_load", slow_load)):
            patch.start()
            self.addCleanup(patch.stop)
        return listings

    def test_cold_listing_before_validation_is_a_block_of_its_own(self):
        self.add(make_package(targets=3))
        store = self.fresh()
        listings = self._slow_listing_clock()
        timing = self.add(store=store)["timing_ms"]
        self.assertEqual(len(listings), 1)
        # The parse ends with a yield before the cold listing, and the
        # listing yields before the validation.
        self.assertGreaterEqual(timing["longest_block"], 5000)
        self.assertLess(timing["longest_block"], 5000 + 100)
        self.assertLess(timing["reserve"] + timing["write"] + timing["verify"]
                        + timing["rename"], 5000)
        self.sets(store)
        self.assertEqual((store.last_load_ms, store.last_load_block_ms), (0, 0))

    def test_listing_again_in_add_set_is_a_block_of_its_own(self):
        listings = self._slow_listing_clock()
        real_pause = stakeout._pause
        invalidated = []

        async def invalidating_pause(meter):
            # Once, during the validation: add_set lists again.
            if PID in self.store._cache and not invalidated:
                invalidated.append(True)
                self.store.invalidate(PID)
            await real_pause(meter)

        with mock.patch.object(stakeout, "_pause", invalidating_pause):
            timing = self.add(make_package(targets=64))["timing_ms"]
        self.assertEqual(len(listings), 2)
        written = timing["reserve"] + timing["write"] + timing["verify"] + timing["rename"]
        self.assertLess(written, 5000)
        self.assertGreaterEqual(timing["longest_block"], 5000)
        self.assertLess(timing["longest_block"], 5000 + 100)

    def _stopped_clock(self):
        """Patches a clock that only moves when the test moves it; returns it."""
        clock = [1000]
        patch = mock.patch.object(stakeout.time, "ticks_ms", lambda: clock[0])
        patch.start()
        self.addCleanup(patch.stop)
        return clock

    def test_longest_block_spans_a_validation_without_a_yield(self):
        clock = self._stopped_clock()
        real_validation = stakeout.validate_import

        async def slow_validation(payload, meter):
            clock[0] += 1200
            return await real_validation(payload, meter)

        # The sample package is below both yield thresholds: parse,
        # validation and commit run as one block.
        with mock.patch.object(stakeout, "validate_import", slow_validation):
            timing = self.add()["timing_ms"]
        self.assertEqual(timing["validate"], 1200)
        self.assertGreaterEqual(timing["longest_block"], 1200)

    def test_longest_block_ends_at_each_yield(self):
        clock = self._stopped_clock()
        real_validation = stakeout.validate_import

        async def validation_with_one_yield(payload, meter):
            clock[0] += 700
            await stakeout._pause(meter)
            clock[0] += 700
            return await real_validation(payload, meter)

        with mock.patch.object(stakeout, "validate_import", validation_with_one_yield):
            timing = self.add()["timing_ms"]
        self.assertEqual(timing["validate"], 1400)
        self.assertEqual(timing["longest_block"], 700)

    # --- cooperative commit (F1a/F1b) -----------------------------------

    def _instrumented(self, cost=None):
        """Patches the heavy operations of an import to record themselves.

        Returns (events, capacity): an event is (kind, bytes); kinds are
        parse, listing, serialize, reserve, write, read, rename and pause.
        cost(kind, bytes), if given, runs at each heavy operation (to move
        a patched clock). Pass capacity to the import.
        """
        events = []

        def note(kind, size=0):
            events.append((kind, size))
            if cost is not None:
                cost(kind, size)

        real_loads, real_dumps = stakeout.ujson.loads, stakeout.ujson.dumps
        real_load_listing = stakeout.TargetStore._load
        real_pause = stakeout._pause

        def loads(body):
            note("parse", len(body))
            return real_loads(body)

        def dumps(value):
            text = real_dumps(value)
            note("serialize", len(text.encode("utf-8")))
            return text

        async def listing(store, *args):
            note("listing")
            return await real_load_listing(store, *args)

        def rename(source, target):
            note("rename")
            return _real_rename(source, target)

        async def pause(meter):
            events.append(("pause", 0))
            await real_pause(meter)

        class Recorded:
            def __init__(self, handle):
                self.handle = handle

            def write(self, data):
                note("write", len(data))
                return self.handle.write(data)

            def read(self, *args):
                data = self.handle.read(*args)
                note("read", len(data))
                return data

            def readinto(self, buffer):
                count = self.handle.readinto(buffer)
                note("read", count or 0)
                return count

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.handle.close()

        def recorded_open(path, mode="r", *args, **kwargs):
            handle = _real_open(path, mode, *args, **kwargs)
            return Recorded(handle) if str(path).endswith(".tmp") else handle

        def capacity(size):
            note("reserve", size)
            return True

        for patch in (mock.patch.object(stakeout.ujson, "loads", loads),
                      mock.patch.object(stakeout.ujson, "dumps", dumps),
                      mock.patch.object(stakeout.TargetStore, "_load", listing),
                      mock.patch.object(stakeout.os, "rename", rename),
                      mock.patch.object(stakeout, "_pause", pause),
                      mock.patch("builtins.open", recorded_open)):
            patch.start()
            self.addCleanup(patch.stop)
        return events, capacity

    @staticmethod
    def _blocks(events):
        """The heavy operations between two yields, as lists of events."""
        blocks = [[]]
        for event in events:
            if event[0] == "pause":
                blocks.append([])
            else:
                blocks[-1].append(event)
        return [block for block in blocks if block]

    def test_import_yields_between_all_commit_phases(self):
        events, capacity = self._instrumented()
        answer = self.add(P128, capacity=capacity)
        size = answer["bytes"]
        self.assertGreater(size, 16 * 4096)
        kinds = {kind for kind, _ in events}
        self.assertEqual(kinds, {"parse", "listing", "serialize", "reserve", "write",
                                 "read", "rename", "pause"})
        for block in self._blocks(events):
            block_kinds = {kind for kind, _ in block}
            # Serializing feeds the writing; every other phase stands alone.
            if not block_kinds <= {"serialize", "write"}:
                self.assertEqual(len(block_kinds), 1, block_kinds)
            for kind in ("write", "read"):
                self.assertLessEqual(sum(n for k, n in block if k == kind), 4096, kind)
            serialized = [n for k, n in block if k == "serialize"]
            if serialized:
                # At most one piece's worth plus the item that crossed the edge.
                self.assertLess(sum(serialized) - max(serialized), 4096)
        self.assertEqual(sum(n for k, n in events if k == "write"), size)
        self.assertEqual(sum(n for k, n in events if k == "read"), size)
        self.assertGreaterEqual(len([e for e in events if e[0] == "pause"]),
                                2 * (size // 4096))
        self.assertEqual(os.path.getsize(self.path(answer["set_id"])), size)
        self.assertEqual([s["state"] for s in self.sets(self.fresh())], ["ok"])

    def test_longest_block_stays_one_phase_long(self):
        clock = self._stopped_clock()
        fixed = {"parse": 300, "listing": 300, "reserve": 300, "rename": 300}

        def cost(kind, size):
            # Fixed phases cost 300 ms; serializing 1 ms per 256 bytes, writing
            # and reading 1 ms per 32 bytes (a 4 KiB piece is 128 ms).
            clock[0] += fixed.get(kind) or size // (256 if kind == "serialize" else 32)

        _, capacity = self._instrumented(cost)
        timing = self.add(P128, capacity=capacity)["timing_ms"]
        chain = timing["reserve"] + timing["write"] + timing["verify"] + timing["rename"]
        # Without yields between the phases the commit alone is one block.
        self.assertGreater(chain, 5000)
        self.assertLessEqual(timing["longest_block"], 400)
        self.assertGreaterEqual(timing["longest_block"], 300)

    def _recording_after(self, moment):
        """A check_project that answers recording_active once moment() was true
        at a yield; returns (check, calls)."""
        state = {"recording": False}
        calls = []
        real_pause = stakeout._pause

        async def pause(meter):
            if moment():
                state["recording"] = True
            await real_pause(meter)

        patch = mock.patch.object(stakeout, "_pause", pause)
        patch.start()
        self.addCleanup(patch.stop)

        def check(project_id):
            calls.append(state["recording"])
            if state["recording"]:
                raise stakeout.StakeoutError("recording_active", "Recording.",
                                             "409 Conflict")
            return FP
        return check, calls

    def test_recording_started_between_writing_and_rename_leaves_no_set(self):
        tmp = self.name() + ".tmp"
        seen = []
        check, calls = self._recording_after(
            lambda: seen.append(tmp in self.files()) or seen[-1])
        self.refused_import("recording_active", check=check)
        self.assertTrue(any(seen))
        self.assertEqual(calls[-1], True)
        self.assert_no_set()

    def _recording_during(self, phase):
        """Starts a recording at the first yield after a piece of phase (write
        or read) and checks the import stops after at most one more piece."""
        events, capacity = self._instrumented()
        state = {"recording": False, "flagged_at": None}
        real_pause = stakeout._pause  # the instrumented one

        async def pause(meter):
            if not state["recording"] and any(k == phase for k, _ in events):
                state["recording"] = True
                state["flagged_at"] = len(events)
            await real_pause(meter)

        def check(project_id):
            if state["recording"]:
                raise stakeout.StakeoutError("recording_active", "Recording.",
                                             "409 Conflict")
            return FP

        with mock.patch.object(stakeout, "_pause", pause):
            error = self.refused_import("recording_active", pkg=P128, check=check,
                                        capacity=capacity)
        self.assertEqual(error.status, "409 Conflict")
        later = events[state["flagged_at"]:]
        self.assertLessEqual(sum(n for k, n in later if k in ("write", "read")),
                             stakeout.WRITE_PIECE)
        self.assertNotIn("rename", [k for k, _ in later])
        self.assert_no_set()

    def test_recording_started_while_writing_stops_after_one_piece(self):
        self._recording_during("write")

    def test_recording_started_while_reading_back_stops_after_one_piece(self):
        self._recording_during("read")

    def test_listing_during_an_import_never_lists_or_reads_its_tmp(self):
        pkg = make_package(targets=64)
        set_id = canonical_set_id(pkg)
        tmp = self.path(set_id) + ".tmp"
        self.add(make_package(targets=3, offset=5))
        touched = []
        listings = []
        real_pause = stakeout._pause
        real_trailer = stakeout._read_trailer
        real_open = builtins.open
        inside = []

        def trailer(path, *args):
            touched.append(path)
            return real_trailer(path, *args)

        def watched_open(path, mode="r", *args, **kwargs):
            if inside and str(path) == tmp:
                touched.append(path)
            return real_open(path, mode, *args, **kwargs)

        async def pause(meter):
            if os.path.exists(tmp) and not inside:
                inside.append(True)
                try:
                    with self.immutable_patches():
                        listings.append(await self.store._load(PID, stakeout._BlockMeter()))
                finally:
                    inside.pop()
            await real_pause(meter)

        with mock.patch.object(stakeout, "_pause", pause), \
                mock.patch.object(stakeout, "_read_trailer", trailer), \
                mock.patch("builtins.open", watched_open):
            answer = self.add(pkg)
        self.assertGreaterEqual(len(listings), 3)
        for listed in listings:
            self.assertEqual([entry["summary"]["state"] for entry in listed], ["ok"])
            self.assertNotIn(set_id, [entry["summary"]["set_id"] for entry in listed])
        self.assertNotIn(tmp, touched)
        self.assertEqual(sorted(self.files()), sorted([self.name(answer["set_id"]),
                                                       self.name(canonical_set_id(
                                                           make_package(targets=3,
                                                                        offset=5)))]))
        self.assertEqual(sorted(self.states().values()), ["ok", "ok"])

    def test_recording_started_before_writing_writes_nothing(self):
        reserved = []

        def capacity(size):
            reserved.append(size)
            return True

        def tmp_open(path, mode):
            return path.endswith(".tmp")

        check, calls = self._recording_after(lambda: bool(reserved))
        with mock.patch("builtins.open", _failing_open(tmp_open, AssertionError("opened"))):
            self.refused_import("recording_active", check=check, capacity=capacity)
        self.assertEqual(len(reserved), 1)
        self.assert_no_set()

    def test_project_changed_during_the_commit_leaves_no_set(self):
        for label, answers in (("deleted", None), ("recreated", FP + 1)):
            with self.subTest(label):
                calls = []

                def check(project_id):
                    calls.append(project_id)
                    if len(calls) < 4:
                        return FP
                    if answers is None:
                        raise stakeout.StakeoutError("project_not_found",
                                                     "Project not found.", "404 Not Found")
                    return answers

                error = self.refused_import("project_not_found", check=check)
                self.assertEqual(error.status, "404 Not Found")
                self.assertEqual(len(calls), 4)
                self.assert_no_set()

    def test_cancelled_import_removes_its_tmp(self):
        async def scenario():
            gate = asyncio.Event()
            written = asyncio.Event()
            real_pause = stakeout._pause

            async def pause(meter):
                if self.name() + ".tmp" in self.files():
                    written.set()
                    await gate.wait()
                await real_pause(meter)

            with mock.patch.object(stakeout, "_pause", pause):
                task = asyncio.ensure_future(self.store.import_package(
                    compact(sample_package(PID)), self.check, self.ok))
                waiter = asyncio.ensure_future(written.wait())
                await asyncio.wait([task, waiter], return_when=asyncio.FIRST_COMPLETED)
                waiter.cancel()
                self.assertFalse(task.done(), "the import never yielded with its .tmp")
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

        run(scenario())
        self.assert_no_set()

    def test_overview_reports_wall_time_and_longest_block_of_its_listing(self):
        self.add()
        self.add(make_package(targets=3))
        store = self.fresh()
        clock = FakeClock(self, suspension=5)
        real_trailer = stakeout._read_trailer

        def slow_trailer(*args):
            clock.advance(30)
            return real_trailer(*args)

        with mock.patch.object(stakeout, "_read_trailer", slow_trailer):
            self.assertEqual(len(self.sets(store)), 2)
        # Two trailers of 30 ms, each followed by a 5 ms service pause.
        self.assertEqual((store.last_load_ms, store.last_load_block_ms), (70, 30))
        with mock.patch.object(stakeout.os, "ilistdir", side_effect=AssertionError):
            self.assertEqual(len(self.sets(store)), 2)
        self.assertEqual((store.last_load_ms, store.last_load_block_ms), (0, 0))
