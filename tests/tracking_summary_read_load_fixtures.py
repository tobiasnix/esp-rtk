# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for tracking summary read load; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
from support import FakeStreamWriter as ResponseWriter
from fakes import FIX
import copy
import datetime
import os
import tempfile
import unittest
from unittest import mock
import tracking

class TrackingSummaryReadLoadFixture(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="esp-rtk-summary-")
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.object(tracking.Tracker, "storage_capacity", return_value={
            "free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
            "estimated_temporary_bytes": 16_384, "writable": True})
        patcher.start()
        self.addCleanup(patcher.stop)
    def make_undone_line(self, name):
        tracker = tracking.Tracker(os.path.join(self.tmp.name, name))
        self.addCleanup(tracker.point_store.close)
        self.addCleanup(tracker._sync_journal, True)
        tracker.create_project("Cold summary")
        line = tracker.start_line("Route", 0.2, recording_mode="route")
        previous_lon_e8 = FIX["lon_e8"]
        for index in range(129):
            lon_e8 = FIX["lon_e8"] + index * 2000
            if index % 11 == 0:
                lon_e8 += 10000
            if index % 7 == 0 and index:
                lon_e8 = previous_lon_e8
            fix = dict(FIX, lon=lon_e8 / 1e8, lon_e8=lon_e8, alt=FIX["alt"] + (index % 3) * 0.8,
                       alt_mm=FIX["alt_mm"] + (index % 3) * 800)
            if index % 13 == 0:
                fix.update(qual=1, fix_status_text="GPS_FIX", receiver_accuracy=None)
            tracker.add_vertex(fix, "automatic")
            previous_lon_e8 = lon_e8
        tracker.undo_last()
        self.assertNotIn("_summary", line)
        self.assertEqual(len(line["coordinates"]), 128)
        return tracker, line
    @staticmethod
    def reference_summary(line, coordinates, measurements):
        gaps = [tracking._distance_m(a, b) for a, b in zip(coordinates, coordinates[1:])]
        steps = [abs(b[2] - a[2]) / 1000 for a, b in zip(coordinates, coordinates[1:])]
        length = sum(gaps)
        warnings = []
        if len(coordinates) < 2: warnings.append("not_enough_line_points")
        if any(gap < 0.05 for gap in gaps): warnings.append("overlapping_line_points")
        if len(coordinates) >= 2 and length < 0.05:
            warnings.append("line_has_no_horizontal_length")
        if any(gap > tracking.MAX_LINE_GAP_M for gap in gaps):
            warnings.append("large_line_gaps")
        if any(step > tracking.MAX_VERTICAL_STEP_M for step in steps):
            warnings.append("large_vertical_steps")
        return {"id": line["id"], "name": line["name"], "state": line["state"],
            "created_at": line.get("created_at"), "finished_at": line.get("finished_at"),
            "recording_mode": line["recording_mode"], "vertex_count": len(coordinates),
            "length_m": round(length, 3), "quality_accepted_count": sum(
                bool((item.get("quality") or {}).get("accepted")) for item in measurements),
            "quality_total_count": len(measurements), "warnings": warnings,
            "large_gap_count": sum(gap > tracking.MAX_LINE_GAP_M for gap in gaps),
            "max_gap_m": round(max(gaps, default=0.0), 3),
            "large_vertical_step_count": sum(
                step > tracking.MAX_VERTICAL_STEP_M for step in steps),
            "max_vertical_step_m": round(max(steps, default=0.0), 3),
            "legacy_vertex_count": sum(
                item.get("precision") == "legacy_float32" for item in measurements),
            "finish_diagnostics": line.get("finish_diagnostics")}
    def reference_detail(self, tracker, line, coordinates, measurements, offset, limit):
        result = self.reference_summary(line, coordinates, measurements)
        end = min(len(coordinates), len(measurements), offset + limit)
        vertices = []
        for index in range(offset, end):
            coordinate, value = coordinates[index], measurements[index]
            previous = coordinates[index - 1] if index else None
            quality = copy.deepcopy(value.get("quality") or {})
            profile = tracker.profiles.get(value.get("profile_id"))
            if profile:
                quality["limits"] = copy.deepcopy(profile["limits"])
            vertex = {"number": index + 1, "coordinate": coordinate,
                "segment_length_m": round(tracking._distance_m(previous, coordinate), 3)
                    if previous else None,
                "vertical_step_m": round((coordinate[2] - previous[2]) / 1000, 3)
                    if previous else None, "quality": quality}
            vertex.update((key, value.get(key)) for key in (
                "precision", "source", "fix_status", "satellites", "hdop",
                "correction_age_sec", "receiver_accuracy", "accuracy_observation"))
            # recorded_at counts seconds since 2000-01-01T00:00:00Z; derived independently.
            stamp = datetime.datetime(2000, 1, 1, tzinfo=datetime.timezone.utc) + \
                datetime.timedelta(seconds=value["recorded_at"])
            vertex.update(recorded_at_utc=stamp.strftime("%Y-%m-%dT%H:%M:%SZ"),
                          clock_unsynced=not 2024 <= stamp.year <= 2099)
            vertices.append(vertex)
        result.update(vertices=vertices, vertex_offset=offset,
                      vertices_returned=len(vertices), has_more_vertices=end < len(coordinates))
        return result


__all__ = [
    'FIX',
    'TrackingSummaryReadLoadFixture',
    'ResponseWriter',
]
