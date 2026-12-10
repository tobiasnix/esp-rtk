# SPDX-License-Identifier: AGPL-3.0-only
"""access v11 contracts, grouped by the production responsibility."""
from http_request_fixtures import (
    EPOCH_2000,
    JUMP_26Y_S
)
from support import TempCwdTestCase
import asyncio
import os
import tempfile
import unittest
from unittest import mock
from support import (access, ble, cfg, fanout, identity, state,
                     web, FakeNVS)

class TestIdentity(TempCwdTestCase):
    def setUp(self):
        super().setUp()
        FakeNVS.namespaces.clear()
        identity.reset_cache()

    def tearDown(self):
        identity.reset_cache()
        os.chdir(self.cwd)

    def test_id_and_names_are_deterministic(self):
        result = identity.load_identity(mac=b"\xa1\xb2\xc3\xd4\xe5\xf6")
        self.assertEqual(result["device_id"], "A1B2C3D4E5F6")
        self.assertEqual(result["display_name"], "RTK-D4E5F6")
        self.assertEqual(result["ap_ssid"], "RTK-D4E5F6-SETUP")
        self.assertEqual(result["hostname"], "rtk-d4e5f6")

    def test_code_remains_stable_over_reload(self):
        first = identity.load_identity(mac=b"\x01\x02\x03\x04\x05\x06")
        identity.reset_cache()
        second = identity.load_identity(mac=b"\x01\x02\x03\x04\x05\x06")
        self.assertEqual(first["device_code"], second["device_code"])
        self.assertEqual(len(first["device_code"]), 12)
        self.assertEqual(first["stream_token"], second["stream_token"])
        self.assertEqual(len(first["stream_token"]), 32)
        self.assertNotEqual(first["device_code"], first["stream_token"])
        self.assertEqual(first["ble_pin"], second["ble_pin"])
        self.assertEqual(len(first["ble_pin"]), 6)
        self.assertTrue(first["ble_pin"].isdigit())

    def test_stream_token_can_be_rotated_independently(self):
        first = identity.load_identity(mac=b"\x01\x02\x03\x04\x05\x06")
        replacement = identity.rotate_stream_token()
        current = identity.load_identity()
        self.assertNotEqual(replacement, first["stream_token"])
        self.assertEqual(current["stream_token"], replacement)
        self.assertEqual(current["device_code"], first["device_code"])


class TestSessions(unittest.TestCase):
    def setUp(self):
        access.reset()

    def tearDown(self):
        access.reset()

    def test_login_cookie_and_csrf(self):
        session, error = access.login("ABCDEF123456", "ABCDEF123456",
                                      "192.0.2.4", now=100)
        self.assertIsNone(error)
        cookie = "x=1; rtk_session=%s" % session["token"]
        self.assertIsNotNone(access.authenticate(cookie, now=101))
        self.assertIsNone(access.authenticate(cookie, "wrong", True, now=101))
        self.assertIsNotNone(access.authenticate(cookie, session["csrf"], True,
                                                  now=101))

    def test_session_expires_upon_inactivity(self):
        session, _ = access.login("code", "code", now=100)
        cookie = "rtk_session=" + session["token"]
        self.assertIsNone(access.authenticate(
            cookie, now=100 + access.SESSION_IDLE_SEC + 1))

    def test_session_active_does_not_extend_the_idle_window(self):
        session, _ = access.login("code", "code", now=100)
        cookie = "rtk_session=" + session["token"]
        self.assertTrue(access.session_active(cookie, now=100 + access.SESSION_IDLE_SEC - 1))
        self.assertTrue(access.session_active(cookie, now=100 + access.SESSION_IDLE_SEC))
        self.assertFalse(access.session_active(cookie, now=100 + access.SESSION_IDLE_SEC + 1))
        self.assertFalse(access.session_active("", now=101))
        self.assertFalse(access.session_active("rtk_session=unknown", now=101))

    def test_duration_is_independent_of_ntp_calendar_time(self):
        original_ticks, original_time = access.time.ticks_ms, access.time.time
        try:
            access.time.ticks_ms = lambda: 100_000
            access.time.time = lambda: 1
            session, _ = access.login("code", "code")
            access.time.time = lambda: 2_000_000_000
            access.time.ticks_ms = lambda: 101_000
            self.assertIsNotNone(access.authenticate(
                "rtk_session=" + session["token"]))
        finally:
            access.time.ticks_ms, access.time.time = original_ticks, original_time

    def test_five_errors_throttle(self):
        for stamp in range(5):
            session, error = access.login("wrong", "correct", "peer", now=stamp)
            self.assertIsNone(session)
            self.assertEqual(error, "invalid")
        session, error = access.login("correct", "correct", "peer", now=5)
        self.assertIsNone(session)
        self.assertEqual(error, "blocked")


