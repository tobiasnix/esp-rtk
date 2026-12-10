# SPDX-License-Identifier: AGPL-3.0-only
"""Map pacing distinguishes guaranteed task handoffs from immediate drains."""
import asyncio
import unittest
from unittest import mock

from support import web


class TestMapSenderPacing(unittest.IsolatedAsyncioTestCase):
    async def run_sender(self, handoff, timeout=1, pace=20, chunk_size=600):
        clock, progress, own_yields = [0], [0], []
        consumed, body = [0], bytearray()
        original_sleep = asyncio.sleep

        class Writer:
            drains = 0
            def write(self, data): body.extend(data)
            async def drain(self):
                # A writable stream's coroutine returns without suspending.
                # wait_for must still hand control to its separately-run task.
                self.drains += 1
                clock[0] += 100

        async def sleep_ms(ms):
            own_yields.append(consumed[0])
            clock[0] += ms
            await original_sleep(0)

        async def heartbeat():
            while True:
                progress[0] += 1
                await original_sleep(0)

        def chunks():
            yield '['
            for _ in range(20):
                consumed[0] += 1
                clock[0] += 5
                yield 'x' * chunk_size

        report, writer = {}, Writer()
        task = asyncio.create_task(heartbeat())
        try:
            with mock.patch.object(web.time, 'ticks_ms', side_effect=lambda: clock[0]), \
                    mock.patch.object(web.asyncio, 'sleep_ms', side_effect=sleep_ms):
                await web._send_tracking_json_stream(writer, chunks(), pace_ms=pace,
                    report=report, drain_timeout_sec=timeout, drain_handoff=handoff)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        return report, writer.drains, own_yields, progress[0], bytes(body)

    async def test_timed_drain_handoff_avoids_duplicate_yield_without_starving_peer(self):
        old = await self.run_sender(False)
        changed = await self.run_sender(True)
        self.assertGreater(old[0]['yields'], 0)
        self.assertEqual(changed[0]['yields'], 0)
        self.assertGreaterEqual(changed[3], changed[1])
        self.assertEqual(changed[1], old[1])
        self.assertEqual(changed[4], old[4])
        self.assertEqual(changed[0]['bytes'], old[0]['bytes'])

    async def test_unbounded_immediate_drain_keeps_explicit_fairness(self):
        report, _drains, yields, peer, _body = await self.run_sender(True, timeout=None)
        self.assertGreater(report['yields'], 0)
        self.assertTrue(yields)
        self.assertGreater(peer, 0)

    async def test_default_chunk_pacing_is_unchanged_even_with_timed_drains(self):
        changed = await self.run_sender(True, pace=None)
        self.assertEqual(changed[0]['yields'], 5)
        self.assertEqual(changed[2], [4, 8, 12, 16, 20])

    async def test_aggregation_options_preserve_bytes_and_enforce_hard_cap(self):
        payload = ['['] + ['x' * 100 for _ in range(100)] + [']']
        expected = ''.join(payload).encode()
        totals = {}
        for requested, cap in ((0, 1024), (1024, 1024), (1536, 1536),
                               (2048, 2048), (1000000, 2048)):
            class Writer:
                def __init__(self): self.parts = []
                def write(self, value): self.parts.append(bytes(value))
                async def drain(self): pass
            writer = Writer()
            await web._send_tracking_json_stream(writer, iter(payload), pace_ms=20,
                drain_timeout_sec=1, drain_handoff=True, aggregate_bytes=requested)
            self.assertEqual(b''.join(writer.parts[1:]), expected)
            self.assertLessEqual(max(map(len, writer.parts[1:])), cap)
            totals[requested] = len(writer.parts)
        self.assertEqual(totals[0], totals[1024])
        self.assertEqual(totals[1000000], totals[2048])
        self.assertLess(totals[1536], totals[1024])
        self.assertLess(totals[2048], totals[1536])

    async def test_timed_handoff_cancels_blocked_drain_and_closes_generator(self):
        closed = {'drain': False, 'source': False}
        class Writer:
            def write(self, data): pass
            async def drain(self):
                try:
                    await asyncio.Event().wait()
                finally:
                    closed['drain'] = True
        def chunks():
            try:
                yield '['
                yield ']'
            finally:
                closed['source'] = True
        with self.assertRaises(asyncio.TimeoutError):
            await web._send_tracking_json_stream(Writer(), chunks(), pace_ms=20,
                drain_timeout_sec=0.01, drain_handoff=True)
        self.assertEqual(closed, {'drain': True, 'source': True})

    async def test_small_chunks_still_yield_at_elapsed_work_deadline(self):
        report, _drains, yields, peer, _body = await self.run_sender(True, chunk_size=10)
        self.assertEqual(yields, [5, 10, 15, 20])
        self.assertEqual(report['yields'], 4)
        self.assertGreater(peer, 0)

    async def test_hundred_ms_threshold_preserves_bytes_and_drain_handoffs(self):
        before = await self.run_sender(True, pace=20, chunk_size=10)
        candidate = await self.run_sender(True, pace=100, chunk_size=10)
        self.assertEqual(candidate[4], before[4])
        self.assertEqual(candidate[0]['bytes'], before[0]['bytes'])
        self.assertEqual(candidate[1], before[1])
        self.assertEqual(candidate[0]['yields'], 0)
        self.assertGreaterEqual(candidate[3], candidate[1])

    async def test_full_and_delta_map_get_and_head_use_only_map_policy(self):
        tracker = mock.Mock()
        tracker.is_loaded.return_value = True
        for method in ('GET', 'HEAD'):
            for revision in (None, 9):
                with self.subTest(method=method, revision=revision):
                    chunks, writer = iter(['{}']), object()
                    tracker.iter_map_data.return_value = chunks
                    query = 'project_id=synthetic-project&limit=7'
                    if revision is not None:
                        query += '&since_revision=9'
                    with mock.patch.object(web, 'tracker', tracker), \
                            mock.patch.object(web, '_admin_allowed', return_value=True), \
                            mock.patch.object(web, '_send_tracking_json_stream',
                                              new_callable=mock.AsyncMock) as send:
                        await web._dispatch_tracking_request(writer, '/api/tracking/map',
                                                             method, query, b'', False, {})
                    tracker.iter_map_data.assert_called_with(7, 'synthetic-project', revision)
                    send.assert_awaited_once_with(writer, chunks, method,
                        drain_timeout_sec=1, pace_ms=100, drain_handoff=True,
                        aggregate_bytes=1536, fast_empty_drain=True)

    async def test_line_detail_and_geojson_export_keep_their_stream_policies(self):
        tracker, writer = mock.Mock(), object()
        tracker.is_loaded.return_value = True
        tracker.point_store.profile_us = {}
        line_chunks = iter(['{', '}'])
        export_chunks = iter(['{', '}'])
        tracker.iter_line_detail.return_value = line_chunks
        tracker.iter_geojson.return_value = export_chunks
        with mock.patch.object(web, 'tracker', tracker), \
                mock.patch.object(web, '_admin_allowed', return_value=True), \
                mock.patch.object(web, 'log'), \
                mock.patch.object(web, '_send_tracking_json_stream',
                                  new_callable=mock.AsyncMock) as send:
            await web._dispatch_tracking_request(writer, '/api/tracking/line', 'GET',
                'line_id=synthetic-line', b'', False, {})
            send.assert_awaited_once_with(writer, line_chunks, 'GET', first='{')
            send.reset_mock()
            await web._dispatch_tracking_request(writer, '/api/tracking/export', 'GET',
                'project_id=synthetic-project', b'', False, {})
            send.assert_awaited_once_with(writer, export_chunks, 'GET',
                'application/geo+json', 'tracking.geojson', '{',
                pace_ms=20, report={}, drain_timeout_sec=120)


if __name__ == '__main__': unittest.main()
