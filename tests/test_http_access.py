# SPDX-License-Identifier: AGPL-3.0-only
"""access v11 contracts, grouped by the production responsibility."""
from http_request_fixtures import (
    http_request
)
import unittest
from unittest import mock
from support import (access, cfg, state,
                     web)

class TestHttpAccess(unittest.TestCase):
    def setUp(self):
        access.reset()
        self.old_identity = state.app.identity
        self.old_sta = state.app.stats.get("sta_ip")
        state.app.identity = {
            "device_id": "A1B2C3D4E5F6", "display_name": "RTK-D4E5F6",
            "ble_name": "RTK-D4E5F6", "hostname": "rtk-d4e5f6",
            "device_code": "ABCDEF123456",
        }
        state.app.stats["sta_ip"] = "203.0.113.20"

    def tearDown(self):
        access.reset()
        state.app.identity = self.old_identity
        state.app.stats["sta_ip"] = self.old_sta

    def test_access_contract_is_public(self):
        response = http_request(b"GET /api/access HTTP/1.0\r\n\r\n")
        self.assertIn(b"200 OK", response)
        self.assertIn(b'A1B2C3D4E5F6', response)
        self.assertNotIn(b'ABCDEF123456', response)

    def test_retired_pages_redirect_to_the_single_sign_in(self):
        root = http_request(b"GET / HTTP/1.0\r\n\r\n")
        self.assertIn(b"401 Unauthorized", root)
        self.assertIn(b'data-page="app-v2-login"', root)
        _session, headers = self._session_headers()
        for path in ("/ui", "/ui-v2", "/setup", "/diagnostics", "/label"):
            for auth in (b"", headers):
                response = http_request(("GET %s HTTP/1.0\r\n" % path).encode() + auth + b"\r\n")
                self.assertIn(b"302 Found", response)
                self.assertIn(b"Location: /\r\n", response)
                self.assertIn(b"Cache-Control: no-store", response)
                self.assertNotIn(b"<form", response)

    def test_sign_in_page_names_the_device_escaped(self):
        import ui
        self.assertIn("<h1>RTK-D4E5F6</h1>", ui.sign_in_page("RTK-D4E5F6"))
        self.assertIn(b"<h1>RTK-D4E5F6</h1>", http_request(b"GET / HTTP/1.0\r\n\r\n"))
        with mock.patch.object(ui, "APP_V2_LOGIN", "<h1>{display_name}</h1>"):
            self.assertIn("&lt;b&gt;&quot;x&quot;&amp;",
                          ui.sign_in_page('<b>"x"&'))
            state.app.identity = None
            response = http_request(b"GET / HTTP/1.0\r\n\r\n")
        self.assertIn(b"401 Unauthorized", response)
        self.assertTrue(response.endswith(b"<h1>RTK</h1>"))
        self.assertNotIn(b"{display_name}", response)

    def test_removed_interfaces_return_not_found_with_or_without_session(self):
        _session, headers = self._session_headers()
        for path in ("/v0", "/v0-base.css", "/v0-dashboard.css",
                     "/v0-dashboard.js", "/v0-i18n.js",
                     "/dashboard.js", "/dashboard.css", "/v1", "/pages.js", "/pages.css", "/base.css"):
            for auth in (b"", headers):
                response = http_request(("GET %s HTTP/1.0\r\n" % path).encode()
                                        + auth + b"\r\n")
                self.assertIn(b"404 Not Found", response)

    def test_portal_navigation_is_only_visible_after_login(self):
        locked = http_request(b"GET / HTTP/1.0\r\n\r\n")
        self.assertIn(b"401 Unauthorized", locked)
        self.assertNotIn(b'class="mobile-nav"', locked)
        _session, headers = self._session_headers()
        unlocked = http_request(b"GET / HTTP/1.0\r\n" + headers + b"\r\n")
        self.assertIn(b"200 OK", unlocked)
        self.assertIn(b'class="mobile-nav"', unlocked)

    def test_portal_tab_is_preserved_by_login(self):
        locked = http_request(
            b"GET /?return=%2F%23tracking HTTP/1.0\r\n\r\n")
        self.assertIn(b"401 Unauthorized", locked)
        self.assertIn(b'data-page="app-v2-login"', locked)
        self.assertEqual(web._safe_return_path("/#tracking"), "/#tracking")

    def test_form_login_returns_to_the_field_app(self):
        body = b"device_code=ABCDEF123456&next=%2Fdiagnostics"
        response = http_request(
            b"POST /api/session HTTP/1.0\r\nContent-Type: application/x-www-form-urlencoded\r\n"
            b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        self.assertIn(b"303 See Other", response)
        self.assertIn(b"Location: /\r\n", response)
        self.assertIn(b"Cache-Control: no-store", response)

    def test_login_redirect_rejects_external_and_unknown_targets(self):
        for target in ("https://evil.example", "//evil.example", "/api/label", "/setup", "/diagnostics"):
            self.assertEqual(web._safe_return_path(target), "/")

    def test_login_creates_cookie_and_opens_the_field_app(self):
        body = b'{"device_code":"ABCDEF123456"}'
        raw = (b"POST /api/session HTTP/1.0\r\nContent-Type: application/json\r\n"
               b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
        login_response = http_request(raw)
        self.assertIn(b"200 OK", login_response)
        cookie = login_response.split(b"Set-Cookie: ", 1)[1].split(b";", 1)[0]
        setup = http_request(b"GET / HTTP/1.0\r\nCookie: " + cookie +
                             b"\r\n\r\n")
        self.assertIn(b"200 OK", setup)
        self.assertIn(b'data-page="app-v2"', setup)

    def test_retired_save_returns_404_before_reading_the_body(self):
        _session, headers = self._session_headers(csrf=True)
        with mock.patch.object(web, "prepare_config_change") as change:
            response = http_request(
                b"POST /save HTTP/1.0\r\nContent-Length: 10000\r\n" + headers + b"\r\n")
        self.assertIn(b"404 Not Found", response)
        change.assert_not_called()

    def test_local_ap_address_requires_device_code(self):
        response = http_request(b"GET / HTTP/1.0\r\n\r\n",
                                peer="192.168.4.2", local="192.168.4.1")
        self.assertIn(b"401 Unauthorized", response)
        self.assertIn(b"Device code", response)

    def test_subnet_collision_does_not_grant_admin_rights(self):
        state.app.stats["sta_ip"] = "192.168.4.55"
        response = http_request(b"GET / HTTP/1.0\r\n\r\n",
                                peer="192.168.4.2", local="192.168.4.1",
                                sockname_supported=False)
        self.assertIn(b"401 Unauthorized", response)

    def test_foreign_browser_origin_cannot_modify_ap(self):
        self.assertFalse(web._admin_allowed(
            True, {"host": "192.168.4.1", "origin": "https://evil.example"},
            "POST", body=b"wifi_ssid=X"))
        self.assertFalse(web._admin_allowed(
            True, {"host": "192.168.4.1", "origin": "http://192.168.4.1"},
            "POST", body=b"wifi_ssid=X"))

    def test_ap_status_and_secrets_need_session(self):
        for path in ("/status", "/health", "/rtcm", "/errors", "/api/label",
                     "/api/config/backup", "/api/tracking"):
            response = http_request(
                ("GET %s HTTP/1.0\r\n\r\n" % path).encode(),
                peer="192.168.4.2", local="192.168.4.1")
            self.assertNotIn(b"200 OK", response, path)

    def test_ap_session_opens_protected_routes(self):
        _session, headers = self._session_headers()
        response = http_request(b"GET /status HTTP/1.0\r\n" + headers + b"\r\n",
                                peer="192.168.4.2", local="192.168.4.1")
        self.assertIn(b"200 OK", response)

    def test_fragmented_long_header_is_fully_read(self):
        padding = b"x" * 1400
        response = http_request(
            b"GET /api/access HTTP/1.0\r\nX-Padding: " + padding + b"\r\n\r\n")
        self.assertIn(b"200 OK", response)

    def test_too_big_a_header_will_be_rejected(self):
        response = http_request(
            b"GET /api/access HTTP/1.0\r\nX-Padding: " + b"x" * 5000 +
            b"\r\n\r\n")
        self.assertIn(b"431 Request Header Fields Too Large", response)

    def test_too_big_body_is_not_cut_off(self):
        response = http_request(
            b"PUT /api/config HTTP/1.0\r\nContent-Length: 5000\r\n\r\n")
        self.assertIn(b"413 Payload Too Large", response)

    def test_read_route_lehnt_mutierende_methode_ab(self):
        response = http_request(b"POST /status HTTP/1.0\r\nContent-Length: 0\r\n\r\n")
        self.assertIn(b"405 Method Not Allowed", response)

    def test_old_url_token_does_not_grant_access(self):
        response = http_request(b"GET /api/label?token=a%2Bb HTTP/1.0\r\n\r\n")
        self.assertIn(b"401 Unauthorized", response)

    def test_safety_headers_are_on_every_response(self):
        response = http_request(b"GET /api/access HTTP/1.0\r\n\r\n")
        self.assertIn(b"X-Content-Type-Options: nosniff", response)
        self.assertIn(b"Referrer-Policy: no-referrer", response)
        self.assertIn(b"X-Frame-Options: DENY", response)

    def test_status_reports_rejected_config_values(self):
        session, _error = access.login("ABCDEF123456", "ABCDEF123456", "203.0.113.9")
        cfg.CONFIG_WARNINGS[:] = [{"key": "antenna_height_m", "message": "bad"}]
        try:
            response = http_request(
                b"GET /status HTTP/1.0\r\nCookie: rtk_session=" +
                session["token"].encode() + b"\r\n\r\n")
        finally:
            del cfg.CONFIG_WARNINGS[:]
        self.assertIn(b"200 OK", response)
        self.assertIn(b'"config_warnings": [{', response)
        self.assertIn(b"antenna_height_m", response)

    def test_admin_session_is_allowed_to_read_protected_status(self):
        session, error = access.login("ABCDEF123456", "ABCDEF123456",
                                      "203.0.113.9")
        self.assertIsNone(error)
        response = http_request(
            b"GET /status HTTP/1.0\r\nCookie: rtk_session=" +
            session["token"].encode() + b"\r\n\r\n")
        self.assertIn(b"200 OK", response)
        self.assertIn(b'application/json', response)

    def _session_headers(self, csrf=False):
        session, error = access.login("ABCDEF123456", "ABCDEF123456",
                                      "203.0.113.9")
        self.assertIsNone(error)
        headers = b"Cookie: rtk_session=" + session["token"].encode() + b"\r\n"
        if csrf:
            headers += b"X-CSRF-Token: " + session["csrf"].encode() + b"\r\n"
        return session, headers

    def test_all_protected_reading_routes_accept_admin_session(self):
        _session, headers = self._session_headers()
        for path in ("/api/label", "/api/config", "/status",
                     "/health", "/rtcm", "/errors", "/gnss"):
            response = http_request(
                ("GET %s HTTP/1.0\r\n" % path).encode() + headers + b"\r\n")
            self.assertIn(b"200 OK", response, path)

    def test_protected_reading_routes_remain_closed_without_access(self):
        for path in ("/api/label", "/api/config", "/status",
                     "/health", "/rtcm", "/errors", "/gnss"):
            response = http_request(("GET %s HTTP/1.0\r\n\r\n" % path).encode())
            self.assertNotIn(b"200 OK", response, path)
        # The /rtcm rejection names the admin session, not a token that nothing accepts.
        rtcm = http_request(b"GET /rtcm?token=anything HTTP/1.0\r\n\r\n")
        self.assertIn(b"401 Unauthorized", rtcm)
        self.assertIn(b"Administrator sign-in required.", rtcm)
        self.assertNotIn(b"oken", rtcm.split(b"\r\n\r\n", 1)[1])

    def test_config_api_masks_all_wlan_passwords(self):
        old = cfg.CONFIG.get("wifi_networks")
        cfg.CONFIG["wifi_networks"] = [["Field", "streng-secret"], ["Offen", ""]]
        _session, headers = self._session_headers()
        try:
            response = http_request(b"GET /api/config HTTP/1.0\r\n" +
                                    headers + b"\r\n")
        finally:
            cfg.CONFIG["wifi_networks"] = old
        self.assertIn(b"200 OK", response)
        self.assertNotIn(b"streng-secret", response)
        self.assertIn(b'"ssid": "Field"', response)
        self.assertIn(b'"password_set": true', response)

    def test_mutant_api_accepts_session_csrf(self):
        _session, headers = self._session_headers(csrf=True)
        body = b"{"
        response = http_request(
            b"PUT /api/config HTTP/1.0\r\nHost: rtk-d4e5f6.local\r\n"
            b"Origin: http://rtk-d4e5f6.local\r\n" + headers +
            b"Content-Length: 1\r\n\r\n" + body)
        self.assertIn(b"400 Bad Request", response)
        self.assertNotIn(b"403 Forbidden", response)

    def test_captive_webview_origin_null_accepts_header_csrf_only(self):
        session, headers = self._session_headers()
        body = ('{"csrf_token":"%s"}' % session["csrf"]).encode()
        basis = (b"PUT /api/config HTTP/1.0\r\nHost: rtk-d4e5f6.local\r\n"
                 b"Origin: null\r\n" + headers)
        lengths = (b"Content-Length: %d\r\n\r\n" % len(body)) + body
        with mock.patch.dict(state.app.stats, {"access_state": "SETUP"}):
            denied = http_request(basis + lengths, local=cfg.CONFIG["ap_ip"])
            token = b"X-CSRF-Token: " + session["csrf"].encode() + b"\r\n"
            accepted = http_request(basis + token + b"Content-Length: 1\r\n\r\n{",
                                    local=cfg.CONFIG["ap_ip"])
        self.assertIn(b"403 Forbidden", denied)
        self.assertIn(b"400 Bad Request", accepted)

    def test_login_accepts_null_origin_but_rejects_foreign_origin(self):
        body = b"device_code=ABCDEF123456"
        basis = (b"POST /api/session HTTP/1.0\r\nHost: rtk-d4e5f6.local\r\n"
                 b"Content-Type: application/x-www-form-urlencoded\r\n" +
                 (b"Content-Length: %d\r\n" % len(body)))
        old_access = state.app.stats.get("access_state")
        state.app.stats["access_state"] = "SETUP"
        accepted = http_request(basis + b"Origin: null\r\n\r\n" + body,
                                local=cfg.CONFIG["ap_ip"])
        state.app.stats["access_state"] = old_access
        rejected = http_request(basis + b"Origin: https://evil.example\r\n\r\n" + body)
        self.assertIn(b"303 See Other", accepted)
        self.assertIn(b"403 Forbidden", rejected)

    def test_null_origin_is_rejected_outside_setup_ap(self):
        body = b"device_code=ABCDEF123456"
        raw = (b"POST /api/session HTTP/1.0\r\nHost: rtk-d4e5f6.local\r\n"
               b"Origin: null\r\n" +
               (b"Content-Length: %d\r\n\r\n" % len(body)) + body)
        self.assertIn(b"403 Forbidden", http_request(raw))

    def test_maintenance_actions_require_csrf_and_accept_it(self):
        _session, headers = self._session_headers(csrf=True)
        basis = (b"Host: rtk-d4e5f6.local\r\n"
                 b"Origin: http://rtk-d4e5f6.local\r\n")
        for path in ("/api/ble-maintenance", "/api/gnss-command"):
            ohne_csrf = http_request(
                ("POST %s HTTP/1.0\r\n" % path).encode() + basis +
                headers.split(b"X-CSRF-Token:", 1)[0] +
                b"Content-Length: 0\r\n\r\n")
            self.assertIn(b"403 Forbidden", ohne_csrf, path)

            mit_csrf = http_request(
                ("POST %s HTTP/1.0\r\n" % path).encode() + basis + headers +
                b"Content-Length: 0\r\n\r\n")
            self.assertIn(b"503 Service Unavailable", mit_csrf, path)

    def test_logout_requires_csrf_and_ends_session(self):
        session, headers = self._session_headers(csrf=True)
        basis = (b"Host: rtk-d4e5f6.local\r\n"
                 b"Origin: http://rtk-d4e5f6.local\r\n")
        ohne_csrf = http_request(
            b"DELETE /api/session HTTP/1.0\r\n" + basis +
            b"Cookie: rtk_session=" + session["token"].encode() + b"\r\n\r\n")
        self.assertIn(b"403 Forbidden", ohne_csrf)

        response = http_request(
            b"DELETE /api/session HTTP/1.0\r\n" + basis + headers + b"\r\n")
        self.assertIn(b"204 No Content", response)
        self.assertIn(b"Max-Age=0", response)
        danach = http_request(
            b"GET /api/session HTTP/1.0\r\nCookie: rtk_session=" +
            session["token"].encode() + b"\r\n\r\n")
        self.assertIn(b"401 Unauthorized", danach)

    def test_stream_token_rotation_is_admin_and_csrf_protected(self):
        _session, headers = self._session_headers(csrf=True)
        old_rotate = web.rotate_stream_token
        web.rotate_stream_token = lambda: "NEWSTREAMTOKEN"
        try:
            response = http_request(
                b"POST /api/stream-token/rotate HTTP/1.0\r\n"
                b"Host: rtk-d4e5f6.local\r\n"
                b"Origin: http://rtk-d4e5f6.local\r\n" + headers + b"\r\n")
        finally:
            web.rotate_stream_token = old_rotate
        self.assertIn(b"200 OK", response)
        self.assertIn(b"NEWSTREAMTOKEN", response)

    def _rotate_with_disconnect_spy(self, new_token):
        """Rotate via HTTP; returns the response and the token seen by each disconnect."""
        _session, headers = self._session_headers(csrf=True)
        seen = []

        async def disconnect():
            seen.append(state.app.identity.get("stream_token"))
            return 2

        with mock.patch.object(web, "rotate_stream_token", lambda: new_token), \
                mock.patch.object(web, "disconnect_all_clients", disconnect):
            response = http_request(
                b"POST /api/stream-token/rotate HTTP/1.0\r\n"
                b"Host: rtk-d4e5f6.local\r\n"
                b"Origin: http://rtk-d4e5f6.local\r\n" + headers + b"\r\n")
        return response, seen

    def test_stream_token_rotation_disconnects_tcp_clients(self):
        response, seen = self._rotate_with_disconnect_spy("NEWSTREAMTOKEN")
        self.assertIn(b"200 OK", response)
        self.assertIn(b"NEWSTREAMTOKEN", response)
        self.assertEqual(seen, ["NEWSTREAMTOKEN"])      # token set before disconnecting

    def test_failed_rotation_keeps_tcp_clients(self):
        response, seen = self._rotate_with_disconnect_spy(None)
        self.assertIn(b"500 Internal Server Error", response)
        self.assertEqual(seen, [])

    def test_reboot_is_admin_and_csrf_protected(self):
        denied = http_request(
            b"POST /api/reboot HTTP/1.0\r\nContent-Length: 0\r\n\r\n")
        self.assertIn(b"401 Unauthorized", denied)
        _session, headers = self._session_headers(csrf=True)
        response = http_request(
            b"POST /api/reboot HTTP/1.0\r\nHost: rtk-d4e5f6.local\r\n"
            b"Origin: http://rtk-d4e5f6.local\r\n" + headers + b"\r\n")
        self.assertIn(b"202 Accepted", response)
        self.assertIn(b'"restarting": true', response)

    def test_known_routes_deliver_405_if_the_method_is_wrong(self):
        for raw in (
                b"POST /api/label HTTP/1.0\r\nContent-Length: 0\r\n\r\n",
                b"POST /api/captive HTTP/1.0\r\nContent-Length: 0\r\n\r\n",
                b"POST /setup HTTP/1.0\r\n\r\n"):
            self.assertIn(b"405 Method Not Allowed", http_request(raw))

    def test_main_page_is_not_cached_with_old_javascript(self):
        response = http_request(b"GET / HTTP/1.0\r\n\r\n")
        self.assertIn(b"Cache-Control: no-store", response)
