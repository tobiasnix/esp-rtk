# SPDX-License-Identifier: AGPL-3.0-only
"""Legacy partial credentials must survive recovery and its own power cuts."""
import json
import os
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401 - initialize MicroPython adapters
import identity
import field_diagnostics as diagnostics
from atomic_identity_fixtures import OwnerCase, MODULES
from restore_power_cut_fixtures import littlefs

VALUES = {"device_code": "aB" * 6, "stream_token": "cD" * 16, "ble_pin": "000000"}


def write(path, value, opener=open):
    with opener(path, "w") as target:
        json.dump(dict(value, schema_version=1), target)


def snapshot(folder):
    result = {}
    for name in os.listdir(folder):
        with open(folder + "/" + name, "rb") as source:
            result[name] = source.read()
    return result


class IdentityLegacyRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(identity.reset_cache)

    def boot(self):
        with mock.patch.object(identity, "generate_device_code", side_effect=AssertionError), \
                mock.patch.object(identity, "generate_stream_token", side_effect=AssertionError), \
                mock.patch.object(identity, "generate_ble_pin", side_effect=AssertionError):
            result = identity.load_identity(bytes(range(6)), force_reload=True)
        self.assertEqual({key: result[key] for key in VALUES}, VALUES)

    def test_compatible_complete_sidecar_preserves_missing_fields(self):
        for suffix in (".tmp", ".previous"):
            for key in VALUES:
                with self.subTest(suffix=suffix, key=key), tempfile.TemporaryDirectory() as folder, OwnerCase(folder):
                    write(identity.IDENTITY_FILE, {key: VALUES[key]})
                    write(identity.IDENTITY_FILE + suffix, VALUES)
                    self.boot()
                    self.boot()

    def test_partial_only_keeps_known_field_and_generates_only_missing_fields(self):
        for suffix in ("", ".tmp", ".previous"):
            for key in VALUES:
                with self.subTest(suffix=suffix, key=key), tempfile.TemporaryDirectory() as folder, OwnerCase(folder):
                    write(identity.IDENTITY_FILE + suffix, {key: VALUES[key]})
                    generators = []
                    for field, name in (("device_code", "generate_device_code"),
                                        ("stream_token", "generate_stream_token"),
                                        ("ble_pin", "generate_ble_pin")):
                        patch = mock.patch.object(identity, name, return_value=VALUES[field])
                        generators.append((field, patch, patch.start()))
                    try:
                        result = identity.load_identity(bytes(range(6)), force_reload=True)
                    finally:
                        for _, patch, _ in generators: patch.stop()
                    self.assertEqual({field: result[field] for field in VALUES}, VALUES)
                    for field, _, generator in generators:
                        self.assertEqual(generator.call_count, 0 if key == field else 1)
                    self.boot()

    def test_conflicting_or_distributed_sources_stop_before_any_mutation(self):
        for suffix in (".tmp", ".previous"):
            for key in VALUES:
                with self.subTest(suffix=suffix, key=key), tempfile.TemporaryDirectory() as folder, OwnerCase(folder):
                    write(identity.IDENTITY_FILE, {key: VALUES[key]})
                    for ancestor in (dict(VALUES, **{key: "111111" if key == "ble_pin" else VALUES[key].swapcase()}),
                                     {field: value for field, value in VALUES.items() if field != key}):
                        write(identity.IDENTITY_FILE + suffix, ancestor)
                        before = snapshot(folder)
                        for _ in range(2):
                            with self.assertRaises(OSError): self.boot()
                            self.assertEqual(snapshot(folder), before)

    def test_partial_ancestor_io_error_preserves_all_copies(self):
        for suffix in (".tmp", ".previous"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as folder, OwnerCase(folder):
                write(identity.IDENTITY_FILE, {"device_code": VALUES["device_code"]})
                write(identity.IDENTITY_FILE + suffix, VALUES)
                before = snapshot(folder)
                def opened(path, *args, **kwargs):
                    if path == identity.IDENTITY_FILE + suffix:
                        raise OSError(5, "synthetic read failure")
                    return open(path, *args, **kwargs)
                with mock.patch.object(identity, "open", opened, create=True):
                    with self.assertRaises(OSError): self.boot()
                self.assertEqual(snapshot(folder), before)

    def test_complete_primary_is_authoritative_and_uses_one_read(self):
        with tempfile.TemporaryDirectory() as folder, OwnerCase(folder):
            write(identity.IDENTITY_FILE, VALUES)
            write(identity.IDENTITY_FILE + ".previous", {"device_code": "E" * 12})
            with mock.patch.object(identity, "open", wraps=open, create=True) as opened:
                self.assertEqual(identity._read_file(), VALUES)
            self.assertEqual([call.args[0] for call in opened.call_args_list], [identity.IDENTITY_FILE])

    def test_distributed_partials_can_select_a_later_complete_candidate(self):
        with tempfile.TemporaryDirectory() as folder, OwnerCase(folder):
            write(identity.IDENTITY_FILE, {"device_code": VALUES["device_code"]})
            write(identity.IDENTITY_FILE + ".tmp", {"stream_token": VALUES["stream_token"]})
            write(identity.IDENTITY_FILE + ".previous", VALUES)
            self.boot()
            self.boot()

    @unittest.skipUnless(littlefs, "littlefs-python not installed")
    def test_partial_recovery_littlefs_program_erase_cuts_preserve_all_fields(self):
        from lfs_image import Volume
        for suffix in (".tmp", ".previous"):
            for key in VALUES:
                with self.subTest(suffix=suffix, key=key), OwnerCase(""):
                    with Volume(extra_modules=MODULES) as volume:
                        write(identity.IDENTITY_FILE, {key: VALUES[key]}, volume.open)
                        write(identity.IDENTITY_FILE + suffix, VALUES, volume.open)
                        initial = volume.image()
                    with Volume(initial, extra_modules=MODULES) as volume:
                        volume.context.writes = 0
                        self.boot()
                        total = volume.context.writes
                    with Volume(initial, extra_modules=MODULES) as volume:
                        volume.context.writes = 0
                        volume.cut_before(*range(total + 1))
                        self.boot()
                        images = volume.images()
                    self.assertGreater(total, 0)
                    for image in images.values():
                        with Volume(image, extra_modules=MODULES):
                            self.boot()
                            self.boot()

    def test_recorder_verification_rejects_numeric_bool_but_legacy_reader_stays_off(self):
        for enabled, numeric in ((True, 1), (False, 0)):
            with self.subTest(enabled=enabled), tempfile.TemporaryDirectory() as folder, OwnerCase(folder) as case:
                recorder = diagnostics.FieldRecorder(case.prefix)
                recorder._persist(not enabled, "synthetic-session")
                path = case.prefix + ".state"
                before = snapshot(folder)
                def opened(name, mode="r", *args, **kwargs):
                    if name == path + ".tmp" and mode == "r":
                        with open(name, "w") as target:
                            json.dump({"enabled": numeric, "session": "synthetic-session"}, target)
                    return open(name, mode, *args, **kwargs)
                with mock.patch.object(diagnostics, "open", opened, create=True):
                    with self.assertRaises(ValueError): recorder._persist(enabled, "synthetic-session")
                self.assertEqual(snapshot(folder), before)
                with open(path, "w") as target:
                    json.dump({"enabled": numeric, "session": "synthetic-session"}, target)
                recorder.initialize()
                self.assertFalse(recorder.enabled)
