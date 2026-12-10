# SPDX-License-Identifier: AGPL-3.0-only
"""Periodic GC observations preserve timing boundaries and frozen samples."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest import mock

from support import main, state
from field_diagnostics import CorrectionProbe, FieldRecorder


class GcObservationTests(unittest.TestCase):
    def collect(self, durations, previous=None):
        app = SimpleNamespace(stats={} if previous is None else {"periodic_gc": previous},
                              beat=mock.Mock(), uptime_seconds=lambda: 123)
        event = asyncio.Event()
        count = [0]
        # Cross the synthetic tick boundary on the last observation.
        pairs = [(100, 100 + value) for value in durations[:-1]]
        pairs.append((1020, (1020 + durations[-1]) % 1024))
        def collected():
            count[0] += 1
            if count[0] == len(durations):
                event.set()
        def tick_diff(after, before):
            return ((after - before + 512) % 1024) - 512
        with mock.patch.object(main, "app", app), \
                mock.patch.object(main, "shutdown_event", event), \
                mock.patch.object(main, "log"), \
                mock.patch.object(main.asyncio, "sleep", mock.AsyncMock()), \
                mock.patch.object(main.gc, "collect", side_effect=collected), \
                mock.patch.object(main.gc, "mem_free", side_effect=[1000, 1500] * len(durations)), \
                mock.patch.object(main.time, "ticks_ms", side_effect=[t for pair in pairs for t in pair]), \
                mock.patch.object(main.time, "ticks_diff", side_effect=tick_diff):
            asyncio.run(main.gc_task())
        self.assertEqual(app.beat.call_count, len(durations))
        return app.stats["periodic_gc"]

    def test_reports_completed_collections_across_tick_wrap(self):
        self.assertEqual(self.collect([7, 1, 15]), {
            "count": 3, "last_ms": 15, "max_ms": 15, "free_before": 1000,
            "free_after": 1500, "at_uptime_sec": 123})

    def test_supervisor_restart_preserves_count_and_maximum(self):
        previous = {"count": 5, "last_ms": 20, "max_ms": 100,
                    "free_before": 1, "free_after": 2, "at_uptime_sec": 80}
        result = self.collect([7], previous)
        self.assertIs(result, previous)
        self.assertEqual((result["count"], result["last_ms"], result["max_ms"]), (6, 7, 100))

    def test_field_sample_keeps_its_gc_observation_when_next_collection_runs(self):
        profile = {"count": 1, "last_ms": 15, "max_ms": 15,
                   "free_before": 1000, "free_after": 1500, "at_uptime_sec": 10}
        recorder = FieldRecorder()
        recorder.enabled = True
        recorder.probe = CorrectionProbe()
        with mock.patch.dict(state.app.stats, {"periodic_gc": profile}), \
                mock.patch.object(recorder, "event") as queued:
            recorder.sample()
        self.assertEqual(queued.call_args.args[0], "sample")
        sample = queued.call_args.args[1]
        profile["count"] = 2
        self.assertEqual(sample["periodic_gc"]["count"], 1)
        self.assertIsNot(sample["periodic_gc"], profile)


if __name__ == "__main__":
    unittest.main()
