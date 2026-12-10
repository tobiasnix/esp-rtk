# SPDX-License-Identifier: AGPL-3.0-only
"""Queued recording must leave time for complete HTTP request chains.

These are scheduling/ordering tests, not hardware latency qualification.
"""
import asyncio
import os
import tempfile
import unittest
from unittest import mock

from support import state, web
import tracking
import tracking.recording as recording
import parallel_benchmark


class TestRecordingHttpServiceWindow(unittest.IsolatedAsyncioTestCase):
    def tracker(self, folder):
        value = tracking.Tracker(os.path.join(folder, 'survey'))
        value.create_project('Synthetic request scheduling')
        value.start_line('Synthetic queued vertices', .2)
        for index in range(1, 9):
            self.assertTrue(value.enqueue_fix(parallel_benchmark._synthetic_fix(index)))
        return value

    @staticmethod
    def close(tracker):
        tracker.point_store.close()
        tracker._sync_journal(close=True)

    async def request_between_appends(self, delay):
        requests, answers, observations = [], [], []
        stopped = asyncio.Event()

        class Reader:
            def __init__(self):
                self.parts = [b'GET /sta', b'tus HTTP/1.0\r\n', b'\r\n']

            async def read(self, _count):
                await asyncio.sleep(.003)
                return self.parts.pop(0) if self.parts else b''

        class Writer:
            def __init__(self):
                self.data = bytearray()
                self.completed = False
                self.closed = False

            def get_extra_info(self, _key):
                return ('127.0.0.1', 80)

            def write(self, data):
                self.data.extend(data)

            async def drain(self):
                await asyncio.sleep(.003)
                self.completed = True

            def close(self):
                self.closed = True

            async def wait_closed(self):
                pass

        async def status(writer, *_args):
            web._send_json(writer, {'synthetic': True})

        with tempfile.TemporaryDirectory(prefix='recording-http-window-') as folder:
            tracker = self.tracker(folder)
            append = tracker.add_vertex

            def add(*args, **kwargs):
                if answers:
                    observations.append(answers[-1].completed)
                result = append(*args, **kwargs)
                if not answers:
                    writer = Writer()
                    answers.append(writer)
                    requests.append(asyncio.create_task(web.handle_http_client(Reader(), writer)))
                if tracker.feature_count() == 8:
                    stopped.set()
                return result

            try:
                with mock.patch.object(recording, 'RECORD_IO_SERVICE_MS', delay), \
                        mock.patch.object(state, 'shutdown_event', stopped), \
                        mock.patch.object(tracker, 'add_vertex', side_effect=add), \
                        mock.patch.object(web, '_handle_status_request', status), \
                        mock.patch.object(web, '_http_connections', 0), \
                        mock.patch.dict(state.app.stats, {'http_errors': 0}):
                    await asyncio.wait_for(tracker.run_worker(), 3)
                    await asyncio.gather(*requests)
                    self.assertEqual(state.app.stats['http_errors'], 0)
                    self.assertEqual(web._http_connections, 0)
                self.assertEqual(tracker.pending_count(), 0)
                self.assertEqual(tracker.feature_count(), 8)
                self.assertTrue(all(w.completed and w.closed for w in answers))
                self.assertTrue(all(w.data.startswith(b'HTTP/1.0 200 OK') for w in answers))
                expected = ''.join(tracker.iter_backup_ndjson())
                self.close(tracker)
                for _ in range(2):
                    reopened = tracking.Tracker(tracker.path)
                    try:
                        self.assertEqual(reopened.feature_count(), 8)
                        self.assertEqual(''.join(reopened.iter_backup_ndjson()), expected)
                    finally:
                        self.close(reopened)
            finally:
                for request in requests:
                    if not request.done():
                        request.cancel()
                await asyncio.gather(*requests, return_exceptions=True)
                self.close(tracker)
        return observations

    async def test_zero_delay_can_defer_http_across_all_queued_appends(self):
        self.assertEqual(await self.request_between_appends(0), [False] * 7)

    async def test_recording_window_finishes_http_before_next_append(self):
        self.assertEqual(await self.request_between_appends(recording.RECORD_IO_SERVICE_MS), [True] * 7)

    async def test_cancellation_in_window_preserves_committed_point_and_queued_order(self):
        with tempfile.TemporaryDirectory(prefix='recording-window-cancel-') as folder:
            tracker = self.tracker(folder)
            appended = asyncio.Event()
            stopped = asyncio.Event()
            append = tracker.add_vertex

            def add(*args, **kwargs):
                value = append(*args, **kwargs)
                appended.set()
                return value

            task = None
            try:
                with mock.patch.object(state, 'shutdown_event', stopped), \
                        mock.patch.object(tracker, 'add_vertex', side_effect=add):
                    task = asyncio.create_task(tracker.run_worker())
                    await asyncio.wait_for(appended.wait(), 2)
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                self.assertEqual(tracker.feature_count(), 1)
                self.assertEqual(tracker.pending_count(), 7)
                self.assertEqual([fix['utc'] for fix in tracker._pending_fixes], list(range(2, 9)))
                expected = ''.join(tracker.iter_backup_ndjson())
                self.close(tracker)
                for _ in range(2):
                    reopened = tracking.Tracker(tracker.path)
                    try:
                        self.assertEqual(reopened.feature_count(), 1)
                        self.assertEqual(''.join(reopened.iter_backup_ndjson()), expected)
                    finally:
                        self.close(reopened)
            finally:
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                self.close(tracker)
