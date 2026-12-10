# SPDX-License-Identifier: AGPL-3.0-only
"""Part c owners survive operation cuts and actual LittleFS program/erase cuts."""
import json
import os
import shutil
import tempfile
import unittest
import warnings
from unittest import mock

from support import ble, state
import identity
import field_diagnostics as diagnostics
import parallel_benchmark as benchmark
from powercut import Injector, PowerCut
from restore_power_cut_fixtures import littlefs

from atomic_identity_fixtures import (
    KINDS, MODULES, OwnerCase, identity_values, control_value)


class AtomicIdentityPowerCutTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(identity.reset_cache)
        catcher = warnings.catch_warnings()
        catcher.__enter__(); self.addCleanup(catcher.__exit__, None, None, None)
        warnings.simplefilter("ignore", ResourceWarning)

    def test_all_owner_operations_including_before_and_after_each_rename(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                initial = self.folder.name + "/" + kind
                os.mkdir(initial)
                with OwnerCase(initial) as case: case.write(kind, False)
                run, image = initial + "-run", initial + "-cut"
                shutil.copytree(initial, run)
                with OwnerCase(run) as case, Injector(run, after_rename=True, extra_modules=MODULES) as injector:
                    case.write(kind, True)
                total = injector.count
                self.assertGreater(total, 0)
                shutil.rmtree(run)
                outcomes = set()
                for crash_at in range(1, total + 1):
                    shutil.copytree(initial, run)
                    with OwnerCase(run) as case, Injector(run, image, crash_at, after_rename=True, extra_modules=MODULES):
                        with self.assertRaises(PowerCut): case.write(kind, True)
                    with OwnerCase(image) as case:
                        value = case.recover(kind)
                        self.assertEqual(case.recover(kind), value, (kind, crash_at))
                    outcomes.add(value)
                    shutil.rmtree(run); shutil.rmtree(image)
                self.assertEqual(outcomes, {"old", "new"})

    @unittest.skipUnless(littlefs, "littlefs-python not installed")
    def test_all_owner_littlefs_program_erase_cuts_and_final_image(self):
        from lfs_image import Volume
        for kind in KINDS:
            with self.subTest(kind=kind), OwnerCase("") as case:
                with Volume(extra_modules=MODULES) as volume:
                    case.write(kind, False)
                    initial = volume.image()
                with Volume(initial, extra_modules=MODULES) as volume:
                    volume.context.writes = 0
                    case.write(kind, True)
                    total = volume.context.writes
                with Volume(initial, extra_modules=MODULES) as volume:
                    volume.context.writes = 0
                    volume.cut_before(*range(total + 1))
                    case.write(kind, True)
                    images = volume.images()
                self.assertGreater(total, 0)
                outcomes = set()
                for point, image in images.items():
                    with Volume(image, extra_modules=MODULES):
                        value = case.recover(kind)
                        self.assertEqual(case.recover(kind), value, (kind, point))
                        outcomes.add(value)
                self.assertEqual(outcomes, {"old", "new"})

    def test_identity_legacy_sidecars_preserve_every_secret_without_nvs(self):
        for suffix in ("", ".tmp", ".previous"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as folder, OwnerCase(folder):
                # Legacy schema deliberately retains mixed case, all-zero PIN.
                values = {"device_code": "aB" * 6, "stream_token": "cD" * 16, "ble_pin": "000000"}
                with open(identity.IDENTITY_FILE + suffix, "w") as target:
                    json.dump(dict(values, schema_version=2), target)
                with mock.patch.object(identity, "generate_device_code", side_effect=AssertionError), \
                        mock.patch.object(identity, "generate_stream_token", side_effect=AssertionError), \
                        mock.patch.object(identity, "generate_ble_pin", side_effect=AssertionError):
                    for _ in range(2):
                        result = identity.load_identity(bytes(range(6)), force_reload=True)
                        self.assertEqual({key: result[key] for key in values}, values)

    def test_benchmark_invalid_and_disabled_candidate_contract(self):
        with OwnerCase(self.folder.name):
            path = benchmark.CONFIG_PATH
            for primary, temporary, previous, expected, invalid in (
                    ("{", None, None, None, False),
                    ({"schema": 99}, None, None, None, True),
                    ({"schema": 99}, control_value(True), None, 15000, False),
                    (None, "{", control_value(), 10000, False),
                    (control_value(enabled=False), control_value(True), None, None, False),
                    (None, control_value(enabled=False), control_value(True), None, False),
                    (None, None, control_value(enabled=False), None, False)):
                for suffix, value in zip(("", ".tmp", ".previous"), (primary, temporary, previous)):
                    try: os.remove(path + suffix)
                    except FileNotFoundError: pass
                    if value is not None:
                        with open(path + suffix, "w") as target:
                            target.write(value if isinstance(value, str) else json.dumps(value))
                state.app.stats["parallel_benchmark_state"] = "idle"
                for _ in range(2):
                    result = benchmark.load_config()
                    self.assertEqual(result["target_points"] if result else None, expected)
                    self.assertEqual(state.app.stats["parallel_benchmark_state"] == "invalid_config", invalid)

    def test_recovery_failure_preserves_source_and_identity_does_not_generate(self):
        for kind in ("identity", "ble", "recorder_on", "benchmark_on"):
            for suffix in (".tmp", ".previous"):
                with self.subTest(kind=kind, suffix=suffix), tempfile.TemporaryDirectory() as folder, OwnerCase(folder) as case:
                    case.write(kind, False)
                    path = (identity.IDENTITY_FILE if kind == "identity" else
                            ble._BOND_FILE if kind == "ble" else
                            case.prefix + ".state" if kind.startswith("recorder") else benchmark.CONFIG_PATH)
                    source = (ble._BOND_TEMP_FILE if suffix == ".tmp" else ble._BOND_PREVIOUS_FILE) if kind == "ble" else path + suffix
                    # Benchmark recovery only promotes enabled values.
                    if kind == "benchmark_on": benchmark._save_control(control_value())
                    os.rename(path, source)
                    with open(source, "rb") as handle: original = handle.read()
                    with mock.patch.object(os, "rename", side_effect=OSError(5, "synthetic I/O failure")), \
                            mock.patch.object(identity, "generate_device_code", side_effect=AssertionError), \
                            mock.patch.object(identity, "generate_stream_token", side_effect=AssertionError), \
                            mock.patch.object(identity, "generate_ble_pin", side_effect=AssertionError):
                        with self.assertRaises(OSError): case.recover(kind)
                    with open(source, "rb") as handle: self.assertEqual(handle.read(), original)
                    self.assertFalse(os.path.exists(path))
                    case.recover(kind)

    def test_owner_rename_error_after_move_is_settled_without_retry(self):
        real_rename = os.rename
        for kind in KINDS:
            for move_number in (1, 2):
                with self.subTest(kind=kind, move=move_number), tempfile.TemporaryDirectory() as folder, OwnerCase(folder) as case:
                    case.write(kind, False)
                    calls = []
                    def rename(source, target):
                        calls.append((source, target))
                        real_rename(source, target)
                        if len(calls) == move_number: raise OSError(5, "reported after move")
                    with mock.patch.object(os, "rename", rename): case.write(kind, True)
                    self.assertEqual(len(calls), 2)
                    self.assertEqual(case.recover(kind), "new")
                    self.assertEqual(case.recover(kind), "new")

    def test_unknown_stat_keeps_previous_and_proposed_copies(self):
        real_stat, real_rename = os.stat, os.rename
        for kind in KINDS:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder, OwnerCase(folder) as case:
                case.write(kind, False)
                moves = []
                def rename(source, target):
                    moves.append((source, target))
                    if len(moves) == 2: raise OSError(5, "synthetic rename failure")
                    real_rename(source, target)
                def stat(path, *args, **kwargs):
                    if len(moves) >= 2: raise OSError(5, "synthetic stat failure")
                    return real_stat(path, *args, **kwargs)
                with mock.patch.object(os, "rename", rename), mock.patch.object(os, "stat", stat):
                    # Identity and BLE expose their established false/dirty
                    # failure contracts; the other owners propagate OSError.
                    with self.assertRaises((OSError, AssertionError)): case.write(kind, True)
                self.assertEqual(len(moves), 2)
                self.assertTrue(os.path.isfile(moves[0][1]))
                self.assertTrue(os.path.isfile(moves[1][0]))
                value = case.recover(kind)
                self.assertEqual(case.recover(kind), value)

    def test_read_io_errors_are_not_missing_identity_or_disabled_state(self):
        for kind in ("identity", "ble", "recorder_on", "benchmark_on"):
            module = (identity if kind == "identity" else ble if kind == "ble" else
                      diagnostics if kind.startswith("recorder") else benchmark)
            with self.subTest(kind=kind), OwnerCase(self.folder.name) as case, \
                    mock.patch.object(module, "open", side_effect=OSError(5, "synthetic read failure"), create=True), \
                    mock.patch.object(identity, "generate_device_code", side_effect=AssertionError), \
                    mock.patch.object(identity, "generate_stream_token", side_effect=AssertionError), \
                    mock.patch.object(identity, "generate_ble_pin", side_effect=AssertionError):
                with self.assertRaises(OSError): case.recover(kind)

    def test_success_bytes_and_single_temporary_verification_read(self):
        for kind in ("identity", "ble", "recorder_on", "benchmark_on"):
            module = (identity if kind == "identity" else ble if kind == "ble" else
                      diagnostics if kind.startswith("recorder") else benchmark)
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as folder, OwnerCase(folder) as case:
                case.write(kind, False)
                path = (identity.IDENTITY_FILE if kind == "identity" else
                        ble._BOND_FILE if kind == "ble" else
                        case.prefix + ".state" if kind.startswith("recorder") else benchmark.CONFIG_PATH)
                expected = (dict(schema_version=3, **identity_values(True)) if kind == "identity" else
                            [[1, b"synthetic-key".hex(), b"new-bond".hex()]] if kind == "ble" else
                            {"enabled": True, "session": "synthetic-session"} if kind.startswith("recorder") else
                            control_value(True))
                with mock.patch.object(module, "open", wraps=open, create=True) as opened:
                    case.write(kind, True)
                temporary = ble._BOND_TEMP_FILE if kind == "ble" else path + ".tmp"
                self.assertEqual([call.args[0] for call in opened.call_args_list], [temporary, temporary])
                with open(path, "rb") as source:
                    self.assertEqual(source.read(), json.dumps(expected).encode())
