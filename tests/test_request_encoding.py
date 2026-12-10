# SPDX-License-Identifier: AGPL-3.0-only
"""#143: invalid UTF-8 in received data on the device runtime.

MicroPython 1.28 ignores the errors argument of bytes.decode(); rc16 relied
on CPython's "ignore"/"replace" at the four sites of the review (codex-141
findings 1, 2, 4, 5). On the device:
1. a header field that is not UTF-8 raised in web._headers before the
   authentication: 500 and an ERROR line on flash, unauthenticated;
2. a percent-encoded parameter that is not UTF-8 raised in url_decode:
   GET /setup?return=%FF answered 500, unauthenticated;
3. a WLAN scan name that is not UTF-8 escaped _connect_sta_attempt;
4. a non-JSON GNSS command body with b"\\xff" answered 500.
Now (R-77) a header field or any percent-encoded key or value that is not
UTF-8 is a malformed request: 400 "Invalid HTTP request.", counted in
http_rejected_requests and logged throttled at INFO (console and RTC memory),
never 500, never a line in the error file on flash; the raw export answers it
the same way. A scan name that is not UTF-8 matches no profile. A GNSS body
is decoded strictly and refused as prohibited characters; a JSON sentence
that is not text is the empty command. A receiver line whose type or checksum
field cuts a UTF-8 sequence is skipped or counted, never an exception in
run(). A sign-in with JSON that is no object is one without fields.

The native classes run the same bytes through the real firmware modules in
the MicroPython 1.28 unix port (native_http_driver.py), every write of every
firmware module traced; the host classes run them on CPython. The rc16
classes prove that valid input gives what rc16 gave (rc16_decode_reference),
on CPython and natively for the parsers, the GNSS command and the CRC record.
"""
import support  # noqa: F401 - initializes host paths and MicroPython fakes
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import types
import unittest
from unittest import mock

import access
import cfg_logging
import gnss
import net
import web_routing
from http_status_matrix_fixtures import HOST, ORIGIN, _DeviceCase
from http_request_fixtures import FakeReader, FakeHttpWriter
from maintenance_fixtures import MICROPYTHON
from powercut import Injector
from rc16_decode_reference import (GNSS_CRC_RECORD, NET_FUNCTIONS, WEB, WEB_NAMES, rc16_gnss,
                                   rc16_http, rc16_network, rc16_web)
from gnss_line_fixtures import CLOCK_MS, ChunkUART, Queue, _chunks, _corpus, _line
from support import cfg, state, web

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER = os.path.join(REPO, "tests", "native_http_driver.py")
EXTMOD = os.path.normpath(os.path.join(os.path.dirname(MICROPYTHON), "..", "..", "..", "extmod"))
BAD_REQUEST = "HTTP/1.0 400 Bad Request"
INVALID = "Invalid HTTP request."
FORM = "application/x-www-form-urlencoded"


def raw_request(method, target, headers=(), body=b"", cookie=False, csrf=False, origin=True):
    """Request bytes; {cookie} and {csrf} are filled in with a live session."""
    lines = [("%s %s HTTP/1.1" % (method, target)).encode(), b"Host: " + HOST.encode()]
    if origin: lines.append(b"Origin: " + ORIGIN.encode())
    if cookie: lines.append(b"Cookie: {cookie}")
    if csrf: lines.append(b"X-CSRF-Token: {csrf}")
    lines += [line if isinstance(line, bytes) else line.encode() for line in headers]
    if method not in ("GET", "HEAD"):
        lines.append(b"Content-Length: %d" % len(body))
    return b"\r\n".join(lines) + b"\r\n\r\n" + body


def fill(raw, cookie, csrf):
    """The session's cookie and CSRF token in place of {cookie} and {csrf}, the
    current staging revision with %FF after its second character in place of
    {revision-ff}; the Content-Length follows the body (native_http_driver.fill
    does the same)."""
    raw = raw.replace(b"{cookie}", cookie.encode()).replace(b"{csrf}", csrf.encode())
    revision = web.staging_revision().encode()
    raw = raw.replace(b"{revision-ff}", revision[:2] + b"%FF" + revision[2:])
    head, _sep, body = raw.partition(b"\r\n\r\n")
    lines = [b"Content-Length: %d" % len(body) if line.startswith(b"Content-Length: ") else line
             for line in head.split(b"\r\n")]
    return b"\r\n".join(lines) + b"\r\n\r\n" + body


def form(target, body, cookie=True):
    return raw_request("POST", target, ["Content-Type: " + FORM], body, cookie=cookie)


