// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),{session}=require('./measuring-behavior'),producer=require('../../fixtures/m3_measuring_own_timeout.json');
async function deadline(browser,html,{unknown=false}={}){
 const body=structuredClone(producer),create=browser.newPage.bind(browser),failures=[];let postAt,s;
 browser.newPage=async options=>{const page=await create(options);page.on('request',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname==='/api/tracking'&&request.postDataJSON()?.action==='add_asset')postAt=Date.now();});page.on('requestfailed',request=>{if(request.method()==='POST'&&new URL(request.url()).pathname==='/api/tracking')failures.push({after_ms:Date.now()-postAt,error:request.failure()?.errorText});});return page;};
 try{
  s=await session(browser,html,{answer:{status:400,body}});browser.newPage=create;
  body.measurement_refusal.request_id=s.mock.trackingPostLog[0].request_id;
  await s.page.evaluate(()=>{__measuringTest.observeErrors();window.__deadlineDialog=document.querySelector('dialog.measuring-sheet');});
  if(unknown){
   await s.page.locator('dialog.measuring-sheet').waitFor({state:'detached',timeout:132000});
   const after=Date.now()-postAt;assert(after>=124500&&after<132000,'bounded fixed request ends near125s: '+after);
   const seen=await s.page.evaluate(()=>({errors:__seenErrors.map(e=>({name:e.name,message:e.message,status:e.status,own:e.measurement_refusal})),same:__seenErrors.length>=2&&__seenErrors.every(e=>e===__seenErrors[0])}));
   assert(seen.same,'same original network TimeoutError reaches existing55');assert(seen.errors.every(e=>e.name==='TimeoutError'&&!e.status&&!e.own));
   assert.equal(await s.page.locator('.measuring-failure').count(),0,'network expiry never fabricates an own timeout refusal');
   assert((await s.page.locator('#shell-capture').innerText()).includes('Result unknown'),'unchanged55 takes its unknown reconciliation branch');
   assert(failures.some(f=>f.after_ms>=124500&&f.after_ms<132000));
   console.log('FIXED5_UNANSWERED_WALLTIME',JSON.stringify({sent:s.mock.trackingPostLog[0],closedAfter_ms:after,seen,requestFailures:failures}));
  }else{
   await s.page.waitForTimeout(Math.max(0,postAt+20250-Date.now()));
   const after=Date.now()-postAt;assert(after>=20250);
   assert(await s.page.evaluate(()=>__deadlineDialog===document.querySelector('dialog.measuring-sheet[open]')),'same fixed5 dialog still owns the POST after20.25s');
   assert.deepStrictEqual(failures,[],'no inherited15s transport abort');
   s.release();await s.page.waitForSelector('.measuring-failure:not([hidden])');
   assert.equal(await s.page.locator('.measuring-failure b').innerText(),'Time limit 20 s reached: 1 of 5 valid samples.');
   assert(await s.page.evaluate(()=>__deadlineDialog===document.querySelector('dialog.measuring-sheet[open]')&&__seenErrors.length>=2&&__seenErrors.every(e=>e===__seenErrors[0]&&e.name!=='TimeoutError'&&e.status===400)));
   assert(await s.page.locator('[data-measurement-cancel]').isDisabled());
   console.log('FIXED5_OWN_REFUSAL_WALLTIME',JSON.stringify({sent:s.mock.trackingPostLog[0],ownProducerRefusalReleasedAfter_ms:after,requestFailures:failures,ownTerminalDisplayed:true}));
  }
  assert.deepStrictEqual(s.errors,[]);
 }finally{browser.newPage=create;if(s)await s.close();}
}
module.exports={deadline};
