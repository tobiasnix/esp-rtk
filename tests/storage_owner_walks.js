// SPDX-License-Identifier: AGPL-3.0-only
// Storage owner (plan #116 unit E0, Task 0.4): seeded random walks over everything that can happen to the owner - the walks of
// the plan (reports/plan-116/r5/probes/fuzz.js) on the repository tree through tests/storage_owner_probe.js. Taps on every
// storage entry (also for items that no longer exist) from any page and during the restart hold (nothing suppressed), the
// capacity flow, the device page's restart and configuration restore, the connections page's Apply, every dialog confirmed
// or cancelled (also a dialog of an ended page, in walks where dialogs ignore their signal), the file picker, every request
// delivered / answered / lost in any order, deadlines, the device finishing, failing or restarting in the middle, a start-up
// error, the device's own checkpoint, another session's maintenance and project switch, live packets and list reads,
// navigation, hide/show, pagehide, RELOAD, a forgotten CSRF token, a dead link, "New project" with its sheet and the two
// other senders of select_project (the project page, the stakeout view; units E3a/E3). After EVERY step the invariants I1-I5, I7-I9, I11, I12 of the harness are evaluated from what the
// harness itself delivered - for "New project" and every choice also I1 (pagehide), I6 and I8 (plan #116 E3) -; at the end of
// every walk (everything answers, the device idle and loaded) I10.
//   node tests/storage_owner_walks.js [--runs 300] [--steps 80] [--seed 1] [--late] [--focus restart|monitor|e3] [--no-vk]
//                                     [--mutant name] [--show 2] [--tail 40]
// The last line is a JSON summary; the exit code is 1 when a walk violated an invariant.
'use strict';
const {World,drain,file}=require('./storage_owner_probe');
const args=process.argv.slice(2),arg=(name,fallback)=>{const i=args.indexOf('--'+name);return i<0?fallback:args[i+1];},flag=name=>args.includes('--'+name);
const FOCUS=arg('focus',null),MUTANT=arg('mutant',null),RUNS=Number(arg('runs',300)),STEPS=Number(arg('steps',80)),SEED=Number(arg('seed',1)),LATE=flag('late'),NOVK=flag('no-vk'),SHOW=Number(arg('show',2));
const MUTANTS=MUTANT?require('./storage_owner_mutants').MUTANTS:{};if(MUTANT&&!MUTANTS[MUTANT])throw new Error('no mutant '+MUTANT);
const rng=seed=>()=>{seed|=0;seed=seed+0x6D2B79F5|0;let t=Math.imul(seed^seed>>>15,1|seed);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;};
const FAULTS=[{status:507,code:'storage_reserve'},{status:400,code:'invalid_tracking_request'},{status:500,code:'internal'},{status:507,code:'tracking_storage_failed'},{status:503,code:'tracking_storage_failed'}];
const KEEP={restart:/connections page: Apply|Optimize|Verify|Manage projects|archive_project|GET \/api\/tracking$|GET \/api\/ui\/live|GET \/api\/access|device page: Rest|confirm|cancel|\/api\/session|\/api\/reboot|\/api\/config|compact|verify_archive|tracking\/line|token|clock \+(750|2500|5000)|device completes|live packet|navigate/,
  monitor:/Reactivate|Reactivate project|reactivate_archive|view=progress|\/api\/session|tracking\/line|GET \/api\/tracking |device|another session starts|Restart|navigate|pagehide|hide|show|clock|link|LATE|token|Check now/,
  // plan #116 E3: "New project", its sheet, both other senders of select_project, the token, create and select on the net,
  // another session's project switch, live packets, list reads, navigation, reload, the clock.
  e3:/New project|Activate|stakeout|select_project|create_project|\/api\/session|another session activates|live packet|reads the list|navigate|RELOAD|hide|show|token|clock|link/,
  // #116 E4 (R-244): Current (World({current:true})) - every event, plus live changes of the active project, of its counts
  // and restarts that a live packet shows at once, interleaved with storage runs, own selections and Reload.
  current:/./};

