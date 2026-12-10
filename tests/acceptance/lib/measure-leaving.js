// SPDX-License-Identifier: AGPL-3.0-only
// #112 B3 (K2): the last point card reads no details (/api/tracking?view=progress), so there is no late metadata to block when the
// document is left; the card shows the live candidate and leaving starts no read for a new one.
const assert=require('assert'),{createMockBoard}=require('./mock-board'),{state,fixture}=require('./measure-fixture');
async function leaving(browser,html){const mock=fixture(createMockBoard({html})),page=await browser.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));state(mock,'ready');const candidate={kind:'asset',feature_id:'a1',index:null,line_id:null,record_order:1,inventory_epoch:'a1b2c3d4',label:'Persisted',quality:{f:4,h:.1,v:.2,n:5,r:5,a:true}};mock.live.undo_candidate=candidate;let requests=0;await page.route('http://local.test/**',mock.fixture);await page.route('**/api/tracking?view=progress',async route=>{requests++;try{await route.fulfill({contentType:'application/json',body:JSON.stringify({undo_candidate_detail:{...candidate,object_type:'tree',age_sec:4}})});}catch(_){}});
 try{await page.goto('http://local.test/#measure');await page.waitForSelector('[data-field-last]:not([hidden])');await page.waitForTimeout(300);assert((await page.locator('[data-field-last]').innerText()).includes('Persisted'));assert.equal(requests,0,'the card reads no details');
  await page.evaluate(()=>__measureTest.leave(true));mock.live.undo_candidate={...candidate,feature_id:'a2',record_order:2};mock.live.current_fix.fix_seq++;await page.evaluate(packet=>__measureTest.feed(packet),mock.servedLive());await page.waitForTimeout(30);
  assert.equal(requests,0,'leavingDocument starts no metadata read for a new candidate');assert(!(await page.locator('[data-field-last]').innerText()).includes('Tree'));assert.deepStrictEqual(errors,[]);console.log('measure-leaving=noDetailRead');
 }finally{await page.close();}}
module.exports={leaving};
