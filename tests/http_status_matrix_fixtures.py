# SPDX-License-Identifier: AGPL-3.0-only
"""Shared fixtures for http status matrix; no test discovery or device access."""

import support  # noqa: F401 - initializes host paths and MicroPython fakes
import ast
import unittest
from support import access, state
import web_routing
from http_request_fixtures import http_request

HOST = "rtk-d4e5f6.local"


ORIGIN = "http://" + HOST


FOREIGN = "http://evil.example"


SIGN_IN = {"error": "admin_session_required", "message": "Administrator sign-in required."}


PROBES = {"/generate_204", "/gen_204", "/hotspot-detect.html", "/library/test/success.html",
          "/ncsi.txt", "/connecttest.txt", "/redirect"}

REDIRECTS = {"/ui", "/ui-v2", "/setup", "/label", "/diagnostics"}
PUBLIC = {"/api/access", "/api/captive", "/qr.js", "/i18n.js", "/i18n-pl.json", "/app.css", "/app.js", "/changelog.txt",
          "/fonts/fira-sans-400.woff2", "/fonts/fira-sans-600.woff2",
          "/fonts/fira-code-600.woff2"} | PROBES | REDIRECTS
LOGIN_PAGES = {"/"}


TEXT_401 = {"/rtcm", "/errors"}                                    # 401 text/plain


SESSION_ROUTE = "/api/session"


JSON_ROUTES = set(web_routing.ROUTES) - PUBLIC - LOGIN_PAGES - TEXT_401 - {SESSION_ROUTE}


JSON_EXPECTED = {  # explicit, so a new route must be classified here (#20a, #24, WP2, #27, WP4)
    "/api/label", "/api/ui/live", "/api/events", "/api/diagnostics", "/api/field-diagnostics",
    "/api/field-diagnostics/export", "/api/wifi-scan", "/api/config-result",
    "/api/config/backup", "/status", "/health", "/api/log", "/api/parallel-benchmark",
    "/api/parallel-benchmark/export", "/api/config/restore", "/api/config/apply",
    "/api/ble-maintenance", "/api/stream-token/rotate", "/api/reboot", "/api/config",
    "/api/measurement-gate", "/api/field-setup", "/api/tcp-auth", "/gnss",
    "/api/gnss-command", "/api/tracking", "/api/tracking/import", "/api/tracking/export",
    "/api/tracking/line", "/api/tracking/map", "/api/tracking/raw", "/api/stakeout",
    "/api/stakeout/import", "/api/stakeout/settings", "/api/stakeout/live",
    "/api/stakeout/progress", "/api/stakeout/export", "/api/ntrip/sourcetable"}


def request(method, path, cookie=None, csrf=None, origin=ORIGIN, body=b"{}", length=None):
    """(status, head, body) of one request through the dispatcher.

    length overrides the declared Content-Length (for the body limit).
    """
    lines = ["%s %s HTTP/1.0" % (method, path), "Host: " + HOST,
             "Content-Type: application/json"]
    if origin:
        lines.append("Origin: " + origin)
    if cookie:
        lines.append("Cookie: " + cookie)
    if csrf:
        lines.append("X-CSRF-Token: " + csrf)
    if method in ("GET", "HEAD"):
        body = b""
    else:
        lines.append("Content-Length: %d" % (len(body) if length is None else length))
    return answer(("\r\n".join(lines) + "\r\n\r\n").encode() + body)


def answer(raw):
    """(status, head, body) of the dispatcher's answer to the raw request bytes."""
    head, _sep, payload = http_request(raw).partition(b"\r\n\r\n")
    return int(head.split(b" ", 2)[1]), head, payload


def header_value(head, name):
    """Value of header *name* in the answer head, or None."""
    prefix = name.lower().encode() + b":"
    for line in head.split(b"\r\n")[1:]:
        if line.lower().startswith(prefix):
            return line.split(b":", 1)[1].strip().decode()
    return None


def writes():
    """Every (path, method) pair that changes state, except the sign-in itself."""
    return sorted((path, method) for path, policy in web_routing.ROUTES.items()
                  for method in policy[0] if method in ("POST", "PUT", "DELETE")
                  and (path, method) != (SESSION_ROUTE, "POST"))


def literal_owners(tree, text):
    """Names of the innermost functions that contain the string literal *text*."""
    owners = set()

    def visit(node, owner):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            owner = node.name
        elif isinstance(node, ast.Constant) and node.value == text:
            owners.add(owner)
        for child in ast.iter_child_nodes(node):
            visit(child, owner)

    visit(tree, None)
    return owners


class _DeviceCase(unittest.TestCase):
    """A signed-out device with a known identity, reached on its STA address."""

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

    def login(self):
        session, error = access.login("ABCDEF123456", "ABCDEF123456", "203.0.113.9")
        self.assertIsNone(error)
        return "rtk_session=" + session["token"], session["csrf"], session["token"]


__all__ = [
    'FOREIGN',
    'HOST',
    'JSON_EXPECTED',
    'JSON_ROUTES',
    'LOGIN_PAGES',
    'ORIGIN',
    'PROBES',
    'PUBLIC',
    'SESSION_ROUTE',
    'SIGN_IN',
    'TEXT_401',
    '_DeviceCase',
    'answer',
    'header_value',
    'literal_owners',
    'request',
    'writes',
]
