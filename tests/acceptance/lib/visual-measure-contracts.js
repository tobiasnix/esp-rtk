// SPDX-License-Identifier: AGPL-3.0-only
// Focused registration/import contract; native semantic negatives live in the probe receipt.
const assert=require('assert'),path=require('path'),Module=require('module');
function main(){
 const root=path.join(__dirname,'..'),original=Module._load,mockBoard=require('./mock-board'),makeMock=mockBoard.createMockBoard;let launched=false;
 mockBoard.createMockBoard=()=>{throw Error('descriptor created a hidden mock instead of accepting its supplied mock');};
 Module._load=function(name,...args){if(name==='playwright')return{chromium:{launch(){launched=true;throw Error('browser during descriptor import');}}};return original.call(this,name,...args);};
 let suites;
 try{suites=['20-kit','40-measuring','50-measure','52-why','76-field-setup'].map(name=>({name,exports:require(path.join(root,name))}));}finally{Module._load=original;mockBoard.createMockBoard=makeMock;}
 assert(!launched,'descriptor collection remains import-safe');
 const all=suites.flatMap(s=>{assert.deepEqual(s.exports.visualStates,[],'final activation stays off: '+s.name);return s.exports.pendingVisualStates;});
 const expected=[...['catalogue','sheet','confirm','sheet-blocked'].map(n=>'kit.'+n),...[...Object.keys(require('./measuring-fixture').reports),'refused'].map(n=>'measuring.'+n),...require('./measure-fixture').states.map(n=>'measure.'+n.replaceAll('_','-')),...require('./why-fixture').names.flatMap(n=>['57','0'].map(v=>'why.'+n+'.'+v)),...['empty','current','two-deviations','single','five','ten','quality','invalid','saving','refused','suggestion','dirty'].map(n=>'setup.'+n)];
 assert.equal(expected.length,82,'original logical seed contract');
 assert.equal(new Set(all.map(s=>s.name)).size,all.length,'globally unique descriptor identities');
 for(const name of expected)assert(all.some(s=>s.name===name),'original seed remains traceable: '+name);
 for(const s of all){assert.equal(typeof s.fixture,'function');assert.equal(typeof s.assertState,'function','semantic proof required for '+s.name);assert.equal(typeof s.cleanup,'function');assert(s.landmarks.length);assert(s.coverage.issue&&s.coverage.screens.length&&s.coverage.behavior);assert.equal(s.coverage.referenceEligible,false);if(s.coverage.equivalenceCandidate)assert(s.coverage.equivalenceReview.includes('unapproved'),'no implicit reference equivalence approval');}
 // A factory captured during import would throw here if the optional supplied
 // mock adapter accidentally created a second mock. No request/browser is needed.
 const setup=suites.find(s=>s.name==='76-field-setup').exports,mock=makeMock({html:'unused in this transport-only contract'}),adapted=setup.fixture(null,mock);
 assert.strictEqual(adapted.mock,mock,'setup controller transport uses the exact supplied mock');
 const v=require('./visual'),held=v.createHeldRequest,calls=[];
 v.createHeldRequest=(owner,spec)=>{calls.push({owner,spec});return{arrived:Promise.resolve(),capture(){throw Error('contract test cannot perform requests');}};};
 try{const control=all.find(s=>s.name==='setup.saving').fixture(makeMock({html:''}),{language:'de',theme:'light',width:390});assert.equal(calls.length,1);assert.strictEqual(calls[0].owner,control.owner);assert.deepEqual(calls[0].spec,{method:'PUT',path:'/api/field-setup',count:1});assert.equal(control.heldRequests.length,1);}finally{if(held)v.createHeldRequest=held;else delete v.createHeldRequest;}
 console.log('visual-measure-contracts=ok original-seeds=82 pending='+all.length+' active=0');return all;
}
async function lateOwner(browser,{visual,routeLocal,csp,html}){
 const board=require('./mock-board'),state=require('../76-field-setup').pendingVisualStates.find(s=>s.name==='setup.saving'),mock=board.createMockBoard({html}),variant={width:390,theme:'light',language:'de'},control=state.fixture(mock,variant),page=await browser.newPage({viewport:{width:390,height:900}}),errors=[];
 page.setDefaultTimeout(4000);page.on('pageerror',e=>errors.push(e.message));
 try{
  await visual.installDeterminism(page,variant);await routeLocal(page,mock,{origin:'http://local.test',csp,errors});await page.goto('http://local.test/#measure/setup');await page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');await state.prepare(page,variant,control);await state.assertState(page,variant,control);await visual.freezeCapture(page,control);
  await state.cleanup(page,variant,control);control.hold.retire();
  await page.evaluate(()=>location.hash='device/display');await page.waitForSelector('.settings-layout');await page.evaluate(()=>location.hash='measure/setup');await page.waitForSelector('.field-setup-layout');
  await page.locator('[name=reference_frame]').fill('Successor draft');await page.locator('[name=antenna_height_m]').fill('2,75');await page.evaluate(()=>globalThis.__successorInput=document.querySelector('[name=reference_frame]'));
  await control.hold.release({contentType:'application/json',body:JSON.stringify({values:{antenna_height_m:1.25,reference_frame:'Retired write',reference_frame_epoch:'2010.0'}})});
  await page.waitForFunction(()=>!globalThis.__visualSetupOwner.pendingWrite);
  assert.equal(await page.locator('[name=reference_frame]').inputValue(),'Successor draft','retired response cannot repaint successor draft');assert.equal(await page.locator('[name=antenna_height_m]').inputValue(),'2,75');assert(await page.evaluate(()=>document.querySelector('[name=reference_frame]')===__successorInput&&__setupTest.owner()!==globalThis.__visualSetupOwner),'exact successor native input/owner retained');assert.deepEqual(errors,[]);
  return{retiredOwner:true,lateSuccessfulResponse:true,successorDraftPreserved:true,globalAcknowledgement:'existing lifetime contract permits command-result feedback'};
 }finally{await visual.cleanupCapture(page,control,()=>state.cleanup(page,variant,control));await page.close();}
}
if(require.main===module)main();module.exports={main,lateOwner};
