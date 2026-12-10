// SPDX-License-Identifier: AGPL-3.0-only
// Native regression for P2: distinct diagnoses may not share a named proof.
const assert=require('assert'),fs=require('fs'),path=require('path'),common=require('./visual-measure-common'),why=require('./why-fixture'),{createMockBoard}=require('./mock-board');
const SWAPS={'network-error':{to:'auth-error',row:3},'switched-off':{to:'incomplete',row:3},hotspot:{to:'recovery-configured',row:2},'late-corrections':{to:'clear',row:4}};
async function native(browser,{visual,policy,html,artifacts}){
 const rows=[],descriptors=require('./visual-measure-why').states();fs.mkdirSync(artifacts,{recursive:true});
 for(const state of descriptors)for(const theme of ['light','high-contrast']){
  const variant={width:390,theme,language:'de'},mock=createMockBoard({html}),control=state.fixture(mock,variant),page=await browser.newPage({viewport:{width:390,height:900},locale:'de-DE',timezoneId:'UTC'}),errors=[],name=control.name,with57=control.with57;
  page.setDefaultTimeout(4000);page.on('pageerror',e=>errors.push(e.message));const row={name:state.name,theme,positive:false,negatives:[]};rows.push(row);
  const write=()=>fs.writeFileSync(path.join(artifacts,'native-results.json'),JSON.stringify({referenceEligible:false,rows},null,2)+'\n');
  const publish=async(next,optional=with57)=>{why.scenario(mock,next,optional);const packet=mock.servedLive();packet.current_fix.fix_seq+=10;await page.evaluate(value=>__visualMeasure.publish(value),packet);};
  const reject=async(kind,requiredMessage)=>{let message;try{await state.assertState(page,variant,control);}catch(error){assert.equal(error.code,'ERR_ASSERTION','negative must fail its named assertion');message=error.message;}assert(message,kind+' must reject wrong state');if(requiredMessage)assert(message.includes(requiredMessage),kind+' fails relevant contract: '+message);row.negatives.push({kind,rejected:true,message});};
  try{
   await visual.installDeterminism(page,variant);await page.addInitScript(()=>{globalThis.__whyCsp=[];addEventListener('securitypolicyviolation',e=>__whyCsp.push({directive:e.violatedDirective,blocked:e.blockedURI}));});
   await policy.routeLocal(page,mock,{origin:'http://local.test',csp:policy.productionCsp(process.cwd()),errors});await page.goto('http://local.test/#'+state.route);await page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');
   await state.prepare(page,variant,control);await state.ready(page,variant,control);row.proof=await state.assertState(page,variant,control);await visual.freezeCapture(page,control);await state.assertState(page,variant,control);await page.screenshot({path:path.join(artifacts,state.name+'-'+theme+'.png'),fullPage:true});await state.assertState(page,variant,control);visual.assertCaptureBoundary(page,control);row.positive=true;
   if(with57&&SWAPS[name]){
    const swap=SWAPS[name];await publish(swap.to,true);const changed=await page.locator('dialog.why-sheet').innerText(),wrongDetail=await page.locator('dialog.why-sheet .kit-steps li').nth(swap.row).locator('div>span').textContent();assert.notEqual(changed,row.proof.text,'genuine swap visibly changes diagnosis');row.swap={from:name,to:swap.to,visibleTextChanged:true,before:row.proof.text,after:changed};await reject('native-scenario-swap','input contract');
    await publish(name,true);await state.assertState(page,variant,control);const target=page.locator('dialog.why-sheet .kit-steps li').nth(swap.row).locator('div>span'),originalDetail=await target.textContent();await target.evaluate((node,text)=>node.textContent=text,wrongDetail);await reject('render-only-diagnosis-swap','rendered');await target.evaluate((node,text)=>node.textContent=text,originalDetail);await state.assertState(page,variant,control);
   }
   if(name==='network-error'){
    const packet=structuredClone(await page.evaluate(()=>__visualMeasure.live()));packet.current_fix.fix_seq+=20;if(with57)delete packet.network.ntrip_attempt;else Object.assign(packet.network,{ntrip_attempt:3,ntrip_error_age_sec:4});mock.live.current_fix.fix_seq=packet.current_fix.fix_seq;await page.evaluate(value=>__visualMeasure.publish(value),packet);await reject('optional-input-presence','optional field presence');
    await publish(name,with57);await state.assertState(page,variant,control);const attempt=await common.text(page,'why.attempt',{attempt:3}),age=await common.text(page,'why.error_age',{seconds:'4,0'}),detail=page.locator('dialog.why-sheet .kit-steps li').nth(3).locator('div>span'),originalDetail=await detail.textContent();
    await page.locator('dialog.why-sheet .kit-steps li').nth(3).locator('div>span').evaluate((node,{attempt,age,present})=>{node.textContent=present?node.textContent.replace(attempt,''):node.textContent+' · '+attempt+' · '+age;},{attempt,age,present:with57});await reject('optional-rendered-presence');
    await detail.evaluate((node,text)=>node.textContent=text,originalDetail);await state.assertState(page,variant,control);const connections=await common.text(page,'ui.route_connections');await page.locator('dialog.why-sheet .sheet-actions button').filter({hasText:connections}).evaluate(node=>node.disabled=true);await reject('disabled-connections-action','actions and capabilities');
   }
   assert.deepEqual(errors,[]);row.csp=await page.evaluate(()=>__whyCsp);assert.deepEqual(row.csp,[]);write();console.log(state.name+' '+theme+' positive PASS; negatives='+row.negatives.length);
  }finally{await visual.cleanupCapture(page,control,()=>state.cleanup(page,variant,control));await page.close();row.cleanup=true;write();}
 }
 assert.equal(rows.length,52);assert(rows.every(row=>row.positive&&row.cleanup));assert.equal(rows.reduce((count,row)=>count+row.negatives.filter(n=>n.kind==='native-scenario-swap').length,0),8);
 return{positiveVariants:rows.length,negativeChecks:rows.reduce((count,row)=>count+row.negatives.length,0),originalNativeSwapNegatives:8};
}
module.exports={native,SWAPS};
