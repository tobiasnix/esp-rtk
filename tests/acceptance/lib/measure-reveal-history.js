// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),{createMockBoard}=require('./mock-board'),{state,fixture}=require('./measure-fixture');

// Exercise capture geometry with the progress sheet's real Back
// scheduled four rendering opportunities later. No synthetic popstate, scroll,
// history mode, or result is supplied. This exposes the native close-event gap:
// dialog.close() returns before its sheetHistory close listener queues the Back.
// The extra frames delay the native operation under test, never an assertion.
async function revealHistory(browser,html){
 for(const theme of ['light','dark','high-contrast'])for(const language of ['en','de']){
  const mock=fixture(createMockBoard({html})),page=await browser.newPage({viewport:{width:language==='de'?320:360,height:language==='de'?480:800}}),errors=[];
  page.on('pageerror',error=>errors.push(error.message));state(mock,'ready');
  mock.captureState={epoch:'a1b2c3d4',stack:[],order:40};mock.live.capacity={used:4900,limit:5000,remaining:100,percent:98,writable:true,level:'critical'};
  let release;mock.actionAnswers.add_asset={hold:new Promise(resolve=>release=resolve)};
  await page.addInitScript(({theme,language})=>{localStorage.setItem('rtk-theme',theme);localStorage.setItem('rtk-language',language);},{theme,language});
  await page.addInitScript(()=>{
   const state=window.__revealHistory={trace:[],pending:false,armed:false,backs:0,early:[]};
   const record=type=>{const node=document.querySelector('#shell-capture>.feedback-item'),rect=node?.getBoundingClientRect();state.trace.push({type,y:scrollY,top:rect?.top,bottom:rect?.bottom,sheet:!!history.state?.rtkSheet,pending:state.pending});};
   const close=HTMLDialogElement.prototype.close;
   HTMLDialogElement.prototype.close=function(...args){
    if(this.open&&this.matches('.measurement-sheet')){
     state.armed=true;record('progress-close-called');
     this.addEventListener('close',()=>record('progress-close-event'),{once:true});
    }
    return close.apply(this,args);
   };
   const back=history.back.bind(history);
   history.back=function(){
    if(!state.armed)return back();
    state.armed=false;state.pending=true;state.backs++;record('progress-back-queued');
    addEventListener('popstate',()=>{state.pending=false;record('progress-native-popstate');},{once:true});
    // Bounded scheduling perturbation; the browser still performs its own
    // traversal, popstate delivery, and persisted scroll restoration.
    requestAnimationFrame(()=>requestAnimationFrame(()=>requestAnimationFrame(()=>requestAnimationFrame(()=>{record('progress-native-back');back();}))));
   };
   const scroll=Element.prototype.scrollIntoView;
   Element.prototype.scrollIntoView=function(options){
    if(this.matches('#shell-capture>.feedback-item')){
     record('reveal');if(state.pending)state.early.push(state.trace.at(-1));
    }
    return scroll.call(this,options);
   };
   addEventListener('scroll',()=>record('native-scroll'),true);
  });
  await page.route('http://local.test/**',mock.fixture);
  try{
   await page.goto('http://local.test/#measure');await page.waitForSelector('.readiness-hero.ready');
   await page.evaluate(()=>__measureTest.showFeedback({key:'action',kind:'critical',text:'Other failure'}));
   await page.locator('[data-action=object-point]').focus();await page.keyboard.press('Enter');
   await page.locator('dialog.asset-sheet [name=name]').fill('Owned result');
   const posted=page.waitForRequest(request=>request.method()==='POST'&&new URL(request.url()).pathname==='/api/tracking');
   await page.locator('dialog.asset-sheet button[type=submit]').focus();await page.keyboard.press('Enter');
   const request=(await posted).postDataJSON();await page.waitForFunction(()=>__measureTest.refs().activation?.origin);
   assert.equal(await page.evaluate(()=>__measureTest.refs().activation.origin.requestId),request.request_id);
   await page.evaluate(()=>{window.__intentOwner=__measureTest.refs();window.__beforeResultFocus=document.activeElement;});
   release();await page.waitForFunction(()=>!__intentOwner.activation);
   await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(resolve)));
   const result=await page.evaluate(()=>{const node=document.querySelector('#shell-capture>.feedback-item'),rect=node.getBoundingClientRect();return{top:rect.top,bottom:rect.bottom,header:document.querySelector('.app-header').getBoundingClientRect().bottom,limit:document.querySelector('#mobile-nav').getBoundingClientRect().top,placement:document.querySelector('#shell-bottom').dataset.placement,history:__revealHistory,focus:document.activeElement===__beforeResultFocus||__beforeResultFocus.closest('dialog.measurement-sheet')&&!__beforeResultFocus.isConnected&&document.activeElement===document.body};});
   console.log('measure-reveal-history-trace='+JSON.stringify({theme,language,...result}));
   assert.deepStrictEqual(result.history.early,[],'owned result must wait for its progress sheet native history settlement');
   assert.equal(result.history.backs,1);assert.equal(result.history.pending,false);
   assert.equal(result.history.trace.filter(row=>row.type==='progress-native-popstate').length,1,'native traversal completed');
   assert.equal(result.history.trace.filter(row=>row.type==='reveal').length,1,'exact owned result reveals once');
   assert(result.focus,'settlement and reveal preserve focus');assert.equal(result.placement,'flow');
   assert(result.top>=result.header-.5&&result.bottom<=result.limit+.5,JSON.stringify(result));
   assert.deepStrictEqual(errors,[]);console.log('measure-reveal-history='+language+'/'+theme);
  }finally{release();mock.releaseLive();await page.close();}
 }
 console.log('measure-reveal-history=6-cases+native-close+native-back+restoration');
}
module.exports={revealHistory};
