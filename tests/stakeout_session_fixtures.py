# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for stakeout session; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import json
import unittest
from unittest import mock
import geo
import stakeout_session
import tracking
from cfg import CONFIG, FIX_STATUS
from wrap_clock import WrapClock

PROJECT = "p-0001"


FINGERPRINT = 1760000000


P2 = {"tid": "so-3a4739b9/2/1", "set_id": "so-3a4739b9", "part_id": "so-3a4739b9/2", "seq": 1,
      "name": "Point 2", "lat_e8": 5100000027, "lon_e8": 999999943, "alt_import": 412300}


P1 = dict(P2, tid="so-3a4739b9/1/1", part_id="so-3a4739b9/1", name="Point 1")


M_PER_DEG_LAT, M_PER_DEG_LON = geo.local_scale(51.0)


def north_e8(metres):
    return int(round(metres / M_PER_DEG_LAT * geo.COORD_SCALE))


def east_e8(metres):
    return int(round(metres / M_PER_DEG_LON * geo.COORD_SCALE))


def fix_at(lat_e8, lon_e8, utc="120000.00", qual=4, gst=True):
    fix = {"utc": utc, "lat_e8": lat_e8, "lon_e8": lon_e8, "alt_mm": 412300, "alt": 412.3,
           "qual": qual, "fix_status_text": FIX_STATUS.get(qual, "UNKNOWN"), "sats": 20,
           "hdop": 0.6, "correction_age_sec": 1.0}
    if isinstance(lat_e8, int) and isinstance(lon_e8, int):
        fix["lat"] = lat_e8 / geo.COORD_SCALE
        fix["lon"] = lon_e8 / geo.COORD_SCALE
    if gst:
        fix["receiver_accuracy"] = {"horizontal_sigma_m": 0.01, "altitude_sigma_m": 0.02}
    return fix


def judged(fix):
    return fix, tracking.quality_check(fix), False


class SessionCase(unittest.TestCase):
    """A fresh session, a WrapClock, saved CONFIG values and the default
    status hook (every target open; web replaces it) for every test."""

    def setUp(self):
        self.clock = WrapClock()
        for patcher in (mock.patch.object(stakeout_session, "time", self.clock),
                        mock.patch.object(stakeout_session, "status_lookup",
                                          stakeout_session.open_status)):
            patcher.start()
            self.addCleanup(patcher.stop)
        config = mock.patch.dict(CONFIG, {"stakeout_tolerance_m": 0.1,
                                          "stakeout_fine_radius_m": 5.0,
                                          "measurement_quality_window_samples": 5})
        config.start()
        self.addCleanup(config.stop)
        self.session = stakeout_session.StakeoutSession()
        self.seq = 0
        self.rev = 0
        self.published_ms = None

    def push(self, session, fix, now_ms, pending=False, enrich=False, published_ms=None):
        """Call on_fix the way AppState does: a new publication or its enrichment."""
        self.clock.advance(self.clock.ticks_diff(now_ms, self.clock.ticks_ms()))
        if enrich:
            self.rev += 1
            if published_ms is None:
                published_ms = self.published_ms
        else:
            self.seq += 1
            published_ms = now_ms
            self.published_ms = now_ms
        session.on_fix(fix, tracking.quality_check(fix), pending, published_ms,
                       self.seq, self.rev)

    def view(self, session, now_ms, fresh=True):
        return session.guidance(now_ms, fresh, self.seq, self.rev)

    def select(self, target=P2):
        return self.session.select(PROJECT, FINGERPRINT, dict(target))


def on_p2(north_m=0.0, east_m=0.0, **kwargs):
    """A rover fix ``north_m``/``east_m`` from P2 (positive = north/east of it)."""
    return fix_at(P2["lat_e8"] + north_e8(north_m), P2["lon_e8"] + east_e8(east_m), **kwargs)


