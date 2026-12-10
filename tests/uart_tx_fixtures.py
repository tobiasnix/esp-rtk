# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for uart tx; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import sys
import unittest
from unittest import mock
from support import REPO, gnss, FakeUART

if REPO not in sys.path:
    sys.path.insert(0, REPO)


def frame(n, fill=0x41):
    """An RTCM frame with an n-byte payload (CRC bytes are not checked)."""
    return b"\xd3" + bytes([(n >> 8) & 3, n & 0xFF]) + bytes([fill]) * n + b"\x00\x00\x00"


CMD = gnss.GST_ENABLE_COMMAND


WIRE_CMD = (CMD + "\r\n").encode()


RETURNS_NONE = object()   # accept-script marker: uart.write returns None


class ScriptedUART(FakeUART):
    """accept: one entry per write call - a number of bytes taken, None = all,
    RETURNS_NONE = return None (nothing taken), an exception = raise it; an
    empty list takes everything. The list is used as given, so a test can
    change it while a run is in progress (UART recovery)."""

    def __init__(self, accept=None):
        super().__init__()
        self.accept = [] if accept is None else accept
        self.calls = []

    def write(self, data):
        self.calls.append(data)
        step = self.accept.pop(0) if self.accept else None
        if isinstance(step, BaseException):
            raise step
        if step is RETURNS_NONE:
            return None
        n = len(data) if step is None else min(step, len(data))
        self.written.extend(bytes(data[:n]))
        return n


async def send(tx, data):
    if not tx.write_rtcm(data):
        await tx.drain_rtcm()


class UartTxCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.clock = [0]
        patches = (mock.patch.object(gnss.time, "ticks_ms", lambda: self.clock[0]),
                   mock.patch.object(gnss.asyncio, "sleep_ms", self.fake_sleep),
                   mock.patch.object(gnss, "log", self.record_log))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.fresh()

    def fresh(self, accept=None):
        """A new transmitter on a new scripted UART; clock, sleeps and results reset."""
        self.clock[0] = 0
        self.sleeps = 0
        self.on_sleep = None
        self.results = []
        self.logs = []
        self.uart = ScriptedUART([] if accept is None else accept)
        self.tx = gnss.UartTx(self.uart)

    async def fake_sleep(self, ms):
        self.clock[0] += ms
        self.sleeps += 1
        if self.on_sleep is not None:
            self.on_sleep(self.sleeps)
        await asyncio.sleep(0)

    def record_log(self, level, tag, message):
        self.logs.append((level, tag, message))

    def done(self, ok, error, now_ms):
        self.results.append((ok, error))

    def warnings(self):
        return [line for line in self.logs if line[0] == "WARN"]


VERNO = b"$PQTMVERNO*58"


WIRE_VERNO = VERNO + b"\r\n"


__all__ = [
    'CMD',
    'RETURNS_NONE',
    'ScriptedUART',
    'UartTxCase',
    'VERNO',
    'WIRE_CMD',
    'WIRE_VERNO',
    'frame',
    'send',
]
