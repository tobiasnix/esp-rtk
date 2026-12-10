// SPDX-License-Identifier: AGPL-3.0-only
// Captive sign-in keeps the editor target and preserves printed portal QR codes.
const { chromium } = require("playwright");
const fs = require("fs"),
  assert = require("assert"),
  childProcess = require("child_process"),
  http = require("http"),
  root = process.cwd();
const i18n = require(root + "/i18n.js");
const appHtml = fs.readFileSync(process.env.RTK_APP_HTML || "/tmp/app-v2-local.html", "utf8");
const loginHtml = childProcess.execFileSync("python3", ["-c",
  "import ui; print(ui.sign_in_page('Rover <7>'))"], {cwd: root, encoding: "utf8"});
const AP = "http://192.168.4.1";
const TYPES = { ".js": "application/javascript", ".css": "text/css" };
const ASSETS = ["/app.js", "/i18n.js", "/app.css"];
const configuration = { wifi_ssid: "Field", wifi_pass_set: true, wifi_networks: [], ntrip_enabled: true,
  ntrip_host: "caster.example", ntrip_port: 2101, ntrip_mount: "MOUNT", ntrip_user: "user", ntrip_pass_set: true,
  ntrip_fallback_host: "", ntrip_fallback_port: 2101, ntrip_fallback_mount: "", ntrip_fallback_user: "",
  ntrip_fallback_pass_set: false, staging: { revision: "c0ffee01-0", keys: [], restart_required: false } };
const status = { system: { display_name: "RTK-TEST", version: "VTEST", uptime_sec: 120 },
  board: { fs_total_bytes: 1000000, fs_free_bytes: 600000, ram_free_bytes: 7000000, wifi_rssi: -55,
    mcu_temp_c: 42, cpu_hz: 240000000 },
  stats: { wifi_ssid_active: "Field" }, fix: { qual: 1, fix_status_text: "GPS_FIX", sats: 12 } };
const live = { schema_version: 1,
  current_fix: { qual: 1, fix_status_text: "GPS_FIX", sats: 12, hdop: 0.8, lat: 50, lon: 8, alt: 100 },
  quality_streak: { gate_streak_sec: 20 }, measurement_progress: { active: false, collected: 0, total: 5 },
  board: status.board, capacity: { used: 31, limit: 5000, remaining: 4969, percent: 1, level: "ok", writable: true },
  active_project: null, active_line: null,
  system: { version: "VTEST", uptime_sec: 120, display_name: "RTK-TEST", boot_id: "c0ffee01" } };
// No configuration result of this device start (#23c): the configuration page shows no last-change notice.
const configResult = { schema_version: 2, status: "none", details: {}, uptime_sec: 0, boot_id: "c0ffee01", apply_id: null };
// The connections page (#24-UI) shows device access beside the form: answers in the shape of web.py access_info() and /api/label.
const access = { schema_version: 2, device_id: "A1B2C3D4E5F6", display_name: "RTK-D4E5F6", access_state: "AP_SETUP",
  hostname: "rtk-d4e5f6.local", http_port: 80,
  nmea_tcp: { canonical_port: 10110, legacy_ports: [2947], authentication_required: true, authentication: "AUTH <stream_token>\\r\\n" },
  ble_nus: { name: "RTK-D4E5F6", service_uuid: "6e400001-b5a3-f393-e0a9-e50e24dcca9e", tx_uuid: "6e400003-b5a3-f393-e0a9-e50e24dcca9e",
    rx_uuid: "6e400002-b5a3-f393-e0a9-e50e24dcca9e", single_client: true, pairing_required: true, bonding: true, encrypted: true,
    mitm_protection: "passkey" } };
const label = { schema_version: 1, display_name: "RTK-D4E5F6", device_id: "A1B2C3D4E5F6", device_code: "ABCDEF123456",
  stream_token: "stream-token-1", ble_pin: "123456", hostname: "rtk-d4e5f6.local",
  wifi_qr: "WIFI:T:WPA;S:RTK-D4E5F6-SETUP;P:setup-pass;;", portal_qr: "http://rtk-d4e5f6.local/setup#code=ABCDEF123456" };
const json = (route, body, statusCode) => route.fulfill({ status: statusCode || 200, contentType: "application/json",
  body: JSON.stringify(body) });
const asset = (route, path) => route.fulfill({ contentType: TYPES[path.slice(path.lastIndexOf("."))],
  body: fs.readFileSync(root + path, "utf8") });
const SESSION_COOKIE = "rtk_session=t; Path=/";
const hasSession = request => /(^|;\s*)rtk_session=t(;|$)/.test(request.headers().cookie || "");

