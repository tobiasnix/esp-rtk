# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    PID,
    SAMPLE_SET_ID,
    _LockCase,
    _Survey,
    _nth,
    _writes_and_pauses,
    compact,
    make_package,
    run,
    sample_package
)
import os
import unittest
from unittest import mock
import stakeout

class TestErrorExtras(unittest.TestCase):
    def test_extra_fields_join_the_envelope(self):
        error = stakeout.StakeoutError(
            "not_ready", "m", "409 Conflict", path="p", set_id=SAMPLE_SET_ID,
            extra={"state": "fine", "reasons": ["outside_tolerance"], "error": "x",
                   "message": "y", "path": "q", "set_id": "z"})
        self.assertEqual(error.payload(), {
            "error": "not_ready", "message": "m", "path": "p", "set_id": SAMPLE_SET_ID,
            "state": "fine", "reasons": ["outside_tolerance"]})
        self.assertEqual(stakeout.StakeoutError("not_ready", "m", "409 Conflict",
                                                extra={"gen": 0}).payload(),
                         {"error": "not_ready", "message": "m", "gen": 0})
        self.assertEqual(stakeout.StakeoutError("invalid_request", "m").payload(),
                         {"error": "invalid_request", "message": "m"})

    def test_the_uncertain_write_error(self):
        error = stakeout.write_uncertain_error()
        self.assertEqual((error.code, error.status),
                         ("stakeout_write_uncertain", "503 Service Unavailable"))
        self.assertEqual(error.message,
                         "A stakeout change may not be stored; restart the device.")
        self.assertEqual(error.payload(), {"error": "stakeout_write_uncertain",
                                           "message": error.message})


class TestMutationLock(_LockCase):
    def test_one_lock_for_every_set_change(self):
        self.add()
        before = self.snapshot()
        store = self.store

        async def refused(call):
            with self.assertRaises(stakeout.StakeoutError) as caught:
                await call()
            self.assertEqual((caught.exception.code, caught.exception.status),
                             ("storage_busy", "409 Conflict"))

        async def nested():
            async with store.mutation():
                pass

        async def begin():
            store.begin_project_delete(PID)

        async def scenario():
            async with store.mutation():
                self.assertIs(store.busy, True)
                await refused(lambda: store.import_package(
                    compact(make_package(targets=3)), self.check, self.ok))
                await refused(lambda: store.delete_set(PID, FP, SAMPLE_SET_ID, 0,
                                                       on_remove=lambda *args: None))
                await refused(nested)
                await refused(begin)
                self.assertIs(store.busy, True)
            self.assertIs(store.busy, False)
            with self.assertRaises(RuntimeError):
                async with store.mutation():
                    raise RuntimeError("inside")
            self.assertIs(store.busy, False)
            async with store.mutation(write=False):
                self.assertIs(store.busy, True)
            self.assertIs(store.busy, False)

        run(scenario())
        self.assertEqual(self.snapshot(), before)
        self.add(make_package(targets=3))
        self.assertEqual(self.delete(), "done")
        self.assertEqual(len(self.sets()), 1)

    def test_uncertain_refuses_every_write_lock(self):
        self.add()
        before = self.snapshot()
        listed = self.sets()
        store = self.store
        store.uncertain = "test"

        async def enter():
            async with store.mutation():
                raise AssertionError("entered")

        calls = (
            ("mutation", enter),
            ("import", lambda: store.import_package(
                compact(make_package(targets=3)), self.check, self.ok)),
            ("delete", lambda: store.delete_set(PID, FP, SAMPLE_SET_ID, 0,
                                                on_remove=lambda *args: None)),
            ("legacy delete", lambda: store.delete_set(PID, FP, SAMPLE_SET_ID, 0)),
        )
        for busy in (False, True):
            for label, call in calls:
                with self.subTest(label, busy=busy):
                    store.busy = busy
                    error = self.refused("stakeout_write_uncertain", call)
                    self.assertEqual(error.status, "503 Service Unavailable")
                    self.assertIn("restart", error.message)
                    self.assertIs(store.busy, busy)
        store.busy = False
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.sets(), listed)

        async def read():
            async with store.mutation(write=False):
                self.assertIs(store.busy, True)

        run(read())
        self.assertIs(store.busy, False)
        self.assertEqual(store.uncertain, "test")
        self.assertIs(store.begin_project_delete(PID), True)
        self.assertEqual(run(store.finish_project_delete(PID)), "done")
        self.assertIsNone(self.fresh().uncertain)
        self.assertIsNone(stakeout.TargetStore(self.root).uncertain)


