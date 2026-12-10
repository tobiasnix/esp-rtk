# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    PID,
    SAMPLE_SET_ID,
    _HeadWriter,
    _StoreCase,
    _failing_open,
    _head,
    compact,
    make_package,
    run
)
import asyncio
import builtins
import json
import os
from unittest import mock
import stakeout

class TestDownload(_StoreCase):
    """GET of a set file: byte for byte, digest-gated trailer, reader count (C5)."""

    def setUp(self):
        super().setUp()
        # A fixed import time, so a re-import writes the same bytes even
        # across a second boundary.
        clock = mock.patch.object(stakeout, "now_seconds", return_value=845000000)
        clock.start()
        self.addCleanup(clock.stop)
        self.set_id = self.add(make_package(targets=64))["set_id"]
        self.data = self.read(self.path(self.set_id))
        self.body_bytes = json.loads(self.data)["summary"]["body_bytes"]

    def corrupt(self, at, data=None):
        changed = bytearray(self.data if data is None else data)
        changed[at] ^= 1
        self.write(self.path(self.set_id), bytes(changed))
        return bytes(changed)

    def test_bytes_and_length_equal_the_file_in_small_drained_pieces(self):
        writer = _HeadWriter()
        self.assertEqual(self.download(self.set_id, store=self.fresh(), writer=writer),
                         self.data)
        self.assertEqual(writer.head, _head(len(self.data)))
        self.assertTrue(all(len(piece) <= 1024 for piece in writer.pieces))
        self.assertEqual(writer.drains, len(writer.pieces))
        self.assertEqual(self.store.readers(PID), 0)

    def test_a_changed_interior_byte_withholds_the_trailer_and_damages_the_set(self):
        for at in (0, self.body_bytes // 2, self.body_bytes - 1):
            with self.subTest(at=at):
                self.corrupt(at)
                store = self.fresh()
                self.assertEqual(self.states(store)[self.set_id], "ok")
                writer = _HeadWriter()
                self.log.reset_mock()
                error = self.refused("set_damaged", store.send_set, writer, PID, FP,
                                     self.set_id, _head)
                self.assertEqual(error.set_id, self.set_id)
                # One head, the body, never the trailer.
                self.assertEqual(writer.head, _head(len(self.data)))
                self.assertEqual(len(writer.body), self.body_bytes)
                self.assertNotIn(b'"summary"', writer.body)
                self.assertEqual(self.log.call_args[0][0], "ERROR")
                self.assertEqual(store.readers(PID), 0)
                generation = store.generation(PID)
                self.assertEqual(self.states(store)[self.set_id], "damaged")
                # Refused before the head from now on, and still deletable.
                writer = _HeadWriter()
                self.refused("set_damaged", store.send_set, writer, PID, FP, self.set_id,
                             _head)
                self.assertIsNone(writer.head)
                self.assertEqual(store.generation(PID), generation)
                self.write(self.path(self.set_id), self.data)

    def test_a_size_that_differs_from_the_summary_is_damage_before_the_head(self):
        store = self.fresh()
        self.sets(store)
        self.write(self.path(self.set_id), self.data + b" ")
        writer = _HeadWriter()
        self.refused("set_damaged", store.send_set, writer, PID, FP, self.set_id, _head)
        self.assertIsNone(writer.head)
        self.assertEqual(self.states(store)[self.set_id], "damaged")
        self.delete(self.set_id, store=store)
        self.assertEqual(self.files(), [])

    def test_a_file_shorter_than_its_size_is_damage_without_the_trailer(self):
        real_open = builtins.open

        class Short:
            def __init__(self, handle):
                self.handle = handle

            def read(self, size=-1):
                return b"" if self.handle.tell() >= 2048 else self.handle.read(size)

            def __getattr__(self, name):
                return getattr(self.handle, name)

        store = self.fresh()
        self.sets(store)
        writer = _HeadWriter()
        with mock.patch("builtins.open", lambda *a, **k: Short(real_open(*a, **k))):
            self.refused("set_damaged", store.send_set, writer, PID, FP, self.set_id, _head)
        self.assertEqual(writer.body, self.data[:2048])
        self.assertEqual(store.readers(PID), 0)

    def test_disconnect_cancellation_and_io_errors_release_the_reader(self):
        real_open = builtins.open

        class Failing:
            def __init__(self, handle):
                self.handle = handle

            def read(self, size=-1):
                if self.handle.tell() >= 3072:
                    raise OSError(5, "io")
                return self.handle.read(size)

            def __getattr__(self, name):
                return getattr(self.handle, name)

        store = self.fresh()
        cases = [("disconnect", OSError, lambda: run(store.send_set(
                      _HeadWriter(3, OSError(104, "reset")), PID, FP, self.set_id, _head))),
                 ("memory", MemoryError, lambda: run(store.send_set(
                      _HeadWriter(2, MemoryError()), PID, FP, self.set_id, _head))),
                 ("read error", OSError, lambda: self._with(
                     mock.patch("builtins.open", lambda *a, **k: Failing(real_open(*a, **k))),
                     lambda: run(store.send_set(_HeadWriter(), PID, FP, self.set_id, _head))))]
        for label, error, call in cases:
            with self.subTest(label):
                with self.assertRaises(error):
                    call()
                self.assertEqual(store.readers(PID), 0)

        async def cancelled():
            held = asyncio.Event()

            class Held(_HeadWriter):
                async def drain(self):
                    held.set()
                    await asyncio.Event().wait()

            task = asyncio.ensure_future(store.send_set(Held(), PID, FP, self.set_id, _head))
            await held.wait()
            self.assertEqual(store.readers(PID), 1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        run(cancelled())
        self.assertEqual(store.readers(PID), 0)
        self.assertEqual(self.states(store)[self.set_id], "ok")
        self.delete(self.set_id, store=store)

    @staticmethod
    def _with(patch, call):
        with patch:
            return call()

    def test_deletes_are_busy_while_a_download_is_open(self):
        store = self.fresh()
        other = self.add(make_package(targets=3), store=store)["set_id"]

        async def scenario():
            held = asyncio.Event()
            release = asyncio.Event()

            class Held(_HeadWriter):
                async def drain(self):
                    held.set()
                    await release.wait()

            writer = Held()
            task = asyncio.ensure_future(store.send_set(writer, PID, FP, self.set_id, _head))
            await held.wait()
            for set_id in (self.set_id, other):
                with self.assertRaises(stakeout.StakeoutError) as caught:
                    await store.delete_set(PID, FP, set_id, 0)
                self.assertEqual(caught.exception.code, "storage_busy")
            # Imports never touch existing files and go on.
            await store.import_package(compact(make_package(targets=5)), self.check,
                                       self.ok)
            release.set()
            await task
            return writer

        self.assertEqual(run(scenario()).body, self.data)
        self.delete(other, store=store)
        self.delete(self.set_id, store=store)
        self.assertEqual(len(self.files()), 1)

    def test_open_errors_before_the_head(self):
        for label, error, code in (("gone", OSError(2, "gone"), "set_not_found"),
                                   ("io", OSError(5, "io"), "stakeout_read_failed")):
            with self.subTest(label):
                store = self.fresh()
                self.sets(store)
                generation = store.generation(PID)
                writer = _HeadWriter()
                reading = lambda path, mode: path.endswith(".json")  # Intentional local callable fixture.
                with mock.patch("builtins.open", _failing_open(reading, error)):
                    self.refused(code, store.send_set, writer, PID, FP, self.set_id, _head)
                self.assertIsNone(writer.head)
                self.assertEqual(store.readers(PID), 0)
                self.assertNotIn(PID, store._cache)
                self.assertGreater(store.generation(PID), generation)
        with mock.patch("builtins.open", side_effect=MemoryError):
            with self.assertRaises(MemoryError):
                run(self.store.send_set(_HeadWriter(), PID, FP, self.set_id, _head))
        self.assertEqual(self.store.readers(PID), 0)

    def test_damaged_and_incomplete_sets_are_refused_before_the_head(self):
        self.write(self.path(SAMPLE_SET_ID) + ".tmp", b"x")
        self.write(self.path("so-00000001"), b"x" * 5000)
        store = self.fresh()
        for set_id in (SAMPLE_SET_ID, "so-00000001"):
            writer = _HeadWriter()
            error = self.refused("set_damaged", store.send_set, writer, PID, FP, set_id,
                                 _head)
            self.assertEqual(error.status, "409 Conflict")
            self.assertIsNone(writer.head)
        self.refused("set_not_found", store.send_set, _HeadWriter(), PID, FP,
                     "so-00000002", _head)
        self.assertEqual(store.readers(PID), 0)

    def test_check_project_runs_after_the_lookup(self):
        store = self.fresh()
        self.refused("project_not_found", store.send_set, _HeadWriter(), PID, FP,
                     self.set_id, _head, lambda pid: FP + 1)
        self.assertEqual(store.readers(PID), 0)

    def test_a_read_error_after_the_head_drops_the_cached_listing(self):
        real_open = builtins.open

        class Failing:
            def __init__(self, handle):
                self.handle = handle

            def read(self, size=-1):
                if self.handle.tell() >= 2048:
                    raise OSError(5, "io")
                return self.handle.read(size)

            def __getattr__(self, name):
                return getattr(self.handle, name)

        store = self.fresh()
        self.assertEqual(self.states(store)[self.set_id], "ok")
        generation = store.generation(PID)
        writer = _HeadWriter()
        with mock.patch("builtins.open", lambda *a, **k: Failing(real_open(*a, **k))):
            with self.assertRaises(OSError):
                run(store.send_set(writer, PID, FP, self.set_id, _head))
        self.assertIsNotNone(writer.head)
        self.assertNotIn(PID, store._cache)
        self.assertGreater(store.generation(PID), generation)
        # No damage: the next download reads the file again.
        self.assertEqual(self.states(store)[self.set_id], "ok")
        self.assertEqual(self.download(self.set_id, store=store), self.data)

    def test_a_damage_mark_goes_with_the_file(self):
        # The download marks the set damaged; a delete that removes the file
        # but not a .tmp beside it fails, and an intact import of the same
        # set must then list "ok" (cached and listed again).
        self.corrupt(5)
        store = self.fresh()
        self.refused("set_damaged", store.send_set, _HeadWriter(), PID, FP, self.set_id,
                     _head)
        self.write(self.path(self.set_id) + ".tmp", b"x")
        real_remove = os.remove

        def remove(path):
            if path.endswith(".tmp"):
                raise OSError(5, "io")
            real_remove(path)

        with mock.patch.object(stakeout.os, "remove", remove):
            self.refused("stakeout_delete_failed", store.delete_set, PID, FP, self.set_id, 0)
        self.assertNotIn(self.path(self.set_id), store._damaged)
        self.assertEqual(self.sets(store)[0]["state"], "incomplete")
        self.add(make_package(targets=64), store=store)
        self.assertEqual(self.read(self.path(self.set_id)), self.data)
        self.assertEqual(self.states(store)[self.set_id], "ok")
        self.assertEqual([s["state"] for s in self.sets(store)], ["ok"])
        store.invalidate(PID)
        self.assertEqual([s["state"] for s in self.sets(store)], ["ok"])
        self.assertEqual(self.download(self.set_id, store=store), self.data)

    def test_a_damage_mark_is_dropped_when_a_listing_finds_no_file(self):
        self.corrupt(5)
        store = self.fresh()
        self.refused("set_damaged", store.send_set, _HeadWriter(), PID, FP, self.set_id,
                     _head)
        os.remove(self.path(self.set_id))
        store.invalidate(PID)
        self.assertEqual(self.sets(store), [])
        self.assertEqual(store._damaged, set())

    def test_a_commit_drops_a_damage_mark_of_its_path(self):
        os.remove(self.path(self.set_id))
        store = self.fresh()
        # A stale mark that no listing has seen yet (set before the commit).
        real_store = stakeout._store_set_file

        async def store_set_file(path, *args, **kwargs):
            summary = await real_store(path, *args, **kwargs)
            store._damaged.add(path)
            return summary

        with mock.patch.object(stakeout, "_store_set_file", store_set_file):
            self.add(make_package(targets=64), store=store)
        self.assertEqual(store._damaged, set())
        self.assertEqual(self.states(store)[self.set_id], "ok")