// A device model for one host: GET / answers 401 + login page without the cookie, POST /api/session sets it.
// seen collects every unmocked /api request and every sign-in body.
const device = (seen, extra) => async route => {
  const request = route.request(), url = new URL(request.url()), path = url.pathname, method = request.method();
  if (ASSETS.includes(path)) return asset(route, path);
  if (extra) { const handled = await extra(route, path, method); if (handled !== false) return; }
  if (path === "/api/session" && method === "POST") {
    seen.signIn.push(request.postDataJSON());
    return route.fulfill({ status: 200, contentType: "application/json",
      headers: { "Set-Cookie": SESSION_COOKIE }, body: '{"csrf_token":"c","redirect":"/"}' });
  }
  if (path === "/") {
    return hasSession(request) ? route.fulfill({ contentType: "text/html", body: appHtml })
      : route.fulfill({ status: 401, contentType: "text/html", body: loginHtml });
  }
  if (path === "/api/config") return json(route, configuration);
  if (path === "/api/config-result") return json(route, configResult);
  if (path === "/api/ui/live") return json(route, live);
  if (path === "/status") return json(route, status);
  if (path === "/api/tracking") return json(route, { projects: [], active_project_lines: [] });
  if (path === "/api/access") return json(route, access);
  if (path === "/api/label") return json(route, label);
  if (path === "/qr.js") return route.fulfill({ contentType: "text/javascript", body: fs.readFileSync(root + "/qr.js", "utf8") });
  // The live stream (#27) is refused like the firmware of an older release does; the app polls instead.
  if (path === "/api/events") return json(route, { error: "not_found" }, 404);
  if (path.startsWith("/api/")) { seen.unmocked.push(method + " " + path); return json(route, { error: "not_found" }, 404); }
  return route.fulfill({ status: 404, body: "" });
};
const newSeen = () => ({ signIn: [], unmocked: [] });

// Contrast of the text switches against the sign-in surface.
const contrast = (page) => page.evaluate(() => {
  const canvas = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  const rgb = color => { canvas.clearRect(0, 0, 1, 1); canvas.fillStyle = "#000"; canvas.fillStyle = color;
    canvas.fillRect(0, 0, 1, 1); return Array.from(canvas.getImageData(0, 0, 1, 1).data).slice(0, 3); };
  const luminance = ([r, g, b]) => [r, g, b].map(value => { value /= 255;
    return value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4); })
    .reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
  const link = document.querySelector(".login-switches button"), panel = document.querySelector(".v2-login");
  const light = Math.max(luminance(rgb(getComputedStyle(link).color)), luminance(rgb(getComputedStyle(panel).backgroundColor))),
    dark = Math.min(luminance(rgb(getComputedStyle(link).color)), luminance(rgb(getComputedStyle(panel).backgroundColor)));
  return (light + 0.05) / (dark + 0.05);
});

