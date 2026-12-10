// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),path=require('path'),{session}=require('./measuring-behavior'),{report}=require('./measuring-fixture'),{inspect}=require('../40-measuring');
const producer=require('../../fixtures/m3_measuring_own_timeout.json');
async function ownedRefusal(browser,html,{negative=false}={}){
 // This body is pinned by a real MeasurementSession -> HTTP -> API -> text host test.
 const variants=negative?[{width:320,language:'en',theme:'light'}]:[320,360,390,480,1280].flatMap(width=>['en','de'].flatMap(language=>['light','dark','high-contrast'].map(theme=>({width,language,theme}))));
 for(const variant of variants){const body=structuredClone(producer),s=await session(browser,html,{answer:{status:400,body},init:`localStorage.setItem('rtk-theme',${JSON.stringify(variant.theme)});localStorage.setItem('rtk-language',${JSON.stringify(variant.language)});`}),{page,mock,reads}=s;
  try{
   await page.setViewportSize({width:variant.width,height:800});
   assert.equal(await page.evaluate(()=>RtkI18n.getTheme()),variant.theme,'actual selected theme');
   assert.equal(await page.evaluate(()=>RtkI18n.getLanguage()),variant.language,'actual selected language');
   body.measurement_refusal.request_id=mock.trackingPostLog[0].request_id;
   await page.evaluate(()=>__measuringTest.observeErrors());
   s.release();await page.waitForFunction(()=>!__measuringTest.run()&&!__measuringTest.requestActive());
   const expected=variant.language==='de'?'Zeitlimit 20 s erreicht: 1 von 5 g\u00fcltigen Proben.':'Time limit 20 s reached: 1 of 5 valid samples.';
   assert.equal(await page.locator('.measuring-failure b').innerText(),expected,'own final tuple, never the displayed foreign 3/5');
   assert((await page.locator('.measuring-failure p').innerText()).startsWith(variant.language==='de'?'Zuletzt verworfen:':'Last discarded:'));
   assert((await page.locator('.measuring-failure p').innerText()).includes('RTK FIXED'));
   assert.equal(await page.locator('dialog.measuring-sheet .kit-metric b').first().innerText(),'3 / 5','device report stays unowned');
   assert(await page.evaluate(()=>__seenErrors.length>=2&&__seenErrors.every(e=>e===__seenErrors[0])),'original Error immediately reaches unchanged55');
   assert(await page.locator('[data-measurement-cancel]').isDisabled());
   const count=reads.count,text=await page.locator('.measuring-failure').innerText();s.set(report(mock,'thirty'));
   await page.evaluate(()=>document.querySelector('[data-measurement-cancel]').click());await page.waitForTimeout(700);
   assert.equal(reads.count,count,'no final or later GET');assert.equal(mock.trackingPostLog.length,1,'terminal Cancel is inert');
   assert.equal(await page.locator('.measuring-failure').innerText(),text,'later device measurement cannot change own summary');
   await inspect(page,JSON.stringify(variant));
   if(variant.width===320){const folder=process.env.RTK_SHOT_DIR;if(folder)await page.screenshot({path:path.join(folder,'own-timeout-'+variant.theme+'-'+variant.language+'.png')});}
   await page.keyboard.press('Escape');await page.locator('dialog.measuring-sheet').waitFor({state:'detached'});assert.deepStrictEqual(s.errors,[]);
  }finally{await s.close();}
 }
 console.log('own-refusal-native-matrix='+variants.length);
 if(negative)return;
 for(const kind of ['missing','foreign','boolean','unknown','count','cancel-race']){
  const body=structuredClone(producer),s=await session(browser,html,{answer:{status:400,body}}),{page,mock}=s;let releaseCancel=()=>{},cancelFinished;
  try{
   body.measurement_refusal.request_id=mock.trackingPostLog[0].request_id;
   if(kind==='missing')delete body.measurement_refusal;
   if(kind==='foreign')body.measurement_refusal.request_id='other';
   if(kind==='boolean')body.measurement_refusal.collected=true;
   if(kind==='count')body.measurement_refusal.total=31;
   if(kind==='unknown')body.measurement_refusal.cause='cancelled';
   if(kind==='cancel-race'){
    let arrive,finish;const arrived=new Promise(resolve=>arrive=resolve),held=new Promise(resolve=>releaseCancel=resolve);cancelFinished=new Promise(resolve=>finish=resolve);
    await page.route('**/api/tracking',async route=>{if(route.request().postDataJSON()?.action!=='cancel_measurement')return route.fallback();arrive();await held;try{await route.fulfill({contentType:'application/json',body:'{}'});}finally{finish();}});
    await page.locator('[data-measurement-cancel]').click();await arrived;
   }
   s.release();await page.waitForFunction(()=>!__measuringTest.run());
   assert.equal(await page.locator('.measuring-failure b').innerText(),kind==='cancel-race'?'Time limit 20 s reached: 1 of 5 valid samples.':'Time limit reached','only actual originating timeout wins; malformed stays generic');
   if(kind==='cancel-race'){releaseCancel();await cancelFinished;await page.waitForTimeout(100);}
   assert(await page.locator('[data-measurement-cancel]').isDisabled(),'late Cancel response never reopens terminal capability');assert.deepStrictEqual(s.errors,[]);
  }finally{releaseCancel();await s.close();}
 }
 console.log('own-refusal-native-fallbacks/cancel-race=6');
}
module.exports={ownedRefusal};
