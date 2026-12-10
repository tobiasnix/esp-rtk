# SPDX-License-Identifier: AGPL-3.0-only
"""Event-loop lag ticker: per-tick lag, boot maximum, recorder window maximum."""
import asyncio
import inspect
import unittest
from unittest import mock

from support import main, state, cfg
import fsutil


class TestLoopLag(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for patcher in (mock.patch.dict(state.app.stats, {"loop_lag_ms": 0, "loop_lag_max_ms": 0,
                                                          "loop_lag_step": None,
                                                          "loop_lag_steps_dropped": 0}),
                        mock.patch.object(state.app, "_loop_lag_window_max_ms", None),
                        mock.patch.object(state.app, "_lag_steps", None, create=True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    async def run_ticker(self, intervals, start=1000, period=None, steps=None):
        """steps[i], when given, is what storage leaves note during interval i."""
        clock = [start]
        stop = asyncio.Event()

        async def sleep_ms(ms):
            self.assertEqual(ms, 100)
            clock[0] += intervals.pop(0)
            if steps:
                step = steps.pop(0)
                if step: fsutil.STORAGE_STEP[:] = step
            if not intervals:
                stop.set()

        patches = [mock.patch.object(main, "shutdown_event", stop),
                   mock.patch.object(main.asyncio, "sleep_ms", sleep_ms, create=True),
                   mock.patch.object(main.time, "ticks_ms",
                                     lambda: clock[0] % period if period else clock[0], create=True)]
        if period:
            patches.append(mock.patch.object(
                main.time, "ticks_diff",
                lambda a, b: (a - b + period // 2) % period - period // 2, create=True))
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        await main.loop_lag_task()

    def test_note_clamps_and_keeps_boot_maximum(self):
        state.app.note_loop_lag(-5)
        self.assertEqual(state.app.stats["loop_lag_ms"], 0)
        self.assertEqual(state.app.take_loop_lag_window_max(), 0)
        state.app.note_loop_lag(700); state.app.note_loop_lag(20)
        self.assertEqual((state.app.stats["loop_lag_ms"], state.app.stats["loop_lag_max_ms"]), (20, 700))
        self.assertEqual(state.app.take_loop_lag_window_max(), 700)
        self.assertEqual(state.app.stats["loop_lag_max_ms"], 700)

    def test_window_is_none_without_a_tick(self):
        self.assertIsNone(state.app.take_loop_lag_window_max())
        state.app.note_loop_lag(30); state.app.take_loop_lag_window_max()
        self.assertIsNone(state.app.take_loop_lag_window_max())

    async def test_ticker_reports_interval_minus_tick(self):
        await self.run_ticker([100, 130, 100, 1600, 90])
        self.assertEqual((state.app.stats["loop_lag_max_ms"], state.app.stats["loop_lag_ms"]), (1500, 0))
        self.assertEqual(state.app.take_loop_lag_window_max(), 1500)

    async def test_ticker_survives_tick_wrap(self):
        await self.run_ticker([130, 100], start=(1 << 30) - 50, period=1 << 30)
        self.assertEqual(state.app.stats["loop_lag_max_ms"], 30)

    async def test_lag_over_one_second_copies_max_sum_and_count(self):
        step = fsutil.STORAGE_STEP
        await self.run_ticker([100, 1600, 100],
                              steps=[None, ["journal_flush", 900, 1300, 3], None])
        expected = ["journal_flush", 900, 1300, 3, 1500]
        self.assertEqual(state.app.stats["loop_lag_step"], expected)
        self.assertEqual(state.app.take_lag_steps(), [expected])
        self.assertIs(fsutil.STORAGE_STEP, step)
        self.assertEqual(step, [None, 0, 0, 0])
        # A stall without any tagged leaf is recorded as unknown, never as "not storage".
        await self.run_ticker([1250], steps=[None])
        self.assertEqual(state.app.take_lag_steps(), [[None, 0, 0, 0, 1150]])

    async def test_short_lag_copies_nothing_and_resets_the_step(self):
        await self.run_ticker([100, 900, 100], steps=[None, ["statvfs", 700, 700, 1], None])
        self.assertIsNone(state.app.take_lag_steps())
        self.assertIsNone(state.app.stats["loop_lag_step"])
        self.assertEqual(fsutil.STORAGE_STEP, [None, 0, 0, 0])

    async def test_lag_steps_are_bounded_per_sample(self):
        await self.run_ticker([1200 + index for index in range(6)],
                              steps=[["point_write", index, index, 1] for index in range(6)])
        steps = state.app.take_lag_steps()
        self.assertEqual([item[4] for item in steps], [1100, 1101, 1102, 1103])
        self.assertEqual(state.app.stats["loop_lag_steps_dropped"], 2)
        self.assertEqual(state.app.stats["loop_lag_step"], ["point_write", 5, 5, 1, 1105])
        self.assertIsNone(state.app.take_lag_steps())

    def test_ticker_runs_in_normal_and_safe_mode_but_is_not_watched(self):
        self.assertEqual(inspect.getsource(main.main).count('supervise("loop_lag", loop_lag_task)'), 2)
        self.assertNotIn("loop_lag", cfg.WATCHED_TASKS)


if __name__ == "__main__":
    unittest.main()
