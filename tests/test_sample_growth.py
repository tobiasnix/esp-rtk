# SPDX-License-Identifier: AGPL-3.0-only
"""#41 F5 (§3.5 byte budget): the storage instrumentation's share of a field sample.

A sample is about 5.2 KB. The new fields (tracking maxima and gauges, the
recorder's open/write/close/statvfs maxima, http_busy_503 and lag_steps) may
add at most 380 bytes when they are null or 0 and 600 bytes at their widest.
Nothing new reaches the SSE stream (D20); test_live_snapshot pins that body.
"""
import json
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401 - MicroPython compatibility
from support import state
from field_diagnostics import FieldRecorder
from fakes import FIX

# §3.5 estimated the worst case at about 545 B (A17: <= 560 B) with lag_steps at
# about 170 B. With the longest leaf name of the table (journal_segment_remove)
# four lag records take about 230 B, so the exact worst case is about 580 B;
# the bound is 600 B (reported to the integrator as a spec deviation).
NULL_BUDGET, WORST_BUDGET = 380, 600
TRACKING_KEYS = ("io_max_ms", "index_writes", "index_lag_events", "storage_bytes_valid",
                 "rewrite_pending")
RECORDER_KEYS = ("open_max_ms", "write_max_ms", "close_max_ms", "statvfs_max_ms")


def without_new_fields(data):
    data = json.loads(json.dumps(data))
    data.pop("lag_steps")
    for key in TRACKING_KEYS:
        data["tracking"].pop(key)
    for key in RECORDER_KEYS:
        data["storage"].pop(key)
    data["runtime"].pop("http_busy_503")
    return data


def growth(data):
    return len(json.dumps(data)) - len(json.dumps(without_new_fields(data)))


class SampleGrowthTests(unittest.TestCase):
    def sample(self):
        import tracking
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        recorder = FieldRecorder(folder.name + "/diagnostic", segment_bytes=65536)
        writable = {"free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
                    "estimated_temporary_bytes": 16_384, "writable": True}
        captured = []
        with mock.patch.object(tracking.Tracker, "storage_capacity", return_value=writable):
            tracker = tracking.Tracker(folder.name + "/tracking.jsonl")
            try:
                tracker.create_project("Budget")
                tracker.start_line("Line", 1, fix=FIX)
                recorder.start()
                tracker.restart_diagnostics_window()
                state.app.take_lag_steps()
                recorder.event = lambda kind, data=None: captured.append(data)
                with mock.patch.dict(state._instances, {"tracking": tracker}, clear=True), \
                        mock.patch.dict(state.app.stats, {"http_busy_503": 0}):
                    recorder.sample()
            finally:
                tracker.point_store.close(); tracker._sync_journal(True)
        return captured[-1]

    def test_new_sample_fields_stay_within_budget(self):
        data = self.sample()
        self.assertIsNone(data["lag_steps"])
        self.assertEqual(data["tracking"]["io_max_ms"],
                         dict.fromkeys(("journal_flush", "index_build", "index_replace",
                                        "statvfs", "point_flush")))
        self.assertLessEqual(growth(data), NULL_BUDGET)
        widest = json.loads(json.dumps(data))
        # A stall cannot outlast the 15-s hardware watchdog (cfg.py), so no step
        # or lag exceeds 5 digits; a 15-s stall holds at most hundreds of leaf calls.
        widest["lag_steps"] = [["journal_segment_remove", 15000, 15000, 999, 15000]] * 4
        widest["tracking"].update(io_max_ms=dict.fromkeys(data["tracking"]["io_max_ms"], 99999),
                                  index_writes=9999, index_lag_events=99999,
                                  storage_bytes_valid=False, rewrite_pending=False)
        widest["storage"].update(dict.fromkeys(RECORDER_KEYS, 99999))
        widest["runtime"]["http_busy_503"] = 99999
        self.assertLessEqual(growth(widest), WORST_BUDGET)


if __name__ == "__main__":
    unittest.main()
