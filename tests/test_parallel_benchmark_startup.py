# SPDX-License-Identifier: AGPL-3.0-only
"""Real-store startup scheduling and qualification boundaries; no device I/O."""
import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock

from support import FakeStreamWriter, main, state, web
import parallel_benchmark as benchmark
from tracking import Tracker
from pointstore import FlashPointStore


class ParallelBenchmarkStartupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="benchmark-startup-")
        self.addCleanup(folder.cleanup)
        self.prefix = os.path.join(folder.name, "synthetic")
        config = os.path.join(folder.name, "control.json")
        with open(config, "w") as target:
            json.dump({"kind": "parallel_tracking_benchmark", "schema": 1,
                       "enabled": True, "target_points": 5000,
                       "interval_ms": 1000, "control": "wifi", "profile": "local"}, target)
        for patcher in (
                mock.patch.object(benchmark, "PREFIX", self.prefix),
                mock.patch.object(benchmark, "CONFIG_PATH", config),
                mock.patch.object(benchmark, "SETUP_SERVICE_MS", 5),
                mock.patch.object(os, "statvfs", return_value=(
                    4096, 4096, 1000000, 900000, 900000, 0, 0, 0, 0, 255)),
                mock.patch.dict(state.app.stats, {}, clear=True)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.production = self.keep(Tracker(os.path.join(folder.name, "production")))

    def keep(self, tracker):
        self.addCleanup(tracker.point_store.close)
        self.addCleanup(tracker._sync_journal, True)
        return tracker

    async def test_service_turns_separate_real_initialization_and_all_three_mutations(self):
        turns = [0]
        phases = []
        running = True

        async def service():
            while running:
                turns[0] += 1
                await asyncio.sleep(0)

        task = asyncio.create_task(service())
        originals = {name: getattr(Tracker, name) for name in
                     ("initialize_async", "create_project", "select_project", "start_line")}

        async def initialize(tracker):
            self.assertFalse(tracker.is_loaded())
            self.assertFalse(tracker._point_store_loaded)
            phases.append(("initialize", turns[0]))
            return await originals["initialize_async"](tracker)

        def mutation(name):
            def run(tracker, *args, **kwargs):
                phases.append((name, turns[0]))
                return originals[name](tracker, *args, **kwargs)
            return run

        try:
            with mock.patch.object(Tracker, "initialize_async", initialize), \
                    mock.patch.object(Tracker, "initialize", side_effect=AssertionError("sync load")), \
                    mock.patch.object(FlashPointStore, "load", side_effect=AssertionError("sync scan")), \
                    mock.patch.object(Tracker, "_write_checkpoint", side_effect=AssertionError("setup checkpoint")), \
                    mock.patch.object(Tracker, "create_project", mutation("create_project")), \
                    mock.patch.object(Tracker, "select_project", mutation("select_project")), \
                    mock.patch.object(Tracker, "start_line", mutation("start_line")):
                tracker, config = await benchmark.prepare_async(self.production)
                self.keep(tracker)
        finally:
            running = False
            await task
        self.assertEqual([name for name, _ in phases],
                         ["initialize", "create_project", "select_project", "start_line"])
        observed = [0] + [turn for _, turn in phases] + [turns[0]]
        self.assertTrue(all(b > a for a, b in zip(observed, observed[1:])), observed)
        self.assertEqual(config["target_points"], 5000)
        self.assertEqual(tracker.append_profile_count, 3)
        self.assertEqual(tracker.feature_count(), 0)
        self.assertEqual(tracker.pending_count(), 0)
        self.assertEqual(tracker._parallel_initial_points, 0)
        self.assertEqual(tracker.append_profile_us["checkpoint"], 0)
        self.assertTrue(tracker.active_line_id)
        tracker._sync_journal(True)
        tracker.point_store.close()
        reopened = self.keep(Tracker(self.prefix))
        tracker._line_summary(tracker.active_line())
        self.assertEqual(reopened.backup(), tracker.backup())

    async def test_resume_awaits_real_pointstore_scan_without_recreating_metadata(self):
        original, _ = benchmark.prepare(self.production)
        self.keep(original)
        for index in range(1, 40):
            original.add_vertex(benchmark._synthetic_fix(index), source="automatic")
        original.close()
        expected = original.backup()
        real_load = FlashPointStore.load_async
        scans = []

        async def scan(store, *args, **kwargs):
            scans.append(store)
            return await real_load(store, *args, **kwargs)

        with mock.patch.object(FlashPointStore, "load_async", scan), \
                mock.patch.object(FlashPointStore, "load", side_effect=AssertionError("sync scan")), \
                mock.patch.object(Tracker, "create_project", side_effect=AssertionError("duplicate project")):
            resumed, _ = await benchmark.prepare_async(self.production)
            self.keep(resumed)
        self.assertEqual(scans, [resumed.point_store])
        self.assertGreater(resumed.point_store.scan_profile["scan_batches"], 0)
        self.assertEqual(resumed.backup(), expected)
        self.assertEqual(resumed._parallel_initial_points, 39)
        self.assertEqual(state.app.stats["parallel_benchmark_state"], "resuming")

    async def test_errors_processed_during_setup_stay_visible_but_service_evidence_starts_at_ready(self):
        state.app.stats["crc_errors"] = 7
        real_initialize = Tracker.initialize_async

        async def initialize(tracker):
            await real_initialize(tracker)
            # These changes represent other tasks running at a recovery yield.
            state.app.stats.update({"crc_errors": 8, "gga_parsed": 10,
                                    "ntrip_bytes": 20, "http_requests": 30})

        with mock.patch.object(Tracker, "initialize_async", initialize):
            tracker, _ = await benchmark.prepare_async(self.production)
            self.keep(tracker)
        self.assertEqual(state.app.stats["crc_errors"], 8)
        self.assertEqual(benchmark._error_deltas(tracker)["nmea_crc_errors"], 1)
        self.assertEqual(sum(benchmark._error_deltas(tracker).values()), 1)
        benchmark._update_service_evidence(tracker)
        self.assertFalse(tracker._parallel_evidence["gnss"])
        self.assertFalse(tracker._parallel_evidence["http"])
        tracker._parallel_evidence.update(dict.fromkeys(tracker._parallel_required_services, True))
        with mock.patch.object(benchmark, "_services_live", return_value=True):
            self.assertEqual(benchmark._gate_state(tracker), "runtime_errors")
        self.assertEqual(tracker.feature_count(), 0)

    async def test_refusal_is_before_store_creation(self):
        self.production.create_project("Synthetic production")
        self.production.start_line("Open production line")
        with mock.patch.object(benchmark, "Tracker", side_effect=AssertionError("store created")):
            self.assertEqual(await benchmark.prepare_async(self.production), (None, None))
        self.assertEqual(state.app.stats["parallel_benchmark_state"], "refused_active_recording")

    def test_close_attempts_both_owners_and_preserves_first_failure(self):
        journal_error, store_error = OSError("journal close"), OSError("store close")
        for first, second in ((journal_error, store_error), (journal_error, None),
                              (None, store_error)):
            with self.subTest(first=first, second=second), \
                    mock.patch.object(self.production, "_sync_journal", side_effect=first) as journal, \
                    mock.patch.object(self.production.point_store, "close", side_effect=second) as store:
                with self.assertRaises(OSError) as raised:
                    self.production.close()
                self.assertIs(raised.exception, first or second)
                journal.assert_called_once_with(close=True)
                store.assert_called_once_with()

    def test_close_is_safe_before_recovery_and_after_an_earlier_close(self):
        tracker = self.keep(Tracker(self.prefix, autoload=False, point_store_autoload=False))
        self.assertFalse(tracker.is_loaded())
        tracker.close()
        tracker.close()
        self.assertFalse(tracker.is_loaded())
        self.assertIsNone(tracker._journal_writer)

    async def test_setup_failure_survives_a_close_failure(self):
        setup_error, close_error = ValueError("recovery failed"), OSError("close failed")
        with mock.patch.object(Tracker, "initialize_async", side_effect=setup_error), \
                mock.patch.object(Tracker, "close", side_effect=close_error) as close:
            with self.assertRaises(ValueError) as raised:
                await benchmark.prepare_async(self.production)
        self.assertIs(raised.exception, setup_error)
        close.assert_called_once_with()

    async def test_http_mutations_stay_unavailable_until_startup_finishes(self):
        observed = []

        async def prepare(production):
            self.assertIs(production, self.production)
            self.assertFalse(production.is_loaded())
            await asyncio.sleep(0)
            with mock.patch.object(web, "_admin_allowed", return_value=True), \
                    mock.patch.object(benchmark, "control", side_effect=AssertionError("control mutation")):
                for method, body in (("POST", b'{"action":"start","target_points":5000}'),
                                     ("POST", b'{"action":"stop"}'), ("DELETE", b'{}')):
                    writer = FakeStreamWriter()
                    await web._handle_parallel_benchmark_request(writer, method, body, False, {})
                    observed.append(writer.buf)
            return None, None

        with mock.patch.object(main, "tracker", self.production), \
                mock.patch.object(web, "tracker", self.production), \
                mock.patch.object(main, "prepare_parallel_benchmark", prepare), \
                mock.patch.object(self.production, "run_worker", mock.AsyncMock()), \
                mock.patch.object(main, "log"):
            await asyncio.wait_for(main.tracking_startup_task(), 2)
        self.assertEqual(len(observed), 3)
        for response in observed:
            self.assertIn(b"503 Service Unavailable", response)
            self.assertIn(b"survey_loading", response)
        self.assertTrue(self.production.is_loaded())
        self.assertEqual(state.app.stats["tracking_startup"]["state"], "ready")

    async def test_cancelled_setup_releases_unpublished_store_and_keeps_production_unavailable(self):
        created = []
        waiting = asyncio.Event()
        original_create = Tracker.create_project

        def create(tracker, *args, **kwargs):
            project = original_create(tracker, *args, **kwargs)
            created.append(tracker)
            return project

        async def pause(_milliseconds):
            if created:
                waiting.set()
                await asyncio.Event().wait()
            await asyncio.sleep(0)

        with mock.patch.object(main, "tracker", self.production), \
                mock.patch.object(main, "prepare_parallel_benchmark", benchmark.prepare_async), \
                mock.patch.object(Tracker, "create_project", create), \
                mock.patch.object(benchmark.asyncio, "sleep_ms", pause), \
                mock.patch.object(state, "_instances", {}), \
                mock.patch.object(self.production, "run_worker", mock.AsyncMock()) as worker:
            startup = asyncio.create_task(main.tracking_startup_task())
            await asyncio.wait_for(waiting.wait(), 2)
            startup.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await startup
            worker.assert_not_called()
        self.assertEqual(len(created), 1)
        self.assertIsNone(created[0]._journal_writer)
        self.assertFalse(self.production.is_loaded())
        self.assertEqual(state.app.stats["tracking_startup"]["state"], "loading")
        self.assertEqual(created[0].feature_count(), 0)
        # Cancellation does not erase the already committed project.
        reopened = self.keep(Tracker(self.prefix))
        self.assertEqual(len(reopened.projects), 1)
        self.assertEqual(reopened.feature_count(), 0)


if __name__ == "__main__":
    unittest.main()
