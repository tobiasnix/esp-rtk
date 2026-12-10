// SPDX-License-Identifier: AGPL-3.0-only
// Bounded test-served adapter for exactly one actual constructor family: the NTRIP field group.
// #113 B1 retired the six-readout stakeout quality bar and its guide owner; that certificate family is gone, not retargeted.
const assert=require('assert'),fs=require('fs'),path=require('path'),crypto=require('crypto'),cp=require('child_process');
const {unique}=require('./visual-other-contract'),{bootstrap}=require('./visual-native-certificate-runtime');
const CONTEXTS=new WeakMap(),PAGES=new WeakMap(),CONTROLS=new WeakMap(),hash=value=>crypto.createHash('sha256').update(value).digest('hex');
const hooks=require('./visual-native-certificate-hooks.json');
const root=path.resolve(__dirname,'../../..');
function verifyPins(){
  // One {path, sha256} record per line: integrity digests, not credentials (export gate and secret scanners read key names).
  const pins=Object.fromEntries(JSON.parse(fs.readFileSync(path.join(__dirname,'visual-native-certificate-pins.json'),'utf8')).map(({path,sha256})=>[path,sha256]));
  for(const [file,sha256] of Object.entries(pins)){const absolute=file.startsWith('@playwright-core/')?path.join(path.dirname(require.resolve('playwright-core/package.json')),file.slice(17)):path.join(root,file);assert.equal(hash(fs.readFileSync(absolute)),sha256,'native certificate frozen dependency: '+file);}
  return pins;
}
function replacement(source,anchor,after,id,receipt){
  const preimage=hash(source);source=unique(source,anchor,after);
  receipt.push({id,count:1,anchorSha256:hash(anchor),replacementSha256:hash(after),preimage,postimage:hash(source)});return source;
}
function instrument(source,kind,receipt=[]){
  const put=(anchor,after,id)=>{source=replacement(source,anchor,after,id,receipt);};
  if(kind==='app'){
    put('(()=>{"use strict";','(()=>{"use strict";const __native=globalThis.__nativeCertificateApp();','consume-app-bridge');
    put('globalThis.__visualOtherOwner=','__native.owner(()=>activeController,()=>currentRoute().path,main);globalThis.__visualOtherOwner=','capture-route-owner');
    const fields='h("legend",{class:"visually-hidden",textRaw:tr("ui.guided_fields_legend")}),wifi,ntrip);';
    put(fields,fields+'__native.captureGroup(fields,form,form.configFields.map(field=>field.input),scan,more,fallback);','capture-config-constructor');
  }else put('  "use strict";','  "use strict";const __nativeI18n=globalThis.__nativeCertificateI18n();','consume-i18n-bridge');
  for(const hook of hooks)if((hook.file==='i18n.js')===(kind==='i18n'))put(hook.anchor,hook.replacement,hook.id);
  return source;
}
async function createContext(browser,options,stateName){
  if(stateName&&stateName!=='ntrip.trial')return browser.newContext(options);
  const context=await browser.newContext(options);CONTEXTS.set(context,{options,chromium:browser.version()});
  context.addInitScript=async()=>{throw Error('unobserved context init rejected by native fixture owner');};
  return context;
}
async function poll(page,predicate,arg,timeout=5000){
  assert(typeof predicate==='function'&&Number.isFinite(timeout)&&timeout>0&&timeout<=5000,'bounded native predicate wait');
  const end=Date.now()+timeout;
  do{const value=await page.evaluate(predicate,arg);if(value)return value;if(Date.now()>=end)break;await new Promise(resolve=>setTimeout(resolve,16));}while(!page.isClosed());
  throw Error('native observed predicate exceeded original '+timeout+' ms deadline');
}
async function prepare(page,state,control,html){
  if(state.name!=='ntrip.trial')return false;
  assert(!state.init&&!control.init,'unreviewed fixture init');assert(!PAGES.has(page),'fresh native fixture page required');
  assert(CONTEXTS.has(page.context())&&page.context().pages().length===1,'owned fresh one-realm native fixture context required');
  const appHtml=cp.execFileSync('python3',['-c','import ui;print(ui.APP_V2,end="")'],{cwd:root,encoding:'utf8'});assert.equal(html,appHtml,'native HTML exact production shell');
  cp.execFileSync('python3',['-c','import push,pathlib;root=".";assert push.render_app_js(root)==pathlib.Path("app.js").read_bytes();assert push.render_app_css(root)==pathlib.Path("app.css").read_bytes();assert push.render_i18n_js(root)==pathlib.Path("i18n.js").read_bytes()'],{cwd:root});
  const pins=verifyPins(),receipt=[],profile=CONTEXTS.get(page.context());
  assert.equal(profile.chromium,'151.0.7922.34','pinned Chromium profile');assert.equal(require('playwright-core/package.json').version,'1.62.1');assert.equal(profile.options.serviceWorkers,'block');
  // These two descriptors ignore returned handles. Keep their same observed
  // predicates/deadlines without installing Playwright's main-world listeners.
  page.waitForFunction=(predicate,arg,options={})=>poll(page,predicate,arg,options.timeout??5000);
  page.waitForSelector=(selector,options={})=>{assert(!options.state||options.state==='visible','bounded native visible wait');return poll(page,selector=>{const nodes=document.querySelectorAll(selector);return nodes.length===1&&nodes[0].checkVisibility()&&nodes[0].getBoundingClientRect().width>0;},selector,options.timeout??5000);};
  let preimage;
  // Freeze the existing descriptor + bindOwner exact served-copy path before
  // enabling our hook. Actual network fulfillment must reproduce these bytes.
  const request={url:()=> 'http://local.test/app.js',method:()=> 'GET',postData:()=>null,headers:()=>({})};
  await control.mock.fixture({request:()=>request,fulfill:options=>{assert.equal(typeof options.body,'string');preimage=options.body;}});
  assert(preimage,'native bundled fixture preimage missing');
  // A frozen but caller-supplied body is not execution provenance. Recreate
  // the exact registered descriptor from pinned modules and compare its full
  // existing served-copy output before adding our reviewed replacements.
  const canonical=require('../80-ntrip').pendingVisualStates.find(item=>item.name===state.name);
  for(const key of ['fixture','prepare','assertState','ready','route'])assert.strictEqual(state[key],canonical[key],'native registered descriptor identity: '+key);
  const canonicalMock=require('./mock-board').createMockBoard({html});await canonical.fixture(canonicalMock);let expected;
  await canonicalMock.fixture({request:()=>request,fulfill:options=>{expected=options.body;}});
  assert.equal(hash(preimage),hash(expected),'native exact registered descriptor source closure');
  const app=instrument(preimage,'app',receipt),i18nPreimage=fs.readFileSync(path.join(root,'i18n.js'),'utf8'),i18n=instrument(i18nPreimage,'i18n',receipt);
  const record={pins,receipt,preimage,app,i18nPreimage,i18n,html,requests:new Map(),sources:[],valid:true,init:false,verifier:null,name:state.name,profile};
  page.on('frameattached',()=>{record.valid=false;record.invalidReason='frame attached';});page.on('worker',()=>{record.valid=false;record.invalidReason='worker';});
  page.context().on('page',()=>{record.valid=false;record.invalidReason='new page';});page.context().on('serviceworker',()=>{record.valid=false;record.invalidReason='service worker';});
  record.navigations=[];page.on('framenavigated',frame=>{record.navigations.push(frame.url());if(frame!==page.mainFrame()||record.verifier||frame.url()!=='http://local.test/#'+state.route){record.valid=false;record.invalidReason='navigation '+frame.url();}});
  record.addInit=page.addInitScript.bind(page);
  page.addInitScript=async()=>{record.valid=false;throw Error("unregistered page init rejected");};
  CONTROLS.set(control,record);PAGES.set(page,record);
  return true;
}
function transform(control,source){const record=CONTROLS.get(control);if(!record)return source;assert.equal(hash(source),hash(record.preimage),'native app exact fixture preimage');return record.app;}
async function installInit(page,deterministic,variant){
  const record=PAGES.get(page);if(!record)return false;
  assert(!record.init,'native init installed once');record.init=true;
  const source='(()=>{const review=('+bootstrap.toString()+')();('+deterministic.toString()+')('+JSON.stringify(variant)+',review);})();';
  record.initSha256=hash(source);
  await record.addInit({content:source});return true;
}
function serve(page,route,options){
  const record=PAGES.get(page);if(!record)return options;
  const request=route.request(),url=new URL(request.url()),type=request.resourceType();
  const executable=['document','script','stylesheet','font','worker'].includes(type);
  if(!executable)return options;
  try{
    assert(record.init&&url.origin==='http://local.test','native served origin/init');
    const key=url.pathname,body=options.body;assert(typeof body==='string'||Buffer.isBuffer(body),'native served body required');
    const count=(record.requests.get(key)||0)+1;record.requests.set(key,count);assert.equal(count,1,'native dependency requested twice: '+key);
    let expected;
    if(type==='document'){assert.equal(key,'/');assert.equal(options.headers?.['Content-Security-Policy'],require('./visual-provisional').productionCsp(root),'exact native CSP');expected=record.html;}
    else if(type==='script'){
      assert(['/app.js','/i18n.js'].includes(key),'unregistered native script');
      expected=key==='/app.js'?record.app:record.i18nPreimage;
      if(key==='/i18n.js')options={...options,body:record.i18n};
    }else if(type==='stylesheet'){
      assert(['/app.css','/__visual-determinism.css'].includes(key),'unregistered native stylesheet');
      expected=key==='/app.css'?fs.readFileSync(path.join(root,'app.css')):require('./visual-provisional').CSS;
    }else if(type==='font'){
      assert(Object.hasOwn(record.pins,key.slice(1)),'unregistered native font');expected=fs.readFileSync(path.join(root,key));
    }else throw Error('unregistered native worker/realm');
    assert.equal(hash(body),hash(expected),'native actual served bytes: '+key);
    record.sources.push({path:key,type,preimage:hash(body),postimage:hash(options.body)});
    return options;
  }catch(error){record.valid=false;record.invalidReason=error.message;throw error;}
}
async function seal(page){
  const record=PAGES.get(page);if(!record)return;
  assert(record.valid&&record.init&&!record.verifier,'native closure not sealable: '+record.invalidReason);verifyPins();
  for(const key of ['/','/app.js','/i18n.js','/app.css','/__visual-determinism.css'])assert.equal(record.requests.get(key),1,'native dependency missing: '+key);
  record.verifier=await page.evaluateHandle(()=>globalThis.__nativeCertificateAudit()());
  const rows=await inspect(page);assert.equal(rows.length,1,'exact native constructor count');
  assert(rows.every(row=>row.reason===null),'native producer certificate: '+JSON.stringify(rows));
}
function verifier(page){const record=PAGES.get(page);return record?.valid?record.verifier:null;}
async function inspect(page){const handle=verifier(page);return handle?await page.evaluate(check=>check.inspect(),handle):[];}
function evidence(page){const record=PAGES.get(page);return record?{name:record.name,pinnedExecutionVerified:!!record.verifier&&record.valid,nativePositivesApproved:false,profile:record.profile,navigations:record.navigations,trustBoundary:'Application main realm under exact served/init closure. Pinned Playwright utility realm is the trusted measurement platform; its known global-check/hit-target listeners are outside this certificate claim. This does not prove zero DOM listeners across arbitrary automation realms.',pins:record.pins,replacements:record.receipt,initSha256:record.initSha256,sources:record.sources,referenceEligible:false,scope:'current boundary applicability only; no general callback harmlessness or whole-program passivity'}:null;}
module.exports={createContext,prepare,installInit,transform,serve,seal,verifier,inspect,evidence,verifyPins,instrument};
