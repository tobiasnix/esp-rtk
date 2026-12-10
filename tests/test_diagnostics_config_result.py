# SPDX-License-Identifier: AGPL-3.0-only
"""support features contracts, grouped by the production responsibility."""
from host_fakes import temporary_directory
import os
import unittest
from unittest import mock
from support import cfg, state, web

class TestDiagnostics(unittest.TestCase):
    def test_idf_heap_metrics_report_free_space_instead_of_region_capacity(self):
        regions = [(10000, 6000, 5000, 3000), (20000, 8000, 7000, 1000)]
        with mock.patch("esp32.idf_heap_info", return_value=regions), \
                mock.patch.object(web, "_BOARD_SLOW_CACHE", {}), \
                mock.patch.object(web, "_BOARD_RADIO_CACHE", {}), \
                mock.patch.object(web, "_BOARD_SLOW_AT", None), \
                mock.patch.object(web, "_BOARD_RADIO_AT", None):
            metrics = web.board_metrics(fresh=True)
        self.assertEqual(metrics["idf_heap_free_bytes"], 14000)
        self.assertEqual(metrics["idf_heap_largest_block_bytes"], 7000)
        self.assertEqual(metrics["idf_heap_minimum_free_bytes"], 4000)

    def test_snapshot_does_contain_support_data_but_no_secrets(self):
        saved_config, saved_identity = dict(cfg.CONFIG), state.app.identity
        cfg.CONFIG.update({"wifi_ssid": "field-test-network", "wifi_pass": "password12",
                           "ntrip_pass": "castersecret"})
        state.app.identity = {"device_id": "ID", "device_code": "DEVICESECRET",
                              "stream_token": "STREAMSECRET"}
        try:
            snapshot = web.diagnostics_snapshot()
            rendered = web.ujson.dumps(snapshot)
        finally:
            cfg.CONFIG.clear(); cfg.CONFIG.update(saved_config)
            state.app.identity = saved_identity
        self.assertIn("field-test-network", rendered)
        for secret in ("password12", "castersecret", "DEVICESECRET", "STREAMSECRET"):
            self.assertNotIn(secret, rendered)

    def test_snapshot_serves_an_unreadable_result_as_pending(self):         # #23a M-2
        unknown = {"schema_version": 2, "status": "unknown", "details": {}}
        with mock.patch.object(web, "config_result_read", return_value=unknown):
            applied = web.diagnostics_snapshot()["config_apply"]
        self.assertEqual((applied["status"], applied["details"]),
                         ("pending", {"code": "result_unreadable"}))

    def test_config_result_survives_reloading(self):
        cwd = os.getcwd(); tmp = temporary_directory(self, prefix="esp-result-"); os.chdir(tmp)
        try:
            self.assertTrue(cfg.config_result_write("failed", "Incorrect password"))
            self.assertEqual(cfg.config_result_read()["status"], "failed")
        finally:
            os.chdir(cwd)

    def test_config_result_uptime_is_device_uptime_not_wall_clock(self):
        cwd = os.getcwd(); tmp = temporary_directory(self, prefix="esp-result-"); os.chdir(tmp)
        try:
            with mock.patch.object(state.app, "uptime_seconds", return_value=42), \
                    mock.patch("time.time", return_value=1_800_000_000):
                self.assertTrue(cfg.config_result_write("pending"))
            result = cfg.config_result_read()
        finally:
            os.chdir(cwd)
        self.assertEqual(result["uptime_sec"], 42)
        self.assertEqual(result["schema_version"], 2)
