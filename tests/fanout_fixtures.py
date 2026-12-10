# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for fanout; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
from support import FakeStreamWriter as FakeWriter
import asyncio
import unittest
from unittest import mock
from support import fanout, state

class MpWriter(FakeWriter):
    """MicroPython-style stream: close() is a no-op, wait_closed() closes the socket.
    drain number n in block_drains waits on gate (default: none blocks)."""
    def __init__(self, block_drains=()):
        super().__init__()
        self.block_drains = set(block_drains)
        self.gate = asyncio.Event()
        self.drains = 0
        self.fail_drains = set()
        self.closes = 0

    async def drain(self):
        self.drains += 1
        if self.drains in self.fail_drains:
            raise OSError(104, "Connection reset by peer")
        if self.drains in self.block_drains or 0 in self.block_drains:
            await self.gate.wait()

    def close(self):
        pass

    async def wait_closed(self):
        self.closed = True
        self.closes += 1


class DripReader:
    """Sends the bytes of data (default: endless b"A") one every gap seconds."""
    def __init__(self, gap, data=None):
        self.gap, self.data, self.reads = gap, data, 0

    async def read(self, amount):
        await asyncio.sleep(self.gap)
        self.reads += 1
        if self.data is None:
            return b"A"
        chunk, self.data = self.data[:1], self.data[1:]
        return chunk


class ControlledReader:
    """Returns scripted bytes one read at a time, then blocks until eof() or forever."""
    def __init__(self, data=b""):
        self.data = bytearray(data)
        self.ended = asyncio.Event()

    async def read(self, amount):
        if self.data:
            chunk = bytes(self.data[:amount]); del self.data[:amount]
            return chunk
        await self.ended.wait()
        return b""

    def eof(self):
        self.ended.set()


async def until(predicate, timeout=1.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        if loop.time() > end:
            raise AssertionError("condition not reached within %.2f s" % timeout)
        await asyncio.sleep(0.001)


def run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        # Session writer tasks outlive the coroutine; settle them before closing.
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending,
                                                   return_exceptions=True))
        loop.close()


def start_client_patches(test):
    """Isolate fanout's module state; the patches stop in tearDown."""
    test.patches = [mock.patch.object(fanout, "clients", []),
                    mock.patch.object(fanout, "_sessions", {}),
                    mock.patch.dict(state.app.stats, {"nmea_tcp_client_stats": []})]
    for patch in test.patches:
        patch.start()


def stop_client_patches(test):
    for patch in reversed(test.patches):
        patch.stop()


class _HandshakeTestCase(unittest.IsolatedAsyncioTestCase):
    """Fanout state isolated for AUTH handshake and client-limit tests."""
    max_clients = 4

    async def asyncSetUp(self):
        self.old_identity = state.app.identity
        state.app.identity = {"stream_token": "STREAM123"}
        self.writers = []
        self.tasks = []
        self.patches = [
            mock.patch.object(fanout, "AUTH_TIMEOUT_SEC", 0.05),
            mock.patch.object(fanout, "AUTH_DEADLINE_SEC", 0.2),
            mock.patch.object(fanout, "clients", []),
            mock.patch.object(fanout, "_sessions", {}),
            mock.patch.object(fanout, "pending_auth", 0),
            mock.patch.object(fanout, "log"),
            mock.patch.dict(fanout.CONFIG, {"nmea_tcp_auth_required": True,
                                            "nmea_tcp_max_clients": self.max_clients}),
            mock.patch.dict(state.app.stats, {
                "nmea_tcp_auth_failures": 0, "tcp_auth_failures": 0,
                "nmea_tcp_rejected_full": 0, "nmea_tcp_client_stats": []}),
        ]
        for patch in self.patches:
            patch.start()

    async def asyncTearDown(self):
        for writer in self.writers:
            gate = getattr(writer, "gate", None)
            if gate is not None:
                gate.set()
        pending = [task for task in self.tasks if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for patch in reversed(self.patches):
            patch.stop()
        state.app.identity = self.old_identity

    def mp_writer(self, block_drains=()):
        writer = MpWriter(block_drains)
        self.writers.append(writer)
        return writer

    def handler(self, reader, writer):
        task = asyncio.create_task(fanout._handle_client(reader, writer))
        self.tasks.append(task)
        return task

    async def timed(self, coro):
        loop = asyncio.get_running_loop()
        started = loop.time()
        result = await asyncio.wait_for(coro, 1)
        return result, loop.time() - started


class FakeServer:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True

    async def wait_closed(self):
        pass


__all__ = [
    'ControlledReader',
    'DripReader',
    'FakeServer',
    'FakeWriter',
    'MpWriter',
    '_HandshakeTestCase',
    'run_async',
    'start_client_patches',
    'stop_client_patches',
    'until',
]
