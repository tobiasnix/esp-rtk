// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),{states:SEEDS,reasons,state,fixture}=require('./measure-fixture'),common=require('./visual-measure-common');
const EXTRA=['capture-background','last-record','undo-refused','undo-success','never-data'];
const REASON_ROW={no_position:'position',rtk_fixed_required:'fix',required_fix_not_met:'fix',not_all_samples_rtk_fixed:'fix',too_few_satellites:'satellites',hdop_too_high:'satellites',altitude_required:'position',corrections_too_old:'corrections',horizontal_spread_too_high:'accuracy',gst_required:'gst',not_all_samples_have_gst:'gst',gst_horizontal_error_too_high:'accuracy',gst_vertical_error_too_high:'accuracy'};
const CANDIDATE={kind:'asset',feature_id:'a1',index:null,record_order:1,inventory_epoch:'a1b2c3d4',label:'P-1',quality:{f:4,h:.012,v:.023,n:5,r:5,a:true}};
function states(){return[...SEEDS,...EXTRA].map(name=>({
 name:'measure.'+name.replaceAll('_','-'),route:'measure',landmarks:['.readiness-hero','.conditions','#shell-action-bar',...(['capture','capture-background','undo-refused','undo-success'].includes(name)?['#shell-capture']:[]),...(name==='capture-background'?['#feedback-dock']:[]),...(name==='last-record'?['.status-last']:[])],
 coverage:common.coverage(60,['01','02','03','04'],'50-measure main and measure-behavior/metadata/ownership/reveal helpers: '+name,{seed:SEEDS.includes(name),additionReason:EXTRA.includes(name)?({ 'capture-background':'#51 capture strip concurrent with background notice','last-record':'#60 stored last-record quality card, distinct from transient strip','undo-refused':'#60 actual409 refusal through native undo action','undo-success':'#60 native successful undo replaces transient strip and removes candidate','never-data':'#60 no first live answer differs from lost last-known data'})[name]:null,equivalenceCandidate:name==='rtk_fixed_required'?'measure.float':null,equivalenceReview:name==='rtk_fixed_required'?'unapproved: same reason input and FIX FLOAT, retain both gate cases':null}),
 fixture(mock){
  state(mock,SEEDS.includes(name)?name:'ready');fixture(mock);common.expose(mock);const control={mock,name,undoPosts:[]};
  if(['last-record','undo-refused','undo-success'].includes(name)){mock.live.undo_candidate=structuredClone(CANDIDATE);const original=mock.fixture;mock.fixture=route=>{const request=route.request(),url=new URL(request.url());if(url.pathname==='/api/tracking'&&request.method()==='GET'&&url.searchParams.get('view')==='progress')return route.fulfill({contentType:'application/json',body:JSON.stringify({undo_candidate_detail:{...CANDIDATE,object_type:'control',age_sec:3}})});if(url.pathname==='/api/tracking'&&request.method()==='POST'&&request.postDataJSON().action==='undo'){control.undoPosts.push(request.postDataJSON());if(name==='undo-success'){mock.live.undo_candidate=null;const live=mock.servedLive();return route.fulfill({contentType:'application/json',body:JSON.stringify({tracking_live:Object.fromEntries(mock.LIVE_STATUS_KEYS.filter(key=>key in live).map(key=>[key,live[key]]))})});}return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:'undo_candidate_changed',message:'The last recorded point changed. Nothing was removed.'})});}return original(route);};}
  return control;
 },
 async prepare(page){
  await common.stopInput(page);await page.evaluate(()=>__measureTest.freeze(true));
  if(['capture','capture-background','undo-refused','undo-success'].includes(name))await page.evaluate(candidate=>__measureTest.showFeedback({key:'capture',...__measureTest.capturedPointSpec('Point saved',candidate)}),CANDIDATE);
  if(name==='capture-background')await page.evaluate(()=>__measureTest.showFeedback({key:'background',kind:'warn',text:RtkI18n.t('ui.frame_unknown_warning'),ttl:null}));
  if(name==='no-data')await page.evaluate(()=>__measureTest.ageLost());
  if(name==='never-data')await page.evaluate(()=>__visualMeasure.never());
  if(['undo-refused','undo-success'].includes(name)){await page.locator('#shell-capture button').first().click();if(name==='undo-refused')await page.waitForFunction(()=>document.querySelector('#shell-capture')?.innerText.includes(RtkI18n.t('ui.undo_changed')));else await page.waitForFunction(()=>!__visualMeasure.live().undo_candidate&&document.querySelector('#shell-capture .feedback-item.ok'));}
 },
 ready:'.readiness-hero',
 async assertState(page,variant,control){
  const proof=await page.evaluate(()=>({live:__visualMeasure.live(),freshness:__visualMeasure.freshness(),hero:document.querySelector('.readiness-hero').className,title:document.querySelector('.hero-state').innerText,refusal:document.querySelector('.field-reason').innerText,rows:[...document.querySelectorAll('.condition-list>.condition')].map(n=>({id:n.dataset.gate,state:n.dataset.state||n.querySelector('.kit-mark')?.dataset.state,reason:n.querySelector('.condition-reason')?.innerText,detail:n.querySelector('.condition-detail')?.innerText})),actions:[...document.querySelectorAll('.measure-actions>button')].map(n=>({action:n.dataset.action,disabled:n.disabled,text:n.innerText})),activity:document.querySelector('.hero-activity').innerText,capture:document.querySelector('#shell-capture').innerText,last:document.querySelector('.status-last').innerText,background:document.querySelector('#feedback-dock').innerText}));
  assert.equal(proof.rows.length,name==='missing-verdict'?7:6,'six canonical conditions (plus explicit unknown verdict)');
  if(name==='never-data'){assert.equal(proof.live,null);assert.equal(proof.freshness.age,null);assert.equal(proof.freshness.link,'lost');await common.contains(page,'.hero-state','ui.live_never_title');}
  else if(name==='no-data'){assert.equal(proof.freshness.link,'lost');assert(proof.freshness.age>=12000);assert(proof.hero.includes('stale-critical'));assert(proof.rows.every(r=>r.detail.includes('Zuletzt')||r.reason||!r.detail));}
  else{
   assert.notEqual(proof.freshness.link,'lost','fresh fixture remains current');
   const blocked=[...reasons,'float','position-stale','full','storage','startup','missing-verdict','measurement-waiting'].includes(name);assert.equal(proof.hero.split(' ').includes('blocked'),blocked,'hero follows actual locks and gate for '+name);
  }
  if(reasons.includes(name)){
   assert.deepEqual(proof.live.current_quality.reasons,[name]);const row=proof.rows.find(r=>r.id===REASON_ROW[name]);assert.equal(row.state,'fail');assert(row.reason.length,'visible named reason in canonical row');
   const key='gate.'+(name==='gst_required'?'gst_required_receiving':name),pattern=await common.text(page,key);for(const literal of pattern.split(/\{[^}]+\}/).filter(s=>s.trim().length>2))assert(row.reason.includes(literal),'localized reason fragment '+literal);
  }
  if(name==='float'){assert.deepEqual(proof.live.current_quality.reasons,['rtk_fixed_required']);assert(proof.title.includes('RTK FLOAT')||proof.refusal.includes('RTK FLOAT'));}
  if(['recording','paused'].includes(name)){assert.equal(proof.live.active_line.state,name);assert(proof.activity.length);assert(proof.actions.some(a=>a.action==='line-state'));assert.equal(proof.actions.find(a=>a.action==='add-vertex').disabled,name==='paused');}
  if(name.startsWith('measurement-')){assert.equal(proof.live.measurement_progress.phase,name==='measurement-running'?'collecting':'waiting_fix');assert(proof.actions.filter(a=>['object-point','start-line'].includes(a.action)).every(a=>a.disabled));await common.visible(page,'.measurement-resume');}
  if(name==='reminder')await common.visible(page,'.field-reminders .kit-callout');
  if(name==='deviation'){assert(proof.live.gate_deviations.length>0);await common.visible(page,'.conditions .gate-softened');}
  if(name==='unknown'){assert.equal(proof.live.current_fix.correction_age_sec,null);assert.equal(proof.rows.find(r=>r.id==='corrections').state,'na');await common.contains(page,'[data-gate=corrections]','ui.corrections_age_unknown');}
  if(name==='off'){assert.equal(proof.live.network.ntrip_config,'switched_off');assert(proof.rows.find(r=>r.id==='corrections').detail.length);}
  if(name==='incomplete')assert.equal(proof.live.network.ntrip_config,'incomplete');
  if(name==='network-error')assert.equal(proof.live.network.last_ntrip_error_code,'network_error');
  if(name==='position-stale')assert.equal(proof.live.current_fix.stale,true);
  if(name==='missing-verdict')assert.equal(proof.live.current_quality,null);
  if(name==='full'){assert.equal(proof.live.capacity.remaining,0);assert(proof.actions.filter(a=>['object-point','start-line'].includes(a.action)).every(a=>a.disabled));}
  if(name==='storage'){assert.equal(proof.live.board.fs_free_bytes,1);assert(proof.actions.filter(a=>['object-point','start-line'].includes(a.action)).every(a=>a.disabled));}
  if(name==='startup')assert.equal(proof.live.tracking_startup.state,'loading');
  if(['full','storage','startup'].includes(name))assert(proof.title.includes(await common.local(page,{full:'Point limit reached',storage:'Device storage reserve reached',startup:'Loading survey storage'}[name])),'named lock title');
  if(name==='position-stale')await common.contains(page,'.hero-state','ui.no_current_position');
  if(name==='missing-verdict')await common.contains(page,'[data-gate=other]','gate.no_verdict');
  if(name==='off')await common.contains(page,'.measure-next','measure.off_step');
  if(name==='incomplete')await common.contains(page,'[data-gate=corrections]','ui.cause_incomplete_text');
  if(['capture','capture-background'].includes(name)){assert(proof.capture.includes('P-1'));assert(proof.capture.includes('5/5 RTK FIXED'));assert(proof.capture.includes('6 s'));assert(await page.locator('#shell-capture .kit-mark svg').count());}
  if(name==='capture-background'){assert(proof.background.includes(await common.text(page,'ui.frame_unknown_warning')));await common.visible(page,'#feedback-dock');}
  if(name==='last-record'){assert(proof.last.includes('P-1'));assert(proof.last.includes('5/5 RTK FIXED'));assert(proof.last.includes('3 s'));}
  if(name==='undo-success'){assert.equal(control.undoPosts.length,1);assert.equal(proof.live.undo_candidate,null);assert(proof.capture.includes((await common.local(page,'{label} removed')).replace('{label}','P-1')),'native success outcome text');}
  if(name==='undo-refused'){assert.equal(control.undoPosts.length,1);assert.deepEqual(control.undoPosts[0].expect,{kind:CANDIDATE.kind,feature_id:CANDIDATE.feature_id,index:null,record_order:1,inventory_epoch:CANDIDATE.inventory_epoch});await common.contains(page,'#shell-capture','ui.undo_changed');}
  proof.protectedSlots=await common.protectedSlots(page);return proof;
 },cleanup:common.cleanup
}));}
module.exports={states,SEEDS,EXTRA};
