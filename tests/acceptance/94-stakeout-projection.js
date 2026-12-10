// SPDX-License-Identifier: AGPL-3.0-only
// #113 A2 (S12): the import is a sheet above the target list of the project's stakeout tab; the bookmark projects/:id/import
// becomes projects/:id/stakeout and opens the sheet once. Synthetic files and names only.
const {chromium}=require("playwright"),assert=require("assert"),fs=require("fs");
const {createMockBoard}=require("./lib/mock-board"),audits=require("./lib/audits");
const projected={type:"Feature",properties:{name:"Synthetic <img src=x> projected ring"},reference_frame_epoch:"2010.0",crs:{type:"name",properties:{name:"EPSG:3763"}},geometry:{type:"Polygon",coordinates:[[[0,0,123.456],[100,0,123.456],[100,100,123.456],[0,0,123.456]],[[10,10],[20,10],[20,20],[10,10]]]}};
const file=(data,name="Synthetic projection.geojson")=>({name,mimeType:"application/geo+json",buffer:Buffer.from(typeof data==="string"?data:JSON.stringify(data))});
const SHEET="dialog.stakeout-import-sheet",OPEN=SHEET+"[open]",SUBMIT=OPEN+" [data-action=submit]";
const t=(page,key,values)=>page.evaluate(([key,values])=>RtkI18n.t(key,values),[key,values||{}]);
const submitLabel=page=>page.locator(SUBMIT).evaluate(node=>node.kitModel().label);
// A locked "Import" never names a count and describes its concrete reason (the kit's own reason line).
async function assertImportReason(page,kind){
 const submit=page.locator(SUBMIT),id=await submit.getAttribute('aria-describedby');assert(await submit.isDisabled());assert(id,'a locked import describes its reason');const reason=page.locator('#'+id);assert(await reason.isVisible());const text=(await reason.textContent()).trim();
 assert.equal(await submitLabel(page),await t(page,'stakeout.import_submit_plain'),'a locked import names no count');
 if(kind==='file')assert.equal(text,await t(page,'stakeout.import_blocked_file'));
 else if(kind==='frame')assert.equal(text,await t(page,'stakeout.import_frame_error'));
 else if(kind==='saving')assert.equal(text,await t(page,'ui.saving'));
 else{const block=page.locator(OPEN+' [data-import-block]');assert.equal(await block.getAttribute('data-import-block'),kind);assert((await block.innerText()).includes(text),'the reason is the block text of the file');}
}
async function main(){
 const mock=createMockBoard({html:fs.readFileSync(process.env.RTK_APP_HTML,"utf8")});mock.stakeoutReset();const m=mock.stakeoutMock;m.sets.p1=[];m.wp4a=true;m.progressLive=true;
 let holdImport=null,importSeen=0;
 const browser=await chromium.launch({headless:true});try{
  const page=await browser.newPage({viewport:{width:390,height:900}}),errors=[];page.on("pageerror",error=>errors.push(error.message));
  await page.route("**/*",async route=>{const request=route.request(),url=new URL(request.url());assert.equal(url.origin,"http://local.test");if(url.pathname==="/app.js"){const source=fs.readFileSync("app.js","utf8").replace('addEventListener("hashchange",()=>renderRoute());','globalThis.importTest={render:renderRoute,live:()=>store.state.live};addEventListener("hashchange",()=>renderRoute());');return route.fulfill({contentType:"application/javascript",body:source});}if(url.pathname==="/api/stakeout/import"&&request.method()==="POST"){
    importSeen++;if(holdImport)await holdImport;const pkg=request.postDataJSON(),id="so-0000000"+(3+m.imports.length),parts=pkg.parts.map((part,i)=>({...part,part_id:id+"/"+(i+1)})),targets=pkg.targets.map(target=>({...target,tid:id+"/"+(target.part_index+1)+"/"+(target.coord_index+1),part_id:parts[target.part_index].part_id,seq:target.coord_index+1}));m.sets.p1=[{...pkg,set_id:id,parts,targets}];
   }return mock.fixture(route);
  });
  const zone=()=>page.locator(OPEN+" input[type=file]"),closeButton=async()=>page.locator(OPEN+" .sheet-actions button").filter({hasText:await t(page,"ui.why_close")});
  // In-app navigation keeps the live snapshot (#59); an open sheet is closed first, so no sheet entry is left behind.
  const leave=async()=>{if(await page.locator(OPEN).count()){await (await closeButton()).click();await page.waitForSelector(OPEN,{state:"detached"});}await page.evaluate(()=>location.hash='#measure');await page.waitForSelector('.readiness-hero');};
  const open=async()=>{await leave();await page.evaluate(()=>location.hash='#projects/p1/import');await page.waitForSelector(OPEN+" .kit-drop");};
  const upload=async(data,name)=>{await zone().setInputFiles(file(data,name));await page.waitForSelector(OPEN+" .import-preview");};
  await page.goto("http://local.test/#measure");await page.waitForSelector('.readiness-hero');

  // The sheet: one history entry, Back closes it, a reload lands in the tab without it; the bookmark opens it once.
  await page.evaluate(()=>location.hash='#projects/p1/stakeout');await page.waitForSelector("#project-stakeout .targets-empty:not([hidden])");
  const entries=await page.evaluate(()=>history.length);await page.getByRole("button",{name:await t(page,"stakeout.list.import_targets"),exact:true}).click();await page.waitForSelector(OPEN);
  assert.equal(await page.evaluate(()=>history.length),entries+1,'the sheet adds one history entry');assert.equal(await page.locator(OPEN).count(),1);
  await page.goBack();await page.waitForSelector(OPEN,{state:"detached"});assert.equal(await page.evaluate(()=>location.hash),'#projects/p1/stakeout');assert(await page.locator("#project-stakeout").isVisible());
  await page.goto("http://local.test/#projects/p1/import");await page.waitForSelector(OPEN);assert.equal(await page.evaluate(()=>location.hash),'#projects/p1/stakeout','the bookmark becomes the stakeout tab');
  assert(await page.locator("#project-stakeout").isVisible(),'the sheet lies above the stakeout tab');
  await page.reload();await page.waitForSelector("#project-stakeout .targets-empty:not([hidden])");await page.waitForTimeout(100);assert.equal(await page.locator(OPEN).count(),0,'a reload lands in the tab without a sheet');
  await page.evaluate(()=>location.hash='#projects/p1/stakeout/import');await page.waitForFunction(()=>location.hash==='#projects/p1');assert.equal(await page.locator(OPEN).count(),0,'the retired alias falls back to the project');

  // "Import" is locked with its reason before a file; a valid file names its count in the button and the zone; an invalid
  // second file takes the count away again; the frame field carries the height note as its help.
  await open();await assertImportReason(page,'file');
  await zone().setInputFiles({name:'Malformed.geojson',mimeType:'application/json',buffer:Buffer.from('{broken')});await page.waitForSelector(OPEN+' [data-import-block]');await assertImportReason(page,'invalid_json');assert.equal(m.imports.length,0);
  await upload(projected);assert(!await page.locator(SUBMIT).isDisabled());assert.equal(await page.locator(SUBMIT).getAttribute('aria-describedby'),null);
  assert.equal(await submitLabel(page),await t(page,'stakeout.import_submit',{count:6}));assert((await page.locator(OPEN+' .kit-drop-result').innerText()).includes(await t(page,'stakeout.import_checked',{count:6,parts:2})));
  assert.equal(await page.locator(OPEN+" .import-part").count(),2);assert.equal(await page.locator(OPEN+" input[data-coord]").count(),6);assert((await page.locator(OPEN+" [data-import-crs]").innerText()).includes("EPSG:3763 → ETRS89"));assert.equal(await page.locator(OPEN+" .import-preview img").count(),0);
  const frameInput=i=>page.locator(OPEN+" .import-preview .kit-field input").nth(i),frameNote=i=>frameInput(i).evaluate(node=>{const id=node.getAttribute('aria-describedby'),note=id&&document.getElementById(id);return note&&!note.hidden?note.textContent:null;});
  assert.deepStrictEqual(await page.locator(OPEN+" .import-preview .kit-field > span:first-child").allTextContents(),["Reference frame","Frame epoch (optional)"]);
  assert.equal(await frameNote(0),await t(page,'stakeout.import_height'),'the frame field says: no datum transformation');assert.equal(await frameNote(1),null);
  assert(await frameInput(0).evaluate(node=>node.readOnly));assert.equal(await frameInput(1).inputValue(),"2010.0");
  await frameInput(1).fill("x".repeat(17));await assertImportReason(page,'frame');await frameInput(1).fill("2010.0");assert(!await page.locator(SUBMIT).isDisabled());
  await zone().setInputFiles({name:'Malformed.geojson',mimeType:'application/json',buffer:Buffer.from('{broken')});await page.waitForSelector(OPEN+' [data-import-block]');await assertImportReason(page,'invalid_json');
  await upload(projected);await page.locator(SUBMIT).click();await page.waitForSelector(OPEN,{state:"detached",timeout:5000});assert.equal(m.imports.length,1);const pkg=m.imports[0];assert.equal(pkg.reference_frame,"ETRS89");assert.equal(pkg.reference_frame_epoch,"2010.0");assert.equal(pkg.targets.length,6);assert.equal(pkg.targets[0].lat_e8,3966825833);assert.equal(pkg.targets[0].lon_e8,-813310833);assert.equal(pkg.targets[0].alt_import,123456);assert.equal(pkg.targets[3].alt_import,null);
  await page.waitForFunction(()=>document.querySelectorAll("#project-stakeout [data-target-list] [data-tid]").length===6);assert.equal(await page.evaluate(()=>location.hash),'#projects/p1/stakeout');
  await page.locator("#project-stakeout [data-target-list] [data-tid]").first().click();await page.waitForSelector(".field-map .stakeout-map");const marks=await page.locator('.stakeout-map .stakeout-target').evaluateAll(nodes=>nodes.map(node=>[node.dataset.tid,+node.dataset.x,+node.dataset.y]));assert.equal(marks.length,6);assert(marks[1][1]>marks[0][1]);assert(marks[2][2]<marks[1][2]);
  m.sets.p1=[];

  // While the send runs the sheet cannot be closed (Close, Escape, Back) and zone, frame fields and button are locked.
  await open();await upload(projected);let releaseImport;holdImport=new Promise(resolve=>{releaseImport=resolve;});const seen=importSeen;
  await page.locator(SUBMIT).click();await page.waitForFunction(()=>document.querySelector('dialog.stakeout-import-sheet[open] [data-action=submit]').disabled);while(importSeen===seen)await page.waitForTimeout(10);
  await assertImportReason(page,'saving');assert(await page.locator(OPEN+" .kit-drop-target").isDisabled());assert.deepStrictEqual(await page.locator(OPEN+" .import-preview .kit-field input").evaluateAll(nodes=>nodes.map(node=>node.disabled)),[true,true]);
  assert.deepStrictEqual(await audits.auditDisabledReason(page,SHEET+" *"),[],'every locked control names why');
  const stays=async how=>{await page.waitForTimeout(150);assert.equal(await page.locator(OPEN).count(),1,'closeGuard keeps the sheet while sending: '+how);};
  await (await closeButton()).click();await stays("Close");await page.keyboard.press("Escape");await stays("Escape");await page.goBack().catch(()=>{});await stays("Back");
  releaseImport();holdImport=null;await page.waitForSelector(OPEN,{state:"detached",timeout:5000});assert.equal(m.imports.length,2);m.sets.p1=[];

  // Held file A completes after B. Only B may own the preview or upload.
  await open();await upload(projected,"Retired.geojson");
  await page.evaluate(()=>{window.retiredFrame=document.querySelector('dialog.stakeout-import-sheet[open] .kit-field input');window.retiredPart=document.querySelector('dialog.stakeout-import-sheet[open] .import-part');});
  await page.evaluate(()=>{const input=document.querySelector('dialog.stakeout-import-sheet[open] input[type=file]'),data=new DataTransfer(),file=new File(['{}'],'Late A.geojson');file.text=()=>new Promise(resolve=>window.releaseImportFile=resolve);data.items.add(file);input.files=data.files;input.dispatchEvent(new Event('change',{bubbles:true}));});
  assert.equal(await page.locator(OPEN+" .import-preview").count(),0,'a new file takes the old preview away at once');assert.equal(await submitLabel(page),await t(page,'stakeout.import_submit_plain'),'and the count');
  await upload(projected,"Current B.geojson");await page.evaluate(()=>releaseImportFile(JSON.stringify({type:'Point',coordinates:[10,51]})));await page.waitForTimeout(30);assert((await page.locator(OPEN+' .import-head').innerText()).includes("Current B.geojson"));
  const retired=await page.evaluate(async()=>{let n=0;const observer=new MutationObserver(rows=>n+=rows.length);observer.observe(document.querySelector('dialog.stakeout-import-sheet[open] .import-preview'),{subtree:true,attributes:true,childList:true,characterData:true});retiredFrame.dispatchEvent(new Event('input',{bubbles:true}));if(retiredPart){retiredPart.open=true;retiredPart.dispatchEvent(new Event('toggle'));const checkbox=retiredPart.querySelector('input');checkbox.checked=false;checkbox.dispatchEvent(new Event('change',{bubbles:true}));}await new Promise(resolve=>setTimeout(resolve,20));observer.disconnect();return n;});assert.equal(retired,0,'retired file controls cannot update the new preview');

  // Selection is data-owned across lazily rendered pages; closing a details panel drops boxes only; the button names the count.
  const line={type:"LineString",coordinates:Array.from({length:1000},(_,i)=>[10+i*1e-6,51])};await upload(line);const total=await t(page,'stakeout.import_checked',{count:1000,parts:1}),summary=async()=>assert((await page.locator(OPEN+' .kit-drop-result').innerText()).includes(total),'the summary names the file total');await summary();assert.equal(await page.locator(OPEN+' input[data-coord]').count(),0);await page.locator(OPEN+' .import-part summary').focus();await page.keyboard.press('Enter');await page.waitForSelector(OPEN+' input[data-coord]');assert.equal(await page.locator(OPEN+' input[data-coord]').count(),100);
  await page.locator(OPEN+' [data-action=every]').click();assert.equal(await submitLabel(page),await t(page,'stakeout.import_submit',{count:101}));await summary();await page.locator(OPEN+' input[data-page]').fill('901');await page.locator(OPEN+' input[data-page]').press('Tab');await page.waitForFunction(()=>document.querySelector('dialog.stakeout-import-sheet[open] input[data-coord="999"]'));assert.equal(await page.locator(OPEN+' input[data-coord]').count(),100);assert(await page.locator(OPEN+' input[data-coord="999"]').isChecked());assert.equal(await submitLabel(page),await t(page,'stakeout.import_submit',{count:101}));await page.locator(OPEN+' .import-part summary').click();await page.waitForFunction(()=>document.querySelectorAll('dialog.stakeout-import-sheet[open] input[data-coord]').length===0);
  // Raw MultiLineString positions survive skipped components, unlike polygon ring ordinals.
  await upload({type:'Feature',properties:{name:'Synthetic source'},geometry:{type:'MultiLineString',coordinates:[[],[[10,51]],[[10,51],[10.001,51.001]],[],[[11,52],[11.001,52.001]]]}});
  assert.deepStrictEqual(await page.locator(OPEN+' .import-part-name').allTextContents(),['Synthetic source (3)','Synthetic source (5)']);assert.equal(await page.locator(OPEN+' [data-skip=empty_coordinates]').count(),1);assert.equal(await submitLabel(page),await t(page,'stakeout.import_submit',{count:4}));assert.equal(await page.locator(OPEN+' input[data-coord]').count(),4);
  // CPU work yields to the page. Leaving the page ends the sheet and its run before any DOM or upload.
  const sentBefore=m.imports.length;await page.evaluate(()=>{window.importBeats=0;window.importTicker=setInterval(()=>importBeats++,0);window.staleImportSubmit=document.querySelector('dialog.stakeout-import-sheet[open] [data-action=submit]');});await zone().setInputFiles(file({type:'LineString',coordinates:Array.from({length:20000},(_,i)=>[10+i*1e-7,51])}));await page.waitForTimeout(40);await page.evaluate(()=>location.hash='#measure');await page.waitForSelector('.readiness-hero');await page.waitForTimeout(60);assert.equal(await page.locator('.import-preview').count(),0);assert.equal(await page.locator(OPEN).count(),0,'the sheet ends with its page');assert(await page.evaluate(()=>importBeats)>5);await page.evaluate(()=>{clearInterval(importTicker);staleImportSubmit.dispatchEvent(new MouseEvent('click',{bubbles:true}));});await page.waitForTimeout(30);assert.equal(m.imports.length,sentBefore);
  // Exact parser refusal is visible; no partial preview/targets from valid earlier rings.
  await open();await upload({type:'MultiPolygon',crs:projected.crs,coordinates:[Array(5001).fill(projected.geometry.coordinates[0])]});assert.equal(await page.locator(OPEN+' [data-import-block]').getAttribute('data-import-block'),'import_work_limit');assert.equal(await page.locator(OPEN+' .import-part').count(),0);await assertImportReason(page,'import_work_limit');
  await upload({...projected,crs:{properties:{name:"EPSG:3857"}}});await assertImportReason(page,"crs_not_wgs84");assert((await page.locator(OPEN+' [data-import-block]').innerText()).includes("25828–25838"));
  await upload({type:"Point",coordinates:[10,51]});assert((await page.locator(OPEN+' [data-import-crs]').innerText()).includes("unknown"));assert.equal(await frameInput(0).inputValue(),"");await frameInput(1).fill("2010");await assertImportReason(page,"frame");await frameInput(0).fill("ETRS89");assert((await page.locator(OPEN+" [data-import-crs]").innerText()).includes("ETRS89"));assert(!await page.locator(SUBMIT).isDisabled());

  // #59: a file without its own frame takes frame and epoch of the field setup; the file's own values and the projected
  // ETRS89 win; an empty or missing field setup leaves the fields empty; the user may clear or edit the pre-fill.
  const setupReads=()=>mock.requestLog.filter(r=>r.path==="/api/field-setup"&&r.method==="GET").length;
  const setup=async values=>{if(values)mock.live.measurement_defaults={samples:5,antenna_height_m:0,...values};else delete mock.live.measurement_defaults;await leave();await page.waitForFunction(want=>JSON.stringify((importTest.live()||{}).measurement_defaults||null)===want,JSON.stringify(values?mock.live.measurement_defaults:null));const reads=setupReads();await open();return reads;};
  const frameState=()=>Promise.all([0,1].map(frameInput).map(input=>input.evaluate(node=>[node.value,node.readOnly])));
  const {reference_frame_epoch:_,...projectedBare}=projected,point={type:"Point",coordinates:[10,51]};
  // Cold open (reload, no live snapshot): the sheet reads /api/field-setup once; a failed read leaves the fields empty.
  const cold=async()=>{delete mock.live.measurement_defaults;const reads=setupReads();await page.goto("about:blank");await page.goto("http://local.test/#projects/p1/import");await page.waitForSelector(OPEN+" .kit-drop");assert(await page.evaluate(()=>!(importTest.live()||{}).measurement_defaults),'cold open has no live field setup');return reads;};
  Object.assign(mock.fieldSetup,{reference_frame:"ETRS89",reference_frame_epoch:"2010.5"});let reads=await cold();await upload(point);
  assert.deepStrictEqual(await frameState(),[["ETRS89",false],["2010.5",false]]);assert.equal(setupReads(),reads+1,'one field setup read per sheet');
  await upload({type:"Feature",properties:{},reference_frame:"ITRF2014",geometry:point});assert.deepStrictEqual(await frameState(),[["ITRF2014",false],["",false]]);await upload(projectedBare);assert.deepStrictEqual(await frameState(),[["ETRS89",true],["",false]]);
  await upload(point);assert.deepStrictEqual(await frameState(),[["ETRS89",false],["2010.5",false]]);assert.equal(setupReads(),reads+1,'the read is not repeated per file');
  mock.failNext["/api/field-setup"]=500;reads=await cold();await upload(point);assert.equal(setupReads(),reads+1);assert.deepStrictEqual(await frameState(),[["",false],["",false]]);assert(!await page.locator(SUBMIT).isDisabled(),'a failed field setup read keeps today\'s behaviour');
  Object.assign(mock.fieldSetup,{reference_frame:"",reference_frame_epoch:""});
  reads=await setup({reference_frame:"ETRS89",reference_frame_epoch:"2010.5"});await upload(point);assert.equal(setupReads(),reads,'no field setup read while the live snapshot carries it');
  assert.deepStrictEqual(await frameState(),[["ETRS89",false],["2010.5",false]]);assert((await page.locator(OPEN+" [data-import-crs]").innerText()).includes("ETRS89"));assert(!await page.locator(SUBMIT).isDisabled());
  await frameInput(1).fill("");await frameInput(0).fill("");assert.deepStrictEqual(await frameState(),[["",false],["",false]]);assert((await page.locator(OPEN+" [data-import-crs]").innerText()).includes("unknown"));assert(!await page.locator(SUBMIT).isDisabled(),'unknown stays allowed');
  await upload(projected);assert.deepStrictEqual(await frameState(),[["ETRS89",true],["2010.0",false]]);
  await upload({type:"Feature",properties:{},reference_frame:"ITRF2014",reference_frame_epoch:"2015.0",geometry:point});assert.deepStrictEqual(await frameState(),[["ITRF2014",false],["2015.0",false]]);
  await setup({reference_frame:"",reference_frame_epoch:"2010.5"});await upload(point);assert.deepStrictEqual(await frameState(),[["",false],["",false]]);
  await setup(null);await upload(point);assert.deepStrictEqual(await frameState(),[["",false],["",false]]);
  await setup({reference_frame:"ETRS89",reference_frame_epoch:"2010.5"});await upload(point);const before=m.imports.length;await page.locator(SUBMIT).click();await page.waitForSelector(OPEN,{state:"detached",timeout:5000});assert.equal(m.imports.length,before+1);assert.equal(m.imports[before].reference_frame,"ETRS89");assert.equal(m.imports[before].reference_frame_epoch,"2010.5");
  m.sets.p1=[];await setup(null);

  // Matrix: language × theme × width, the sheet with a valid file; at the desktop width the sheet is at most 520 px wide.
  let matrix=0;for(const language of ['en','de'])for(const theme of ['light','dark','high-contrast'])for(const width of [320,360,390,480,1280]){
   await page.setViewportSize({width,height:900});await page.evaluate(({language,theme})=>{RtkI18n.setLanguage(language);document.documentElement.dataset.theme=theme;},{language,theme});await open();
   const label=`${language}/${theme}/${width}`;assert.deepStrictEqual(await audits.auditDisabledReason(page,SHEET+" *"),[],label+' reasons before a file');await upload(projected);
   audits.assertLayout(await audits.layoutAudit(page),label);assert.deepStrictEqual(await audits.auditTargets(page),[],label+' targets');assert.deepStrictEqual(await audits.auditContrast(page,SHEET+' *'),[],label+' contrast');
   assert.deepStrictEqual(await audits.auditDisabledReason(page,SHEET+" *"),[],label+' reasons');assert.deepStrictEqual(await audits.auditSinglePrimary(page),[],label+' one primary action in the sheet');
   if(width===1280)assert((await page.locator(OPEN).boundingBox()).width<=520,label+' sheet width');
   // In the modal sheet the focus walk reaches the part checkboxes, whose native paint the non-text audit cannot certify
   // (unchanged from the import page): focus rings over the walk, non-text contrast for the rest of the sheet.
   if(width===320){assert.deepStrictEqual(await audits.auditFocus(page,5),[]);assert.deepStrictEqual(await audits.auditNonText(page,SHEET+" *:not(input[type=checkbox])"),[]);}if(process.env.RTK_PROJECTION_ARTIFACTS&&width===320&&language==='en'&&theme==='light'){fs.mkdirSync(process.env.RTK_PROJECTION_ARTIFACTS,{recursive:true});await page.screenshot({path:process.env.RTK_PROJECTION_ARTIFACTS+'/import-320.png',fullPage:true});}matrix++;
  }
  assert.deepStrictEqual(errors,[]);if(process.env.RTK_PROJECTION_ARTIFACTS)fs.writeFileSync(process.env.RTK_PROJECTION_ARTIFACTS+'/matrix.json',JSON.stringify({matrix,pending:pendingVisualStates.map(s=>s.name),acceptedRaster:false},null,2));await page.close();console.log('stakeout-projection=ok matrix='+matrix+' fault-and-placement=ok');
 }finally{await browser.close();}
}
if(require.main===module)main().catch(error=>{console.error(error.stack||error);process.exitCode=1;});
// Pending visual states of the sheet (the visual suite is parked, #124): projected, unknown CRS and, new in A2, a valid file
// with its count in the button; the three of lib/visual-other-import follow.
const sheetInput='dialog.stakeout-import-sheet[open] input[type=file]';
const pendingVisualStates=[{name:"stakeout.import-projected",data:projected},{name:"stakeout.import-unknown-crs",data:{...projected,crs:{properties:{name:"EPSG:3857"}}}},{name:"stakeout.import-counted",data:{...projected,properties:{name:"Synthetic counted ring"}}}].map(state=>({name:state.name,route:"projects/p1/import",landmarks:["dialog.stakeout-import-sheet",".app-header"],fixture:mock=>{mock.stakeoutReset();mock.stakeoutMock.sets.p1=[];},ready:"dialog.stakeout-import-sheet[open] .kit-drop",prepare:async page=>{await page.locator(sheetInput).setInputFiles(file(state.data));await page.waitForSelector('dialog.stakeout-import-sheet[open] .import-preview');}}));
require("./lib/visual-other-stakeout").imports(pendingVisualStates);
pendingVisualStates.push(...require("./lib/visual-other-import").states());
module.exports={main,assertImportReason,...require("./lib/visual").splitVisualStates(pendingVisualStates,["stakeout.import-counted"])};