class TestDeleteSetCommit(_LockCase):
    def setUp(self):
        super().setUp()
        data = self.stored_sample()
        self.write(self.path(), data)
        self.write(self.path() + ".tmp", data[:100])
        self.store = self.fresh()
        self.stamp = self.imported_at()

    def test_commit_comes_first_and_files_follow_in_steps(self):
        name = SAMPLE_SET_ID + ".json"
        with _writes_and_pauses() as events:
            async def prepare(project_id):
                events.append(("prepare", project_id))

            def count(project_id, set_id):
                events.append(("count", project_id, set_id))
                return 0

            def check(project_id):
                events.append(("check", project_id))
                return FP

            def on_remove(project_id, set_id, imported_at):
                events.append(("on_remove", project_id, set_id, imported_at,
                               os.path.exists(self.path())))

            result = self.delete(check_project=check, prepare=prepare, count=count,
                                 on_remove=on_remove)
        self.assertEqual(result, "done")
        self.assertEqual(events, [
            ("prepare", PID), ("count", PID, SAMPLE_SET_ID), ("check", PID),
            ("on_remove", PID, SAMPLE_SET_ID, self.stamp, True), ("sleep",),
            ("remove", name), ("sleep",), ("remove", name + ".tmp"), ("sleep",)])
        self.assert_paced(events[4:])
        self.assertEqual(self.files(), [])
        self.assertEqual(self.sets(), [])
        self.assertEqual(self.sets(self.fresh()), [])
        self.assertIs(self.store.remnants(PID), False)
        self.assertEqual(self.store.removed, {PID: {SAMPLE_SET_ID: self.stamp}})
        self.assertIs(self.store.busy, False)

    def test_count_replaces_the_confirmed_count(self):
        commits = []

        def on_remove(*args):
            commits.append(args)

        before = self.snapshot()
        error = self.refused("confirmed_changed", self.store.delete_set, PID, FP,
                             SAMPLE_SET_ID, 0, count=lambda pid, set_id: 2,
                             on_remove=on_remove)
        self.assertEqual((error.status, error.set_id), ("409 Conflict", SAMPLE_SET_ID))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(commits, [])
        self.assertIs(self.store.busy, False)
        self.assertEqual(run(self.store.delete_set(
            PID, FP, SAMPLE_SET_ID, 2, count=lambda pid, set_id: 2,
            on_remove=on_remove)), "done")
        self.assertEqual(commits, [(PID, SAMPLE_SET_ID, self.stamp)])
        self.assertEqual(self.files(), [])

    def test_commit_refusal_keeps_everything(self):
        before = self.snapshot()
        listed = self.sets()
        for error in (stakeout.StakeoutError("storage_reserve", "No flash.",
                                             "507 Insufficient Storage"),
                      stakeout.write_uncertain_error()):
            with self.subTest(error.code):
                def on_remove(*args):
                    raise error

                with _writes_and_pauses() as events:
                    with self.assertRaises(stakeout.StakeoutError) as caught:
                        run(self.store.delete_set(PID, FP, SAMPLE_SET_ID, 0,
                                                  on_remove=on_remove))
                self.assertIs(caught.exception, error)
                self.assertEqual([event for event in events if event[0] != "sleep"], [])
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(self.sets(), listed)
                self.assertEqual(self.sets(self.fresh()), listed)
                self.assertEqual(self.store.removed, {})
                self.assertIs(self.store.remnants(PID), False)
                self.assertIs(self.store.busy, False)

    def test_failed_removal_after_the_commit_is_pending(self):
        with mock.patch.object(stakeout.os, "remove", side_effect=OSError(5, "io")):
            result = self.delete(on_remove=lambda *args: None)
        self.assertEqual(result, "pending")
        self.assertTrue(self.warned())
        self.assertEqual(self.sets(), [])
        self.assertEqual(self.files(), [self.name(), self.name() + ".tmp"])
        self.assertIs(self.store.remnants(PID), True)
        self.assertIs(self.store.busy, False)
        self.assertIs(self.locked_clear(), True)
        self.assertEqual(self.files(), [])
        self.assertIs(self.store.remnants(PID), False)
        self.assertEqual(self.sets(), [])

    def test_without_on_remove_the_removal_is_the_commit(self):
        listed = self.sets()
        with mock.patch.object(stakeout.os, "remove", side_effect=OSError(5, "io")):
            error = self.refused("stakeout_delete_failed", self.store.delete_set, PID, FP,
                                 SAMPLE_SET_ID, 0)
        self.assertEqual(error.status, "507 Insufficient Storage")
        self.assertEqual(self.sets(), listed)
        self.assertEqual(self.files(), [self.name(), self.name() + ".tmp"])
        self.assertEqual(self.store.removed, {})
        self.assertIs(self.store.remnants(PID), False)
        self.assertEqual(self.delete(), "done")
        self.assertEqual(self.files(), [])


