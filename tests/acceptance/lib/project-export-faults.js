// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path"),audits=require("./audits");

// Only the synthetic transport is controlled. The actual API reader, transfer
// owner, validators, native Kit sheet and user actions run without replacements.
async function installTransport(page,formats){
 const padding="x".repeat(130000),csv=formats.csv.body.trimEnd(),columns=csv.split(",").length;
 const fields=Array(columns).fill("");fields[columns-1]='"'+padding+'"';
 const rows=formats.backup.body.trimEnd().split("\n").map(row=>JSON.parse(row));rows[1].project.name=padding;
 const payload={geojson:{type:formats.geojson.type,body:JSON.stringify({type:"FeatureCollection",features:[],synthetic:padding})},
  csv:{type:formats.csv.type,body:csv+"\r\n"+fields.join(",")+"\r\n"},
  backup:{type:formats.backup.type,body:rows.map(row=>JSON.stringify(row)).join("\n")+"\n"}};
 await page.evaluate(payload=>{
  const original=fetch.bind(window),probe=globalThis.__exportFault={requests:[],kind:"stream",last:null};
  globalThis.fetch=(url,options={})=>{
   const address=new URL(url,location.href);if(address.pathname!=="/api/tracking/export")return original(url,options);
   const spec=payload[address.searchParams.get("format")],row={method:options.method||"GET",project:address.searchParams.get("project_id"),format:address.searchParams.get("format"),sent:0,aborted:false,closed:false};
   if(!spec)throw Error("unexpected synthetic export format");
   probe.requests.push(row);probe.last=row;row.bytes=new TextEncoder().encode(spec.body);
   return new Promise((resolve,reject)=>{
    const abort=()=>{row.aborted=true;reject(new DOMException("Aborted","AbortError"));if(row.controller&&!row.closed){row.closed=true;row.controller.error(new DOMException("Aborted","AbortError"));}};
    options.signal.addEventListener("abort",abort,{once:true});
    row.release=()=>{
     if(row.aborted)return;
     if(probe.kind==="server"){resolve(new Response(JSON.stringify({error:"synthetic_refusal",message:"The request body must be an object."}),{status:400,headers:{"Content-Type":"application/json"}}));return;}
     const stream=new ReadableStream({start(controller){row.controller=controller;},cancel(){row.closed=true;}});
     resolve(new Response(stream,{headers:{"Content-Type":spec.type}}));
    };
   });
  };
  probe.release=()=>probe.last.release();
  probe.chunk=count=>{const row=probe.last;row.controller.enqueue(row.bytes.slice(row.sent,row.sent+count));row.sent+=count;};
  probe.finish=()=>{const row=probe.last;if(row.sent<row.bytes.length)probe.chunk(row.bytes.length-row.sent);row.closed=true;row.controller.close();};
  probe.truncate=()=>{probe.last.closed=true;probe.last.controller.close();};
  probe.disconnect=()=>{probe.last.closed=true;probe.last.controller.error(new TypeError("synthetic interrupted stream"));};
 },payload);
}

