// SPDX-License-Identifier: AGPL-3.0-only
const {chromium}=require("playwright"),assert=require("node:assert/strict"),fs=require("node:fs");
const {createMockBoard}=require("./lib/mock-board");

async function main(){
  const html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8"),login=fs.readFileSync(process.env.RTK_LOGIN_HTML,"utf8");
  const data=fs.readFileSync("i18n-pl.json","utf8"),board=createMockBoard({html});
  const browser=await chromium.launch({headless:true});
  try{
    const page=await browser.newPage({locale:"en-US",viewport:{width:320,height:780}}),reads=[];
    let refuse=true;
    await page.route("**/*",async route=>{
      const url=new URL(route.request().url());
      assert.equal(url.origin,"http://local.test");
      if(url.pathname==="/"&&!url.searchParams.has("app"))return route.fulfill({contentType:"text/html",body:login});
      if(url.pathname==="/i18n-pl.json"){
        reads.push(url.searchParams.get("v"));
        return route.fulfill({status:refuse?503:200,contentType:"application/json",body:refuse?"{}":data});
      }
      return board.fixture(route);
    });
    await page.goto("http://local.test/");
    await page.locator("[data-language=pl]").waitFor();
    assert.equal(reads.length,0,"default English does not download the Polish catalogue");
    await page.locator("[data-language=pl]").click();
    await page.locator("html[lang=pl]").waitFor();
    assert.equal(await page.locator('button[type="submit"]').innerText(),"Zaloguj się");
    assert.equal(await page.locator("[data-language=pl]").getAttribute("aria-pressed"),"true");
    assert.equal(reads.length,0,"the embedded sign-in strings do not need a catalogue download either");
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    await page.locator("[data-language=en]").click();
    await page.goto("http://local.test/?app#device/display");
    await page.locator('html[lang="en"] .device-page[data-ready="true"]').waitFor();
    const lang=page.locator('[data-card="language"] [role="radio"]');
    assert.equal(await lang.count(),3);
    await lang.filter({hasText:"Polski"}).click();
    await page.locator("[data-language-note]:not([hidden])").waitFor();
    assert.equal(await page.locator("html").getAttribute("lang"),"en");
    refuse=false;
    await lang.filter({hasText:"Polski"}).click();
    await page.locator('html[lang="pl"] .device-page[data-ready="true"]').waitFor();
    assert.equal(await lang.filter({hasText:"Polski"}).getAttribute("lang"),"pl");
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    const version=await page.locator("body").getAttribute("data-asset-version");
    assert.deepEqual(reads,[version,version]);
    await lang.filter({hasText:"Deutsch"}).click();
    await page.locator('html[lang="de"] .device-page[data-ready="true"]').waitFor();
    await lang.filter({hasText:"Polski"}).click();
    await page.locator('html[lang="pl"] .device-page[data-ready="true"]').waitFor();
    assert.equal(reads.length,2,"switching back within the app reuses its catalogue");
    const automatic=await browser.newPage({locale:"pl-PL"});
    await automatic.route("**/*",route=>new URL(route.request().url()).pathname==="/"?
      route.fulfill({contentType:"text/html",body:login}):board.fixture(route));
    await automatic.goto("http://local.test/");
    await automatic.locator("html[lang=pl]").waitFor();
  }finally{await browser.close();}
  console.log("polish=ok");
}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={main};
