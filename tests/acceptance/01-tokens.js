// SPDX-License-Identifier: AGPL-3.0-only
const {chromium} = require("playwright");
const assert = require("assert"), fs = require("fs"), path = require("path");
const {createMockBoard} = require("./lib/mock-board");
const {auditTargets, auditContrast, auditFocus, layoutAudit, assertLayout} = require("./lib/audits");
const root = process.cwd(), roles = require("../fixtures/m3_token_roles.json");
const widths = [320,360,390,480,1280], themes = ["light","dark","high-contrast"];
const artifacts = process.env.RTK_TOKEN_ARTIFACT_DIR || "/tmp/esp-rtk-token-artifacts";

const routes = [["measure",".readiness-hero"],["projects",".project-list"],["device",".device-overview"],
  ["measure/stakeout/so-3a4739b9%2F2%2F1",".stakeout-guide .guide-name"]];

function galleryHtml(){
  const pairCards = roles.pairs.map(([fg,bg,min]) => `<article class="token-pair" data-fg="${fg}" data-bg="${bg}" data-min="${min}"><p>${fg} / ${bg}</p><div class="token-sample" style="background:var(--${bg});${min===3?`border:4px solid var(--${fg});`:`color:var(--${fg});`}">${min===3?"":"Aa 123"}</div></article>`).join("");
  const states = roles.states.map(([name,symbol,label]) => `<article class="token-state" data-state="${name}" style="background:var(--${name}-surface);color:var(--${name}-text)"><span class="state-symbol ${name}" style="${name==="neutral"?`background:var(--${name}-strong);color:var(--text-on-strong);`:""}">${symbol}</span><b>${label}</b></article>`).join("");
  const hero = ["ok","critical","neutral","stale"].map(name => `<div class="hero-sample" data-hero="${name}" style="background:linear-gradient(var(--hero-tile-overlay),var(--hero-tile-overlay)),var(--hero-state-${name});color:var(--hero-tile-text)">Aa ${name}</div>`).join("");
  return `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/app.css"><script defer src="/i18n.js"></script><style>
    body{padding:var(--space-12)}main{display:grid;gap:var(--space-12)}h1{margin:0;font-size:var(--text-size-24)}
    .token-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(136px,1fr));gap:var(--space-8)}
    .token-pair,.token-state{min-width:0;padding:var(--space-8);border:1px solid var(--line-control);border-radius:var(--radius-10);background:var(--surface);color:var(--text)}
    .token-pair p{margin:0 0 var(--space-8);font-size:var(--text-size-11);overflow-wrap:anywhere}
    .token-sample{display:grid;min-height:54px;place-items:center;font-size:var(--text-size-16)}
    .token-state{display:flex;gap:var(--space-8);align-items:center}.state-symbol{display:grid;min-width:32px;min-height:32px;place-items:center;border:2px solid currentColor;border-radius:var(--radius-999);font-size:var(--text-size-20)}
    .hero-sample,.hatch-sample{padding:var(--space-12);font-size:var(--text-size-16)}
    .hatch-sample{background:repeating-linear-gradient(135deg,var(--hatch-a) 0 6px,var(--hatch-b) 6px 12px);color:var(--disabled-text);opacity:1}
    .gallery-controls{display:flex;gap:var(--space-8)}.grayscale{filter:grayscale(1)}
  </style></head><body><main id="app-main"><h1>Semantic token gallery</h1><div class="gallery-controls"><button class="btn">Focus</button><button class="btn secondary">Control</button></div><section class="token-grid">${states}</section><div class="hatch-sample">Disabled — reason stays readable</div><section class="token-grid">${hero}</section><section class="token-grid">${pairCards}</section></main></body></html>`;
}

