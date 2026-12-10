# SPDX-License-Identifier: AGPL-3.0-only
"""Access protection for AP password and local-network configuration."""
import unittest

from support import cfg


class TestRandomApPassword(unittest.TestCase):
    """The password derived from the MAC was known in radio range. The AP-MAC is the BSSID and is available in every Wi-Fi beacon; since the derivation method is available in the public repository, anyone could calculate it within range.
    """

    def test_it_s_random(self):
        a = cfg.generate_ap_password()
        b = cfg.generate_ap_password()
        self.assertNotEqual(a, b)

    def test_is_not_changeable_via_the_form(self):
        pw = cfg.generate_ap_password()
        values, error = cfg.validate_settings({"ap_pass": pw})
        self.assertIsNone(error)
        self.assertNotIn("ap_pass", values)

    def test_remains_recognisable(self):
        self.assertTrue(cfg.generate_ap_password().startswith("gnss-"))

    def test_i_have_enough_entropy(self):
        # 12 Hexzeichen = 48 Bit. Shorter would be in Funkreichweite angreifbar.
        self.assertGreaterEqual(len(cfg.generate_ap_password()), 17)


if __name__ == "__main__":
    unittest.main()
