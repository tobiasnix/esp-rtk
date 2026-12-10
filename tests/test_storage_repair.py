# SPDX-License-Identifier: AGPL-3.0-only
"""#41 D33, D34 (with amendment R-46): rate-limited size repair, visible validity,
the deferred point-store rewrite and the back-off of failed compactions.

The repair limiter and the deferral live in the tracker; the two retry timers
(failed compaction, deferred rewrite) belong to the storage worker only, so an
explicit compaction never waits for them.
"""
from tracking_fixtures import TrackingFixture
from restore_power_cut_fixtures import fix
from fakes import FIX
import asyncio
import errno
import os
from unittest import mock

import support
import state
import pointstore
import tracking
from storage_budget_fixtures import tracker_physical
from maintenance_fixtures import FaultyOs, assert_store_reloads, called_from, survey_of


def snapshot(folder):
    result = {}
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), "rb") as source:
            result[name] = source.read()
    return result

MINUTE = 60000


class _Clock:
    """Virtual uptime for time.ticks_ms and the worker's sleeps."""

    def __init__(self, start=1000):
        self.now, self.stop_at, self.stop = start, None, asyncio.Event()

    def ticks_ms(self):
        return self.now

    async def sleep_ms(self, ms):
        self.now += ms
        if self.stop_at is not None and self.now >= self.stop_at:
            self.stop.set()
        await asyncio.sleep(0)


class StorageRepairFixture(TrackingFixture):
    def setUp(self):
        super().setUp()
        self.clock = _Clock()
        self.log = mock.MagicMock()
        for patch in (mock.patch.object(tracking.time, "ticks_ms", self.clock.ticks_ms),
                      mock.patch("uasyncio.sleep_ms", self.clock.sleep_ms),
                      support.patch_module_global("tracking", "log", self.log)):
            patch.start(); self.addCleanup(patch.stop)
        tracker = self.tracker
        tracker.create_project("Repair")
        tracker.start_line("Line A", .2, fix=FIX)
        for index in range(1, 5):
            tracker.add_vertex(fix(index))
        tracker.set_line_state("finish")
        tracker.start_line("Line B", .2)
        for index in range(1, 4):
            tracker.add_vertex(fix(index, 2))
        tracker.set_line_state("finish")
        self.app = mock.MagicMock(stats={})

    def run_worker(self, duration_ms):
        """Run the storage worker for duration_ms of virtual uptime."""
        self.clock.stop = asyncio.Event()
        self.clock.stop_at = self.clock.now + duration_ms

        async def run():
            await asyncio.wait_for(self.tracker.run_worker(), 30)
        with mock.patch.object(state, "shutdown_event", self.clock.stop), \
                mock.patch.object(state, "app", self.app):
            asyncio.run(run())

    def mix_segments(self):
        """A store whose segments mix lines: its rewrite size depends on the counter."""
        store = self.tracker.point_store
        store.segment_lines[store.segments[0]].add("line-mixed")

    def warnings(self, word):
        return [c.args for c in self.log.call_args_list if c.args[0] == "WARN" and word in c.args[2]]

    def journal_eio(self):
        real = os.stat

        def stat(path):
            if ".segment-" in path: raise OSError(errno.EIO, "io", path)
            return real(path)
        return mock.patch.object(tracking.journal.os, "stat", stat)


