# SPDX-License-Identifier: AGPL-3.0-only
"""Shared completed-run client and integrity-checked export fixtures."""
import host_fakes  # noqa: F401 - initializes host import path and device fakes
import hashlib
import json
from unittest import mock

import parallel_tracking_test as tool


def records(count=1):
    measurement = {"recorded_at": 1, "fix_status": "RTK_FIXED", "satellites": 24,
                   "hdop": 0.6, "quality": {"accepted": True}, "profile_id": "profile-1"}
    return [
        {"record": "header", "kind": "survey_backup", "schema_version": 5,
         "profiles": [{"id": "profile-1", "limits": {"max_hdop": 1.5}}]},
        {"record": "project", "project": {"id": "project-1", "name": "Test"}},
        {"record": "line", "project_id": "project-1", "line": {
            "id": "line-1", "name": "Test line", "state": "recording",
            "_summary": {"vertex_count": count}, "properties": {}}},
    ] + [{"record": "vertex", "project_id": "project-1", "line_id": "line-1",
          "coordinate": [1000000000, 4000000000, 100000],
          "measurement": dict(measurement, recorded_at=index + 1)}
         for index in range(count)] + [
        {"record": "footer", "active_project_id": "project-1",
         "active_line_id": "line-1", "auto_distance_m": 1.0}]


def encoded(rows, **kwargs):
    raw = b"".join((json.dumps(row, **kwargs) + "\n").encode() for row in rows)
    return raw + (json.dumps({"record": "integrity", "algorithm": "sha256",
        "records": len(rows), "content_sha256": hashlib.sha256(raw).hexdigest()}) + "\n").encode()


class FakeCompletedRun:
    def __init__(self):
        self.clock, self.boot_time, self.phase = 1000, 100, 0
        self.status_changes = {}
        self.after_records = records()
        self.result_changes = {}
        self.restarted = False
        self.perform_restart = True
        self.export = mock.Mock(side_effect=self._export)
        self.action = mock.Mock(side_effect=self._action)

    def json(self, path):
        if path == "/api/parallel-benchmark":
            result = {"run_id": "run-1", "state": "complete", "profile": "local",
                      "target_points": 1, "confirmed_points": 1, "qualification_valid": True,
                      "initial_points_this_boot": 0, "services_continuous": True,
                      "error_deltas": dict.fromkeys(tool.RUNTIME_COUNTERS, 0)}
            result.update(self.result_changes)
            return {"state": "idle" if self.restarted else "complete", "result": result}
        if path != "/status":
            raise AssertionError("Unexpected path")
        status = {"system": {"device_id": "device-1", "uptime_sec": self.clock - self.boot_time,
                    "boot_count": 0, "safe_mode": False},
                  "stats": dict(dict.fromkeys(tool.RUNTIME_COUNTERS.values(), 0),
                      access_state="ONLINE", ntrip_state="streaming", gga_parsed=10, ntrip_bytes=100),
                  "secret": "must-not-be-saved"}
        change = self.status_changes.get(self.phase)
        if change:
            change(status)
        self.phase += 1
        return status

    def _export(self, filename, target):
        self.clock += 20
        raw = encoded(self.after_records if self.restarted else records())
        with open(filename, "wb") as output:
            output.write(raw)
        return tool.verify_export(raw, target)

    def _action(self, action):
        if action != "stop":
            raise AssertionError("Unexpected action")
        if self.perform_restart:
            self.boot_time = self.clock + 5
        self.clock += 10
        self.restarted = True
