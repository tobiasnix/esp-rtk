# SPDX-License-Identifier: AGPL-3.0-only
"""Board metrics for the status bar. Everything that the device gives about itself. The point is diagnosis in the field: a bad radio connection or a hot chip explain fades that you otherwise only see as "does not work".
"""
import os
from host_fakes import REPO
import unittest
import asyncio
from unittest import mock

from support import web


class TestMetrics(unittest.TestCase):
    def test_give_me_a_dict(self):
        self.assertIsInstance(web.board_metrics(), dict)

    def test_contains_the_expected_fields(self):
        m = web.board_metrics()
        for field in ("cpu_hz", "flash_bytes", "fs_total_bytes", "fs_free_bytes",
                     "ram_free_bytes", "ram_alloc_bytes", "mcu_temp_c",
                     "idf_heap_free_bytes", "wifi_rssi", "wifi_channel",
                     "wifi_txpower_dbm", "ap_clients"):
            self.assertIn(field, m, field)

    def test_survives_missing_hardware(self):
        """On other firmware, individual values are missing - this must not cause /status to crash."""
        import sys
        echt = sys.modules.get("esp32")
        sys.modules["esp32"] = None
        try:
            m = web.board_metrics(True)
            self.assertIsNone(m["mcu_temp_c"])
        finally:
            if echt is None:
                sys.modules.pop("esp32", None)
            else:
                sys.modules["esp32"] = echt

    def test_values_are_numbers_or_none(self):
        for key, value in web.board_metrics().items():
            self.assertTrue(value is None or isinstance(value, (int, float)),
                            "%s = %r" % (key, value))

    def test_flash_metrics_track_the_cached_budget_without_a_filesystem_query(self):
        with mock.patch.object(web, "_BOARD_SLOW_AT", None), \
                mock.patch.object(web.tracker, "_storage_sample", None), \
                mock.patch.object(web.tracker, "_storage_budget_used", 0), \
                mock.patch.object(web.os, "statvfs", wraps=web.os.statvfs) as statvfs:
            missing = web.board_metrics()
            self.assertIsNone(missing["fs_total_bytes"])
            self.assertIsNone(missing["fs_free_bytes"])
            web.tracker._storage_sample = (100_000, 32_000, 4_096)
            web.tracker.charge_storage(4_096)
            charged = web.board_metrics()
            self.assertEqual(charged["fs_total_bytes"], 100_000)
            self.assertEqual(charged["fs_free_bytes"], 23_808)
            web.tracker.charge_storage(32_768)
            self.assertEqual(web.board_metrics()["fs_free_bytes"], 0)
            web.tracker.invalidate_storage_sample()
            self.assertIsNone(web.board_metrics()["fs_free_bytes"])
        statvfs.assert_not_called()

    def test_explicit_point_in_time_probe_is_not_shared_with_live_metrics(self):
        with mock.patch.object(web.tracker, "_storage_sample", None), \
                mock.patch.object(web.os, "statvfs", return_value=(4096, 4096, 200, 80, 80)) as statvfs:
            fresh = web.board_metrics(fresh=True)
            self.assertEqual(fresh["fs_total_bytes"], 4096 * 200)
            self.assertEqual(fresh["fs_free_bytes"], 4096 * 80)
            self.assertIsNone(web.board_metrics()["fs_free_bytes"])
        statvfs.assert_called_once_with("/")


class TestStatusContainsMetrics(unittest.TestCase):
    def test_repeated_status_polls_do_not_rescan_flash_and_read_current_ram(self):
        web._BOARD_SLOW_AT = web._BOARD_RADIO_AT = None
        replies = []
        with mock.patch.object(web, "_read_allowed", return_value=True), \
                mock.patch.object(web, "_instances", {}), \
                mock.patch.object(web, "_send_json", side_effect=lambda writer, data: replies.append(data)), \
                mock.patch.object(web.os, "statvfs", wraps=web.os.statvfs) as statvfs, \
                mock.patch.object(web.gc, "mem_free", return_value=100000) as ram:
            asyncio.run(web._handle_status_request(None, "/status", "", False, {}))
            ram.return_value = 90000
            asyncio.run(web._handle_status_request(None, "/status", "", False, {}))
        statvfs.assert_not_called()
        self.assertEqual([reply["board"]["ram_free_bytes"] for reply in replies],
                         [100000, 90000])

    def test_system_block_is_expanding(self):
        # The status line of the surface reads it from /status.
        with open(os.path.join(REPO, 'web.py')) as fh:
            self.assertIn("board_metrics()", fh.read())
