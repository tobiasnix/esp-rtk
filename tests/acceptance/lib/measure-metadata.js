// SPDX-License-Identifier: AGPL-3.0-only
// #112 B3 (K2): the last point card [data-field-last] (class .status-last kept) shows the live candidate only; it never reads
// /api/tracking?view=progress, whatever the owner does (project, boot, route, hidden, offline, restart hold, a running write).
const assert=require('assert'),{createMockBoard}=require('./mock-board'),{state,fixture}=require('./measure-fixture');
async function metadata(browser,html){for(const mode of ['valid','project','boot','route','hidden','offline','write','hold']){
 const mock=fixture(createMockBoard({html})),page=await browser.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));state(mock,'ready');mock.live.system={...mock.live.system,boot_id:'boot1'};const candidate={kind:'asset',feature_id:'a1',line_id:null,index:null,record_order:1,inventory_epoch:'a1b2c3d4',label:'Stored point',quality:{f:4,h:.1,v:.2,n:5,r:5,a:true}};mock.live.undo_candidate=candidate;let requests=0;await page.route('http://local.test/**',mock.fixture);await page.route('**/api/tracking?view=progress',async route=>{requests++;try{await route.fulfill({contentType:'application/json',body:JSON.stringify({undo_candidate_detail:{...candidate,object_type:'tree',age_sec:4}})});}catch(_){}});
 try{await page.goto('http://local.test/#measure');await page.waitForSelector('[data-field-last]:not([hidden])');assert((await page.locator('[data-field-last]').innerText()).includes('Stored point'));mock.blockLive();
 if(mode==='project'||mode==='boot'){if(mode==='project')mock.live.active_project={...mock.live.active_project,id:'p2',name:'Other project'};else mock.live.system.boot_id='boot2';mock.live.current_fix.fix_seq++;await page.evaluate(packet=>__measureTest.feed(packet),mock.servedLive());}
 if(mode==='route'){await page.evaluate(()=>location.hash='projects');await page.waitForSelector('.project-list');}
 if(mode==='hidden')await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'));});
 if(mode==='offline')await page.evaluate(()=>{Object.defineProperty(navigator,'onLine',{configurable:true,get:()=>false});dispatchEvent(new Event('offline'));});
 if(mode==='hold')await page.evaluate(()=>__measureTest.hold());
 let writeHold;if(mode==='write'){writeHold=mock.holdNext((path,method)=>path==='/api/tracking'&&method==='POST');await page.locator('[data-action="object-point"]').click();await page.locator('dialog.asset-sheet button[type=submit]').click();await writeHold.arrived;}
 if(mode==='valid'){await page.locator('.field-setup-summary').first().focus();await page.evaluate(()=>{window.__metadataFocus=document.activeElement;window.__metadataScroll=scrollY;});mock.live.current_fix.fix_seq++;await page.evaluate(packet=>__measureTest.feed(packet),mock.servedLive());await page.waitForTimeout(40);assert(await page.evaluate(()=>document.activeElement===__metadataFocus&&scrollY===__metadataScroll),'a packet retains operator focus and scroll');}
 await page.waitForTimeout(40);assert(!await page.locator('body').innerText().then(t=>t.includes('Tree')),mode+' no detail metadata in visible UI');assert.equal(requests,mode==='write'?1:0,mode+' no detail read (a running write keeps its own measurement progress read)');if(writeHold)writeHold.release();assert.deepStrictEqual(errors,[]);console.log('measure-metadata='+mode+' noDetailRead');
 }finally{mock.releaseLive();await page.close();}
}}
module.exports={metadata};
