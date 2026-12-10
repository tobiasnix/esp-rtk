// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),path=require('path'),audits=require('./audits');
async function selfChecks(browser,artifacts){
  const page=await browser.newPage({viewport:{width:390,height:500}}),results=[];
  const fixture=()=>page.setContent('<style>body{margin:0}#base{position:absolute;left:10px;top:10px;width:200px;height:100px}dialog,#aria{position:fixed;left:0;top:0;margin:0;width:240px;height:180px;background:white;border:2px solid black}button{width:90px;height:48px}.actions{margin-top:30px}</style><main><button id="base" class="readiness-hero">Background</button></main><dialog id="sheet"><div class="actions" data-slot="action-bar"><button id="act">Modal action</button></div></dialog>');
  try{
    await fixture();await page.evaluate(()=>document.querySelector('dialog').showModal());
    const native=await page.evaluate(()=>{const base=document.querySelector('#base'),dialog=document.querySelector('dialog');base.focus();return {modal:dialog.matches(':modal'),backgroundFocusRejected:document.activeElement!==base,hitInsideModal:dialog.contains(document.elementFromPoint(30,30))};});
    assert(native.modal&&native.backgroundFocusRejected&&native.hitInsideModal);
    let findings=await audits.auditOverlap(page);assert.deepStrictEqual(findings,[]);results.push({case:'single-native-modal',native,findings});
    await page.screenshot({path:path.join(artifacts,'modal-positive.png')});
    await page.evaluate(()=>{const r=document.querySelector('#act').getBoundingClientRect(),cover=document.createElement('aside');cover.id='inside-cover';Object.assign(cover.style,{position:'fixed',left:r.left+'px',top:r.top+'px',width:r.width+'px',height:r.height+'px',background:'black',zIndex:100});document.querySelector('dialog').append(cover);});
    findings=await audits.auditOverlap(page);assert(findings.some(row=>row[0]==='inside-cover'&&row[1]==='act'),'active modal actions remain protected');results.push({case:'modal-action-occluder',findings});
    await page.screenshot({path:path.join(artifacts,'modal-action-occluder.png')});
    await page.evaluate(()=>{document.querySelector('#inside-cover').remove();document.querySelector('dialog').close();document.querySelector('#base').focus();});
    assert(await page.locator('#base').evaluate(el=>el===document.activeElement));assert.deepStrictEqual(await audits.auditOverlap(page),[]);
    await fixture();await page.evaluate(()=>document.querySelector('dialog').show());
    findings=await audits.auditOverlap(page);assert(findings.length,'open modeless dialog cannot waive underlay');results.push({case:'modeless',findings});
    await fixture();await page.evaluate(()=>{const d=document.createElement('div');d.id='aria';d.setAttribute('role','dialog');d.setAttribute('aria-modal','true');document.body.append(d);});
    findings=await audits.auditOverlap(page);assert(findings.length,'aria-modal is not native ownership');results.push({case:'aria-modal',findings});
    await fixture();await page.evaluate(()=>{const d=document.createElement('aside');d.id='arbitrary';Object.assign(d.style,{position:'fixed',left:'10px',top:'10px',width:'100px',height:'100px',background:'black'});document.body.append(d);});
    findings=await audits.auditOverlap(page);assert(findings.length,'arbitrary fixed overlay remains a failure');results.push({case:'fixed-overlay',findings});
    await fixture();await page.evaluate(()=>{document.querySelector('dialog').showModal();const d=document.createElement('dialog');d.innerHTML='<button>Second action</button>';document.body.append(d);d.showModal();});
    findings=await audits.auditOverlap(page);assert(findings.length,'stacked modal owners stay conservative');results.push({case:'stacked',findings});
    await fixture();await page.evaluate(()=>{document.querySelector('dialog').showModal();const p=document.createElement('aside');p.id='popover';p.setAttribute('popover','manual');document.body.append(p);p.showPopover();});
    findings=await audits.auditOverlap(page);assert(findings.length,'another top-layer owner stays conservative');results.push({case:'popover-ambiguity',findings});
    await fixture();await page.evaluate(()=>{const host=document.createElement('div');document.body.append(host);const tree=host.attachShadow({mode:'open'});tree.innerHTML='<dialog><button>Shadow action</button></dialog>';tree.querySelector('dialog').showModal();});
    findings=await audits.auditOverlap(page);assert(findings.some(row=>row[1]==='unresolved shadow modal ownership'),'unmodeled shadow actions cannot silently pass');results.push({case:'shadow-ambiguity',findings});
    fs.writeFileSync(path.join(artifacts,'modal-overlap.json'),JSON.stringify(results,null,2)+'\n');
  }finally{await page.close();}
  console.log('visual-modal-overlap=ok');
}
module.exports={selfChecks};
