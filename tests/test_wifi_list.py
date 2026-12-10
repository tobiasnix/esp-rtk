# SPDX-License-Identifier: AGPL-3.0-only
"""Multiple Wi-Fi networks with fallbacks. An RTK rover moves between home, car hotspot and field. Previously, "different Wi-Fi" was always called: connect to the configuration AP and reconfigure.
"""
import unittest

from support import cfg, net


class TestConfiguredNetworks(unittest.TestCase):
    def setUp(self):
        self.saved = dict(cfg.CONFIG)

    def tearDown(self):
        cfg.CONFIG.clear()
        cfg.CONFIG.update(self.saved)

    def test_primary_network_is_in_front(self):
        cfg.CONFIG["wifi_ssid"] = "Home"
        cfg.CONFIG["wifi_pass"] = "hidden-value"
        cfg.CONFIG["wifi_networks"] = []
        self.assertEqual(cfg.configured_networks(), [("Home", "hidden-value")])

    def test_other_networks_follow(self):
        cfg.CONFIG["wifi_ssid"] = "Home"
        cfg.CONFIG["wifi_pass"] = "a"
        cfg.CONFIG["wifi_networks"] = [["Auto", "b"], ["Field", "c"]]
        self.assertEqual(cfg.configured_networks(),
                         [("Home", "a"), ("Auto", "b"), ("Field", "c")])

    def test_without_a_primary_network(self):
        cfg.CONFIG["wifi_ssid"] = ""
        cfg.CONFIG["wifi_networks"] = [["Auto", "b"]]
        self.assertEqual(cfg.configured_networks(), [("Auto", "b")])

    def test_double_ssid_only_once(self):
        cfg.CONFIG["wifi_ssid"] = "Home"
        cfg.CONFIG["wifi_pass"] = "a"
        cfg.CONFIG["wifi_networks"] = [["Home", "obsolete"], ["Auto", "b"]]
        self.assertEqual(cfg.configured_networks(), [("Home", "a"), ("Auto", "b")])

    def test_broken_entries_are_skipped(self):
        cfg.CONFIG["wifi_ssid"] = ""
        cfg.CONFIG["wifi_networks"] = [["Gut", "x"], ["OhnePass"], [], "quatsch", None]
        self.assertEqual(cfg.configured_networks(), [("Gut", "x")])


class TestOrderBySignalStrength(unittest.TestCase):
    """The scan tells you which networks are there - then you try them in the CONFIGURE order, not by field strength. The form calls the list "diversion networks"; the word promises a ranking. Sorting by field strength made the choice unpredictable and thus also the IP address under which the device can be found.
    """

    SCAN = [
        (b"Field", b"\x01", 11, -80, 3, False),
        (b"Home", b"\x02", 10, -31, 3, False),
        (b"Fremd", b"\x03", 6, -40, 3, False),
    ]

    def test_only_visible_networks(self):
        configured = [("Home", "a"), ("Auto", "b"), ("Field", "c")]
        self.assertEqual(net.order_networks(configured, self.SCAN),
                         [("Home", "a"), ("Field", "c")])

    def test_configured_order_wins(self):
        # Field is clearly weaker with -80 dBm than Home with -31, but is in front - so
        # it is tried first.
        configured = [("Field", "c"), ("Home", "a")]
        self.assertEqual([s for s, _p in net.order_networks(configured, self.SCAN)],
                         ["Field", "Home"])

    def test_the_main_network_remains_the_main_network(self):
        configured = [("Home", "a"), ("Field", "c")]
        self.assertEqual([s for s, _p in net.order_networks(configured, self.SCAN)],
                         ["Home", "Field"])

    def test_without_scan_the_configured_order_remains(self):
        configured = [("Auto", "b"), ("Home", "a")]
        self.assertEqual(net.order_networks(configured, []), configured)
        self.assertEqual(net.order_networks(configured, None), configured)

    def test_no_configured_network_is_visible(self):
        # Then try everyone anyway - the scan may be wrong.
        configured = [("Auto", "b")]
        self.assertEqual(net.order_networks(configured, self.SCAN), configured)

    def test_unicode_characters_in_name(self):
        scan = [("Café".encode(), b"\x01", 1, -50, 3, False)]
        self.assertEqual(net.order_networks([("Café", "x")], scan), [("Café", "x")])


if __name__ == "__main__":
    unittest.main()
