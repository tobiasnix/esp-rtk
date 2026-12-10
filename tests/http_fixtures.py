# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for http; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
from support import FakeStreamWriter as FakeWriter
from host_fakes import temporary_directory
import asyncio
import builtins
import copy
import json
import os
import shutil
import unittest
from unittest import mock
from support import access, state, web
import tracking
import measurement
import stakeout
import stakeout_progress
from events_fixtures import BufferedWriter
from fakes import FIX
from stakeout_store_fixtures import compact, make_package, sample_package

EPOCH_2000 = 946_684_800


JUMP_26Y_S = 820_540_800  # 9497 days


_FIX_AND_GATE_FIELDS = ("_last_fix", "_fix_ticks_ms", "_fix_seq", "_fix_rev", "_fix_expired",
                        "_gate_quality", "_gate_accepted", "_gate_changed_ms",
                        "_gate_hold_since_ms", "_gate_receiver_accuracy")


def _save_fix_and_gate():
    return {name: getattr(state.app, name) for name in _FIX_AND_GATE_FIELDS}


def _restore_fix_and_gate(saved):
    for name, value in saved.items():
        setattr(state.app, name, value)


class MeasurementEndpointsFixture(unittest.TestCase):
    PROGRESS_KEYS = ["active", "collected", "total", "mean_h_sigma_m", "mean_v_sigma_m",
                     "mean_alt_m", "cancelled", "waiting_reasons", "rejected_samples",
                     "mode", "phase", "elapsed_sec", "samples", "limit_sec", "last_reject_reason"]
    def post(self, payload):
        writer = FakeWriter()
        with mock.patch.object(web, "_admin_allowed", return_value=True), \
                mock.patch.object(web.tracker, "_loaded", True), \
                mock.patch.object(web.tracker, "live_status", return_value={}), \
                mock.patch.object(web, "log"):
            asyncio.run(web._handle_tracking_request(
                writer, "/api/tracking", "POST", "", json.dumps(payload).encode(), False, {}))
        header, body = bytes(writer.buf).split(b"\r\n\r\n", 1)
        return header.split(b"\r\n", 1)[0], json.loads(body)
    def post_real(self, tracker, payload):
        """One tracking POST against a real tracker, failures answered as handle_http_client does."""
        raw = FakeWriter()
        writer = web._HttpAnswer(raw)

        async def run():
            try:
                await web._handle_tracking_request(
                    writer, "/api/tracking", "POST", "", json.dumps(payload).encode(), False, {})
            except Exception as error:
                await web._answer_failure(writer, error)
        with mock.patch.object(web, "tracker", tracker), \
                mock.patch.object(web, "_admin_allowed", return_value=True), \
                mock.patch.object(web, "log"):
            asyncio.run(run())
        header, body = bytes(raw.buf).split(b"\r\n\r\n", 1)
        return header.split(b"\r\n", 1)[0], json.loads(body)
    def real_tracker(self):
        """A real tracker in a temporary folder with one active project."""
        folder = temporary_directory(self, prefix="esp-rtk-http-undo-")
        self.addCleanup(shutil.rmtree, folder, True)
        storage = mock.patch.object(tracking.Tracker, "storage_capacity", return_value={
            "free_flash_bytes": 8_000_000, "required_flash_reserve_bytes": 3_000_000,
            "estimated_temporary_bytes": 16_384, "writable": True})
        storage.start()
        self.addCleanup(storage.stop)
        path = os.path.join(folder, "survey")
        tracker = tracking.Tracker(path)
        self.addCleanup(tracker.point_store.close)
        self.addCleanup(tracker._sync_journal, True)
        tracker.create_project("HTTP")
        self.tracker_path = path
        # A failure answer counts and lists the error; keep both out of the shared state.
        for patch in (mock.patch.dict(state.app.stats), mock.patch.object(state.app, "errors", [])):
            patch.start()
            self.addCleanup(patch.stop)
        return tracker
    def live_candidate(self, tracker):
        with mock.patch.object(web, "tracker", tracker):
            return web.ui_live_snapshot()["undo_candidate"]
    def durable_count(self):
        """The feature count of a tracker freshly opened from the same path."""
        reopened = tracking.Tracker(self.tracker_path)
        self.addCleanup(reopened.point_store.close)
        return reopened.feature_count()
    def capture_after(self, tracker, request_id):
        with mock.patch.object(measurement.measurement_session, "collect",
                               mock.AsyncMock(return_value=dict(FIX))):
            return self.post_real(tracker, {"action": "add_asset", "name": "A1",
                                            "object_type": "tap", "request_id": request_id})
    NETWORK_KEYS = ["access_state", "last_ntrip_error_code", "last_wifi_error",
                    "msm_age_sec", "net_mode", "ntrip_attempt", "ntrip_config", "ntrip_config_loads",
                    "ntrip_error_age_sec",
                    "ntrip_state", "ntrip_substate",
                    "ntrip_trial", "reconnects", "wifi_status_code"]
    def get_progress(self):
        writer = FakeWriter()
        with mock.patch.object(web, "_admin_allowed", return_value=True), \
                mock.patch.object(web.tracker, "_loaded", True), \
                mock.patch.object(web.tracker, "status", return_value={}):
            asyncio.run(web._handle_tracking_request(
                writer, "/api/tracking", "GET", "view=progress", b"", False, {}))
        return json.loads(bytes(writer.buf).split(b"\r\n\r\n", 1)[1])