class RepairLimiterTests(StorageRepairFixture):
    def test_repair_runs_once_then_at_most_every_60_s(self):
        tracker = self.tracker
        tracker._storage_bytes_valid = False
        served = tracker.storage_bytes()
        with self.journal_eio(), \
                mock.patch.object(tracker, "_measure_storage_bytes",
                                  wraps=tracker._measure_storage_bytes) as measure:
            for step in range(100):
                tracker.rename_project(tracker.projects[0]["id"], "Name %d" % step)
                self.assertEqual(tracker.status()["storage_bytes"], tracker.storage_bytes())
                if step == 0:
                    self.assertEqual(measure.call_count, 1)
                self.clock.now += 1000
        # 100 s of uptime: the immediate attempt and one more after 60 s.
        self.assertEqual(measure.call_count, 2)
        self.assertFalse(tracker.storage_bytes_valid())
        self.assertGreater(tracker.storage_bytes(), served)

    def test_cached_status_still_retries_the_repair(self):
        tracker = self.tracker
        tracker._storage_bytes_valid = False
        with self.journal_eio(), \
                mock.patch.object(tracker, "_measure_storage_bytes",
                                  wraps=tracker._measure_storage_bytes) as measure:
            tracker.status()
            self.assertEqual(measure.call_count, 1)
            self.assertIsNotNone(tracker._status_cache)
            self.clock.now += 61000          # no mutation in between
            tracker.status()
            self.assertEqual(measure.call_count, 2)
        self.clock.now += 61000
        served = tracker.status()             # the repair succeeds now
        self.assertTrue(tracker.storage_bytes_valid())
        self.assertEqual(served["storage_bytes"], tracker_physical(tracker))
        tracker.point_store.segment_bytes += 7   # a counter change without an event
        self.assertEqual(tracker.status()["storage_bytes"], tracker_physical(tracker) + 7)

    def test_an_incomplete_load_measurement_leaves_the_counter_invalid(self):
        self.tracker._sync_journal(close=True); self.tracker.point_store.close()
        # Only the load's measurement fails: a stat error on a segment the
        # replay needs fails the load instead (#136, batch 6 of #138).
        measuring = called_from("_measure_storage_bytes")
        with FaultyOs(("stat", lambda path: ".segment-" in path and measuring(path), None)):
            reloaded = tracking.Tracker(self.path)
        self.addCleanup(lambda: (reloaded.point_store.close(), reloaded._sync_journal(True)))
        self.assertFalse(reloaded.storage_bytes_valid())
        self.assertEqual(reloaded.status()["storage_bytes"], tracker_physical(reloaded))
        self.assertTrue(reloaded.storage_bytes_valid())

    def test_retry_timers_survive_a_tick_wrap(self):
        # ticks_ms wraps after about 12 days; ticks_diff of an old stamp turns
        # negative. A negative difference counts as elapsed, never as "too soon".
        tracker = self.tracker
        tracker._storage_bytes_valid = False
        tracker._storage_repair_at = self.clock.now + 5000   # "in the future" after a wrap
        with mock.patch.object(tracker, "_measure_storage_bytes",
                               wraps=tracker._measure_storage_bytes) as measure:
            tracker.status()
        self.assertEqual(measure.call_count, 1)
        retry = [self.clock.now + 5000]
        tracker._checkpoint_dirty_events = tracking.CHECKPOINT_BATCH_EVENTS
        self.assertIs(tracker._idle_storage_job(retry), True)

    def test_the_idle_worker_repairs_without_status_polling(self):
        tracker = self.tracker
        store = tracker.point_store
        tracker.start_line("Line C", .2)
        tracker.add_vertex(fix(1, 3))
        store.end_unknown, tracker._storage_bytes_valid = True, False
        healthy_at = self.clock.now + 30000
        real = os.stat

        def stat(path):
            if ".pjs" in path and self.clock.now < healthy_at:
                raise OSError(errno.EIO, "io", path)
            return real(path)
        with mock.patch.object(pointstore.os, "stat", stat), \
                mock.patch.object(tracker, "status", side_effect=AssertionError("polled")), \
                mock.patch.object(tracker, "_measure_storage_bytes",
                                  wraps=tracker._measure_storage_bytes) as measure:
            self.run_worker(180000)
        self.assertFalse(store.end_unknown)
        self.assertTrue(tracker.storage_bytes_valid())
        self.assertLessEqual(measure.call_count, 4)      # once at once, then once a minute
        tracker.add_vertex(fix(2, 3))
        self.assertEqual(tracker.storage_bytes(), tracker_physical(tracker))

    def test_validity_is_in_stats_and_the_field_sample(self):
        tracker = self.tracker
        self.run_worker(200)
        stats = self.app.stats
        self.assertIs(stats["tracking_storage_bytes_valid"], True)
        self.assertEqual(stats["tracking_storage_bytes_resyncs"], 0)
        self.assertEqual(stats["tracking_rewrite_deferrals"], 0)
        self.assertIs(stats["tracking_point_writer_uncertain"], False)
        self.assertIs(tracker.diagnostics_sample()["storage_bytes_valid"], True)
        tracker._storage_bytes_valid = False
        with self.journal_eio():
            self.run_worker(200)
            self.assertIs(tracker.diagnostics_sample()["storage_bytes_valid"], False)
        self.assertIs(stats["tracking_storage_bytes_valid"], False)


