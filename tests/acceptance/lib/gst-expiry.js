// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),path=require('path');
const WHY='.readiness-hero details.kit-disclosure';
const {createMockBoard}=require('./mock-board'),{withWhyFixture,scenario}=require('./why-fixture');

async function expiryRegression(browser,html){
 const records=[];
 for(const language of ['en','de']){
  const mock=withWhyFixture(createMockBoard({html})),page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
  scenario(mock,'float');
  page.on('pageerror',error=>errors.push(error.message));
  try{
   await page.clock.install();
   await page.addInitScript(language=>{localStorage.setItem('rtk-language',language);window.EventSource=undefined;},language);
   await page.route('http://local.test/**',mock.fixture);
   await page.goto('http://local.test/#measure/why');await page.waitForSelector(WHY+'[open]');
   await page.waitForFunction(selector=>document.querySelector(selector).innerText.includes(RtkI18n.t('why.log_count',{count:3})),WHY);
   mock.blockLive();
   // The page clock may already be past the host's now; pause just ahead of the page's own time.
   await page.clock.pauseAt(await page.evaluate(()=>Date.now())+50);
   let sequence=100;
   const packet=(changes={})=>{
    const live=scenario(mock,'float');
    live.current_fix={...live.current_fix,qual:1,utc:'120001.00',fix_seq:sequence++,fix_rev:0,stale:false,pending_gst:true,
     previous_receiver_accuracy:{utc:'120000.00',age_ms:500,horizontal_sigma_m:.123,altitude_sigma_m:.234}};
    delete live.current_fix.receiver_accuracy;
    // Held GGA frame: the device keeps the verdict of the previous GST frame while this epoch's GST is pending.
    live.current_quality={...live.current_quality,accepted:false,reasons:['rtk_fixed_required']};
    return {...live,...changes};
   };
   const feed=live=>page.evaluate(live=>__whyTest.feed(live),live);
   const read=()=>page.evaluate(()=>({
    values:[...document.querySelectorAll('.readiness-hero .kit-metric b')].slice(0,2).map(node=>node.textContent),
    why:document.querySelector('.readiness-hero details.kit-disclosure')?.textContent||'',
    previous:RtkI18n.t('measure.accuracy_previous'),
    blocked:document.querySelector('[data-action="object-point"]').disabled,
    marks:[...document.querySelectorAll('.readiness-hero .kit-metric .kit-mark')].slice(0,2).map(node=>node.dataset.state),
    row:document.querySelector('.condition[data-gate="accuracy"]').className,
    measure:document.querySelector('.condition[data-gate="accuracy"] .condition-detail').textContent,
    labels:[...document.querySelectorAll('.readiness-hero .kit-metric>span')].slice(0,2).map(node=>node.textContent),
    notes:[...document.querySelectorAll('.readiness-hero .kit-metric')].slice(0,2).map(node=>(node.querySelector('.kit-metric-note')||{}).textContent||''),
    gst:RtkI18n.t('format.held_gst'),
    whyMark:[...document.querySelectorAll('.readiness-hero details.kit-disclosure .kit-steps li')].at(-1)?.querySelector('.kit-mark')?.dataset.state
   }));
   const TILE_LABELS=['H 1σ (m)','V 1σ (m)'];
   const localized=value=>language==='de'?value.replace('.',','):value;
   // phase: steady (younger than 1500 ms: exactly like a current estimate), late
   // (explicit previous presentation, neutral) or gone (dropped at 2000 ms).
   // #112 B1: the hero tiles follow the hold register (D12): from 1500 ms they keep the last value grey with the note
   // format.held_gst (no "previous" label suffix), also after 2000 ms when Why and the conditions drop the numbers.
   const check=async(label,expected,phase)=>{
    expected=expected.map(localized);const prior=phase==='late';
    const result=await read(),held=['0.123','0.234'].map(localized);assert.deepStrictEqual(result.values,phase==='gone'?held:expected,language+' '+label+' Measure');
    for(const value of expected.filter(value=>value!=='—'))assert(result.why.includes(value),language+' '+label+' Why current values');
    assert.equal(result.why.includes(result.previous),prior,language+' '+label+' Why previous label');
    assert.equal(result.measure.includes(result.previous),prior,language+' '+label+' Measure previous label');
    // R-210 (3): the complete tile labels (the former suffix " · previous" / " · vorherig" is gone, D12).
    assert.deepStrictEqual(result.labels,TILE_LABELS,language+' '+label+' no tile label suffix');
    assert.deepStrictEqual(result.notes,phase==='steady'?['','']:[result.gst,result.gst],language+' '+label+' held tiles name the pending GST');
    if(phase==='gone')assert(!result.why.includes(localized('0.123'))&&!result.why.includes(localized('0.234')),language+' '+label+' Why drops previous numbers');
    assert(result.blocked,language+' '+label+' display never grants measurement');
    const steady=phase==='steady';
    assert.deepStrictEqual(result.marks,steady?['ok','ok']:['stale','stale'],language+' '+label+' only a steady estimate judged by the held verdict passes');
    assert.equal(result.row,steady?'condition pass':'condition unknown',language+' '+label+' Measure accuracy row state');
    assert.equal(result.whyMark,'fail',language+' '+label+' the held RTK FIXED reason keeps the Why accuracy step failed');
    records.push({language,label,...result});
   };
   // A GGA frame the device does not hold (a new non-GST failure next to gst_required, no pending_gst)
   // names the previous value and never passes.
   const unheld=packet();delete unheld.current_fix.pending_gst;unheld.current_fix.hdop=3.2;
   unheld.current_quality={...unheld.current_quality,reasons:['rtk_fixed_required','hdop_too_high','gst_required']};
   await feed(unheld);const loose=await read();
   assert(loose.why.includes(loose.previous)&&loose.measure.includes(loose.previous),language+' unheld GGA frame names the previous value');
   assert.deepStrictEqual([loose.row,...loose.marks],['condition unknown','stale','stale'],language+' unheld GGA frame never passes');assert(loose.notes.every(Boolean),language+' unheld GGA frame: the tiles are held with their age');
   records.push({language,label:'unheld',...loose});
   // A held GGA frame of an epoch shows Measure and Why exactly as the GST frame with the same numbers does.
   const current=packet(),steadyView=({why,marks,row,measure,labels})=>({why,marks,row,measure,labels});
   delete current.current_fix.previous_receiver_accuracy;current.current_fix.pending_gst=false;
   current.current_fix.receiver_accuracy={utc:current.current_fix.utc,horizontal_sigma_m:.123,altitude_sigma_m:.234};
   await feed(current);const own=steadyView(await read());
   await feed(packet());await check('initial',['0.123','0.234'],'steady');
   assert.deepStrictEqual(steadyView(await read()),own,language+' a young previous estimate renders like a current one');
   await page.clock.runFor(999);await check('age1499',['0.123','0.234'],'steady');
   await page.clock.runFor(1);await check('age1500',['0.123','0.234'],'late');
   await page.clock.runFor(499);await check('age1999',['0.123','0.234'],'late');
   await page.clock.runFor(1);await check('age2000',['—','—'],'gone');
   // A current GST, new project or new boot cancels the obsolete expiry, so it
   // cannot clear the replacement frame at the old timer's deadline.
   for(const replacement of ['current GST','project change','boot change']){
    const old=packet();await feed(old);await page.clock.runFor(500);
    const next=packet();delete next.current_fix.previous_receiver_accuracy;
    next.current_fix.receiver_accuracy={utc:next.current_fix.utc,horizontal_sigma_m:.333,altitude_sigma_m:.444};
    if(replacement==='project change')next.active_project={...next.active_project,id:'gst-project-2'};
    if(replacement==='boot change')next.system={...next.system,boot_id:'gst-boot-2'};
    await feed(next);await page.clock.runFor(1000);
    const result=await read();assert.deepStrictEqual(result.values,['0.333','0.444'].map(localized),language+' '+replacement+' replacement survives old deadline');
    assert(result.why.includes(localized('0.333'))&&result.why.includes(localized('0.444'))&&!result.why.includes(result.previous),language+' '+replacement+' Why has current epoch');
    assert(result.blocked,language+' '+replacement+' authoritative gate remains blocked');
    records.push({language,label:replacement,...result});
   }
   await feed(packet());
   // #112 B2: Why is a disclosure; closed, only its summary shows, and the expiry never changes it (the step stays the cause).
   await page.evaluate(selector=>{window.gstClosedSheet=document.querySelector(selector+'>summary');},WHY);
   await page.locator(WHY+'>summary').click();await page.waitForSelector(WHY+'[open]',{state:'detached'});await page.waitForTimeout(100);// the kit's toggle repaint settles first
   await page.evaluate(()=>{window.gstClosedMutations=[];window.gstClosedBefore=gstClosedSheet.textContent;new MutationObserver(records=>gstClosedMutations.push(...records.map(record=>[record.type,record.attributeName,record.target.textContent.slice(0,60)]))).observe(gstClosedSheet,{subtree:true,childList:true,characterData:true,attributes:true});});
   await page.clock.runFor(1500);
   const closed=await read();assert.deepStrictEqual([closed.values,closed.marks,closed.notes],[['0.123','0.234'].map(localized),['stale','stale'],[closed.gst,closed.gst]],language+' Measure holds the expired estimate grey after closing Why');
   assert.deepStrictEqual(await page.evaluate(()=>[gstClosedBefore,gstClosedMutations]),[await page.evaluate(()=>gstClosedSheet.textContent),[]],language+' the closed Why summary stays unchanged');
   // A route abort owns both the timer and the Why renderer. Detached cards
   // must not receive late expiry paints after navigation or connection loss.
   await feed(packet());
   await page.evaluate(()=>{window.gstOldHero=document.querySelector('.readiness-hero');location.hash='projects';});
   await page.waitForSelector('.project-list');
   await page.evaluate(()=>{window.gstOldMutations=0;new MutationObserver(records=>gstOldMutations+=records.length).observe(gstOldHero,{subtree:true,childList:true,characterData:true,attributes:true});dispatchEvent(new Event('offline'));});
   await page.clock.runFor(1500);
   assert.equal(await page.evaluate(()=>gstOldMutations),0,language+' aborted route has no late expiry paint');
   assert.deepStrictEqual(errors,[],language+' expiry page errors');
  }finally{mock.releaseLive();await page.close();}
 }
 if(process.env.RTK_SHOT_DIR){fs.mkdirSync(process.env.RTK_SHOT_DIR,{recursive:true});fs.writeFileSync(path.join(process.env.RTK_SHOT_DIR,'gst-expiry-regression.json'),JSON.stringify(records,null,2)+'\n');}
 console.log('gst-expiry-regression='+records.length);
}
module.exports={expiryRegression};