class WindowCase(SessionCase):
    """Feeds epochs with rising utc; every fed fix is a fresh dict."""

    def setUp(self):
        super().setUp()
        self.epoch_index = 0

    def feed(self, session, fixes, start_ms=1000, step_ms=1000):
        """Publish ``fixes`` one epoch each; returns the time for the next epoch."""
        now_ms = start_ms
        for fix in fixes:
            self.epoch_index += 1
            self.push(session, dict(fix, utc="1200%02d.00" % self.epoch_index), now_ms)
            now_ms += step_ms
        return now_ms

    def have(self, now_ms):
        return self.view(self.session, now_ms)["window"]["have"]

    def reach_ready(self, north_m=0.08, start_ms=1000):
        """Five epochs ``north_m`` from P2; returns the time of the last one."""
        self.select()
        next_ms = self.feed(self.session, [on_p2(north_m)] * 5, start_ms)
        last_ms = next_ms - 1000
        self.assertEqual(self.view(self.session, last_ms)["state"], "ready")
        return last_ms


PACKET_KEYS = {"schema", "device_time", "fix_seq", "fix_rev", "fix_age_ms", "stale",
               "position", "corrections", "gate", "motion", "header", "target", "guidance"}


POSITION_KEYS = {"lat_e8", "lon_e8", "alt_mm", "qual", "fix_status_text", "sats", "hdop",
                 "correction_age_sec", "gst_h_sigma_m", "gst_v_sigma_m", "accuracy_age_ms"}


CORRECTIONS_KEYS = {"ntrip_state", "rtcm_age_sec", "link"}


GATE_KEYS = {"accepted", "reasons"}


MOTION_KEYS = {"speed_mps", "course_deg", "valid"}


HEADER_KEYS = {"access_state", "storage_level"}


TARGET_KEYS = {"tid", "lat_e8", "lon_e8", "status"}


GUIDANCE_KEYS = {"state", "dn_m", "de_m", "dist_m", "bearing_deg", "tolerance_m",
                 "fine_radius_m", "window", "reasons"}


WINDOW_KEYS = {"have", "need", "spread_m"}


HEADER = {"access_state": "ONLINE", "storage_level": "ok"}


STATS = {"access_state": "ONLINE", "ntrip_state": "streaming", "uptime_sec": 5}


NO_FIX_VIEW = {"fix_status_text": "NO_FIX", "qual": 0, "sats": 0, "fix_age_ms": None,
               "fix_seq": 0, "fix_rev": 0, "stale": False, "pending_gst": False}


SESSION_REASONS = {"awaiting_fix", "outside_tolerance", "gate_rejected", "gst_pending",
                   "config_changed", "session_error", "mean_outside_tolerance",
                   "horizontal_spread_too_high"}


LONG_FLOAT = -1.234567e-05


def device_bytes(packet):
    """The packet as the device serialises it: ujson separators, UTF-8."""
    return len(json.dumps(packet, ensure_ascii=False).encode())


def assert_packet_keys(case, packet, target, position):
    case.assertEqual(set(packet), PACKET_KEYS)
    case.assertEqual(set(packet["corrections"]), CORRECTIONS_KEYS)
    case.assertEqual(set(packet["gate"]), GATE_KEYS)
    case.assertEqual(set(packet["motion"]), MOTION_KEYS)
    case.assertEqual(set(packet["header"]), HEADER_KEYS)
    case.assertEqual(set(packet["guidance"]), GUIDANCE_KEYS)
    case.assertEqual(set(packet["guidance"]["window"]), WINDOW_KEYS)
    if target:
        case.assertEqual(set(packet["target"]), TARGET_KEYS)
    else:
        case.assertIsNone(packet["target"])
    if position:
        case.assertEqual(set(packet["position"]), POSITION_KEYS)
    else:
        case.assertIsNone(packet["position"])


GST_SENTENCE = {"source": "NMEA_GST", "horizontal_sigma_m": 0.01, "altitude_sigma_m": 0.02}


__all__ = [
    'CORRECTIONS_KEYS',
    'FINGERPRINT',
    'GATE_KEYS',
    'GST_SENTENCE',
    'GUIDANCE_KEYS',
    'HEADER',
    'HEADER_KEYS',
    'LONG_FLOAT',
    'MOTION_KEYS',
    'M_PER_DEG_LAT',
    'M_PER_DEG_LON',
    'NO_FIX_VIEW',
    'P1',
    'P2',
    'PACKET_KEYS',
    'POSITION_KEYS',
    'PROJECT',
    'SESSION_REASONS',
    'STATS',
    'SessionCase',
    'TARGET_KEYS',
    'WINDOW_KEYS',
    'WindowCase',
    'assert_packet_keys',
    'device_bytes',
    'east_e8',
    'fix_at',
    'judged',
    'north_e8',
    'on_p2',
]