class TestTransportContracts(unittest.TestCase):
    def setUp(self):
        self.saved_config = dict(cfg.CONFIG)
        self.saved_identity = state.app.identity
        state.app.identity = {
            "device_id": "A1B2C3D4E5F6", "display_name": "RTK-D4E5F6",
            "ble_name": "RTK-D4E5F6", "hostname": "rtk-d4e5f6",
            "device_code": "ABCDEF123456", "stream_token": "STREAM123",
            "ble_pin": "123456",
        }

    def tearDown(self):
        cfg.CONFIG.clear()
        cfg.CONFIG.update(self.saved_config)
        state.app.identity = self.saved_identity

    def test_access_api_is_stable_and_exposes_no_secret(self):
        result = web.access_info()
        self.assertEqual(result["schema_version"], 2)
        self.assertEqual(result["device_id"], "A1B2C3D4E5F6")
        self.assertEqual(result["nmea_tcp"]["canonical_port"], 10110)
        self.assertEqual(result["nmea_tcp"]["legacy_ports"], [2947])
        self.assertTrue(result["nmea_tcp"]["authentication_required"])
        self.assertTrue(result["ble_nus"]["pairing_required"])
        self.assertTrue(result["ble_nus"]["encrypted"])
        self.assertNotIn("device_code", result)
        self.assertNotIn("stream_token", result)

    def test_access_api_reports_optional_tcp_authentication(self):
        cfg.CONFIG["nmea_tcp_auth_required"] = False
        result = web.access_info()["nmea_tcp"]
        self.assertFalse(result["authentication_required"])
        self.assertIsNone(result["authentication"])

    def test_wifi_qr_payload_escaped_sonderzeichen(self):
        payload = web.wifi_qr_payload({"ap_ssid": "RTK;SETUP",
                                       "ap_pass": "ABC:12345678",
                                       "device_code": "LABEL-CODE"})
        self.assertEqual(payload, "WIFI:T:WPA;S:RTK\\;SETUP;P:ABC\\:12345678;;")

    def test_portal_qr_keeps_code_in_the_fragment(self):
        payload = web.portal_qr_payload({"hostname": "rtk-d4e5f6",
                                         "device_code": "gnss-a+b c"})
        self.assertEqual(
            payload,
            "http://rtk-d4e5f6.local/#code=gnss-a%2Bb%20c")
        self.assertNotIn("?code=", payload)

    def test_tcp_standard_and_legacy(self):
        cfg.CONFIG["nmea_tcp_port"] = 10110
        cfg.CONFIG["nmea_tcp_legacy_port"] = 2947
        cfg.CONFIG["nmea_tcp_legacy_enabled"] = True
        self.assertEqual(fanout.nmea_tcp_ports(), [10110, 2947])
        cfg.CONFIG["nmea_tcp_legacy_enabled"] = False
        self.assertEqual(fanout.nmea_tcp_ports(), [10110])

    def test_ble_name_uuid_and_scan_response(self):
        manager = ble.BLEManager("RTK-D4E5F6")
        self.assertEqual(manager.ble.configured["gap_name"], "RTK-D4E5F6")
        self.assertTrue(manager.ble.configured["bond"])
        self.assertTrue(manager.ble.configured["mitm"])
        self.assertTrue(manager.ble.configured["le_secure"])
        self.assertEqual(manager.ble.configured["io"], 0)
        _args, kwargs = manager.ble.advertisements[-1]
        self.assertIn(b"RTK-D4E5F6", bytes(kwargs["resp_data"]))
        self.assertNotIn(b"RTK-D4E5F6", bytes(kwargs["adv_data"]))
        self.assertIn(b"\x02\x01\x06", bytes(kwargs["adv_data"]))

    def test_ble_scan_name_contains_current_sta_ip_and_fits(self):
        old_mode, old_ip = state.app.stats["net_mode"], state.app.stats["sta_ip"]
        try:
            state.app.stats["net_mode"] = "STA"
            state.app.stats["sta_ip"] = "198.51.100.195"
            manager = ble.BLEManager("RTK-D4E5F6")
            self.assertTrue(manager._refresh_network_name())
            self.assertEqual(manager.name, "RTK-D4E5F6 198.51.100.195")
            _args, kwargs = manager.ble.advertisements[-1]
            response = bytes(kwargs["resp_data"])
            self.assertLessEqual(len(response), 31)
            self.assertIn(b"RTK-D4E5F6 198.51.100.195", response)
            self.assertEqual(manager.ble.configured["gap_name"], manager.name)
            self.assertFalse(manager._refresh_network_name())
        finally:
            state.app.stats["net_mode"], state.app.stats["sta_ip"] = old_mode, old_ip

    def test_ble_scan_name_uses_setup_ip_only_while_ap_is_active(self):
        old = (state.app.stats["net_mode"], state.app.stats["access_state"],
               state.app.stats["ap_ip"])
        try:
            manager = ble.BLEManager("RTK-D4E5F6")
            state.app.stats.update(net_mode="INIT", access_state="CONNECTING",
                                   ap_ip="192.168.4.1")
            self.assertEqual(manager._network_name(), "RTK-D4E5F6")
            state.app.stats.update(net_mode="AP_RECOVERY", access_state="RECOVERY")
            self.assertEqual(manager._network_name(), "RTK-D4E5F6 192.168.4.1")
        finally:
            (state.app.stats["net_mode"], state.app.stats["access_state"],
             state.app.stats["ap_ip"]) = old

    def test_ble_commands_are_standard(self):
        manager = ble.BLEManager("RTK-D4E5F6")
        conn = 7
        manager.connections.add(conn)
        calls = []
        manager.command_sink = lambda value: calls.append(value) or (True, None)
        manager.ble.values[manager.rx] = b"$PQTMVERNO*58"
        cfg.CONFIG["ble_commands_enabled"] = False
        manager.handle_write(manager.rx, conn)
        self.assertEqual(calls, [])
        manager._irq(28, (conn, 1, 1, 1, 16))
        self.assertIn(conn, manager.encrypted_connections)
        manager.ble.values[manager.rx] = b"$PQTMVERNO*58"
        cfg.CONFIG["ble_commands_enabled"] = True
        manager.handle_write(manager.rx, conn)
        self.assertEqual(calls, [b"$PQTMVERNO*58"])

    def test_ble_maintenance_window_survives_an_rtc_jump(self):
        manager = ble.BLEManager("RTK-D4E5F6"); conn = 7
        manager.connections.add(conn); manager.encrypted_connections.add(conn)
        calls = []
        manager.command_sink = lambda value: calls.append(value) or (True, None)
        previous = cfg.CONFIG.get("ble_commands_enabled")
        cfg.CONFIG["ble_commands_enabled"] = False
        self.addCleanup(cfg.CONFIG.__setitem__, "ble_commands_enabled", previous)
        uptime = [100]
        with mock.patch.object(ble.app, "uptime_seconds", side_effect=lambda: uptime[0]), \
                mock.patch.object(ble.time, "time", return_value=EPOCH_2000):
            self.assertEqual(manager.enable_command_maintenance(600), 600)
        with mock.patch.object(ble.app, "uptime_seconds", side_effect=lambda: uptime[0]), \
                mock.patch.object(ble.time, "time", return_value=EPOCH_2000 + JUMP_26Y_S):
            manager.handle_write(manager.rx, conn, b"$PQTMVERNO*58")
            uptime[0] = 699
            manager.handle_write(manager.rx, conn, b"$PQTMVERNO*58")
            uptime[0] = 700
            manager.handle_write(manager.rx, conn, b"$PQTMVERNO*58")
        self.assertEqual(calls, [b"$PQTMVERNO*58"] * 2)
        self.assertNotIn("ble_commands_until", state.app.stats)

    def test_ble_only_sends_nmea_to_encrypted_clients(self):
        manager = ble.BLEManager("RTK-D4E5F6")
        manager.connections.update((7, 8))
        manager.encrypted_connections.add(8)
        loop = asyncio.new_event_loop()
        try:
            loop.run_until_complete(manager.send(b"$GNGGA,1\r\n"))
        finally:
            loop.close()
        self.assertEqual(manager.ble.notified, [(8, b"$GNGGA,1\r\n")])

    def test_ble_starts_pairing_and_uses_devicepin(self):
        manager = ble.BLEManager("RTK-D4E5F6")
        manager._irq(1, (7, 0, b""))
        manager._handle_events()
        self.assertIn(7, manager.ble.pairings)
        manager._irq(31, (7, 3, 0))
        self.assertEqual(manager.ble.passkeys, [(7, 3, 123456)])

    def test_failed_ble_security_counts_an_auth_failure(self):
        manager = ble.BLEManager("RTK-D4E5F6")
        with mock.patch.dict(state.app.stats, {"ble_auth_failures": 0}), \
                mock.patch.object(ble, "log"):
            manager.events.extend([("security", (1, False, False, False, 0)),
                                   ("security", (2, True, False, False, 16))])
            manager._handle_events()
            self.assertEqual(state.app.stats["ble_auth_failures"], 2)
            manager.events.append(("security", (3, True, True, True, 16)))
            manager._handle_events()
            self.assertEqual(state.app.stats["ble_auth_failures"], 2)

    def test_ble_bond_secrets_are_persisted(self):
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory(prefix="esp-rtk-bonds-") as tmp:
            os.chdir(tmp)
            try:
                manager = ble.BLEManager("RTK-D4E5F6")
                self.assertTrue(manager._irq(30, (2, b"peer", b"secret")))
                manager._handle_events()
                restored = ble.BLEManager("RTK-D4E5F6")
                self.assertEqual(restored._irq(29, (2, 0, b"peer")), b"secret")
            finally:
                os.chdir(cwd)
