// SPDX-License-Identifier: AGPL-3.0-only
if (process.env.ESP_RTK_NO_DEVICE === "1") {
  throw new Error("ESP_RTK_NO_DEVICE blocks device acceptance; run the host mock checks instead");
}
const { chromium } = require("playwright");
const assert = require("assert");
const path = require("path");
const { allowsRequest, withDeviceState } = require("./device_harness_state.js");
// Default: reads plus session login/logout only. RTK_DEVICE_MUTATE=1 enables
// PUT /api/tcp-auth and /api/measurement-gate after an idle check; both settings
// are restored in finally, including after failures. Existing measurements are
// never cancelled. Display preferences live only in this disposable browser.
const mutate = process.env.RTK_DEVICE_MUTATE === "1";
const expectedVersion = require("fs").readFileSync(path.join(__dirname, "..", "assets.py"), "utf8").match(/ASSET_VERSION = "([^"]+)"/)[1];

const base = process.env.RTK_DEVICE_URL;
if (!base) throw new Error("Set RTK_DEVICE_URL to the device HTTP origin");
const code = process.env.RTK_DEVICE_CODE;
if (!code) throw new Error("RTK_DEVICE_CODE is required");

async function settle(page, hash, selector) {
  await page.evaluate((value) => { location.hash = value; }, hash);
  await page.waitForSelector(selector, { timeout: 10000 });
  await page.waitForFunction(() => document.querySelector("#app-main").getAttribute("aria-busy") === "false");
}

