// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path"),os=require("os"),{execFileSync}=require("child_process");
const {chromium}=require("playwright"),{createMockBoard}=require("./lib/mock-board"),{FONT_PATHS,createFontAssets}=require("./lib/font-assets");
const audits=require("./lib/audits");
const manifest=JSON.parse(fs.readFileSync("fonts/source-manifest.json","utf8"));
const widths=[320,360,390,480,1280],languages=["en","de"],themes=["light","dark","high-contrast"];
const artifacts=process.env.RTK_FONT_ARTIFACT_DIR||fs.mkdtempSync(path.join(os.tmpdir(),"rtk-font-artifacts-"));
fs.mkdirSync(artifacts,{recursive:true});
async function beforeLoad(page){
  await page.addInitScript(()=>{
    window.__fontPolicy=[];window.__fontShifts=[];
    addEventListener("securitypolicyviolation",event=>window.__fontPolicy.push({directive:event.effectiveDirective,blocked:event.blockedURI}));
    new PerformanceObserver(list=>window.__fontShifts.push(...list.getEntries().map(entry=>({value:entry.value,recent:entry.hadRecentInput,time:entry.startTime})))).observe({type:"layout-shift",buffered:true});
  });
}
async function open(browser,html,{login=false,width=390,language="en",theme="light",faults={}}={}){
  const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage(),errors=[];
  await beforeLoad(page);await page.addInitScript(({language,theme})=>{localStorage.setItem("rtk-language",language);localStorage.setItem("rtk-theme",theme);},{language,theme});
  page.on("pageerror",error=>errors.push(error.message));
  const mock=createMockBoard({html}),assets=createFontAssets({html,faults,fallback:mock.fixture});
  await page.route("**/*",assets.fixture);
  const response=await page.goto("http://local.test/",{waitUntil:"domcontentloaded"});
  assert.equal(response.headers()["content-security-policy"],assets.policy,"actual production policy delivered");
  await page.waitForFunction(()=>typeof RtkI18n!=="undefined");
  await page.evaluate(([language,theme])=>{RtkI18n.setLanguage(language);RtkI18n.setTheme(theme);},[language,theme]);
  if(login)await page.waitForSelector("#v2-login-form");
  else{await page.waitForSelector(".readiness-hero");await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");}
  assert.equal(await page.locator("html").getAttribute("lang"),language,"actual localized document");
  return {context,page,mock,assets,errors};
}
async function settled(page){await page.evaluate(()=>document.fonts.ready);await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));}
async function platformFonts(page,selector){
  const session=await page.context().newCDPSession(page);
  try{
    await session.send("DOM.enable");await session.send("CSS.enable");
    const {root}=await session.send("DOM.getDocument"),{nodeId}=await session.send("DOM.querySelector",{nodeId:root.nodeId,selector});
    assert(nodeId,"font probe exists: "+selector);
    return (await session.send("CSS.getPlatformFontsForNode",{nodeId})).fonts.filter(font=>font.glyphCount>0);
  }finally{await session.detach();}
}
async function probes(page,label){
  await page.evaluate(faces=>{
    const panel=document.createElement("section");panel.id="font-probes";panel.setAttribute("aria-label","Font verification");
    // CSSStyleDeclaration is allowed by production policy, and does not inject a style tag.
    panel.style.cssText="position:fixed;left:0;bottom:0;max-width:100vw;background:var(--surface);color:var(--ink);z-index:999;overflow-wrap:anywhere;font-size:11px";
    for(let index=0;index<faces.length;index++){
      const face=faces[index],span=document.createElement("span");span.id="font-face-"+index;span.style.fontFamily='"'+face.family+'"';span.style.fontWeight=String(face.weight);span.textContent=String.fromCodePoint(...face.unicodes);panel.append(span,document.createElement("br"));
    }
    for(const [id,font,text] of [["sans-minus",'"RTK Sans",system-ui',"\u2212"],["mono-science",'"RTK Mono",ui-monospace,monospace',"\u03c3\u0394\u2265\u2264\u2192"],["mono-minus",'"RTK Mono",monospace',"\u2212"]]){
      const span=document.createElement("span");span.id=id;span.style.fontFamily=font;span.style.fontWeight="600";span.textContent=text;panel.append(span);
    }
    for(const size of [11,12,13,14]){
      const sample=document.createElement("p");sample.id="small-font-"+size;sample.style.fontSize=size+"px";sample.textContent="\u00c4 \u00d6 \u00dc \u00e4 \u00f6 \u00fc \u00df \u00b7 \u00b5 \u03c3 \u0394 \u00b1 \u2265 \u2264 \u2192 \u2018quoted\u2019 \u201ctext\u201d \u2026 0.012 m 48%";panel.append(sample);
    }
    document.body.append(panel);
  },manifest.faces);
  await settled(page);
  for(let index=0;index<manifest.faces.length;index++){
    const face=manifest.faces[index],fonts=await platformFonts(page,"#font-face-"+index);
    assert(fonts.length>0);assert(fonts.every(font=>font.isCustomFont&&font.familyName===face.family),"exact required cmap shapes in derivative "+JSON.stringify({face:face.family,fonts}));
  }
  for(const selector of ["#sans-minus","#mono-science"]){
    const fonts=await platformFonts(page,selector);assert(fonts.length>0);assert(fonts.every(font=>!font.isCustomFont),selector+" uses system fallback for deliberately excluded glyphs");
  }
  assert((await platformFonts(page,"#mono-minus")).every(font=>font.isCustomFont&&font.familyName==="RTK Mono"),"real U+2212 Mono glyph");
  const widths=await page.evaluate(()=>{
    const probe=document.createElement("span");probe.style.cssText="position:fixed;white-space:pre;font-size:24px;font-variant-numeric:tabular-nums";document.body.append(probe);
    const rows=[];for(const [family,weight] of [['"RTK Sans"',400],['"RTK Sans"',600],['"RTK Mono"',600]]){
      probe.style.fontFamily=family;probe.style.fontWeight=String(weight);
      const values=[..."0123456789"].map(digit=>{probe.textContent=digit.repeat(8);return probe.getBoundingClientRect().width;});rows.push({family,weight,values});
    }probe.remove();return rows;
  });
  for(const row of widths)assert(Math.max(...row.values)-Math.min(...row.values)<.05,"native tnum widths "+JSON.stringify(row));
  // Native shaping must retain the intended text ligature and suppress code ligatures.
  const shaping=await page.evaluate(()=>{
    const canvas=document.createElement("canvas"),ctx=canvas.getContext("2d");ctx.font='24px "RTK Sans"';const sans=ctx.measureText("fi").width;
    const probe=document.createElement("span");probe.style.cssText='position:fixed;font:400 24px "RTK Sans";white-space:pre';probe.textContent="fi";document.body.append(probe);const normal=probe.getBoundingClientRect().width;probe.style.fontVariantLigatures="none";const unligated=probe.getBoundingClientRect().width;
    probe.style.font='600 24px "RTK Mono"';probe.textContent="--";const pair=probe.getBoundingClientRect().width;probe.textContent="-";const single=probe.getBoundingClientRect().width;probe.remove();return {sans,normal,unligated,pair,single};
  });
  assert(shaping.normal<shaping.unligated,"retained Sans fi ligature shapes natively");
  assert(Math.abs(shaping.normal-shaping.sans)<.1,"canvas/DOM Sans shaping agree");assert(Math.abs(shaping.pair-2*shaping.single)<.05,"Mono code characters stay separate");
  await page.screenshot({path:path.join(artifacts,"small-text-native-"+label+".png")});
  await page.locator("#font-probes").evaluate(node=>node.remove());return {widths,shaping};
}
async function usable(page,login,label){
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,label+" page overflow");
  if(login){
    await page.locator("#v2-device-code").fill("font-test");await page.locator("#v2-show-code").click();assert.equal(await page.locator("#v2-device-code").getAttribute("type"),"text");await page.locator("#v2-show-code").click();
    // The /setup fallback link is retired; the language and contrast switches replace it.
    for(const selector of ["#v2-device-code","#v2-show-code",'button[type="submit"]','.login-switches [data-language="de"]','.login-switches [data-language="en"]',".login-switches [data-theme-toggle]"]){const box=await page.locator(selector).boundingBox();assert(box&&box.width>=47.5&&box.height>=47.5,label+" target "+selector);}
  }else{
    await page.locator('#mobile-nav a[href="/#projects"],#desktop-nav a[href="/#projects"]').filter({visible:true}).first().click();await page.waitForSelector(".project-library-tabs");
    await page.locator('#mobile-nav a[href="/#measure"],#desktop-nav a[href="/#measure"]').filter({visible:true}).first().click();await page.waitForSelector(".readiness-hero");
  }
  assert.deepEqual(await audits.auditFocus(page,login?4:5),[],label+" keyboard focus");
}
async function verifyPolicyAndFaces(page,assets,{login=false,failed=[]}={}){
  const policy=await page.evaluate(()=>window.__fontPolicy);assert.deepEqual(policy,[],"no production CSP violations");
  assert.equal(await page.locator('link[rel="preload"][as="font"]').count(),login?0:1);
  assert.equal(assets.requests.filter(row=>row.path===FONT_PATHS[0]).length,1,"one Sans400 request; preload/CSS URL and CORS mode agree");
  const faces=await page.evaluate(()=>[...document.fonts].map(face=>({family:face.family,weight:face.weight,display:face.display,status:face.status})));
  assert.equal(faces.length,3);
  for(const face of faces){assert.equal(face.display,"swap");const path=face.family==="RTK Mono"?FONT_PATHS[2]:face.weight==="400"?FONT_PATHS[0]:FONT_PATHS[1];if(failed.includes(path))assert.equal(face.status,"error");}
  assert.equal(await page.evaluate(()=>getComputedStyle(document.documentElement).fontSynthesis),"none");
  return faces;
}
async function main(){
  const html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8"),python=process.env.RTK_FONT_PYTHON||"python3",loginHTML=execFileSync(python,["-c","import ui; print(ui.sign_in_page('Rover <7>'))"],{encoding:"utf8"});
  const browser=await chromium.launch({headless:true}),report={matrix:[],faults:[],slow:[],probes:[],hostOnly:true};
  try{
    for(const login of [false,true])for(const width of widths)for(const language of languages)for(const theme of themes){
      const current=await open(browser,login?loginHTML:html,{login,width,language,theme});
      try{
        await settled(current.page);await usable(current.page,login,`${login?"login":"app"}/${width}/${language}/${theme}`);await settled(current.page);
        const faces=await verifyPolicyAndFaces(current.page,current.assets,{login});assert(faces.filter(face=>face.family==="RTK Sans").every(face=>face.status==="loaded"),"real Sans400/600 loaded");
        assert.deepEqual(current.errors,[]);
        if(width===390&&language==="de"&&theme==="light")report.probes.push({login,...await probes(current.page,login?"login":"app")});
        report.matrix.push({login,width,language,theme,faces,requests:current.assets.requests});
      }finally{await current.context.close();}
    }
    console.log("fonts-native-matrix=ok (app and login, 60 cases)");
    for(const login of [false,true])for(const mode of ["404","corrupt","abort"])for(const selected of [FONT_PATHS,...FONT_PATHS.map(name=>[name])])for(const width of selected===FONT_PATHS?widths:[390])for(const language of selected===FONT_PATHS?languages:["de"]){
      const faults=Object.fromEntries(selected.map(name=>[name,mode])),current=await open(browser,login?loginHTML:html,{login,faults,width,language});
      try{
        // Explicitly use Mono as well, since the sign-in content normally needs only Sans.
        await current.page.evaluate(()=>document.fonts.load('600 14px "RTK Mono"',"0123456789 \u2212 48% m").catch(()=>{}));
        await settled(current.page);await usable(current.page,login,mode+" fallback");
        const faces=await verifyPolicyAndFaces(current.page,current.assets,{login,failed:selected});assert.deepEqual(current.errors,[]);
        report.faults.push({login,mode,selected,width,language,faces,requests:current.assets.requests});
      }finally{await current.context.close();}
    }
    console.log("fonts-native-faults=ok (all/every-face 404, corrupt, aborted; app and login)");
    for(const login of [false,true]){
      const faults=Object.fromEntries(FONT_PATHS.map(name=>[name,{hold:true}])),current=await open(browser,login?loginHTML:html,{login,faults,language:"de",width:320});
      try{
        await usable(current.page,login,"slow fallback");
        // The layout-instability API excludes recent interaction. Let that window
        // expire before swapping so the measurement cannot hide font movement.
        await current.page.waitForTimeout(600);
        const before=await current.page.evaluate(()=>{window.__swapStart=performance.now();const el=document.querySelector("h1");return {width:el.getBoundingClientRect().width,height:el.getBoundingClientRect().height,text:el.textContent,faces:[...document.fonts].map(face=>({family:face.family,status:face.status}))};});
        assert(before.faces.some(face=>face.status==="loading"),"fallback geometry captured before bytes released");
        current.assets.release();await settled(current.page);
        const after=await current.page.evaluate(()=>{const el=document.querySelector("h1");return {width:el.getBoundingClientRect().width,height:el.getBoundingClientRect().height,text:el.textContent,shifts:window.__fontShifts.filter(row=>row.time>=window.__swapStart)};});
        const cls=after.shifts.filter(row=>!row.recent).reduce((sum,row)=>sum+row.value,0);assert(cls<=.1,"font swap CLS="+cls);
        await usable(current.page,login,"slow final");await verifyPolicyAndFaces(current.page,current.assets,{login});
        report.slow.push({login,before,after,cls,totalShift:after.shifts.reduce((sum,row)=>sum+row.value,0),requests:current.assets.requests});
      }finally{current.assets.release();await current.context.close();}
    }
    fs.writeFileSync(path.join(artifacts,"report.json"),JSON.stringify(report,null,2)+"\n");
  }finally{await browser.close();}
  console.log("fonts=ok");
}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={visualStates:[]};
