# SPDX-License-Identifier: AGPL-3.0-only
"""Cold line summaries must stay cooperative after an ordinary undo."""

from tracking_summary_read_load_fixtures import (
    TrackingSummaryReadLoadFixture
)

from support import FakeStreamWriter as ResponseWriter

from fakes import FIX
import asyncio
import json
import unittest
from unittest import mock

from support import web
from pointstore import FlashSequence
import tracking






class TestTrackingSummaryReadLoad(TrackingSummaryReadLoadFixture):




    async def test_map_and_detail_after_undo_stream_before_cold_summary_scan(self):
        for route in ("map", "line"):
            tracker, line = self.make_undone_line(route)
            coordinates, measurements = list(line["coordinates"]), list(line["measurements"])
            summary = self.reference_summary(line, coordinates, measurements)
            if route == "map":
                expected = {"project_id": tracker.active_project_id,
                    "revision": tracker._event_sequence, "lines": [{
                        "id": line["id"], "name": line["name"], "state": line["state"],
                        "vertex_count": 128, "length_m": None,
                        "coordinates": coordinates[::2][-50:]}], "points": [], "profiles": {}, "truncated": True}
                query = "limit=50"
            else:
                expected = self.reference_detail(tracker, line, coordinates, measurements, 78, 50)
                query = "line_id=%s&offset=78&limit=50" % line["id"]
            self.assertNotIn("_summary", line)  # Reference construction does not warm it.
            tracker.point_store.close_cache()
            tracker.point_store._clear_geometry()  # Exercise flash-read fallback.
            writer, batches, reads, clock = ResponseWriter(), [], [0], [0]
            original_decode = tracker.point_store._decode

            def decode(value, include_measurement=True):
                self.assertIn(b"HTTP/1.0 200 OK", writer.buf)
                self.assertIn(b"\r\n\r\n", writer.buf)
                self.assertTrue(bytes(writer.buf).split(b"\r\n\r\n", 1)[1])
                reads[0] += 1
                clock[0] += 5  # 5 ms of work per decode, including cold reads.
                return original_decode(value, include_measurement)

            async def heartbeat():
                while True:
                    batches.append(reads[0])
                    reads[0] = 0
                    await asyncio.sleep(0)

            task = asyncio.create_task(heartbeat())
            try:
                with mock.patch.object(web, "tracker", tracker), \
                        mock.patch.object(web, "_admin_allowed", return_value=True), \
                        mock.patch.object(web.time, "ticks_ms", side_effect=lambda: clock[0]), \
                        mock.patch.object(tracker.point_store, "_decode", side_effect=decode):
                    await web._handle_tracking_request(writer, "/api/tracking/" + route,
                                                       "GET", query, b"", False, {})
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            batches.append(reads[0])
            self.assertEqual(json.loads(bytes(writer.buf).split(b"\r\n\r\n", 1)[1]), expected)
            if route == "map":
                # A map preview never scans the cold summary. It reads only
                # its selected population and explicitly reports unknown length.
                self.assertEqual(sum(batches), len(expected["lines"][0]["coordinates"]))
                self.assertNotIn("_summary", line)
            else:
                self.assertGreaterEqual(sum(batches), 128)
            if route == "map":
                # 100 ms of work plus one 5-ms next() step per service turn.
                max_decodes = 21
                selected = len(expected["lines"][0]["coordinates"])
                self.assertLessEqual(max(batches), max_decodes)
                self.assertGreaterEqual(sum(count > 0 for count in batches),
                                        (selected + max_decodes - 1) // max_decodes)
            else:
                self.assertLessEqual(max(batches), 5)
                self.assertGreater(len(batches), 30)
            self.assertEqual(tracker._line_summary(line), summary)

    async def test_summary_is_single_pass_and_cached_result_needs_no_flash_reads(self):
        tracker, line = self.make_undone_line("single-pass")
        coordinates, measurements = list(line["coordinates"]), list(line["measurements"])
        expected = self.reference_summary(line, coordinates, measurements)
        tracker.point_store.close_cache()
        tracker.point_store._clear_geometry()  # Exercise flash-read fallback.
        original_getitem = FlashSequence.__getitem__

        def scalar_item(sequence, index):
            self.assertIsInstance(index, int)
            return original_getitem(sequence, index)

        with mock.patch.object(FlashSequence, "__getitem__", scalar_item), \
                mock.patch.object(tracker.point_store, "read", side_effect=AssertionError("Random read")), \
                mock.patch.object(tracker.point_store, "_decode",
                                  wraps=tracker.point_store._decode) as read:
            stream = tracker._iter_line_summary(line)
            self.assertEqual(read.call_count, 0)
            chunks = []
            for chunk in stream:
                chunks.append(chunk)
                self.assertLessEqual(read.call_count, min(len(chunks), 128))
            self.assertEqual(read.call_count, 128)
        self.assertEqual(chunks[:-1], [None] * 128)
        self.assertEqual(chunks[-1], expected)
        with mock.patch.object(tracker.point_store, "read", side_effect=AssertionError("Cache miss")):
            self.assertEqual(list(tracker._iter_line_summary(line)), [expected])
            self.assertEqual(tracker._line_summary(line), expected)

    async def test_append_during_scan_preserves_snapshot_and_newer_cache(self):
        tracker, line = self.make_undone_line("append")
        coordinates, measurements = list(line["coordinates"]), list(line["measurements"])
        expected = self.reference_summary(line, coordinates, measurements)
        stream = tracker._iter_line_summary(line)
        self.assertIsNone(next(stream))
        tracker.add_vertex(dict(FIX, lon=8.01, lon_e8=801000000), "automatic")
        current = tracker._line_summary(line)
        current_cache = dict(line["_summary"])
        self.assertEqual(list(stream)[-1], expected)
        self.assertEqual(line["_summary"], current_cache)
        self.assertEqual(tracker._line_summary(line), current)
        self.assertEqual(current["vertex_count"], 129)

    async def test_line_length_reads_each_coordinate_once_without_slicing(self):
        tracker, line = self.make_undone_line("length")
        coordinates = list(line["coordinates"])
        expected = sum(tracking._distance_m(a, b) for a, b in zip(coordinates, coordinates[1:]))
        original_getitem = FlashSequence.__getitem__

        def scalar_item(sequence, index):
            self.assertIsInstance(index, int)
            return original_getitem(sequence, index)

        with mock.patch.object(FlashSequence, "__getitem__", scalar_item), \
                mock.patch.object(tracker.point_store, "read",
                                  wraps=tracker.point_store.read) as read:
            self.assertAlmostEqual(tracker._line_length(line), expected, places=10)
            self.assertEqual(read.call_count, 128)

    async def test_append_after_undo_retains_complete_rebuilt_quality_summary(self):
        tracker, line = self.make_undone_line("undo-append")
        tracker.add_vertex(dict(FIX, lon=8.01, lon_e8=801000000), "automatic")
        coordinates, measurements = list(line["coordinates"]), list(line["measurements"])
        expected = self.reference_summary(line, coordinates, measurements)
        # Check the cache immediately: a later read must not hide a bad rebuild.
        self.assertEqual(line["_summary"]["vertex_count"], 129)
        self.assertEqual(line["_summary"]["quality_accepted_count"],
                         expected["quality_accepted_count"])
        self.assertAlmostEqual(line["_summary"]["length_m"], expected["length_m"], places=3)
        self.assertEqual(tracker._line_summary(line), expected)
        tracker.add_vertex(dict(FIX, lon=8.01002, lon_e8=801002000), "automatic")
        expected = self.reference_summary(line, list(line["coordinates"]),
                                          list(line["measurements"]))
        self.assertEqual(tracker._line_summary(line), expected)

    async def test_undo_uses_cached_length_without_eager_full_scan(self):
        tracker, line = self.make_undone_line("undo-cache")
        coordinates = list(line["coordinates"])
        expected = sum(tracking._distance_m(a, b)
                       for a, b in zip(coordinates[:-1], coordinates[1:-1]))
        tracker.point_store.close_cache()
        tracker.point_store._clear_geometry()  # Exercise flash-read fallback.
        with mock.patch.object(tracker, "_line_length", side_effect=AssertionError(
                "A cached line length must not trigger a full undo scan")):
            tracker.undo_last()
        self.assertEqual(len(line["coordinates"]), 127)
        self.assertAlmostEqual(tracker._line_lengths[line["id"]], expected, places=10)


if __name__ == "__main__":
    unittest.main()