async function gallery(browser){
  const page = await browser.newPage({viewport:{width:390,height:900}});
  await page.route("http://gallery.test/**", route => {
    const name = new URL(route.request().url()).pathname;
    if(name==="/")return route.fulfill({contentType:"text/html",body:galleryHtml()});
    if(["/app.css","/i18n.js"].includes(name))return route.fulfill({contentType:name.endsWith(".js")?"application/javascript":"text/css",body:fs.readFileSync(root+name,"utf8")});
    return route.fulfill({status:404,body:""});
  });
  await page.goto("http://gallery.test/");
  for(const theme of themes){
    await page.evaluate(value=>RtkI18n.setTheme(value),theme);
    assert.deepStrictEqual(await auditTargets(page),[],"gallery targets "+theme);
    assert.deepStrictEqual(await auditContrast(page,"#app-main *"),[],"gallery contrast "+theme);
    assert.deepStrictEqual(await auditFocus(page,4),[],"gallery focus "+theme);
    const ratios = await page.evaluate(() => {
      const vars=getComputedStyle(document.documentElement),rgb=value=>{
        if(!value.trim()||!CSS.supports("color",value.trim()))throw new Error("Unresolved role color: "+value);
        const canvas=document.createElement("canvas"),context=canvas.getContext("2d");context.fillStyle=value;context.fillRect(0,0,1,1);return [...context.getImageData(0,0,1,1).data].slice(0,3);
      },lum=channels=>channels.map(v=>{v/=255;return v<=.03928?v/12.92:((v+.055)/1.055)**2.4;}).reduce((v,c,i)=>v+c*[.2126,.7152,.0722][i],0),ratio=(a,b)=>{const x=lum(a),y=lum(b);return(Math.max(x,y)+.05)/(Math.min(x,y)+.05);};
      return [...document.querySelectorAll(".token-pair")].map(node=>({fg:node.dataset.fg,bg:node.dataset.bg,min:Number(node.dataset.min),ratio:ratio(rgb(vars.getPropertyValue("--"+node.dataset.fg)),rgb(vars.getPropertyValue("--"+node.dataset.bg)))}));
    });
    for(const pair of ratios)assert(pair.ratio>=pair.min,`${theme} ${pair.fg}/${pair.bg}: ${pair.ratio}`);
    assert.deepStrictEqual(await page.locator(".token-state .state-symbol").allTextContents(),roles.states.map(row=>row[1]));
    assert.equal(await page.locator(".hatch-sample").evaluate(node=>getComputedStyle(node).opacity),"1");
    assert.equal(await page.locator(".hatch-sample").evaluate(node=>getComputedStyle(node).backgroundImage.includes("gradient")),true);
    await page.screenshot({path:path.join(artifacts,`gallery-${theme}.png`),fullPage:true});
    await page.screenshot({path:path.join(artifacts,`gallery-${theme}-viewport.png`)});
    await page.locator("body").evaluate(node=>node.classList.add("grayscale"));
    await page.screenshot({path:path.join(artifacts,`gallery-${theme}-grayscale.png`),fullPage:true});
    await page.screenshot({path:path.join(artifacts,`gallery-${theme}-grayscale-viewport.png`)});
    await page.locator("body").evaluate(node=>node.classList.remove("grayscale"));
  }
  await page.close();
}