class TestRemnants(_LockCase):
    def test_remnant_is_hidden_after_a_restart(self):
        self.add()
        other = self.add(make_package(targets=3))["set_id"]
        stamp = self.imported_at()
        store = self.fresh()
        store.note_removed(PID, {SAMPLE_SET_ID: stamp})
        listed = self.sets(store)
        self.assertEqual([summary["set_id"] for summary in listed], [other])
        self.assertEqual(sum(summary["targets"] for summary in listed), 3)
        self.assertIs(store.remnants(PID), True)
        self.refused("set_not_found", store.find_target, PID, FP, SAMPLE_SET_ID + "/1/1")
        self.refused("set_not_found", store.delete_set, PID, FP, SAMPLE_SET_ID, 0)
        self.assertIn(self.name(), self.files())
        # A marker of another import of the same set does not hide it.
        store = self.fresh()
        store.note_removed(PID, {SAMPLE_SET_ID: stamp - 1})
        self.assertEqual(len(self.sets(store)), 2)
        self.assertIs(store.remnants(PID), False)
        # Changed markers invalidate a warm listing; the same ones do not.
        generation = store.generation(PID)
        store.note_removed(PID, {SAMPLE_SET_ID: stamp - 1})
        self.assertEqual(store.generation(PID), generation)
        store.note_removed(PID, {SAMPLE_SET_ID: stamp})
        self.assertGreater(store.generation(PID), generation)
        self.assertEqual(len(self.sets(store)), 1)
        store.note_removed(PID, {})
        self.assertEqual(len(self.sets(store)), 2)

    def test_a_null_marker_hides_only_a_damaged_file_of_its_set(self):
        self.add()
        other = self.add(make_package(targets=3))["set_id"]
        store = self.fresh()
        store.note_removed(PID, {SAMPLE_SET_ID: None})
        self.assertEqual(len(self.sets(store)), 2)
        self.assertIs(store.remnants(PID), False)
        data = bytearray(self.read(self.path()))
        data[-10] ^= 1
        self.write(self.path(), bytes(data))
        store = self.fresh()
        self.assertEqual(self.states(store)[SAMPLE_SET_ID], "damaged")
        store.note_removed(PID, {SAMPLE_SET_ID: None})
        self.assertEqual([summary["set_id"] for summary in self.sets(store)], [other])
        self.assertIs(store.remnants(PID), True)
        # A marker with a time keeps a damaged file visible (it may be a new import).
        store = self.fresh()
        store.note_removed(PID, {SAMPLE_SET_ID: 5})
        self.assertEqual(self.states(store)[SAMPLE_SET_ID], "damaged")
        # A lone .tmp of a removed set is a remnant too.
        os.rename(self.path(), self.path() + ".tmp")
        store = self.fresh()
        self.assertEqual(self.states(store)[SAMPLE_SET_ID], "incomplete")
        store.note_removed(PID, {SAMPLE_SET_ID: 5})
        self.assertEqual([summary["set_id"] for summary in self.sets(store)], [other])
        self.assertIs(self.locked_clear(store), True)
        self.assertEqual(self.files(), [self.name(other)])

    def test_reimport_after_removal_is_fresh(self):
        self.add()
        stamp = self.imported_at()
        store = self.fresh()
        store.note_removed(PID, {SAMPLE_SET_ID: stamp})
        prepared = []

        def prepare(project_id):
            prepared.append(project_id)
            return store.clear_removed(project_id)

        with mock.patch.object(stakeout, "now_seconds", return_value=stamp):
            answer = self.add(store=store, prepare=prepare)
        self.assertEqual(prepared, [PID])
        self.assertEqual(answer["set_id"], SAMPLE_SET_ID)
        self.assertIs(store.remnants(PID), False)
        self.assertEqual(self.imported_at(store), stamp + 1)
        self.assertEqual(self.imported_at(self.fresh()), stamp + 1)
        restarted = self.fresh()
        restarted.note_removed(PID, {SAMPLE_SET_ID: stamp})
        self.assertEqual(self.imported_at(restarted), stamp + 1)

    def test_reimport_of_a_removed_incomplete_set_is_no_remnant(self):
        # A failed cleanup leaves the absent .json of a removed incomplete set
        # among the remnants; a reimport of that set must take it out again.
        self.add()
        other = self.add(make_package())["set_id"]
        self.assertLess(SAMPLE_SET_ID, other)
        os.rename(self.path(other), self.path(other) + ".tmp")
        store = self.fresh()
        self.assertEqual(self.states(store)[other], "incomplete")
        with mock.patch.object(stakeout.os, "remove", side_effect=OSError(5, "io")):
            self.assertEqual(self.delete(store=store, on_remove=lambda *args: None),
                             "pending")
        with _writes_and_pauses(_nth("remove", 1, OSError(5, "io"))):
            self.assertEqual(self.delete(other, store=store,
                                         on_remove=lambda *args: None), "pending")
        self.assertEqual(self.add(make_package(), store=store)["set_id"], other)
        self.assertIs(self.locked_clear(store), True)
        self.assertEqual(self.files(), [self.name(other)])
        self.assertEqual([summary["set_id"] for summary in self.sets(store)], [other])
        self.assertEqual(self.states(), {other: "ok"})

    def test_prepare_runs_after_the_project_check_and_before_the_listing(self):
        calls = []
        store = self.fresh()

        def check(project_id):
            calls.append(("check", PID in store._cache))
            return FP

        async def prepare(project_id):
            calls.append(("prepare", PID in store._cache))

        self.add(store=store, check=check, prepare=prepare)
        self.assertEqual(calls[:2], [("check", False), ("prepare", False)])

    def test_clearing_paces_every_file_and_keeps_failures(self):
        self.add()
        store = self.fresh()
        store.note_removed(PID, {SAMPLE_SET_ID: self.imported_at()})
        self.write(self.path() + ".tmp", b"x")
        self.sets(store)
        for number, expected, left in ((1, ["remove", "sleep"],
                                        [self.name(), self.name() + ".tmp"]),
                                       (2, ["remove", "sleep", "remove", "sleep"],
                                        [self.name() + ".tmp"])):
            with self.subTest(failing=number):
                self.log.reset_mock()
                with _writes_and_pauses(_nth("remove", number,
                                             OSError(5, "io"))) as events:
                    self.assertIs(self.locked_clear(store), False)
                self.assertEqual([event[0] for event in events], expected)
                self.assertEqual(len(self.warned()), 1)
                self.assertEqual(self.files(), left)
                self.assertIs(store.remnants(PID), True)
                self.assertEqual(self.sets(store), [])
        with _writes_and_pauses() as events:
            self.assertIs(self.locked_clear(store), True)
        self.assertEqual(events, [("remove", SAMPLE_SET_ID + ".json.tmp"), ("sleep",)])
        self.assertEqual(self.files(), [])
        self.assertIs(store.remnants(PID), False)
        with _writes_and_pauses() as events:
            self.assertIs(self.locked_clear(store), True)
        self.assertEqual(events, [])
        # A listing error is a WARN and False, never raised.
        store = self.fresh()
        with mock.patch.object(stakeout.os, "ilistdir", side_effect=OSError(5, "io")):
            self.assertIs(self.locked_clear(store), False)
        self.assertIs(store.busy, False)


