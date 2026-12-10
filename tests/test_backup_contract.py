# SPDX-License-Identifier: AGPL-3.0-only
"""support features contracts, grouped by the production responsibility."""
import unittest
from support import cfg, web

class TestBackup(unittest.TestCase):
    def setUp(self):
        self.saved = dict(cfg.CONFIG)

    def tearDown(self):
        cfg.CONFIG.clear(); cfg.CONFIG.update(self.saved)

    def test_backup_contains_trade_secrets_but_no_identity(self):
        cfg.CONFIG.update({"wifi_ssid": "field-test-network", "wifi_pass": "password12",
                           "ntrip_pass": "castersecret"})
        result = web.config_backup()
        self.assertEqual(result["kind"], "esp-rtk-config-backup")
        self.assertEqual(result["config"]["wifi_pass"], "password12")
        self.assertNotIn("device_code", result["config"])
        self.assertNotIn("stream_token", result["config"])

    def test_restore_validated_schema_and_wlan_passwords(self):
        values, error = web.validate_backup({"schema_version": 1,
            "kind": "esp-rtk-config-backup", "config": {
                "wifi_ssid": "field-test-network", "wifi_pass": "password12",
                "wifi_networks": [["Field", "fallback12"]]}})
        self.assertIsNone(error)
        self.assertEqual(values["wifi_networks"], [["Field", "fallback12"]])
        _values, error = web.validate_backup({"schema_version": 9})
        self.assertIn("schema", error)
