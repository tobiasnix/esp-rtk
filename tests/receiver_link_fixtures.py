# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for receiver link; no test discovery or device access."""

import support
import asyncio
from unittest import mock
from support import gnss, state, sentence

GGA = sentence("GNGGA,120000.00,5000.0000000,N,00800.0000000,E,1,10,1.0,100.0,M,47.0,M,,")


RMC = sentence("GNRMC,120000.00,A,5000.0000000,N,00800.0000000,E,0.0,0.0,080926,,,A")


CHUNK = (GGA + "\r\n" + RMC + "\r\n").encode()


def wrapping_diff(period):
    """ticks_diff of a tick counter with the given period (MicroPython semantics)."""
    return lambda a, b: (a - b + period // 2) % period - period // 2


def time_diff(a, b, period):
    return wrapping_diff(period)(a, b)


class FreshApp:
    """A newly constructed AppState as state.app and gnss.app, with log and recorder spies."""

    def setUp(self):
        self.addCleanup(mock.patch.stopall)
        self.log = support.patch_module_global("state", "log").start()
        self.recorder = mock.Mock()
        mock.patch.dict(state._instances, {"field_diagnostics": self.recorder}).start()
        self.use_fresh_app()

    def use_fresh_app(self):
        """Start over with another fresh AppState (also between subtests)."""
        self.app = state.AppState()
        mock.patch.object(state, "app", self.app).start()
        mock.patch.object(gnss, "app", self.app).start()
        self.log.reset_mock()
        self.recorder.reset_mock()

    def levels(self, level):
        return [call for call in self.log.call_args_list if call.args[0] == level]

    def link_events(self):
        return [call.args for call in self.recorder.event.call_args_list
                if call.args[0] == "receiver_link"]


class Clock:
    """ticks_ms that advances by a fixed step on every reading."""

    def __init__(self, start=0, step=7, period=None):
        self.now, self.step, self.period = start, step, period

    def advance(self, ms):
        self.now += ms

    def peek(self):
        return self.now % self.period if self.period else self.now

    def ticks_ms(self):
        self.now += self.step
        return self.peek()


class StopAfter:
    """sleep_ms/sleep double: advances the clock and stops the loop on a condition."""

    def __init__(self, stop, clock, advance_ms, done):
        self.stop, self.clock, self.advance_ms, self.done = stop, clock, advance_ms, done
        self.calls = 0

    async def __call__(self, delay):
        self.calls += 1
        self.clock.advance(self.advance_ms)
        if self.done(self):
            self.stop.set()
        await asyncio.sleep(0)


class Queue:
    def put_nowait(self, data): return True
    def qsize(self): return 0


__all__ = [
    'CHUNK',
    'Clock',
    'FreshApp',
    'GGA',
    'Queue',
    'RMC',
    'StopAfter',
    'time_diff',
    'wrapping_diff',
]