async function deviceRequest(page, path, options = {}) {
  return page.evaluate(async ({ path, options }) => {
    const method = options.method || "GET";
    const headers = { "Content-Type": "application/json" };
    if (!["GET", "HEAD"].includes(method)) {
      const session = await fetch("/api/session").then(response => response.json());
      headers["X-CSRF-Token"] = session.csrf_token;
    }
    const response = await fetch(path, { method, headers,
      ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) }) });
    if (!response.ok) throw new Error(method + " " + path + " failed: " + response.status);
    return response.json();
  }, { path, options });
}

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const context = await browser.newContext({ viewport: { width: 360, height: 900 }, acceptDownloads: true });
    const page = await context.newPage(), errors = [], failures = [];
    await context.route("**/*", async route => {
      const request = route.request(), url = new URL(request.url());
      if (url.origin === new URL(base).origin && !allowsRequest(request.method(), url.pathname, mutate)) {
        failures.push("Read-only harness blocked " + request.method() + " " + url.pathname);
        await route.abort("blockedbyclient");
      } else await route.continue();
    });
    page.on("pageerror", error => errors.push(error.message));
    page.on("requestfailed", request => {
      const failure = request.failure().errorText;
      // The last-change notice of the configuration page (#23c) reads /api/config-result with the route signal.
      // The app closes its event stream (#27) when the tab is hidden, the device restarts or the page changes.
      if (failure === "net::ERR_ABORTED" && ["/api/ui/live", "/status", "/api/config-result", "/api/events"].some(path => request.url().includes(path))) return;
      failures.push(`${request.method()} ${request.url()} ${failure}`);
    });
    await page.goto(base + "/", { waitUntil: "domcontentloaded" });
    if (await page.locator("#v2-login-form").count()) {
      await page.locator("#v2-device-code").fill(code);
      await page.getByRole("button", { name: /Open Field App|F\u0065ld-App \u00f6ffnen/ }).click();
    }
    await page.waitForSelector(".readiness-hero", { timeout: 15000 });
    assert.strictEqual(await page.locator("#view-back").count(), 0);
    assert.strictEqual(await page.locator('#mobile-nav [data-route="measure"]').getAttribute("aria-current"), "page");
    const contract = await page.evaluate(async () => {
      const [status, tracking, live] = await Promise.all([
        fetch("/status").then(response => response.json()),
        fetch("/api/tracking").then(response => response.json()),
        fetch("/api/ui/live").then(response => response.json()),
      ]);
      return {
        asset: Array.from(document.scripts).map(script => script.src).find(src => src.includes("/app.js?v="))?.split("?v=")[1],
        status: ["quality_streak", "log_entries", "rtcm"].every(key => key in status),
        tracking: ["device_time", "projects", "measurement_progress", "quality_streak"].every(key => key in tracking),
        live: ["current_fix", "current_quality", "measurement_progress", "board"].every(key => key in live),
        project: tracking.active_project_id,
        projectHasGeometry: Boolean((tracking.projects || []).find(project => project.id === tracking.active_project_id && (project.line_count || project.point_count))),
        inactiveProject: (tracking.projects || []).find(project => project.id !== tracking.active_project_id)?.id || null,
      };
    });
    assert.strictEqual(contract.asset, expectedVersion);
    assert(contract.status && contract.tracking && contract.live);
    await withDeviceState((path, options) => deviceRequest(page, path, options), mutate, async device => {
    if (device.enabled) {
      const required = !device.tcp.required;
      const changed = await device.setTcp(required);
      const access = await deviceRequest(page, "/api/access");
      assert.strictEqual(changed.required, required);
      assert.strictEqual(access.nmea_tcp.authentication_required, required);
      if (!required) assert.strictEqual(access.nmea_tcp.authentication, null);
    }
    const routes = [
      ["measure", ".readiness-hero"], ["measure/setup", ".field-setup-layout"], ["projects", ".project-list"], ["archive", ".text-link[href=\"/#projects\"]"],
      ["device", ".device-links"], ["device/diagnostics/rtcm", ".stream-hero"], ["device/access", ".access-grid"],
      ["device/diagnostics/log", ".log-console"], ["device/diagnostics/console", ".command-panel"],
      ["device/connections/edit", ".configuration-layout"], ["device/diagnostics", ".diagnostics-summary"],
      ["device/access", ".label-grid"], ["device/display", ".settings-layout"], ["device/maintenance", ".maintenance-layout"],
    ];
    assert.strictEqual(await page.locator('script[src*="/qr.js?"]').count(), 0);
    for (const width of [320, 360, 480, 1024, 1440]) {
      await page.setViewportSize({ width, height: width < 700 ? 900 : 1000 });
      for (const [hash, selector] of routes) {
        await settle(page, hash, selector);
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${hash} overflows at ${width}px`);
        assert.notStrictEqual(await page.locator("#live-state b").innerText(), "Connecting");
      }
    }
    await page.setViewportSize({ width: 360, height: 900 });
    await settle(page, "measure", ".readiness-hero");
    assert((await page.locator(".readiness-hero").boundingBox()).height < 260);
    assert.strictEqual(await page.locator(".readiness-hero .metric").count(), 4);
    const compact = await page.evaluate(() => ({ header: document.querySelector(".app-header").getBoundingClientRect().height, footer: document.querySelector(".mobile-nav").getBoundingClientRect().height, status: document.querySelector("#live-state").getBoundingClientRect().height }));
    assert(compact.header <= 65 && compact.footer <= 61 && compact.status >= 48);
    assert.strictEqual(await page.locator(`script[src*="/qr.js?v=${expectedVersion}"]`).count(), 1);
    await settle(page, "device", ".device-links");
    assert.strictEqual(await page.locator(".device-links a").count(), 4);
    assert((await page.locator(".device-identity").innerText()).includes("V" + expectedVersion));
    await settle(page, "device/connections/edit", ".configuration-layout");
    assert(await page.locator('textarea[name="wifi_networks"]').inputValue() !== "");
    assert(await page.getByRole("button", { name: "Scan networks" }).isVisible());
    if (device.enabled) {
      await page.getByRole("button", { name: "Scan networks" }).click();
      await page.waitForSelector("dialog[open]", { timeout: 20000 });
      await page.getByRole("button", { name: "Cancel" }).click();
    }
    await settle(page, "device/display", ".settings-layout");
    assert.strictEqual(await page.getByRole("button", { name: "English" }).getAttribute("aria-pressed"), "true");
    await settle(page, "measure/setup", ".field-setup-layout");
    assert.strictEqual(await page.locator(".measurement-choice button").count(), 4);
    assert(await page.getByRole("button", { name: "Until quality is OK" }).isVisible());
    if (device.enabled) {
      const value = device.gate.max_hdop;
      const maxHdop = value >= 19.9 ? value - .1 : value + .1;
      const saved = await device.setGate(Object.assign({}, device.gate, { max_hdop: maxHdop }));
      assert.strictEqual(saved.values.max_hdop, maxHdop);
    }
    await settle(page, "device/display", ".settings-layout");
    const contrast = page.locator('.theme-choice [data-theme-choice="high-contrast"]');
    assert.strictEqual(await contrast.getAttribute("aria-pressed"), "false");
    await contrast.click();
    assert.strictEqual(await contrast.getAttribute("aria-pressed"), "true");
    await page.getByRole("button", { name: "Deutsch" }).click();
    assert.strictEqual(await page.getByRole("button", { name: "Deutsch" }).getAttribute("aria-pressed"), "true");
    await settle(page, "projects", ".project-list");
    const projectText = await page.locator(".project-list").innerText();
    assert(!projectText.includes("1970") && !projectText.includes("1996"));
    await settle(page, "device/diagnostics/rtcm", ".stream-hero");
    assert(["Strom steht", "Strom unterbrochen"].includes(await page.locator(".stream-hero h2").innerText()));
    await settle(page, "device/diagnostics", ".diagnostics-summary");
    assert.strictEqual(await page.locator(".diagnostics-console").count(), 0);
    if (contract.inactiveProject) {
      await settle(page, `projects/${contract.inactiveProject}`, ".map-workspace");
      assert(await page.locator(".map-panel > .btn.primary").isVisible());
      // Zoom, fit and centre stay in the tool row; the layer switches live in its menu: four tool buttons plus three layer buttons.
      assert.strictEqual(await page.locator(".map-tools > .btn").count(), 4);
      assert.strictEqual(await page.locator(".map-menu .map-layers .btn").count(), 3);
      const stillActive = await page.evaluate(() => fetch("/api/tracking").then(response => response.json()).then(value => value.active_project_id));
      assert.strictEqual(stillActive, contract.project);
    }
    if (contract.project) {
      await settle(page, `projects/${contract.project}`, ".map-workspace");
      assert.strictEqual(await page.locator('#mobile-nav [data-route="projects"]').getAttribute("aria-current"), "page");
      if (contract.projectHasGeometry) {
        assert.strictEqual(await page.locator(".survey-map").evaluate(node => node.namespaceURI), "http://www.w3.org/2000/svg");
        assert((await page.locator(".map-line, .map-point").count()) > 0);
        assert((await page.locator(".map-line, .map-point").first().evaluate(node => {
          const box = node.getBBox(); return box.width > 0 || box.height > 0;
        })));
      }
    }
    await page.waitForTimeout(2500);
    assert.deepStrictEqual(errors, []);
    assert.deepStrictEqual(failures, []);
    const removed = await context.request.get(base + "/v0");
    assert.strictEqual(removed.status(), 404);
    });
    console.log(JSON.stringify({ device: base, asset: contract.asset, widths: 5, project: Boolean(contract.project), mutationsEnabled: mutate }));
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
