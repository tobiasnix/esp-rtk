# SPDX-License-Identifier: AGPL-3.0-only
"""Shared deterministic logger and diagnostic clock fixtures."""


class WrapClock:
    """MicroPython-like ticks: wrap at 2**30 ms, ticks_diff is signed."""
    PERIOD = 1 << 30

    def __init__(self):
        self.now = 0

    def ticks_ms(self):
        return self.now % self.PERIOD

    def ticks_diff(self, a, b):
        half = self.PERIOD // 2
        return ((a - b + half) % self.PERIOD) - half
