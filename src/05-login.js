// SPDX-License-Identifier: AGPL-3.0-only
const $=id=>document.getElementById(id),main=$("app-main"),overlay=$("overlay-root");
const signInTarget=hash=>/^#[a-z][a-z0-9/_-]{0,63}$/.test(hash)?hash:"#measure";
// Use the router hash, or the hash inside ?return= after a session ends.
function signInHash(hash,search){
  if(hash&&signInTarget(hash)===hash)return hash;
  const back=new URLSearchParams(search||"").get("return")||"";
  return signInTarget(back.startsWith("/#")?back.slice(1):"");
}
if(document.body.dataset.page==="app-v2-login"){
  const target=signInHash(location.hash,location.search);
  const form=$("v2-login-form"),input=$("v2-device-code"),state=$("v2-login-state"),show=$("v2-show-code");
  const submit=form.querySelector("button[type=submit]");
  const message=(key,fallback,values)=>{
    const name="login."+key, translated=globalThis.RtkI18n?.t(name,values);
    if(translated&&translated!==name)return translated;
    for(const [field,value] of Object.entries(values||{}))fallback=fallback.replace("{"+field+"}",String(value));
    return fallback;
  };
  let currentNotice=null;
  const paintNotice=()=>{if(currentNotice)state.textContent=message(...currentNotice);};
  const notice=(kind,key,fallback,values)=>{
    state.className=kind;
    currentNotice=[key,fallback,values];
    paintNotice();
  };
  if(globalThis.RtkI18n){
    form.querySelector(".login-switches").hidden=false;
    document.addEventListener("rtk-language-change",paintNotice);
  }
  show.addEventListener("click",()=>{
    const reveal=input.type==="password";
    const key=reveal?"hide":"show";
    input.type=reveal?"text":"password";
    show.dataset.i18n="login."+key;
    show.textContent=message(key,reveal?"Hide":"Show");
    show.setAttribute("aria-pressed",String(reveal));
  });
  submit.setAttribute("aria-describedby",state.id);
  let request=null,blockedUntil=0,ticker=0,ended=false;
  const paintLock=()=>{
    const seconds=Math.ceil(Math.max(0,blockedUntil-performance.now())/1000);
    submit.disabled=Boolean(request)||seconds>0;
    if(seconds){
      notice("notice warn","locked","Too many attempts. Estimated wait: {seconds} s.",{seconds});
      return;
    }
    clearInterval(ticker);
    ticker=0;
    if(blockedUntil){
      blockedUntil=0;
      notice("muted","retry","You can try signing in again.");
    }
  };
  const signIn=async code=>{
    if(ended||request||performance.now()<blockedUntil)return;
    if(!code.trim()){
      input.setAttribute("aria-invalid","true");
      notice("notice critical","required","Enter the device code from the receiver label.");
      input.focus();
      return;
    }
    input.removeAttribute("aria-invalid");
    const controller=new AbortController();
    request=controller;
    submit.disabled=true;
    notice("muted","checking","Checking device code …");
    const timeout=setTimeout(()=>controller.abort(),12000);
    try{
      const response=await fetch("/api/session",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({device_code:code,next:"/"}),signal:controller.signal});
      if(ended)return;
      if(response.status===429){
        blockedUntil=performance.now()+60000;
        paintLock();
        ticker=setInterval(paintLock,1000);
        return;
      }
      if(response.status===401){
        input.setAttribute("aria-invalid","true");
        notice("notice critical","wrong","The device code was not accepted.");
        input.focus();
        return;
      }
      if(!response.ok){
        notice("notice critical","http","Sign-in refused (HTTP {status}). Try again.",{status:response.status});
        return;
      }
      await response.json();
      if(ended)return;
      ended=true;
      input.value="";
      location.replace("/?signed_in=1"+target);
    }catch(_){
      if(!ended)notice("notice critical","network","No complete answer from the device. Check the connection and try again.");
    }finally{
      clearTimeout(timeout);
      request=null;
      if(!ended)paintLock();
    }
  };
  form.addEventListener("submit",event=>{event.preventDefault();signIn(input.value);});
  input.addEventListener("input",()=>input.removeAttribute("aria-invalid"));
  addEventListener("pagehide",()=>{ended=true;if(request)request.abort();clearInterval(ticker);input.value="";},{once:true});
  try{
    const marker=JSON.parse(sessionStorage.getItem("rtk-restart-watch"));
    if(marker&&marker.phase==="back"&&["apply","restore","reboot"].includes(marker.kind)&&Number.isFinite(marker.started_ms)&&Date.now()-marker.started_ms>=0&&Date.now()-marker.started_ms<600000){
      notice("muted","resume","Sign in to continue checking the restart.");
    }
  }catch(_){}
  const code=new URLSearchParams(location.hash.slice(1)).get("code");
  if(code){
    history.replaceState(null,"",location.pathname);
    signIn(code);
  }else{
    paintLock();
  }
  return;
}