async function walk(seed){
  const random=rng(seed),pick=list=>list[Math.floor(random()*list.length)],chance=p=>random()<p;
  const w=new World({mutate:MUTANT?MUTANTS[MUTANT].edits:null,late:LATE,vk:!NOVK,modalIgnoresAbort:chance(0.3),l6:chance(0.5),rc21:chance(0.8),auto:null,current:FOCUS==='current'});
  const calm=pick([0,0.4,0.8,0.95]),churn=pick([0.3,1,1,2]);
  // --late also holds back the device's answer to an own reactivation write (no deadline) until its run has retired (the
  // monitor ended it by own progress or gave up), then offers it: the late answer of a retired run (I8) is actually delivered.
  const held=req=>LATE&&req.method==='POST'&&req.action==='reactivate_archive'&&req.response&&req.flow&&req.flow.storage&&req.flow.write===req&&!req.flow.runEnded;
  // The Current model holds most of Current's route reads a while, so live changes and owner ends meet them in flight.
  w.auto=req=>!held(req)&&!(FOCUS==='current'&&req.routeRead&&(req.walkHeld??=random()<0.8))&&random()<calm;
  const trace=[],dev=w.device;let names=0;dev.liveCounts=FOCUS==='current';
  const step=async(name,fn)=>{trace.push(name);await w.step(name,fn);};
  // In half of the walks the CSRF token is gone whenever a write was answered, so the next write waits for a token.
  const forgetful=chance(0.5),arm=()=>{if(forgetful)w.doc.onForget=()=>w.doc.api.dropToken();};arm();
  if(chance(0.3))dev.recording=true;if(chance(0.2))dev.checkpoint(true);if(chance(0.15))dev.foreign(pick(['compact','reactivate_archive']),'archive-y');
  await step('the app opens on the projects page',async()=>{w.doc.api.storageOperationReconcile();});
  for(let i=0;i<STEPS&&!w.violations.length;i++){
    const d=w.doc,events=[],archive=()=>chance(0.85)&&dev.archives.length?Object.assign({},pick(dev.archives)):{id:'archive-gone',project_id:'project-gone',name:'Synthetic gone',point_count:1,line_count:0},project=()=>chance(0.85)&&dev.projects.length?Object.assign({},pick(dev.projects)):{id:'project-gone',name:'Synthetic gone',feature_count:1};
    // Every entry stays reachable during the restart hold (beginRestartHold paints no cover; the capacity notice keeps its action).
    // In the Current model the two other senders of select_project live on their own pages (the project page, the stakeout
    // view): their taps first leave Current, as in the app; "New project" stays on Current.
    const tap=(weight,kind,label,fn)=>{events.push([weight,label+(d.restartHold?' (during the restart hold)':''),async()=>{if(w.current&&(kind==='activate'||kind==='stakeout')&&d.routePath==='projects')d.navigate(kind==='activate'?'project':'measure/stakeout');d.tap(kind,fn);}]);};
    tap(3,'compact','tap Optimize',()=>d.api.compactSurvey());tap(3,'restore','tap Restore backup',()=>d.api.restoreSurvey());
    {const a=archive();tap(3,'verify','tap Verify '+a.id,()=>d.api.verifyArchive(a,chance(0.5)?{onResult:()=>{}}:{}));}
    {const a=archive();tap(4,'reactivate','tap Reactivate '+a.id,()=>d.api.reactivateArchive(a));}
    {const a=archive();tap(3,'delete_archive','tap Delete archive '+a.id,()=>d.api.deleteArchive(a));}
    {const p=project();tap(3,'archive','tap Archive '+p.id,()=>d.api.archiveProject(p));}
    tap(3,'capacity','tap Manage projects (capacity)',()=>d.api.chooseCapacityProject());
    tap(0.7,'apply','connections page: Apply',()=>d.api.l7Apply());
    // plan #116 E3a/E3: "New project" and the two other senders of select_project, all through the one choice owner.
    tap(5,'create','tap New project',()=>d.api.createProject());
    {const p=project();tap(2,'activate','project page: Activate '+p.id,()=>d.api.activateProject(p,d.api.page().signal));}
    tap(2,'restart','device page: Restart',()=>d.api.l6Destructive('/api/reboot','Restart device'));tap(1,'restart','device page: Restore configuration',()=>d.api.l6Destructive('/api/config/restore','Restore configuration'));
    events.push([2,'device page: Check now',async()=>{d.api.storageOperationReconcile();}],[2,'a page reads storageOperationBlocked()',async()=>{d.api.storageOperationBlocked();}]);
    for(const dialog of d.modals.filter(m=>m.open)){
      const value=dialog.title==='Choose project to archive'?{project_id:(pick(dialog.options.fields[0].options)||{}).value}:dialog.title==='New project'?{name:'Synthetic n'+(++names%3)}:/Delete archive/.test(String(dialog.title))?{confirm:'x'}:true;
      events.push([7,`confirm “${dialog.title}”`,async()=>{dialog.answer(value);}],[2,`cancel “${dialog.title}”`,async()=>{dialog.answer(null);}]);}
    if(d.picker())events.push([6,'choose a backup file',async()=>{d.pickFile(chance(0.5)?file('synthetic.ndjson','{"record":"header"}'):file('synthetic.json','{"kind":"survey_backup","projects":[]}'));}],[2,'cancel the file picker',async()=>{d.cancelPicker();}],[2,'window focus returns',async()=>{d.win.dispatch('focus');}]);
    for(const req of w.pending()){const label=`#${req.id} ${req.label}`;
      if(req.stage==='transit'&&!req.dead)events.push([6,'device receives '+label,async()=>{w.deliver(req);}]);
      if(req.response&&!held(req))events.push([LATE&&req.flow&&req.flow.runEnded&&req.flow.write===req?16:8,'answer '+label,()=>w.answer(req)]);
      events.push([req.method==='GET'?1:2,'lose '+label,()=>w.lose(req)]);}
    if(LATE)for(const req of w.requests.filter(r=>r.stage==='dropped'&&r.method==='POST'&&!r.dead&&r.doc.alive&&!r.late))events.push([4,`LATE: device receives #${req.id} ${req.label}`,async()=>{w.deliverLate(req);}]);
    if(dev.maintenance){events.push([8,'device completes its maintenance',async()=>{dev.complete({cleanupPending:chance(0.2)});}],[2,'device: the maintenance fails',async()=>{dev.complete({fail:true});}],[3,'device: reactivation moves on',async()=>{dev.step();}]);}
    events.push([churn*0.6,'device restarts',async()=>{dev.restart({apply:chance(0.5)});}]);
    if(!dev.loaded)events.push([7,'device: survey loaded',async()=>{dev.finishLoading(chance(0.08));}]);
    events.push([dev.auto?4:1,dev.auto?'device: checkpoint ends':'device: automatic checkpoint starts',async()=>{dev.checkpoint(!dev.auto);}]);
    events.push([1.5,'another session starts a maintenance',async()=>{const action=pick(['compact','reactivate_archive','delete_archive','archive_project','verify_archive']);dev.foreign(action,action==='archive_project'?(pick(dev.projects)||{}).id:(pick(dev.archives)||{}).id);}]);
    events.push([1.5,'another session activates another project',async()=>{const other=dev.projects.filter(p=>p.id!==dev.active);if(other.length&&!dev.maintenanceActive()&&dev.loaded){dev.active=pick(other).id;dev.note('another session: select_project → '+dev.active);}}]);
    if(FOCUS==='current'){events.push([8,'another session activates another project; a live packet shows it',async()=>{const other=dev.projects.filter(p=>p.id!==dev.active);if(other.length&&!dev.maintenanceActive()&&dev.loaded){dev.active=pick(other).id;dev.note('another session: select_project → '+dev.active);}d.live();}],
      [1,'device restarts; a live packet shows the new boot',async()=>{dev.restart({apply:chance(0.5)});if(chance(0.7))dev.finishLoading(false);d.live();}],[d.currentAlive()?0.3:4,'navigate to Current',async()=>d.navigate('projects')],
      [3,'another session records in the active project; a live packet shows its counts',async()=>{const p=dev.projects.find(x=>x.id===dev.active);if(p&&dev.loaded){p.point_count+=1+Math.floor(random()*3);p.feature_count=p.point_count;dev.note('another session: '+p.id+' has '+p.point_count+' points');}d.live();}],
      // The note's one action (R-244): one mount through the route cache, never beside a running read (C3).
      [d.currentAlive()?1.5:0,'Current: Reload',async()=>{if(d.current.reload)d.current.reload();}]);}
    events.push([0.7,'recording '+(dev.recording?'stops':'starts'),async()=>{dev.recording=!dev.recording;}],[0.7,'device will refuse the next write',async()=>{dev.fault=pick(FAULTS);}],[0.3,'summaries stale: list reads refused during maintenance',async()=>{dev.staleSummaries=!dev.staleSummaries;}]);
    events.push([3,'live packet arrives',async()=>{d.live();}],[2,'the page reads the list (trackingFresh)',async()=>{if(dev.loaded)d.catalog();}]);
    if(!d.hidden){events.push([(FOCUS==='current'?0.6:3)*churn,'navigate',async()=>d.navigate(pick(['projects','archive','device','measure']))],[1.5*churn,'hide',async()=>d.hide()]);}else events.push([8,'show',async()=>d.show()]);
    events.push([(FOCUS==='current'?0.15:0.6)*churn,'pagehide (and back from the back-forward cache)',async()=>d.pagehide()],[0.8*churn,'RELOAD',async()=>{for(const req of w.pending(r=>r.stage==='transit'&&r.method==='POST'&&!r.dead))if(chance(0.5))w.deliver(req);w.open();arm();w.doc.api.storageOperationReconcile();}]);
    events.push([1.5,'the CSRF token is forgotten',async()=>{d.api.dropToken();}],[w.down?6:0.6,w.down?'link back':'link down',async()=>{w.down=!w.down;}]);
    for(const [ms,weight] of [[750,4],[2500,3],[5000,4],[8000,2],[30000,1.5],[300000,0.4]])events.push([weight,'clock +'+ms,()=>w.advance(ms)]);
    if(FOCUS){for(let k=events.length-1;k>=0;k--)if(!KEEP[FOCUS].test(events[k][1]))events.splice(k,1);
      if(FOCUS==='monitor'&&d.flows.some(f=>f.kind==='reactivate'&&f.write&&!f.write.clientSettled))events.push([3,'clock +30000 (the monitor’s patience)',()=>w.advance(30000)],[3,'the link is down for 30 s, then back',async()=>{w.down=true;await w.advance(30000);w.down=false;}]);}
    let total=0;for(const event of events)total+=event[0];let at=random()*total,chosen=events[0];for(const event of events){at-=event[0];if(at<0){chosen=event;break;}}
    await step(chosen[1],chosen[2]);
  }
  const during=w.violations.slice(),end=[];
  if(!during.length){
    // Settle: every dialog cancelled, the link up, the device finishes and loads, everything answers, the page shown; a write
    // whose connection died with a device restart ends at its own 300 s deadline, so the settle waits that long once.
    const d=w.doc,close=()=>{for(const dialog of d.modals.filter(m=>m.open))dialog.answer(null);if(d.picker())d.cancelPicker();};w.down=false;w.auto=()=>true;dev.fault=null;dev.staleSummaries=false;close();
    if(d.hidden)d.show();await drain();dev.checkpoint(false);dev.complete();dev.finishLoading(false);dev.startup='ready';dev.loaded=true;d.live();
    for(let round=0;round<8;round++){await w.advance(round===3?301000:15000);dev.complete();dev.finishLoading(false);d.live();close();}await w.settle();close();dev.finishLoading(false);d.live();await w.advance(16000);w.check('settled');
    const s=d.api.storageOperation();
    if(s.state!=='idle')end.push(`I10 the owner is not idle after everything answered: ${d.owner()}`);
    if(d.lineInFlight)end.push('I10 an observation request is still in flight');
    if(d.timers.length)end.push(`I10 ${d.timers.length} timer(s) left`);
    // The listeners on the window go with their runs; only the newest choice of the project may still hold one (E3a).
    // A living Current (the Current model) holds its own pagehide listener (pageLife) besides.
    if(d.win.count('pagehide')>1+(w.current&&d.currentAlive()?1:0))end.push(`I10 ${d.win.count('pagehide')} pagehide listener(s) left on the window`);
    // Every notice the page still shows: none may be left "running" once everything answered (also "Creating project …").
    const latest=new Map();for(const f of d.feedback)latest.set(f.key,f);for(const [key,now] of latest)if(now.kind==='running')end.push(`I10 the page still shows “running” (${key}): ${now.text}`);
    end.push(...w.violations);
  }
  const outcomes={};for(const doc of w.docs)for(const flow of doc.flows)if(flow.storage&&flow.outcome)outcomes[flow.outcome]=(outcomes[flow.outcome]||0)+1;
  const own=dev.restarts.filter(r=>r.own&&r.path!=='/api/config/apply');
  return{seed,trace,during,end,world:w,outcomes,currentReads:w.requests.filter(r=>r.routeRead).length,currentNotes:w.docs.reduce((n,doc)=>n+doc.currentNotes,0),posts:w.requests.filter(r=>r.method==='POST').length,observations:w.requests.filter(r=>r.observation).length,docs:w.docs.length,flows:w.docs.reduce((n,doc)=>n+doc.flows.length,0),
    lateAnswers:w.lateAnswers||0,lateCreates:w.lateCreates||0,lateChoices:w.lateChoices||0,selects:w.requests.filter(r=>r.action==='select_project').length,applyLimit:w.limits.filter(l=>/^LIMIT Apply/.test(l)).length,limits:w.limits.filter(l=>!/^LIMIT Apply/.test(l)).length,
    restarts:dev.restarts.filter(r=>r.path!=='/api/config/apply').length,hotOwn:own.length,hotOwnGap:own.filter(r=>r.ownerAtEmission!=='idle').length,
    hotOwnFirst:own.filter(r=>r.ownerAtEmission==='idle'&&r.storageWriteLater).length,hotOwnWindow:own.filter(r=>r.ownerAtEmission==='idle'&&!r.storageWriteLater&&r.storageWriteLate).length,
    hotOwnOther:own.filter(r=>r.ownerAtEmission==='idle'&&!r.storageWriteLater&&!r.storageWriteLate).length};
}

