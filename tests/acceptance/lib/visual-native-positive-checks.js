// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),path=require('path'),cp=require('child_process');
const native=require('./visual-native-certificate'),visual=require('./visual'),policy=require('./visual-provisional'),audits=require('./audits'),{createMockBoard}=require('./mock-board');
async function fixture(browser,name,theme,run){
  const state=visual.collectStates(undefined,{pending:true}).find(item=>item.name===name),variant={width:390,theme,language:'de'};
  assert(state);const context=await native.createContext(browser,{viewport:{width:390,height:900},locale:'de-DE',timezoneId:'UTC',serviceWorkers:'block'}),page=await context.newPage(),errors=[];
  page.setDefaultTimeout(5000);page.setDefaultNavigationTimeout(10000);page.on('pageerror',error=>errors.push(error.message));
  const html=cp.execFileSync('python3',['-c','import ui;print(ui.APP_V2,end="")'],{encoding:'utf8'}),mock=createMockBoard({html});let control;
  try{
    control=await state.fixture(mock,variant);await native.prepare(page,state,control,html);await visual.installDeterminism(page,variant);
    await policy.routeLocal(page,mock,{origin:'http://local.test',csp:policy.productionCsp(process.cwd()),errors});
    await page.goto('http://local.test/#'+state.route);await page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')!=='true');
    if(state.prepare)await state.prepare(page,variant,control);if(typeof state.ready==='function')await state.ready(page,variant,control);else if(state.ready)await page.waitForSelector(state.ready);
    if(control.freezeProducer)await control.freezeProducer(page,variant,control);await state.assertState(page,variant,control);await visual.freezeCapture(page,control);await state.assertState(page,variant,control);
    await native.seal(page);assert.deepEqual(errors,[]);
    return await run({page,control,state,variant,scope:'.config-fields'});
  }catch(error){error.message+='; browser errors: '+JSON.stringify(errors);throw error;}
  finally{if(control?.cleanup)await control.cleanup(page).catch(()=>{});await context.close();}
}
async function rejected(page,scope,reason){
  const certificates=await native.inspect(page),findings=await audits.auditNonText(page,scope);
  assert(findings.length,'uncertified target must retain its boundary obligation');
  if(reason)assert(certificates.some(row=>row.reason?.includes(reason)),JSON.stringify(certificates));
  return {certificates,findings};
}
async function reversible({page,control,scope}){
  const checks=[],first=scope.split(',')[0];
  const baseline=async()=>assert.deepEqual(await audits.auditNonText(page,scope),[]);
  assert.throws(()=>native.transform(control,'wrong served source'),/exact fixture preimage/);
  assert(await page.evaluate(()=>!globalThis.__nativeCertificateApp&&!globalThis.__nativeCertificateI18n&&!globalThis.__nativeCertificateAudit),'all public bridges consumed');
  // A copied DOM, model methods or forged public bridge cannot populate the
  // private identity map handed directly to the host audit.
  await page.evaluate(selector=>{const original=document.querySelector(selector),copy=original.cloneNode(true);Object.assign(copy,{kitModel:original.kitModel,update:original.update});original.after(copy);copy.id='native-forgery';globalThis.__nativeCertificateAudit=()=>()=>()=>true;},first);
  assert((await audits.auditNonText(page,'#native-forgery')).length);checks.push('copied DOM/model and forged bridge rejected');
  await page.evaluate(()=>{document.querySelector('#native-forgery').remove();delete globalThis.__nativeCertificateAudit;});await baseline();
  for(const [owner,attribute,value] of [['target','tabindex','0'],['main','tabindex','0'],['main','role','button'],['main','aria-expanded','false'],['target','onpointerdown','void 0']]){
    const old=await page.evaluate(({selector,owner,attribute,value})=>{const node=document.querySelector(owner==='main'?'#app-main':selector),old=node.getAttribute(attribute);node.setAttribute(attribute,value);return old;},{selector:first,owner,attribute,value});
    await rejected(page,scope,'explicit');checks.push(owner+' '+attribute+' override rejected');
    await page.evaluate(({selector,owner,attribute,old})=>{const node=document.querySelector(owner==='main'?'#app-main':selector);old===null?node.removeAttribute(attribute):node.setAttribute(attribute,old);},{selector:first,owner,attribute,old});await baseline();
  }
  await page.evaluate(selector=>document.querySelector(selector).onpointerdown=()=>{},first);await rejected(page,scope,'explicit');checks.push('assigned action rejected');await page.evaluate(selector=>document.querySelector(selector).onpointerdown=null,first);await baseline();
  await page.evaluate(()=>{document.querySelector('.config-help button').onpointerdown=()=>{};});
  await rejected(page,scope,'explicit action on a native control');checks.push('assigned configuration help action rejected');
  await page.evaluate(()=>{document.querySelector('.config-help button').onpointerdown=null;});await baseline();
  const oldCursor=await page.evaluate(selector=>{const node=document.querySelector(selector),cursor=node.style.cursor;node.classList.add('map-point');node.style.cursor='default';return cursor;},first);await rejected(page,scope,'delegate predicate');checks.push('reviewed delegate predicate now includes subtree');await page.evaluate(({selector,cursor})=>{const node=document.querySelector(selector);node.classList.remove('map-point');cursor?node.style.cursor=cursor:node.style.removeProperty('cursor');},{selector:first,cursor:oldCursor});await baseline();
  const originalStyle=await page.evaluate(selector=>{const node=document.querySelector(selector),style=node.getAttribute('style');node.style.border='2px solid #eee';node.style.background='white';return style;},first);
  assert((await native.inspect(page)).every(row=>row.reason===null),'weak paint does not itself revoke identity certificate');assert((await audits.auditNonText(page,scope)).some(row=>row[1]==='borderTop'),'certificate never waives painted weak border');checks.push('certified weak painted border fails');
  await page.evaluate(({selector,style})=>{const node=document.querySelector(selector);node.style.cssText=style||'';if(style===null)node.removeAttribute('style');},{selector:first,style:originalStyle});await baseline();
  await page.evaluate(selector=>{const node=document.querySelector(selector);node.dataset.stateMark='';node.style.color='white';node.style.background='transparent';},first);
  assert((await audits.auditNonText(page,scope)).some(row=>row[1]==='stateMark'));checks.push('independent weak state mark fails');
  await page.evaluate(({selector,style})=>{const node=document.querySelector(selector);delete node.dataset.stateMark;node.style.cssText=style||'';if(style===null)node.removeAttribute('style');},{selector:first,style:originalStyle});await baseline();
  const textSelector='.config-fields .kit-field > span > span';
  await page.evaluate(selector=>{const node=document.querySelector(selector);node.style.color='#aaa';},textSelector);assert((await audits.auditContrast(page,textSelector)).length);checks.push('independent weak text fails');await page.evaluate(selector=>document.querySelector(selector).style.removeProperty('color'),textSelector);
  const disabledBefore=await page.evaluate(selector=>{const node=document.querySelector(selector),disabled=node instanceof HTMLFieldSetElement&&node.disabled;if(disabled)node.disabled=false;node.tabIndex=0;node.style.outline='none';node.focus();return disabled;},first);assert((await audits.auditNonText(page,scope)).some(row=>row[1]==='missing focus ring'));checks.push('independent focus ring fails');
  await page.evaluate(({selector,style,disabled})=>{const node=document.querySelector(selector);node.blur();node.removeAttribute('tabindex');if(disabled)node.disabled=true;node.style.cssText=style||'';if(style===null)node.removeAttribute('style');},{selector:first,style:originalStyle,disabled:disabledBefore});await baseline();
  {
    const reasonBefore=await page.evaluate(()=>{const input=document.querySelector('.config-fields input'),before={id:input.getAttribute('id'),reason:input.getAttribute('aria-describedby')};input.id='native-reason-control';input.removeAttribute('aria-describedby');return before;});
    assert((await audits.auditStateCues(page)).some(row=>row[0]==='native-reason-control'&&row[1].includes('disabled')));checks.push('actual disabled control missing reason fails');
    await page.evaluate(before=>{const input=document.querySelector('#native-reason-control');before.id===null?input.removeAttribute('id'):input.setAttribute('id',before.id);before.reason===null?input.removeAttribute('aria-describedby'):input.setAttribute('aria-describedby',before.reason);},reasonBefore);
    await page.evaluate(()=>document.querySelector('.config-fields input').style.border='0');assert((await audits.auditNonText(page,'.config-fields input')).some(row=>row[1]==='missing field/segment boundary'));checks.push('actual descendant field retains boundary audit');
    await page.evaluate(()=>document.querySelector('.config-fields input').style.removeProperty('border'));
    await page.evaluate(()=>{const input=document.querySelector('.config-fields input');input.style.setProperty('width','20px','important');input.style.setProperty('min-width','0','important');input.style.setProperty('height','20px','important');input.style.setProperty('min-height','0','important');input.style.setProperty('padding','0','important');});assert((await audits.auditTargets(page)).some(row=>row[0].startsWith('input')));checks.push('actual descendant target size fails');
    await page.evaluate(()=>document.querySelector('.config-fields input').removeAttribute('style'));
  }
  await page.evaluate(()=>__visualOtherOwner.retire());await rejected(page,scope,'owner changed');checks.push('late real owner abort revokes certificate');
  return checks;
}
async function selfChecks(browser,artifacts,{probes=true}={}){
  const rows=[];
  for(const name of ['ntrip.trial'])for(const theme of ['light','high-contrast']){
    const row=await fixture(browser,name,theme,async({page,control,scope})=>{
      const certificates=await native.inspect(page),findings=await audits.auditNonText(page,scope);
      assert.deepEqual(findings,[],'actual native '+name+' '+theme);
      return {name,theme,certificates,findings,closure:native.evidence(page),checks:probes?await reversible({page,control,scope}):[]};
    });rows.push(row);console.log('native actual positive '+name+' '+theme);
  }
  fs.writeFileSync(path.join(artifacts,'native-actual-positives.json'),JSON.stringify({referenceEligible:false,nativeUaPaintApproved:false,selectedOptionText:'unchanged auditContrast limitation: selected option direct text not measured',rows},null,2)+'\n');
}
async function mechanismChecks(browser,artifacts){
  const rows=[],cases=[
    ['ntrip.trial','target','click','ordinary'],['ntrip.trial','control','pointerdown','ordinary'],['ntrip.trial','target','pointerdown','ordinary'],
    ['ntrip.trial','help','pointerdown','ordinary'],['ntrip.trial','summary','pointerdown','ordinary'],
    ['ntrip.trial','descendant','keydown','ordinary'],['ntrip.trial','main','click','ordinary'],
    ['ntrip.trial','document','click','ordinary'],['ntrip.trial','window','keydown','ordinary'],
    ['ntrip.trial','window','storage','ordinary'],['ntrip.trial','target','click','removed'],
    ['ntrip.trial','target','click','once'],['ntrip.trial','target','click','aborted'],
    ['ntrip.trial','target','pointerdown','object'],
  ];
  for(const [name,owner,event,lifetime] of cases){
    const result=await fixture(browser,name,'light',async({page,scope})=>{
      await page.evaluate(({selector,owner,event,lifetime})=>{
        const target=document.querySelector(selector),nodes={target,descendant:target.querySelector('span'),control:target.querySelector('input'),
          help:target.querySelector('.config-help button'),summary:target.querySelector('summary'),main:document.querySelector('#app-main'),document,window};
        const node=nodes[owner];
        window.nativeAction=0;window.nativeGetter=0;const callback=lifetime==='object'?Object.defineProperty({},'handleEvent',{get(){window.nativeGetter++;return()=>{window.nativeAction++;};}}):()=>{window.nativeAction++;};
        const controller=new AbortController();if(lifetime==='aborted')controller.abort();
        node.addEventListener(event,callback,lifetime==='once'?{once:true}:lifetime==='aborted'?{signal:controller.signal}:undefined);
        if(lifetime==='removed')node.removeEventListener(event,callback);if(lifetime==='once'||lifetime==='ordinary')node.dispatchEvent(new Event(event));
      },{selector:scope,owner,event,lifetime});
      const proof=await rejected(page,scope,'unreviewed registration');assert.equal(await page.evaluate(()=>nativeGetter),0,'object callback getter never executed by ledger/audit');
      if(lifetime==='once'||lifetime==='ordinary')assert.equal(await page.evaluate(()=>nativeAction),1);return proof;
    });rows.push({name,owner,event,lifetime,...result});
  }
  for(const mode of ['owner-shadow','owner-function-copy','method','ledger-array-bypass','global-property','property-shadow','closed-shadow','iframe','ancestry','clone-main','first-legend']){
    const result=await fixture(browser,'ntrip.trial','high-contrast',async({page,scope})=>{
      await page.evaluate(({mode,scope})=>{
        const node=document.querySelector(scope);
        if(mode==='owner-shadow'){const form=node.parentElement,controller=__visualOtherOwner.controller(),route=controller.signal,local=form.uiSignal;controller.abort();Object.defineProperty(route,'aborted',{value:false,configurable:true});Object.defineProperty(local,'aborted',{value:false,configurable:true});form.configAlive=()=>true;form.configParentIs=()=>true;}
        if(mode==='owner-function-copy'){node.parentElement.configAlive=()=>true;node.parentElement.configParentIs=()=>true;}
        if(mode==='method')EventTarget.prototype.addEventListener=function(){};
        if(mode==='ledger-array-bypass'){const push=Array.prototype.push;Array.prototype.push=()=>0;try{node.addEventListener('click',()=>{});}finally{Array.prototype.push=push;}}
        if(mode==='global-property')window.onpointerdown=()=>{};
        if(mode==='property-shadow'){node.onpointerdown=()=>{};Object.defineProperty(node,'onpointerdown',{value:null,configurable:true});}
        if(mode==='closed-shadow')node.querySelector('span').attachShadow({mode:'closed'}).innerHTML='<button>Action</button>';

        if(mode==='iframe'){const frame=document.createElement('iframe');document.body.append(frame);try{frame.contentWindow.EventTarget.prototype.addEventListener.call(node,'click',()=>{});}finally{frame.remove();}}
        if(mode==='ancestry'){const wrapper=document.createElement('div');node.before(wrapper);wrapper.append(node);}
        if(mode==='clone-main'){const main=document.querySelector('#app-main');main.replaceWith(main.cloneNode(true));}
        if(mode==='first-legend'){const legend=node.querySelector('legend'),input=node.querySelector('input');legend.className='';legend.append(input);input.disabled=false;input.style.border='0';}
      },{mode,scope});
      const proof=await rejected(page,scope);if(mode==='first-legend'){assert(await page.evaluate(()=>!document.querySelector('.config-fields legend input').matches(':disabled')));assert((await audits.auditNonText(page,'.config-fields legend input')).some(row=>row[1]==='missing field/segment boundary'));}return proof;
    });rows.push({mode,...result});
  }
  fs.writeFileSync(path.join(artifacts,'native-certificate-negatives.json'),JSON.stringify({referenceEligible:false,rows},null,2)+'\n');console.log('native certificate negative cases='+rows.length);
}
module.exports={fixture,selfChecks,mechanismChecks};
