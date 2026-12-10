# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for live snapshot; no test discovery or device access."""

import support
from support import FakeStreamWriter as FakeWriter
import asyncio
import contextlib
import copy
import json
import os
import tempfile
import time
import types
from unittest import mock
from support import FakeUART, cfg, exact_fix, gnss, state, web
import measurement
import net
import tracking

GOLDEN_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures",
                           "live_contract_9183a58.json")


NOW = 500_000_000


DEVICE_TIME = 845_024_000


CONTRACT_VERSION = "ESP-RTK V15.10.4"


ADDED_LIVE_PATHS = frozenset()


ADDED_STATUS_PATHS = frozenset()



ADDED_LIVE_PATHS |= {("network", "last_ntrip_error_code"), ("network", "ntrip_config"),
                     ("gnss_accuracy", "error")}


ADDED_STATUS_PATHS |= {("stats", k) for k in ("ntrip_config", "gst_output_state",
                                              "gst_output_error", "gst_enable_attempts")}


ADDED_LIVE_PATHS |= {("link",)}


ADDED_STATUS_PATHS |= {("link",)}


ADDED_STATUS_PATHS |= {("stats", k) for k in ("ble_notify_drops", "ble_queue_overflows",
                                              "gga_parsed", "wifi_ssid_active")}


ADDED_LIVE_PATHS |= {("measurement_defaults",)}


LIVE_PATHS_24B = frozenset({("measurement_defaults",)})


LIVE_PATHS_20A = ADDED_LIVE_PATHS - LIVE_PATHS_24B


LIVE_PATHS_21C = frozenset(("undo_candidate", key) for key in ("index", "record_order", "request_id", "inventory_epoch"))


ADDED_LIVE_PATHS |= LIVE_PATHS_21C


LIVE_PATHS_23C = frozenset({("system", "boot_id")})


ADDED_LIVE_PATHS |= LIVE_PATHS_23C


ADDED_STATUS_PATHS |= {("ntrip_flow", k) for k in (
    "uart_dropped_bytes", "uart_commands_sent", "uart_commands_deferred",
    "uart_commands_dropped", "uart_command_wait_max_ms")}


ADDED_38B_LIVE_PATHS = frozenset({("frame_suggestion",)})


ADDED_LIVE_PATHS |= ADDED_38B_LIVE_PATHS


ADDED_STATUS_PATHS |= {("rtcm", "service_crs"), ("rtcm", "rtcm_crs"), ("rtcm", "crs_frames")}


ADDED_STATUS_PATHS |= {("stats", k) for k in (
    "http_connections_total", "sse_streams", "sse_open", "sse_evictions", "sse_refusals",
    "sse_write_timeouts", "sse_stream_errors", "sse_frames", "sse_frame_bytes_max",
    "sse_tick_max_ms", "sse_snapshot_errors")}


ADDED_LIVE_PATHS |= {("measurement_progress", key) for key in
                     ("samples", "limit_sec", "last_reject_reason")}

ADDED_LIVE_PATHS |= {("network", key) for key in
                     ("ntrip_trial", "ntrip_error_age_sec", "ntrip_attempt")}
ADDED_LIVE_PATHS |= {("network", "ntrip_config_loads"), ("network", "msm_age_sec")}
# #128: the non-SSE /api/ui/live status counts dropped capture_attempt records.
ADDED_LIVE_PATHS |= {("field_diagnostics", "dropped_capture_events")}
ADDED_STATUS_PATHS |= {("field_diagnostics", "dropped_capture_events")}
ADDED_STATUS_PATHS |= {("stats", "ntrip_config_loads"), ("stats", "msm_age_sec")}
ADDED_STATUS_PATHS |= {("stats", key) for key in ("ntrip_error_uptime_sec", "ntrip_attempt")}
ADDED_STATUS_PATHS |= {("wifi",), ("portal",), ("log_counts",)}
# #41 D21: the storage steps of the last stall over one second.
ADDED_STATUS_PATHS |= {("stats", "loop_lag_step"), ("stats", "loop_lag_steps_dropped")}
# #41 D22: connections answered 503 at the connection limit.
ADDED_STATUS_PATHS |= {("stats", "http_busy_503")}