(async()=>{
  console.log(`storage owner walks${FOCUS?', focus '+FOCUS:''}${MUTANT?'; MUTANT "'+MUTANT+'": '+MUTANTS[MUTANT].breaks:''}${NOVK?'; requestRestart without unit VK':''}: ${RUNS} walks x ${STEPS} steps from seed ${SEED}${LATE?'; with LATE execution (the admission window)':''}`);
  const sum={walks:RUNS,bad:0,steps:0,currentReads:0,currentNotes:0,posts:0,selects:0,observations:0,docs:0,flows:0,lateAnswers:0,lateCreates:0,lateChoices:0,applyLimit:0,limits:0,restarts:0,hotOwn:0,hotOwnGap:0,hotOwnFirst:0,hotOwnWindow:0,hotOwnOther:0,outcomes:{},rules:{}},kinds=new Map(),examples=[];
  for(let i=0;i<RUNS;i++){const run=await walk(SEED+i),found=[...run.during,...run.end];sum.steps+=run.trace.length;
    for(const key of ['currentReads','currentNotes','posts','selects','observations','docs','flows','lateAnswers','lateCreates','lateChoices','applyLimit','limits','restarts','hotOwn','hotOwnGap','hotOwnFirst','hotOwnWindow','hotOwnOther'])sum[key]+=run[key];
    for(const [k,v] of Object.entries(run.outcomes))sum.outcomes[k]=(sum.outcomes[k]||0)+v;
    for(const rule of new Set(found.map(v=>v.split(' ')[0])))sum.rules[rule]=(sum.rules[rule]||0)+1;
    if(found.length){sum.bad++;const kind=found[0].split(' @ ')[0].replace(/#\d+/g,'#n').replace(/flow \d+/g,'flow n').replace(/\(.*$/,'').replace(/“.*$/,'').trim().slice(0,110);kinds.set(kind,(kinds.get(kind)||0)+1);if(examples.length<SHOW&&!examples.some(e=>e.kind===kind))examples.push({kind,run,found});}}
  console.log(`walked ${sum.steps} steps, ${sum.docs} documents, ${sum.flows} user flows, ${sum.posts} POSTs (${sum.selects} select_project), ${sum.observations} observation requests`);
  console.log(`storage runs by their end: ${Object.entries(sum.outcomes).sort().map(([k,v])=>k+' '+v).join(', ')}`);
  console.log(`restarts accepted by the device: ${sum.restarts}; during an own maintenance ${sum.hotOwn} (began while the restart waited ${sum.hotOwnGap}, restart already on its way ${sum.hotOwnFirst}, admission window ${sum.hotOwnWindow}, unexplained ${sum.hotOwnOther})`);
  console.log(`late answers of retired runs (I8 checked on each): ${sum.lateAnswers} storage, ${sum.lateCreates} create, ${sum.lateChoices} ended choice; named limit “Apply during an own storage run”: ${sum.applyLimit}; other named limits met: ${sum.limits}`);
  if(FOCUS==='current')console.log(`Current: ${sum.currentReads} route list reads; the note shown ${sum.currentNotes} times`);
  console.log(`walks with a violated invariant: ${sum.bad} of ${RUNS}`);
  for(const [kind,count] of [...kinds].sort((a,b)=>b[1]-a[1]))console.log(`  ${String(count).padStart(5)} x ${kind}`);
  for(const example of examples){console.log(`\n--- example (seed ${example.run.seed}): ${example.found[0]}`);console.log(example.run.world.lines.slice(-Number(arg('tail',40))).join('\n'));}
  console.log(JSON.stringify(sum));
  process.exit(sum.bad||sum.hotOwnOther||sum.hotOwnFirst||sum.hotOwnGap?1:0);
})().catch(error=>{console.error(error);process.exit(2);});
