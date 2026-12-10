// SPDX-License-Identifier: AGPL-3.0-only
// Serialized as the FIRST part of the one verified fixture init script.
// No capability on a DOM attribute, mutable model, selector or caller boolean.
function bootstrap(){
  'use strict';
  const registrations=[],reviewed=new WeakMap(),certificates=new WeakMap(),candidates=[];
  const prototype=EventTarget.prototype,add=prototype.addEventListener,remove=prototype.removeEventListener,apply=Reflect.apply,push=Array.prototype.push;
  const weakGet=WeakMap.prototype.get,weakHas=WeakMap.prototype.has,arrayIterator=Array.prototype[Symbol.iterator];
  const abortedGetter=Object.getOwnPropertyDescriptor(AbortSignal.prototype,"aborted").get,signalGetter=Object.getOwnPropertyDescriptor(AbortController.prototype,"signal").get;
  const aborted=signal=>apply(abortedGetter,signal,[]),signalOf=controller=>apply(signalGetter,controller,[]);
  const attachShadow=Element.prototype.attachShadow;
  const shadowGuard=function(...args){broken=true;return apply(attachShadow,this,args);};
  Element.prototype.attachShadow=shadowGuard;
  let broken=false,sealed=false,ownerController=null,ownerPath=null,currentOwner,currentPath,shellMain;
  const ledger=function(...args){
    const result=apply(add,this,args);
    if(typeof args[0]!=="string")broken=true;
    if(args[1]!=null)apply(push,registrations,[{target:this,type:args[0],callback:args[1]}]);
    return result;
  };
  Object.defineProperty(prototype,"addEventListener",{...Object.getOwnPropertyDescriptor(prototype,"addEventListener"),value:ledger});
  const review=(id,target,type,callback)=>{
    if(sealed)return callback;
    if(typeof callback!=="function"){broken=true;return callback;}
    const entries=reviewed.get(callback)||[];entries.push({id,target,type});reviewed.set(callback,entries);return callback;
  };
  const ancestry=node=>{const result=[];for(let at=node;at;at=at.parentElement)result.push(at);return result;};
  const captureGroup=(node,form,inputs,scan,help,fallback)=>{
    const summary=fallback.summary;
    if(sealed||certificates.has(node)||!summary.matches("summary")||summary.parentElement!==fallback){broken=true;return;}
    const entry={kind:"group",node,form,inputs:new Set(inputs),scan,help,fallback,
      controls:new Set([...inputs,scan,help,summary]),signal:form.uiSignal,routeSignal:form.configSignal,alive:form.configAlive,parentIs:form.configParentIs};
    certificates.set(node,entry);candidates.push(entry);
  };
  const app=Object.freeze({review,captureGroup,owner(controller,path,main){if(currentOwner)throw Error("duplicate owner capture");currentOwner=controller;currentPath=path;shellMain=main;if(main.getAttribute("tabindex")!=="-1")broken=true;}});
  const oneShot=(name,value)=>Object.defineProperty(globalThis,name,{configurable:true,value:()=>{delete globalThis[name];return value;}});
  oneShot("__nativeCertificateApp",app);
  oneShot("__nativeCertificateI18n",Object.freeze({review}));
  // The init closure receives only the callback-capture function. It is not
  // returned by either public handoff and is consumed in this same init script.
  const initReview=review;
  const scripts=new Set(),styles=new Set(),sourceNodes=new Map(),observer=new MutationObserver(records=>inspectMutations(records));
  const inspectMutations=records=>{
    for(const record of records)for(const node of record.addedNodes){
      if(!(node instanceof Element))continue;
      for(const element of [node,...node.querySelectorAll("script,style,link,iframe,frame,object,embed")]){
        if(element.matches("iframe,frame,object,embed"))broken=true;
        if(element.tagName==="STYLE")broken=true;
        if(element.tagName==="LINK"&&element.rel==="stylesheet"){
          if((sealed&&!styles.has(element))||!["/app.css","/__visual-determinism.css"].includes(new URL(element.href).pathname))broken=true;styles.add(element);
        }
        if(element.tagName==="SCRIPT"){
          if((sealed&&!scripts.has(element))||!element.src||!['/app.js','/i18n.js'].includes(new URL(element.src).pathname))broken=true;
          scripts.add(element);
        }
      }
    }
  };
  observer.observe(document,{childList:true,subtree:true});
  // Property handlers do not pass through addEventListener. Retain the native
  // accessor shapes, reject shadowing/tampering, and inspect globals as well as
  // elements. No caller getter is executed to establish inactivity.
  const eventShapes=new Map(),shape=object=>new Map(Object.getOwnPropertyNames(object).filter(name=>name.startsWith("on")).map(name=>[name,Object.getOwnPropertyDescriptor(object,name)]));
  for(const target of [globalThis,document,document.documentElement,document.createElement("body"),document.createElementNS("http://www.w3.org/2000/svg","svg")])for(let object=target;object;object=Object.getPrototypeOf(object))if(!eventShapes.has(object))eventShapes.set(object,shape(object));
  const sameDescriptor=(a,b)=>!!a&&!!b&&["get","set","value","writable","enumerable","configurable"].every(key=>a[key]===b[key]);
  const eventAction=target=>{
    const names=new Set();
    for(let object=target;object;object=Object.getPrototypeOf(object)){
      const current=shape(object),initial=eventShapes.get(object);
      if(initial&&(current.size!==initial.size||[...current].some(([name,descriptor])=>!sameDescriptor(descriptor,initial.get(name)))))return true;
      if(!initial&&current.size)return true;
      for(const name of current.keys())names.add(name);
    }
    return [...names].some(name=>typeof target[name]==="function");
  };
  const overrides='[tabindex],[contenteditable]:not([contenteditable="false"]),[role]:not([role="group"]):not([role="status"]):not([role="img"]),[aria-checked],[aria-pressed],[aria-selected],[aria-expanded],[aria-activedescendant],[aria-haspopup],[aria-controls],[aria-owns],[aria-valuenow],[aria-valuetext],[aria-autocomplete],[data-segment],.segment,.segmented';
  const propertyAction=node=>node.getAttributeNames().some(name=>name.startsWith("on"))||eventAction(node)||Object.hasOwn(node,"addEventListener");
  const action=node=>{
    return (node===shellMain?(node.getAttribute("tabindex")!=="-1"||node.matches(overrides.replace("[tabindex],",""))):node.matches(overrides))||
      node.isContentEditable||getComputedStyle(node).cursor==="pointer"||propertyAction(node);
  };
  const lifecycle=new Set(["sheet-popstate","boot-popstate","boot-track-hash","boot-render-hash","boot-offline","boot-online","boot-visibility","boot-language","boot-beforeunload","boot-freshness","connection-language","config-pagehide","i18n-storage","i18n-mount","init-style","init-csp"]);
  const reason=entry=>{
    inspectMutations(observer.takeRecords());
    if(!sealed||broken||Reflect.apply!==apply||Array.prototype.push!==push||Array.prototype[Symbol.iterator]!==arrayIterator||WeakMap.prototype.get!==weakGet||WeakMap.prototype.has!==weakHas||prototype.addEventListener!==ledger||prototype.removeEventListener!==remove||Element.prototype.attachShadow!==shadowGuard)return "registration coverage changed";
    for(const [source,signature] of sourceNodes)if(!source.isConnected||JSON.stringify([source.src,source.href,source.textContent])!==signature)return "script/style identity changed";
    if(eventAction(globalThis)||eventAction(document))return "explicit global property action";
    const {node}=entry;
    if(!node.isConnected||node.ownerDocument!==document||document.defaultView!==globalThis||document.querySelector("dialog[open]"))return "document/foreground changed";
    if(!currentOwner||currentOwner()!==ownerController||currentPath()!==ownerPath||aborted(signalOf(ownerController))||aborted(entry.signal)||entry.routeSignal!==signalOf(ownerController))return "route owner changed";
    const chain=ancestry(node);
    if(chain.length!==entry.ancestry.length||chain.some((item,i)=>item!==entry.ancestry[i]))return "ancestry changed";
    const tree=[node,...node.querySelectorAll("*")];
    if(tree.length!==entry.tree.length||tree.some((item,i)=>item!==entry.tree[i]||item.parentElement!==entry.parents[i]))return "constructor subtree changed";
    if(node.parentElement!==entry.form||entry.form.uiSignal!==entry.signal||entry.form.configSignal!==entry.routeSignal||entry.form.configParentIs!==entry.parentIs||entry.form.configAlive!==entry.alive||!entry.parentIs(entry.routeSignal)||!entry.alive())return "form owner changed";
    if([...entry.controls].some(control=>!node.contains(control)))return "real control replaced";
    for(const item of chain)if(action(item))return "explicit owner action";
    for(const item of tree){
      if(entry.kind==="group"&&[...entry.controls].some(control=>control===item||control.contains(item))){
        if(propertyAction(item))return "explicit action on a native control";
        continue;
      }
      // Labels own the captured actual control; they remain independently
      // audited. Other native/custom actions invalidate the group certificate.
      const pairedLabel=entry.kind==="group"&&item instanceof HTMLLabelElement&&entry.controls.has(item.control);
      if(action(item)||(!pairedLabel&&item.matches("button,a[href],input,select,textarea,summary,label")))return "explicit subtree action";
    }
    const relevant=new Set([...chain,...tree,document,globalThis]);
    for(const registration of registrations){
      if(!relevant.has(registration.target))continue;
      const known=(typeof registration.callback==="function"&&reviewed.get(registration.callback)||[]).find(item=>item.target===registration.target&&item.type===registration.type);
      if(!known)return "unreviewed registration: "+registration.type+" on "+(registration.target===globalThis?"window":registration.target===document?"document":registration.target.tagName+"#"+registration.target.id)+" callback "+typeof registration.callback;
      const {id,target,type}=known;
      if(lifecycle.has(id)){
        if(target!==document&&target!==globalThis)return "lifecycle target changed";
        continue;
      }
      if(id==="main-click"||id==="document-link"||id==="document-dirty-link"){
        const selector=id==="main-click"?".map-point,.point-row":'a[href^="/#"]';
        if(type!=="click"||tree.some(item=>item.closest(selector)))return "delegate predicate includes subtree";
        continue;
      }
      if(entry.kind==="group"&&target===entry.form&&["config-input","config-invalid","config-submit"].includes(id))continue;
      if(entry.kind==="group"&&entry.inputs.has(target)&&["field-input","field-change"].includes(id))continue;
      if(entry.kind==="group"&&(target===entry.scan||target===entry.help)&&id==="config-button-click")continue;
      if(entry.kind==="group"&&target===entry.fallback&&id==="fallback-toggle")continue;
      return "callback outside reviewed ownership";
    }
    return null;
  };
  const verifier=node=>{const entry=certificates.get(node);return entry&&!reason(entry)?entry.kind:null;};
  Object.defineProperty(verifier,"inspect",{value:()=>candidates.map(entry=>({kind:entry.kind,key:null,reason:reason(entry)}))});
  oneShot("__nativeCertificateAudit",()=>{
    if(sealed||!currentOwner||!currentPath)throw Error("native certificate handoff incomplete");
    ownerController=currentOwner();ownerPath=currentPath();
    for(const entry of candidates){entry.ancestry=ancestry(entry.node);entry.tree=[entry.node,...entry.node.querySelectorAll("*")];entry.parents=entry.tree.map(node=>node.parentElement);}
    inspectMutations(observer.takeRecords());if(scripts.size!==2||styles.size!==2)broken=true;for(const node of [...scripts,...styles])sourceNodes.set(node,JSON.stringify([node.src,node.href,node.textContent]));sealed=true;return verifier;
  });
  return initReview;
}
module.exports={bootstrap};
