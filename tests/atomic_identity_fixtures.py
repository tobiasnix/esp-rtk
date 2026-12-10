# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic owner fixtures shared by atomic state recovery suites."""
from contextlib import ExitStack
from unittest import mock

from support import ble
import identity
import field_diagnostics as diagnostics
import parallel_benchmark as benchmark

KINDS = ("identity", "ble", "recorder_on", "recorder_off", "benchmark_on", "benchmark_off")
MODULES = (identity, ble, diagnostics, benchmark)


def identity_values(new=False):
    return {"device_code": ("B" if new else "A") * 12,
            "stream_token": ("D" if new else "C") * 32,
            "ble_pin": "654321" if new else "123456"}


def control_value(new=False, enabled=True):
    return {"kind": "parallel_tracking_benchmark", "schema": 1,
            "enabled": enabled, "target_points": 15000 if new else 10000,
            "interval_ms": 1000}


class OwnerCase:
    def __init__(self, folder):
        self.folder = folder
        self.prefix = folder + "/recorder" if folder else "recorder"
        self.stack = ExitStack()
        def path(name): return folder + "/" + name if folder else name
        for module, key, value in (
                (identity, "IDENTITY_FILE", path("identity.json")),
                (ble, "_BOND_FILE", path("ble-bonds.json")),
                (ble, "_BOND_TEMP_FILE", path("ble-bonds.tmp")),
                (ble, "_BOND_PREVIOUS_FILE", path("ble-bonds.previous")),
                (benchmark, "CONFIG_PATH", path("parallel-benchmark.json"))):
            self.stack.enter_context(mock.patch.object(module, key, value))
        self.stack.enter_context(mock.patch.object(identity, "_read_nvs", return_value=None))
        self.stack.enter_context(mock.patch.object(identity, "_write_nvs", return_value=False))
        self.stack.enter_context(mock.patch.object(diagnostics.FieldRecorder, "flush"))

    def __enter__(self): return self
    def __exit__(self, *args): self.stack.close()

    def write(self, kind, new):
        if kind == "identity":
            assert identity._write_file(**identity_values(new))
        elif kind == "ble":
            manager = object.__new__(ble.BLEManager)
            manager.secrets = {(1, b"synthetic-key"): b"new-bond" if new else b"old-bond"}
            manager.secrets_dirty = True
            manager._save_secrets()
            assert not manager.secrets_dirty
        elif kind.startswith("recorder"):
            enabled = (kind == "recorder_on") if new else (kind != "recorder_on")
            diagnostics.FieldRecorder(self.prefix)._persist(enabled, "synthetic-session")
        else:
            enabled = (kind == "benchmark_on") if new else (kind != "benchmark_on")
            benchmark._save_control(control_value(new, enabled))

    def recover(self, kind):
        if kind == "identity":
            # Exercise the real NVS-down boot, guarding against fresh secrets.
            with mock.patch.object(identity, "generate_device_code", side_effect=AssertionError), \
                    mock.patch.object(identity, "generate_stream_token", side_effect=AssertionError), \
                    mock.patch.object(identity, "generate_ble_pin", side_effect=AssertionError):
                data = identity.load_identity(bytes(range(6)), force_reload=True)
            values = {key: data[key] for key in identity_values()}
            assert values in (identity_values(), identity_values(True))
            return "new" if values == identity_values(True) else "old"
        if kind == "ble":
            values = object.__new__(ble.BLEManager)._load_secrets()
            assert values in ({(1, b"synthetic-key"): b"old-bond"},
                              {(1, b"synthetic-key"): b"new-bond"})
            return "new" if values[(1, b"synthetic-key")] == b"new-bond" else "old"
        if kind.startswith("recorder"):
            recorder = diagnostics.FieldRecorder(self.prefix)
            recorder.initialize()
            assert recorder.session == "synthetic-session"
            assert (recorder.probe is not None) == recorder.enabled
            return "new" if recorder.enabled == (kind == "recorder_on") else "old"
        value = benchmark.load_config()
        if value is None:
            return "new" if kind == "benchmark_off" else "old"
        return "new" if value["target_points"] == 15000 else "old"