class DeferredRewriteTests(StorageRepairFixture):
    def refuse_rewrite(self):
        """The checkpoint fits; the point-store rewrite would break the reserve."""
        def capacity(temporary_bytes=16384, force=False):
            return {"writable": temporary_bytes < 10 ** 8}
        return [mock.patch.object(self.tracker, "storage_capacity", side_effect=capacity),
                mock.patch.object(self.tracker.point_store, "rewrite_temporary_bytes",
                                  return_value=10 ** 9)]

    def test_unknown_size_defers_the_rewrite_and_completes_the_checkpoint(self):
        tracker = self.tracker
        self.mix_segments()
        tracker._storage_bytes_valid = False
        tracker._checkpoint_dirty_events = tracking.CHECKPOINT_BATCH_EVENTS
        with self.journal_eio(), \
                mock.patch.object(tracker.point_store, "rewrite_async") as rewrite, \
                mock.patch.object(tracker, "_retire_reactivation_metadata",
                                  wraps=tracker._retire_reactivation_metadata) as retire:
            self.run_worker(200)
            tracker.compact()
        rewrite.assert_not_called()
        self.assertEqual(retire.call_count, 2)
        self.assertEqual(tracker._checkpoint_dirty_events, 0)
        self.assertTrue(tracker._rewrite_pending)
        self.assertEqual(tracker.rewrite_deferrals, 2)
        self.assertEqual(len(self.warnings("rewrite")), 1)
        self.assertEqual(self.app.stats["tracking_write_errors"] if
                         "tracking_write_errors" in self.app.stats else 0, 0)
        assert_store_reloads(self, tracker, survey_of(tracker))

    def test_reserve_refusal_defers_the_rewrite(self):
        tracker = self.tracker
        patches = self.refuse_rewrite()
        for patch in patches: patch.start()
        try:
            with mock.patch.object(tracker.point_store, "rewrite_async") as rewrite:
                tracker.compact()
        finally:
            for patch in patches: patch.stop()
        rewrite.assert_not_called()
        self.assertTrue(tracker._rewrite_pending)
        self.assertEqual(tracker.rewrite_deferrals, 1)
        self.assertEqual(len(self.warnings("rewrite")), 1)
        self.assertGreater(tracker._checkpoint_order, 0)
        assert_store_reloads(self, tracker, survey_of(tracker))

    def test_a_deferred_rewrite_waits_for_the_next_regular_compaction(self):
        # #41 R-53: no compaction is started for a deferred rewrite; the next
        # regular compaction (dirty events, explicit maintenance) performs it.
        tracker = self.tracker
        checkpoints = []
        write_checkpoint = tracker._write_checkpoint

        def checkpoint():
            checkpoints.append(self.clock.now); return write_checkpoint()
        patches = self.refuse_rewrite()
        for patch in patches: patch.start()
        try: tracker.compact()
        finally:
            for patch in patches: patch.stop()
        self.assertTrue(tracker._rewrite_pending)
        with mock.patch.object(tracker, "_write_checkpoint", side_effect=checkpoint):
            self.run_worker(25 * MINUTE)
        self.assertEqual(checkpoints, [])
        self.assertTrue(tracker._rewrite_pending)
        assert_store_reloads(self, tracker, survey_of(tracker))
        tracker._checkpoint_dirty_events = tracking.CHECKPOINT_BATCH_EVENTS
        with mock.patch.object(tracker.point_store, "rewrite_async",
                               wraps=tracker.point_store.rewrite_async) as rewrite:
            self.run_worker(1000)
        self.assertEqual(rewrite.call_count, 1)
        self.assertFalse(tracker._rewrite_pending)
        self.assertEqual(tracker.rewrite_deferrals, 1)
        self.assertEqual(len(self.warnings("rewrite")), 1)
        self.assertEqual(tracker.storage_bytes(), tracker_physical(tracker))
        assert_store_reloads(self, tracker, survey_of(tracker))

    def test_after_a_reboot_the_idle_worker_starts_no_compaction(self):
        # #41 R-53: the load does not reconstruct a pending rewrite; space of
        # deleted lines waits for the next regular compaction, as in rc9.
        tracker = self.tracker
        keep = tracker.projects[0]["id"]
        tracker._sequence = 400
        gone = tracker.create_project("Gone")
        tracker.start_line("Gone line", .2)
        for index in range(1, 4):
            tracker.add_vertex(fix(index, 6))
        tracker.set_line_state("finish")
        tracker.select_project(keep)
        tracker.delete_project(gone["id"])
        patches = self.refuse_rewrite()
        for patch in patches: patch.start()
        try: tracker.compact()
        finally:
            for patch in patches: patch.stop()
        self.assertTrue(tracker._rewrite_pending)
        tracker._sync_journal(close=True); tracker.point_store.close()
        rebooted = tracking.Tracker(self.path)
        self.addCleanup(lambda: (rebooted.point_store.close(), rebooted._sync_journal(True)))
        self.assertFalse(rebooted._rewrite_pending)
        before = snapshot(self.tmp.name)
        self.tracker = rebooted
        self.run_worker(15 * MINUTE)
        self.assertEqual(snapshot(self.tmp.name), before)
        assert_store_reloads(self, rebooted, survey_of(rebooted))

    def test_next_compaction_performs_a_pending_rewrite(self):
        tracker = self.tracker
        patches = self.refuse_rewrite()
        for patch in patches: patch.start()
        try: tracker.compact()
        finally:
            for patch in patches: patch.stop()
        self.assertTrue(tracker._rewrite_pending)
        with mock.patch.object(tracker.point_store, "rewrite_async",
                               wraps=tracker.point_store.rewrite_async) as rewrite:
            tracker.compact()
        self.assertEqual(rewrite.call_count, 1)
        self.assertFalse(tracker._rewrite_pending)
        assert_store_reloads(self, tracker, survey_of(tracker))


