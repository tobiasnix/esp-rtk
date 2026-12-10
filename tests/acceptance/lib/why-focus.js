// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),path=require('path');
const {createMockBoard}=require('./mock-board');
const {scenario,withWhyFixture}=require('./why-fixture');

// Dialog containment alone misses clipping by an inner scrollport. Measure the
// actual keyboard focus outline against every ancestor that can clip its paint.
function focusedGeometry(){
  const node=document.activeElement,style=getComputedStyle(node),box=node.getBoundingClientRect();
  const extent=style.outlineStyle==='none'?0:Math.max(0,parseFloat(style.outlineWidth)+parseFloat(style.outlineOffset));
  const ring={left:box.left-extent,top:box.top-extent,right:box.right+extent,bottom:box.bottom+extent};
  const clip={left:0,top:0,right:innerWidth,bottom:innerHeight},ancestors=[];
  for(let parent=node.parentElement;parent;parent=parent.parentElement){
    const css=getComputedStyle(parent),rect=parent.getBoundingClientRect();
    if(css.overflowX!=='visible'){
      clip.left=Math.max(clip.left,rect.left+parent.clientLeft);
      clip.right=Math.min(clip.right,rect.left+parent.clientLeft+parent.clientWidth);
    }
    if(css.overflowY!=='visible'){
      clip.top=Math.max(clip.top,rect.top+parent.clientTop);
      clip.bottom=Math.min(clip.bottom,rect.top+parent.clientTop+parent.clientHeight);
    }
    if(css.overflowX!=='visible'||css.overflowY!=='visible')ancestors.push({node:parent.className,clientHeight:parent.clientHeight,scrollHeight:parent.scrollHeight,scrollTop:parent.scrollTop});
  }
  return {text:node.textContent.trim(),visible:node.matches(':focus-visible'),outlineWidth:parseFloat(style.outlineWidth),
    outside:Math.max(clip.left-ring.left,clip.top-ring.top,ring.right-clip.right,ring.bottom-clip.bottom),ring,clip,ancestors};
}
async function checkFocus(page,label){
  const result=await page.evaluate(focusedGeometry);
  assert(result.visible&&result.outlineWidth>0,label+' keyboard outline present');
  assert(result.outside<=.5,label+' full focus ring clears every clipping ancestor: '+JSON.stringify(result));
  return result;
}
// #112 B2: the disclosure on the gate card instead of the sheet. Keyboard focus on its summary and on every action of its body
// keeps a full focus ring at short heights, also when the asynchronous status grows the content.
const W='.readiness-hero details.kit-disclosure';
async function focusRegression(browser,html,artifacts){
  const results=[];
  for(const [width,height] of [[320,900],[320,480],[640,360],[640,320],[640,300]])
    for(const [language,theme] of [['de','light'],['en','dark'],['de','high-contrast']])
      for(const state of ['float','network-error','incomplete']){
        const label=`${state}-${width}x${height}-${language}-${theme}`;
        const mock=withWhyFixture(createMockBoard({html})),page=await browser.newPage({viewport:{width,height},reducedMotion:'reduce'});
        scenario(mock,state);if(state==='network-error')mock.status.stats.last_ntrip_error='ECONNRESET <&>: connection closed by caster while waiting for correction data';if(state==='incomplete')mock.live.network.ntrip_config=null;
        const held=mock.holdNext(route=>route==='/status');
        try{
          await page.addInitScript(([language,theme])=>{localStorage.setItem('rtk-language',language);localStorage.setItem('rtk-theme',theme);},[language,theme]);
          await page.route('http://local.test/**',mock.fixture);
          await page.goto('http://local.test/#measure/why');await page.waitForSelector(W+'[open]');await held.arrived;
          await page.keyboard.press('Tab');await page.locator(W+'>summary').evaluate(node=>node.focus());
          const before=await page.locator(W).evaluate(node=>node.scrollHeight);
          const initial=await checkFocus(page,label+' summary before status');
          held.release();
          await page.waitForFunction(selector=>document.querySelector(selector).innerText.includes(RtkI18n.t('why.log_count',{count:3})),W);
          mock.blockLive();
          const after=await page.locator(W).evaluate(node=>node.scrollHeight);
          assert(after>=before,label+' asynchronous status preserves or grows content');
          if(state==='network-error')assert(after>before,label+' real asynchronous diagnostic details grow content');
          assert(await page.locator(W+'>summary').evaluate(node=>node===document.activeElement),label+' status growth retains the summary focus');
          const grown=await checkFocus(page,label+' after status growth'),stops=[],visited=new Set();let diagnostics=false;
          const actions=await page.locator(W+' .kit-disclosure-body button:not([hidden])').count();
          for(let index=0;index<8;index++){
            await page.keyboard.press('Tab');
            const target=await page.evaluate(selector=>{
              const node=document.activeElement,buttons=[...document.querySelectorAll(selector+' .kit-disclosure-body button:not([hidden])')];
              return {action:buttons.indexOf(node),diagnostics:buttons.indexOf(node)>=0&&node.textContent===RtkI18n.t('ui.cause_action_diagnostics')};
            },W);
            if(target.action>=0){
              // Scroll into view can settle on the next paint. Check the same
              // focused node again later to catch persistent short-height clips.
              await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
              stops.push(await checkFocus(page,label+' Tab '+index));visited.add(target.action);
              if(target.diagnostics){diagnostics=true;await page.waitForTimeout(100);stops.push(await checkFocus(page,label+' settled diagnostics'));}
            }
          }
          assert.equal(visited.size,actions,label+' keyboard reaches every action of the disclosure');
          assert.equal(actions,state==='incomplete'?3:2,label+' connections and log, diagnostics when available');
          assert.equal(diagnostics,state==='incomplete',label+' keyboard reaches internal diagnostics when available');
          results.push({label,before,after,initial,grown,stops});
        }finally{held.release();mock.releaseLive();await page.close();}
      }
  fs.writeFileSync(path.join(artifacts,'why-focus-regression.json'),JSON.stringify(results,null,2)+'\n');
  console.log('why-focus-regression='+results.length);
}
module.exports={focusRegression};
