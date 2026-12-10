// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert");
async function lifecycleChecks(page){
  const result=await page.evaluate(async()=>{
    const k=window.__kit,{ui}=k,host=document.createElement("section");document.querySelector("#kit-gallery").append(host);
    const flush=()=>new Promise(resolve=>setTimeout(resolve,0));
    const mutations=async(node,run)=>{let count=0;const observer=new MutationObserver(rows=>count+=rows.length);observer.observe(node,{subtree:true,attributes:true,childList:true,characterData:true});run();await Promise.resolve();count+=observer.takeRecords().length;observer.disconnect();return count;};
    const report={};let called="";
    const button=ui.button("secondary",{label:"Unchanged"});host.append(button);
    report.addCallback=await mutations(button,()=>button.update({onActivate:()=>called="added"}));button.click();report.addedCallback=called;
    report.replaceCallback=await mutations(button,()=>button.update({onActivate:()=>called="replacement"}));button.click();report.replacedCallback=called;
    const segmented=ui.segmented({value:"a",options:[{value:"a",label:"A"},{value:"b",label:"B"}]});host.append(segmented);
    report.reorderedOptions=await mutations(segmented,()=>segmented.update({options:[{label:"A",value:"a"},{label:"B",value:"b"}],onChange:()=>called="segment"}));segmented.querySelectorAll("button")[1].click();report.segmentCallback=called;
    const field=ui.field({label:"Field",value:"Draft"});host.append(field);report.fieldCallback=await mutations(field,()=>field.update({onInput:()=>called="field"}));field.input.dispatchEvent(new Event("input"));report.currentField=called;
    const callout=ui.callout("info","Synthetic text",{onDismiss:()=>called="old"});host.append(callout);
    report.dismissReplacement=await mutations(callout,()=>callout.update({onDismiss:()=>called="new"}));callout.querySelectorAll("button")[1].click();report.dismissCallback=called;called="";callout.dispose();callout.querySelectorAll("button")[1].click();report.dismissAfterDispose=called;
    const optional=ui.callout("info","Optional close");host.append(optional);optional.update({onDismiss:()=>called="optional"});report.closeBecameVisible=!optional.querySelectorAll("button")[1].hidden;optional.update({onDismiss:null});report.closeBecameHidden=optional.querySelectorAll("button")[1].hidden;report.emptyDismissUpdate=await mutations(optional,()=>optional.update({onDismiss:undefined}));
    report.parents=[];
    for(const family of ["callout-action","callout-dismiss","capture"]){
      const owner=new AbortController();let current="";
      const parent=family==="capture"?ui.captureStrip({state:"ok",title:"Saved",signal:owner.signal,action:{label:"Use"}}):ui.callout("info","Text",{signal:owner.signal,onDismiss:family==="callout-dismiss"?()=>current="old":null,action:family==="callout-action"?{label:"Use"}:null});host.append(parent);
      const update=family==="callout-dismiss"?{onDismiss:()=>current="new"}:{action:{label:"Use",onActivate:()=>current="new"}};
      const count=await mutations(parent,()=>parent.update(update)),target=parent.querySelectorAll("button")[family==="callout-dismiss"?1:0];target.click();const fresh=current;current="";owner.abort();target.click();const afterAbort=current;parent.remove();
      const disposable=family==="capture"?ui.captureStrip({state:"ok",title:"Saved",action:{label:"Use",onActivate:()=>current="disposed"}}):ui.callout("info","Text",{onDismiss:()=>current="disposed",action:{label:"Use",onActivate:()=>current="disposed"}});host.append(disposable);disposable.dispose();disposable.querySelectorAll("button")[family==="callout-dismiss"?1:0].click();report.parents.push({family,count,fresh,afterAbort,afterDispose:current});disposable.remove();
    }
    report.async=[];
    for(const family of ["button","callout-action","callout-dismiss","capture","legacy"]){
      const modes=family==="legacy"?["connected","removed"]:["active","aborted","disposed"];
      for(const mode of modes)for(const rejected of [false,true]){
        k.dismissFeedback("action");const owner=new AbortController();let complete,fail;
        const run=()=>new Promise((resolve,reject)=>{complete=resolve;fail=reject;});
        const parent=family==="button"?ui.button("primary",{label:"Synthetic action",signal:owner.signal,onActivate:run}):family==="legacy"?k.iconButton("Legacy action",run):family==="capture"?ui.captureStrip({state:"ok",title:"Saved",signal:owner.signal,action:{label:"Use",onActivate:run}}):ui.callout("info","Text",{signal:owner.signal,action:{label:"Use",onActivate:run},onDismiss:run});host.append(parent);
        const target=family==="button"||family==="legacy"?parent:parent.querySelectorAll("button")[family==="callout-dismiss"?1:0];target.click();
        if(mode==="aborted")owner.abort();if(mode==="disposed")parent.dispose();if(mode==="removed")parent.remove();
        const baseline=JSON.stringify(k.feedback()),records=[],liveRecords=[],observer=new MutationObserver(rows=>records.push(...rows)),liveObserver=new MutationObserver(rows=>liveRecords.push(...rows));observer.observe(target,{attributes:true,childList:true,subtree:true,characterData:true});liveObserver.observe(document.querySelector("#rtk-feedback-live"),{childList:true,subtree:true,characterData:true});
        const error="SYNTHETIC_"+family+"_"+mode;
        if(rejected)fail(Error(error));else complete();await flush();records.push(...observer.takeRecords());liveRecords.push(...liveObserver.takeRecords());observer.disconnect();liveObserver.disconnect();
        report.async.push({family,mode,rejected,mutations:records.length,enabled:!target.disabled,feedbackChanged:JSON.stringify(k.feedback())!==baseline,errorVisible:k.feedback().some(item=>item.text===error),announcements:liveRecords.length});parent.remove();
      }
    }
    k.dismissFeedback("action");host.remove();return report;
  });
  for(const name of ["addCallback","replaceCallback","reorderedOptions","fieldCallback","dismissReplacement","emptyDismissUpdate"])assert.equal(result[name],0,name+" must not mutate equal presentation");
  assert.equal(result.addedCallback,"added");assert.equal(result.replacedCallback,"replacement");assert.equal(result.segmentCallback,"segment");assert.equal(result.currentField,"field");assert.equal(result.dismissCallback,"new");assert.equal(result.dismissAfterDispose,"");assert(result.closeBecameVisible&&result.closeBecameHidden);
  for(const row of result.parents){assert.equal(row.count,0,row.family+" callback update");assert.equal(row.fresh,"new");assert.equal(row.afterAbort,"");assert.equal(row.afterDispose,"");}
  for(const row of result.async){
    const ended=row.mode==="aborted"||row.mode==="disposed",legacyRemoved=row.family==="legacy"&&row.mode==="removed";
    if(ended){assert.equal(row.mutations,0,JSON.stringify(row));assert.equal(row.enabled,false);assert.equal(row.feedbackChanged,false);assert.equal(row.announcements,0);}
    else {assert.equal(row.enabled,!legacyRemoved);assert.equal(row.feedbackChanged,row.rejected);assert.equal(row.errorVisible,row.rejected);assert.equal(row.announcements,row.rejected?1:0);if(legacyRemoved)assert.equal(row.mutations,0);}
  }
  return result;
}
module.exports={lifecycleChecks};
