// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),contract=require('./visual-other-contract');
function strengthen(states,prove){for(const state of states){const fixture=state.fixture;state.fixture=async(mock,variant)=>contract.bindOwner(contract.control(mock,await fixture?.(mock,variant)||{}));const previous=state.assertState;state.assertState=async(page,variant,c)=>{await contract.prove(page,state,c);await previous?.(page,variant,c);await prove(page,variant,c,state);};}return states;}
async function projects(page,variant,c,state){
 // Plan #116 E1: no projects and no archives is the first start, one state form (S41-3).
 if(state.name.endsWith('first-start')){assert.equal(await page.locator('.projects-first-start [data-part=state]:visible').count(),1);assert.deepStrictEqual(await require('./audits').auditStateForm(page),[]);assert.equal(c.mock.requestLog.filter(r=>r.method==='POST').length,0,'opening a list does not mutate');return;}
 const archive=state.name.includes('archive'),empty=state.name.endsWith('empty');
 assert.equal(await page.locator('.project-library-tabs [aria-selected=true]').getAttribute('href'),archive?'/#archive':'/#projects');
 assert.equal(await page.locator(archive?'.archive-card':'.project-card').count(),empty?0:archive?3:2);
 if(empty){await contract.visible(page,['.project-library-empty']);assert.equal(await page.locator('.project-library-empty button:visible').count(),0);}else{const values=await page.locator(archive?'.archive-card':'.project-card').allTextContents();for(const record of archive?c.mock.tracking.archives:c.mock.tracking.projects)assert(values.some(text=>text.includes(record.name)));}
 assert.equal(c.mock.requestLog.filter(r=>r.method==='POST').length,0,'opening a list does not mutate');
}
async function device(page,variant,c,state){
 if(state.name==='device.overview'){assert.equal(c.mock.status.log_counts.error,2);const badge=page.locator('.device-overview a[href="/#device/diagnostics"] .kit-badge[data-state=critical]');assert.equal(await badge.count(),1);const mark=badge.locator(':scope > [data-state-cue][role=img]');assert.equal(await mark.count(),1);assert(await mark.isVisible());assert(await mark.getAttribute('aria-label'));assert.equal(await badge.locator(':scope > span').nth(1).innerText(),'2');assert.equal(c.mock.live.board.fs_free_bytes,1000);assert.equal(await page.locator('[data-section="status"] .data-row').count(),5);}
 if(state.name==='device.connections-running'){assert.equal(c.mock.status.wifi.role,'fallback');assert.equal(c.mock.live.network.ntrip_state,'connecting');assert.equal(c.mock.live.network.ntrip_trial.state,'running');assert.match(await page.locator('.device-trial').innerText(),/23/);}
 if(state.name==='device.access-blocked'){assert.match(await page.locator('[data-group=access]').innerText(),/7/);assert.equal(await page.locator('.stream-details input[type=password]').count(),0);assert(!/SYNTHETIC_.*SECRET/.test(await page.locator('body').innerText()));}
 if(state.name==='device.info')await contract.visible(page,['[data-section="status"] [data-changelog]']);
}
async function diag(page,variant,c,state){
 if(state.name==='diag.rtcm-stale'){assert.deepEqual(c.mock.rtcmOverride,{stale:true,epoch_age_sec:60});assert.match(await page.locator('.diag-rtcm-state').innerText(),/60[.,]0/);assert.equal(await page.locator('.diag-rtcm-state .kit-mark[data-state=stale]').count(),1);assert.equal(await page.locator('.diag-source-result:visible').count(),0);assert.equal(c.mock.requestLog.filter(r=>r.path==='/api/ntrip/sourcetable').length,0,'provider note never read without request');}
 if(state.name==='diag.log-errors'){assert.equal(c.mock.status.log_counts.error,4);assert.match(await page.locator('.log-layout').innerText(),/4/);assert(await page.locator('.log-entry').count()>0);}
 if(state.name==='diag.recorder'){assert.equal(c.mock.fieldStatus.enabled,false);assert(await page.locator('.field-diagnostics-card button').count()>=3);}
 if(state.name==='diag.console'){assert.match(await page.locator('.module-console').innerText(),/receiver ready/);assert.equal(await page.locator('main input').inputValue(),'$PQTMVERNO*58');assert.equal(c.mock.requestLog.filter(r=>r.path==='/gnss'&&r.method==='POST').length,0);}
}
async function display(page,variant,c,state){if(state.name==='display.http'){assert.equal(await page.evaluate(()=>isSecureContext),false);assert.equal(await page.getByRole('switch').count(),0);assert.equal(await page.locator('[data-card=display] [role=radio]').count(),4);}else if(state.name==='maintenance.scope'){assert.equal(await page.locator('[data-backup-section]').count(),5);assert(!/SYNTHETIC_.*SECRET/.test(await page.locator('body').innerText()));}}
module.exports={strengthen,projects,device,diag,display};
