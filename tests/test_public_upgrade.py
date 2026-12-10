# SPDX-License-Identifier: AGPL-3.0-only
"""Synthetic snapshots emitted by the actual v15.8.0 and v15.8.1 writers."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import support  # noqa: F401 - initialize MicroPython compatibility modules.
import cfg
import cfg_store
import identity
import net
import tracking

FIXTURES = Path(__file__).parent / "fixtures"


class PublicUpgradeTests(unittest.TestCase):
    def snapshots(self):
        for tag in ("v15.8.0", "v15.8.1"):
            yield json.loads((FIXTURES / ("public-" + tag + "-upgrade.json")).read_text())

    def assert_geometry(self, tracker, snapshot):
        actual = tracker.backup()
        self.assertEqual(actual["schema_version"], 5)
        self.assertEqual(tracker.feature_count(), 3)
        self.assertEqual(actual["profiles"], snapshot["backup"]["profiles"])
        old = snapshot["backup"]["projects"][0]
        project = actual["projects"][0]
        self.assertEqual((project["id"], project["name"]), (old["id"], old["name"]))
        line = project["lines"][0]
        self.assertEqual(line["id"], old["lines"][0]["id"])
        self.assertEqual(line["coordinates"], [[800000000, 5000000000, 100000],
                                              [800002000, 5000001000, 101000],
                                              [800004000, 5000002000, 102000]])
        for before, after in zip(old["lines"][0]["measurements"], line["measurements"]):
            self.assertEqual(after["precision"], "legacy_float32")
            for key, value in before.items():
                self.assertEqual(after[key], value, key)

    def test_public_stream_checkpoint_and_point_manifest_recover(self):
        for snapshot in self.snapshots():
            for suffix in ("", ".tmp", ".previous"):
                with self.subTest(tag=snapshot["source_tag"], suffix=suffix), tempfile.TemporaryDirectory() as folder:
                    for name, value in snapshot["files"].items():
                        if name in ("survey.checkpoint.json", "survey.points-v1.jsonl.segments.json"):
                            name += suffix
                        (Path(folder) / name).write_text(value)
                    tracker = tracking.Tracker(os.path.join(folder, "survey"), autoload=False,
                                               point_store_autoload=False)
                    asyncio.run(tracker.initialize_async())
                    try:
                        self.assert_geometry(tracker, snapshot)
                        self.assertEqual(Path(tracker.checkpoint_path + ".v4").read_text(),
                                         snapshot["files"]["survey.checkpoint.json"])
                    finally:
                        tracker._sync_journal(close=True)
                        tracker.point_store.close()

    def test_public_json_backup_restores(self):
        for snapshot in self.snapshots():
            with self.subTest(tag=snapshot["source_tag"]), tempfile.TemporaryDirectory() as folder:
                tracker = tracking.Tracker(os.path.join(folder, "survey"))
                try:
                    tracker.restore(snapshot["backup"])
                    self.assert_geometry(tracker, snapshot)
                finally:
                    tracker._sync_journal(close=True)
                    tracker.point_store.close()

    def test_public_journal_only_store_recovers(self):
        for snapshot in self.snapshots():
            with self.subTest(tag=snapshot["source_tag"]), tempfile.TemporaryDirectory() as folder:
                for name, value in snapshot["journal_files"].items():
                    (Path(folder) / name).write_text(value)
                tracker = tracking.Tracker(os.path.join(folder, "survey"), autoload=False,
                                           point_store_autoload=False)
                try:
                    asyncio.run(tracker.initialize_async())
                    self.assert_geometry(tracker, snapshot)
                    self.assertTrue(tracker._read_journal_history()["complete"])
                finally:
                    tracker._sync_journal(close=True)
                    tracker.point_store.close()

    def test_public_ndjson_backup_restores(self):
        for snapshot in self.snapshots():
            with self.subTest(tag=snapshot["source_tag"]), tempfile.TemporaryDirectory() as folder:
                tracker = tracking.Tracker(os.path.join(folder, "survey"))
                try:
                    tracker.restore_ndjson(iter(snapshot["backup_ndjson"].splitlines(True)))
                    self.assert_geometry(tracker, snapshot)
                finally:
                    tracker._sync_journal(close=True)
                    tracker.point_store.close()

    def test_public_archive_reactivates_additively_without_rewriting_active_points(self):
        from fakes import FIX

        def without_order(value):
            if isinstance(value, dict):
                return {key: without_order(item) for key, item in value.items() if key != "record_order"}
            if isinstance(value, list):
                return [without_order(item) for item in value]
            return value

        for snapshot in self.snapshots():
            with self.subTest(tag=snapshot["source_tag"]), tempfile.TemporaryDirectory() as folder:
                for name, value in snapshot["archive_files"].items():
                    path = Path(folder) / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(value)
                tracker = tracking.Tracker(os.path.join(folder, "survey"))
                reference = tracking.Tracker(os.path.join(folder, "reference"))
                try:
                    reference.restore_ndjson(iter(snapshot["backup_ndjson"].splitlines(True)))
                    expected = reference.backup()["projects"][0]
                    tracker.create_project("Current project")
                    tracker.start_line("Current line", 0, fix=FIX)
                    tracker.set_line_state("finish")
                    tracker.point_store.sync()
                    active = tracker.backup()["projects"][0]
                    segments = {path: path.read_bytes() for path in Path(folder).glob("survey.points-*.pjs")}
                    self.assertTrue(segments)
                    tracker.reactivate_archive(tracker.archives[0]["id"])
                    actual = tracker.backup()
                    self.assertEqual(actual["projects"][0], active)
                    self.assertEqual(without_order(actual["projects"][1]), without_order(expected))
                    for path, before in segments.items():
                        self.assertEqual(path.read_bytes(), before)
                    self.assertEqual(tracker.feature_count(), 4)
                finally:
                    for store in (tracker, reference):
                        store._sync_journal(close=True)
                        store.point_store.close()

    def test_public_config_and_identity_survive_recovery(self):
        for snapshot in self.snapshots():
            for suffix in ("", ".tmp", ".previous"):
                with self.subTest(tag=snapshot["source_tag"], suffix=suffix), tempfile.TemporaryDirectory() as folder:
                    path = os.path.join(folder, "config.json")
                    Path(path + suffix).write_text(snapshot["files"]["config.json"])
                    config = dict(cfg.DEFAULT_CONFIG, config_file=path)
                    save = mock.Mock()
                    self.assertTrue(cfg_store.load(config, cfg.DEFAULT_CONFIG, cfg.PERSIST_EXCLUDE,
                                                   save, mock.Mock()))
                    save.assert_not_called()
                    self.assertEqual(config["config_schema_version"], 3)
                    self.assertEqual(config["wifi_ssid"], "Synthetic-upgrade")
                    self.assertEqual(config["ap_pass"], "gnss-123456abcdef")
                    self.assertEqual((config["nmea_tcp_port"], config["nmea_tcp_legacy_port"]),
                                     (10110, 2947))
                    identity_path = os.path.join(folder, "identity.json")
                    Path(identity_path).write_text(snapshot["files"]["identity.json"])
                    with mock.patch.object(identity, "IDENTITY_FILE", identity_path), \
                         mock.patch.object(identity, "_read_nvs", return_value=None), \
                         mock.patch.object(identity, "_write_nvs"), \
                         mock.patch.object(identity, "_cached", None):
                        result = identity.load_identity(mac=b"\x01\x02\x03\x04\x05\x06")
                    self.assertEqual(result["device_code"], "SYNTHETIC123")
                    self.assertEqual(result["stream_token"], "0123456789abcdef0123456789abcdef")
                    self.assertEqual(result["ble_pin"], "123456")
                    with mock.patch.dict(cfg.CONFIG, config, clear=True), \
                         mock.patch.object(net, "load_identity", return_value=result), \
                         mock.patch.object(net.app, "identity", None), \
                         mock.patch.object(net, "generate_ap_password") as generate, \
                         mock.patch.object(net, "save_config") as persist:
                        net.NetworkManager()
                        self.assertEqual(cfg.CONFIG["ap_pass"], "gnss-123456abcdef")
                        self.assertEqual(cfg.CONFIG["ap_ssid"], result["ap_ssid"])
                        self.assertEqual(cfg.CONFIG["hostname"], result["hostname"])
                        generate.assert_not_called()
                        persist.assert_not_called()

    def test_public_primary_port_2947_is_preserved_without_a_migration_save(self):
        for snapshot in self.snapshots():
            with self.subTest(tag=snapshot["source_tag"]), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "config.json"
                stored = json.loads(snapshot["files"]["config.json"])
                stored.update(nmea_tcp_port=2947, nmea_tcp_legacy_enabled=False)
                path.write_text(json.dumps(stored))
                before = path.read_bytes()
                config = dict(cfg.DEFAULT_CONFIG, config_file=str(path))
                save = mock.Mock()
                self.assertTrue(cfg_store.load(config, cfg.DEFAULT_CONFIG, cfg.PERSIST_EXCLUDE,
                                               save, mock.Mock()))
                self.assertEqual(config["nmea_tcp_port"], 2947)
                self.assertFalse(config["nmea_tcp_legacy_enabled"])
                self.assertEqual(path.read_bytes(), before)
                save.assert_not_called()
