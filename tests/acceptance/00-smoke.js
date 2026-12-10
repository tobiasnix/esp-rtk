// SPDX-License-Identifier: AGPL-3.0-only
const {chromium} = require("playwright");
const assert = require("assert"), fs = require("fs");
const {createMockBoard} = require("./lib/mock-board");
const {auditTargets, auditContrast, auditFocus, layoutAudit, assertLayout} = require("./lib/audits");

async function main() {
  const html = fs.readFileSync(process.env.RTK_APP_HTML, "utf8");
  const mock = createMockBoard({html});
  const browser = await chromium.launch({headless:true});
  try {
    const page = await browser.newPage({viewport:{width:390,height:900}});
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.route("http://local.test/**", mock.fixture);
    await page.goto("http://local.test/");
    await page.waitForSelector(".readiness-hero");
    await page.waitForFunction(() => document.querySelector("#app-main").getAttribute("aria-busy") === "false");
    for (const theme of ["light", "high-contrast"]) {
      await page.evaluate(value => RtkI18n.setTheme(value), theme);
      assertLayout(await layoutAudit(page), "smoke " + theme);
      assert.deepStrictEqual(await auditTargets(page), [], "smoke targets");
      assert.deepStrictEqual(await auditContrast(page), [], "smoke contrast");
      assert.deepStrictEqual(await auditFocus(page, 5), [], "smoke focus");
    }
    assert(mock.requestLog.some(entry => entry.path === "/api/ui/live"));
    assert.deepStrictEqual(errors, []);
  } finally {
    await browser.close();
  }
  console.log("smoke=ok");
}

if (require.main === module) main().catch(error => {console.error(error); process.exitCode = 1;});
module.exports = {visualStates: []};
