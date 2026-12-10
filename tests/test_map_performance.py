# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic sampled-map read bounds, contracts and cancellation."""
import asyncio
import tempfile
import unittest
from unittest import mock

import export_case
from benchmark_map import ReadProbe
from support import web


class TestMapPerformance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.payload = export_case.large_export_payload(lines=2, vertices_per_line=1750, points=1)
        cls.tracker = export_case.build(cls.tmp.name, cls.payload)

    @classmethod
    def tearDownClass(cls):
        export_case.close(cls.tracker)
        cls.tmp.cleanup()

    def setUp(self):
        # Exercise the bounded flash fallback independently of optional boot
        # geometry evidence. The cache acceptance case warms it explicitly.
        self.tracker.point_store._clear_geometry()

    def test_cold_boot_geometry_avoids_all_map_flash_reads(self):
        store = self.tracker.point_store
        store.close()
        store.load()
        probe = ReadProbe()
        result = probe.run(self.tracker)
        self.assertEqual(result['decodes'], 0)
        self.assertEqual(result['opens'], 0)
        self.assertEqual(result['read_bytes'], 0)
        self.assertEqual(store._geometry_count, 3500)
        preview = self.tracker.map_data(project_id=export_case.PROJECT_ID)
        for index, line in enumerate(preview['lines']):
            self.assertEqual(line['coordinates'],
                self.payload['projects'][0]['lines'][index]['coordinates'][252:1750:3])

    def test_3500_vertices_decode_only_selected_rows_and_gather_blocks(self):
        for missing in (False, True):
            with self.subTest(missing_summary=missing):
                probe = ReadProbe()
                result = probe.run(self.tracker, missing)
                self.assertEqual(result['decodes'], 1000)
                self.assertLessEqual(result['opens'], len(self.tracker.point_store.segments))
                # The two sampled starts can seek past an unused prefix. No
                # seek per preview vertex, and no hidden full summary pass.
                self.assertLessEqual(result['seeks'], 2)
                self.assertLess(result['read_bytes'], 1_600_000)
                self.assertTrue(result['closed'])
                self.assertEqual(self.tracker.point_store._cache, {})

    def test_sampled_geometry_length_quality_and_delta_contract(self):
        lines = self.tracker.projects[0]['lines']
        for line in lines:
            self.tracker._line_summary(line)
        expected_lengths = [round(line['_summary']['length_m'], 3) for line in lines]
        preview = self.tracker.map_data(project_id=export_case.PROJECT_ID)
        self.assertTrue(preview['truncated'])
        for index, line in enumerate(preview['lines']):
            self.assertEqual(line['vertex_count'], 1750)
            self.assertEqual(line['length_m'], expected_lengths[index])
            self.assertEqual(line['coordinates'],
                             self.payload['projects'][0]['lines'][index]['coordinates'][252:1750:3])
        asset = preview['points'][0]
        expected_quality = self.payload['projects'][0]['points'][0]['measurement']['quality']
        self.assertEqual(asset['measurement']['quality'],
                         {key: expected_quality[key] for key in ('accepted', 'reasons')})
        self.assertTrue(preview['profiles'])
        delta = self.tracker.map_data(project_id=export_case.PROJECT_ID,
                                     since_revision=preview['revision'])
        self.assertTrue(delta['delta'])
        self.assertEqual(delta['changes'], [])
        # Invalid summaries never return a stale or invented zero length.
        for line in lines:
            line['_summary']['vertex_count'] -= 1
        cold = self.tracker.map_data(project_id=export_case.PROJECT_ID)
        self.assertEqual([line['length_m'] for line in cold['lines']], [None, None])

    def test_cached_map_disconnect_closes_stream_and_retry_has_exact_geometry(self):
        store = self.tracker.point_store
        store.close()
        store.load()
        counts = {'chunks': 0, 'closed': False}
        def chunks():
            source = self.tracker.iter_map_data(project_id=export_case.PROJECT_ID)
            try:
                for chunk in source:
                    counts['chunks'] += 1
                    yield chunk
            finally:
                source.close()
                counts['closed'] = True
        class ResponseWriter:
            drains = 0
            def write(self, value): pass
            async def drain(self):
                self.drains += 1
                if self.drains == 2:
                    raise OSError('disconnected')
        with self.assertRaisesRegex(OSError, 'disconnected'):
            asyncio.run(web._send_tracking_json_stream(ResponseWriter(), chunks(),
                pace_ms=20, drain_timeout_sec=1))
        self.assertTrue(counts['closed'])
        self.assertLessEqual(counts['chunks'], 36)
        retry = self.tracker.map_data(project_id=export_case.PROJECT_ID)
        self.assertEqual(retry['lines'][0]['coordinates'],
            self.payload['projects'][0]['lines'][0]['coordinates'][252:1750:3])

    def test_disconnected_map_stops_at_next_1k_drain_and_closes_files(self):
        probe = ReadProbe()
        decodes = [0]
        original = self.tracker.point_store._decode
        def counted(value, include_measurement=True):
            decodes[0] += 1
            return original(value, include_measurement)
        class ResponseWriter:
            def write(self, value): pass
            async def drain(self):
                if decodes[0]: raise OSError('disconnected')
        async def send():
            chunks = self.tracker.iter_map_data(project_id=export_case.PROJECT_ID)
            await web._send_tracking_json_stream(ResponseWriter(), chunks,
                drain_timeout_sec=1)
        with mock.patch('pointstore.open', probe.open, create=True), \
                mock.patch.object(self.tracker.point_store, '_decode', counted):
            with self.assertRaisesRegex(OSError, 'disconnected'):
                asyncio.run(send())
            self.assertGreater(decodes[0], 0)
            self.assertLessEqual(decodes[0], 32)
            self.assertTrue(all(handle.closed for handle in probe.handles))
            # A retry begins immediately and owns no stale open reader.
            self.assertEqual(len(self.tracker.map_data()['lines']), 2)

    def test_larger_map_buffers_bound_flash_fallback_disconnect_work(self):
        for aggregate_bytes, maximum in ((1536, 48), (2048, 64)):
            with self.subTest(aggregate_bytes=aggregate_bytes):
                probe, decodes = ReadProbe(), [0]
                original = self.tracker.point_store._decode
                def counted(value, include_measurement=True):
                    decodes[0] += 1
                    return original(value, include_measurement)
                class Writer:
                    def write(self, value): pass
                    async def drain(self):
                        if decodes[0]: raise OSError('disconnected')
                async def send():
                    chunks = self.tracker.iter_map_data(project_id=export_case.PROJECT_ID)
                    await web._send_tracking_json_stream(Writer(), chunks,
                        pace_ms=20, drain_timeout_sec=1, drain_handoff=True,
                        aggregate_bytes=aggregate_bytes)
                with mock.patch('pointstore.open', probe.open, create=True), \
                        mock.patch.object(self.tracker.point_store, '_decode', counted):
                    with self.assertRaisesRegex(OSError, 'disconnected'):
                        asyncio.run(send())
                self.assertGreater(decodes[0], 0)
                self.assertLessEqual(decodes[0], maximum)
                self.assertTrue(probe.handles)
                self.assertTrue(all(handle.closed for handle in probe.handles))

    def test_stalled_drain_deadline_closes_selected_reader(self):
        probe = ReadProbe()
        class ResponseWriter:
            closed = False
            def write(self, value): pass
            def close(self): self.closed = True
            async def drain(self):
                if probe.handles:
                    await asyncio.Event().wait()
        writer = ResponseWriter()
        async def send():
            chunks = self.tracker.iter_map_data(project_id=export_case.PROJECT_ID)
            await web._send_tracking_json_stream(writer, chunks, drain_timeout_sec=0.01)
        with mock.patch('pointstore.open', probe.open, create=True):
            with self.assertRaises(asyncio.TimeoutError):
                asyncio.run(send())
        self.assertTrue(probe.handles)
        self.assertTrue(all(handle.closed for handle in probe.handles))

    def test_map_dispatch_closes_failed_socket_before_generic_error_handler(self):
        class ResponseWriter:
            closed = False
            def write(self, value): pass
            def close(self): self.closed = True
            async def drain(self): raise OSError('disconnected')
        writer = ResponseWriter()
        with mock.patch.object(web, 'tracker', self.tracker), \
                mock.patch.object(web, '_admin_allowed', return_value=True):
            with self.assertRaisesRegex(OSError, 'disconnected'):
                asyncio.run(web._handle_tracking_request(writer, '/api/tracking/map',
                    'GET', 'project_id=' + export_case.PROJECT_ID, b'', False, {}))
        self.assertTrue(writer.closed)

    def test_http_timeout_does_not_retry_partial_drain_before_native_close(self):
        from http_request_fixtures import FakeReader, FakeHttpWriter
        probe = ReadProbe()
        class Writer(FakeHttpWriter):
            drains = 0
            socket_closed = False
            async def drain(self):
                self.drains += 1
                if probe.handles:
                    # MicroPython retains the entire out_buf if cancellation
                    # interrupts a partial drain. Retrying would replay bytes.
                    await asyncio.Event().wait()
            def close(self):
                pass  # MicroPython closes the socket only in wait_closed.
            async def wait_closed(self):
                self.socket_closed = True
        writer = Writer()
        sender = web._send_tracking_json_stream
        async def short_deadline(*args, **kwargs):
            self.assertEqual(kwargs['drain_timeout_sec'], 1)
            kwargs['drain_timeout_sec'] = 0.01
            await sender(*args, **kwargs)
        connections = web._http_connections
        async def request():
            await asyncio.wait_for(web.handle_http_client(FakeReader(
                b'GET /api/tracking/map HTTP/1.0\r\n\r\n'), writer), 0.2)
        with mock.patch.object(web, 'tracker', self.tracker), \
                mock.patch.object(web, '_admin_allowed', return_value=True), \
                mock.patch.object(web, '_send_tracking_json_stream', short_deadline), \
                mock.patch.object(web, '_diagnose_failure'), \
                mock.patch('pointstore.open', probe.open, create=True):
            asyncio.run(request())
        self.assertEqual(writer.drains, 2)
        self.assertTrue(writer.socket_closed)
        self.assertTrue(probe.handles)
        self.assertTrue(all(handle.closed for handle in probe.handles))
        self.assertEqual(web._http_connections, connections)
        self.assertEqual(bytes(writer.data).count(b'HTTP/1.0 '), 1)
        self.assertEqual(len(self.tracker.map_data()['lines']), 2)


if __name__ == '__main__': unittest.main()