# name -> (raw request, flags, expected status line, expected body or None,
#          rejection reason or None). Bytes of the review: f1, f2, f4.
SCENARIOS = {
    "f1_header_value": (b"GET / HTTP/1.1\r\nX: \xff\r\n\r\n", {}, BAD_REQUEST, INVALID,
                        "header_encoding_invalid"),
    "f1_header_name": (raw_request("GET", "/", [b"X-\xc3: 1"]), {}, BAD_REQUEST, INVALID,
                       "header_encoding_invalid"),
    "f1_signed_in": (raw_request("GET", "/api/config", [b"X-Note: caf\xe9"], cookie=True),
                     {"session": True}, BAD_REQUEST, INVALID, "header_encoding_invalid"),
    # A line without ":" is no header field; rc16 skipped it and still does.
    # A rejection that is not about the encoding keeps rc16's WARN on flash (and
    # shows that the write traces see a write).
    "control_request_line": (b"get / HTTP/1.1\r\nHost: x\r\n\r\n", {}, BAD_REQUEST, INVALID,
                             "request_line_invalid"),
    "colon_less_line": (b"GET /api/captive HTTP/1.1\r\n\xff\xfe\r\n\r\n", {}, "HTTP/1.0 200 OK",
                        None, None),
    "f2_return": (form("/api/session", b"next=%FF", cookie=False), {}, BAD_REQUEST, INVALID,
                  "parameter_encoding_invalid"),
    "f2_session_code": (form("/api/session", b"device_code=%FF", cookie=False), {},
                        BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    "f2_session_next": (form("/api/session", b"device_code=ABCDEF123456&next=%2F%C3", False),
                        {}, BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    "f2_csrf_form": (form("/api/session", b"csrf_token=%FF"), {"session": True}, BAD_REQUEST, INVALID,
                     "parameter_encoding_invalid"),
    "f2_save_password": (form("/api/session", b"csrf_token={csrf}&ntrip_pass=pw%E2%82"),
                         {"session": True}, BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    "f2_save_key": (form("/api/session", b"csrf_token={csrf}&ntrip_pa%FFss=pw"),
                    {"session": True}, BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    "f2_label_token": (raw_request("GET", "/api/diagnostics?download=%FF", cookie=True), {"session": True},
                       BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    # The authentication comes first, as before: signed out, the token is never parsed.
    "f2_label_token_signed_out": (raw_request("GET", "/api/diagnostics?download=%FF"), {},
                                  "HTTP/1.0 401 Unauthorized", None, None),
    # Every parameter is strict (R-77): no byte is dropped from a key or a value.
    "f2_level": (raw_request("GET", "/api/log?limit=1&level=%FFWARN", cookie=True),
                 {"session": True}, BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    "p_mount": (form("/api/session", b"csrf_token={csrf}&ntrip_mount=M%FF1"), {"session": True},
                BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    "p_apply_id": (raw_request("POST", "/api/config/restore?apply_id=1234%FFabcd",
                               ["Content-Type: application/json"], b"{}", cookie=True,
                               csrf=True), {"session": True}, BAD_REQUEST, INVALID,
                   "parameter_encoding_invalid"),
    "p_staging_revision": (raw_request("PUT", "/api/config?staging_revision={revision-ff}",
                                       ["Content-Type: application/json"], b"{}", cookie=True,
                                       csrf=True), {"session": True}, BAD_REQUEST, INVALID,
                           "parameter_encoding_invalid"),
    "p_return_key": (form("/api/session", b"ne%FFxt=%2F", cookie=False), {}, BAD_REQUEST,
                     INVALID, "parameter_encoding_invalid"),
    "p_project_id": (raw_request("GET", "/api/stakeout/progress?project_id=p%FF1", cookie=True),
                     {"session": True}, BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    "p_line_id": (raw_request("GET", "/api/tracking/line?line_id=l%FF1", cookie=True),
                  {"session": True}, BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    "p_archive_id": (raw_request("GET", "/api/tracking/export?format=archive&archive_id=a%FF1",
                                 cookie=True), {"session": True}, BAD_REQUEST, INVALID,
                     "parameter_encoding_invalid"),
    # POST /api/session, signed out, with JSON that is not an object: the answer
    # (and the failed attempt) of an object without fields; rc16: 500 and ERROR.
    **dict(("s_" + name, (raw_request("POST", "/api/session", ["Content-Type: application/json"],
                                      body), {}, "HTTP/1.0 401 Unauthorized",
                          "Invalid device code.", None))
           for name, body in (("object", b"{}"), ("null", b"null"), ("list", b"[]"),
                              ("number", b"12"), ("string", b'"ABCDEF123456"'),
                              ("surrogate_list", b'["\xed\xa0\x80"]'),
                              ("code_list", b'[{"device_code": "ABCDEF123456"}]'))),
    # The raw export while it is eligible (rc16: 500 raw_export_failed).
    "p_raw_export": (raw_request("GET", "/api/tracking/raw?archives=1%FF", cookie=True),
                     {"session": True, "raw": True}, BAD_REQUEST, INVALID,
                     "parameter_encoding_invalid"),
    "p_form_value": (form("/api/session", b"csrf_token={csrf}&wifi_ssid=Lab%C3"), {"session": True},
                     BAD_REQUEST, INVALID, "parameter_encoding_invalid"),
    "f4_gnss_body": (raw_request("POST", "/api/gnss-command", ["Content-Type: text/plain"],
                                 b"\xff", cookie=True, csrf=True),
                     {"session": True, "gnss": True}, BAD_REQUEST,
                     "Command contains prohibited characters.", None),
    "f4_gnss_command": (raw_request("POST", "/api/gnss-command", ["Content-Type: text/plain"],
                                    b"$PQTMVERNO*58\xc3", cookie=True, csrf=True),
                        {"session": True, "gnss": True}, BAD_REQUEST,
                        "Command contains prohibited characters.", None),
    # A JSON sentence that is not text is the empty command (rc16: 500 in check_command).
    "f4_json_number": (raw_request("POST", "/api/gnss-command", ["Content-Type: application/json"],
                                   b'{"sentence": 1}', cookie=True, csrf=True),
                       {"session": True, "gnss": True}, BAD_REQUEST, "Empty command.", None),
    "f4_json_list": (raw_request("POST", "/api/gnss-command", ["Content-Type: application/json"],
                                 b'{"sentence": ["$PQTMVERNO*58"]}', cookie=True, csrf=True),
                     {"session": True, "gnss": True}, BAD_REQUEST, "Empty command.", None),
    "f4_json_true": (raw_request("POST", "/api/gnss-command", ["Content-Type: application/json"],
                                 b'{"sentence": true}', cookie=True, csrf=True),
                     {"session": True, "gnss": True}, BAD_REQUEST, "Empty command.", None),
}

# Configured profiles and a scan with a name that is not UTF-8; CPython's
# "ignore" would turn it into the first profile's name.
WLAN = {"configured": [["Alpha", "pw-a"], ["Bravo", "pw-b"], ["Charlie", "pw-c"]],
        "scan": [b"Delta".hex(), b"Al\xffpha".hex(), b"Bravo".hex()], "joins": "Bravo"}
WLAN_EXPECTED = {"result": True, "error": None, "attempts": ["Bravo"],
                 "missing": ["network-1", "network-3"]}


class ClosingWriter(FakeHttpWriter):
    def __init__(self):
        super().__init__()
        self.closes, self.waits = 0, 0

    def close(self): self.closes += 1

    async def wait_closed(self): self.waits += 1


class _HttpCase(_DeviceCase):
    """The dispatcher with the real logger writing into a scratch folder."""

    def setUp(self):
        super().setUp()
        self.folder = tempfile.mkdtemp(prefix="esp-rtk-143-")
        self.addCleanup(shutil.rmtree, self.folder, True)
        logger = cfg._logger
        for patch in (mock.patch.object(logger, "error_file",
                                        os.path.join(self.folder, "errors.log")),
                      mock.patch.dict(state.app.stats), mock.patch.object(state.app, "errors", []),
                      mock.patch.object(web, "do_soft_reboot_deferred"),
                      mock.patch.object(cfg, "_atomic_dump", return_value=False),
                      # No verification or rollback of an earlier change is open.
                      mock.patch.object(web, "_config_refusal", return_value=None)):
            patch.start(); self.addCleanup(patch.stop)
        cfg.errorlog_reset_state()
        web._REQUEST_REJECT_LOG.reset()
        self.addCleanup(web._REQUEST_REJECT_LOG.reset)

    def fill(self, raw):
        cookie, csrf, _token = self.login()
        return fill(raw, cookie, csrf)

    @staticmethod
    def log_text():
        try:
            with open(cfg._logger.error_file) as source: return source.read()
        except OSError:
            return ""

    def send(self, raw, gnss_handler=False, raw_eligible=False):
        """The answer and every flash append of one request (the logger's included)."""
        cfg.errorlog_reset_state()
        web._REQUEST_REJECT_LOG.reset()
        before = self.log_text()
        writer = ClosingWriter()
        trace = Injector(self.folder, log=[], extra_modules=(cfg_logging,))
        console = []
        logger_append = cfg._logger.append

        def append(line):
            console.append(line)
            return logger_append(line)
        handler = types.SimpleNamespace(tx=gnss.UartTx(None))
        stats = dict((key, state.app.stats.get(key, 0)) for key in
                     ("http_errors", "http_rejected_requests"))
        with trace, mock.patch.dict(web._instances, {"gnss": handler} if gnss_handler else {}), \
                mock.patch.object(cfg._logger, "append", append), \
                mock.patch.object(web.tracker, "raw_export_refusal",
                                  return_value=None if raw_eligible else "survey_loading"):
            loop = asyncio.new_event_loop()
            try: loop.run_until_complete(web.handle_http_client(FakeReader(raw), writer))
            finally: loop.close()
        head, _sep, body = bytes(writer.data).partition(b"\r\n\r\n")
        head_lines = head.split(b"\r\n")
        text = self.log_text()[len(before):]
        return {"status": head_lines[0].decode(), "body": body.decode("utf-8", "replace"),
                "raw_body": body, "head": [line for line in head_lines
                                           if not line.startswith(b"Set-Cookie: ")],
                "closed": [writer.closes, writer.waits], "log": text, "console": console,
                # Every file the request opened for writing, as the native driver lists
                # them; the logger's writes go to its own file only.
                "appends": [[os.path.basename(entry[1]), "a" if entry[0] == "open_a" else "w"]
                            for entry in trace.log if entry[0] in ("open_a", "open_w")],
                "elsewhere": [entry for entry in trace.log
                              if entry[1] != cfg._logger.error_file],
                "stats": dict((key, state.app.stats.get(key, 0) - value)
                              for key, value in stats.items())}


# Rejections for the encoding (#143) are logged at INFO: console and RTC memory,
# never the error file on flash (R-77); every other rejection keeps rc16's WARN.
ENCODING_REASONS = ("header_encoding_invalid", "parameter_encoding_invalid")


def assert_scenario(case, name, reply):
    """The status line, the clean close and the flash effects of SCENARIOS[name]."""
    _raw, _flags, status, body, reason = SCENARIOS[name]
    case.assertEqual(reply["status"], status, (name, reply["body"][:200]))
    if body is not None:
        case.assertEqual(reply["body"], body, name)
    case.assertEqual(reply["closed"], [1, 1], name)
    case.assertNotIn(" ERROR ", reply["log"], name)
    case.assertEqual(reply["stats"]["http_errors"], 0, name)
    # No write outside the logger's own file; the field is required.
    case.assertEqual(reply["elsewhere"], [], name)
    rejected = [line for line in reply["console"] if "Request rejected" in line]
    if reason in ENCODING_REASONS:
        # The answer, the counter and one throttled INFO line; nothing opened for writing.
        case.assertEqual(reply["stats"]["http_rejected_requests"], 1, name)
        case.assertEqual(reply["appends"], [], name)
        case.assertEqual(reply["log"], "", name)
        case.assertEqual(len(rejected), 1, (name, reply["console"]))
        case.assertTrue(rejected[0].endswith("INFO  HTTP  Request rejected: %s." % reason),
                        rejected[0])
    elif reason:
        case.assertEqual(reply["stats"]["http_rejected_requests"], 1, name)
        case.assertEqual(reply["appends"], [["errors.log", "a"]], name)
        lines = reply["log"].splitlines()
        case.assertEqual(len(lines), 1, (name, lines))
        case.assertTrue(lines[0].endswith("WARN  HTTP  Request rejected: %s." % reason),
                        lines[0])
    else:
        case.assertEqual(reply["stats"]["http_rejected_requests"], 0, name)
        case.assertEqual(reply["appends"], [], name)
        case.assertEqual(rejected, [], name)


class HostHttpTests(_HttpCase):
    def run_scenario(self, name):
        raw, flags = SCENARIOS[name][:2]
        reply = self.send(self.fill(raw) if flags.get("session") else raw, flags.get("gnss"),
                          flags.get("raw"))
        assert_scenario(self, name, reply)
        return reply

    def test_finding_1_a_header_field_that_is_not_utf8_is_a_bad_request(self):
        for name in ("f1_header_value", "f1_header_name", "f1_signed_in", "colon_less_line",
                     "control_request_line"):
            with self.subTest(name):
                self.run_scenario(name)

    def test_finding_2_security_parameters_that_are_not_utf8_are_bad_requests(self):
        for name in ("f2_return", "f2_session_code", "f2_session_next", "f2_csrf_form",
                     "f2_save_password", "f2_save_key", "f2_label_token",
                     "f2_label_token_signed_out"):
            with self.subTest(name):
                self.run_scenario(name)

    def test_every_parameter_that_is_not_utf8_is_a_bad_request(self):
        for name in sorted(SCENARIOS):
            if name.startswith("p_") or name == "f2_level":
                with self.subTest(name):
                    self.run_scenario(name)

    def test_a_header_name_is_decoded_once_as_on_the_device(self):
        # One strict decode per name: a UTF-8 name keeps its letters on both
        # runtimes, as rc16's "ascii" decode did on the device.
        self.assertEqual(web._headers([b"GET / HTTP/1.1", b"X-Gr\xc3\xbc\xc3\x9fe: caf\xc3\xa9 ",
                                       b"Host: rtk-d4e5f6.local"]),
                         {"x-gr\u00fc\u00dfe": "caf\u00e9", "host": "rtk-d4e5f6.local"})

    def test_a_sign_in_with_json_that_is_no_object_is_one_without_fields(self):
        names = sorted(name for name in SCENARIOS if name.startswith("s_"))
        self.assertEqual(len(names), 7)
        outcomes = {}
        for name in names:
            with self.subTest(name):
                access.reset()
                reply = self.run_scenario(name)
                outcomes[name] = (reply["head"], reply["raw_body"],
                                  dict((peer, len(stamps)) for peer, stamps in
                                       access._failures.items()), access._auth_failures)
        # Exactly the answer and the failed-attempt accounting of {}.
        for name in names:
            self.assertEqual(outcomes[name], outcomes["s_object"], name)
        self.assertEqual(outcomes["s_object"][3], 1)

    def test_a_rejected_sign_in_creates_no_session_and_counts_no_failure(self):
        with mock.patch.object(web, "login", wraps=web.login) as login:
            self.run_scenario("f2_session_next")
        login.assert_not_called()

    def test_finding_4_a_gnss_body_that_is_not_utf8_is_a_bad_request(self):
        for name in ("f4_gnss_body", "f4_gnss_command"):
            with self.subTest(name):
                self.run_scenario(name)

    def test_a_gnss_body_is_decoded_strictly_without_the_lossy_decoder(self):
        import fsutil
        with mock.patch.object(fsutil, "decode_lossy", side_effect=AssertionError), \
                mock.patch.object(web, "decode_lossy", side_effect=AssertionError, create=True):
            for name in ("f4_gnss_body", "f4_gnss_command"):
                with self.subTest(name):
                    self.run_scenario(name)

    def test_a_json_sentence_that_is_not_text_is_the_empty_command(self):
        for name in ("f4_json_number", "f4_json_list", "f4_json_true"):
            with self.subTest(name):
                self.run_scenario(name)

    def test_parameters_are_strict(self):
        for text in ("a%FFb", "%C3", "x%E2%82", "%ED%A0%80", "ok%F8%88%80%80%80"):
            for pair in ("k=" + text, text + "=v", "a=1&k=" + text, text + "=v&a=1",
                         "%s=%s" % (text, text)):
                with self.subTest(pair):
                    with self.assertRaises(web.RequestEncodingError) as raised:
                        web.parse_query(pair)
                    self.assertEqual(raised.exception.args, ("parameter_encoding_invalid",))
            with self.assertRaises(web.RequestEncodingError):
                web.url_decode(text)
        self.assertEqual(web.url_decode("a%C3%A9+b"), "a\u00e9 b")
        self.assertFalse(hasattr(web, "SECURITY_FIELDS"))
        self.assertFalse(hasattr(web, "_url_text"))

    def test_each_key_and_value_is_decoded_once(self):
        with mock.patch.object(web, "url_decode", wraps=web.url_decode) as decode:
            self.assertEqual(web.parse_post_data(b"return=%2Fx&level=WARN&csrf_token=c%C3%A9"),
                             {"return": "/x", "level": "WARN", "csrf_token": "c\u00e9"})
        # As on rc16, Python evaluates the value before the key.
        self.assertEqual([call.args[0] for call in decode.call_args_list],
                         ["%2Fx", "return", "WARN", "level", "c%C3%A9", "csrf_token"])

    def test_a_body_that_is_not_utf8_gives_no_fields_as_on_rc16(self):
        # The raw-body guard is rc16's: on the device the strict decode raises
        # inside its try and the form has no fields; CPython's "ignore" keeps the rest.
        with mock.patch.object(web, "url_decode", side_effect=AssertionError):
            self.assertEqual(web.parse_post_data(b""), {})
        self.assertEqual(web.parse_post_data(b"a=1&b=\xff"),
                         rc16_web("parse_post_data")(b"a=1&b=\xff"))


class HostWlanTests(unittest.TestCase):
    def attempt(self):
        manager = net.NetworkManager.__new__(net.NetworkManager)
        manager.wlan_sta = mock.Mock(**{"active.return_value": True,
                                        "isconnected.return_value": False})
        manager._sta_attempts = 0
        scan = [(bytes.fromhex(name), b"\0" * 6, 1, -50, 3, False) for name in WLAN["scan"]]
        manager._scan = mock.AsyncMock(return_value=scan)
        attempts = []

        async def single(ssid, password, seconds):
            attempts.append(ssid)
            return ssid == WLAN["joins"]
        manager._single_attempt = single
        configured = [tuple(item) for item in WLAN["configured"]]
        with mock.patch.object(net, "configured_networks", return_value=configured), \
                mock.patch.object(net.app, "recording_active", return_value=False), \
                mock.patch.object(net, "log"):
            result = asyncio.run(manager._connect_sta_attempt())
        return {"result": result, "error": None, "attempts": attempts,
                "missing": manager._connect_scan_missing}

    def test_finding_3_a_scan_name_that_is_not_utf8_matches_no_profile(self):
        self.assertEqual(self.attempt(), WLAN_EXPECTED)

    def test_order_networks_skips_a_name_that_is_not_utf8(self):
        configured = [("Alpha", "pw-a"), ("Bravo", "pw-b")]
        self.assertEqual(net.order_networks(configured, [(b"Al\xffpha",), (b"Bravo",)]),
                         [("Bravo", "pw-b")])


# A receiver line that is UTF-8 but whose bytes 3 to 5 cut a sequence: rc16's
# raw_type decode raised on the device (run()'s except: an ERROR line, 1 s pause).
CUT_LINES = [_line(b"GNGG\xc3\xa4,1"), _line(b"GPGS\xe2\x82\xac,2"), _line(b"PQ\xf0\x9f\x98\x80,3")]
GNSS_STREAM = (_line("GNVTG,1.00,T,,M,0.02,N,0.04,K,R") + b"".join(CUT_LINES) +
               _line("GNVTG,2.00,T,,M,0.02,N,0.04,K,R") + _line("PQTMVERNO,LC29H,1,OK"))


# The review's line (finding 4): bytes 1 to 8 of its checksum field cut the "é".
CRC_CUT_LINE = b"$GNGGA,1*1234567\xc3\xa9\r\n"
CRC_STREAM = CRC_CUT_LINE + _line("GNVTG,3.00,T,,M,0.02,N,0.04,K,R")
# Lines whose checksum field is ASCII: the record is rc16's.
CRC_LINES = [
    _line("GNVTG,1.00,T,,M,0.02,N,0.04,K,R")[:-5] + b"00",            # wrong checksum
    b"$GNGGA,1*123456789ABC", b"$GNGGA,1*", b"$GNGGA,1", b"GNGGA,1*7F",   # long, empty, none, no $
    b"$GNGGA,1**12", b"  $GNRMC,2*0Z \t", b"$GNGSA,\xc3\xa4,1*55",      # two stars, spaces, UTF-8 body
    b"$GNGGA,\xff,1*00" + b"x" * 300]                                   # 0xFF body, long line


async def scan_gnss(chunks):
    """GNSSHandler.run on the host until the chunks are consumed (as test_gnss_line_scanner)."""
    stop = asyncio.Event()
    uart = ChunkUART(chunks)
    queue, replies, errors = Queue(), [], []

    async def turn(ms):
        if ms and not uart.chunks:
            stop.set()
        await asyncio.sleep(0)

    async def no_pause(seconds):
        await asyncio.sleep(0)
    base = {"crc_errors": 0, "queue_overflows": 0, "gga_parsed": 0}
    with mock.patch.dict(gnss.app.stats, base, clear=True), \
            mock.patch.object(gnss, "shutdown_event", stop), \
            mock.patch.object(gnss, "replies", replies), \
            mock.patch.object(gnss, "log", side_effect=lambda *a, **k: errors.append(a[:3])), \
            mock.patch.object(gnss.time, "ticks_ms", return_value=CLOCK_MS), \
            mock.patch.object(gnss.asyncio, "sleep_ms", turn), \
            mock.patch.object(gnss.asyncio, "sleep", no_pause), \
            mock.patch.object(gnss.app, "update_fix"), mock.patch.object(gnss.app, "attach_gst"), \
            mock.patch.object(gnss.app, "log_error"), \
            mock.patch.object(gnss.field_recorder, "observe_nmea"):
        handler = gnss.GNSSHandler(queue)
        handler.uart = uart
        with mock.patch.object(handler, "_sync_rmc_clock"):
            await asyncio.wait_for(handler.run(), 5)
        stats = dict(gnss.app.stats)
    record = stats.get("nmea_last_crc_error", {})
    return {"queue": queue.items, "replies": replies, "crc_errors": stats["crc_errors"],
            "errors": [entry for entry in errors if entry[0] == "ERROR"],
            "last_crc": record.get("raw_hex"), "checksum_provided": record.get("checksum_provided")}


def crc_record(method, raw):
    """The record method makes of raw, at a fixed clock."""
    handler = gnss.GNSSHandler(Queue())
    handler.uart = ChunkUART([])
    handler._uart_read_at = None
    with mock.patch.dict(gnss.app.stats, {"crc_errors": 0}, clear=True), \
            mock.patch.object(gnss.time, "ticks_ms", return_value=CLOCK_MS), \
            mock.patch.object(gnss.time, "time", return_value=1700000000):
        method(handler, raw, "GGA", any(byte > 127 for byte in raw), 7)
        return dict(gnss.app.stats["nmea_last_crc_error"])


class GnssLineTests(unittest.TestCase):
    def test_a_cut_sequence_in_the_type_field_is_no_error(self):
        result = asyncio.run(scan_gnss([GNSS_STREAM]))
        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["queue"]), 2)
        self.assertEqual(result["replies"], ["$PQTMVERNO,LC29H,1,OK*" + _line(
            "PQTMVERNO,LC29H,1,OK")[-4:-2].decode()])

    def test_a_cut_checksum_field_is_a_crc_error(self):
        result = asyncio.run(scan_gnss([CRC_STREAM]))
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["crc_errors"], 1)
        self.assertEqual(result["checksum_provided"], "1234567")
        self.assertEqual(result["queue"], [_line("GNVTG,3.00,T,,M,0.02,N,0.04,K,R")])

    def test_the_crc_record_is_rc16s_for_an_ascii_checksum_field(self):
        with rc16_gnss():
            reference = gnss.GNSSHandler._record_crc_error
        self.assertIsNot(reference, gnss.GNSSHandler._record_crc_error)
        for raw in CRC_LINES:
            with self.subTest(raw):
                self.assertEqual(crc_record(gnss.GNSSHandler._record_crc_error, raw),
                                 crc_record(reference, raw))

    def test_the_scanner_answers_as_rc16(self):
        stream = _corpus() + b"\r\n" + GNSS_STREAM
        for chunks in (_chunks(stream), [stream]):
            now = asyncio.run(scan_gnss(chunks))
            with rc16_gnss():
                then = asyncio.run(scan_gnss(chunks))
            self.assertEqual(now, then)
            self.assertGreater(len(now["queue"]), 50)


# --- native ---------------------------------------------------------------
# Fifty rejected requests of each kind, signed out, in a row (R-77: no flash entry).
BURST = [b"GET / HTTP/1.1\r\nHost: x\r\nX: \xff\r\n\r\n",
         raw_request("GET", "/", [b"X-\xc3: 1"]),
         form("/api/session", b"next=%FF", cookie=False),
         form("/api/session", b"device_code=%FF", cookie=False)] * 25
CONTROL = SCENARIOS["control_request_line"][0]


def native_requests():
    items = [{"kind": "http", "name": name, "raw": raw.hex(), "session": flags.get("session"),
              "gnss": flags.get("gnss"), "raw_eligible": flags.get("raw")}
             for name, (raw, flags, *_rest) in SCENARIOS.items()]
    items.append({"kind": "burst", "name": "burst", "requests": [raw.hex() for raw in BURST],
                  "control": CONTROL.hex()})
    items.append(dict(WLAN, kind="wlan", name="wlan"))
    items.append({"kind": "gnss", "name": "gnss", "stream": GNSS_STREAM.hex()})
    items.append({"kind": "gnss", "name": "gnss_crc", "stream": CRC_STREAM.hex()})
    items.append({"kind": "crc", "name": "crc", "source": GNSS_CRC_RECORD,
                  "lines": [raw.hex() for raw in CRC_LINES]})
    items.append(dict(EQUAL_INPUT, kind="equal", name="equal", web=WEB, net=NET_FUNCTIONS))
    return items


def run_native(items):
    if not os.path.exists(MICROPYTHON):
        raise unittest.SkipTest("MicroPython 1.28 unix port not built: %s" % MICROPYTHON)
    folder = tempfile.mkdtemp(prefix="esp-rtk-native-143-")
    try:
        source, out = os.path.join(folder, "in.json"), os.path.join(folder, "out.json")
        with open(source, "w") as target: json.dump(items, target)
        work = os.path.join(folder, "work")
        os.mkdir(work)
        result = subprocess.run([MICROPYTHON, "-X", "heapsize=64M", DRIVER, REPO, EXTMOD,
                                 source, out], capture_output=True, text=True, timeout=300,
                                cwd=work)
        if result.returncode != 0:
            raise AssertionError(result.stderr[-3000:] + result.stdout[-3000:])
        with open(out) as reply: return json.load(reply)
    finally:
        shutil.rmtree(folder, True)


_NATIVE = []


def native():
    if not _NATIVE: _NATIVE.append(run_native(native_requests()))
    return _NATIVE[0]


class NativeTests(unittest.TestCase):
    def test_findings_1_2_4_on_the_device_runtime(self):
        results = native()
        for name in SCENARIOS:
            with self.subTest(name):
                assert_scenario(self, name, results[name])
                self.assertIs(results[name]["raw_export_active"], False, name)

    def test_a_sign_in_with_json_that_is_no_object_on_the_device_runtime(self):
        results = native()
        names = [name for name in SCENARIOS if name.startswith("s_")]
        for name in names:
            with self.subTest(name):
                self.assertEqual((results[name]["status"], results[name]["body"],
                                  results[name]["auth_failures"]),
                                 ("HTTP/1.0 401 Unauthorized", "Invalid device code.", 1))
                self.assertEqual(results[name]["log"], "")

    def test_a_burst_of_encoding_rejections_writes_nothing_on_the_device_runtime(self):
        result = native()["burst"]
        self.assertEqual(len(BURST), 100)
        self.assertEqual(result["statuses"], [BAD_REQUEST] * len(BURST))
        self.assertEqual(result["rejected"], len(BURST))
        self.assertEqual(result["writes"], [])
        self.assertEqual(result["changed"], [])
        # Throttled per reason, at INFO: console and RTC memory only.
        # The severity is the first word after the time bracket; the bracket pads a small uptime with spaces.
        self.assertEqual(sorted(line.split("] ", 1)[1].split()[0] + " " + line.rsplit(": ", 1)[1]
                                for line in result["console"]),
                         ["INFO header_encoding_invalid.", "INFO parameter_encoding_invalid."])
        # The traces are live: every firmware module that writes is traced, and the
        # control rejection's WARN line shows up in both the trace and the volume.
        for module in ("cfg", "cfg_logging", "cfg_store", "field_diagnostics", "fsutil",
                       "identity", "pointstore", "stakeout", "stakeout_progress", "web",
                       "tracking.core", "tracking.journal"):
            self.assertIn(module, result["traced"])
        self.assertEqual(result["control"], BAD_REQUEST)
        self.assertIn(["open_a", "errors.log"], result["control_writes"])
        self.assertEqual(result["control_changed"], ["./errors.log"])

    def test_a_cut_checksum_field_on_the_device_runtime(self):
        result = native()["gnss_crc"]
        self.assertNotIn(" ERROR ", result["log"])
        self.assertEqual(result["crc_errors"], 1)
        self.assertEqual(result["checksum_provided"], "1234567")
        self.assertEqual([bytes.fromhex(item) for item in result["queue"]],
                         [_line("GNVTG,3.00,T,,M,0.02,N,0.04,K,R")])
        self.assertLess(result["elapsed_ms"], 500)     # rc16: an exception and a 1 s pause

    def test_the_crc_record_is_rc16s_on_the_device_runtime(self):
        rows = native()["crc"]
        self.assertEqual(len(rows), len(CRC_LINES))
        for line, now, then in rows:
            with self.subTest(line=line):
                self.assertEqual(now, then)
                self.assertEqual(now["raw_hex"], bytes.fromhex(line)[:gnss.CRC_RAW_CAPTURE_BYTES].hex())

    def test_finding_3_on_the_device_runtime(self):
        self.assertEqual(native()["wlan"], WLAN_EXPECTED)

    def test_a_cut_type_field_on_the_device_runtime(self):
        result = native()["gnss"]
        self.assertNotIn(" ERROR ", result["log"])
        host = asyncio.run(scan_gnss([GNSS_STREAM]))
        self.assertEqual([bytes.fromhex(item) for item in result["queue"]], host["queue"])
        self.assertEqual(result["replies"], host["replies"])
        self.assertEqual(result["crc_errors"], host["crc_errors"])


# --- equality with rc16 for valid input -----------------------------------
# Valid GNSS command bodies: plain ASCII, and JSON with a text, an empty or no sentence.
GNSS_BODIES = [("text/plain", body) for body in (
    b"", b"   ", b"$PQTMVERNO*58", b"$PQTMVERNO*00", b"$GPGGA,1*00", b"x" * 300,
    b"$PAIR021*39\r\n")] + [("application/json", body) for body in (
        b'{"sentence": "$PQTMVERNO*58"}', b'{"sentence": ""}', b"{}", b"[]", b"null",
        b'{"sentence": null}', b'{"sentence": 0}', b"not json", b'{"sentence": "$PQTMVERNO*00"}')]
# Valid UTF-8 that is not ASCII: on the device rc16's "ascii" decode kept it, as
# the strict decode does; the command check refuses it in both.
GNSS_UTF8_BODIES = [("text/plain", "$PQTMVERNO*58 \u20ac".encode()),
                    ("application/json", '{"sentence": "$PQTM\u00e9"}'.encode())]

QUERIES = ["", "a=1", "return=%2Fsetup", "return=%2Flabel%3Fx%3D%C3%A9", "token=t%C3%A9st",
           "next=%2Fdiagnostics", "csrf_token=0123abcd", "device_code=ABCDEF123456",
           "ntrip_pass=p%C3%A4ss+w%F0%9F%98%80rd&ntrip_user=%E2%82%AC", "wifi_networks=A%3Ab%0AC",
           "project_id=Gr%C3%BC%C3%9Fe&set_id=s%201", "level=WARN&limit=5&cursor=2%3A4",
           "x=%zz&y=%4&z=%", "dup=1&dup=2", "noequals&k=v=w", "+a+=+b+", "k=%E2%82%AC%C3%A9"]
HEADER_BLOCKS = [
    b"GET / HTTP/1.1\r\nHost: rtk-d4e5f6.local\r\nUser-Agent: F\xc3\xa9ld/1.0 (Gr\xc3\xbc\xc3\x9fe)",
    b"GET / HTTP/1.1\r\nX-Note:   caf\xc3\xa9 \xe2\x82\xac  \r\nCookie: rtk_session=abc",
    b"GET / HTTP/1.1\r\nX-Gr\xc3\xbc\xc3\x9fe: 1\r\nNo colon here\r\nEmpty:\r\n: no name",
    b"POST /save HTTP/1.1\r\nContent-Type: " + FORM.encode() + b"\r\nContent-Length: 3"]
EQUAL_INPUT = {"queries": QUERIES, "headers": [block.hex() for block in HEADER_BLOCKS],
               "gnss_bodies": [[kind, body.hex()] for kind, body in
                               GNSS_BODIES + GNSS_UTF8_BODIES],
               "configured": [["Alpha", "pw-a"], ["Gr\u00fc\u00dfe", "pw-g"], ["Bravo", "pw-b"]],
               "scans": [[], [b"Bravo".hex()], ["Gr\u00fc\u00dfe".encode().hex(), b"x".hex()],
                         [b"".hex(), b"Alpha".hex(), "\U0001f600".encode().hex()]]}

UTF8_HEADERS = [b"User-Agent: F\xc3\xa9ld/1.0 (Gr\xc3\xbc\xc3\x9fe)", b"X-Note: \xe2\x82\xac 5"]
UTF8_QUERY = "?return=%2Fsetup&token=t%C3%A9&note=Gr%C3%BC%C3%9Fe&level=WARN&project_id=p%C3%A9"


def without_form_login_cache_header(head):
    if head[0].startswith(b"HTTP/1.0 303"):
        return [line for line in head if line != b"Cache-Control: no-store"]
    return head


class Rc16EqualityTests(_HttpCase):
    def corpus(self):
        """Every route of the status matrix, signed out with every method of its policy,
        signed in with GET where that only reads; UTF-8 headers and parameters."""
        cookie, csrf, _token = self.login()
        requests = []
        for path, policy in sorted(web_routing.ROUTES.items()):
            if path in {"/", "/setup", "/label", "/diagnostics", "/ui-v2"}:
                continue  # The #121 page responses deliberately changed.
            for method in sorted(set(policy[0]) | {"GET"}):
                body = b"{}" if method not in ("GET", "HEAD") else b""
                requests.append(raw_request(method, path + UTF8_QUERY, UTF8_HEADERS, body))
                if method not in ("GET", "HEAD"):
                    # Signed in, without the CSRF token: refused (403) before any write.
                    requests.append(raw_request(method, path, UTF8_HEADERS, body).replace(
                        b"\r\n\r\n", ("\r\nCookie: %s\r\n\r\n" % cookie).encode(), 1))
        for target in ("/api/config",
                       "/api/log?limit=3&level=WARN", "/api/access", "/ui"):
            requests.append(raw_request("GET", target, UTF8_HEADERS + [
                ("Cookie: " + cookie).encode(), ("X-CSRF-Token: " + csrf).encode()]))
        requests.append(form("/api/session",
                             b"device_code=ABCDEF123456&next=%2F&note=Gr%C3%BC%C3%9Fe", False))
        return requests

    def test_valid_requests_answer_as_rc16(self):
        requests = self.corpus()
        self.assertGreater(len(requests), 100)
        for raw in requests:
            with self.subTest(raw[:60]):
                if b"/api/events" in raw.split(b"\r\n", 1)[0] and raw.startswith(b"GET"):
                    continue                    # a stream; its refusal is the same code path
                now = self.send(raw)
                with rc16_http():
                    then = self.send(raw)
                self.assertEqual(without_form_login_cache_header(now["head"]), then["head"])
                self.assertEqual(now["raw_body"], then["raw_body"])
                self.assertEqual(now["stats"], then["stats"])
                self.assertEqual(now["appends"], then["appends"])

    def test_sign_in_answers_as_rc16(self):
        bodies = [("application/json", body) for body in (
            b'{"device_code": "ABCDEF123456", "next": "/"}',
            b'{"device_code": "WRONG0000000"}', b"{}", b"not json", b"",
            b'{"device_code": "WRONG", "next": "//elsewhere"}')] + [
            (FORM, body) for body in (b"device_code=ABCDEF123456&next=%2F",
                                      b"device_code=WRONG", b"", b"next=%2Fui")]
        for kind, body in bodies:
            with self.subTest(kind=kind, body=body):
                outcomes = []
                for reference in (False, True):
                    access.reset()
                    raw = raw_request("POST", "/api/session", ["Content-Type: " + kind], body)
                    if reference:
                        with rc16_http(): reply = self.send(raw)
                    else:
                        reply = self.send(raw)
                    answer = reply["raw_body"]
                    if answer.startswith(b"{"):
                        answer = json.loads(answer)
                        answer["csrf_token"] = bool(answer.get("csrf_token"))
                    head = without_form_login_cache_header(reply["head"])
                    outcomes.append((head, answer, reply["stats"], reply["appends"],
                                     access._auth_failures, len(access._sessions)))
                self.assertEqual(outcomes[0], outcomes[1])

    def test_parsers_give_rc16_results_for_valid_input(self):
        # A UTF-8 header name: CPython's "ascii" decode dropped its letters, the
        # device's kept them; the device equality is test_parsers_give_rc16_results_natively.
        blocks = [block for block in HEADER_BLOCKS
                  if all(line.split(b":", 1)[0].isascii() for line in block.split(b"\r\n"))]
        self.assertEqual(len(blocks), len(HEADER_BLOCKS) - 1)
        with rc16_http():
            expected = ([web.parse_query(query) for query in QUERIES],
                        [web.parse_post_data(query.encode()) for query in QUERIES],
                        [web._headers(block.split(b"\r\n")) for block in blocks],
                        [web.url_decode(query) for query in QUERIES])
        self.assertEqual(([web.parse_query(query) for query in QUERIES],
                          [web.parse_post_data(query.encode()) for query in QUERIES],
                          [web._headers(block.split(b"\r\n")) for block in blocks],
                          [web.url_decode(query) for query in QUERIES]), expected)
        for name in WEB_NAMES:
            self.assertIsNot(rc16_web(name), getattr(web, name))
            with rc16_http():
                self.assertIs(getattr(web, name), rc16_web(name))

    def test_parsers_give_rc16_results_natively(self):
        rows = native()["equal"]
        self.assertEqual(len(rows), 2 * len(QUERIES) + len(HEADER_BLOCKS) +
                         len(EQUAL_INPUT["gnss_bodies"]) + len(EQUAL_INPUT["scans"]))
        for kind, given, now, then in rows:
            with self.subTest(kind=kind, given=given):
                self.assertEqual(now, then)
        answers = dict((tuple(given), bytes.fromhex(now[0])) for kind, given, now, _then in rows
                       if kind == "gnss")
        # The command reaches the UART, a refusal does not: both paths were compared.
        sent = [bytes.fromhex(now[1]) for kind, _given, now, _then in rows if kind == "gnss"]
        self.assertIn(b"$PQTMVERNO*58\r\n", sent)
        for kind, body in GNSS_UTF8_BODIES:
            self.assertIn(b"prohibited characters", answers[(kind, body.hex())])
        # On the device a UTF-8 header name keeps its letters, as on rc16.
        names = [now for kind, _given, now, _then in rows if kind == "headers"][2]
        self.assertIn("x-gr\u00fc\u00dfe", names)

    def test_gnss_answers_as_rc16_for_ascii_bodies(self):
        cookie, csrf, _token = self.login()
        for kind, body in GNSS_BODIES:
            raw = raw_request("POST", "/api/gnss-command", ["Content-Type: " + kind], body,
                              cookie=True, csrf=True)
            raw = fill(raw, cookie, csrf)
            with self.subTest(body), mock.patch.object(gnss.UartTx, "submit",
                                                       side_effect=lambda s, done=None:
                                                       (False, gnss.check_command(s)[1]
                                                        or "accepted")):
                now = self.send(raw, True)
                with rc16_http():
                    then = self.send(raw, True)
                self.assertEqual((now["status"], now["body"]), (then["status"], then["body"]))


class Rc16NetworkTests(unittest.TestCase):
    def test_valid_scans_connect_as_rc16(self):
        configured = [tuple(item) for item in EQUAL_INPUT["configured"]]
        for names in EQUAL_INPUT["scans"] + [[b"Delta".hex(), "Gr\u00fc\u00dfe".encode().hex()]]:
            with self.subTest(names):
                scan = [(bytes.fromhex(name), b"\0" * 6, 1, -50, 3, False) for name in names]
                outcomes = []
                for reference in (False, True):
                    case = HostWlanTests()
                    with mock.patch.dict(WLAN, {"configured": [list(item) for item in configured],
                                                "scan": names, "joins": "Bravo"}):
                        if reference:
                            with rc16_network():
                                outcomes.append(case.attempt())
                        else:
                            outcomes.append(case.attempt())
                self.assertEqual(outcomes[0], outcomes[1])
                self.assertEqual(net.order_networks(configured, scan),
                                 rc16_network_order(configured, scan))


def rc16_network_order(configured, scan):
    with rc16_network():
        return net.order_networks(configured, scan)


if __name__ == "__main__":
    unittest.main()
