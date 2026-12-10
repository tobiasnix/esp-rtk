# SPDX-License-Identifier: AGPL-3.0-only
"""Captive portal entry: probes and /api/captive lead to the field app (#19c)."""

import support  # noqa: F401 - initializes the host import path and device fakes
import inspect
import json
import os
import shutil
import subprocess
import unittest

import ui
from support import access, state, web
import web_routing
from http_request_fixtures import http_request
from http_status_matrix_fixtures import PROBES

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NODE = shutil.which("node")
URL = "http://192.168.4.1/#device/connections/edit"
AP = {"peer": "192.168.4.2", "local": "192.168.4.1"}
STA = {}


def split(response):
    head, _, body = response.partition(b"\r\n\r\n")
    return head.decode("latin-1"), body


class TestCaptiveEntry(unittest.TestCase):
    def setUp(self):
        access.reset()
        self.old_identity = state.app.identity
        self.old_sta = state.app.stats.get("sta_ip")
        self.old_access_state = state.app.stats.get("access_state")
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
        state.app.stats["access_state"] = self.old_access_state

    def test_every_probe_redirects_to_the_field_app_configuration(self):
        for path in web_routing.CAPTIVE_PROBES:
            for label, where in (("AP", AP), ("STA", STA)):
                with self.subTest(path=path, side=label):
                    get_head, get_body = split(http_request(
                        ("GET %s HTTP/1.0\r\n\r\n" % path).encode(), **where))
                    self.assertTrue(get_head.startswith("HTTP/1.0 302 Found"), get_head)
                    self.assertIn("Location: " + URL + "\r\n", get_head + "\r\n")
                    self.assertIn("Cache-Control: no-store", get_head)
                    head_head, head_body = split(http_request(
                        ("HEAD %s HTTP/1.0\r\n\r\n" % path).encode(), **where))
                    self.assertEqual(head_head.splitlines()[0], get_head.splitlines()[0])
                    self.assertIn("Location: " + URL, head_head)
                    self.assertEqual(head_body, b"")

    def test_probe_redirect_ignores_the_probe_host(self):
        for path, host in (("/generate_204", "connectivitycheck.gstatic.com"),
                           ("/hotspot-detect.html", "captive.apple.com")):
            with self.subTest(host=host):
                head, _ = split(http_request(
                    ("GET %s HTTP/1.0\r\nHost: %s\r\n\r\n" % (path, host)).encode(), **AP))
                self.assertIn("Location: " + URL + "\r\n", head + "\r\n")
                self.assertNotIn(host, head)

    def test_api_captive_names_the_field_app(self):
        for label, where, captive in (("AP", AP, True), ("STA", STA, False)):
            with self.subTest(side=label):
                head, body = split(http_request(
                    b"GET /api/captive HTTP/1.0\r\n\r\n", **where))
                self.assertIn("200 OK", head)
                self.assertIn("Content-Type: application/captive+json", head)
                self.assertEqual(json.loads(body.decode()),
                                 {"captive": captive, "user-portal-url": URL})
        self.assertEqual(web.captive_portal_url(), URL)

    def test_probe_list_has_one_source(self):
        self.assertEqual(set(web_routing.CAPTIVE_PROBES), PROBES)
        for path in web_routing.CAPTIVE_PROBES:
            self.assertEqual(web_routing.ROUTES[path], web_routing.ROUTES["/api/captive"])
        self.assertEqual(web.CAPTIVE_PORTAL_PATH, "/#device/connections/edit")
        self.assertNotIn("/generate_204", inspect.getsource(web.handle_http_client))

    def test_unauthenticated_captive_target_serves_the_field_app_sign_in(self):
        head, body = split(http_request(
            b"GET / HTTP/1.0\r\nHost: 192.168.4.1\r\n\r\n", **AP))
        self.assertIn(" 401 ", head.splitlines()[0])
        self.assertIn(b'data-page="app-v2-login"', body)

    def test_origin_null_is_accepted_only_on_the_canonical_ap_host(self):
        # Pins the unchanged origin rules (ruling F3): they are not widened.
        state.app.stats["access_state"] = "SETUP"
        for host in ("192.168.4.1", "rtk-d4e5f6.local", "rtk-d4e5f6"):
            with self.subTest(host=host):
                self.assertTrue(web._origin_allowed({"origin": "null", "host": host}, True))
        for host in ("connectivitycheck.gstatic.com", "captive.apple.com"):
            with self.subTest(host=host):
                self.assertFalse(web._origin_allowed({"origin": "null", "host": host}, True))
        self.assertFalse(web._origin_allowed({"origin": "null", "host": "192.168.4.1"}, False))
        self.assertFalse(web._login_origin_allowed(
            {"origin": "null", "host": "connectivitycheck.gstatic.com"}, True))
        state.app.stats["access_state"] = "ONLINE"
        self.assertFalse(web._origin_allowed({"origin": "null", "host": "192.168.4.1"}, True))

    def test_sign_in_works_on_the_canonical_ap_host(self):
        state.app.stats["access_state"] = "SETUP"
        body = json.dumps({"device_code": "ABCDEF123456", "next": "/"}).encode()

        def sign_in(host):
            raw = (b"POST /api/session HTTP/1.0\r\nHost: " + host.encode() +
                   b"\r\nOrigin: null\r\nContent-Type: application/json\r\n"
                   b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            return split(http_request(raw, **AP))[0]

        head = sign_in("192.168.4.1")
        self.assertIn(" 200 ", head.splitlines()[0])
        self.assertIn("Set-Cookie: rtk_session=", head)
        head = sign_in("connectivitycheck.gstatic.com")
        self.assertIn(" 403 ", head.splitlines()[0])


LOGIN_HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const log = [], handlers = {}, stubs = {};
const element = name => ({
  name, textContent: "", className: "", value: "", type: "password", disabled: false,
  addEventListener(kind, fn) { handlers[name + ":" + kind] = fn; },
  dataset: {}, setAttribute() {}, removeAttribute() {}, focus() { result.focused = name; },
});
const result = {focused: null};
const ids = {}, getById = id => ids[id] || (ids[id] = element(id));
const submit = element("submit");
getById("v2-login-form").querySelector = () => submit;
const document = {
  body: {dataset: {page: "app-v2-login"}}, documentElement: {}, title: "",
  getElementById: getById,
  addEventListener() {},
  querySelector: sel => stubs[sel] || (stubs[sel] = element(sel)),
};
const replaced = [], history = [], fetches = [];
const responses = input.responses.slice();
const storage = new Map();
const context = {
  document, console, AbortController, performance, setTimeout, clearTimeout,
  setInterval: () => 0, clearInterval() {},
  addEventListener: (name, listener) => { handlers["window:" + name] = listener; },
  sessionStorage: {getItem: key => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, String(value)), removeItem: key => storage.delete(key)},
  location: {hash: input.hash, pathname: "/", replace: url => { replaced.push(url); log.push("replace"); }},
  history: {replaceState: (...args) => { history.push(args); log.push("history"); }},
  fetch: async (url, options) => {
    log.push("fetch");
    fetches.push({url, method: options.method, body: JSON.parse(options.body)});
    const answer = responses.shift();
    return {ok: answer.status < 400, status: answer.status,
            text: async () => answer.text || "", json: async () => answer.json || {}};
  },
  URLSearchParams,
};
context.globalThis = context;
// The actual login shell loads the complete dictionary before app.js in both languages.
if(input.language){context.RtkI18n = require("./i18n.js"); context.RtkI18n.setLanguage(input.language);}
const flush = async () => { for (let i = 0; i < 3; i++) await new Promise(r => setImmediate(r)); };
(async () => {
  vm.runInNewContext(fs.readFileSync("app.js", "utf8"), context);
  await flush();
  const out = [];
  for (const action of input.actions) {
    const code = action.split(":")[1];
    getById("v2-device-code").value = code;
    handlers["v2-login-form:submit"]({preventDefault() {}});
    await flush();
    out.push({className: getById("v2-login-state").className,
              textContent: getById("v2-login-state").textContent,
              submitDisabled: submit.disabled, focused: result.focused,
              replaced: replaced.slice()});
  }
  console.log(JSON.stringify({
    fetches, replaced, history, log, steps: out,
    state: {className: getById("v2-login-state").className,
            textContent: getById("v2-login-state").textContent},
    submitDisabled: submit.disabled, focused: result.focused,
    storage: [...storage],
  }));
})();
"""


def run_login(hash_, responses, language="en", actions=("submit:ABC",)):
    payload = json.dumps({"hash": hash_, "responses": responses,
                          "language": language, "actions": list(actions)})
    done = subprocess.run([NODE, "-e", LOGIN_HARNESS], input=payload, cwd=REPO,
                          capture_output=True, text=True, timeout=60)
    if done.returncode != 0:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


def ok_session():
    return {"status": 200, "json": {"csrf_token": "c", "redirect": "/"}}


@unittest.skipUnless(NODE, "node is required")
class TestFieldAppSignIn(unittest.TestCase):
    def sign_in_target(self, value):
        with open(os.path.join(REPO, "app.js"), encoding="utf-8") as handle:
            line = next(l for l in handle if l.startswith("const signInTarget="))
        done = subprocess.run(
            [NODE, "-e", line + "process.stdout.write(signInTarget(%s))" % json.dumps(value)],
            capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_sign_in_target_keeps_router_paths_only(self):
        for kept in ("#device/connections/edit", "#projects/p1", "#status", "#" + "a" * 64):
            with self.subTest(kept=kept):
                self.assertEqual(self.sign_in_target(kept), kept)
        for dropped in ("", "#code=ABC", "#javascript:alert(1)", "#device%2Fconfiguration",
                        "#Device", "#" + "a" * 65):
            with self.subTest(dropped=dropped):
                self.assertEqual(self.sign_in_target(dropped), "#measure")

    def test_form_sign_in_opens_the_requested_route(self):
        result = run_login("#device/connections/edit", [ok_session()])
        self.assertEqual(result["fetches"], [{"url": "/api/session", "method": "POST",
                                              "body": {"device_code": "ABC", "next": "/"}}])
        self.assertEqual(result["replaced"], ["/?signed_in=1#device/connections/edit"])
        self.assertEqual(result["history"], [])

    def test_failed_sign_in_can_be_repeated(self):
        result = run_login("#device/connections/edit",
                           [{"status": 401, "text": "Invalid device code."}, ok_session()],
                           actions=("submit:WRONG", "submit:ABC"))
        first, second = result["steps"]
        self.assertEqual(first["className"], "notice critical")
        self.assertEqual(first["textContent"], "The device code was not accepted.")
        self.assertIs(first["submitDisabled"], False)
        self.assertEqual(first["focused"], "v2-device-code")
        self.assertEqual(first["replaced"], [])
        self.assertEqual(second["replaced"], ["/?signed_in=1#device/connections/edit"])
        self.assertEqual(len(result["fetches"]), 2)

    def test_code_fragment_signs_in_and_clears_the_address(self):
        result = run_login("#code=ABC-123", [ok_session()], actions=())
        self.assertEqual(result["history"], [[None, "", "/"]])
        self.assertEqual(result["log"], ["history", "fetch", "replace"])
        self.assertEqual(result["fetches"][0]["body"]["device_code"], "ABC-123")
        self.assertEqual(result["replaced"], ["/?signed_in=1#measure"])
        self.assertEqual(result["storage"], [], "fragment code remains transient")
        failed = run_login("#code=ABC-123", [{"status": 401, "text": "Invalid device code."}],
                           actions=())
        self.assertEqual(failed["state"]["className"], "notice critical")
        self.assertEqual(failed["replaced"], [])
        self.assertEqual(failed["history"], [[None, "", "/"]])

    def test_sign_in_is_one_surface_with_label_hint_and_switches(self):
        html = ui.sign_in_page("Rover <7>")
        self.assertEqual(html.count("<form "), 1)
        self.assertIn("<h1>Rover &lt;7&gt;</h1>", html)
        self.assertIn('aria-describedby="v2-code-hint"', html)
        self.assertIn('class="login-switches" hidden', html)
        self.assertIn('data-language="de"', html)
        self.assertIn('data-language="en"', html)
        self.assertIn('data-theme-toggle', html)
        self.assertNotIn('href="/setup"', html)
        self.assertNotIn('login-intro', html)

    def test_sign_in_without_dictionary_speaks_english(self):
        result = run_login("#device/connections/edit",
                           [{"status": 401}, {"status": 500}, ok_session()],
                           language=None, actions=("submit:BAD", "submit:ABC", "submit:ABC"))
        self.assertEqual(result["steps"][0]["textContent"], "The device code was not accepted.")
        self.assertEqual(result["steps"][1]["textContent"], "Sign-in refused (HTTP 500). Try again.")
        self.assertEqual(result["replaced"], ["/?signed_in=1#device/connections/edit"])


class TestPortalQr(unittest.TestCase):
    def setUp(self):
        access.reset()
        self.old_identity = state.app.identity
        state.app.identity = {
            "device_id": "A1B2C3D4E5F6", "display_name": "RTK-D4E5F6",
            "ble_name": "RTK-D4E5F6", "hostname": "rtk-d4e5f6",
            "device_code": "ABCDEF123456",
        }

    def tearDown(self):
        access.reset()
        state.app.identity = self.old_identity

    def test_portal_qr_targets_the_field_app_sign_in(self):
        payload = web.portal_qr_payload()
        self.assertTrue(payload.startswith("http://rtk-d4e5f6.local/#code="), payload)
        self.assertNotIn("/setup", payload)

    def test_old_setup_qr_lands_on_the_field_app(self):
        head, body = split(http_request(b"GET /setup HTTP/1.0\r\n\r\n", **AP))
        self.assertIn("302 Found", head)
        self.assertIn("Location: /\r\n", head + "\r\n")
        self.assertIn("Cache-Control: no-store", head)
        self.assertNotIn(b"<form", body)
        form = b"device_code=ABCDEF123456&next=%2Fsetup"
        head, _ = split(http_request(
            b"POST /api/session HTTP/1.0\r\n"
            b"Content-Type: application/x-www-form-urlencoded\r\n"
            b"Content-Length: " + str(len(form)).encode() + b"\r\n\r\n" + form, **AP))
        self.assertIn("303 See Other", head)
        self.assertIn("Location: /\r\n", head + "\r\n")
        self.assertIn("Cache-Control: no-store", head)
        self.assertIn("Set-Cookie: rtk_session=", head)


if __name__ == "__main__":
    unittest.main()