class TestHolds(_LockCase):
    def test_hold_blocks_deletes(self):
        self.add()
        self.store.hold(PID)
        self.assertEqual(self.store.readers(PID), 1)
        for on_remove in (None, lambda *args: None):
            error = self.refused("storage_busy", self.store.delete_set, PID, FP,
                                 SAMPLE_SET_ID, 0, on_remove=on_remove)
            self.assertIn("download", error.message)
        self.refused("storage_busy", self.store.begin_project_delete, PID)
        self.assertEqual(self.files(), [self.name()])
        self.assertIs(self.store.busy, False)
        # A hold of another project does not block.
        self.store.hold("project-b")
        self.store.release(PID)
        self.assertEqual(self.store.readers(PID), 0)
        self.assertEqual(self.delete(on_remove=lambda *args: None), "done")
        self.assertEqual(self.files(), [])

    def test_has_data(self):
        folder = os.path.join(self.root, PID)
        self.assertIs(self.store.has_data(PID), False)
        self.write(os.path.join(folder, "notes.txt"), b"x")
        self.write(os.path.join(folder, "progress.jsonl.foreign"), b"x")
        self.assertIs(self.store.has_data(PID), False)
        self.write(os.path.join(folder, "progress.jsonl"), b"{}\n")
        self.assertIs(self.store.has_data(PID), True)
        os.remove(os.path.join(folder, "progress.jsonl"))
        self.add()
        self.assertIs(self.store.has_data(PID), True)
        self.assertIs(self.store.has_data("../x"), False)
        self.assertIs(self.store.has_data("project-b"), False)


