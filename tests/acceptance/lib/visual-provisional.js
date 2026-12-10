// SPDX-License-Identifier: AGPL-3.0-only
// Harness policy only. No application/reference approval is granted here.
const assert=require('assert'),fs=require('fs'),path=require('path'),crypto=require('crypto'),cp=require('child_process');
const HELD=new WeakMap();
const CSS_PATH='/__visual-determinism.css';
const CSS='*,*::before,*::after{animation:none!important;transition:none!important;scroll-behavior:auto!important;caret-color:transparent!important}html[data-visual-grayscale]{filter:grayscale(1)!important}';
const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const hostDeadline=async(work,ms=5000,label='cleanup')=>{let timer;try{return await Promise.race([Promise.resolve().then(work),new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error(label+' exceeded host deadline')),ms);})]);}finally{clearTimeout(timer);}};
function createHeldRequest(owner,{method,path:requestPath,count=1}){
  assert(owner&&typeof owner==='object','held request requires fixture owner identity');
  assert(/^[A-Z]+$/.test(method)&&requestPath.startsWith('/')&&!requestPath.startsWith('//')&&count===1,'exact one-shot method/path/count required');
  let arrive,finish;
  const data={owner,method,path:requestPath,count,requests:[],active:true,frozen:true,route:null,settled:false};
  const handle={arrived:new Promise(resolve=>{arrive=resolve;}),
    capture(route){
      const request=route.request(),url=new URL(request.url());
      data.requests.push(request);
      assert(data.active&&data.frozen&&!data.route,'duplicate or retired held request');
      assert.equal(request.method(),method);assert.equal(url.pathname+url.search,requestPath);
      data.route=route;arrive(request);return new Promise(resolve=>{finish=resolve;});
    },
    retire(){data.active=false;},
    async release(response){assert(data.route&&!data.settled,'held request missing or already settled');data.frozen=false;try{await data.route.fulfill(response);data.settled=true;}finally{finish?.();}},
    async abort(){data.active=false;data.frozen=false;try{if(data.route&&!data.settled){await data.route.abort('aborted');data.settled=true;}}finally{finish?.();}},
  };
  HELD.set(handle,data);return Object.freeze(handle);
}
function expectedRequests(control={}){
  const expected=new Set();
  for(const handle of control.heldRequests||[]){
    const data=HELD.get(handle);assert(data,'unrecognized held request handle');
    assert(data.owner===control.owner,'wrong fixture owner');assert(data.active&&data.frozen,'retired or unfrozen producer');
    assert.equal(data.requests.length,data.count,'missing/duplicate held request');
    for(const request of data.requests){assert(!expected.has(request),'duplicate request identity');expected.add(request);}
  }
  return expected;
}
function assertBoundary(pending,control={}){
  const expected=expectedRequests(control);
  assert.equal(pending.size,expected.size,'unexpected or missing pending request');
  for(const request of expected)assert(pending.has(request),'expected concrete request is not pending');
}
function productionCsp(root){
  // Read the literal rather than importing MicroPython's server on the host.
  const source=fs.readFileSync(path.join(root,'web.py'),'utf8');
  const match=source.match(/CONTENT_SECURITY_POLICY = \(([\s\S]*?)\)\n/);assert(match,'production CSP literal missing');
  return [...match[1].matchAll(/"([^"\n]*)"/g)].map(match=>match[1]).join('');
}
async function routeLocal(page,mock,{origin,csp,errors}){
  await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url());
    if(url.origin!==origin){errors.push('nonlocal request: '+request.url());return route.abort('blockedbyclient');}
    if(url.pathname===CSS_PATH){assert.equal(url.search,'');return route.fulfill(require('./visual-native-certificate').serve(page,route,{contentType:'text/css',body:CSS}));}
    const proxy=new Proxy(route,{get(target,key){
      if(key==='fulfill')return options=>target.fulfill(require('./visual-native-certificate').serve(page,target,{...options,headers:{...options.headers,'Content-Security-Policy':csp}}));
      const value=Reflect.get(target,key);return typeof value==='function'?value.bind(target):value;
    }});
    try{return await mock.fixture(proxy);}catch(error){errors.push("fixture route: "+error.message);await route.abort("failed").catch(()=>{});}
  });
}
function loadManifest(mode,options={},env=process.env,root=path.resolve(__dirname,'../../..')){
  if(options.manifest&&typeof options.manifest!=='string')return options.manifest;
  const explicit=options.manifest||env.RTK_VISUAL_MANIFEST;
  if(!explicit&&mode!=='final')return null;
  const file=explicit||path.join(root,'tests/visual/manifest.json');
  try{return JSON.parse(fs.readFileSync(file,'utf8'));}
  catch(error){
    if(!explicit&&error.code==='ENOENT')return null;
    throw new Error('visual manifest unreadable: '+file,{cause:error});
  }
}
function validateCoverage(states,manifest){
  assert(states.length,'final visual coverage must not be empty');
  assert(manifest&&manifest.approved===true&&manifest.review&&manifest.fontDecision&&manifest.source,'reviewed coverage and font/source pins required');
  const actual=states.map(state=>state.suite+'/'+state.name).sort();
  assert.deepStrictEqual([...new Set(manifest.targets)].sort(),actual,'incomplete/unapproved canonical targets');
  assert(Array.isArray(manifest.cases)&&manifest.cases.length,'required case mappings missing');
  assert(Array.isArray(manifest.requiredScreens)&&manifest.requiredScreens.length,'required screens missing');
  assert(Array.isArray(manifest.requiredCases)&&manifest.requiredCases.length,'required cases missing');
  for(const item of manifest.cases){assert(item.id&&item.screen&&item.behavior&&manifest.targets.includes(item.target),'unmapped required case');if(item.id!==item.target)assert(item.equivalenceReview,'equivalence review required');}
  assert.deepStrictEqual([...new Set(manifest.requiredCases)].sort(),manifest.cases.map(item=>item.id).sort(),'incomplete required case coverage');
  assert.deepStrictEqual([...new Set(manifest.requiredScreens)].sort(),[...new Set(manifest.cases.map(item=>item.screen))].sort(),'incomplete required screens');
}
function environmentPins(root,states,manifest){
  const command=(cmd,args)=>{try{return cp.execFileSync(cmd,args,{cwd:root,encoding:'utf8',stdio:['ignore','pipe','ignore']}).trim();}catch{return null;}};
  const files=[...new Set(states.map(state=>'tests/acceptance/'+state.suite+'.js').concat(fs.readdirSync(path.join(root,'tests/acceptance/lib')).filter(file=>file.endsWith('.js')).map(file=>'tests/acceptance/lib/'+file)))].sort();
  const harnessFiles=['../90-visual.js','visual.js','visual-provisional.js','visual-held-checks.js','visual-synthetic.js','visual-focus-geometry.js','visual-modal-overlap.js','audits.js'];
  const fontFiles=(command('fc-list',['--format','%{file}\n'])||'').split('\n').filter(Boolean).sort();
  return {source:command('git',['rev-parse','HEAD']),dirty:command('git',['status','--porcelain']),manifestSha256:hash(JSON.stringify(manifest||states.map(({suite,name})=>({suite,name})))),sourcePins:['ui.py','web.py','app.js','app.css'].filter(file=>fs.existsSync(path.join(root,file))).map(file=>({file,sha256:hash(fs.readFileSync(path.join(root,file)))})),pinnedExecutionVerified:false,harnessPins:harnessFiles.map(file=>({file,sha256:hash(fs.readFileSync(path.join(__dirname,file)))})),descriptorPins:files.map(file=>({file,sha256:hash(fs.readFileSync(path.join(root,file)))})),node:process.version,playwright:require('playwright/package.json').version,os:fs.readFileSync('/etc/os-release','utf8'),image:process.env.RTK_VISUAL_IMAGE||null,fontDecision:'unresolved: provisional current system stack',fontFiles:[...new Set(fontFiles)].map(file=>({file,sha256:hash(fs.readFileSync(file))})),fontPackages:command('dpkg-query',['-W','fontconfig','libfontconfig1','fonts-*'])};
}
async function headerEvidence(page){
  return page.evaluate(()=>{
    const header=document.querySelector('.app-header'),findings=[];
    if(!header)return {findings,header:null,parts:[]};
    const box=el=>{const r=el.getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,right:r.right,bottom:r.bottom};};
    const parts=[...header.querySelectorAll('#view-title,#view-kicker,#view-back,#live-state,#sign-out')].filter(el=>el.checkVisibility()&&el.getBoundingClientRect().width>0).map(el=>{
      const range=document.createRange();range.selectNodeContents(el);
      const result={id:el.id,text:el.textContent,box:box(el),lines:[...range.getClientRects()].map(r=>({x:r.x,y:r.y,width:r.width,height:r.height}))};
      if(el.matches('button,a')&&(result.box.width<47.5||result.box.height<47.5))findings.push([el.id,'header control below 47.5px']);
      if(el.id==='view-title'&&(el.scrollWidth>el.clientWidth+1||el.scrollHeight>el.clientHeight+1))findings.push([el.id,'title clipped']);
      if(result.box.x<-.5||result.box.right>innerWidth+.5||result.box.y<-.5||result.box.bottom>innerHeight+.5)findings.push([el.id,'header outside viewport']);
      return result;
    });
    for(let i=0;i<parts.length;i++)for(const b of parts.slice(i+1)){const a=parts[i];if(Math.min(a.box.right,b.box.right)-Math.max(a.box.x,b.box.x)>.5&&Math.min(a.box.bottom,b.box.bottom)-Math.max(a.box.y,b.box.y)>.5)findings.push([a.id,b.id,'header overlap']);}
    return {findings,header:box(header),parts};
  });
}
module.exports={headerEvidence,CSS_PATH,CSS,createHeldRequest,expectedRequests,assertBoundary,hostDeadline,productionCsp,routeLocal,loadManifest,validateCoverage,environmentPins,hash};
