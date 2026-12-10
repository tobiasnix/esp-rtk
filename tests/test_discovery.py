# SPDX-License-Identifier: AGPL-3.0-only
"""access v11 contracts, grouped by the production responsibility."""
from http_request_fixtures import (
    dns_query
)
import unittest
from support import (discovery)

class TestDiscovery(unittest.TestCase):
    def setUp(self):
        self.ident = {"hostname": "rtk-d4e5f6", "display_name": "RTK-D4E5F6",
                      "device_id": "A1B2C3D4E5F6"}

    def test_captive_dns_shows_every_name_to_the_portal(self):
        response = discovery.captive_dns_response(
            dns_query("connectivitycheck.gstatic.com"), "192.168.4.1")
        self.assertIsNotNone(response)
        self.assertEqual(response[:2], b"\x12\x34")
        self.assertIn(bytes((192, 168, 4, 1)), response)

    def test_mdns_hostname(self):
        response = discovery.mdns_response(
            dns_query("rtk-d4e5f6.local", ident=b"\0\0"), self.ident,
            "203.0.113.20")
        self.assertIsNotNone(response)
        self.assertIn(bytes((203, 0, 113, 20)), response)

    def test_mdns_nmea_service(self):
        response = discovery.mdns_response(
            dns_query("_nmea-0183._tcp.local", 12, b"\0\0"), self.ident,
            "203.0.113.20")
        self.assertIn(b"RTK-D4E5F6", response)

    def test_mdns_processes_aaaa_and_a_in_one_package(self):
        first = discovery._encode_name("rtk-d4e5f6.local") + b"\0\x1c\0\x01"
        second = discovery._encode_name("rtk-d4e5f6.local") + b"\0\x01\0\x01"
        query = b"\0\0\0\0\0\x02\0\0\0\0\0\0" + first + second
        response = discovery.mdns_response(query, self.ident, "192.0.2.203")
        self.assertIsNotNone(response)
        self.assertEqual(response[4:6], b"\0\x02")
        self.assertIn(bytes((192, 0, 2, 203)), response)

    def test_mdns_interface_follows_sta_and_recovery_ap(self):
        self.assertEqual(discovery.active_mdns_ip(
            {"sta_ip": "192.0.2.203"}, False, "192.168.4.1"),
            "192.0.2.203")
        self.assertEqual(discovery.active_mdns_ip(
            {"sta_ip": "N/A"}, True, "192.168.4.1"), "192.168.4.1")
        self.assertIsNone(discovery.active_mdns_ip(
            {"sta_ip": "N/A"}, False, "192.168.4.1"))
