# SPDX-License-Identifier: AGPL-3.0-only
"""stakeout store contracts, grouped by the production responsibility."""
from stakeout_store_fixtures import (
    FP,
    PID,
    SAMPLE_SET_ID,
    _StoreCase,
    _no_pause,
    _real_open,
    _real_rename,
    canonical_set_id,
    make_package
)
import contextlib
import os
import shutil
from unittest import mock
import stakeout

class TestCrashSafety(_StoreCase):
    """Abrupt process loss at every file operation keeps every committed set."""

    class Lost(BaseException):
        """The process stopped: nothing after it reaches the flash."""

    @contextlib.contextmanager
    def power(self, at=None, after=False):
        """Counts the file operations; operation number at loses power before it
        runs (after False) or right after it (after True). Writes reach the
        file at once, nothing reaches it after the loss. Yields the list of
        operations seen."""
        seen = []
        dead = []
        handles = []
        lost = self.Lost

        def step(name, run_it):
            if dead:
                raise lost()
            seen.append(name)
            if len(seen) == at and not after:
                dead.append(True)
                raise lost()
            try:
                result = run_it()
            except Exception:
                if len(seen) == at:  # the operation failed, then the power
                    dead.append(True)
                    raise lost()
                raise
            if len(seen) == at:
                dead.append(True)
                raise lost()
            return result

        real = {name: getattr(os, name) for name in ("mkdir", "rename", "remove", "stat")}

        def wrap(name):
            return lambda *args, **kwargs: step(name, lambda: real[name](*args, **kwargs))

        class Handle:
            def __init__(self, handle):
                self.handle = handle
                handles.append(handle)

            def write(self, data):
                def write_through():
                    count = self.handle.write(data)
                    self.handle.flush()
                    return count
                return step("write", write_through)

            def read(self, *args):
                return step("read", lambda: self.handle.read(*args))

            def flush(self):
                return step("flush", self.handle.flush)

            def close(self):
                return step("close", self.handle.close)

            def __getattr__(self, name):
                return getattr(self.handle, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()

        def fake_open(path, mode="r", *args, **kwargs):
            return step("open", lambda: Handle(_real_open(path, mode, *args, **kwargs)))

        with contextlib.ExitStack() as stack:
            for name in real:
                stack.enter_context(mock.patch.object(stakeout.os, name, wrap(name)))
            stack.enter_context(mock.patch("builtins.open", fake_open))
            stack.enter_context(mock.patch.object(stakeout, "_pause", _no_pause))
            try:
                yield seen
            finally:
                for handle in handles:
                    handle.close()

    def clear(self, set_id):
        for suffix in ("", ".tmp"):
            if os.path.exists(self.path(set_id) + suffix):
                os.remove(self.path(set_id) + suffix)

    def test_power_loss_at_every_import_step(self):
        # A committed set of the same project that must survive byte for byte.
        kept = self.add(dict(make_package(targets=3), reference_frame="Retained-Frame"))["set_id"]
        kept_bytes = self.read(self.path(kept))
        pkg = dict(make_package(targets=64), reference_frame="New-Frame",
                   reference_frame_epoch="2020.0")
        new = canonical_set_id(pkg)
        with mock.patch.object(stakeout, "now_seconds", return_value=845000000):
            with self.power() as seen:
                self.add(pkg, store=self.fresh())
            operations = list(seen)
            committed = self.read(self.path(new))
            kinds = set(operations)
            self.assertTrue({"mkdir", "open", "write", "flush", "close", "read", "stat",
                             "rename"} <= kinds, kinds)
            self.assertGreater(operations.count("write"), 3)
            outcomes = set()
            for at in range(1, len(operations) + 1):
                for after in (False, True):
                    with self.subTest(at=at, operation=operations[at - 1], after=after):
                        self.clear(new)
                        with self.power(at, after):
                            with self.assertRaises(self.Lost):
                                self.add(pkg, store=self.fresh())
                        # A restart: a new store over what reached the flash.
                        states = self.states()
                        self.assertEqual(states[kept], "ok")
                        self.assertEqual(self.read(self.path(kept)), kept_bytes)
                        state = states.get(new)
                        self.assertIn(state, (None, "incomplete", "ok"))
                        if state == "ok":
                            self.assertEqual(self.read(self.path(new)), committed)
                            self.assertEqual(self.download(new, store=self.fresh()),
                                             committed)
                        elif state == "incomplete":
                            # A re-import replaces the leftover.
                            self.assertEqual(self.add(pkg, store=self.fresh())["bytes"],
                                             len(committed))
                            self.assertEqual(self.read(self.path(new)), committed)
                        outcomes.add(state)
        self.assertEqual(outcomes, {None, "incomplete", "ok"})

    def test_rename_raising_before_or_after_moving(self):
        def moved_then_raise(source, target):
            _real_rename(source, target)
            raise OSError(5, "io")

        for label, effect, state in (("raises before moving", OSError(5, "io"), None),
                                     ("raises after moving", moved_then_raise, "ok")):
            with self.subTest(label):
                shutil.rmtree(self.root, True)
                with mock.patch.object(stakeout.os, "rename", side_effect=effect):
                    try:
                        self.add(store=self.fresh())
                    except stakeout.StakeoutError as error:
                        self.assertEqual(error.code, "stakeout_write_failed")
                self.assertEqual(self.states().get(SAMPLE_SET_ID), state)
                self.assertNotIn(self.name() + ".tmp", self.files())

    def test_power_loss_while_deleting(self):
        data = self.stored_sample()
        for at in (1, 2, 3):
            for after in (False, True):
                with self.subTest(at=at, after=after):
                    shutil.rmtree(self.root, True)
                    self.write(self.path(), data)
                    self.write(self.path() + ".tmp", data)
                    store = self.fresh()
                    self.sets(store)
                    with self.power(at, after):
                        try:
                            self.delete(store=store)
                        except self.Lost:
                            pass
                    state = self.states().get(SAMPLE_SET_ID)
                    # Once the removal began, the set never comes back as ok.
                    if os.path.exists(self.path()):
                        self.assertEqual(state, "ok")
                    elif os.path.exists(self.path() + ".tmp"):
                        self.assertEqual(state, "incomplete")
                    else:
                        self.assertIsNone(state)

    def test_removal_that_raises_after_unlinking_counts(self):
        self.add()
        real_remove = os.remove

        def remove_then_raise(path):
            real_remove(path)
            raise OSError(5, "io")

        with mock.patch.object(stakeout.os, "remove", remove_then_raise):
            self.assertEqual(self.delete(), "done")
        self.assertEqual(self.files(), [])
        self.assertEqual(self.sets(), [])
        self.assertEqual(self.sets(self.fresh()), [])

    def test_tmp_removal_failing_after_the_file_went_is_507_and_incomplete(self):
        data = self.stored_sample()
        self.write(self.path(), data)
        self.write(self.path() + ".tmp", data)
        real_remove = os.remove

        def remove(path):
            if path.endswith(".tmp"):
                raise OSError(5, "io")
            real_remove(path)

        self.sets()
        with mock.patch.object(stakeout.os, "remove", remove):
            error = self.refused("stakeout_delete_failed", self.store.delete_set, PID, FP,
                                 SAMPLE_SET_ID, 0)
        self.assertEqual(error.status, "507 Insufficient Storage")
        self.assertEqual(self.files(), [self.name() + ".tmp"])
        self.assertEqual(self.sets(), [{"set_id": SAMPLE_SET_ID, "state": "incomplete"}])