async function main(){
  const html = fs.readFileSync(process.env.RTK_APP_HTML, "utf8");
  fs.mkdirSync(artifacts,{recursive:true});
  const browser=await chromium.launch({headless:true});
  let checked=0;
  try{
    await gallery(browser);
    for(const theme of themes)for(const language of ["de","en"]){
      const mock=createMockBoard({html});mock.stakeoutReset();Object.assign(mock.stakeoutMock,{wp4a:true,progressLive:true});
      const page=await browser.newPage({viewport:{width:390,height:900}}),errors=[];
      page.on("pageerror",error=>errors.push(error.message));
      await page.addInitScript(([theme,language])=>{localStorage.setItem("rtk-theme",theme);localStorage.setItem("rtk-language",language);},[theme,language]);
      await page.route("http://local.test/**",mock.fixture);
      await page.goto("http://local.test/");await page.waitForSelector(".readiness-hero");
      for(const width of widths){
        await page.setViewportSize({width,height:900});
        for(const [route,selector] of routes){
          const label=`${theme}/${language}/${width}/${route}`;
          await page.evaluate(value=>{location.hash=value;},route);await page.waitForSelector(selector);
          await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
          // #113 B1 review F12: audit the fixture's Ready state with a usable Record, never the initial no_target.
          if(route.includes("stakeout"))for(const ready of ['.stakeout-guide .guide-state[data-state="ready"]','#shell-action-bar [data-action=confirm]:not([disabled])'])await page.waitForSelector(ready);
          if(route.includes("stakeout")){
            const semantic=await page.locator(".stakeout-guide").evaluate(node=>{
              const css=getComputedStyle(node);
              const root=getComputedStyle(document.documentElement);
              return {text:css.getPropertyValue("--text").trim(),surface:css.getPropertyValue("--surface").trim(),ink:css.getPropertyValue("--ink").trim(),strong:css.getPropertyValue("--ok-strong").trim(),ok:css.getPropertyValue("--ok").trim(),
                pageText:root.getPropertyValue("--text").trim(),pageSurface:root.getPropertyValue("--surface").trim()};
            });
            assert.equal(semantic.text,semantic.ink,"stakeout semantic/legacy text role");
            assert.equal(semantic.strong,semantic.ok,"stakeout semantic/legacy state role");
            // The guide sits on the page surface; only the fine-mode number panel stays dark.
            assert.equal(semantic.text,semantic.pageText,"stakeout text role");assert.equal(semantic.surface,semantic.pageSurface,"stakeout surface role");
          }
          await page.waitForTimeout(60);
          assertLayout(await layoutAudit(page),label);
          assert.deepStrictEqual(await auditTargets(page),[],"targets "+label);
          assert.deepStrictEqual(await auditContrast(page),[],"contrast "+label);
          assert.deepStrictEqual(await auditFocus(page,4),[],"focus "+label);
          const badWeights=await page.locator("#app-main *,header *,nav *").evaluateAll(nodes=>nodes.filter(node=>node.getBoundingClientRect().width&&!["400","600"].includes(getComputedStyle(node).fontWeight)).map(node=>[node.tagName,node.className,getComputedStyle(node).fontWeight]));
          assert.deepStrictEqual(badWeights,[],"weights "+label);
          checked++;
        }
      }
      // A ready gate uses small healthy values, which need 4.5:1 even though
      // the larger hero heading uses the strong state role. Exercise actual UI.
      const savedFix=structuredClone(mock.live.current_fix),savedQuality=structuredClone(mock.live.current_quality);
      mock.live.current_fix={...savedFix,qual:4,fix_status_text:"RTK_FIXED",stale:false,correction_age_sec:1.2,
        receiver_accuracy:{horizontal_sigma_m:.01,altitude_sigma_m:.02}};
      mock.live.current_quality={...savedQuality,accepted:true,reasons:[]};
      await page.setViewportSize({width:360,height:900});
      await page.evaluate(()=>{location.hash="measure";});await page.reload();
      await page.waitForSelector(".readiness-hero.ready");
      assert.deepStrictEqual(await auditContrast(page,".readiness-hero *"),[],"ready healthy metric contrast "+theme+"/"+language);
      assert.equal(await page.locator('.readiness-hero .kit-metric b').count(),3,"three native healthy metric values are audited");
      assert.equal(await page.locator('.readiness-hero .kit-metric .kit-mark[data-state="ok"]').count(),3,"all native metrics carry the healthy state");
      assert.equal(await page.locator('.readiness-hero .hero-state[data-state="ok"] b').count(),1,"the healthy Fix hero supplies the fourth semantic value");
      assert.equal(await page.locator('.readiness-hero .kit-metric b,.readiness-hero .hero-state b').count(),4,"all four healthy semantic values are audited");
      mock.live.current_fix=savedFix;mock.live.current_quality=savedQuality;
      // Existing stale values keep readable text; only the precisely frozen legacy
      // signal decoration may retain opacity until the owning screen migration.
      mock.live.current_fix.stale=true;mock.live.current_fix.fix_age_ms=15000;
      await page.setViewportSize({width:390,height:900});
      await page.evaluate(()=>{location.hash="measure";});await page.waitForSelector(".readiness-hero");
      await page.evaluate(()=>window.dispatchEvent(new Event("online")));
      await page.waitForSelector(".readiness-hero.stale");
      assert.deepStrictEqual(await auditContrast(page),[],"stale contrast "+theme+"/"+language);
      const opacity=await page.locator(".readiness-hero .kit-metric b,.readiness-hero .hero-state b").evaluateAll(nodes=>nodes.map(node=>getComputedStyle(node).opacity));
      assert.equal(opacity.length,4,"four real stale metric values");
      assert(opacity.every(value=>value==="1"),"stale metric values stay opaque");
      assert.deepStrictEqual(errors,[],"page errors "+theme+"/"+language);await page.close();
    }
  }finally{await browser.close();}
  assert.equal(checked,120);console.log("token-matrix-states="+checked);console.log("tokens=ok");
}

if(require.main===module) main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={visualStates:[]};