class CompactionBackOffTests(StorageRepairFixture):
    def failing_compaction(self):
        return mock.patch.object(self.tracker, "_write_checkpoint",
                                 side_effect=OSError(errno.EIO, "io"))

    def test_failed_compaction_backs_off_60_s(self):
        tracker = self.tracker
        tracker._checkpoint_dirty_events = tracking.CHECKPOINT_BATCH_EVENTS
        attempts = []
        with self.failing_compaction() as checkpoint:
            checkpoint.side_effect = lambda: (attempts.append(self.clock.now),
                                              (_ for _ in ()).throw(OSError(errno.EIO, "io")))
            # Before #41 a failed compaction was retried every 50 ms.
            self.run_worker(125000)
        self.assertEqual(len(attempts), 3)
        self.assertGreaterEqual(attempts[1] - attempts[0], MINUTE)
        self.assertGreaterEqual(attempts[2] - attempts[1], MINUTE)
        self.assertEqual(self.app.stats["tracking_write_errors"], 3)
        self.assertFalse(tracker.storage_busy)
        assert_store_reloads(self, tracker, survey_of(tracker))
        self.run_worker(1000)
        self.assertEqual(tracker._checkpoint_dirty_events, 0)
        assert_store_reloads(self, tracker, survey_of(tracker))

    def test_only_the_rc9_triggers_start_an_idle_compaction(self):
        tracker = self.tracker
        tracker._rewrite_pending = True
        retry = [None]
        self.assertIs(tracker._idle_storage_job(retry), False)   # never for a rewrite alone
        tracker._checkpoint_dirty_events = tracking.CHECKPOINT_BATCH_EVENTS
        self.assertIs(tracker._idle_storage_job(retry), True)
        retry[0] = self.clock.now - 1000              # a compaction failed a second ago
        self.assertIs(tracker._idle_storage_job(retry), False)

    def test_explicit_compaction_bypasses_the_worker_back_off(self):
        tracker = self.tracker
        tracker._checkpoint_dirty_events = tracking.CHECKPOINT_BATCH_EVENTS
        with self.failing_compaction():
            self.run_worker(500)
        self.assertFalse(tracker.storage_busy)
        before = tracker._checkpoint_order
        tracker.compact()                    # at once: no worker timer applies
        self.assertGreater(tracker._checkpoint_order, before)
        patches = DeferredRewriteTests.refuse_rewrite(self)
        for patch in patches: patch.start()
        try:
            tracker.compact()
            self.run_worker(200)             # the worker's deferred-rewrite timer starts
        finally:
            for patch in patches: patch.stop()
        with mock.patch.object(tracker.point_store, "rewrite_async",
                               wraps=tracker.point_store.rewrite_async) as rewrite:
            tracker.compact()                # explicit: no worker timer applies
        self.assertEqual(rewrite.call_count, 1)
        self.assertFalse(tracker._rewrite_pending)
        self.assertFalse(tracker.storage_busy)
        assert_store_reloads(self, tracker, survey_of(tracker))


class _Dropping:
    """A writer whose bytes never reach flash (a later sync that does not commit)."""

    def __init__(self, handle): self.handle = handle
    def write(self, data): return len(data)
    def flush(self): pass
    def close(self): self.handle.close()


