# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for measurement; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import contextlib
import time
from unittest import mock
from support import exact_fix, state
import measurement
from measurement import MeasurementSession

EXPECTED_PROGRESS_KEYS = ["active", "collected", "total", "mean_h_sigma_m", "mean_v_sigma_m",
                          "mean_alt_m", "cancelled", "waiting_reasons", "rejected_samples",
                          "mode", "phase", "elapsed_sec", "samples", "limit_sec", "last_reject_reason"]


GGA = exact_fix({"lat": 50.0, "lon": 8.0, "alt": 100.0, "qual": 4, "sats": 20, "hdop": 0.6,
                 "correction_age_sec": 1.0, "fix_status_text": "RTK_FIXED"})


GST = {"horizontal_sigma_m": .01, "altitude_sigma_m": .02}


_FIX_AND_GATE_FIELDS = ("_last_fix", "_fix_ticks_ms", "_fix_seq", "_fix_rev", "_fix_expired",
                        "_gate_quality", "_gate_accepted", "_gate_changed_ms",
                        "_gate_hold_since_ms", "_gate_receiver_accuracy")


def _save_fix_and_gate():
    return {name: getattr(state.app, name) for name in _FIX_AND_GATE_FIELDS}


def _restore_fix_and_gate(saved):
    for name, value in saved.items():
        setattr(state.app, name, value)


def held_app():
    """An app whose latest fix 120001.00 is published bare and held for its GST."""
    app = state.AppState()
    app.stats["gst_output_state"] = "receiving"
    with mock.patch("tracking.tracker") as tracker:
        tracker.enqueue_fix.return_value = False
        app.update_fix(dict(GGA, utc="120000.00"))
        app.attach_gst(dict(GST, utc="120000.00"))
        app._last_update_ms -= 1000           # the next epoch passes the throttle
        app.update_fix(dict(GGA, utc="120001.00"))
    if not app.gate_state()["pending_gst"]:
        raise AssertionError("the held app does not hold its latest fix for GST")
    return app


def attach_gst(app):
    with mock.patch("tracking.tracker") as tracker:
        tracker.enqueue_fix.return_value = False
        if not app.attach_gst(dict(GST, utc="120001.00")):
            raise AssertionError("the GST of 120001.00 was not attached")


async def collected(session, n):
    """Wait until the running measurement has accepted n samples.

    The measurement polls the latest fix every 250 ms, so a test that swaps the
    fix after a fixed sleep races that poll. Swapping only once the progress
    counter shows the previous sample makes the order deterministic. The first
    pass sleeps before it looks, which lets a measurement task created just
    before reset the counter.
    """
    for _round in range(200):
        await asyncio.sleep(0.02)
        if session.progress["collected"] >= n:
            return
    # What TestCase.fail raises; a module helper has no test case to call it on.
    raise AssertionError("the measurement collected %r of %d samples within 4 s"
                         % (session.progress["collected"], n))


def publish_app_fix(fix):
    """Set the app's fix as a new fix version, without the gate or the tracker."""
    state.app._last_fix = fix
    state.app._fix_seq += 1


class FakeReceiver:
    """The receiver facade a MeasurementSession reads, without NMEA or a gate."""

    def __init__(self, last_fix=None, stale=False, pending_gst=False):
        self._seq = 0
        self._rev = 0
        self.last_fix = last_fix
        self.stale = stale
        self.pending_gst = pending_gst
        # Per published fix (its _seq): whether the gate holds it for its GST.
        self.pending_script = {}
        self.gate_state_calls = 0
        self.gate_accepted = False

    @property
    def last_fix(self):
        return self._last_fix

    @last_fix.setter
    def last_fix(self, fix):
        # Every assignment is a newly published fix version, like ReceiverState.
        self._last_fix = fix
        self._seq += 1
        self._rev = 0

    def publish(self, fix, pending_gst=None):
        """Publish fix as a new version; pending_gst scripts the gate hold of this version."""
        self.last_fix = fix
        if pending_gst is not None:
            self.pending_script[self._seq] = pending_gst

    def revise_gst(self, accuracy=None):
        """The GST enrichment of the current fix: same sample marker, new revision."""
        self._last_fix = dict(self._last_fix, receiver_accuracy=dict(accuracy or GST))
        self._rev += 1

    def fix_version(self):
        return (self._seq, self._rev)

    def fix_is_stale(self, now_ms=None):
        return self.stale

    def fix_age_ms(self, now_ms=None):
        return 0

    def gate_state(self, now_ms=None):
        self.gate_state_calls += 1
        return {"pending_gst": self.pending_script.get(self._seq, self.pending_gst)}

    def quality_streaks(self, now_ms=None):
        return {"gate_accepted": self.gate_accepted}


@contextlib.contextmanager
def fake_clock(start_ms, on_sleep=None):
    """Drive time.ticks_ms and measurement.asyncio.sleep_ms from one counter.

    Every sleep_ms(ms) advances the clock by ms, counts the call, calls
    on_sleep(clock) and then yields once to the real event loop.
    """
    clock = {"now": start_ms, "sleeps": 0}
    real_sleep = asyncio.sleep

    async def sleep_ms(ms):
        clock["now"] += ms
        clock["sleeps"] += 1
        if on_sleep is not None:
            on_sleep(clock)
        await real_sleep(0)

    with mock.patch.object(time, "ticks_ms", side_effect=lambda: clock["now"]), \
            mock.patch.object(measurement.asyncio, "sleep_ms", sleep_ms):
        yield clock


__all__ = [
    'EXPECTED_PROGRESS_KEYS',
    'FakeReceiver',
    'GGA',
    'GST',
    'MeasurementSession',
    '_FIX_AND_GATE_FIELDS',
    '_restore_fix_and_gate',
    '_save_fix_and_gate',
    'attach_gst',
    'collected',
    'fake_clock',
    'held_app',
    'publish_app_fix',
]
