# SPDX-License-Identifier: AGPL-3.0-only
"""#3: the access-point password never leaves the device through a log channel.

log() writes to the serial console, the RTC flight recorder and errors.log;
/errors, /api/log and the support package serve the latter two. The generated
password therefore must not pass through log(), and lines an older firmware
already recorded in clear text are redacted on the way out.
"""
import asyncio
import json
import os
import re
import sys
import unittest
from unittest import mock

from host_fakes import REPO
from support import FakeStreamWriter as FakeWriter
from support import TempCwdTestCase, cfg, state, web

SECRET = "gnss-0123456789ab"
OLD_SECRET = "gnss-feedfacecafe"


def _ensure(password=SECRET, protected=False, saved=True, existing=""):
    """Run net._ensure_ap_password() on one branch with the real logger."""
    import net
    manager = net.NetworkManager.__new__(net.NetworkManager)
    printed = []
    with mock.patch.dict(net.CONFIG, {"ap_pass": existing}), \
            mock.patch.object(net, "generate_ap_password", return_value=password), \
            mock.patch.object(net, "config_file_protected", return_value=protected), \
            mock.patch.object(net, "save_config", return_value=saved), \
            mock.patch("builtins.print", side_effect=lambda *a, **k: printed.append(
                " ".join(str(item) for item in a))):
        manager._ensure_ap_password()
        stored = net.CONFIG["ap_pass"]
    return printed, stored


class TestGeneratedPasswordIsNotLogged(TempCwdTestCase):
    BRANCHES = (
        ("unreadable config", {"protected": True}, "WARN"),
        ("save failed", {"saved": False}, "ERROR"),
        ("saved", {}, "INFO"),
    )

    def setUp(self):
        super().setUp()
        sys.modules["machine"].RTC().memory(b"")
        cfg.flight_recorder_reset()
        cfg.errorlog_reset_state()
        cfg.CONFIG["log_level"] = "DEBUG"

    def test_no_log_channel_carries_the_password(self):
        for name, kwargs, severity in self.BRANCHES:
            with self.subTest(branch=name):
                import net
                with mock.patch.object(net, "log", wraps=net.log) as log:
                    printed, _stored = _ensure(**kwargs)
                self.assertEqual([call.args[0] for call in log.call_args_list], [severity])
                for call in log.call_args_list:
                    self.assertNotIn(SECRET, " ".join(str(arg) for arg in call.args))
                    self.assertIn("AP password", call.args[2])
                self.assertNotIn(SECRET, cfg.read_flight_recorder())
                self.assertNotIn(SECRET, cfg.read_error_log())
                entries = json.dumps(cfg.incremental_error_log())
                self.assertNotIn(SECRET, entries)
                # The one console-only line: printed once, never recorded.
                self.assertEqual(len([line for line in printed if SECRET in line]), 1)

    def test_log_line_names_the_reason_and_the_outcome(self):
        import net
        for existing, reason in (("", "was not configured"),
                                 ("DEV-CODE", "was shared with the device code")):
            for name, kwargs, _severity in self.BRANCHES:
                with self.subTest(reason=reason, branch=name), \
                        mock.patch.object(net, "log") as log, \
                        mock.patch.object(net.app, "identity", {"device_code": "DEV-CODE"}):
                    _ensure(existing=existing, **kwargs)
                    message = log.call_args.args[2]
                    self.assertIn(reason, message)
                    self.assertIn("generated", message)
                    self.assertNotIn(SECRET, message)

    def test_plain_print_is_not_captured_by_a_recorder(self):
        # The console-only print is acceptable only while nothing redirects
        # stdout into a recorder (os.dupterm, webrepl) on the device.
        for name in sorted(os.listdir(REPO)):
            if not name.endswith(".py"):
                continue
            with open(os.path.join(REPO, name), encoding="utf-8") as source:
                for line in source:
                    code = line.split("#", 1)[0]
                    self.assertIsNone(re.search(r"\bdupterm\s*\(", code), name)
                    self.assertIsNone(re.match(r"\s*(import|from)\s+webrepl\b", code), name)


