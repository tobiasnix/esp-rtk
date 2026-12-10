// SPDX-License-Identifier: AGPL-3.0-only
// Actual browser fetch/body handling and persistent progress; all fixtures synthetic. The monitor returns only what the
// device said about its own request (plan #116 E0): a lost answer ends as reactivationUnknown, never as a catalogue guess.
const fs=require("fs"),http=require("http"),assert=require("assert");
const {chromium}=require("playwright");
(async()=>{
  let mode="success",polls=0,posts=0,catalogue=0,requestId=null,postDispatched=false,heldPost=null;
  const OPEN=["reboot-pending","quiet-open","unreachable","stalled","late-answer"];
  const sockets=new Set();
  const server=http.createServer((req,res)=>{
    const send=value=>{res.setHeader("Content-Type","application/json");res.end(JSON.stringify(value));};
    if(req.url==="/")return res.end("<html><body><p id='progress'></p></body></html>");
    if(req.url==="/api/session"){if(mode==="signed-out"){res.statusCode=401;return send({error:"unauthorized",message:"Sign in"});}return send({csrf_token:"synthetic"});}
    if(req.method==="POST"){
      posts++;postDispatched=true;let body="";req.on("data",chunk=>{body+=chunk;});req.on("end",()=>{
        requestId=JSON.parse(body).request_id;
        if(mode==="early-rollback")return;
        if(mode==="stale-refusal"){res.statusCode=404;return send({error:"archive_not_found",message:"Archive not found"});}
        if(mode==="foreign-same-archive"){res.statusCode=409;return send({error:"storage_busy",message:"Storage maintenance in progress. Please wait."});}
        res.writeHead(200,{"Content-Type":"application/json"});res.flushHeaders();
        if(mode==="lost"||mode==="reboot"){res.write("{\"id\":");setTimeout(()=>req.socket.destroy(),1);}
        if(OPEN.includes(mode))heldPost=res;
      });return;
    }
    if(req.url.includes("view=progress")){
      if(!postDispatched)return send({storage_operation:{},storage_boot_id:"boot-initial"});
      polls++;
      if(mode==="early-rollback")return send({storage_operation:{},storage_boot_id:"boot-after-reset"});
      if(mode==="reboot"||mode==="reboot-pending"||mode==="rollback-pending"&&polls>=3)return send({storage_operation:{},storage_boot_id:"boot-after-reset"});
      if(mode==="unreachable")return req.socket.destroy();
      if(mode==="foreign-same-archive")return send({storage_boot_id:"boot-initial",storage_operation:{operation:"reactivate_archive",archive_id:"archive-synthetic",request_id:"foreign-request",state:"writing",processed:3,total:7}});
      // The POST's body may still be on its way: nothing of this request is visible yet (same boot).
      if(!requestId||mode==="quiet-open"||mode==="late-answer")return send({storage_operation:{},storage_boot_id:"boot-initial"});
      if(mode==="stalled")return send({storage_boot_id:"boot-initial",storage_operation:{operation:"reactivate_archive",archive_id:"archive-synthetic",request_id:requestId,state:"writing",processed:3,total:7}});
      const state=mode==="stale-refusal"||mode==="instant"?"complete":polls<3?"writing":mode==="failed"?"failed":"complete";
      return send({storage_boot_id:"boot-initial",storage_operation:{operation:"reactivate_archive",archive_id:"archive-synthetic",request_id:mode==="stale-refusal"?"old-request":requestId,state,
        processed:polls<3?3:7,total:7,error:state==="failed"?"Synthetic verification error":null,
        result:state==="complete"?{id:"project-synthetic"}:null}});
    }
    catalogue++;send({projects:requestId&&(mode==="reboot"||mode==="reboot-pending")?[{id:"project-synthetic"}]:[]});
  });
  server.on("connection",socket=>{sockets.add(socket);socket.on("close",()=>sockets.delete(socket));});
  await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
  const browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_EXECUTABLE?{executablePath:process.env.CHROMIUM_EXECUTABLE}:{})});
  try{
    for(mode of ["success","lost","reboot","failed","instant","stale-refusal","reboot-pending","rollback-pending","early-rollback",
      "foreign-same-archive","quiet-open","unreachable","stalled","pagehide-before-send","signed-out","late-answer"]){
      polls=posts=catalogue=0;requestId=null;postDispatched=false;heldPost=null;
      const page=await browser.newPage();await page.goto("http://127.0.0.1:"+server.address().port);
      const api=fs.readFileSync("src/15-store-api.js","utf8"),actions=fs.readFileSync("src/40-tracking-actions.js","utf8");
      // A sign-in redirect is held (a dirty field setup that never answers) so the 401 case keeps its page.
      await page.addScriptTag({content:`const tr=(key,fallback)=>fallback;const restartHoldActive=()=>false;const newRequestId=()=>"request-synthetic";
        const fieldSetupDirtyGuard=()=>({ask:()=>new Promise(()=>{}),alive:()=>true});
        const formatClock=seconds=>Math.floor(seconds/60)+":"+String(seconds%60).padStart(2,"0");
        const feedback=[];function showFeedback(value){feedback.push(value);document.querySelector("#progress").textContent=value.text;}
        const realTimer=setTimeout;window.setTimeout=(fn,delay,...args)=>realTimer(fn,delay===750?5:delay,...args);
        const realNow=Date.now;let clockOffset=0;Date.now=()=>realNow()+clockOffset;
        ${api}\n${actions.slice(0,actions.indexOf("let measurementRequestActive"))}
        globalThis.probe={run:runReactivation,action:trackingAction,feedback,jump:()=>{clockOffset=365000;},
          active:()=>!!reactivationRun,live:()=>JSON.stringify(store.state.live)};`});
      const result=await page.evaluate(async mode=>{
        const owner=new AbortController(),item={id:"archive-synthetic",project_id:"project-synthetic"},first=probe.run(item,owner.signal),same=probe.run(item);
        if(mode==="pagehide-before-send")owner.abort();
        probe.jump();location.hash="projects";
        let other;try{probe.run({id:"different-archive"});}catch(error){other=error.message;}
        let busy;try{await probe.action("delete_project",{project_id:"active-synthetic"});}catch(error){busy=error.message;}
        try{return{same:first===same,busy,other,result:await first,feedback:probe.feedback,active:probe.active()};}
        catch(error){return{same:first===same,busy,other,error:error.message,unknown:Boolean(error.reactivationUnknown),notEmitted:error.notEmitted===true,status:error.status,feedback:probe.feedback,active:probe.active()};}
      },mode);
      assert.strictEqual(result.same,true,mode+": repeated tap joins operation");
      assert.match(result.other,/still running/,mode+": a different archive cannot join the wrong result");
      assert.match(result.busy,/still running/,mode+": cached active actions explain busy state");
      assert.strictEqual(result.active,false,mode+": local guard released");
      const unsent=mode==="pagehide-before-send"||mode==="signed-out";
      assert.strictEqual(posts,unsent?0:1,mode+": "+(unsent?"no":"one")+" POST");
      assert.strictEqual(catalogue,0,mode+": the monitor reads no catalogue");
      if(mode==="failed")assert.match(result.error,/Synthetic verification error/);
      else if(mode==="stale-refusal")assert.match(result.error,/Archive not found/);
      else if(["reboot","reboot-pending","rollback-pending","early-rollback","quiet-open","unreachable","stalled","late-answer"].includes(mode))
        assert(result.unknown&&!result.result,mode+": no own answer → reactivationUnknown, never a result: "+JSON.stringify(result.error));
      else if(mode==="foreign-same-archive"){assert.strictEqual(result.status,409,mode);assert.match(result.error,/Storage maintenance in progress/);assert(polls<=2,mode+": refused within two progress reads, nothing followed ("+polls+")");}
      else if(unsent)assert(result.notEmitted&&!result.result,mode+": nothing sent → notEmitted: "+JSON.stringify(result.error));
      else {assert(result.result,mode+": "+JSON.stringify(result));assert.strictEqual(result.result.id,"project-synthetic",mode+": confirmed active project");}
      if(mode==="late-answer"){
        const before=await page.evaluate(()=>probe.live());
        heldPost.end(JSON.stringify({id:"project-synthetic",tracking_live:{active_project:{id:"late-synthetic",name:"Late"}}}));heldPost=null;
        await page.waitForTimeout(200);assert.strictEqual(await page.evaluate(()=>probe.live()),before,mode+": the late answer of an ended monitor changes nothing");
      }
      if(["success","lost","failed"].includes(mode)){
        assert(result.feedback.some(item=>item.text.includes("6:05")),mode+": progress survives five minutes");
        assert(result.feedback.some(item=>item.text.includes("3/7")),mode+": point progress visible");
      }
      if(heldPost){heldPost.destroy();heldPost=null;}
      await page.close();
    }
    console.log("archive-reactivation-browser=ok");
  }finally{await browser.close();for(const socket of sockets)socket.destroy();await new Promise(resolve=>server.close(resolve));}
})().catch(error=>{console.error(error);process.exitCode=1;});
