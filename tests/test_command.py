# SPDX-License-Identifier: AGPL-3.0-only
"""Validate receiver commands before forwarding them to UART.

The command channel and its $PQTM/$PAIR allowlist are described in
``docs/technical.md``. Invalid input must never reach the receiver.
"""
import unittest

from support import gnss, sentence


class TestCommandValidation(unittest.TestCase):
    def accepted(self, sentence):
        ok, error = gnss.check_command(sentence)
        self.assertIsNone(error, "unexpectedly rejected: %s" % error)
        return ok

    def rejected(self, sentence):
        ok, error = gnss.check_command(sentence)
        self.assertIsNone(ok)
        self.assertTrue(error)
        return error

    def test_quectel_version_query(self):
        # Representative LC29H version query for the documented command channel.
        self.assertEqual(self.accepted("$PQTMVERNO*58"), "$PQTMVERNO*58")

    def test_q_ctel_configuration_query(self):
        self.accepted(sentence("PQTMCFGRCVRMODE,R"))
        self.accepted(sentence("PQTMCFGCNST,R"))

    def test_pair_is_accepted(self):
        self.accepted(sentence("PAIR001,0,0"))

    def test_surrounding_spaces_are_removed(self):
        self.assertEqual(self.accepted("  $PQTMVERNO*58 \r\n"), "$PQTMVERNO*58")

    def test_wrong_checksum(self):
        self.rejected("$PQTMVERNO*00")

    def test_no_checksum(self):
        self.rejected("$PQTMVERNO")

    def test_foreign_prefix_is_rejected(self):
        # Only proprietary configuration sets, no position data.
        self.rejected(sentence("GNGGA,1"))

    def test_without_dollars(self):
        self.rejected("PQTMVERNO*58")

    def test_empty(self):
        self.rejected("")
        self.rejected("   ")

    def test_linebreak_in_middle(self):
        # Otherwise, two orders could be placed in one.
        self.rejected("$PQTMVERNO*58\r\n$PQTMSRR*4B")

    def test_too_long(self):
        self.rejected("$PQTM" + "A" * 200 + "*00")

    def test_non_printable_marks(self):
        self.rejected("$PQTM\x00VERNO*58")


class TestResponseBuffer(unittest.TestCase):
    def setUp(self):
        gnss.replies.clear()

    def tearDown(self):
        gnss.replies.clear()

    def test_response_is_recorded(self):
        gnss.remember_reply("$PQTMVERNO,LC29HDANR11A03S_RSA*07")
        self.assertEqual(len(gnss.replies), 1)

    def test_buffers_remain_limited(self):
        for i in range(50):
            gnss.remember_reply("$PQTMX,%d*00" % i)
        self.assertLessEqual(len(gnss.replies), gnss.REPLY_MAX)
        # The youngest survived.
        self.assertIn("49", gnss.replies[-1])


if __name__ == "__main__":
    unittest.main()
