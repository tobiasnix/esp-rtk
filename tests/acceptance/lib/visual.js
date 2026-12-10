// SPDX-License-Identifier: AGPL-3.0-only
const assert = require("assert"), fs = require("fs"), path = require("path");
const WIDTHS = [320,360,390,480,1280], THEMES = ["light","dark","high-contrast"], LANGUAGES = ["de","en"];
const FIXED_TIME = new Date("2026-01-01T12:00:00.000Z");
const NETWORK = new WeakMap();
const policy=require("./visual-provisional");
const GEOMETRY = new Set(["x","y","width","height","top","right","bottom","left"]);
const fullMatrix = () => WIDTHS.flatMap(width => THEMES.flatMap(theme => LANGUAGES.map(language => ({width,theme,language}))));
const matrix = (profile="full") => {assert(["ci","full"].includes(profile),"unknown visual profile");return profile==="full"?fullMatrix():[{width:390,theme:"light",language:"de"},{width:390,theme:"high-contrast",language:"de"}];};
const wantsPng = ({width,theme,language},profile="legacy") => !["ci","full"].includes(profile)?(width===390||([320,1280].includes(width)&&theme==="light"&&language==="de")):(width===390&&language==="de"&&["light","high-contrast"].includes(theme));

function collectsPending(mode, env=process.env) {
  const set=env.RTK_VISUAL_STATE_SET;
  if(set===undefined)return mode==="provisional";
  assert(set==="lead"&&mode==="provisional","RTK_VISUAL_STATE_SET=lead requires provisional mode");
  return false;
}

function statesFor(mode, collected, {synthetic=false}={}) {
  if(mode!=="foundation")return collected;
  if(!synthetic)return [];
  assert(collected.every(state=>state.suite==="synthetic"),"foundation accepts mechanism fixtures only");
  return collected;
}

function comparesPixels(state, env=process.env) {
  if(env.CI)return state.suite==="synthetic";
  return env.RTK_VISUAL_PIXELS==="1";
}

async function compareCase({state,variant,mode,update,env,baseline,actualJson,png,grayscale,comparePng,pending,writeDiff}) {
  const problems=[];
  if(mode==="provisional"||!wantsPng(variant,"ci"))return problems;
  const files=[[".json",actualJson]];
  if(comparesPixels(state,env)){
    files.push([".png",png]);
    if(grayscale&&state.suite==="20-kit")files.push(["-grayscale.png",grayscale]);
  }
  for(const [suffix,body] of files){
    const file=baseline+suffix;
    if(update)pending.push({file,body});
    else if(!fs.existsSync(file))problems.push("missing reference: "+path.basename(file));
    else if(suffix===".json"){
      const diffs=structureDiff(JSON.parse(fs.readFileSync(file,"utf8")),JSON.parse(body));
      if(diffs.length)problems.push("structure: "+diffs.join("; "));
    }else{
      const diff=await comparePng(fs.readFileSync(file),body);
      if(diff.failed){
        if(diff.diff)writeDiff(suffix.replace(/\.png$/,""),Buffer.from(diff.diff.split(",")[1],"base64"));
        problems.push("pixel difference "+JSON.stringify({...diff,diff:undefined}));
      }
    }
  }
  return problems;
}

