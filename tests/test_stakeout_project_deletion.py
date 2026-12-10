# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    SAMPLE_SET_ID,
    _StoreCase,
    _Survey,
    make_package,
    run,
    sample_package
)
import os
import shutil
from unittest import mock
import stakeout

class TestProjectDeletion(_StoreCase):
    """Project deletion through a set-aside folder and the start-up hook (C6)."""

    def setUp(self):
        super().setUp()
        self.add(sample_package("project-a"))
        self.add(sample_package("project-ab"))
        self.write(os.path.join(self.root, "project-a", "notes.txt"), b"{}\n")
        self.write(os.path.join(self.root, "project-a", SAMPLE_SET_ID + ".json.tmp"), b"x")
        self.write(os.path.join(self.root, "readme.txt"), b"keep")
        self.kept = self.outside()
        self.folder = os.path.join(self.root, "project-a")
        self.aside = self.folder + ".deleting"

    def outside(self):
        """The files outside project-a and its set-aside folder, with their bytes."""
        return {name: data for name, data in self.snapshot().items()
                if name.split("/")[0] not in ("project-a", "project-a.deleting")}

    def assert_kept(self):
        """Everything outside project-a is byte for byte as before."""
        self.assertEqual(self.outside(), self.kept)
        self.assertEqual(len(self.kept), 2)

    def delete_project(self, project_id="project-a", store=None):
        store = store or self.store
        moved = store.begin_project_delete(project_id)
        return moved, run(store.finish_project_delete(project_id))

    def reconcile(self, *live, store=None):
        run((store or self.store).reconcile_deletions(_Survey(*live)))

    def test_a_deletion_removes_the_folder_and_nothing_else(self):
        self.sets(project_id="project-a")
        generation = self.store.generation("project-a")
        self.assertEqual(self.delete_project(), (True, "done"))
        self.assertFalse(os.path.exists(self.folder))
        self.assertFalse(os.path.exists(self.aside))
        self.assert_kept()
        self.assertNotIn("project-a", self.store._cache)
        self.assertGreater(self.store.generation("project-a"), generation)
        # The same ID again sees no old set.
        self.assertEqual(self.sets(project_id="project-a"), [])
        self.assertEqual(self.sets(self.fresh(), project_id="project-a"), [])
        self.assertEqual(len(self.sets(project_id="project-ab")), 1)

    def test_a_project_without_sets_changes_nothing(self):
        self.assertEqual(self.delete_project("project-none"), (False, "done"))
        self.assertFalse(os.path.exists(os.path.join(self.root, "project-none.deleting")))
        self.assertEqual(sorted(os.listdir(self.root)),
                         ["project-a", "project-ab", "readme.txt"])

    def test_the_folder_is_set_aside_by_one_rename_without_a_yield(self):
        with mock.patch.object(stakeout.asyncio, "sleep_ms",
                               side_effect=AssertionError("yield")):
            self.assertIs(self.store.begin_project_delete("project-a"), True)
        self.assertFalse(os.path.exists(self.folder))
        self.assertEqual(sorted(os.listdir(self.aside)),
                         sorted(["notes.txt", SAMPLE_SET_ID + ".json",
                                 SAMPLE_SET_ID + ".json.tmp"]))
        self.assert_kept()

    def test_refusals_change_nothing(self):
        before = self.snapshot()
        self.store.busy = True
        error = self.refused("storage_busy", self.store.begin_project_delete, "project-a")
        self.assertIn("change is running", error.message)
        self.store.busy = False
        self.store._readers["project-a"] = 1
        error = self.refused("storage_busy", self.store.begin_project_delete, "project-a")
        self.assertIn("download", error.message)
        self.store._readers["project-a"] = 0
        # An open download of another project does not block.
        self.store._readers["project-ab"] = 1
        os.makedirs(self.aside)
        error = self.refused("stakeout_cleanup_pending", self.store.begin_project_delete,
                             "project-a")
        self.assertEqual(error.status, "409 Conflict")
        os.rmdir(self.aside)
        self.store._blocked.add("project-a")
        error = self.refused("stakeout_recovery_pending", self.store.begin_project_delete,
                             "project-a")
        self.assertEqual(error.status, "409 Conflict")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(sorted(os.listdir(self.root)),
                         ["project-a", "project-ab", "readme.txt"])

    def test_check_project_delete_refuses_like_begin_without_renaming(self):
        before = self.snapshot()
        listing = sorted(os.listdir(self.root))

        def unchanged():
            self.assertEqual(self.snapshot(), before)
            self.assertEqual(sorted(os.listdir(self.root)), listing)

        self.store._blocked.add("project-a")
        error = self.refused("stakeout_recovery_pending", self.store.check_project_delete,
                             "project-a")
        self.assertEqual(error.status, "409 Conflict")
        unchanged()
        self.store._blocked.clear()
        self.store.busy = True
        error = self.refused("storage_busy", self.store.check_project_delete, "project-a")
        self.assertIn("change is running", error.message)
        self.store.busy = False
        unchanged()
        self.store._readers["project-a"] = 1
        error = self.refused("storage_busy", self.store.check_project_delete, "project-a")
        self.assertIn("download", error.message)
        self.store._readers["project-a"] = 0
        unchanged()
        os.makedirs(self.aside)
        error = self.refused("stakeout_cleanup_pending", self.store.check_project_delete,
                             "project-a")
        self.assertEqual(error.status, "409 Conflict")
        os.rmdir(self.aside)
        unchanged()
        # A free project ID passes and nothing is renamed; an invalid one is a no-op.
        with mock.patch.object(stakeout.os, "rename", side_effect=AssertionError("rename")):
            self.assertIsNone(self.store.check_project_delete("project-a"))
            self.assertIsNone(self.store.check_project_delete("project-none"))
            self.store._unresolved = True
            self.assertIsNone(self.store.check_project_delete("not a project id"))
            self.store._unresolved = False
        unchanged()
        self.assertEqual(self.delete_project(), (True, "done"))

    def test_a_failed_rename_is_507_with_nothing_changed(self):
        before = self.snapshot()
        with mock.patch.object(stakeout.os, "rename", side_effect=OSError(5, "io")):
            error = self.refused("stakeout_delete_failed", self.store.begin_project_delete,
                                 "project-a")
        self.assertEqual(error.status, "507 Insufficient Storage")
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.store._blocked, set())
        stat = os.stat

        def failing_stat(path, *args, **kwargs):
            if path.endswith(".deleting"):
                raise OSError(5, "io")
            return stat(path, *args, **kwargs)

        with mock.patch.object(stakeout.os, "stat", failing_stat), \
                mock.patch.object(stakeout.os, "rename", side_effect=AssertionError):
            self.refused("stakeout_delete_failed", self.store.begin_project_delete,
                         "project-a")
        self.assertEqual(self.snapshot(), before)

    def test_a_rename_that_moves_and_then_raises_counts(self):
        rename = os.rename

        def moved_then_raised(source, target):
            rename(source, target)
            raise OSError(5, "io")

        with mock.patch.object(stakeout.os, "rename", moved_then_raised):
            self.assertIs(self.store.begin_project_delete("project-a"), True)
        self.assertTrue(os.path.isdir(self.aside))
        self.assertEqual(self.store._blocked, set())

    def test_a_rename_whose_outcome_is_unknown_blocks_the_project(self):
        stat = os.stat
        failing = []

        def failing_stat(path, *args, **kwargs):
            if failing:
                raise OSError(5, "io")
            return stat(path, *args, **kwargs)

        def rename(source, target):
            failing.append(True)
            raise OSError(5, "io")

        with mock.patch.object(stakeout.os, "stat", failing_stat), \
                mock.patch.object(stakeout.os, "rename", rename):
            self.refused("stakeout_delete_failed", self.store.begin_project_delete,
                         "project-a")
        self.assertEqual(self.store._blocked, {"project-a"})
        self.assertEqual(self.log.call_args[0][0], "ERROR")

    def test_undo_puts_the_folder_back(self):
        before = self.snapshot()
        self.store.begin_project_delete("project-a")
        self.store.undo_project_delete("project-a")
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.exists(self.aside))
        self.assertEqual(self.store._blocked, set())
        self.assertEqual(len(self.sets(project_id="project-a")), 1)

    def test_a_failed_undo_blocks_the_project(self):
        self.store.begin_project_delete("project-a")
        self.log.reset_mock()
        with mock.patch.object(stakeout.os, "rename", side_effect=OSError(5, "io")):
            self.store.undo_project_delete("project-a")
        self.assertTrue(os.path.isdir(self.aside))
        self.assertEqual(self.store._blocked, {"project-a"})
        self.assertEqual(self.log.call_args[0][0], "ERROR")
        for status in ("409 Conflict", "503 Service Unavailable"):
            error = self.refused("stakeout_recovery_pending", self.store.refuse_blocked,
                                 "project-a", status)
            self.assertEqual(error.status, status)
        # Without a project: any blocked project refuses.
        self.refused("stakeout_recovery_pending", self.store.refuse_blocked)
        self.store.refuse_blocked("project-ab")
        self.store.refuse_blocked(None)
        self.fresh().refuse_blocked()

    def test_a_cleanup_failure_at_any_file_is_pending_and_the_next_start_finishes(self):
        names = sorted(os.listdir(self.folder))
        for index in range(len(names) + 1):
            with self.subTest(failing=index):
                if not os.path.exists(self.folder):
                    self.add(sample_package("project-a"))
                    self.write(os.path.join(self.folder, "notes.txt"), b"{}\n")
                    self.write(os.path.join(self.folder, SAMPLE_SET_ID + ".json.tmp"),
                               b"x")
                calls = []
                remove, rmdir = os.remove, os.rmdir

                def failing(real):
                    def call(path):
                        calls.append(path)
                        if len(calls) == index + 1:
                            raise OSError(5, "io")
                        real(path)
                    return call

                self.log.reset_mock()
                with mock.patch.object(stakeout.os, "remove", failing(remove)), \
                        mock.patch.object(stakeout.os, "rmdir", failing(rmdir)):
                    self.assertEqual(self.delete_project(), (True, "pending"))
                self.assertEqual(self.log.call_args[0][0], "WARN")
                self.assertTrue(os.path.isdir(self.aside))
                self.assertEqual(len(os.listdir(self.aside)), max(0, len(names) - index))
                self.assert_kept()
                # The next start removes the rest; the project is gone.
                self.reconcile("project-ab", store=self.fresh())
                self.assertFalse(os.path.exists(self.aside))
                self.assert_kept()

    def test_the_cleanup_yields_after_every_file(self):
        for number in range(6):
            self.write(os.path.join(self.folder, "extra-%d" % number), b"x")
        files = len(os.listdir(self.folder))
        sleeps = []
        real = stakeout.asyncio.sleep_ms

        async def sleep_ms(ms):
            sleeps.append(sorted(os.listdir(self.aside)) if os.path.exists(self.aside)
                          else None)
            await real(ms)

        self.store.begin_project_delete("project-a")
        with mock.patch.object(stakeout.asyncio, "sleep_ms", sleep_ms):
            self.assertEqual(run(self.store.finish_project_delete("project-a")), "done")
        # One pause per file and one after the folder's removal.
        self.assertEqual(len(sleeps), files + 1)
        self.assertEqual([len(names) for names in sleeps[:-1]],
                         list(range(files - 1, -1, -1)))
        self.assertIsNone(sleeps[-1])

    def test_a_deletion_forgets_damage_marks_of_the_project_only(self):
        self.store._damaged.update({self.path(project_id="project-a"),
                                    self.path(project_id="project-ab")})
        self.delete_project()
        self.assertEqual(self.store._damaged, {self.path(project_id="project-ab")})

    # --- start-up reconciliation -------------------------------------------

    def test_a_live_project_gets_its_folder_back(self):
        before = self.snapshot()
        self.store.begin_project_delete("project-a")
        store = self.fresh()
        self.reconcile("project-a", "project-ab", store=store)
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.exists(self.aside))
        self.assertEqual(store._blocked, set())
        self.assertEqual(self.download(store=store, project_id="project-a"),
                         before["project-a/%s.json" % SAMPLE_SET_ID])

    def test_an_absent_project_is_removed(self):
        self.store.begin_project_delete("project-a")
        store = self.fresh()
        self.reconcile("project-ab", store=store)
        self.assertFalse(os.path.exists(self.aside))
        self.assertFalse(os.path.exists(self.folder))
        self.assert_kept()
        self.assertEqual(store._blocked, set())

    def test_both_folders_stay_and_the_project_is_blocked(self):
        self.store.begin_project_delete("project-a")
        # Both folders can only come from outside the API.
        self.write(self.path(project_id="project-a"),
                   self.read(os.path.join(self.aside, SAMPLE_SET_ID + ".json")))
        before = self.snapshot()
        store = self.fresh()
        self.reconcile("project-a", "project-ab", store=store)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(os.path.isdir(self.aside))
        self.assertEqual(store._blocked, {"project-a"})
        self.assertEqual(self.log.call_args[0][0], "WARN")
        self.refused("stakeout_recovery_pending", store.refuse_blocked, "project-a")

    def test_errors_leave_the_folder(self):
        self.store.begin_project_delete("project-a")
        before = self.snapshot()
        cases = (("rename", "project-a", {"project-a"}),
                 ("stat", "project-a", {"project-a"}),
                 ("remove", None, set()), ("listdir", None, set()))
        for name, live, blocked in cases:
            with self.subTest(name):
                store = self.fresh()
                real = getattr(os, name)

                def failing(path, *args, **kwargs):
                    if ".deleting" in path or (name == "stat" and
                                               path.endswith("project-a")):
                        raise OSError(5, "io")
                    return real(path, *args, **kwargs)

                self.log.reset_mock()
                with mock.patch.object(stakeout.os, name, failing):
                    self.reconcile(*([live] if live else []), store=store)
                self.assertEqual(self.snapshot(), before)
                self.assertTrue(os.path.isdir(self.aside))
                self.assertEqual(store._blocked, blocked)
                self.assertEqual(self.log.call_args[0][0], "WARN")
        with mock.patch.object(stakeout.os, "listdir", side_effect=OSError(5, "io")):
            self.reconcile()
        self.assertEqual(self.snapshot(), before)

    def test_an_unlisted_root_blocks_every_project_until_the_next_start(self):
        self.store.begin_project_delete("project-a")
        before = self.snapshot()
        store = self.fresh()
        real = os.listdir

        def listdir(path):
            if path == self.root:
                raise OSError(5, "io")
            return real(path)

        with mock.patch.object(stakeout.os, "listdir", listdir):
            self.reconcile("project-a", "project-ab", store=store)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.log.call_args[0][0], "WARN")
        # Whether a live project's folder is set aside is unknown: archiving
        # any project could let the next start delete its sets.
        for project_id in ("project-a", "project-ab", "project-x", None):
            with self.subTest(project_id=project_id):
                error = self.refused("stakeout_recovery_pending", store.refuse_blocked,
                                     project_id)
                self.assertEqual(error.status, "409 Conflict")
        self.refused("stakeout_recovery_pending", store.refuse_blocked)
        self.refused("stakeout_recovery_pending", store.begin_project_delete, "project-ab")
        self.assertEqual(self.snapshot(), before)
        # The next start lists the root: the folder is back, its sets intact.
        store = self.fresh()
        self.reconcile("project-a", "project-ab", store=store)
        store.refuse_blocked()
        self.assertFalse(os.path.exists(self.aside))
        self.assertEqual(self.snapshot(), {
            name.replace("project-a.deleting/", "project-a/", 1): data
            for name, data in before.items()})
        self.assertEqual([item["state"] for item in self.sets(store, project_id="project-a")],
                         ["ok"])

    def test_only_set_aside_folders_are_touched(self):
        # Plain folders of projects that are not live (archived, for
        # instance) are never swept; invalid names are ignored.
        os.makedirs(os.path.join(self.root, "bad.id.deleting"))
        os.makedirs(os.path.join(self.root, ".deleting"))
        before = self.snapshot()
        with self.immutable_patches():
            self.reconcile()
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(os.path.isdir(os.path.join(self.root, "bad.id.deleting")))
        shutil.rmtree(self.root)
        store = self.fresh()
        self.reconcile(store=store)
        self.assertFalse(os.path.exists(self.root))
        # A missing root has nothing set aside: no project is blocked.
        store.refuse_blocked()

    def test_a_set_aside_name_that_is_not_a_folder_is_left_alone(self):
        # A file called "<project_id>.deleting" is no set-aside folder: it is
        # neither removed (project gone) nor renamed (project live) nor blocking.
        for name, live in (("project-x.deleting", ()), ("project-a.deleting", ("project-a",))):
            with self.subTest(name=name):
                self.write(os.path.join(self.root, name), b"not a folder")
                before = self.snapshot()
                store = self.fresh()
                with self.immutable_patches():
                    self.reconcile(*live, store=store)
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(store._blocked, set())
                os.remove(os.path.join(self.root, name))

    def test_the_warning_says_which_part_of_the_rename_back_failed(self):
        self.store.begin_project_delete("project-a")
        store = self.fresh()
        with mock.patch.object(stakeout.os, "rename", side_effect=OSError(5, "io")):
            self.reconcile("project-a", store=store)
        self.assertIn("could not be renamed back", self.log.call_args[0][2])
        self.assertNotIn("stays beside", self.log.call_args[0][2])
        self.write(self.path(project_id="project-a"),
                   self.read(os.path.join(self.aside, SAMPLE_SET_ID + ".json")))
        self.reconcile("project-a", store=self.fresh())
        self.assertIn("stays beside", self.log.call_args[0][2])

    def test_a_project_id_that_cannot_have_sets_deletes_without_the_store(self):
        # Restored surveys may carry any project ID; no folder can exist then.
        before = self.snapshot()
        for project_id in ("Projekt 1", "a" * 65, "x.y", ""):
            with self.subTest(project_id=project_id), self.immutable_patches(), \
                    mock.patch.object(stakeout.os, "stat", side_effect=AssertionError), \
                    mock.patch.object(stakeout.os, "listdir", side_effect=AssertionError):
                self.assertEqual(self.delete_project(project_id), (False, "done"))
                self.store.refuse_blocked(project_id)
        self.assertEqual(self.snapshot(), before)
        # The start-up hook and the guards take such live projects in their stride.
        self.store.begin_project_delete("project-a")
        self.reconcile("Projekt 1", "project-ab")
        self.assertFalse(os.path.exists(self.aside))
        self.assert_kept()

    def test_set_changes_wait_while_a_set_aside_folder_exists(self):
        # A deletion's leftover and a new folder of the same project must
        # never coexist: imports and set deletions wait for the next start.
        self.store.begin_project_delete("project-a")
        self.assertTrue(os.path.isdir(self.aside))
        aside = self.snapshot()
        for store in (self.store, self.fresh()):
            error = self.refused("stakeout_cleanup_pending", self.add,
                                 sample_package("project-a"), store=store)
            self.assertEqual(error.status, "409 Conflict")
            self.assertFalse(os.path.exists(self.folder))
            self.assertIs(store.busy, False)
        self.assertEqual(self.snapshot(), aside)
        # Both folders present (made outside the API): a set deletion waits too.
        os.makedirs(self.folder)
        self.write(self.path(project_id="project-a"),
                   self.read(os.path.join(self.aside, SAMPLE_SET_ID + ".json")))
        both = self.snapshot()
        self.store.invalidate("project-a")
        for store in (self.store, self.fresh()):
            error = self.refused("stakeout_cleanup_pending", store.delete_set, "project-a",
                                 FP, SAMPLE_SET_ID, 0)
            self.assertEqual(error.status, "409 Conflict")
            self.refused("stakeout_cleanup_pending", self.add,
                         make_package(targets=3, project_id="project-a"), store=store)
        self.assertEqual(self.snapshot(), both)

    def test_a_folder_set_aside_during_a_change_is_seen_right_before_it(self):
        # The guard runs after the last yield: a .deleting that appears in the
        # pause before the folders are made, or during a cold lookup, refuses.
        real_pause = stakeout._pause

        def planting(until):
            async def pause(meter):
                if until() and not os.path.isdir(self.aside):
                    os.makedirs(self.aside)
                await real_pause(meter)
            return pause

        shutil.rmtree(self.folder)
        store = self.fresh()
        validated = []
        real_validate = stakeout.validate_import

        async def validate(*args):
            plan = await real_validate(*args)
            validated.append(True)
            return plan

        # The first pause after the validation is the one before the folders.
        with mock.patch.object(stakeout, "_pause", planting(lambda: validated)), \
                mock.patch.object(stakeout, "validate_import", validate):
            self.refused("stakeout_cleanup_pending", self.add, sample_package("project-a"),
                         store=store)
        self.assertEqual(validated, [True])
        self.assertFalse(os.path.exists(self.folder))
        os.rmdir(self.aside)
        self.add(sample_package("project-a"), store=store)
        store = self.fresh()
        with mock.patch.object(stakeout, "_pause", planting(lambda: True)):
            self.refused("stakeout_cleanup_pending", store.delete_set, "project-a", FP,
                         SAMPLE_SET_ID, 0)
        self.assertTrue(os.path.exists(self.path(project_id="project-a")))

    def test_the_heartbeat_is_kept_during_a_long_cleanup(self):
        for number in range(40):
            self.write(os.path.join(self.folder, "extra-%02d" % number), b"x")
        files = len(os.listdir(self.folder))
        self.store.begin_project_delete("project-a")
        beats, sleeps = [], []
        real = stakeout.asyncio.sleep_ms
        import state

        async def sleep_ms(ms):
            sleeps.append(len(beats))
            await real(ms)

        with mock.patch.object(state.app, "beat", side_effect=beats.append), \
                mock.patch.object(stakeout.asyncio, "sleep_ms", sleep_ms):
            self.reconcile("project-ab", store=self.fresh())
        self.assertFalse(os.path.exists(self.aside))
        self.assertEqual(set(beats), {"tracking"})
        # A beat before every yield: one per file, one for the folder's
        # removal and one after the folder.
        self.assertEqual(sleeps, list(range(1, files + 3)))