ADDED_LOADED_LIVE_PATHS = ADDED_LIVE_PATHS | {("active_project", "frame_assignment"),
                                                       ("undo_candidate", "coordinate"),
                                                       ("undo_candidate", "quality")}


WORST_ASCII_DEFAULTS = {"measurement_samples": "quality", "antenna_height_m": 3.0,
                        "reference_frame": '"' * 40, "reference_frame_epoch": '"' * 16}


CONTRACT_FIX = {
    "utc": "120000.00", "lat": 50.0, "lon": 8.0, "alt": 100.0,
    "qual": 4, "sats": 24, "hdop": 0.6,
    "correction_age_sec": 1.0, "fix_status_text": "RTK_FIXED",
    "receiver_accuracy": {"horizontal_sigma_m": .01, "altitude_sigma_m": .02}}


_FIX_AND_GATE_FIELDS = ("_last_fix", "_fix_ticks_ms", "_fix_seq", "_fix_rev", "_fix_expired",
                        "_gate_quality", "_gate_accepted", "_gate_changed_ms",
                        "_gate_hold_since_ms", "_gate_receiver_accuracy")


def response_body(writer):
    return json.loads(bytes(writer.buf).split(b"\r\n\r\n", 1)[1])


def normalised(value):
    """The value as a JSON client sees it."""
    return json.loads(json.dumps(value))


@contextlib.contextmanager
def _fresh_app():
    """Run with state.app reset to a newly constructed AppState, restored afterwards."""
    saved = dict(vars(state.app))
    fresh = vars(state.AppState())
    vars(state.app).clear()
    vars(state.app).update(fresh)
    try:
        yield state.app
    finally:
        vars(state.app).clear()
        vars(state.app).update(saved)


def _contract_ntrip():
    """A real NtripClient whose RTCM counter has seen one MSM epoch."""
    client = net.NtripClient(gnss.UartTx(FakeUART()))
    client.rtcm.counts = {1005: 1, 1077: 3, 1087: 3}
    client.rtcm.bytes_total = 1840
    client.rtcm.last_msg_ms = NOW - 1200
    client.rtcm.last_epoch_age_ms = 800
    client.rtcm.last_epoch_ticks_ms = NOW - 1200
    client.rtcm.last_epoch_source = "gps"
    return client


