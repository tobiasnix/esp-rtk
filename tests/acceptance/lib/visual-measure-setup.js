// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),visual=require('./visual'),common=require('./visual-measure-common');
const SEEDS=['empty','current','two-deviations','single','five','ten','quality','invalid','saving','refused','suggestion','dirty'];
const EXTRA=['saved','rules','rules-edit','rules-reset-confirm','dirty-counter'];
// T2.1: the save bar exists only while the field setup has changes (or its save runs).
const BAR_STATES=['invalid','saving','refused','dirty','dirty-counter'];
function states(adapt){return[...SEEDS,...EXTRA].map(name=>({
 name:'setup.'+name,route:name.startsWith('rules')?'measure/setup/rules':'measure/setup',
 landmarks:name.startsWith('rules')?['.field-setup-layout [data-card=gate]',...(name==='rules'?[]:['dialog[open]'])]:['.field-setup-layout',...(BAR_STATES.includes(name)?['#shell-action-bar']:[]),...(name==='dirty'?['dialog[open]']:[])],
 coverage:common.coverage(63,['07'],'76-field-setup behavior/matrix/navigationBehavior; setup '+name,{seed:SEEDS.includes(name),equivalenceCandidate:name==='five'?'setup.empty':null,equivalenceReview:name==='five'?'unapproved: same selected5/frame-empty controls; both identities retained':null,additionReason:name==='dirty-counter'?'Save bar with its change count (#115 T2.1) absent from seed inventory':EXTRA.includes(name)?'Required save-success or actual rules-section/native-sheet presentation absent from seed inventory':null}),
 fixture(mock){
  const control=adapt(null,mock);common.expose(mock);control.owner={};control.name=name;
  if(name==='current')control.state.values.reference_frame='ETRS89';
  if(name==='two-deviations')control.state.deviations=mock.softenedGate.slice(0,2);
  if(name==='suggestion')control.state.suggestion={state:'new',reference_frame:'ETRS89',reference_frame_epoch:'2010.0',anchor:'plate_fixed'};
  if(name==='refused')control.state.failure=403;
  control.publish();
  if(name==='saving'){
   const hold=visual.createHeldRequest(control.owner,{method:'PUT',path:'/api/field-setup',count:1}),original=mock.fixture;
   mock.fixture=route=>new URL(route.request().url()).pathname==='/api/field-setup'&&route.request().method()==='PUT'?hold.capture(route):original(route);
   control.heldRequests=[hold];control.hold=hold;
  }
  return control;
 },
 async prepare(page,variant,control){
  await common.stopInput(page);
  if(['single','five','ten','quality'].includes(name)){const value={single:1,five:5,ten:10,quality:'quality'}[name];await page.locator('[data-method="'+value+'"]').click();await page.waitForFunction(value=>document.querySelector('[data-method="'+value+'"]')?.getAttribute('aria-checked')==='true',String(value));}
  if(name==='invalid')await page.locator('[name=antenna_height_m]').fill('4');
  if(['saving','saved','refused'].includes(name)){
   if(name==='saving')await page.evaluate(()=>{globalThis.__visualSetupOwner=__setupTest.owner();});
   await page.locator('[name=antenna_height_m]').fill(variant.language==='de'?'1,25':'1.25');await page.locator('[data-action=save-field-setup]').click();
   if(name==='saving')await control.hold.arrived;
   else await page.waitForFunction(()=>!document.querySelector('[data-action=save-field-setup]')?.hasAttribute('aria-busy'));
  }
  if(name==='dirty-counter')await page.locator('[name=reference_frame]').fill('Unsaved frame');
  if(name==='dirty'){await page.locator('[name=reference_frame]').fill('Unsaved frame');await page.locator('#view-back').click();await page.waitForSelector('dialog[open]');}
  if(name==='rules-edit'){await page.locator('.field-setup-layout [data-action=edit-rules]').click();await page.waitForSelector('dialog[open]');}
  if(name==='rules-reset-confirm'){await page.locator('.field-setup-layout .setup-reset button').click();}
 },
 ready:name==='saving'?async(page,variant,control)=>{await control.hold.arrived;await page.waitForSelector('[data-action=save-field-setup][aria-busy=true]');}:name.startsWith('rules')?'.field-setup-layout [data-card=gate]':'.field-setup-layout',
 async assertState(page,variant,control){
  const proof=await page.evaluate(()=>({inputs:Object.fromEntries([...document.querySelectorAll('.field-setup-layout input[name]')].map(n=>[n.name,{value:n.value,invalid:n.getAttribute('aria-invalid'),disabled:n.disabled}])),method:document.querySelector('[data-method][aria-checked=true]')?.dataset.method,save:(()=>{const n=document.querySelector('[data-action=save-field-setup]');return n?{busy:n.getAttribute('aria-busy'),disabled:n.disabled,text:n.innerText}:null;})(),dialogs:[...document.querySelectorAll('dialog[open]')].map(n=>({text:n.innerText,fields:[...n.querySelectorAll('[name]')].map(n=>n.name)})),feedback:document.querySelector('#feedback-dock').innerText,dirty:!!__setupTest.guard(),defaults:__setupTest.live()?.measurement_defaults,nativeOwner:{same:__setupTest.owner()===globalThis.__visualSetupOwner,alive:!!globalThis.__visualSetupOwner?.alive(),pending:!!globalThis.__visualSetupOwner?.pendingWrite}}));
  if(name.startsWith('rules')){
   await common.visible(page,'.field-setup-layout [data-card=gate] .setup-rules');assert.equal(proof.dialogs.length,name==='rules'?0:1);
   if(name==='rules-edit')assert(proof.dialogs[0].fields.includes('quality_window_samples'),'real acceptance-rule inputs');
   if(name==='rules-reset-confirm')assert.equal(proof.dialogs[0].fields.length,0,'native reset confirmation, no editor');
   return proof;
  }
  const expected={single:'1',ten:'10',quality:'quality'}[name]||'5';assert.equal(proof.method,expected,'actual selected method');
  assert.equal(proof.inputs.reference_frame.value,name==='current'?'ETRS89':['dirty','dirty-counter'].includes(name)?'Unsaved frame':'');
  assert.equal(proof.inputs.antenna_height_m.invalid,name==='invalid'?'true':'false');
  if(name==='invalid')await common.contains(page,'[data-error=antenna_height_m]','setup.height_error');
  if(name==='saving'){assert.deepEqual(proof.nativeOwner,{same:true,alive:true,pending:true},'exact native editor still owns the pending write');assert.equal(proof.save.busy,'true');assert(proof.save.disabled);assert(Object.values(proof.inputs).every(n=>n.disabled));assert.equal(control.state.puts.length,0,'held transport has not committed values');}
  if(name==='refused'){assert(proof.dirty);assert(!proof.save.disabled);assert.equal(control.state.puts.length,1);assert(proof.feedback.length,'actual refusal feedback');assert.equal(control.state.values.antenna_height_m,2,'refusal did not mutate stored baseline');}
  if(name==='saved'){assert(!proof.dirty);assert.equal(proof.save,null,'the save bar left with the last change');assert.equal(proof.inputs.antenna_height_m.value,'1.25');await common.contains(page,'#feedback-dock','ui.field_setup_saved');}
  if(name==='dirty'){assert(proof.dirty);assert.equal(proof.dialogs.length,1);await common.contains(page,'dialog[open]','setup.unsaved');}
  if(name==='suggestion'){await common.visible(page,'[data-action=adopt-frame]');assert((await page.locator('[data-slot=frame-suggestion]').innerText()).includes('ETRS89'));}
  if(name==='two-deviations')assert((await page.locator('[data-card=gate]').innerText()).includes('2'),'two deviation badge');
  if(name==='quality')await common.contains(page,'[data-method=quality]','setup.quality',{count:7});
  if(['empty','current','two-deviations','single','five','ten','quality','suggestion'].includes(name)){assert.equal(proof.save,null,'no save bar without changes');assert(!proof.dirty);}
  if(name==='dirty-counter'){assert(proof.dirty);assert(!proof.save.disabled);await common.contains(page,'[data-action=save-field-setup]','setup.change',{count:1});await common.visible(page,'[data-action=discard-field-setup]');}
  assert.equal(control.state.samples,expected==='quality'?'quality':Number(expected));return proof;
 },cleanup:common.cleanup
}));}
module.exports={states,SEEDS,EXTRA};
