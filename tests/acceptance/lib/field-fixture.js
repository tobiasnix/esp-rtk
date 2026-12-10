// SPDX-License-Identifier: AGPL-3.0-only
// Field frame fixture (#112 L1a). Synthetic local.test requests only.
// Selector moves of the field frame (old -> new), kept here as the lane's mapping (review r5 finding 13):
//   .measure-layout -> .field-layout (A1)
//   nav link [data-route=stakeout] -> mode switch .field-modebar [role=radio] (A3)
//   .status-project b -> #view-title; .status-project button -> #view-title-action button; .status-project row -> project sheet (A4)
//   .status-setup -> .field-setup-summary (context row); the setup entry of a path -> #header-extra a[href="/#measure/setup"] (A4)
//   details.session-map summary -> section.session-map[data-field-map=session], always open (A5)
//   .field-context position row -> [data-field-position] (conditions disclosure); its storage row -> [data-field-capacity] .context-row (A6)
//   legacy app suites: tests/app_v2_acceptance.js opens details.conditions on mount (closed below 900 px since A6)
//   .recording-capacity -> [data-field-capacity]; .compact -> .capacity-message hidden / closed disclosure below 900 px (A6)
//   .measure-reminders -> .field-reminders; .measure-quality-head .gate-softened -> .conditions .gate-softened; .control-help -> gone (A6)
// FIELD_HOOK (suite "field" only, appended to the served app.js, never to src/ or app.js): the stakeout page shares the
// measure mount and a test stakeout provider polls /api/stakeout/live every second and reads /api/stakeout/progress once,
// both bound to its mode signal; it marks the lead with [data-test-provider] when that read answers while its mode lives.
const fs=require('fs'),{createMockBoard}=require('./mock-board');
const FIELD_HOOK='window.__fieldTest={registerFieldMode,VIEW_MOUNTS,mountField,store,onMeasureScreen,fieldMode};VIEW_MOUNTS.stakeout=VIEW_MOUNTS.measure;registerFieldMode({id:"stakeout",liveDemand:"stakeout",mount(ctx){const signal=ctx.signal,timer=setInterval(()=>api.json("/api/stakeout/live?project_id=p1",{signal}).catch(()=>{}),1000);signal.addEventListener("abort",()=>clearInterval(timer),{once:true});api.json("/api/stakeout/progress?project_id=p1",{signal}).then(()=>{if(!signal.aborted)ctx.lead.append(h("p",{"data-test-provider":"",textRaw:"Synthetic stakeout provider"}));},()=>{});}});';
const STREAM_DOUBLE=()=>{const stream=window.__fieldStream={instances:[],push(data){const s=this.instances[this.instances.length-1];for(const fn of s.listeners.live||[])fn({data:JSON.stringify(data)});}};window.EventSource=class{constructor(url){this.url=url;this.readyState=1;this.listeners={};stream.instances.push(this);}addEventListener(name,fn){(this.listeners[name]=this.listeners[name]||[]).push(fn);}close(){this.readyState=2;}};};
function held(){let release;const promise=new Promise(resolve=>{release=resolve;});return{promise,release};}
async function openField(browser,options={}){
 const html=fs.readFileSync(process.env.RTK_APP_HTML,'utf8'),mock=options.mock||createMockBoard({html}),context=await browser.newContext({viewport:{width:options.width||390,height:options.height||844}}),page=await context.newPage(),errors=[],requests=[],open={},holds={};
 page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{const url=new URL(r.url());requests.push({path:url.pathname,search:url.search,method:r.method(),at:Date.now()});open[url.pathname]=(open[url.pathname]||0)+1;open.max=Object.assign(open.max||{},{[url.pathname]:Math.max((open.max||{})[url.pathname]||0,open[url.pathname])});});
 const done=r=>{const path=new URL(r.url()).pathname;open[path]=Math.max(0,(open[path]||0)-1);};page.on('requestfinished',done);page.on('requestfailed',done);
 await context.addInitScript(language=>localStorage.setItem('rtk-language',language),options.language||'en');
 if(options.stream)await context.addInitScript(STREAM_DOUBLE);
 await page.route('http://local.test/**',route=>{const path=new URL(route.request().url()).pathname;if(path==='/app.js'&&options.hook)return route.fulfill({contentType:'application/javascript',body:fs.readFileSync('app.js','utf8').replace(/\}\)\(\);\n$/,FIELD_HOOK+'\n})();\n')});return mock.fixture(route);});
 // Own holds in front of the board (later routes run first): holds[path] = held() keeps the next answer until released.
 for(const path of ['/api/stakeout/live','/api/stakeout/progress','/api/ui/live'])await page.route('http://local.test'+path+'*',async route=>{const hold=holds[path];if(hold){delete holds[path];hold.arrived=true;if(hold.body){const body=hold.body();await hold.promise;return route.fulfill({contentType:'application/json',body:JSON.stringify(body)}).catch(()=>{});}await hold.promise;}if(path.startsWith('/api/stakeout'))return route.fulfill({contentType:'application/json',body:JSON.stringify(path.endsWith('/live')?{fix_seq:1}:{sets:[]})}).catch(()=>{});return route.fallback();});
 if(options.before)await options.before({page,mock,context});
 await page.goto('http://local.test/#'+(options.route||'measure'));await page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');
 return{page,mock,context,errors,requests,open,holds,held,close:()=>context.close()};
}
// The mode switch: tap the option and wait until the frame shows the mode (or the given route for a bridge).
async function chooseMode(page,label){await page.locator('.field-modebar .kit-segmented button',{hasText:label}).click();}
async function waitMode(page,mode){await page.waitForFunction(m=>document.querySelector('.field-layout')?.dataset.fieldMode===m,mode);}
module.exports={openField,chooseMode,waitMode,FIELD_HOOK};
