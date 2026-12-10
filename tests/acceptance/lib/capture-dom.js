// SPDX-License-Identifier: AGPL-3.0-only
// Tooling-only adapter: read the actual native/legacy message nodes and compare
// the intentional v3 stored-record title without inspecting private item models.
function installCaptureDOM(){
 const translated=phrase=>{const key=Object.keys(RtkI18n.dictionaries.en).reverse().find(key=>RtkI18n.dictionaries.en[key]===phrase);return key?RtkI18n.t(key):phrase;};
 const expected=text=>{if(typeof text!=='string')return text;for(const phrase of ['Object point saved','Line point saved',RtkI18n.t('ui.capture_confirmed')])for(const prefix of [phrase,translated(phrase),RtkI18n.v2de[phrase]])if(typeof prefix==='string'&&text.startsWith(prefix+' · '))return RtkI18n.t('measure.saved',{label:text.slice(prefix.length+3)});return text;};
 const label=button=>{const text=button.matches('.kit-button')?button.querySelector(':scope>span:not(.kit-mark)')?.textContent||'':button.textContent,undo=RtkI18n.t('ui.undo_point');return text.startsWith(undo+' · ')?undo:text;};
 const read=node=>{if(!node)return null;const native=node.matches('.kit-capture'),detail=native?node.querySelector(':scope>div>span')?.textContent||'':null;return{kind:['ok','warn','critical','running','info'].find(kind=>node.classList.contains(kind)),text:node.querySelector(native?':scope>div>b':'.feedback-text').textContent,detail:native?detail:[...node.querySelectorAll('.feedback-reasons li')].map(n=>n.textContent).join(' · '),actions:[...node.querySelectorAll(native?':scope>button:not([hidden])':'.feedback-actions button')].map(button=>({text:label(button),disabled:button.disabled,write:button.hasAttribute('data-feedback-write')}))};};
 window.__captureDOM={read,expected,label};
}
module.exports={installCaptureDOM};
