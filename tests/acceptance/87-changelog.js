// SPDX-License-Identifier: AGPL-3.0-only
const {chromium} = require("playwright");
const assert = require("assert"), fs = require("fs");
const {createMockBoard} = require("./lib/mock-board");

// #118 E4: the published notes open inline at the firmware row of the device page; only the parser is exposed.
const HOOK = `
globalThis.changelogTest={blocks:changelogBlocks};
`;
const NOTES = '[data-section="status"] [data-changelog]';
async function main(){
  const html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8"),notes=fs.readFileSync("changelog.txt","utf8"),mock=createMockBoard({html});
  const headingMatch=notes.match(/^## V(\d+\.\d+\.\d+) – \d{4}-\d{2}-\d{2}$/m);
  assert(headingMatch,"the delivered notes start with a release heading");
  const publishedVersion="ESP-RTK V"+headingMatch[1],candidateVersion=publishedVersion+"-rc1";
  mock.status.system.version=candidateVersion;
  const browser=await chromium.launch({headless:true});
  try{
    const page=await browser.newPage({viewport:{width:390,height:900}}),errors=[],requests=[],external=[];
    let failure=false,held=null,hold=false,documentText=notes;
    page.on("pageerror",error=>errors.push(error.message));
    await page.route("**/*",async route=>{
      const url=new URL(route.request().url());
      if(url.origin!=="http://local.test"){external.push(url.origin);return route.abort();}
      if(url.pathname==="/app.js"){
        const original=fs.readFileSync("app.js","utf8"),body=original.replace(/\}\)\(\);\n$/,HOOK+"})();\n");
        assert.notStrictEqual(body,original);
        return route.fulfill({status:200,contentType:"application/javascript",body});
      }
      if(url.pathname==="/changelog.txt"){
        requests.push(url.search);
        if(hold){held=route;return;}
        return route.fulfill({status:failure?503:200,contentType:"text/plain; charset=utf-8",body:failure?"Unavailable":documentText});
      }
      return mock.fixture(route);
    });
    const remount=async()=>{
      await page.evaluate(()=>{location.hash="#projects";});await page.waitForSelector(".project-list");
      await page.evaluate(()=>{location.hash="#device";});await page.waitForSelector('.device-page[data-ready="true"]');
    };
    const reveal=async()=>{await page.locator(NOTES+" > summary").click();await page.waitForSelector(NOTES+"[open]");};
    const releases=()=>page.locator(NOTES+" .changelog-notes > details");
    // Keep the current notes slot and count every change of its content, also once it is detached (the busy state the
    // shared retry button sets on itself is not the notes' write).
    const watchSlot=()=>page.evaluate(sel=>{const slot=document.querySelector(sel+" .changelog-notes");window.slotWrites=0;window.oldSlot=slot;new MutationObserver(list=>{window.slotWrites+=list.length;}).observe(slot,{childList:true,subtree:true,characterData:true});},NOTES);
    const slotState=()=>page.evaluate(()=>({writes:window.slotWrites,connected:window.oldSlot.isConnected,text:window.oldSlot.textContent}));
    const pagehide=()=>page.evaluate(()=>dispatchEvent(new Event("pagehide")));

    // notes load once when opened
    await page.goto("http://local.test/");
    await page.waitForSelector(".readiness-hero");
    assert.strictEqual(requests.length,0,"initial app must not fetch release notes");
    await page.locator('#mobile-nav a[data-route="device"]').click();await page.waitForSelector('.device-page[data-ready="true"]');
    assert.strictEqual(requests.length,0,"Device page must not prefetch release notes");
    assert.strictEqual(await page.locator(NOTES).count(),1);assert.strictEqual(await page.locator(NOTES+"[open]").count(),0);
    assert.strictEqual(await page.locator(NOTES+" > summary b").innerText(),await page.evaluate(()=>RtkI18n.t("changelog.title")));
    await reveal();await releases().first().waitFor();
    assert.strictEqual(requests.length,1);
    assert.strictEqual(new URLSearchParams(requests[0]).get("v"),await page.locator("body").getAttribute("data-asset-version"),"cache key uses the delivered asset version");
    const parsed=await page.evaluate(text=>changelogTest.blocks(text),notes);
    assert.strictEqual(parsed.truncated,false);
    assert.strictEqual(await releases().count(),parsed.releases.length);
    assert.deepStrictEqual(await releases().evaluateAll(nodes=>nodes.map(node=>node.open)),parsed.releases.map((release,index)=>index===0),"first publication open, older closed");
    const first=parsed.releases[0],date=await page.evaluate(value=>RtkI18n.formatDate(new Date(value+"T12:00:00Z")),first.date);
    assert.strictEqual(first.version,headingMatch[1],"the latest release was parsed");
    assert.strictEqual(await releases().first().locator(":scope > summary b").innerText(),"Published V"+first.version+" · "+date);
    const items=blocks=>blocks.filter(block=>block.kind==="item").length;
    assert.deepStrictEqual(await releases().evaluateAll(nodes=>nodes.map(node=>({
      items:node.querySelectorAll(":scope > .kit-disclosure-body > ul > li").length,
      sections:Array.from(node.querySelectorAll(":scope > .kit-disclosure-body > details"),section=>[section.open,section.querySelector(":scope > summary small").textContent])
    }))),parsed.releases.map(release=>({items:items(release.blocks),sections:release.sections.map(section=>[false,items(section.blocks)+" points"])})),
    "flat release items render directly, and optional sections start closed with item counts");
    assert(!(await page.locator(NOTES).textContent()).includes("###"),"no Markdown marks");
    assert.strictEqual(await page.locator(NOTES+" a").count(),0,"no link leaves the device page");
    await page.locator(NOTES+" > summary").click();await page.waitForFunction(sel=>!document.querySelector(sel).open,NOTES);
    await reveal();assert.strictEqual(requests.length,1,"one read per page instance");
    assert.strictEqual(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,"notes wrap on a mobile viewport");

    // release candidate names the last publication
    const candidate=NOTES+" .changelog-notes > .kit-callout";
    assert((await page.locator(candidate).innerText()).includes(candidateVersion));
    mock.status.system.version=publishedVersion;
    await remount();await reveal();await releases().first().waitFor();
    assert.strictEqual(await page.locator(candidate).count(),0,"a release names no candidate");
    assert.strictEqual(requests.length,2,"a new page instance reads once");
    mock.status.system.version=candidateVersion;

    // crafted document stays text
    documentText="# Changelog\n\n## V16.1.0 – 2026-11-02\n\n<script>window.changelogInjected=true</script><img src=https://external.invalid/x onerror=alert(1)>\n";
    await remount();await reveal();await releases().first().waitFor();
    assert.strictEqual(await page.locator(NOTES+" script,"+NOTES+" img,"+NOTES+" a").count(),0);
    assert.strictEqual(await page.evaluate(()=>globalThis.changelogInjected),undefined);
    assert((await page.locator(NOTES+" .changelog-notes p").first().textContent()).includes("<script>"));

    // truncated notes say so
    documentText="## V16.1.0 – 2026-11-02\n\n- "+"x".repeat(5000)+"\n";
    await remount();await reveal();await releases().first().waitFor();
    assert.strictEqual(await page.locator(NOTES+" .changelog-notes > .notice").innerText(),await page.evaluate(()=>RtkI18n.t("changelog.truncated")));
    assert.strictEqual((await page.locator(NOTES+" li").textContent()).length,4000);

    // failed notes offer the read again (an unavailable answer, then an invalid document)
    documentText=notes;
    for(const [name,set,reset] of [["503",()=>{failure=true;},()=>{failure=false;}],["invalid",()=>{documentText="Invalid release data";},()=>{documentText=notes;}]]){
      set();await remount();const before=requests.length;await reveal();
      await page.waitForSelector(NOTES+' [data-notice="changelog-unavailable"]');
      assert.strictEqual(await page.locator(NOTES+' [role="status"]').filter({hasText:await page.evaluate(()=>RtkI18n.t("changelog.loading"))}).count(),0,name+": no loading line stays");
      reset();await page.locator(NOTES+' [data-notice="changelog-unavailable"] button').click();await releases().first().waitFor();
      assert.strictEqual(requests.length,before+2,name+": the retry reads again");
      assert.strictEqual(await page.locator(NOTES+' [data-notice="changelog-unavailable"]').count(),0);
    }

    // a retry kept after pagehide writes nothing and reads nothing
    failure=true;await remount();await reveal();await page.waitForSelector(NOTES+' [data-notice="changelog-unavailable"]');failure=false;
    await watchSlot();await pagehide();const kept=requests.length,shown=(await slotState()).text;
    await page.evaluate(sel=>document.querySelector(sel+' [data-notice="changelog-unavailable"] button').click(),NOTES);
    await page.waitForTimeout(100);
    assert.deepStrictEqual(await slotState(),{writes:0,connected:true,text:shown},"a kept retry after pagehide writes nothing");
    assert.strictEqual(requests.length,kept,"a kept retry after pagehide reads nothing");

    // an answer after the end of the page writes nothing into the old slot: after leaving, after pagehide on the
    // still connected page, and after leaving and coming back
    for(const [name,end,connected] of [["leave",async()=>{await page.evaluate(()=>{location.hash="#projects";});await page.waitForSelector(".project-list");},false],
      ["pagehide",pagehide,true],["re-entry",remount,false]]){
      await remount();hold=true;held=null;await reveal();
      await page.waitForFunction(()=>document.querySelector('[data-changelog] .changelog-notes [role="status"]'));
      await page.waitForTimeout(50);assert(held,name);hold=false;
      await watchSlot();const shown=(await slotState()).text,kept=requests.length;await end();
      await held.fulfill({status:200,contentType:"text/plain",body:notes}).catch(()=>{});
      await page.waitForTimeout(100);
      assert.deepStrictEqual(await slotState(),{writes:0,connected,text:shown},name+": a late answer leaves the old slot untouched");
      assert.strictEqual(requests.length,kept,name+": no further read");
      if(name==="re-entry")assert.deepStrictEqual(await page.evaluate(sel=>[document.querySelector(sel).open,document.querySelector(sel+" .changelog-notes").childElementCount],NOTES),[false,0],name+": the new page stays closed and empty");
    }

    // language switch reads the notes in German
    await page.evaluate(()=>{location.hash="#device";});await page.waitForSelector('.device-page[data-ready="true"]');
    await page.evaluate(()=>RtkI18n.setLanguage("de"));
    await page.waitForFunction(sel=>document.querySelector(sel+" > summary b")?.textContent===(RtkI18n.t("changelog.title"))&&document.querySelector("#app-main").getAttribute("aria-busy")==="false",NOTES);
    const german=await page.evaluate(()=>({title:RtkI18n.dictionaries.de["changelog.title"],english:RtkI18n.dictionaries.en["changelog.title"],published:RtkI18n.dictionaries.de["changelog.published"].split(" V{")[0]}));
    assert.strictEqual(await page.locator(NOTES+" > summary b").innerText(),german.title);assert.notStrictEqual(german.title,german.english);
    await reveal();await releases().first().waitFor();
    const heading=await releases().first().locator(":scope > summary b").innerText();
    assert(heading.startsWith(german.published+" V"),heading);assert.match(heading,/ V\d+\.\d+\.\d+ · \d{2}\.\d{2}\.\d{4}$/);
    await page.evaluate(()=>RtkI18n.setLanguage("en"));
    await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");

    // The old changes links open the device page with the notes open, in the status section, without a history entry.
    await page.evaluate(()=>{location.hash="#projects";});await page.waitForSelector(".project-list");
    const before=requests.length,entries=await page.evaluate(()=>history.length);
    await page.evaluate(()=>{location.hash="#device/changes";});
    await page.waitForSelector('.device-page[data-ready="true"] '+NOTES+'[open]');await releases().first().waitFor();
    assert.strictEqual(await page.evaluate(()=>location.hash),"#device/changes","the old changes link lands on device/changes");
    assert.strictEqual(requests.length,before+1,"one read for the old link");
    assert.strictEqual(await page.evaluate(()=>history.length),entries+1,"only the hash change itself is a history entry");
    assert(await page.evaluate(()=>{const box=document.querySelector('[data-section="status"]').getBoundingClientRect();return box.top<innerHeight&&box.bottom>0;}),"status section in view");
    assert.strictEqual(await page.evaluate(()=>typeof mountDeviceChanges),"undefined");

    assert.deepStrictEqual(external,[],"all notes work with external traffic forbidden");
    assert.deepStrictEqual(errors,[]);
  }finally{await browser.close();}
  console.log("changelog=ok");
}

if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={main,...require("./lib/visual").splitVisualStates(require("./lib/visual-other-changelog").states(),["changelog.current"])};
