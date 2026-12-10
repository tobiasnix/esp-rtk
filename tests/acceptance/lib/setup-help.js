// SPDX-License-Identifier: AGPL-3.0-only
// #115 T2.3 (R-S05-04): every field of the field setup card shows one short help line (at most 28 characters, one
// line at 320 px in EN and DE, never cut off); the long help, including the warning about a wrong frame, sits in a
// closed details behind a "?" summary of at least 48 × 48 px named "More about <field>", which Tab + Enter opens and
// closes.
const assert=require('assert'),audits=require('./audits'),{open}=require('./setup-rule-commands');
const SHORT={antenna_height_m:'setup.height_short',reference_frame:'setup.frame_short',reference_frame_epoch:'setup.epoch_short'};
const LONG={antenna_height_m:['ui.antenna_height_help','setup.height_empty'],reference_frame:['setup.frame_help','ui.field_setup_points_keep'],reference_frame_epoch:['ui.frame_epoch_help']};
const SCOPE='[data-card="field-setup"] *';
// What each field shows: its visible small lines, the one-line probe, the summary and the closed details.
const fields=page=>page.evaluate(()=>[...document.querySelectorAll('[data-card="field-setup"] .setup-field')].map(node=>{
 const smalls=[...node.querySelectorAll('small')].filter(item=>item.checkVisibility()),help=smalls[0],probe=help.cloneNode();probe.removeAttribute('id');probe.textContent='x';help.after(probe);
 const one=probe.getBoundingClientRect().height;probe.remove();
 const details=node.querySelector('details.setup-help'),summary=details.querySelector('summary'),box=summary.getBoundingClientRect(),input=node.querySelector('input'),field=input.getBoundingClientRect();
 return{name:input.name,label:node.querySelector('.kit-field>span').textContent,smalls:smalls.length,text:help.textContent,oneLine:help.getBoundingClientRect().height<=one+1,fits:help.scrollWidth<=help.clientWidth,overflow:getComputedStyle(help).textOverflow,
  open:details.open,aria:summary.getAttribute('aria-label'),mark:summary.textContent,size:[box.width>=47.5,box.height>=47.5],apart:box.bottom<=field.top||box.top>=field.bottom||box.right<=field.left||box.left>=field.right,long:details.querySelector('p').textContent,longShown:details.querySelector('p').checkVisibility()};}));
const focused=page=>page.evaluate(()=>{const node=document.activeElement;return node&&node.tagName==='SUMMARY'?node.closest('.setup-field').querySelector('input').name:null;});
async function helpBehindQuestionMark(browser,html,fixture){
 for(const width of [320,390])for(const language of ['en','de']){
  const session=await open(browser,html,fixture,{language,width}),{page,words}=session,label=language+' '+width;
  try{
   assert.equal(await page.locator('[data-card="field-setup"] details.setup-help').count(),3,label+': three help details');
   const shown=await fields(page);
   assert.deepEqual(shown.map(field=>field.name),Object.keys(SHORT),label+': one help per field');
   for(const field of shown){
    const at=label+' '+field.name;
    assert.equal(field.smalls,1,at+': exactly one short help');
    assert.equal(field.text,words[SHORT[field.name]],at+': the short help');
    assert(field.text.length<=28,at+': at most 28 characters');
    assert(field.oneLine,at+': one line');
    assert(field.fits,at+': not cut off');
    assert.notEqual(field.overflow,'ellipsis',at+': no text-overflow');
    assert.equal(field.open,false,at+': details closed');
    assert.equal(field.aria,words['setup.help_more'].replace('{field}',field.label),at+': summary named after the field');
    assert.equal(field.mark,'?',at+': question mark');
    assert.deepEqual(field.size,[true,true],at+': 48 px summary');
    assert(field.apart,at+': the summary does not cover the input');
    assert.equal(field.long,LONG[field.name].map(key=>words[key]).join(' '),at+': the long help');
    assert.equal(field.longShown,false,at+': long help hidden');
   }
   assert.deepEqual(await audits.auditMinFontSize(page,{scope:SCOPE}),[],label+': font sizes closed');
   for(const field of shown){
    const at=label+' '+field.name;
    await page.locator('[data-card="field-setup"] input[name="'+field.name+'"]').focus();
    await page.keyboard.press('Tab');
    assert.equal(await focused(page),field.name,at+': Tab reaches the question mark');
    await page.keyboard.press('Enter');
    await page.waitForFunction(name=>document.querySelector('input[name="'+name+'"]').closest('.setup-field').querySelector('details').open,field.name);
   }
   assert.deepEqual((await fields(page)).map(field=>[field.open,field.longShown]),[[true,true],[true,true],[true,true]],label+': Enter opens');
   assert.deepEqual(await audits.auditMinFontSize(page,{scope:SCOPE}),[],label+': font sizes open');
   for(const field of shown){
    await page.locator('[data-card="field-setup"] input[name="'+field.name+'"]').focus();
    await page.keyboard.press('Tab');
    await page.keyboard.press('Enter');
    await page.waitForFunction(name=>!document.querySelector('input[name="'+name+'"]').closest('.setup-field').querySelector('details').open,field.name);
   }
   assert.deepEqual(await audits.auditFocus(page,40),[],label+': focus');
   assert.deepEqual(session.errors,[],label+': no page error');
  }finally{await session.close();}
 }
 console.log('field-setup-help=ok');
}
module.exports={main:helpBehindQuestionMark,helpBehindQuestionMark};
