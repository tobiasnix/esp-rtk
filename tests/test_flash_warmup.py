# SPDX-License-Identifier: AGPL-3.0-only
"""#41 F4 (D19): the first free-space check after a boot runs during start-up.

statvfs walks the whole LittleFS volume (about 1 s on the device). The first
capture after a boot used to pay for it, because every boot starts with a
forced check. Every real measurement now restarts the write counter, and the
start-up task takes one sample before the survey is published as ready.
"""
import asyncio
import os
import tempfile
import unittest
from unittest import mock

import support
from support import state  # noqa: F401 - MicroPython compatibility
import tracking
from fakes import FIX

VOLUME = (4096, 4096, 1000, 800, 800, 0, 0, 0, 0, 255)


class FlashWarmupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-warmup-")
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "tracking.jsonl")
        self.calls = []
        self.statvfs = mock.patch.object(tracking.core.os, "statvfs", side_effect=self.sample)
        self.statvfs.start(); self.addCleanup(self.statvfs.stop)
        self.tracker = None
        patch = support.patch_module_global("tracking", "log")
        patch.start(); self.addCleanup(patch.stop)

    def sample(self, path):
        from state import app
        tracker = self.tracker
        self.calls.append({"loaded": tracker is not None and tracker._loaded,
                           "startup": dict(app.stats.get("tracking_startup") or {})})
        return VOLUME

    def boot(self):
        """A store with one project from an earlier boot, opened without loading."""
        first = tracking.Tracker(self.path)
        first.create_project("Warm-up")
        first.point_store.close(); first._sync_journal(True)
        self.calls.clear()
        tracker = tracking.Tracker(self.path, autoload=False, point_store_autoload=False)
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        self.tracker = tracker
        return tracker

    async def start(self, tracker):
        from support import main
        stop = asyncio.Event(); stop.set()
        with mock.patch.object(main, "tracker", tracker), \
                mock.patch.object(main, "shutdown_event", stop), \
                mock.patch.object(tracker, "run_worker", mock.AsyncMock()), \
                mock.patch.object(main, "log") as log:
            await main.tracking_startup_task()
        from state import app
        return dict(app.stats["tracking_startup"]), log

    async def test_any_real_measurement_resets_the_write_counter(self):
        tracker = tracking.Tracker(self.path)
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        tracker._writes_until_flash_check = 0
        tracker.storage_capacity(force=True)
        self.assertEqual(tracker._writes_until_flash_check, tracking.FLASH_RECHECK_WRITES)
        tracker._writes_until_flash_check = 3
        tracker.invalidate_storage_sample()
        tracker.storage_capacity()
        self.assertEqual(tracker._writes_until_flash_check, tracking.FLASH_RECHECK_WRITES)
        self.calls.clear()
        tracker._require_write_capacity()
        self.assertEqual(self.calls, [])

    async def test_startup_samples_flash_before_publishing_ready(self):
        tracker = self.boot()
        startup, _log = await self.start(tracker)
        self.assertEqual(startup["state"], "ready")
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.calls[0]["loaded"])
        self.assertNotEqual(self.calls[0]["startup"].get("state"), "ready")
        self.assertEqual(tracker._writes_until_flash_check, tracking.FLASH_RECHECK_WRITES)

    async def test_immediate_capture_after_ready_runs_no_statvfs(self):
        tracker = self.boot()
        await self.start(tracker)
        # Observed from time zero: the start-up sample, and none for the capture.
        self.assertEqual(len(self.calls), 1)
        tracker.add_asset("tap", "First capture", "", FIX)
        self.assertEqual(len(self.calls), 1)

    async def test_busy_store_delays_the_warmup_until_idle(self):
        tracker = tracking.Tracker(self.path)
        self.addCleanup(lambda: (tracker.point_store.close(), tracker._sync_journal(True)))
        self.calls.clear()
        tracker.storage_busy = True
        warmup = asyncio.create_task(tracker.warm_flash_sample_async())
        for _ in range(5):
            await asyncio.sleep(0.01)
        self.assertEqual(self.calls, [])
        tracker.storage_busy = False
        await asyncio.wait_for(warmup, 2)
        self.assertEqual(len(self.calls), 1)

    async def test_warmup_failure_still_publishes_ready(self):
        # Through the real storage_capacity(): a failed statvfs is no sample.
        tracker = self.boot()
        self.statvfs.stop()
        with mock.patch.object(tracking.core.os, "statvfs",
                               side_effect=OSError(5, "io")) as failing:
            startup, _log = await self.start(tracker)
        self.statvfs.start()
        self.assertEqual(failing.call_count, 1)
        self.assertEqual(startup["state"], "ready")
        logged = [c.args for c in tracking.core.log.call_args_list if c.args[0] == "WARN"]
        self.assertTrue(any("flash sample" in args[2] for args in logged), logged)
        self.assertIsNone(tracker._storage_sample)
        self.assertEqual(tracker._writes_until_flash_check, 0)
        # The first write measures again.
        self.calls.clear()
        tracker.add_asset("tap", "After a failed sample", "", FIX)
        self.assertEqual(len(self.calls), 1)

class UnknownReserveTests(unittest.TestCase):
    """#41 review r2, B3: a persistently failing statvfs neither walks the volume
    on every write check nor lets writes through unmeasured."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-reserve-")
        self.addCleanup(self.tmp.cleanup)
        self.clock = [100000]
        for patch in (mock.patch.object(tracking.time, "ticks_ms", lambda: self.clock[0]),
                      support.patch_module_global("tracking", "log")):
            patch.start(); self.addCleanup(patch.stop)
        self.tracker = tracking.Tracker(os.path.join(self.tmp.name, "tracking.jsonl"))
        self.addCleanup(lambda: (self.tracker.point_store.close(),
                                 self.tracker._sync_journal(True)))
        self.tracker.invalidate_storage_sample()

    def test_failed_sampling_is_rate_limited_and_writes_are_refused(self):
        tracker = self.tracker
        failing = mock.Mock(side_effect=OSError(5, "io"))
        with mock.patch.object(tracking.core.os, "statvfs", failing):
            for _ in range(8):
                with self.assertRaisesRegex(tracking.StorageReserveError, "unknown"):
                    tracker._require_write_capacity()
                self.clock[0] += 120
            self.assertLessEqual(failing.call_count, 2)
            self.assertFalse(tracker.storage_capacity()["writable"])
            self.assertLessEqual(failing.call_count, 2)
        healthy = mock.Mock(return_value=VOLUME)
        with mock.patch.object(tracking.core.os, "statvfs", healthy):
            self.clock[0] += 10000
            tracker._require_write_capacity()     # measures at once and accepts
            self.assertEqual(healthy.call_count, 1)
            tracker._require_write_capacity()     # a normal cached sample again
            self.assertEqual(healthy.call_count, 1)
            self.assertTrue(tracker.storage_capacity()["writable"])

    def test_a_single_failure_is_retried_by_the_next_check(self):
        tracker = self.tracker
        with mock.patch.object(tracking.core.os, "statvfs", side_effect=OSError(5, "io")):
            tracker.storage_capacity(force=True)
        healthy = mock.Mock(return_value=VOLUME)
        with mock.patch.object(tracking.core.os, "statvfs", healthy):
            tracker._require_write_capacity()
        self.assertEqual(healthy.call_count, 1)


if __name__ == "__main__":
    unittest.main()