class TestClearPacing(_LockCase):
    def setUp(self):
        super().setUp()
        self.folder = os.path.join(self.root, "project-a.deleting")
        self.write(os.path.join(self.folder, "a.json"), b"x")
        self.write(os.path.join(self.folder, "progress.jsonl"), b"x")

    def clear(self, folder=None):
        return run(self.store._clear(folder or self.folder))

    def test_every_write_in_clear_is_followed_by_a_pause(self):
        with _writes_and_pauses() as events:
            self.assertIs(self.clear(), True)
        self.assertEqual([event[0] for event in events],
                         ["remove", "sleep", "remove", "sleep", "rmdir", "sleep"])
        self.assertEqual(sorted(event[1] for event in events if event[0] == "remove"),
                         ["a.json", "progress.jsonl"])
        self.assertFalse(os.path.exists(self.folder))
        self.assertEqual(self.warned(), [])

    def test_a_failure_is_followed_by_a_pause_too(self):
        cases = (("remove", 2, ["remove", "sleep", "remove", "sleep"]),
                 ("rmdir", 1, ["remove", "sleep", "remove", "sleep", "rmdir", "sleep"]))
        for kind, number, expected in cases:
            with self.subTest(kind):
                self.setUp()
                self.log.reset_mock()
                with _writes_and_pauses(_nth(kind, number, OSError(5, "io"))) as events:
                    self.assertIs(self.clear(), False)
                self.assertEqual([event[0] for event in events], expected)
                self.assertEqual(len(self.warned()), 1)
                self.assertTrue(os.path.isdir(self.folder))

    def test_a_missing_folder_writes_nothing(self):
        with _writes_and_pauses() as events:
            self.assertIs(self.clear(os.path.join(self.root, "none.deleting")), True)
        self.assertEqual(events, [])

    def test_two_folders_never_write_back_to_back(self):
        second = os.path.join(self.root, "project-b.deleting")
        self.write(os.path.join(second, "b.json"), b"x")
        self.write(os.path.join(second, "progress.jsonl"), b"x")
        with _writes_and_pauses() as events:
            run(self.store.reconcile_deletions(_Survey("project-live")))
        self.assertFalse(os.path.exists(self.folder))
        self.assertFalse(os.path.exists(second))
        self.assertEqual(len([event for event in events if event[0] != "sleep"]), 6)
        self.assert_paced(events)
        self.add(sample_package("project-c"))
        self.assertIs(self.store.begin_project_delete("project-c"), True)
        with _writes_and_pauses() as events:
            self.assertEqual(run(self.store.finish_project_delete("project-c")), "done")
        self.assertEqual([event[0] for event in events if event[0] != "sleep"],
                         ["remove", "rmdir"])
        self.assert_paced(events)
