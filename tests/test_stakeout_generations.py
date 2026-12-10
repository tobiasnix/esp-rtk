# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    PID,
    SAMPLE_SET_ID,
    _Gate,
    _HeadWriter,
    _StoreCase,
    _head,
    canonical_set_id,
    compact,
    make_package,
    run
)
import asyncio
import os
from unittest import mock
import stakeout

class TestGenerations(_StoreCase):
    """A listing that ran beside a change never publishes a stale result (C2)."""

    def suspended_listing(self, during):
        """A cold listing held at its first yield while during() runs."""
        async def scenario():
            gate = _Gate(self)
            listing = asyncio.ensure_future(self.store.sets(PID, FP))
            await gate.reached.wait()
            await during()
            gate.opened.set()
            return await listing
        return run(scenario())

    def test_a_suspended_listing_cannot_resurrect_a_deleted_set(self):
        a, b = self.add()["set_id"], self.add(make_package(targets=3))["set_id"]
        self.store = self.fresh()

        async def delete():
            await self.store.delete_set(PID, FP, a, 0)

        listed = self.suspended_listing(delete)
        self.assertEqual([s["set_id"] for s in listed], [b])
        self.assertEqual([s["set_id"] for s in self.sets()], [b])

    def test_a_suspended_listing_cannot_hide_a_new_set(self):
        a = self.add()["set_id"]
        self.add(make_package(targets=7))
        self.store = self.fresh()
        added = []

        async def import_one():
            added.append((await self.store.import_package(
                compact(make_package(targets=3)), self.check, self.ok))["set_id"])

        listed = self.suspended_listing(import_one)
        self.assertIn(added[0], [s["set_id"] for s in listed])
        self.assertIn(a, [s["set_id"] for s in listed])
        self.assertEqual(len(self.sets()), 3)

    def test_a_suspended_listing_cannot_turn_a_damaged_set_back_to_ok(self):
        self.add()
        self.add(make_package(targets=3))
        data = bytearray(self.read(self.path()))
        data[10] ^= 1
        self.write(self.path(), bytes(data))
        self.store = self.fresh()

        async def download():
            with self.assertRaises(stakeout.StakeoutError) as caught:
                await self.store.send_set(_HeadWriter(), PID, FP, SAMPLE_SET_ID, _head)
            self.assertEqual(caught.exception.code, "set_damaged")

        listed = self.suspended_listing(download)
        self.assertEqual({s["set_id"]: s["state"] for s in listed}[SAMPLE_SET_ID],
                         "damaged")
        self.assertEqual(self.states(self.store)[SAMPLE_SET_ID], "damaged")

    def test_a_stale_listing_is_repeated_once_then_busy(self):
        self.add()
        real_load = stakeout.TargetStore._load
        for changes, listings in ((1, 2), (2, 2)):
            with self.subTest(changes=changes):
                calls = []

                async def changing(store, project_id, meter):
                    calls.append(1)
                    entries = await real_load(store, project_id, meter)
                    if len(calls) <= changes:
                        store._changed(project_id)
                    return entries

                store = self.fresh()
                with mock.patch.object(stakeout.TargetStore, "_load", changing):
                    if changes == 1:
                        self.assertEqual(len(self.sets(store)), 1)
                        self.assertIn(PID, store._cache)
                    else:
                        error = self.refused("stakeout_busy", store.sets, PID, FP)
                        self.assertEqual(error.status, "503 Service Unavailable")
                        self.assertNotIn(PID, store._cache)
                self.assertEqual(len(calls), listings)

    def test_a_cold_delete_that_suspends_while_a_download_starts_is_busy(self):
        self.add(make_package(targets=64))
        set_id = canonical_set_id(make_package(targets=64))
        self.store = self.fresh()

        async def scenario():
            gate = _Gate(self)
            held = asyncio.Event()
            release = asyncio.Event()

            class Held(_HeadWriter):
                async def drain(self):
                    held.set()
                    await release.wait()

            deleting = asyncio.ensure_future(self.store.delete_set(PID, FP, set_id, 0))
            await gate.reached.wait()
            writer = Held()
            download = asyncio.ensure_future(self.store.send_set(writer, PID, FP, set_id,
                                                                 _head))
            await held.wait()
            self.assertEqual(self.store.readers(PID), 1)
            gate.opened.set()
            with self.assertRaises(stakeout.StakeoutError) as caught:
                await deleting
            release.set()
            await download
            return caught.exception, writer

        error, writer = run(scenario())
        self.assertEqual((error.code, error.status), ("storage_busy", "409 Conflict"))
        self.assertIn("download", error.message)
        self.assertEqual(writer.body, self.read(self.path(set_id)))
        self.assertEqual(self.store.readers(PID), 0)
        self.delete(set_id)
        self.assertEqual(self.files(), [])

    def test_a_stalled_download_ends_at_its_drain_timeout_and_releases_the_reader(self):
        # A vanished client must not keep the reader (and so block deletes of
        # the project) for the lifetime of the TCP connection.
        self.add()
        requested = []
        real_wait_for = asyncio.wait_for

        def wait_for(awaitable, timeout):
            requested.append(timeout)
            return real_wait_for(awaitable, 0.01)

        class Stalled(_HeadWriter):
            async def drain(self):
                if not self.drains:
                    await asyncio.sleep(0.2)
                self.drains += 1

        writer = Stalled()
        with mock.patch.object(stakeout.asyncio, "wait_for", wait_for):
            with self.assertRaises(asyncio.TimeoutError):
                run(self.store.send_set(writer, PID, FP, SAMPLE_SET_ID, _head))
        self.assertEqual(requested, [10])
        self.assertEqual(len(writer.pieces), 1)
        self.assertEqual(self.store.readers(PID), 0)
        self.delete()
        self.assertEqual(self.files(), [])

    def test_a_delete_can_never_land_between_lookup_and_reader_registration(self):
        self.add(make_package(targets=64))
        set_id = canonical_set_id(make_package(targets=64))
        data = self.read(self.path(set_id))
        tried = 0
        while True:
            tried += 1
            with self.subTest(pause=tried):
                if not os.path.exists(self.path(set_id)):
                    self.write(self.path(set_id), data)
                store = self.fresh()
                outcome = {}
                real_pause = stakeout._pause
                count = [0]

                async def pause(meter):
                    count[0] += 1
                    if count[0] == tried:
                        try:
                            await store.delete_set(PID, FP, set_id, 0)
                            outcome["delete"] = "deleted"
                        except stakeout.StakeoutError as error:
                            outcome["delete"] = error.code
                    await real_pause(meter)

                writer = _HeadWriter()
                with mock.patch.object(stakeout, "_pause", pause):
                    try:
                        run(store.send_set(writer, PID, FP, set_id, _head))
                        outcome["download"] = "sent"
                    except stakeout.StakeoutError as error:
                        outcome["download"] = error.code
                if "delete" not in outcome:
                    break
                if outcome["delete"] == "deleted":
                    # Before the registration: nothing was sent.
                    self.assertEqual(outcome["download"], "set_not_found")
                    self.assertIsNone(writer.head)
                else:
                    self.assertEqual(outcome, {"delete": "storage_busy",
                                               "download": "sent"})
                    self.assertEqual(writer.body, data)
                self.assertEqual(store.readers(PID), 0)
        self.assertGreater(tried, 10)