class ResetWriter(FakeWriter):
    """A client gone before the answer: every write attempt fails with ECONNRESET."""

    def __init__(self):
        super().__init__()
        self.attempts = []

    def write(self, data):
        self.attempts.append(bytes(data))
        raise OSError(104, "reset")

    def close(self):
        pass

    async def wait_closed(self):
        pass


_real_open = builtins.open


_real_remove = os.remove


class _RecordingWriter:
    """Records writes and drains; the write attempt number fail_at raises error."""

    def __init__(self, fail_at=None, error=None):
        self.writes = []
        self.attempts = 0
        self.drains = 0
        self.fail_at = fail_at
        self.error = error

    def write(self, data):
        self.attempts += 1
        if self.attempts == self.fail_at:
            raise self.error
        self.writes.append(bytes(data))

    async def drain(self):
        self.drains += 1

    @property
    def data(self):
        return b"".join(self.writes)


class StakeoutHttpFixture:
    """A device session, a tracker and a stakeout store behind the real dispatcher.

    A mixin without tests: TestStakeoutHttp and the stakeout session tests add
    unittest.TestCase after it.
    """

    HOST = "rtk-d4e5f6.local"
    ORIGIN = "http://rtk-d4e5f6.local"
    SET_ID = "so-3a4739b9"

    def setUp(self):
        from http_request_fixtures import http_request
        self.http_request = http_request
        self.folder = temporary_directory(self, prefix="stakeout-http-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.tracker = tracking.Tracker(os.path.join(self.folder, "survey"))
        self.addCleanup(self.tracker.point_store.close)
        self.addCleanup(self.tracker._sync_journal, True)
        self.pid = self.tracker.create_project("Stakeout")["id"]
        self.root = os.path.join(self.folder, "stakeout")
        self.store = stakeout.TargetStore(self.root)
        # Each test has its own progress log over its own store (stakeout WP4).
        self.progress = stakeout_progress.ProgressLog(self.store)
        for patch in (mock.patch.object(web, "tracker", self.tracker),
                      mock.patch.object(web.stakeout, "store", self.store),
                      mock.patch.object(stakeout_progress, "progress", self.progress),
                      mock.patch.object(web, "log"),
                      mock.patch.object(stakeout, "log"),
                      mock.patch.object(stakeout_progress, "log"),
                      mock.patch.object(tracking.archive, "log")):
            patch.start()
            self.addCleanup(patch.stop)
        access.reset()
        self.addCleanup(access.reset)
        self.session, error = access.login("ABCDEF123456", "ABCDEF123456",
                                           "203.0.113.9")
        self.assertIsNone(error)

    # --- helpers ---------------------------------------------------------

    def raw_request(self, method, path, body=b"", content_type="application/json",
                    csrf=True, origin=ORIGIN, cookie=True, length=None):
        """The bytes of one request with the fixture's real session."""
        lines = ["%s %s HTTP/1.0" % (method, path), "Host: " + self.HOST]
        if origin:
            lines.append("Origin: " + origin)
        if cookie:
            lines.append("Cookie: rtk_session=" + self.session["token"])
        if csrf:
            lines.append("X-CSRF-Token: " +
                         (csrf if isinstance(csrf, str) else self.session["csrf"]))
        if method in ("POST", "PUT"):
            lines.append("Content-Type: " + content_type)
            lines.append("Content-Length: %d" % (len(body) if length is None else length))
        return ("\r\n".join(lines) + "\r\n\r\n").encode() + body

    def request(self, method, path, body=b"", **kwargs):
        """The raw response of one request with the fixture's real session."""
        return self.http_request(self.raw_request(method, path, body, **kwargs))

    def call(self, method, path, body=b"", **kwargs):
        """(status, headers, body bytes) of one request."""
        raw = self.request(method, path, body, **kwargs)
        head, _, payload = raw.partition(b"\r\n\r\n")
        status = int(head.split(b" ", 2)[1]) if head else None
        return status, head, payload

    def api(self, method, path, body=b"", **kwargs):
        """(status, parsed JSON body) of one request."""
        status, _head, payload = self.call(method, path, body, **kwargs)
        return status, json.loads(payload)

    def package(self, pkg=None):
        pkg = copy.deepcopy(pkg or sample_package(self.pid))
        pkg["project_id"] = self.pid
        return pkg

    def import_(self, pkg=None, **kwargs):
        body = pkg if isinstance(pkg, bytes) else compact(self.package(pkg))
        return self.api("POST", "/api/stakeout/import", body, **kwargs)

    def overview(self, project_id=None):
        query = "" if project_id is None else "?project_id=" + project_id
        return self.api("GET", "/api/stakeout" + query)

    def read_set(self, set_id=SET_ID):
        return self.call("GET", "/api/stakeout?project_id=%s&set_id=%s"
                         % (self.pid, set_id))

    def delete(self, set_id=SET_ID, **fields):
        action = {"action": "delete_set", "set_id": set_id, "expected_confirmed": 0}
        action.update(fields)
        return self.api("POST", "/api/stakeout", json.dumps(action).encode())

    def path(self, set_id=SET_ID):
        return os.path.join(self.root, self.pid, set_id + ".json")

    def files(self):
        """The files of the stakeout store, as <project_id>/<name>."""
        found = []
        for folder, _dirs, names in os.walk(self.root):
            found += [os.path.relpath(os.path.join(folder, name), self.root)
                      for name in names]
        return sorted(found)

    def name(self, set_id=SET_ID):
        return "%s/%s.json" % (self.pid, set_id)

    def file_bytes(self, path):
        with _real_open(path, "rb") as source:
            return source.read()

    def handle(self, writer, method, path, query="", body=b""):
        """Run the stakeout handler directly on writer with the fixture's session."""
        headers = {"host": self.HOST, "origin": self.ORIGIN,
                   "cookie": "rtk_session=" + self.session["token"],
                   "x-csrf-token": self.session["csrf"],
                   "content-type": "application/json"}
        asyncio.run(web._handle_stakeout_request(writer, path, method, query, body,
                                                 False, headers))
        return writer

    def cold(self):
        """A new store over the same files: the next access lists them again."""
        self.use_store(stakeout.TargetStore(self.root))

    def use_store(self, store):
        """Make store the stakeout store, with a new progress log over it (a restart)."""
        self.store = web.stakeout.store = store
        self.progress = stakeout_progress.progress = stakeout_progress.ProgressLog(store)

    def assert_error(self, response, status, code, **fields):
        self.assertEqual(response[0], status, response)
        self.assertEqual(response[1]["error"], code, response)
        self.assertIsInstance(response[1]["message"], str)
        for key, value in fields.items():
            self.assertEqual(response[1].get(key), value, response)

    def assert_nothing_written(self):
        self.assertEqual(self.files(), [])
        self.assertIs(self.store.busy, False)

    def two_sets(self):
        """The sample set and a second set; returns the second set's id."""
        self.assertEqual(self.import_()[0], 200)
        status, answer = self.import_(make_package(targets=3, project_id=self.pid))
        self.assertEqual(status, 200, answer)
        return answer["set_id"]

    def states(self):
        status, answer = self.overview()
        self.assertEqual(status, 200, answer)
        return dict((item["set_id"], item["state"]) for item in answer["sets"])


class EventWriter(BufferedWriter):
    """The event stream test writer, reached on the STA address of the test device."""

    def get_extra_info(self, key):
        if key == "peername":
            return ("203.0.113.10", 43210)
        if key == "sockname":
            return ("203.0.113.20", 80)
        return None


__all__ = [
    'EPOCH_2000',
    'EventWriter',
    'FakeWriter',
    'JUMP_26Y_S',
    'MeasurementEndpointsFixture',
    'ResetWriter',
    'StakeoutHttpFixture',
    '_FIX_AND_GATE_FIELDS',
    '_RecordingWriter',
    '_real_open',
    '_real_remove',
    '_restore_fix_and_gate',
    '_save_fix_and_gate',
]
