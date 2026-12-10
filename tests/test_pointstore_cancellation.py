# SPDX-License-Identifier: AGPL-3.0-only
"""Scan cancellation releases nested readers without depending on collection."""
import asyncio
import builtins
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401
import pointstore


class PointstoreCancellationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="pointstore-cancel-")
        self.addCleanup(self.folder.cleanup)
        self.path = str(Path(self.folder.name) / "points")
        writer = pointstore.FlashPointStore(self.path)
        try:
            with mock.patch.object(pointstore, "POINT_SEGMENT_BYTES", 320):
                for order in range(1, 33):
                    writer.append(order, "synthetic", [0, 0, order], {})
        finally:
            writer.close()
        self.reference = pointstore.FlashPointStore(self.path)
        self.addCleanup(self.reference.close)
        self.assertGreater(len(self.reference.segments), 1)
        self.assertIsNotNone(self.reference._verified_prefix)
        self.expected = self.state(self.reference)
        self.before = self.files()

    def files(self):
        return {p.name: p.read_bytes() for p in Path(self.folder.name).iterdir()}

    def state(self, store):
        return (store.max_order, store.valid_bytes,
                {key: list(value) for key, value in store.offsets.items()},
                list(store.iter_line("synthetic")))

    def observer(self, stack):
        retained, handles = [], []
        def opened(*args, **kwargs):
            handle = builtins.open(*args, **kwargs)
            handles.append(handle)
            return handle
        stack.enter_context(mock.patch.object(pointstore, "open", opened, create=True))
        for name in ("_scan_generation_steps", "_scan_file_steps", "_verify_prefix_steps"):
            original = getattr(pointstore.FlashPointStore, name)
            def factory(method):
                def create(owner, *args, **kwargs):
                    steps = method(owner, *args, **kwargs)
                    retained.append(steps)
                    return steps
                return create
            stack.enter_context(mock.patch.object(pointstore.FlashPointStore, name,
                                                   factory(original)))
        # Retain actual generators and files: CPython finalization must not
        # hide a missing explicit close that leaks on MicroPython until GC.
        return retained, handles

    async def restart_twice(self):
        for asynchronous in (False, True):
            store = pointstore.FlashPointStore(self.path, autoload=False)
            try:
                if asynchronous:
                    with mock.patch("uasyncio.sleep_ms", lambda ms: asyncio.sleep(0)):
                        await store.load_async()
                else:
                    store.load()
                self.assertEqual(self.state(store), self.expected)
            finally:
                store.close()
            self.assertEqual(self.files(), self.before)

    async def test_cancel_every_service_keeps_bytes_and_closes_all_nested_readers(self):
        prefix = self.reference._verified_prefix
        for mode in ("ordinary", "strict-cold", "strict-warm"):
            with self.subTest(mode=mode):
                self.reference._verified_prefix = None if mode == "strict-cold" else prefix
                verified = None if mode == "ordinary" else self.reference
                calls = []
                async def count(ms):
                    calls.append(ms)
                complete = pointstore.FlashPointStore(self.path, autoload=False)
                try:
                    with mock.patch("uasyncio.sleep_ms", count):
                        await complete.load_async(verified)
                    self.assertEqual(self.state(complete), self.expected)
                finally:
                    complete.close()
                self.assertGreater(len(calls), 1)
                self.assertEqual(set(calls), {1})
                for cut in range(1, len(calls) + 1):
                    with self.subTest(cut=cut):
                        reader = pointstore.FlashPointStore(self.path, autoload=False)
                        windows = []
                        async def cancel(ms):
                            windows.append(ms)
                            if len(windows) == cut:
                                raise asyncio.CancelledError()
                        try:
                            with ExitStack() as stack:
                                retained, handles = self.observer(stack)
                                stack.enter_context(mock.patch("uasyncio.sleep_ms", cancel))
                                with self.assertRaises(asyncio.CancelledError):
                                    await reader.load_async(verified)
                                self.assertTrue(handles)
                                self.assertTrue(all(handle.closed for handle in handles))
                                self.assertTrue(all(gen.gi_frame is None for gen in retained))
                            self.assertEqual(windows, calls[:cut])
                            self.assertFalse(reader._verification_complete)
                            self.assertFalse(reader._loaded_from_manifest)
                            self.assertEqual(self.files(), self.before)
                        finally:
                            reader.close()
                            for gen in retained: gen.close()
                        await self.restart_twice()
        self.reference._verified_prefix = prefix

    async def test_service_exception_also_releases_scan_and_hash_readers(self):
        for verified in (None, self.reference):
            with self.subTest(warm=verified is not None):
                reader = pointstore.FlashPointStore(self.path, autoload=False)
                async def fail(ms):
                    raise RuntimeError("synthetic peer failure")
                try:
                    with ExitStack() as stack:
                        retained, handles = self.observer(stack)
                        stack.enter_context(mock.patch("uasyncio.sleep_ms", fail))
                        with self.assertRaisesRegex(RuntimeError, "synthetic peer failure"):
                            await reader.load_async(verified)
                        self.assertTrue(all(handle.closed for handle in handles))
                        self.assertTrue(all(gen.gi_frame is None for gen in retained))
                    self.assertFalse(reader._verification_complete)
                    self.assertEqual(self.files(), self.before)
                finally:
                    reader.close()
                    for gen in retained: gen.close()
                await self.restart_twice()

    async def test_closing_suspended_coroutine_releases_nested_readers(self):
        for verified in (None, self.reference):
            with self.subTest(warm=verified is not None):
                reader = pointstore.FlashPointStore(self.path, autoload=False)
                pending = reader.load_async(verified)
                try:
                    with ExitStack() as stack:
                        retained, handles = self.observer(stack)
                        stack.enter_context(mock.patch("uasyncio.sleep_ms",
                                                       lambda ms: asyncio.sleep(0)))
                        self.assertIsNone(pending.send(None))
                        self.assertTrue(any(not handle.closed for handle in handles))
                        pending.close()
                        self.assertTrue(all(handle.closed for handle in handles))
                        self.assertTrue(all(gen.gi_frame is None for gen in retained))
                    self.assertFalse(reader._verification_complete)
                    self.assertFalse(reader._loaded_from_manifest)
                    self.assertEqual(self.files(), self.before)
                finally:
                    pending.close()
                    reader.close()
                    for gen in retained: gen.close()
                await self.restart_twice()


if __name__ == "__main__":
    unittest.main()