@contextlib.contextmanager
def contract_env():
    """The deterministic environment of the golden file; yields NOW.

    Fixed clocks, a fresh AppState with a published RTK fix (GST attached, gate
    accepted), a real Tracker in a temporary directory with one project, one
    recording line and one vertex (patched as web.tracker), a real NtripClient and
    fixed board, recorder, heartbeat, error and log values.
    """
    with contextlib.ExitStack() as stack:
        folder = stack.enter_context(tempfile.TemporaryDirectory(prefix="esp-rtk-contract-"))
        stack.enter_context(mock.patch.object(time, "ticks_ms", lambda: NOW))
        stack.enter_context(mock.patch.object(time, "ticks_us", lambda: NOW * 1000,
                                              create=True))
        stack.enter_context(mock.patch.object(
            time, "time", lambda: DEVICE_TIME + tracking._EPOCH_OFFSET))
        stack.enter_context(support.patch_module_global("tracking", "_now_seconds",
                                              lambda: DEVICE_TIME))
        stack.enter_context(mock.patch.dict(
            cfg.CONFIG, dict(cfg.DEFAULT_CONFIG, version=CONTRACT_VERSION), clear=True))
        stack.enter_context(mock.patch.object(web, "CONFIG_WARNINGS", []))
        app = stack.enter_context(_fresh_app())
        stack.enter_context(mock.patch.object(web, "board_metrics", lambda fresh=False: {
            "cpu_hz": 160000000, "ram_free_bytes": 8300000, "ram_alloc_bytes": 40000,
            "flash_bytes": 8388608, "fs_total_bytes": 6291456,
            "fs_free_bytes": 5242880, "mcu_temp_c": 46, "rssi_dbm": -61}))
        stack.enter_context(mock.patch.object(web.gc, "mem_free", lambda: 8_300_000))
        stack.enter_context(mock.patch.object(web.field_recorder, "status", lambda: {
            "enabled": True, "session": 3, "boot": 12, "error": None,
            "samples_this_boot": 40, "stored_bytes": 20480, "limit_bytes": 1048576,
            "segments": 2, "rotations_this_boot": 0, "dropped_events": 0,
            "dropped_capture_events": 0, "dropped_nmea": 0, "dropped_rtcm_bytes": 0, "max_write_ms": 12,
            "sample_interval_ms": 1000, "flush_interval_ms": 5000,
            "pending_records": 1, "pending_nmea": 0}))
        stack.enter_context(mock.patch.object(web, "error_log_entries", lambda: 7))
        stack.enter_context(mock.patch.object(
            measurement.measurement_session, "progress", measurement.idle_progress()))
        stack.enter_context(mock.patch.dict(web._instances, {
            "ntrip": _contract_ntrip(),
            "ble": types.SimpleNamespace(connections=[1], encrypted_connections=[1],
                                         payload_size=180)}, clear=True))
        stack.enter_context(mock.patch.object(web, "fanout_clients", []))
        app.heartbeat = {"gnss": NOW - 400, "ntrip": NOW - 1500, "web": NOW - 100}
        app.errors = [{"time": 41, "source": "NTRIP", "error": "timeout"}]
        app.identity = {"device_id": "esp-rtk-a1b2c3", "display_name": "Rover 1",
                        "hostname": "esp-rtk"}
        app.stats.update({"uptime_sec": 3600, "boot_count": 12, "reset_cause": "PWRON"})
        app.track_fix_quality(4, NOW - 65_000)
        app._last_fix = exact_fix(CONTRACT_FIX)
        app._fix_ticks_ms, app._fix_expired = NOW - 200, False
        app.reevaluate_gate()
        stack.enter_context(mock.patch.object(
            tracking.Tracker, "storage_capacity", return_value={
                "free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
                "estimated_temporary_bytes": 16_384, "writable": True}))
        tracker = tracking.Tracker(os.path.join(folder, "tracking.jsonl"))
        tracker.create_project("Contract")
        tracker.start_line("L-1")
        tracker.add_vertex(exact_fix(CONTRACT_FIX))
        stack.enter_context(mock.patch.object(web, "tracker", tracker))
        try:
            yield NOW
        finally:
            tracker._sync_journal(close=True)
            tracker.point_store.close()


def _live_body():
    writer = FakeWriter()
    with mock.patch.object(web, "_read_allowed", return_value=True):
        asyncio.run(web._handle_ui_live_request(writer, "", False, {}))
    return response_body(writer)


def _status_body():
    writer = FakeWriter()
    with mock.patch.object(web, "_read_allowed", return_value=True):
        asyncio.run(web._handle_status_request(writer, "/status", "", False, {}))
    return response_body(writer)


def build_contract_bodies():
    """{"live_loaded", "live_loading", "status"} in contract_env(), JSON-normalised."""
    with contract_env():
        live_loaded = _live_body()
        with mock.patch.object(web.tracker, "_loaded", False):
            live_loading = _live_body()
        status = _status_body()
    return normalised({"live_loaded": live_loaded, "live_loading": live_loading,
                       "status": status})


def write_golden(path=GOLDEN_PATH):
    with open(path, "w") as target:
        json.dump(build_contract_bodies(), target, sort_keys=True, indent=1)
        target.write("\n")


def load_golden(path=GOLDEN_PATH):
    with open(path) as source:
        return json.load(source)


def size(value):
    """Serialised bytes of value with the default json separators."""
    return len(json.dumps(value).encode("utf-8"))