class DurabilityGuardTests(StorageRepairFixture):
    """#41 R-53 (incident review 2): no compaction starts while point
    durability is unresolved; it refuses before writing anything."""

    def diverge(self):
        """RAM indexes one point more than flash holds; the measurement notices."""
        tracker = self.tracker
        tracker.start_line("Line D", .2)
        tracker.add_vertex(fix(1, 7))
        store = tracker.point_store
        real = store._writer
        store._writer = _Dropping(real)
        tracker.add_vertex(fix(2, 7))
        tracker._measure_storage_bytes(adopt=True)
        self.assertTrue(store.writer_uncertain)
        store._writer = real

    def test_an_explicit_compaction_refuses_and_touches_no_file(self):
        tracker = self.tracker
        tracker.compact()                      # a checkpoint (and .previous later) exists
        tracker.rename_project(tracker.projects[0]["id"], "Second checkpoint")
        tracker.compact()
        self.diverge()
        tracker._sync_journal(close=False)
        before = snapshot(self.tmp.name)
        with self.assertRaisesRegex(OSError, "durability"):
            tracker.compact()
        self.assertEqual(snapshot(self.tmp.name), before)
        self.assertFalse(tracker.storage_busy)
        # The store reloads to the state on flash: without the point flash lacks.
        fresh = tracking.Tracker(self.path)
        try:
            self.assertEqual(fresh.feature_count(), tracker.feature_count() - 1)
        finally:
            fresh.point_store.close(); fresh._sync_journal(True)

    def test_every_unresolved_state_refuses(self):
        tracker = self.tracker
        store = tracker.point_store
        for name in ("writer_uncertain", "end_unknown", "bytes_uncertain"):
            with self.subTest(state=name):
                setattr(store, name, True)
                try:
                    with self.assertRaisesRegex(OSError, "durability"):
                        tracker.compact()
                finally:
                    setattr(store, name, False)
        tracker.compact()                      # resolved: compaction runs again

    def test_the_worker_backs_off_and_logs_once(self):
        tracker = self.tracker
        self.diverge()
        tracker._checkpoint_dirty_events = tracking.CHECKPOINT_BATCH_EVENTS
        with mock.patch.object(tracker, "_write_checkpoint") as checkpoint:
            self.run_worker(150000)
        checkpoint.assert_not_called()
        self.assertEqual(self.app.stats["tracking_write_errors"], 3)   # t=0, 60 s, 120 s
        errors = [c.args for c in self.log.call_args_list
                  if c.args[0] == "ERROR" and "durability" in c.args[2]]
        self.assertEqual(len(errors), 1)


class WindowGaugeTests(StorageRepairFixture):
    """D20, D31: per-sample maxima and counts reset; the gauges do not."""

    IO_SLOTS = ("journal_flush", "index_build", "index_replace", "statvfs", "point_flush")

    def test_io_maxima_and_index_writes_reset_per_sample(self):
        tracker = self.tracker
        tracker.restart_diagnostics_window()
        tracker._write_index()
        tracker.rename_project(tracker.projects[0]["id"], "Window")
        tracker.start_line("Window line", .2)
        tracker.add_vertex(fix(9, 4))
        first = tracker.diagnostics_sample()
        self.assertEqual(sorted(first["io_max_ms"]), sorted(self.IO_SLOTS))
        for slot in ("journal_flush", "index_build", "index_replace", "point_flush"):
            self.assertIsInstance(first["io_max_ms"][slot], int, slot)
        self.assertEqual(first["index_writes"], 1)
        second = tracker.diagnostics_sample()
        self.assertEqual(second["io_max_ms"], dict((slot, None) for slot in self.IO_SLOTS))
        self.assertEqual(second["index_writes"], 0)

    def test_index_lag_is_a_gauge(self):
        tracker = self.tracker
        tracker.rename_project(tracker.projects[0]["id"], "Lagging")
        first = tracker.diagnostics_sample()
        second = tracker.diagnostics_sample()
        self.assertGreater(first["index_lag_events"], 0)
        self.assertEqual(second["index_lag_events"], first["index_lag_events"])
        tracker._write_index()
        self.assertEqual(tracker.diagnostics_sample()["index_lag_events"], 0)

    def test_validity_and_rewrite_pending_are_gauges(self):
        tracker = self.tracker
        tracker._storage_bytes_valid = False
        tracker._rewrite_pending = True
        with self.journal_eio():
            for _ in range(2):
                sample = tracker.diagnostics_sample()
                self.assertIs(sample["storage_bytes_valid"], False)
                self.assertIs(sample["rewrite_pending"], True)


if __name__ == "__main__":
    import unittest
    unittest.main()