function collectStates(folder = path.join(process.cwd(),"tests/acceptance"), {pending=false}={}) {
  const states=[],allNames=new Set();
  for(const file of fs.readdirSync(folder).sort()) {
    if(!/^\d\d-[a-z0-9-]+\.js$/.test(file)||file==="90-visual.js")continue;
    const suite=file.slice(0,-3), exports=require(path.resolve(folder,file));
    const candidates=pending?exports.pendingVisualStates:exports.visualStates;
    if(candidates===undefined)continue;
    assert(Array.isArray(candidates),suite+": visualStates must be an array");
    const names=new Set();
    for(const state of candidates){
      assert(state&&/^[a-z0-9]+(?:[.-][a-z0-9]+)*$/.test(state.name),suite+": invalid state name");
      assert(!names.has(state.name),suite+": duplicate state "+state.name);names.add(state.name);
      assert(!allNames.has(state.name),"duplicate visual identity "+state.name);allNames.add(state.name);
      assert(typeof state.route==="string"&&(state.route||state.document==="login")&&!/^[a-z]+:|^\/\//i.test(state.route),suite+": local route required");
      assert(typeof state.fixture==="function",suite+": fixture function required");
      assert(Array.isArray(state.landmarks)&&state.landmarks.length,suite+": nonempty landmark selectors required");
      assert(state.landmarks.every(value=>typeof value==="string"&&value.trim()),suite+": invalid landmarks");
      assert([undefined,"app","login"].includes(state.document),suite+": unknown document");
      assert([undefined,"http://local.test","https://local.test"].includes(state.origin),suite+": nonlocal origin");
      states.push({...state,suite});
    }
  }
  return states;
}

function splitVisualStates(states,leadNames) {
  const wanted=new Set(leadNames),visualStates=[],pendingVisualStates=[];
  assert.equal(wanted.size,leadNames.length,"duplicate lead visual state");
  for(const state of states){
    if(wanted.delete(state.name))visualStates.push(state);
    else pendingVisualStates.push(state);
  }
  assert.equal(wanted.size,0,"unknown lead visual state: "+[...wanted].join(", "));
  return {visualStates,pendingVisualStates};
}

function structureDiff(expected,actual,tolerance=1) {
  const differences=[];
  function visit(a,b,keys){
    const key=keys.at(-1), label=keys.join(".");
    if(typeof a==="number"&&typeof b==="number"&&GEOMETRY.has(key)){
      if(Math.abs(a-b)>tolerance)differences.push(label+": "+a+" -> "+b);
    }else if(a&&b&&typeof a==="object"&&typeof b==="object"){
      if(Array.isArray(a)!==Array.isArray(b))differences.push(label+": type changed");
      const aa=Object.keys(a),bb=Object.keys(b);
      if(JSON.stringify(aa.sort())!==JSON.stringify(bb.sort()))differences.push(label+": keys changed");
      for(const name of aa)if(Object.hasOwn(b,name))visit(a[name],b[name],[...keys,name]);
    }else if(a!==b)differences.push(label+": "+JSON.stringify(a)+" -> "+JSON.stringify(b));
  }
  visit(expected,actual,[]);return differences;
}

// Browser-side Canvas comparison: every unequal RGBA pixel counts; components
// use four neighbours. A 24-pixel component is enough, regardless of total area.
async function comparePng(page,expected,actual) {
  return page.evaluate(async ([before,after])=>{
    const load=source=>new Promise((resolve,reject)=>{const img=new Image();img.onload=()=>resolve(img);img.onerror=()=>reject(new Error("Invalid PNG"));img.src=source;});
    const [a,b]=await Promise.all([load(before),load(after)]);
    const canvas=document.createElement("canvas");canvas.width=b.width;canvas.height=b.height;
    const ctx=canvas.getContext("2d",{willReadFrequently:true});ctx.drawImage(b,0,0);
    if(a.width!==b.width||a.height!==b.height)return {failed:true,dimensions:true,expected:[a.width,a.height],actual:[b.width,b.height],diff:canvas.toDataURL("image/png")};
    const right=ctx.getImageData(0,0,b.width,b.height);ctx.clearRect(0,0,b.width,b.height);ctx.drawImage(a,0,0);
    const left=ctx.getImageData(0,0,a.width,a.height), count=a.width*a.height, changed=new Uint8Array(count);let pixels=0,maxBlock=0;
    const diff=ctx.createImageData(a.width,a.height);
    for(let i=0;i<count;i++){
      const offset=i*4;
      if([0,1,2,3].some(k=>left.data[offset+k]!==right.data[offset+k])){changed[i]=1;pixels++;diff.data.set([255,0,80,255],offset);}
      else {const grey=Math.round((right.data[offset]+right.data[offset+1]+right.data[offset+2])/3);diff.data.set([grey,grey,grey,80],offset);}
    }
    const queue=new Int32Array(count);
    for(let start=0;start<count;start++)if(changed[start]){
      let head=0,tail=1;queue[0]=start;changed[start]=0;
      while(head<tail){const i=queue[head++],x=i%a.width;for(const next of [x?i-1:-1,x<a.width-1?i+1:-1,i-a.width,i+a.width])if(next>=0&&next<count&&changed[next]){changed[next]=0;queue[tail++]=next;}}
      maxBlock=Math.max(maxBlock,tail);
    }
    ctx.putImageData(diff,0,0);
    return {failed:pixels/count>.001||maxBlock>=24,pixels,fraction:pixels/count,maxBlock,diff:canvas.toDataURL("image/png")};
  },["data:image/png;base64,"+expected.toString("base64"),"data:image/png;base64,"+actual.toString("base64")]);
}

function deterministicInit({theme,language},review=(id,target,type,callback)=>callback){
    localStorage.setItem("rtk-theme",theme);localStorage.setItem("rtk-language",language);
    const streams=[];const Native=window.EventSource;
    if(Native)window.EventSource=class extends Native{constructor(...args){super(...args);streams.push(this);}};
    window.__visualFreeze=()=>streams.forEach(stream=>stream.close());
    const add=()=>{const link=document.createElement("link");link.rel="stylesheet";link.href="/__visual-determinism.css";link.dataset.visualDeterminism="true";document.documentElement.append(link);};
    // Top document only: a child frame, such as the native certificate's iframe probe, would request the stylesheet again.
    if(window===window.top){if(document.documentElement)add();else document.addEventListener("DOMContentLoaded",review("init-style",document,"DOMContentLoaded",add),{once:true});}

    window.__visualCsp=[];addEventListener("securitypolicyviolation",review("init-csp",window,"securitypolicyviolation",event=>window.__visualCsp.push({directive:event.violatedDirective,blocked:event.blockedURI})));
}

async function installDeterminism(page,{theme="light",language="de"}={}) {
  const pending=new Set();
  const requested=request=>pending.add(request),finished=request=>pending.delete(request);
  page.on("request",requested);page.on("requestfinished",finished);page.on("requestfailed",finished);
  NETWORK.set(page,{pending});
  await page.emulateMedia({reducedMotion:"reduce"});
  await page.clock.install({time:FIXED_TIME});
  await page.clock.setFixedTime(FIXED_TIME);
  const native=require("./visual-native-certificate");
  if(!await native.installInit(page,deterministicInit,{theme,language}))await page.addInitScript(deterministicInit,{theme,language});
}

async function freezeCapture(page,control={}) {
  await page.evaluate(async()=>{await document.fonts.ready;window.__visualFreeze?.();document.activeElement?.blur();});
  // Fixed Date.now means pauseAt(FIXED_TIME) pauses at the current timer
  // boundary with zero fast-forward. Startup timers ran normally until here.
  await page.clock.pauseAt(FIXED_TIME);
  const tracker=NETWORK.get(page);assert(tracker,"installDeterminism must precede capture");
  const expected=policy.expectedRequests(control);
  const deadline=Date.now()+5000;let quietSince=null;
  while(Date.now()<deadline){
    // A browser task barrier lets completed response bodies and promise chains
    // update the DOM before the capture boundary is declared settled.
    await page.evaluate(()=>Promise.resolve());
    if(tracker.pending.size===expected.size&&[...expected].every(request=>tracker.pending.has(request))){if(quietSince===null)quietSince=Date.now();if(Date.now()-quietSince>=40)break;}
    else quietSince=null;
    await new Promise(resolve=>setTimeout(resolve,10));
  }
  assert(quietSince!==null&&Date.now()-quietSince>=40,"Capture did not settle: in-flight network requests remain");
  policy.assertBoundary(tracker.pending,control);
  await page.evaluate(()=>window.scrollTo(0,0));
}

async function structureSnapshot(page,landmarks,audits,evidence) {
  const snapshot=await page.evaluate(({landmarks,audits})=>{
    const visible=el=>el.checkVisibility()&&el.getBoundingClientRect().width>0;
    const box=el=>{const r=el.getBoundingClientRect();return Object.fromEntries(["x","y","width","height"].map(k=>[k,Math.round(r[k]*100)/100]));};
    const describe=el=>{
      if(el.id)return "#"+el.id;
      if(el.hasAttribute("data-slot"))return el.getAttribute("data-slot");
      if(el.hasAttribute("data-visual-id"))return el.getAttribute("data-visual-id");
      const parts=[];for(let n=el;n&&n!==document.body;n=n.parentElement)parts.unshift(n.tagName.toLowerCase()+":nth-child("+(n.parentElement?[...n.parentElement.children].indexOf(n)+1:1)+")");return parts.join(">");
    };
    const boxes={};
    for(const selector of landmarks){const nodes=[...document.querySelectorAll(selector)].filter(visible);if(!nodes.length)throw new Error("Missing visible landmark: "+selector);boxes[selector]=nodes.map(box);}
    for(const el of document.querySelectorAll("[data-slot],header,main,nav,[role=banner],[role=main],[role=navigation]"))if(visible(el))boxes[describe(el)]=[box(el)];
    const roles=[];
    const targets=[...document.querySelectorAll("button,a,[role=button],summary,select,input:not([type=hidden])")].filter(visible).map(el=>({id:describe(el),...box(el)}));
    return {schema:1,viewport:{width:innerWidth,height:innerHeight},landmarks:boxes,roles,targets,audits};
  },{landmarks,audits});
  snapshot.roles=(evidence||await require("./visual-state-cues").extract(page)).roles;
  return snapshot;
}

function assertCueDifferences(snapshots) {
  const seen=new Map();
  const decode=cue=>{try{const value=JSON.parse(cue);if(value&&typeof value.text==="string"&&Array.isArray(value.shapes))return value;}catch{}return {text:cue,shapes:[],unknown:false,textUnknown:false};};
  // Source spelling is metadata, never sufficient evidence of a distinction.
  // A changed glyph union is usable only under the same actual paint model.
  const textDifference=(a,b)=>{
    const x=a.textPaint,y=b.textPaint,color=c=>Array.isArray(c)&&c.length===3&&c.every(v=>Number.isInteger(v)&&v>=0&&v<=255);
    const supported=p=>p?.model==='exact-monochrome-role-ink-v1'&&color(p.foreground)&&color(p.background)&&p.scale>0&&typeof p.mask==='string'&&p.mask.length>0;
    return !a.textUnknown&&!b.textUnknown&&a.text!==b.text&&supported(x)&&supported(y)&&x.scale===y.scale&&JSON.stringify(x.foreground)===JSON.stringify(y.foreground)&&JSON.stringify(x.background)===JSON.stringify(y.background)&&x.mask!==y.mask;
  };
  // Validate each snapshot before comparing or inserting any keyed evidence.
  for(const snapshot of snapshots){const ids=new Set();for(const role of snapshot.roles){assert(typeof role.id==='string'&&role.id.length&&!ids.has(role.id),'ambiguous state cue role identifier: '+JSON.stringify(role.id));ids.add(role.id);}}
  for(const snapshot of snapshots)for(const role of snapshot.roles){
    const key=role.id,values=seen.get(key)||new Map();
    for(const [state,cues] of values)for(const cue of cues){const a=decode(cue),b=decode(role.cue),text=textDifference(a,b),shape=!a.unknown&&!b.unknown&&Array.isArray(a.svgPaint)&&Array.isArray(b.svgPaint)&&a.svgPaint.every(s=>s.proved)&&b.svgPaint.every(s=>s.proved)&&JSON.stringify(a.svgPaint)===JSON.stringify(b.svgPaint)&&JSON.stringify(a.shapes)!==JSON.stringify(b.shapes)&&JSON.stringify(a.paintMasks)!==JSON.stringify(b.paintMasks);assert(state===role.state||text||shape,`${key}: states ${state}/${role.state} have identical visible cues or unresolved paint`);}
    // Repeated states may reveal different cues; none may erase a later
    // cross-state counterexample. Deduplicate only identical evidence.
    const cues=values.get(role.state)||new Set();cues.add(role.cue);values.set(role.state,cues);seen.set(key,values);
  }
}

const assertCaptureBoundary=(page,control)=>policy.assertBoundary(NETWORK.get(page).pending,control);
async function cleanupCapture(page,control={},cleanup){
  await policy.hostDeadline(async()=>{
    try{if(cleanup)await cleanup();}finally{for(const hold of control.heldRequests||[])await hold.abort();}
    if(NETWORK.has(page))await freezeCapture(page);
  },5000,"fixture cleanup");
}
module.exports={extractStateCues:require("./visual-state-cues").extract,createHeldRequest:policy.createHeldRequest,assertCaptureBoundary,cleanupCapture,WIDTHS,THEMES,LANGUAGES,FIXED_TIME,matrix,wantsPng,collectsPending,statesFor,comparesPixels,compareCase,collectStates,splitVisualStates,structureDiff,comparePng,installDeterminism,freezeCapture,structureSnapshot,assertCueDifferences};
