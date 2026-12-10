# SPDX-License-Identifier: AGPL-3.0-only
"""support features contracts, grouped by the production responsibility."""
import unittest
from unittest import mock
from support import net, web

class TestWifiScan(unittest.IsolatedAsyncioTestCase):
    async def test_deduplicated_and_sorted_without_bssid(self):
        # Exercise the requested-scan path used by /api/wifi-scan.
        manager = net.NetworkManager.__new__(net.NetworkManager)
        manager.scan_requested = True
        scan = [(b"field-test-network", b"mac1", 1, -70, 3, False),
                (b"field-test-network", b"mac2", 6, -40, 3, False),
                (b"offen", b"mac3", 1, -50, 0, False)]
        with mock.patch.object(net.app, "recording_active", return_value=False), \
                mock.patch.object(manager, "_ensure_sta_for_scan", new=mock.AsyncMock(return_value=True)), \
                mock.patch.object(manager, "_scan", new=mock.AsyncMock(return_value=scan)):
            await manager._service_requested_scan()
        self.assertIsNone(manager.scan_error)
        self.assertFalse(manager.scan_requested)
        result = manager.scan_results
        self.assertEqual([item["ssid"] for item in result], ["field-test-network", "offen"])
        self.assertNotIn("bssid", result[0])
        self.assertEqual(result[0]["rssi"], -40)
        self.assertTrue(result[0]["secured"])

    def test_masked_network_edits_preserve_existing_passwords(self):
        current = [["Field", "fallback12"], ["Open", ""]]
        self.assertEqual(web.merge_masked_wifi_networks([
            {"ssid": "Field", "password_set": True},
            {"ssid": "Open", "password_set": False},
            {"ssid": "New", "password": "newpass12"}], current),
            [["Field", "fallback12"], ["Open", ""], ["New", "newpass12"]])