class _RecordedSecretCase(TempCwdTestCase):
    """A device whose logs hold the password in clear text (older firmware)."""

    def setUp(self):
        super().setUp()
        line = "[%9.1f] INFO  WIFI  AP password was not configured - replaced: %s"
        sys.modules["machine"].RTC().memory((line % (1.0, SECRET)).encode())
        cfg.flight_recorder_reset()           # adopt: the previous session
        cfg.errorlog_reset_state()
        cfg.CONFIG["ap_pass"] = SECRET
        # Current session and flash, as the old WARN/ERROR branches wrote them.
        cfg.log("ERROR", "WIFI", "AP password was not configured - could not be saved, "
                "valid until the next boot: %s" % SECRET)
        self.assertIn(SECRET, cfg.previous_flight_recorder())
        self.assertIn(SECRET, cfg.read_flight_recorder())
        self.assertIn(SECRET, cfg.read_error_log())

    def request(self, path, query=""):
        writer = FakeWriter()
        with mock.patch.object(web, "_admin_allowed", return_value=True):
            asyncio.run(web._handle_status_request(writer, path, query, False, {}))
        return bytes(writer.buf).decode("utf-8")


class TestRecordedPasswordIsRedacted(_RecordedSecretCase):
    def test_errors_page(self):
        body = self.request("/errors")
        self.assertIn("AP password was not configured", body)
        self.assertIn("[REDACTED]", body)
        self.assertNotIn(SECRET, body)

    def test_incremental_log(self):
        body = self.request("/api/log", "limit=200")
        self.assertIn("AP password was not configured", body)
        self.assertIn("[REDACTED]", body)
        self.assertNotIn(SECRET, body)

    def test_short_or_missing_password_redacts_nothing(self):
        for value in ("", None, "ab", 12345):
            with self.subTest(value=value):
                cfg.CONFIG["ap_pass"] = value
                self.assertIn(SECRET, self.request("/errors"))

    def test_only_the_current_password_is_known(self):
        cfg.log("ERROR", "WIFI", "older value: %s" % OLD_SECRET)
        body = self.request("/errors")
        self.assertNotIn(SECRET, body)
        self.assertIn(OLD_SECRET, body)   # documented limit: the device forgot it


class TestSnapshotRedactsApPassword(_RecordedSecretCase):
    def test_value_appears_nowhere_in_the_serialised_snapshot(self):
        saved_errors = list(state.app.errors)
        self.addCleanup(lambda: state.app.errors.__setitem__(slice(None), saved_errors))
        state.app.errors.append({"nested": [{"text": "ap %s here" % SECRET}]})
        with mock.patch.dict(state.app.stats, {"probe": {"deep": [SECRET, {"x": SECRET}]}}):
            rendered = json.dumps(web.diagnostics_snapshot())
        self.assertIn("[REDACTED]", rendered)
        self.assertIn("AP password was not configured", rendered)
        self.assertNotIn(SECRET, rendered)


class TestBackupMarksPlaintextCredentials(unittest.TestCase):
    def setUp(self):
        self.saved = dict(cfg.CONFIG)
        self.addCleanup(lambda: (cfg.CONFIG.clear(), cfg.CONFIG.update(self.saved)))

    def test_backup_keeps_the_credentials_and_says_so(self):
        cfg.CONFIG["ap_pass"] = SECRET
        backup = web.config_backup()
        self.assertEqual(backup["credentials"]["ap_pass"], SECRET)
        self.assertIs(backup["contains_plaintext_credentials"], True)

    def test_marker_does_not_change_the_restore(self):
        backup = json.loads(json.dumps(web.config_backup()))
        with_marker, error = web.backup_restore_plan(backup)
        self.assertIsNone(error)
        del backup["contains_plaintext_credentials"]          # a backup of older firmware
        without_marker, error = web.backup_restore_plan(backup)
        self.assertIsNone(error)
        self.assertEqual(with_marker, without_marker)
        self.assertNotIn("ap_pass", with_marker["values"])


if __name__ == "__main__":
    unittest.main()