async function transferFaults(browser,html,{setup,open,closed,formats},variants){
 const matrix=variants||["en","de"].flatMap(language=>["light","dark","high-contrast"].flatMap(theme=>[320,360,390,480,1280].map(width=>({language,theme,width}))));
 let checked=0;
 for(const variant of matrix){
  const row=await setup(browser,html,{...variant,projectName:variant.language==="de"&&variant.width===320&&variant.theme==="high-contrast"?"Synthetisches Projekt ".padEnd(80,"X"):undefined}),{page}=row;
  let downloads=0;page.on("download",()=>downloads++);
  try{
   await installTransport(page,formats);await open(row);
   const audit=async (label,expectedMark)=>{
    assert(await page.locator("[data-export-action]").evaluateAll(nodes=>nodes.every(node=>node.matches("button.kit-button")&&typeof node.update==="function"&&node.querySelector(".kit-mark"))),label+" native Kit controls");
    assert.equal(await page.locator(".export-flow-phase>.kit-mark").getAttribute("data-state"),expectedMark,label+" actual outcome mark");
    assert(await page.locator(".export-flow-phase>.kit-mark svg[role=img]").getAttribute("aria-label"),label+" labelled native state symbol");
    const box=await page.locator(".project-sheet").evaluate(node=>({scroll:node.scrollWidth,client:node.clientWidth,left:node.getBoundingClientRect().left,right:node.getBoundingClientRect().right,width:innerWidth}));
    assert(box.scroll<=box.client+1&&box.left>=0&&box.right<=box.width+.5,label+" dialog horizontal bounds "+JSON.stringify(box));
    audits.assertLayout(await audits.layoutAudit(page),label);
    assert.deepStrictEqual(await audits.auditTargets(page),[],label+" targets");
    assert.deepStrictEqual(await audits.auditContrast(page,".project-sheet *"),[],label+" contrast");
    assert.deepStrictEqual(await audits.auditNonText(page,".project-sheet *"),[],label+" nontext");
    assert.deepStrictEqual(await audits.auditOverlap(page),[],label+" overlap");assert.deepStrictEqual(await audits.auditFocus(page,6,{nonText:true}),[],label+" focus");if(process.env.RTK_EXPORT_ARTIFACT_DIR&&variant.language==="de"&&variant.theme==="high-contrast"&&variant.width===320)await page.screenshot({path:path.join(process.env.RTK_EXPORT_ARTIFACT_DIR,label.replaceAll(" ","-")+".png")});checked++;
   };
   const noFile=async()=>assert.equal(await page.locator('[data-export-action="download"],[data-export-action="share"]').count(),0,"incomplete transfer never offers a file");
   const phase=state=>page.waitForSelector('.export-flow[data-phase="'+state+'"]');
   const start=async(kind="stream")=>{await page.evaluate(kind=>__exportFault.kind=kind,kind);await page.locator('[data-export-action="start"]').click();await phase("preparing");};
   const headers=async()=>{await page.evaluate(()=>__exportFault.release());await phase("transferring");};
   const failed=async outcome=>{await phase("failed");assert.equal(await page.locator(".export-flow").getAttribute("data-outcome"),outcome);await noFile();};
   for(const [format,apiFormat]of [["geojson","geojson"],["csv","csv"],["archive","backup"]]){
    const requestStart=await page.evaluate(()=>__exportFault.requests.length);
    await page.locator('[data-export-format="'+format+'"]').click();const label=[variant.language,variant.theme,variant.width,format].join("-");
    await start();await noFile();assert(!/kB|MB/.test(await page.locator(".export-flow-meta").innerText()),"pending headers have elapsed time only");
    const count=await page.evaluate(()=>__exportFault.requests.length);await page.locator('[data-export-action="start"]').dispatchEvent("click");
    assert.equal(await page.evaluate(()=>__exportFault.requests.length),count,"duplicate activation joins the current transfer");
    for(const selector of ["[data-export-format]","[data-project-action]"])
     assert((await page.locator(selector).evaluateAll(nodes=>nodes.every(node=>node.disabled))),label+" busy controls "+selector);
    await audit(label+" preparing","busy");await headers();await page.evaluate(()=>__exportFault.chunk(1000));
    await page.waitForFunction(()=>document.querySelector(".export-flow-meta").textContent.includes("1 kB"));await noFile();
    await page.evaluate(()=>__exportFault.chunk(1000));await page.waitForFunction(()=>document.querySelector(".export-flow-meta").textContent.includes("2 kB"));await audit(label+" slow stream","busy");
    await page.evaluate(()=>__exportFault.finish());await phase("ready");await audit(label+" ready","ok");
    assert.equal(downloads,0,"completion never downloads automatically");assert.equal(await page.locator('[data-export-action="download"]').count(),1);
    await page.locator('[data-export-action="discard"]').click();await phase("idle");

    await start();await page.locator('[data-export-action="cancel"]').click();await phase("cancelled");
    assert(await page.evaluate(()=>__exportFault.last.aborted));await noFile();await audit(label+" cancelled before headers","warn");
    await start();await headers();await page.evaluate(()=>__exportFault.chunk(1000));await page.locator('[data-export-action="cancel"]').click();await phase("cancelled");
    assert(await page.evaluate(()=>__exportFault.last.aborted));await noFile();await audit(label+" cancelled stream","warn");
    await start("server");await page.evaluate(()=>__exportFault.release());await failed("refused");await audit(label+" server refusal","fail");
    await start();await headers();await page.evaluate(()=>{__exportFault.chunk(1000);__exportFault.disconnect();});await failed("lost");await audit(label+" disconnect","fail");
    await start();await headers();await page.evaluate(()=>{__exportFault.chunk(1000);__exportFault.truncate();});await failed("incomplete");await audit(label+" incomplete","fail");
    const requests=await page.evaluate(()=>__exportFault.requests.map(({method,project,format})=>({method,project,format})));
    assert.equal(requests.length-requestStart,6,"exactly six explicit export starts");
    for(const request of requests.slice(requestStart))assert.deepStrictEqual(request,{method:"GET",project:"p1",format:apiFormat});
    assert.equal(downloads,0);assert.deepStrictEqual(row.errors,[]);
   }
   await page.keyboard.press("Escape");await closed(page);assert.deepStrictEqual(row.errors,[]);console.log("project-export-fault-variant="+[variant.language,variant.theme,variant.width].join("-")+" states="+checked);
  }finally{await page.close();}
 }
 assert.equal(checked,matrix.length*24,"all eight states audited for all three formats");console.log("project-export-fault-states="+checked);
}
module.exports={transferFaults,installTransport};