def part_size(snap, paths, added=ADDED_LIVE_PATHS):
    """The bytes that exactly the allowed additions paths contribute to snap.

    added is every addition snap still carries (default: all of them)."""
    return size(strip_added(snap, added - paths)) - size(strip_added(snap, added))


@contextlib.contextmanager
def undo_candidate_override(override):
    """Within contract_env(): the real undo candidate with the fields of override replaced."""
    with mock.patch.object(web.tracker, "_undo_candidate",
                           side_effect=lambda project, real=web.tracker._undo_candidate:
                           dict(real(project), **override)):
        yield


def strip_added(body, paths):
    """A copy of body without exactly the allowed added paths.

    Each path is a tuple of keys, e.g. ("link",) or ("network", "ntrip_config").
    A missing path raises AssertionError: the addition must be present.
    """
    result = copy.deepcopy(body)
    for path in sorted(paths):
        parent = result
        for key in path[:-1]:
            if not isinstance(parent, dict) or key not in parent:
                raise AssertionError("allowed addition %r is missing" % (path,))
            parent = parent[key]
        if not isinstance(parent, dict) or path[-1] not in parent:
            raise AssertionError("allowed addition %r is missing" % (path,))
        del parent[path[-1]]
    return result


def contract_differences(expected, actual, path=()):
    """Every place where actual differs from expected in type or value.

    Compares exact types recursively, because Python equality treats 0 == False
    and 1 == 1.0, which would let a type change of a contract field pass.
    """
    if type(expected) is not type(actual):
        return ["%s: type %s -> %s" % ("/".join(map(str, path)) or "<root>",
                                       type(expected).__name__, type(actual).__name__)]
    if isinstance(expected, dict):
        differences = []
        for key in sorted(set(expected) | set(actual)):
            where = "/".join(map(str, path + (key,)))
            if key not in actual:
                differences.append("%s: missing" % where)
            elif key not in expected:
                differences.append("%s: unexpected" % where)
            else:
                differences.extend(contract_differences(expected[key], actual[key],
                                                        path + (key,)))
        return differences
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return ["%s: length %d -> %d" % ("/".join(map(str, path)) or "<root>",
                                             len(expected), len(actual))]
        differences = []
        for index, (left, right) in enumerate(zip(expected, actual)):
            differences.extend(contract_differences(left, right, path + (index,)))
        return differences
    if expected != actual:
        return ["%s: %r -> %r" % ("/".join(map(str, path)) or "<root>", expected, actual)]
    return []


def _wrapping_clock(test, now, period):
    """Patch ticks_ms/ticks_diff with a wrapping counter read from now[0]."""
    for patcher in (
            mock.patch.object(time, "ticks_ms", side_effect=lambda: now[0] % period),
            mock.patch.object(time, "ticks_diff", side_effect=lambda a, b: (
                (a - b + period // 2) % period - period // 2))):
        patcher.start()
        test.addCleanup(patcher.stop)


__all__ = [
    'ADDED_38B_LIVE_PATHS',
    'ADDED_LIVE_PATHS',
    'ADDED_LOADED_LIVE_PATHS',
    'ADDED_STATUS_PATHS',
    'CONTRACT_FIX',
    'CONTRACT_VERSION',
    'DEVICE_TIME',
    'FakeWriter',
    'GOLDEN_PATH',
    'LIVE_PATHS_20A',
    'LIVE_PATHS_21C',
    'LIVE_PATHS_23C',
    'LIVE_PATHS_24B',
    'NOW',
    'WORST_ASCII_DEFAULTS',
    '_FIX_AND_GATE_FIELDS',
    '_contract_ntrip',
    '_fresh_app',
    '_live_body',
    '_status_body',
    '_wrapping_clock',
    'build_contract_bodies',
    'contract_differences',
    'contract_env',
    'load_golden',
    'normalised',
    'part_size',
    'response_body',
    'size',
    'strip_added',
    'undo_candidate_override',
    'write_golden',
]
