// SPDX-License-Identifier: AGPL-3.0-only
// Native positive captures and the exact twelve wrong-presentation swaps from review.
const assert=require('assert'),fs=require('fs'),path=require('path');
const swaps={
 'device.fallback-active':['device.fallback-configured','device.ntrip-streaming'],
 'device.overview-stale':['device.overview-no-errors'],
 'ntrip.confirmed':['ntrip.reverted'],
 'ntrip.first-corrections':['ntrip.confirmed','ntrip.reverted']
};
async function run(browser,{visual,policy,html,artifacts}){
 fs.mkdirSync(artifacts,{recursive:true});
 const states=require('./visual-other-checks').collect(),names=new Set([...require('./visual-other-device').states(),...require('./visual-other-ntrip').states()].map(state=>state.name)),rows=[];
 for(const theme of ['light','high-contrast'])for(const state of states.filter(state=>names.has(state.name))){
  const variant={width:390,theme,language:'de'},context=await browser.newContext({viewport:{width:390,height:900},locale:'de-DE',timezoneId:'UTC',serviceWorkers:'block'}),page=await context.newPage(),errors=[],row={name:state.name,theme,swaps:[]};let control={};
  page.setDefaultTimeout(5000);page.on('pageerror',error=>errors.push(error.message));
  try{
   const mock=require('./mock-board').createMockBoard({html});control=await state.fixture(mock,variant);
   await visual.installDeterminism(page,variant);await state.init?.(page,variant,control);await control.init?.(page,variant,control);
   await policy.routeLocal(page,mock,{origin:state.origin||'http://local.test',csp:policy.productionCsp(process.cwd()),errors});await page.goto((state.origin||'http://local.test')+'/#'+state.route);
   await page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')!=='true');await state.prepare?.(page,variant,control);
   if(typeof state.ready==='function')await state.ready(page,variant,control);else await page.waitForSelector(state.ready);
   await control.freezeProducer?.(page,variant,control);await state.assertState(page,variant,control);await visual.freezeCapture(page,control);await state.assertState(page,variant,control);
   row.text=await page.locator('main').innerText();await page.screenshot({path:path.join(artifacts,state.name+'-'+theme+'.png'),fullPage:true});await state.assertState(page,variant,control);row.positive=true;
   for(const name of swaps[state.name]||[]){const target=states.find(state=>state.name===name);let rejection=null;try{await target.assertState(page,variant,control);}catch(error){rejection=error.message;}assert(rejection,state.name+' must reject proof for '+name);row.swaps.push({expected:name,rejected:true,error:rejection});}
   if(state.name==='device.overview-no-errors'){
    await page.evaluate(()=>{window.__proofCheckOwner=__visualOtherOwner.controller();});control.blockedLive=true;await page.evaluate(()=>deviceVisual.stale());
    row.after=await page.locator('main').innerText();assert.notEqual(row.after,row.text,'native stale mutation changes the visible tiles');assert(await page.evaluate(()=>__proofCheckOwner===__visualOtherOwner.controller()&&!__proofCheckOwner.signal.aborted),'mutation retains the same real route owner');
    await assert.rejects(()=>state.assertState(page,variant,control));row.sameControlStaleRejected=true;await page.screenshot({path:path.join(artifacts,'mutated-'+state.name+'-'+theme+'.png'),fullPage:true});
   }
   assert.deepEqual(errors,[]);
  }catch(error){row.failure=error.stack;}finally{
   try{await visual.cleanupCapture(page,control,()=>state.cleanup?.(page,variant,control));row.cleanup=true;}catch(error){row.cleanupError=error.stack;}
   await context.close();rows.push(row);fs.writeFileSync(path.join(artifacts,'results.json'),JSON.stringify({referenceEligible:false,rows},null,2)+'\n');
  }
  console.log(state.name+' '+theme+' '+(row.failure||row.cleanupError?'FAIL '+(row.failure||row.cleanupError).split('\n')[0]:'PASS'));
 }
 assert.equal(rows.length,44);assert(rows.every(row=>row.positive&&!row.failure&&!row.cleanupError),'all named native positive states and cleanups pass');
 const negatives=rows.flatMap(row=>row.swaps.map(swap=>({...swap,name:row.name,theme:row.theme})));assert.equal(negatives.length,12);assert.equal(rows.filter(row=>row.sameControlStaleRejected).length,2);
 for(const row of rows)for(const swap of row.swaps){const target=rows.find(candidate=>candidate.name===swap.expected&&candidate.theme===row.theme);assert(target?.positive);assert.notEqual(row.text,target.text,'swap is a visibly different native presentation');}
 console.log('visual-other-proof-checks=ok positives=44 swap-negatives=12 same-control-stale=2');return rows;
}
async function main(){const library=path.resolve(process.env.RTK_VISUAL_LIBRARY),visual=require(library),filename=require.resolve('./visual');require.cache[filename]={id:filename,filename,loaded:true,exports:visual};const {chromium}=require('playwright'),browser=await chromium.launch({headless:true});try{await run(browser,{visual,policy:require(path.join(path.dirname(library),'visual-provisional')),html:fs.readFileSync(process.env.RTK_APP_HTML,'utf8'),artifacts:process.env.RTK_PROOF_ARTIFACT_DIR});}finally{await browser.close();}}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={run,main};
