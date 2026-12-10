// SPDX-License-Identifier: AGPL-3.0-only
// #112 L1b b1 (B1, B3): the gate card names the block reason once, a locked button carries it, the last point has its Undo.
// Selector moves (old -> new): .measure-footer>.action-reason / #measure-action-reason -> the locked button's .kit-reason (B1);
// .measure-next, the card's "Why not?" button and .measure-readiness-head -> gone (B2: the disclosure W on the card); .hero-freshness ->
// .field-age; .measure-refusal -> .field-reason; .status-last -> [data-field-last] (B3, the class stays).
const assert=require('assert'),{createMockBoard}=require('./mock-board'),{state,fixture}=require('./measure-fixture'),audits=require('./audits');
async function open(browser,html,name,width=390){
 const mock=fixture(createMockBoard({html})),page=await browser.newPage({viewport:{width,height:900}}),errors=[];page.on('pageerror',e=>errors.push(e.message));state(mock,name);
 await page.route('http://local.test/**',mock.fixture);await page.goto('http://local.test/#measure');await page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')==='false');await page.waitForSelector('.readiness-hero');
 return{mock,page,errors};
}
const occurrences=(text,part)=>part?text.split(part).length-1:0,WHY='.readiness-hero details.kit-disclosure';
// measure.reason-once: the gate's reason stands once on the visible page (main + bar), never in the pill, no footnote.
async function reasonOnce(browser,html){
 for(const width of [390,1280]){const {mock,page,errors}=await open(browser,html,'rtk_fixed_required',width);
  try{await page.waitForSelector('.readiness-hero.blocked .field-reason:not([hidden])');const seen=await page.evaluate(()=>({reason:document.querySelector('.readiness-hero .field-reason').innerText.trim(),
    text:document.querySelector('#app-main').innerText.replace(document.querySelector('.conditions')?.innerText||'\u0000','')+'\n'+document.querySelector('#shell-action-bar').innerText,pill:document.querySelector('#live-state').innerText,
    old:document.querySelectorAll('.measure-next,.action-reason,#measure-action-reason,.measure-footer').length}));
   assert(seen.reason,'measure.reason-once '+width+' the hero names a reason');assert.equal(occurrences(seen.text,seen.reason),1,'measure.reason-once '+width+' the reason stands once: '+JSON.stringify(seen.text));
   assert(!seen.pill.includes(seen.reason),'measure.reason-once '+width+' the pill does not repeat it');assert.equal(seen.old,0,'measure.reason-once '+width+' no footnote, no next step');
   // #112 B2: closed, the Why summary names the step, not the reason (counted above); opened, the reason is added only inside
   // the disclosure: in its cause card and in the red step of its list (the kit shows every step's detail).
   await page.locator(WHY+'>summary').click();await page.waitForSelector(WHY+'[open]');
   const opened=await page.evaluate(([reason,why])=>{const count=text=>text.split(reason).length-1,body=document.querySelector(why+' .kit-disclosure-body');
    const text=document.querySelector('#app-main').innerText.replace(document.querySelector('.conditions')?.innerText||'\u0000','')+'\n'+document.querySelector('#shell-action-bar').innerText;
    return{all:count(text),body:count(body.innerText),cause:count(body.querySelector('.why-cause').innerText),steps:count(body.querySelector('.kit-steps').innerText),summary:count(document.querySelector(why+'>summary').innerText)};},[seen.reason,WHY]);
   assert.deepStrictEqual(opened,{all:3,body:2,cause:1,steps:1,summary:0},'measure.reason-once '+width+' opened: once outside, inside only in the cause and its step');
   assert.deepStrictEqual(errors,[],'measure.reason-once errors');
  }finally{mock.releaseLive();await page.close();}}
}
// measure.locked-button-reason: the locked primary button says "Locked · …" as its only line; a lost link says why the same way.
async function lockedButtonReason(browser,html){
 const {mock,page,errors}=await open(browser,html,'rtk_fixed_required');
 try{const prefix=await page.evaluate(()=>RtkI18n.t('measure.locked',{reason:''}));const lines=()=>page.evaluate(()=>{const b=document.querySelector('#shell-action-bar button[data-action="object-point"]');return{disabled:b.disabled,lines:[...b.querySelectorAll('small')].filter(n=>!n.hidden&&n.innerText.trim()).map(n=>n.innerText.trim())};});
  await page.waitForFunction(()=>document.querySelector('#shell-action-bar button[data-action="object-point"]')?.disabled);let seen=await lines();
  assert.equal(seen.lines.length,1,'measure.locked-button-reason one subtitle line '+JSON.stringify(seen));assert(seen.lines[0].startsWith(prefix)&&seen.lines[0].length>prefix.length,'measure.locked-button-reason names the reason '+JSON.stringify(seen));
  assert.deepStrictEqual(await audits.auditDisabledReason(page,'#shell-action-bar *'),[],'measure.locked-button-reason every locked control says why');
  mock.blockLive();await page.evaluate(()=>__measureTest.ageLost());const lost=await page.evaluate(()=>RtkI18n.t('measure.locked',{reason:RtkI18n.t('ui.link_lost')}));
  await page.waitForFunction(text=>[...document.querySelectorAll('#shell-action-bar button[data-action="object-point"] small')].some(n=>!n.hidden&&n.innerText.trim()===text),lost);seen=await lines();
  assert.deepStrictEqual(seen.lines,[lost],'measure.locked-button-reason a lost link: '+JSON.stringify(seen));assert.deepStrictEqual(errors,[],'measure.locked-button-reason errors');
 }finally{mock.releaseLive();await page.close();}
}
// measure.last-point-undo / -409 (B3, R-S03-07): the last point card carries its own Undo; the bar has none.
async function lastPointUndo(browser,html){
 const {mock,page,errors}=await open(browser,html,'ready');mock.captureState={epoch:'a1b2c3d4',stack:[],order:40};
 try{const asset=()=>page.locator('dialog.asset-sheet[open]'),card=page.locator('[data-field-last]'),undo=card.locator('button[data-feedback-write]');
  const capture=async name=>{await page.locator('#shell-action-bar [data-action="object-point"]').click();await asset().waitFor();await asset().getByRole('radio').first().click();await asset().locator('[name=name]').fill(name);
   await asset().locator('.sheet-actions button[type=submit]').click();await asset().waitFor({state:'detached'});await page.waitForFunction(name=>document.querySelector('#shell-capture .feedback-item.ok')?.innerText.includes(name),name);
   await page.waitForFunction(name=>{const c=document.querySelector('[data-field-last]');return c&&!c.hidden&&c.innerText.includes(name);},name);};
  await capture('Card one');const label=await page.evaluate(()=>RtkI18n.t('ui.undo_point'));
  assert.equal((await undo.innerText()).split('\n')[0],label,'measure.last-point-undo the card offers Undo');assert(await undo.isEnabled(),'measure.last-point-undo Undo is free');
  assert.equal(await page.locator('[data-action="undo-last"]').count(),0,'measure.last-point-undo no Undo in the bar');
  // rc31 finding 2: the Undo label never breaks inside its word; the card's text column wraps instead, and nothing overflows.
  const undoLayout=()=>page.evaluate(()=>{const card=document.querySelector('[data-field-last]'),b=card.querySelector('button[data-feedback-write]'),t=document.createTreeWalker(b,NodeFilter.SHOW_TEXT).nextNode(),r=document.createRange();r.selectNodeContents(t);
   return{text:t.textContent,lines:new Set([...r.getClientRects()].map(x=>Math.round(x.top))).size,over:card.scrollWidth>card.clientWidth||document.documentElement.scrollWidth>innerWidth};});
  for(const lang of ['en','de']){await page.evaluate(l=>RtkI18n.setLanguage(l),lang);const want=await page.evaluate(()=>RtkI18n.t('ui.undo_point'));await page.waitForFunction(w=>document.querySelector('[data-field-last] button[data-feedback-write]')?.innerText.split('\n')[0]===w,want);
   for(const width of [320,360,390]){await page.setViewportSize({width,height:900});const got=await undoLayout();assert.deepStrictEqual([got.text,got.lines,got.over],[want,1,false],'measure.last-point-undo Undo stays one word on one line '+lang+' '+width);}}
  await page.evaluate(()=>RtkI18n.setLanguage('en'));await page.setViewportSize({width:390,height:900});await page.waitForFunction(w=>document.querySelector('[data-field-last] button[data-feedback-write]')?.innerText.split('\n')[0]===w,label);
  assert.notEqual(await page.evaluate(()=>document.activeElement&&document.activeElement.closest('[data-field-last]')?'card':'other'),'card','measure.last-point-undo the capture does not move the focus to the card');
  const candidate=structuredClone(mock.serverUndoCandidate());await undo.click();await page.waitForFunction(()=>document.querySelector('#shell-capture').innerText.includes('removed'));
  const sent=mock.trackingPostLog.at(-1);assert.equal(sent.action,'undo','measure.last-point-undo sends undo');for(const key of mock.UNDO_FIELDS)assert.strictEqual(sent.expect[key],candidate[key],'measure.last-point-undo identity '+key);
  assert.equal(mock.captureState.stack.length,0,'measure.last-point-undo the point is removed');await page.waitForFunction(()=>document.querySelector('[data-field-last]').hidden);
  // -409: the device refuses because the last point changed; nothing is removed and the page says so.
  await capture('Card two');const saved=structuredClone(mock.serverUndoCandidate());mock.actionAnswers.undo={status:409,body:{error:'undo_candidate_changed',message:'The last recorded point changed. Nothing was removed.'}};
  const changed=await page.evaluate(()=>RtkI18n.t('ui.undo_changed'));await undo.click();await page.waitForFunction(text=>document.body.innerText.includes(text),changed);
  assert.deepStrictEqual(mock.serverUndoCandidate(),saved,'measure.last-point-undo-409 nothing removed');assert.deepStrictEqual(errors,[],'measure.last-point-undo errors');
 }finally{delete mock.actionAnswers.undo;mock.releaseLive();await page.close();}
}
// rc31 fix round 1 (R-276 1): with an 80-character name that has no break, free and locked, at 100 % and 200 % text size
// (every HTML text box scaled, audits.enlargeText), in EN and DE at 320/350/360/390 px (350: fix round 2, R-277 P3): no text of the card leaves it or the
// viewport and the card does not scroll sideways (the page as a whole at 100 %; at 200 % other parts of the measure page
// overflow, outside this card), the name column keeps >= 80 px, the Undo label stays on one line, the button keeps the
// 48-px minimum; a locked button shows its whole reason.
async function lastPointUndoFits(browser,html){
 const {mock,page,errors}=await open(browser,html,'ready');mock.captureState={epoch:'a1b2c3d4',stack:[],order:40};const name='W'.repeat(80);
 try{const asset=page.locator('dialog.asset-sheet[open]');await page.locator('#shell-action-bar [data-action="object-point"]').click();await asset.waitFor();await asset.getByRole('radio').first().click();await asset.locator('[name=name]').fill(name);
  await asset.locator('.sheet-actions button[type=submit]').click();await asset.waitFor({state:'detached'});await page.waitForFunction(name=>{const c=document.querySelector('[data-field-last]');return c&&!c.hidden&&c.innerText.includes(name);},name);
  const layout=factor=>page.evaluate(factor=>{const card=document.querySelector('[data-field-last]'),row=card.querySelector('.field-last-row'),column=row.firstElementChild,b=row.querySelector('button[data-feedback-write]'),label=RtkI18n.t('ui.undo_point');
   const walker=document.createTreeWalker(b,NodeFilter.SHOW_TEXT);let t=walker.nextNode();while(t&&t.textContent!==label)t=walker.nextNode();const lines=node=>{if(!node)return 0;const r=document.createRange();r.selectNodeContents(node);return new Set([...r.getClientRects()].map(x=>Math.round(x.top))).size;};
   const box=b.getBoundingClientRect(),reason=b.querySelector('.kit-reason');
   return{label:lines(t),column:Math.floor(column.getBoundingClientRect().width)>=80,button:box.width>=48&&box.height>=48,card:card.scrollWidth>card.clientWidth,row:row.scrollWidth>row.clientWidth,page:factor===1&&document.documentElement.scrollWidth>innerWidth,
    spill:(()=>{const out=[],edge=Math.min(innerWidth,card.getBoundingClientRect().right)+0.5,w=document.createTreeWalker(card,NodeFilter.SHOW_TEXT),r=document.createRange();for(let n=w.nextNode();n;n=w.nextNode()){r.selectNodeContents(n);if(r.getBoundingClientRect().right>edge)out.push(n.textContent.slice(0,20));}return out;})(),
    reason:reason&&!reason.hidden&&reason.offsetParent?reason.innerText.trim():'',inside:!reason||reason.scrollWidth<=reason.clientWidth};},factor);
  for(const locked of [false,true]){mock.live.measurement_progress=locked?{active:true,mode:'fixed',phase:'collecting',collected:2,total:5,elapsed_sec:8,rejected_samples:1,waiting_reasons:[]}:{active:false,collected:0,total:5};
   await page.waitForFunction(locked=>document.querySelector('[data-field-last] button[data-feedback-write]')?.disabled===locked,locked);
   for(const lang of ['en','de']){await page.evaluate(l=>RtkI18n.setLanguage(l),lang);const want=await page.evaluate(locked=>({label:RtkI18n.t('ui.undo_point'),prefix:locked?RtkI18n.t('measure.locked',{reason:''}):''}),locked);
    await page.waitForFunction(w=>{const b=document.querySelector('[data-field-last] button[data-feedback-write]'),r=b&&b.querySelector('.kit-reason')?.innerText.trim()||'';return b&&b.innerText.split('\n')[0]===w.label&&(w.prefix?r.startsWith(w.prefix)&&r.length>w.prefix.length:r==='');},want);
    want.reason=locked?await page.evaluate(()=>document.querySelector('[data-field-last] button[data-feedback-write] .kit-reason').innerText.trim()):'';
    for(const factor of [1,2])for(const width of [320,350,360,390]){await page.setViewportSize({width,height:900});await audits.enlargeText(page,factor);const got=await layout(factor),where=(locked?'locked ':'free ')+lang+' '+width+' '+factor*100+' %';
     assert.deepStrictEqual(got,{label:1,column:true,button:true,card:false,row:false,page:false,spill:[],reason:want.reason,inside:true},'measure.last-point-undo-fits '+where+' '+JSON.stringify(got));}
    await audits.enlargeText(page,1);}}
  assert.deepStrictEqual(errors,[],'measure.last-point-undo-fits errors');
 }finally{await page.evaluate(()=>RtkI18n.setLanguage('en')).catch(()=>{});mock.releaseLive();await page.close();}
}
async function card(browser,html){await reasonOnce(browser,html);await lockedButtonReason(browser,html);await lastPointUndo(browser,html);await lastPointUndoFits(browser,html);console.log('measure-card=ok');}
module.exports={card};
