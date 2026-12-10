# SPDX-License-Identifier: AGPL-3.0-only
"""A native empty stream buffer can hand off without a deadline task."""
import asyncio
import unittest
from unittest import mock

from support import web


class NativeStream:
    def __init__(self):
        self.out_buf = b''
        self.parts = []
        self.drain_calls = 0

    def write(self, data):
        self.parts.append(bytes(data))

    async def drain(self):
        self.drain_calls += 1


class TestMapEmptyDrain(unittest.IsolatedAsyncioTestCase):
    async def send(self, writer, chunks, report, enabled=True):
        with mock.patch.object(web.asyncio, 'StreamWriter', NativeStream):
            await web._send_tracking_json_stream(writer, chunks, pace_ms=40,
                drain_timeout_sec=0.01, drain_handoff=True, aggregate_bytes=1536,
                fast_empty_drain=enabled, report=report)

    async def test_native_empty_buffer_yields_without_creating_tasks(self):
        writer, report, beats = NativeStream(), {}, [0]
        async def peer():
            while True:
                beats[0] += 1
                await asyncio.sleep(0)
        task = asyncio.create_task(peer())
        payload = ['['] + ['x' * 100 for _ in range(100)] + [']']
        try:
            with mock.patch.object(web.asyncio, 'create_task',
                                   side_effect=AssertionError('unnecessary task')):
                await self.send(writer, iter(payload), report)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(writer.drain_calls, 0)
        self.assertGreater(report['drains'], 1)
        self.assertEqual(report['fast_drains'], report['drains'])
        self.assertGreaterEqual(beats[0], report['drains'])
        self.assertEqual(b''.join(writer.parts[1:]), ''.join(payload).encode())

    async def test_partial_write_keeps_deadline_then_empty_writes_use_fast_path(self):
        writer, report = NativeStream(), {}
        original = writer.write
        def write(data):
            original(data)
            if len(writer.parts) == 2:
                writer.out_buf = b'pending'
        async def drain():
            writer.drain_calls += 1
            await asyncio.sleep(0)
            writer.out_buf = b''
        writer.write, writer.drain = write, drain
        original_wait_for = asyncio.wait_for
        deadlines = []
        async def bounded(awaitable, deadline):
            deadlines.append(deadline)
            return await original_wait_for(awaitable, deadline)
        with mock.patch.object(web.asyncio, 'wait_for', side_effect=bounded):
            await self.send(writer, iter(['[', 'x' * 1600, ']']), report)
        self.assertEqual(deadlines, [0.01])
        self.assertEqual(writer.drain_calls, 1)
        self.assertEqual(report['fast_drains'], report['drains'] - 1)

    async def test_http_answer_preserves_headers_and_uses_native_empty_handoffs(self):
        writer, report = NativeStream(), {}
        answer = web._HttpAnswer(writer)
        await self.send(answer, iter(['[', 'x' * 1600, ']']), report)
        self.assertTrue(answer.started)
        self.assertEqual(writer.drain_calls, 0)
        self.assertEqual(report['fast_drains'], report['drains'])
        self.assertEqual(b''.join(writer.parts).split(b'\r\n\r\n', 1)[1],
                         b'[' + b'x' * 1600 + b']')

    async def test_only_exact_http_answer_with_exact_native_inner_may_bypass(self):
        class Subclass(NativeStream): pass
        class AnswerSubclass(web._HttpAnswer): pass
        for answer in (web._HttpAnswer(Subclass()),
                       AnswerSubclass(NativeStream()),
                       web._HttpAnswer(web._HttpAnswer(NativeStream()))):
            with self.subTest(wrapper=type(answer).__name__,
                              inner=type(answer.writer).__name__):
                report = {}
                await self.send(answer, iter(['[', ']']), report)
                self.assertEqual(report['fast_drains'], 0)

    async def test_unknown_writer_and_subclass_cannot_bypass_timeout(self):
        class Unknown:
            out_buf = b''
            cancelled = False
            def write(self, data): pass
            async def drain(self):
                try:
                    await asyncio.Event().wait()
                finally:
                    self.cancelled = True
        class Subclass(NativeStream):
            drain = Unknown.drain
        for writer in (Unknown(), Subclass()):
            with self.subTest(writer=type(writer).__name__):
                report, closed = {}, []
                def chunks():
                    try:
                        yield '['
                        yield ']'
                    finally:
                        closed.append(True)
                with self.assertRaises(asyncio.TimeoutError):
                    await self.send(writer, chunks(), report)
                self.assertTrue(writer.cancelled)
                self.assertEqual(closed, [True])
                self.assertEqual(report['fast_drains'], 0)

    async def test_nonempty_missing_or_nonbytes_buffer_does_not_bypass_deadline(self):
        for value in (None, False, [], '', bytearray(), memoryview(b''), b'pending'):
            with self.subTest(buffer=value):
                writer, report = NativeStream(), {}
                writer.out_buf = value
                await self.send(writer, iter(['[', ']']), report)
                self.assertEqual(report['fast_drains'], 0)
                self.assertEqual(writer.drain_calls, report['drains'])
        writer, report = NativeStream(), {}
        del writer.out_buf
        await self.send(writer, iter(['[', ']']), report)
        self.assertEqual(report['fast_drains'], 0)

    async def test_disabled_option_preserves_original_timed_drain(self):
        writer, report = NativeStream(), {}
        await self.send(writer, iter(['[', ']']), report, enabled=False)
        self.assertEqual(report['fast_drains'], 0)
        self.assertEqual(writer.drain_calls, report['drains'])

    async def test_native_pending_buffer_stall_still_times_out(self):
        writer, report, cancelled = NativeStream(), {}, []
        writer.out_buf = b'pending'
        async def drain():
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(True)
        writer.drain = drain
        with self.assertRaises(asyncio.TimeoutError):
            await self.send(writer, iter(['[', ']']), report)
        self.assertEqual(cancelled, [True])
        self.assertEqual(report['fast_drains'], 0)

    async def test_option_does_not_change_unbounded_drain_policy(self):
        writer, report = NativeStream(), {}
        with mock.patch.object(web.asyncio, 'StreamWriter', NativeStream):
            await web._send_tracking_json_stream(writer, iter(['[', ']']),
                pace_ms=40, drain_timeout_sec=None, drain_handoff=True,
                fast_empty_drain=True, report=report)
        self.assertEqual(report['fast_drains'], 0)
        self.assertEqual(writer.drain_calls, report['drains'])

    async def test_cancellation_at_fast_yield_closes_generator(self):
        writer, report, closed = NativeStream(), {}, []
        def chunks():
            try:
                yield '['
                yield ']'
            finally:
                closed.append(True)
        async def cancel(ms):
            raise asyncio.CancelledError()
        with mock.patch.object(web.asyncio, 'sleep_ms', side_effect=cancel):
            with self.assertRaises(asyncio.CancelledError):
                await self.send(writer, chunks(), report)
        self.assertEqual(closed, [True])
        self.assertEqual(writer.drain_calls, 0)

    async def test_socket_write_error_closes_generator_without_bypassing_error(self):
        writer, report, closed = NativeStream(), {}, []
        def write(data):
            writer.parts.append(bytes(data))
            if len(writer.parts) == 2:
                raise OSError('disconnected')
        writer.write = write
        def chunks():
            try:
                yield '['
                yield ']'
            finally:
                closed.append(True)
        with self.assertRaisesRegex(OSError, 'disconnected'):
            await self.send(writer, chunks(), report)
        self.assertEqual(closed, [True])
        self.assertEqual(report['fast_drains'], 0)


if __name__ == '__main__': unittest.main()