(async () => {
  const browser = await chromium.launch({ headless: true });
  const errorsOf = page => { const list = []; page.on("pageerror", error => list.push(error.message)); return list; };
  try {
    // Part A: the captive web view opens the field app configuration, signs in and lands there.
    for (const language of ["de", "en"]) {
      for (const width of [320, 360, 390, 480, 1280]) {
        const label = language + "/" + width;
        const context = await browser.newContext({ viewport: { width, height: 800 } });
        await context.addInitScript(value => localStorage.setItem("rtk-language", value), language);
        const page = await context.newPage(), errors = errorsOf(page), seen = newSeen();
        await page.route(AP + "/**", device(seen));
        await page.goto(AP + "/#device/connections/edit");
        const switches = page.locator(".login-switches");
        await switches.waitFor({state: "visible"});
        const form = page.locator(".login-panel");
        const panel = await form.boundingBox();
        const input = page.locator("#v2-device-code");
        const reveal = page.locator("#v2-show-code");
        const contrastSwitch = switches.locator("[data-theme-toggle]");
        assert.equal(await form.locator("h1").textContent(), "Rover <7>");
        assert.equal(await page.locator('label[for="v2-device-code"]').textContent(),
          i18n.dictionaries[language]["login.code"]);
        assert.equal(await page.title(), i18n.dictionaries[language]["login.page_title"]);
        assert.equal(await page.locator('a[href="/setup"]').count(), 0);
        assert(panel.width <= 420, label + ": form fits a single surface");
        assert(Math.abs(panel.x + panel.width / 2 - width / 2) < 1, label + ": form is centered");
        for (const control of [reveal, ...await switches.getByRole("button").all()]) {
          assert((await control.boundingBox()).height >= 48, label + ": touch target");
        }
        assert((await contrast(page)) >= 4.5, label + ": switch contrast");
        await input.focus();
        await page.keyboard.press("Tab");
        assert(await reveal.evaluate(el => el === document.activeElement));
        assert.notEqual(await reveal.evaluate(el => getComputedStyle(el).outlineStyle), "none");
        await page.keyboard.press("Space");
        assert.equal(await input.getAttribute("type"), "text");
        assert.equal(await reveal.getAttribute("aria-pressed"), "true");
        await switches.locator('[data-language="' + (language === "en" ? "de" : "en") + '"]').click();
        assert.equal(await reveal.textContent(), i18n.dictionaries[language === "en" ? "de" : "en"]["login.hide"]);
        await reveal.click();
        assert.equal(await input.getAttribute("type"), "password");
        await contrastSwitch.click();
        assert.equal(await page.locator("html").getAttribute("data-theme"), "high-contrast");
        assert((await contrast(page)) >= 4.5);
        await contrastSwitch.click();
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await page.locator("#v2-device-code").fill("ABC");
        await page.locator("button[type=submit]").click();
        await page.waitForURL(url => /^\?signed_in=1$/.test(new URL(url).search) && new URL(url).hash === "#device/connections/edit");
        await page.locator(".configuration-layout").waitFor({ state: "visible" });
        assert.strictEqual(await page.evaluate(() => location.hash), "#device/connections/edit", label + ": canonical route");
        assert.deepStrictEqual(seen.signIn.map(item => item.device_code), ["ABC"], label + ": one sign-in with the typed code");
        assert.deepStrictEqual(errors, [], label + ": page errors");
        assert.deepStrictEqual(seen.unmocked, [], label + ": every API request is mocked");
        await context.close();
      }
    }

    // Part C: the portal QR opens the field app and signs in without leaving the code in the address.
    {
      const context = await browser.newContext({ viewport: { width: 390, height: 800 } });
      const page = await context.newPage(), errors = errorsOf(page), seen = newSeen();
      await page.route("http://rtk-d4e5f6.local/**", device(seen));
      await page.goto("http://rtk-d4e5f6.local/#code=ABC");
      await page.waitForURL(url => new URL(url).search === "?signed_in=1" && ["#status", "#measure"].includes(new URL(url).hash));
      await page.waitForFunction(() => location.hash === "#measure");
      assert.deepStrictEqual(seen.signIn.map(item => item.device_code), ["ABC"], "QR code is sent once");
      assert(!page.url().includes("code="), "the code is gone from the address");
      assert.deepStrictEqual(errors, [], "QR page errors");
      await context.close();
    }

    // The browser inherits the fragment when the old path redirects to /.
    {
      const posted = [];
      const server = http.createServer((request, response) => {
        const path = new URL(request.url, "http://localhost").pathname;
        const send = (code, type, body, headers) => {
          response.writeHead(code, {"Content-Type": type, ...headers});
          response.end(body);
        };
        if (ASSETS.includes(path)) {
          return send(200, TYPES[path.slice(path.lastIndexOf("."))], fs.readFileSync(root + path));
        }
        if (path === "/setup") return send(302, "text/plain", "", {Location: "/", "Cache-Control": "no-store"});
        if (path === "/" && !request.headers.cookie) return send(401, "text/html", loginHtml);
        if (path === "/") return send(200, "text/html", appHtml);
        if (path === "/api/session" && request.method === "POST") {
          let body = "";
          request.on("data", chunk => { body += chunk; });
          return request.on("end", () => {
            posted.push(JSON.parse(body));
            send(200, "application/json", '{"csrf_token":"c","redirect":"/"}', {"Set-Cookie": SESSION_COOKIE});
          });
        }
        return send(404, "application/json", "{}");
      });
      await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
      const context = await browser.newContext({viewport: {width:390, height:800}});
      try {
        const origin = "http://127.0.0.1:" + server.address().port;
        const page = await context.newPage();
        await page.goto(origin + "/setup#code=ABC");
        await page.waitForURL(origin + "/?signed_in=1#measure");
        assert.deepStrictEqual(posted, [{device_code:"ABC", next:"/"}]);
        assert(!page.url().includes("code="));
      } finally {
        await context.close();
        await new Promise(resolve => server.close(resolve));
      }
    }
  } finally { await browser.close(); }
  console.log("captive-browser=ok");
})().catch(error => { console.error(error); process.exitCode = 1; });
