// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),path=require('path');
async function selfChecks(browser,artifacts){
  const audits=require('./audits'),visual=require('./visual'),page=await browser.newPage({viewport:{width:390,height:900}}),results=[];
  const base='<style>body{background:white;color:black}button{width:100px;height:48px}svg{width:24px;height:24px;fill:none;stroke:black;stroke-width:2;stroke-linecap:round}</style>';
  const fullview='<button id="mark" data-state="ready" aria-label="Full view" title="Full view"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M8 3H3v5M16 3h5v5M21 16v5h-5M8 21H3v-5"/></svg></button>';
  const snapshot=()=>visual.structureSnapshot(page,['body'],{});
  const record=async(name,fail)=>{const findings=await audits.auditStateCues(page);assert.equal(findings.length>0,fail,name+': '+JSON.stringify(findings));results.push({name,findings});return findings;};
  try{
    await page.setContent(base+fullview);await record('actual-fullview-corner-symbol',false);const first=await snapshot();
    await page.screenshot({path:path.join(artifacts,'state-cue-actual-corners.png')});
    for(const [name,mutate] of [
      ['empty-svg',()=>document.querySelector('path').remove()],
      ['invisible-svg',()=>document.querySelector('svg').style.opacity='0'],
      ['hidden-svg',()=>document.querySelector('svg').style.visibility='hidden'],
      ['no-ink-svg',()=>document.querySelector('path').setAttribute('d','M3 3')],
      ['unpainted-svg',()=>document.querySelector('svg').style.stroke='none'],
      ['zero-stroke-svg',()=>document.querySelector('svg').style.strokeWidth='0'],
      ['hidden-svg-ancestor',()=>document.querySelector('button').innerHTML='<i style="opacity:0">'+document.querySelector('svg').outerHTML+'</i>'],
      ['label-without-symbol',()=>document.querySelector('svg').remove()],
      ['svg-clipped-by-ancestor',()=>{document.querySelector('button').style.cssText='width:1px;height:1px;overflow:hidden;padding:0;border:0';}],
      ['css-removes-actual-path',()=>document.querySelector('path').style.d='none'],
      ['near-transparent-stroke',()=>document.querySelector('svg').style.strokeOpacity='.001'],
      ['near-transparent-symbol',()=>document.querySelector('svg').style.opacity='.001'],
    ]){await page.setContent(base+fullview);await page.evaluate(mutate);await record(name,true);}
    await page.setContent(base+fullview);await page.evaluate(()=>document.querySelector('button').removeAttribute('aria-label'));await page.evaluate(()=>document.querySelector('button').removeAttribute('title'));await record('unnamed-painted-symbol',true);
    await page.setContent(base+fullview);await page.evaluate(()=>{document.querySelector('button').dataset.state='disabled';document.querySelector('path').setAttribute('d','M6 6l12 12M18 6L6 18');});
    visual.assertCueDifferences([first,await snapshot()]);results.push({name:'different-actual-svg-geometry',pass:true});
    await page.evaluate(()=>{document.querySelector('path').setAttribute('d','M8 3H3v5M16 3h5v5M21 16v5h-5M8 21H3v-5');document.querySelector('svg').style.stroke='red';document.querySelector('button').setAttribute('aria-label','A different invisible label');});
    const recolored=await snapshot();assert.throws(()=>visual.assertCueDifferences([first,recolored]),/identical visible cues/);results.push({name:'svg-color-and-invisible-label-only',pass:true});
    await page.setContent(base+'<button id="mark" data-state="ready">Action</button>');const plain=await snapshot();
    await page.evaluate(()=>{const el=document.querySelector('button');el.dataset.state='disabled';el.style.background='repeating-linear-gradient(135deg,rgb(200,200,200) 0 6px,rgb(240,240,240) 6px 12px)';});
    const hatched=await snapshot();visual.assertCueDifferences([plain,hatched]);results.push({name:'actual-disabled-hard-stop-hatch',pass:true});
    await page.screenshot({path:path.join(artifacts,'state-cue-hard-stop-hatch.png')});
    await page.evaluate(()=>document.querySelector('button').style.background='repeating-linear-gradient(135deg,rgb(210,210,210) 0 6px,rgb(250,250,250) 6px 12px)');
    const recoloredHatch=await snapshot();assert.equal(hatched.roles[0].cue,recoloredHatch.roles[0].cue,'hatch colors do not change its geometry');
    for(const image of ['linear-gradient(135deg,black,white)','repeating-linear-gradient(135deg,white 0 6px,white 6px 12px)']){
      await page.evaluate(image=>document.querySelector('button').style.background=image,image);const mutant=await snapshot();assert.throws(()=>visual.assertCueDifferences([plain,mutant]),/identical visible cues/);
    }results.push({name:'continuous-and-solid-pattern-mutants',pass:true});
    const reason='<button id="control" disabled aria-describedby="why">Capture</button><p id="why">Waiting for receiver fix</p>';
    // Default disabled UA text is translucent and has no own-glyph proof.
    await page.setContent(base+reason);await record('native-default-own-paint-unresolved',true);
    await page.setContent(base+'<style>#control,#why{color:black;background:white;border:0;padding:0;font:16px/24px monospace;text-align:left}</style>'+reason);await record('visible-linked-reason',false);
    for(const [name,mutate] of [
      ['hidden-reason',()=>document.querySelector('#why').hidden=true],
      ['transparent-reason',()=>document.querySelector('#why').style.opacity='0'],
      ['unassociated-page-reason',()=>document.querySelector('#control').removeAttribute('aria-describedby')],
      ['action-is-not-own-reason',()=>document.querySelector('#control').setAttribute('aria-describedby','control')],
    ]){await page.setContent(base+reason);await page.evaluate(mutate);await record(name,true);}
    await page.setContent(base+'<a aria-disabled="true">Import<small data-disabled-reason>Remove a set before importing another</small></a>');await record('native-inline-nested-reason-unresolved',true);
    await page.addStyleTag({content:'a,small{display:block;font:16px/24px monospace;color:black;background:white}'});await record('explicit-nested-reason',false);
    await page.locator('small').evaluate(el=>el.removeAttribute('data-disabled-reason'));await record('arbitrary-subtitle-is-not-reason',true);
    await page.setContent(base+'<button disabled aria-describedby="label"><span id="label">Capture</span></button>');await record('action-label-is-not-reason',true);
    await page.setContent(base+'<fieldset disabled><legend>Configuration</legend><input aria-describedby="why"></fieldset><p id="why">Waiting for correction trial</p>');await record('native-input-own-paint-unresolved',true);
    await page.locator('input').evaluate(el=>el.removeAttribute('aria-describedby'));await record('fieldset-bad-descendant-retained',true);
    const modalFixture=()=>page.setContent(base+'<button id="underlay" disabled>Underlay</button><dialog><button id="inside" disabled aria-describedby="why">Apply</button><p id="why">Waiting for response</p></dialog>');
    await page.setContent(base+'<style>aside::after{content:"";position:fixed;inset:0;background:black}</style><aside></aside><dialog><button id="inside" data-state="ready">Action</button></dialog>');
    await page.locator('dialog').evaluate(el=>el.showModal());await record('native-modal-action-text-above-page-overlay',false);
    await page.addStyleTag({content:'dialog::after{content:"";position:absolute;inset:0;background:black}'});await record('native-modal-action-text-covered-within-dialog',true);
    await modalFixture();await page.locator('dialog').evaluate(el=>el.showModal());const modalFindings=await record('native-modal-reason-paint-unresolved',true);assert(modalFindings.every(row=>row[0]==='inside'),'single native modal still exempts the inert underlay');results.push({name:'single-native-modal-underlay-inert',pass:true});
    await page.locator('#inside').evaluate(el=>el.removeAttribute('aria-describedby'));await record('active-modal-action-still-checked',true);
    await modalFixture();await page.locator('dialog').evaluate(el=>el.show());await record('modeless-has-no-inert-exemption',true);
    await modalFixture();await page.locator('dialog').evaluate(el=>{el.setAttribute('open','');el.setAttribute('aria-modal','true');});await record('aria-modal-has-no-inert-exemption',true);
    await modalFixture();await page.evaluate(()=>{document.querySelector('dialog').showModal();const dialog=document.createElement('dialog');dialog.innerHTML='<button>Top action</button>';document.body.append(dialog);dialog.showModal();});await record('stacked-modal-conservative',true);
    await modalFixture();await page.evaluate(()=>{document.querySelector('dialog').showModal();const popover=document.createElement('aside');popover.setAttribute('popover','manual');popover.textContent='Popover';document.body.append(popover);popover.showPopover();});await record('popover-ambiguity-conservative',true);
    await modalFixture();await page.evaluate(()=>{const host=document.createElement('div');document.body.append(host);const root=host.attachShadow({mode:'open'});root.innerHTML='<dialog><button disabled>Missing shadow reason</button></dialog>';root.querySelector('dialog').showModal();});await record('shadow-modal-unknown-retained',true);
    await page.screenshot({path:path.join(artifacts,'state-cue-shadow-unknown.png')});
  }finally{await page.close();}
  fs.writeFileSync(path.join(artifacts,'state-cues.json'),JSON.stringify(results,null,2)+'\n');
  console.log('visual-state-cues=ok');
}
module.exports={selfChecks};
