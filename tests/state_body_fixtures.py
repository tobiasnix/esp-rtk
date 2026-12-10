# SPDX-License-Identifier: AGPL-3.0-only
"""Shared raw state response fixture, preserving the historical byte boundary."""
import host_fakes  # noqa: F401 - initializes host import path and device fakes
import asyncio
import contextlib
import re
from unittest import mock

from support import cfg, web
import live_snapshot_fixtures as live


# boot_id is random per import of cfg; fixed so that two processes produce the same bytes.
FIXED_BOOT_ID = "20b0c0de"

_INVENTORY_EPOCH = re.compile(rb'"inventory_epoch": "[0-9a-f]{8}"')


@contextlib.contextmanager
def state_body_env():
    """contract_env() of the live contract plus a fixed boot_id and open read access."""
    original = web.ui_live_snapshot
    original_send = web._send_json
    def without_status_additions(writer, value, *args, **kwargs):
        if "log_entries" in value:
            assert value["stats"]["msm_age_sec"] is None
            for key in ("log_counts", "wifi", "portal"):
                value.pop(key)
            value["stats"] = {key: item for key, item in value["stats"].items()
                              if key not in ("ntrip_error_uptime_sec", "ntrip_attempt", "ntrip_config_loads", "msm_age_sec")}
        return original_send(writer, value, *args, **kwargs)
    def without_m3_additions(*args, **kwargs):
        snapshot = original(*args, **kwargs)
        assert snapshot["network"]["msm_age_sec"] is None
        for key in ("ntrip_error_age_sec", "ntrip_attempt", "ntrip_config_loads", "msm_age_sec"):
            snapshot["network"].pop(key)
        for key in ("samples", "limit_sec", "last_reject_reason"):
            snapshot["measurement_progress"].pop(key)
        if snapshot.get("undo_candidate"):
            snapshot["undo_candidate"].pop("quality")
        return snapshot
    with live.contract_env(), \
            mock.patch.object(web, "_send_json", side_effect=without_status_additions), \
            mock.patch.object(web, "ui_live_snapshot", side_effect=without_m3_additions), \
            mock.patch.object(web, "BOOT_ID", FIXED_BOOT_ID), \
            mock.patch.object(cfg, "BOOT_ID", FIXED_BOOT_ID), \
            mock.patch.object(web, "_read_allowed", return_value=True):
        yield


def _raw_body(writer):
    return bytes(writer.buf).split(b"\r\n\r\n", 1)[1]


def _live_raw():
    writer = live.FakeWriter()
    asyncio.run(web._handle_ui_live_request(writer, "", False, {}))
    return _raw_body(writer)


def _status_raw():
    writer = live.FakeWriter()
    asyncio.run(web._handle_status_request(writer, "/status", "", False, {}))
    return _raw_body(writer)


def state_bodies():
    """{"live_loaded", "live_loading", "status"}: the raw response texts, epoch masked.

    inventory_epoch is 8 random hex digits per undo candidate; it is replaced by
    8 asterisks (same length) before the comparison.
    """
    with state_body_env():
        live_loaded = _live_raw()
        with mock.patch.object(web.tracker, "_loaded", False):
            live_loading = _live_raw()
        status = _status_raw()
    bodies = {"live_loaded": live_loaded, "live_loading": live_loading, "status": status}
    return {key: _INVENTORY_EPOCH.sub(b'"inventory_epoch": "********"', raw).decode("utf-8")
            for key, raw in bodies.items()}
