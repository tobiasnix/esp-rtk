# SPDX-License-Identifier: AGPL-3.0-only
"""Empty-store startup services peers without weakening its durable fence."""
import asyncio
import builtins
from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
import time
import unittest
import warnings
from unittest import mock

import support
import pointstore
import tracking
from powercut import Injector, PowerCut


class ObservedIO:
    """Real file operations with optional blocking latency and handle accounting."""
    def __init__(self, folder, tick=lambda: 0, delay=0):
        self.folder, self.tick, self.delay = folder, tick, delay
        self.events, self.handles = [], []

    def event(self, operation, path):
        if self.delay: time.sleep(self.delay)
        self.events.append((operation, os.path.relpath(path, self.folder), self.tick()))

    def __getattr__(self, name):
        real = getattr(os, name)
        if name not in ("stat", "listdir", "rename", "remove"):
            return real
        def call(path, *args):
            self.event(name, path)
            return real(path, *args)
        return call

    def open(self, path, mode="r", *args, **kwargs):
        self.event("open:" + mode, path)
        handle = builtins.open(path, mode, *args, **kwargs)
        self.handles.append(handle)
        owner = self
        class Handle:
            def __enter__(self): return self
            def __exit__(self, *args):
                handle.close()
                owner.event("close:" + mode, path)
            def __getattr__(self, name): return getattr(handle, name)
            def __iter__(self): return iter(handle)
        return Handle()

    def patches(self, stack):
        stack.enter_context(support.patch_module_global("tracking", "os", self))
        stack.enter_context(support.patch_module_global("tracking", "open", self.open, create=True))
        stack.enter_context(mock.patch.object(pointstore, "os", self))
        stack.enter_context(mock.patch.object(pointstore, "open", self.open, create=True))


def snapshot(folder):
    return {path.name: path.read_bytes() for path in Path(folder).iterdir() if path.is_file()}


class StartupIOTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="startup-io-")
        self.addCleanup(self.temporary.cleanup)

    def folder(self, name):
        path = os.path.join(self.temporary.name, name)
        os.mkdir(path)
        return path

    def tracker(self, folder):
        tracker = tracking.Tracker(os.path.join(folder, "survey"), autoload=False,
                                   point_store_autoload=False)
        self.addCleanup(tracker.close)
        return tracker

    async def test_empty_store_slow_real_io_services_peer_between_durable_steps(self):
        folder = self.folder("async")
        tracker, ticks, windows = self.tracker(folder), [0], []
        io = ObservedIO(folder, lambda: ticks[0], .001)
        async def peer():
            while True:
                ticks[0] += 1
                self.assertFalse(tracker.is_loaded())
                await asyncio.sleep(.001)
        async def service(ms):
            windows.append(ms)
            self.assertTrue(all(handle.closed for handle in io.handles))
            self.assertFalse(tracker.is_loaded())
            self.assertFalse(tracker.enqueue_fix({}))
            await asyncio.sleep(.003)
        task = asyncio.create_task(peer())
        try:
            with ExitStack() as stack:
                io.patches(stack)
                stack.enter_context(mock.patch("uasyncio.sleep_ms", service))
                await tracker.initialize_async()
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
        self.assertTrue(tracker.is_loaded())
        history = "survey.journal-history.json"
        write = next(tick for op, path, tick in io.events
                     if op == "close:w" and path == history + ".tmp")
        verify = next(tick for op, path, tick in io.events
                      if op == "open:r" and path == history + ".tmp")
        publish = next(tick for op, path, tick in io.events
                       if op == "rename" and path == history + ".tmp")
        self.assertLess(write, verify)
        self.assertLess(verify, publish)
        self.assertGreater(ticks[0], publish)
        self.assertGreaterEqual(windows.count(100), 10)
        # The same real source, file bytes and filesystem operation order in
        # the synchronous API. Startup must create only its existing fence.
        synchronous = self.folder("sync")
        sync_io = ObservedIO(synchronous)
        sync_tracker = self.tracker(synchronous)
        with ExitStack() as stack:
            sync_io.patches(stack)
            sync_tracker.initialize()
        self.assertEqual([(op, path) for op, path, _ in io.events],
                         [(op, path) for op, path, _ in sync_io.events])
        self.assertEqual(snapshot(folder), snapshot(synchronous))
        self.assertEqual(set(snapshot(folder)), {history})

    async def test_cancel_every_empty_store_service_closes_generators_and_reboots(self):
        methods = ("_recover_restore_steps", "_load_steps", "_load_checkpoint_steps",
                   "_journal_fallback_allowed_steps", "_write_journal_history_steps",
                   "_recover_reactivation_steps", "_discard_restore_staging_steps",
                   "_remove_unreferenced_points_steps")
        count = [0]
        async def counting(ms):
            count[0] += 1
            await asyncio.sleep(0)
        reference = self.tracker(self.folder("reference"))
        with mock.patch("uasyncio.sleep_ms", counting): await reference.initialize_async()
        self.assertGreater(count[0], 10)
        for cut in range(1, count[0] + 1):
            with self.subTest(cut=cut):
                folder = self.folder("cancel-%d" % cut)
                tracker, calls, opened = self.tracker(folder), [0], set()
                retained = []  # A missing explicit close cannot hide behind CPython GC.
                io = ObservedIO(folder)
                def wrapped(name, original):
                    def steps(*args, **kwargs):
                        opened.add(name)
                        inner = original(*args, **kwargs)
                        try:
                            for item in inner: yield item
                        finally:
                            inner.close()
                            opened.remove(name)
                    def create(*args, **kwargs):
                        iterator = steps(*args, **kwargs)
                        retained.append(iterator)
                        return iterator
                    return create
                async def cancel(ms):
                    calls[0] += 1
                    self.assertTrue(all(handle.closed for handle in io.handles))
                    if calls[0] == cut: raise asyncio.CancelledError()
                    await asyncio.sleep(0)
                with ExitStack() as stack:
                    io.patches(stack)
                    for name in methods:
                        stack.enter_context(mock.patch.object(tracker, name,
                                            wrapped(name, getattr(tracker, name))))
                    stack.enter_context(mock.patch("uasyncio.sleep_ms", cancel))
                    with self.assertRaises(asyncio.CancelledError):
                        await tracker.initialize_async()
                self.assertFalse(opened)
                self.assertFalse(tracker.is_loaded())
                self.assertFalse(tracker._replaying)
                self.assertTrue(all(handle.closed for handle in io.handles))
                tracker.close()
                recovered = self.tracker(folder)
                with mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)):
                    await recovered.initialize_async()
                self.assertEqual(recovered.backup(), reference.backup())
                self.assertEqual(snapshot(folder), snapshot(os.path.dirname(reference.path)))
                recovered.close()
                second = self.tracker(folder).initialize()
                self.assertEqual(second.backup(), reference.backup())

    async def test_power_cut_every_empty_startup_mutation_boots_twice(self):
        # The power-cut fixture freezes the image before deliberately abandoning
        # OS handles. Cooperative cancellation above must close every handle.
        warning_filter = warnings.catch_warnings()
        warning_filter.__enter__()
        self.addCleanup(warning_filter.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)
        folder = self.folder("count")
        tracker = self.tracker(folder)
        with Injector(folder) as counted, mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)):
            await tracker.initialize_async()
        expected = tracker.backup()
        for cut in range(1, counted.count + 1):
            with self.subTest(cut=cut):
                folder = self.folder("power-%d" % cut)
                frozen = os.path.join(self.temporary.name, "image-%d" % cut)
                tracker = self.tracker(folder)
                with Injector(folder, frozen, cut), mock.patch(
                        "uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)):
                    with self.assertRaises(PowerCut): await tracker.initialize_async()
                tracker.close()
                first = self.tracker(frozen).initialize()
                self.assertEqual(first.backup(), expected)
                first.close()
                second = self.tracker(frozen)
                with mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)):
                    await second.initialize_async()
                self.assertEqual(second.backup(), expected)

    def test_cancel_history_publication_preserves_old_or_verified_new_fence(self):
        for cut in range(1, 4):
            with self.subTest(cut=cut):
                tracker = self.tracker(self.folder("fence-%d" % cut))
                tracker._write_journal_history(False, 7)
                old = Path(tracker.journal_history_path).read_bytes()
                io = ObservedIO(os.path.dirname(tracker.path))
                with ExitStack() as stack:
                    io.patches(stack)
                    steps = tracker._write_journal_history_steps(True)
                    for _ in range(cut):
                        next(steps)
                        self.assertTrue(all(handle.closed for handle in io.handles))
                    steps.close()
                history = tracker._read_journal_history()
                if cut < 3:
                    self.assertEqual(Path(tracker.journal_history_path).read_bytes(), old)
                    self.assertFalse(history["complete"])
                else:
                    self.assertTrue(history["complete"])
                    self.assertFalse(os.path.exists(tracker.journal_history_path + ".tmp"))

    def test_damaged_temporary_fence_never_replaces_old_history(self):
        tracker = self.tracker(self.folder("damage"))
        tracker._write_journal_history(False, 7)
        old = Path(tracker.journal_history_path).read_bytes()
        steps = tracker._write_journal_history_steps(True)
        try:
            next(steps)
            Path(tracker.journal_history_path + ".tmp").write_text("{}")
            with self.assertRaisesRegex(ValueError, "verification failed"):
                next(steps)
        finally: steps.close()
        self.assertEqual(Path(tracker.journal_history_path).read_bytes(), old)
