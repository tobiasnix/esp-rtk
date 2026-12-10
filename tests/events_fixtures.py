# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for events; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import os
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


if REPO not in sys.path:
    sys.path.insert(0, REPO)


class BufferedWriter:
    """A writer that transfers bytes only on drain().

    block: an asyncio.Event; while it is set every drain waits.
    raise_on_drain: an exception raised by every drain (None = no failure).
    drain_script: {n: seconds | "block" | exception} for the n-th drain (1-based);
        a number waits that long and then delivers, "block" never delivers (waits
        until the test cancels it), an exception instance is raised.
    fail_write_at: the n-th write() call raises MemoryError.
    """

    def __init__(self):
        self.pending = bytearray()
        self.sent = bytearray()
        self.block = asyncio.Event()
        self.raise_on_drain = None
        self.drain_script = {}
        self.fail_write_at = None
        self.write_calls = 0
        self.drain_calls = 0
        self.drain_started = []
        self.closed = False
        self.pending_at_close = None

    def write(self, data):
        self.write_calls += 1
        if self.fail_write_at is not None and self.write_calls == self.fail_write_at:
            raise MemoryError
        self.pending += data

    async def drain(self):
        self.drain_calls += 1
        self.drain_started.append(time.monotonic())
        step = self.drain_script.get(self.drain_calls)
        if isinstance(step, BaseException):
            raise step
        if step == "block":
            await asyncio.Event().wait()
        elif step is not None:
            await asyncio.sleep(step)
        else:
            if self.raise_on_drain is not None:
                raise self.raise_on_drain
            while self.block.is_set():
                await asyncio.sleep(0.005)
        self.sent += self.pending
        self.pending = bytearray()

    def close(self):
        self.closed = True
        self.pending_at_close = bytes(self.pending)

    async def wait_closed(self):
        pass

    def get_extra_info(self, key):
        return ("192.168.4.2", 5000) if key == "peername" else None


def _data_of(frame_bytes):
    """The text between 'data: ' and the closing blank line of one frame."""
    text = frame_bytes.decode()
    return text.split("data: ", 1)[1][:-2]


GGA = {"utc": "120000.00", "lat": 50.0, "lon": 8.0, "alt": 100.0, "qual": 4, "sats": 20,
       "hdop": 0.6, "fix_status_text": "RTK_FIXED", "lat_e8": 5000000000, "lon_e8": 800000000,
       "alt_mm": 100000}


class Sources:
    """Counting stubs for the hub's live and version sources."""

    def __init__(self):
        self.live_calls = 0
        self.version_calls = 0
        self.version = (0, 0)
        self.error = None

    def live(self, now_ms):
        self.live_calls += 1
        if self.error is not None:
            raise self.error
        return {"n": self.live_calls, "now_ms": now_ms}

    def fix_version(self):
        self.version_calls += 1
        return self.version


class Session:
    """A counting session_ok stub.

    valid(elapsed) decides each answer from the seconds since the stub was made;
    every call is recorded as (elapsed, answer, writes so far on writer).
    """

    def __init__(self, valid=None, writer=None):
        self.valid = valid or (lambda elapsed: True)
        self.writer = writer
        self.start = time.monotonic()
        self.calls = []

    def __call__(self):
        elapsed = time.monotonic() - self.start
        answer = self.valid(elapsed)
        writes = self.writer.write_calls if self.writer is not None else None
        self.calls.append((elapsed, answer, writes))
        return answer


__all__ = [
    'BufferedWriter',
    'GGA',
    'REPO',
    'Session',
    'Sources',
    '_data_of',
]
