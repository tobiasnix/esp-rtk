// SPDX-License-Identifier: AGPL-3.0-only
const assert=require("assert"),fs=require("fs"),path=require("path");
const {createMockBoard}=require("./lib/mock-board");
const {auditTargets,auditContrast,auditNonText,auditStateCueText,auditOverlap,auditFocus,auditSinglePrimary,auditDisabledReason,auditMinFontSize,auditLocaleText,auditStateForm,layoutAudit,assertLayout}=require("./lib/audits");
const {withProjectsFixture,archives}=require("./lib/projects-fixture");
// Plan #116 E1 Task 1.3: "current-empty" became the first start (no projects, no archives) with its state form.
const pendingVisualStates=["current","first-start","archive","archive-empty"].map(name=>({
  name:"projects."+name,route:name.startsWith("archive")?"archive":"projects",
  landmarks:name==="first-start"?[".projects-first-start [data-state-form]"]:[".project-library-tabs",name.endsWith("empty")?".project-library-empty":name==="archive"?".archive-library":".project-list"],
  fixture:mock=>{archives(mock);if(name==="first-start"){mock.tracking.projects=[];mock.tracking.archives=[];mock.tracking.active_project_id=null;mock.live.active_project=null;}if(name==="archive-empty")mock.tracking.archives=[];},
  ready:page=>page.waitForSelector(name==="first-start"?".projects-first-start:visible":name.endsWith("empty")?".project-library-empty:visible":name==="archive"?".archive-card":".project-card")
}));
require("./lib/visual-other-seeds").strengthen(pendingVisualStates,require("./lib/visual-other-seeds").projects);
pendingVisualStates.push(...require("./lib/visual-other-projects").states());
// S07 (plan #116 E1 Task 1.1): one heading through the shell, the header action, link tabs that write no history entry,
// the inline search beside the tabs from 900 px, the archive note and the backup bridge only on Current, and the one
// observation of the storage owner when the library mounts after a reload. Texts only from the page's dictionaries.
async function chrome(browser,html){
  const observation="?project_id=0&line_id=0&limit=1";
  for(const language of ["en","de"])for(const [width,height] of [[390,844],[1280,800]]){
    const mock=withProjectsFixture(createMockBoard({html}));archives(mock);
    const context=await browser.newContext({viewport:{width,height}}),page=await context.newPage(),errors=[],label=language+" "+width;
    page.on("pageerror",error=>errors.push(error.message));
    await page.addInitScript(language=>localStorage.setItem("rtk-language",language),language);
    await page.route("http://local.test/**",route=>mock.fixture(route));
    try{
      await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");
      await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list .project-card");
      const text=await page.evaluate(language=>({d:RtkI18n.dictionaries[language],v:RtkI18n.v2de}),language),t=text.d,local=phrase=>language==="de"?text.v[phrase]:phrase;
      const facts=()=>page.evaluate(title=>({h1:document.querySelectorAll("h1").length,title:document.querySelector("#view-title").textContent,
        echoed:[...document.querySelectorAll("#app-main *")].filter(el=>el.textContent.trim()===title&&!el.children.length).length,
        tabs:[...document.querySelectorAll(".project-library-tabs[role=tablist] a[role=tab]")].map(tab=>[tab.getAttribute("href"),tab.getAttribute("aria-selected"),tab.querySelector(".kit-count").textContent]),
        help:document.querySelectorAll(".library-help").length,bridge:document.querySelectorAll("details.data-management").length}),t["app.projects"]);
      let seen=await facts();
      assert.deepStrictEqual([seen.h1,seen.title,seen.echoed],[1,t["app.projects"],0],label+": one heading, the shell's");
      assert.equal(await page.locator("#header-extra button.primary").count(),1,label+": one header action");
      assert.equal(await page.locator("#header-extra").getByRole("button",{name:local("New project"),exact:true}).count(),1,label+": header action named New project");
      assert.deepStrictEqual(seen.tabs,[["/#projects","true",String(mock.tracking.projects.length)],["/#archive","false",String(mock.tracking.archives.length)]],label+": link tabs with counts");
      assert.deepStrictEqual([seen.help,seen.bridge],[0,1],label+": no help text, the backup bridge on Current");
      const search=async key=>{const input=page.locator(".project-search input");assert(await input.isVisible(),label+": search visible");assert.equal(await input.getAttribute("placeholder"),t[key],label+": placeholder "+key);
        assert.equal(await page.getByRole("searchbox",{name:t[key],exact:true}).count(),1,label+": search named "+key);
        const box=await page.locator(".project-search>span:first-child").boundingBox();assert(box&&box.width<=1&&box.height<=1,label+": the visible field label is hidden");
        const [tabs,field]=await Promise.all([page.locator(".project-library-tabs").boundingBox(),page.locator(".project-search").boundingBox()]);
        if(width>=900)assert(Math.abs(tabs.y-field.y)<=4&&(tabs.x+tabs.width<=field.x||field.x+field.width<=tabs.x),label+": tabs and search in one row");
        else assert(field.y>=tabs.y+tabs.height-.5,label+": search below the tabs");};
      await search("projects.search");
      const audits=async where=>{assert.deepStrictEqual(await auditSinglePrimary(page,"#app-main,.shell-bottom,.app-header"),[],where+" single primary");assert.deepStrictEqual(await auditDisabledReason(page),[],where+" disabled reasons");
        assert.deepStrictEqual(await auditMinFontSize(page),[],where+" font size");assert.deepStrictEqual(await auditLocaleText(page,language),[],where+" locale text");};
      await audits(label+" projects");
      const entries=await page.evaluate(()=>history.length);
      await page.locator('.project-library-tabs a[role=tab][href="/#archive"]').click();await page.waitForSelector(".archive-library .archive-card");
      assert.equal(await page.evaluate(()=>location.hash),"#archive",label+": tab opens #archive");
      assert.equal(await page.evaluate(()=>history.length),entries,label+": a tab writes no history entry");
      seen=await facts();
      assert.deepStrictEqual(seen.tabs.map(tab=>tab[1]),["false","true"],label+": archive tab selected");
      assert.deepStrictEqual([seen.h1,seen.title,seen.help,seen.bridge],[1,t["app.projects"],1,0],label+": archive note, no bridge");
      assert.equal(await page.locator(".library-help").textContent(),t["projects.archive_note"],label+": archive note text");
      // R-213 finding 2: an absent part is left out, never handed over as null (which becomes the text "null").
      assert.deepStrictEqual(await page.evaluate(()=>[...document.querySelector("#app-main").childNodes].filter(node=>node.nodeType===Node.TEXT_NODE).map(node=>node.data)),[],label+": no stray text directly under main");
      await search("projects.search_archive");await audits(label+" archive");
      await page.goBack();await page.waitForSelector(".device-page");assert.equal(await page.evaluate(()=>location.hash),"#device",label+": Back leaves the projects area");
      await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list .project-card");
      const before=mock.requestLog.length;await page.reload();await page.waitForSelector(".project-list .project-card");
      await page.waitForFunction(()=>__projectsTest.storage().state==="idle",null,{timeout:15000});await page.waitForTimeout(300);
      assert.equal(mock.requestLog.slice(before).filter(row=>row.path==="/api/tracking/line"&&row.search===observation).length,1,label+": one observation after the reload");
      assert.deepStrictEqual(errors,[],label+": page errors");
    }finally{await context.close();}
  }
}
// S07-4/6 (plan #116 E1 Task 1.2): one kit row per project with its "…", the active project first, the annotations of
// today's card (active tag, frame notice, the rejected-quality notice) and the sub line with counts and the short date.
async function rows(browser,html){
  const sec=Date.UTC(2026,9,31,12)/1000-946684800,intersects=(a,b)=>a.x<b.x+b.width&&b.x<a.x+a.width&&a.y<b.y+b.height&&b.y<a.y+a.height;
  for(const language of ["en","de"]){
    const mock=withProjectsFixture(createMockBoard({html}));
    mock.tracking.projects=[{id:"r1",name:"Synthetic first",line_count:1,point_count:2,updated_at:sec,last_quality_accepted:false,mixed_frames:true,frames:{"Frame A":2,"Frame B":1}},
      {id:"r/2 active",name:"Synthetic active",line_count:0,point_count:0,created_at:sec},
      {id:"r3",name:"Synthetic third",line_count:3,point_count:1,updated_at:sec,unknown_frames:true,last_quality_accepted:true}];
    mock.tracking.active_project_id="r/2 active";
    const context=await browser.newContext({viewport:{width:390,height:844}}),page=await context.newPage(),errors=[];
    page.on("pageerror",error=>errors.push(error.message));
    await page.addInitScript(language=>localStorage.setItem("rtk-language",language),language);
    await page.route("http://local.test/**",route=>mock.fixture(route));
    try{
      await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list .project-card");
      const t=await page.evaluate(([language,sec])=>({d:RtkI18n.dictionaries[language],v:RtkI18n.v2de,date:RtkI18n.formatDate(new Date((sec+946684800)*1e3))}),[language,sec]),local=phrase=>language==="de"?t.v[phrase]:phrase;
      const seen=await page.evaluate(()=>[...document.querySelectorAll(".project-list>.project-card-wrap")].map(wrap=>({href:wrap.querySelector(".project-card").getAttribute("href"),
        name:wrap.querySelector(".project-card b").textContent,sub:wrap.querySelector(".project-card .kit-row-body>small").textContent,
        active:wrap.querySelector(".active-project").checkVisibility(),quality:[...wrap.querySelectorAll('[data-notice="quality"]')].filter(el=>el.checkVisibility()).length,
        frames:[...wrap.querySelectorAll('[data-notice="frames"]')].filter(el=>el.checkVisibility()).map(el=>[el.dataset.kind,el.getAttribute("aria-label")]),
        menu:[...wrap.querySelectorAll("button.project-menu[data-project-menu]")].map(el=>[el.dataset.projectMenu,el.getAttribute("aria-label")])})));
      const label=language+": ",menu=name=>t.d["ui.project_menu"].split("{name}").join(name);
      assert.deepStrictEqual(seen.map(row=>row.href),["/#projects/"+encodeURIComponent("r/2 active"),"/#projects/r1","/#projects/r3"],label+"the active project first, then the catalog");
      assert.deepStrictEqual(seen.map(row=>row.active),[true,false,false],label+"the active tag only on the first row");
      assert.equal(seen.reduce((sum,row)=>sum+row.quality,0),1,label+"one rejected-quality notice");assert.equal(seen[1].quality,1,label+"on the rejected project");
      assert.deepStrictEqual(seen.map(row=>row.frames.map(item=>item[0])),[[],["mix"],["unknown"]],label+"frame notices by kind");
      assert(seen[1].frames[0][1].startsWith(t.d["ui.frame_mix_warning"].split("{frames}")[0])&&seen[2].frames[0][1]===t.d["ui.frame_unknown_warning"],label+"frame notices keep their labels");
      assert.deepStrictEqual(seen.map(row=>row.sub),[t.d["projects.empty"]+" · "+t.date,"1 "+local("line")+" · 2 "+local("object points")+" · "+t.date,"3 "+local("lines")+" · 1 "+local("object point")+" · "+t.date],label+"sub lines");
      assert.deepStrictEqual(seen.map(row=>row.menu.length===1&&row.menu[0]),[["r/2 active",menu("Synthetic active")],["r1",menu("Synthetic first")],["r3",menu("Synthetic third")]],label+"one named menu per row");
      assert.equal(await page.locator(".project-card .project-menu").count(),0,label+"no nested button");
      for(const width of [320,390,1280]){
        await page.setViewportSize({width,height:844});const where=label+width;
        const boxes=await page.evaluate(()=>[...document.querySelectorAll(".project-list>.project-card-wrap")].map(wrap=>[wrap,wrap.querySelector(".project-card"),wrap.querySelector(".project-menu")].map(el=>{const r=el.getBoundingClientRect();return{x:r.x,y:r.y,width:r.width,height:r.height};})));
        for(const [wrap,card,button] of boxes){
          assert(button.width>=47.5&&button.height>=47.5&&card.height>=47.5,where+": both targets are 48 px");assert(!intersects(card,button),where+": card and menu do not overlap");
          assert(button.x>=wrap.x-.5&&button.x+button.width<=wrap.x+wrap.width+.5&&button.y>=wrap.y-.5&&button.y+button.height<=wrap.y+wrap.height+.5,where+": menu inside its row");
          assert(card.width>=wrap.width-64,where+": the card keeps its width");
        }
        assertLayout(await layoutAudit(page),where);assert.deepStrictEqual(await auditTargets(page),[],where+" targets");assert.deepStrictEqual(await auditContrast(page),[],where+" contrast");
      }
      const opener=page.locator('button.project-menu[data-project-menu="r1"]');await opener.click();await page.waitForSelector("dialog.project-menu-sheet[open]");
      await page.keyboard.press("Escape");await page.waitForSelector("dialog.project-menu-sheet",{state:"detached"});
      await page.waitForFunction(()=>document.activeElement&&document.activeElement.dataset.projectMenu==="r1");
      await page.locator('.project-card[href="/#projects/r3"]').click();await page.waitForURL("http://local.test/#projects/r3");
      assert.deepStrictEqual(errors,[],label+"page errors");
    }finally{await context.close();}
  }
}
// S41-3 (plan #116 E1 Task 1.3): without projects the library is one state form with one action; the checklist beside it
// follows the pill's freshness decision, ends with the page and turns "no current data" when Offline aborts the page.
function freshMock(html){const mock=withProjectsFixture(createMockBoard({html}));mock.tracking.projects=[];mock.tracking.archives=[];mock.tracking.active_project_id=null;mock.live.active_project=null;
  mock.live.current_fix={...mock.live.current_fix,qual:4,fix_status_text:"RTK_FIXED"};mock.live.measurement_defaults={samples:5,antenna_height_m:0,reference_frame:"",reference_frame_epoch:""};return mock;}
async function firstStart(browser,html){
  const mock=freshMock(html),page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",route=>mock.fixture(route));
  try{
    await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");
    await page.goto("http://local.test/#projects");await page.waitForSelector(".projects-first-start:visible");
    const d=await page.evaluate(()=>RtkI18n.dictionaries.en);
    assert.deepStrictEqual(await auditStateForm(page),[],"one state, one cause, one action");
    assert.deepStrictEqual(await auditSinglePrimary(page,"#app-main,.shell-bottom,.app-header"),[],"one primary");
    assert.equal(await page.locator("#header-extra > *").count(),0,"no header action beside the first project's button");
    assert.equal(await page.locator(".projects-first-start [data-part=state]").textContent(),d["projects.first_title"]);
    assert.deepStrictEqual(await page.evaluate(()=>[...document.querySelectorAll(".projects-first-checks li")].map(li=>Boolean(li.querySelector(".kit-mark"))&&li.innerText.trim().length>0)),[true,true,true],"three checks with a mark and a text");
    assert.equal(await page.locator('.projects-first-checks li:nth-child(3) a[href="/#measure/setup"]').count(),1,"antenna 0: the field setup link");
    assert.deepStrictEqual([await page.locator(".project-library-head").isVisible(),await page.locator(".project-list").isVisible(),await page.locator(".project-library-empty").isVisible()],[false,false,false],"no tabs, list or empty card");
    const posts=()=>mock.requestLog.filter(row=>row.method==="POST").length,before=posts();
    const [chooser]=await Promise.all([page.waitForEvent("filechooser"),page.getByRole("button",{name:d["projects.first_restore"],exact:true}).click()]);
    await chooser.setFiles([]);await page.waitForFunction(()=>__projectsTest.storage().state==="idle");assert.equal(posts(),before,"restore: no POST without a file");
    await page.getByRole("button",{name:d["projects.first_create"],exact:true}).click();await page.waitForSelector("dialog[open] [name=name]");
    await page.keyboard.press("Escape");await page.waitForSelector("dialog[open]",{state:"detached"});
    const one=structuredClone(await page.evaluate(()=>__projectsTest.tracking()));one.archives=[{id:"archive-0",project_id:"saved-0",name:"Synthetic archive",point_count:1,line_count:1,schema_version:5,archived_at:1793550000,size_bytes:1024}];
    await page.evaluate(tracking=>__projectsTest.render(tracking),one);
    assert(await page.locator(".project-library-tabs").isVisible(),"with an archive the tabs show");assert.equal(await page.locator('.project-library-tabs [href="/#archive"] .kit-count').textContent(),"1");
    assert(await page.locator(".projects-first-start").isVisible(),"the first start stays");assert(!await page.locator(".project-search").isVisible(),"no search without projects");
    one.projects=[{id:"p9",name:"Synthetic first project",line_count:0,point_count:0}];await page.evaluate(tracking=>__projectsTest.render(tracking),one);
    assert(!await page.locator(".projects-first-start").isVisible(),"a project ends the first start");assert.equal(await page.locator("#header-extra button.primary").count(),1,"the header action is back");
    assert(await page.locator(".project-search").isVisible()&&await page.locator(".project-list .project-card").isVisible(),"search and list");
    // test_first_start_unsubscribes_on_route_change: counters, not visibility.
    one.projects=[];await page.evaluate(tracking=>__projectsTest.render(tracking),one);await page.waitForSelector(".projects-first-start:visible");
    await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");const base=await page.evaluate(()=>__projectsTest.counts());
    await page.goto("http://local.test/#projects");await page.waitForSelector(".projects-first-start:visible");
    await page.evaluate(()=>{const node=__projectsTest.view().first,update=node.update;node.update=live=>{globalThis.__firstStartTicks=(globalThis.__firstStartTicks||0)+1;return update(live);};});
    await page.waitForFunction(()=>__projectsTest.counts().ticks>=2,null,{timeout:5000});
    assert(await page.evaluate(base=>__projectsTest.counts().listeners>base.listeners,base),"the block subscribes while shown");
    await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");const left=await page.evaluate(()=>__projectsTest.counts());
    await page.waitForTimeout(3000);const later=await page.evaluate(()=>__projectsTest.counts());
    assert.deepStrictEqual([left.listeners,left.owner],[base.listeners,base.owner],"route change: subscriptions back to the start");
    assert.equal(later.ticks,left.ticks,"no tick after the route change");
    assert.deepStrictEqual(errors,[]);
  }finally{await page.close();}
}
async function firstStartFreshness(browser,html){
  const mock=freshMock(html),page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",route=>mock.fixture(route));
  const d=()=>page.evaluate(()=>RtkI18n.dictionaries.en),receiver=()=>page.evaluate(()=>{const li=document.querySelector(".projects-first-checks li");return[li.querySelector(".kit-mark").dataset.state,li.innerText.trim()];});
  try{
    await page.goto("http://local.test/#projects");await page.waitForSelector(".projects-first-start:visible");const t=await d();
    await page.waitForFunction(()=>document.querySelector(".projects-first-checks li .kit-mark").dataset.state==="ok",null,{timeout:8000});
    mock.blockLive();const silent=Date.now();
    await page.waitForFunction(()=>document.querySelector(".projects-first-checks li .kit-mark").dataset.state==="stale",null,{timeout:8000});
    assert(Date.now()-silent<=4500,"stale within 4 s of silence");assert.deepStrictEqual(await receiver(),["stale",t["projects.first_held"]],"silence: the last values are old");
    await page.waitForFunction(()=>document.querySelector(".projects-first-checks li .kit-mark").dataset.state==="na",null,{timeout:20000});
    assert(Date.now()-silent<=14500,"no current data within 14 s of silence");assert.deepStrictEqual(await receiver(),["na",t["projects.first_no_link"]],"long silence: no current data");
    mock.releaseLive();await page.waitForFunction(()=>document.querySelector(".projects-first-checks li .kit-mark").dataset.state==="ok",null,{timeout:15000});
    // Offline through the real global handler (src/99-boot.js aborts the route owner, the page stays).
    await page.evaluate(()=>dispatchEvent(new Event("offline")));
    assert.deepStrictEqual(await receiver(),["na",t["projects.first_no_link"]],"offline: at once no current data");
    await page.waitForTimeout(2500);assert.deepStrictEqual(await receiver(),["na",t["projects.first_no_link"]],"offline: it stays");
    await page.evaluate(()=>dispatchEvent(new Event("online")));
    await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");
    mock.live.current_fix={...mock.live.current_fix,stale:true};
    await page.goto("http://local.test/#projects");await page.waitForSelector(".projects-first-start:visible");
    await page.waitForFunction(()=>document.querySelector(".projects-first-checks li .kit-mark").dataset.state==="stale",null,{timeout:10000});
    assert.deepStrictEqual(errors,[]);
  }finally{await page.close();}
}
async function behavior(browser,html){
  const mock=withProjectsFixture(createMockBoard({html}));archives(mock);
  mock.tracking.projects[0].name='Project <img src=x onerror="window.projectNameExecuted=true"> & "raw"';
  const encodedId="full /?%# project";mock.tracking.projects.push({id:encodedId,name:"Encoded synthetic",point_count:0,line_count:0});
  const page=await browser.newPage();
  await page.route("http://local.test/**",route=>mock.fixture(route));
  try{
    await page.goto("http://local.test/#projects");await page.waitForSelector(".project-search input");
    assert.equal(await page.locator(".project-card b").first().textContent(),mock.tracking.projects[0].name,"raw project name");
    assert.equal(await page.locator(".project-card img").count(),0,"name never becomes markup");
    assert.equal(await page.evaluate(()=>window.projectNameExecuted),undefined);
    assert.equal(await page.locator(".project-card").nth(2).getAttribute("href"),"/#projects/"+encodeURIComponent(encodedId),"opening link preserves full encoded id");
    assert.equal(await page.locator(".project-card .project-menu").count(),0,"opening control never nests an action button");
    const reads=()=>mock.requestLog.filter(row=>row.path==="/api/tracking").length,before=reads();
    await page.locator(".project-search input").fill("PrOjEcT");await page.locator(".project-search input").fill("missing");
    assert.equal(await page.locator(".project-card-wrap:visible").count(),0);assert.equal(reads(),before,"search is local");
    await page.locator(".project-library-empty button").click();
    const unchanged=await page.evaluate(async tracking=>{
      const view=__projectsTest.view(),input=view.search.input,card=view.cards.get(tracking.projects[0].id);let count=0;
      const observer=new MutationObserver(rows=>count+=rows.length);observer.observe(document.querySelector("#app-main"),{attributes:true,subtree:true,childList:true,characterData:true});
      __projectsTest.render(tracking);__projectsTest.render(structuredClone(tracking));await Promise.resolve();observer.disconnect();
      return {count,sameInput:input===__projectsTest.view().search.input,sameCard:card===__projectsTest.view().cards.get(tracking.projects[0].id)};
    },structuredClone(mock.tracking));
    assert.deepStrictEqual(unchanged,{count:0,sameInput:true,sameCard:true},"equal models preserve nodes and make zero mutations");
    await page.locator(".project-search input").fill("Project");
    const changed=structuredClone(mock.tracking);changed.projects[0].name="Project renamed <&>";changed.projects[0].point_count++;
    const retained=await page.evaluate(tracking=>{const input=__projectsTest.view().search.input;input.focus();input.setSelectionRange(2,5);__projectsTest.render(tracking);return {same:input===__projectsTest.view().search.input,value:input.value,selection:[input.selectionStart,input.selectionEnd],focused:document.activeElement===input};},changed);
    assert.deepStrictEqual(retained,{same:true,value:"Project",selection:[2,5],focused:true},"metadata refresh retains editing state");
    await page.waitForTimeout(650);
    const liveUpdates=await page.evaluate(async tracking=>{
      const input=__projectsTest.view().search.input,shifts=[];const observer=new PerformanceObserver(list=>shifts.push(...list.getEntries().map(entry=>({value:entry.value,recent:entry.hadRecentInput}))));
      observer.observe({type:"layout-shift"});for(let index=0;index<10;index++){tracking.projects[0].point_count++;__projectsTest.render(structuredClone(tracking));await new Promise(resolve=>requestAnimationFrame(resolve));}await new Promise(resolve=>requestAnimationFrame(resolve));observer.disconnect();
      return {focused:document.activeElement===input,selection:[input.selectionStart,input.selectionEnd],shifts:shifts.reduce((sum,item)=>sum+item.value,0),recent:shifts.some(item=>item.recent)};
    },changed);
    assert(liveUpdates.focused&&liveUpdates.selection[0]===2&&liveUpdates.selection[1]===5&&liveUpdates.shifts<.01&&!liveUpdates.recent,"ten real metadata updates preserve focus and CLS without recent input masking");
    await page.locator(".project-menu").first().click();await page.waitForSelector(".project-menu-sheet[open]");
    assert.equal(await page.locator(".project-sheet[open] h2:not(.kit-section-label)").textContent(),(await page.evaluate(()=>RtkI18n.dictionaries.en["export.title"])).replace("{name}",changed.projects[0].name),"stable callback uses current metadata");
    await page.keyboard.press("Escape");await page.waitForSelector(".project-menu-sheet",{state:"detached"});
    // The archive's own cases live in archiveRows and archiveSheet (plan #116 E4 Task 4.1); the query survives the round trip.
    await page.locator(".project-library-tabs a[role=tab]").last().click();await page.waitForSelector(".archive-card");
    await page.locator(".project-library-tabs a[role=tab]").first().click();await page.waitForSelector(".project-list");
    assert.equal(await page.locator(".project-search input").inputValue(),"Project","query survives canonical archive round trip");
    await page.locator(".project-search input").fill("Archive");await page.locator(".project-card:visible").click();
    await page.waitForURL("http://local.test/#projects/p2");await page.waitForFunction(()=>document.querySelector("#app-main").getAttribute("aria-busy")==="false");
    assert.equal(mock.tracking.active_project_id,"p1","opening preserves the measuring project");
    assert.equal(mock.requestLog.filter(row=>row.path==="/api/tracking"&&row.method==="POST"&&JSON.parse(row.body).action==="select_project").length,0);
    await page.goBack();await page.waitForSelector(".project-search input");assert.equal(await page.locator(".project-search input").inputValue(),"Archive","query survives project detail and native Back");
  }finally{await page.close();}
}
// S08-1/3/5 (plan #116 E4 Task 4.1): one kit row per archive, meta points · lines · date · size (no "schema"); from 900 px
// "Reactivate" with "takes minutes" and "…" beside it, below 900 px only the row, which opens the sheet. The search filters
// by name; the stakeout mark sits in the row.
async function archiveRows(browser,html){
  for(const [width,height] of [[390,844],[1280,800]]){
    const mock=withProjectsFixture(createMockBoard({html}));archives(mock);mock.tracking.archives[1].stakeout_data=true;
    const context=await browser.newContext({viewport:{width,height}}),page=await context.newPage(),errors=[],label="archive rows "+width;
    page.on("pageerror",error=>errors.push(error.message));
    await page.route("http://local.test/**",route=>mock.fixture(route));
    try{
      await page.goto("http://local.test/#archive");await page.waitForSelector(".archive-library .archive-card");
      const t=await page.evaluate(()=>RtkI18n.dictionaries.en);
      const rowsSeen=await page.evaluate(()=>[...document.querySelectorAll(".archive-card")].map(card=>{const visible=el=>Boolean(el&&el.getClientRects().length&&getComputedStyle(el).visibility!=="hidden");
        return{label:card.getAttribute("aria-label"),id:card.dataset.archiveId,title:card.querySelector(".kit-list-row b").textContent,sub:card.querySelector(".kit-list-row small").textContent,stakeout:card.querySelectorAll(".kit-list-row .archive-stakeout").length,
          reactivate:visible(card.querySelector('[data-archive-action="reactivate"]')),subtitle:card.querySelector('[data-archive-action="reactivate"] small').textContent,menu:visible(card.querySelector(".kit-list-row-menu")),row:visible(card.querySelector(".kit-list-row-main"))};}));
      assert.equal(rowsSeen.length,3,label+": three rows");
      rowsSeen.forEach((row,index)=>{const item=mock.tracking.archives[index],parts=row.sub.split(" · ");
        assert.deepStrictEqual([row.label,row.id,row.title],[item.name,item.id,item.name],label+": row "+index);
        assert.deepStrictEqual([parts.length,parts[0],parts[1],parts[3]],[4,"3 points","1 line",index+" kB"],label+": meta "+row.sub);assert(/^\d{4}-\d{2}-\d{2}$/.test(parts[2])&&!/schema/i.test(row.sub),label+": date, no schema "+row.sub);
        assert.equal(row.stakeout,index===1?1:0,label+": stakeout mark in its row");
        assert.deepStrictEqual([row.row,row.reactivate,row.menu],[true,width>=900,width>=900],label+": visible controls "+index);
        assert.equal(row.subtitle,t["projects.reactivate_time"],label+": takes minutes");});
      assert.deepStrictEqual(await auditSinglePrimary(page,"#app-main,.shell-bottom,.app-header"),[],label+": single primary");assert.deepStrictEqual(await auditDisabledReason(page),[],label+": disabled reasons");
      assert.deepStrictEqual(await auditTargets(page),[],label+": targets");assertLayout(await layoutAudit(page),label);
      const opener=width>=900?page.locator(".archive-card").first().locator(".kit-list-row-menu"):page.locator(".archive-card").first().locator(".kit-list-row-main");
      await opener.click();await page.waitForSelector("dialog.archive-sheet[open]");
      assert.equal(await page.locator("dialog.archive-sheet[open] h2").first().textContent(),mock.tracking.archives[0].name,label+": the sheet names the archive");
      assert.deepStrictEqual(await page.locator("dialog.archive-sheet[open] [data-archive-action]").evaluateAll(list=>list.map(node=>node.dataset.archiveAction)),["reactivate","download","verify","delete"],label+": four actions");
      await page.keyboard.press("Escape");await page.waitForSelector("dialog.archive-sheet",{state:"detached"});
      if(width>=900){await page.locator(".archive-card").nth(2).locator(".kit-list-row-main").click();await page.waitForSelector("dialog.archive-sheet[open]");await page.keyboard.press("Escape");await page.waitForSelector("dialog.archive-sheet",{state:"detached"});}
      await page.locator(".project-search input").fill("archive 1");
      assert.deepStrictEqual(await page.locator(".archive-card:visible").evaluateAll(list=>list.map(node=>node.getAttribute("aria-label"))),["Synthetic archive 1"],label+": search by name");
      await page.locator(".project-search input").fill("missing");await page.locator(".project-library-empty button").click();
      assert.equal(await page.locator(".archive-card:visible").count(),3,label+": reset search");
      assert.deepStrictEqual(errors,[],label+": page errors");
    }finally{await context.close();}
  }
}
// S08-5 (plan #116 E4 Task 4.1): the archive sheet - order, texts, the encoded download, Verify in the sheet (invalid, valid,
// a network failure is "could not be checked", a held result after closing paints nothing), Delete asks with the name field,
// and its history step: the current entry carries the sheet, Back closes it on #archive, another Back leaves the route.
async function archiveSheet(browser,html){
  const mock=withProjectsFixture(createMockBoard({html}));archives(mock);mock.tracking.archives[0].id="archive /?%# 0";
  const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];let mode="invalid",release,verifyRequests=0;
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",async route=>{
    if(new URL(route.request().url()).pathname==="/api/tracking"&&route.request().method()==="POST"&&route.request().postDataJSON().action==="verify_archive"){
      verifyRequests++;const answer=mode;if(answer==="held")await new Promise(resolve=>release=resolve);
      if(answer==="network")return route.abort("connectionreset");
      return route.fulfill({contentType:"application/json",body:JSON.stringify(answer==="valid"?{valid:true}:{valid:false,error:"index_checksum_mismatch"})}).catch(()=>{});
    }return mock.fixture(route);
  });
  const sheet="dialog.archive-sheet[open]",open=async()=>{await page.locator(".archive-card").first().locator(".kit-list-row-main").click();await page.waitForSelector(sheet);},
    verify=()=>page.locator(sheet+' [data-archive-action="verify"]').click(),result=()=>page.locator(sheet+" .archive-result").innerText(),
    settled=()=>page.waitForFunction(()=>!document.querySelector("dialog[open]")&&!(history.state&&history.state.rtkSheet));
  try{
    await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");
    await page.goto("http://local.test/#archive");await page.waitForSelector(".archive-card");
    const t=await page.evaluate(()=>RtkI18n.dictionaries.en);
    const zero=structuredClone(mock.tracking);zero.archives[0].archived_at=0;zero.archives[0].size_bytes=0;zero.archives[0].point_count=0;
    await page.evaluate(tracking=>__projectsTest.archive(tracking),zero);
    // D9: archived_at 0 is an unsynchronised clock and shows "—" in the date field; points and size stay values.
    const zeroText=await page.locator(".archive-card .kit-list-row small").first().innerText();assert.deepStrictEqual(zeroText.split(" · "),["0 points","1 line","—","0 kB"],"zero archive values remain values");
    const unknown=structuredClone(zero);delete unknown.archives[0].archived_at;unknown.archives[0].size_bytes=-1;delete unknown.archives[0].point_count;
    await page.evaluate(tracking=>__projectsTest.archive(tracking),unknown);
    const unknownText=await page.locator(".archive-card .kit-list-row small").first().innerText();assert(unknownText.includes("—")&&!/undefined|NaN/.test(unknownText),"missing archive values stay unknown");
    await page.evaluate(tracking=>__projectsTest.archive(tracking),mock.tracking);
    await open();assert.equal(verifyRequests,0,"no eager archive verification");
    const seen=await page.evaluate(sheet=>{const dialog=document.querySelector(sheet);return{actions:[...dialog.querySelectorAll("[data-archive-action]")].map(node=>[node.dataset.archiveAction,node.tagName,node.classList.contains("danger"),node.classList.contains("primary"),node.querySelector("small:not(.kit-reason)")?.textContent||"",node.getAttribute("href")]),
      description:dialog.querySelector(".kit-sheet-content>p").textContent,result:dialog.querySelector(".archive-result").hidden,state:history.state,dangerFocused:document.activeElement.matches("button.danger")};},sheet);
    assert.deepStrictEqual(seen.actions,[["reactivate","BUTTON",false,true,t["projects.reactivate_note"],null],["download","A",false,false,"","/api/tracking/export?format=archive&archive_id="+encodeURIComponent(mock.tracking.archives[0].id)],
      ["verify","BUTTON",false,false,t["projects.verify_note"],null],["delete","BUTTON",true,false,"",null]],"order, kinds, notes, encoded download");
    assert(seen.description.startsWith("3 points · 1 line · ")&&seen.result,"the meta line and no result yet");
    assert(seen.state&&seen.state.rtkSheet,"the current entry carries the sheet");assert(!seen.dangerFocused,"Delete is not focused");
    assert.deepStrictEqual(await auditSinglePrimary(page,sheet),[],"one primary in the sheet");assert.deepStrictEqual(await auditTargets(page),[],"sheet targets");
    await verify();await page.waitForFunction(sheet=>document.querySelector(sheet+" .archive-result").textContent.includes("index_checksum_mismatch"),sheet);
    mode="valid";await verify();await page.waitForFunction(sheet=>document.querySelector(sheet+" .archive-result").textContent.includes("verified"),sheet);
    mode="network";await verify();await page.waitForFunction(sheet=>document.querySelector(sheet+" .archive-result").textContent.includes(RtkI18n.dictionaries.en["projects.check_unavailable"]),sheet);
    assert(!(await result()).includes("Invalid archive"),"network failure is unknown, not invalid");
    // Back closes the sheet and stays on #archive; the next Back leaves the route.
    await page.goBack();await page.waitForSelector("dialog.archive-sheet",{state:"detached"});await settled();assert.equal(await page.evaluate(()=>location.hash),"#archive","Back closes the sheet on #archive");
    // A lost answer keeps the storage owner's lock until its next observation (plan #116 E0); wait for it before the next run.
    await page.waitForFunction(()=>__projectsTest.storage().state==="idle",null,{timeout:15000});
    await open();mode="held";await verify();for(let count=0;!release&&count<100;count++)await page.waitForTimeout(10);assert(release,"verification request held");
    const notices=await page.locator(".feedback-item").count();await page.keyboard.press("Escape");await page.waitForSelector("dialog.archive-sheet",{state:"detached"});await settled();
    release();await page.waitForFunction(()=>__projectsTest.storage().state==="idle");await page.waitForTimeout(30);
    assert.equal(await page.locator(".archive-result").count(),0,"a closed sheet shows no late result");assert.equal(await page.locator(".feedback-item").count(),notices,"a late result creates no foreign feedback");
    await open();await page.locator(sheet+' [data-archive-action="delete"]').click();await page.waitForSelector("dialog[open] input[name=confirm]");
    const ask=await page.locator("dialog[open] p.muted").innerText();assert.equal(ask,t["projects.archive_delete_text"].replace("{name}",mock.tracking.archives[0].name).replace("{points}","3 points").replace("{lines}","1 line"),"Delete names points and lines");
    assert(!await page.evaluate(()=>document.activeElement.matches("button.danger")),"destructive action is not default focused");
    await page.locator("dialog[open] input[name=confirm]").fill("wrong");await page.locator("dialog[open] input[name=confirm]").press("Enter");
    assert.equal(mock.requestLog.filter(row=>row.path==="/api/tracking"&&row.method==="POST"&&JSON.parse(row.body).action==="delete_archive").length,0,"wrong archive name cannot delete");
    await page.keyboard.press("Escape");await page.waitForSelector("dialog[open]",{state:"detached"});await settled();
    await page.goBack();await page.waitForSelector(".device-page");assert.equal(await page.evaluate(()=>location.hash),"#device","the next Back leaves the archive");
    assert.deepStrictEqual(errors,[],"page errors");
  }finally{if(release)release();await page.close();}
}
// Plan #116 E4 Task 4.2 (finding r1-7): every reported outcome of the archive actions, visible. Deleting runs "Deleting
// archive …" in the dock and its own answer replaces it ("deleted", or with stakeout_cleanup "pending" a warning that names
// the later cleanup); a refusal shows the firmware's text; a lost answer says "not confirmed" and then only what the list
// read afterwards shows. Verify names a missing archive file. A reactivation that leaves its archive (cleanup pending) marks
// the row; 409 storage_busy shows the refusal, never "reactivated", and keeps Reactivate locked until an observation.
async function archiveOutcomes(browser,html){
  const mock=withProjectsFixture(createMockBoard({html}));archives(mock);
  const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];let deleteAnswer=null,reactivateAnswer=null,line="free",verifyAnswer=null,held=null;
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",async route=>{
    const request=route.request(),url=new URL(request.url());
    if(url.pathname==="/api/tracking/line"&&line==="busy")return route.fulfill({status:503,contentType:"application/json",body:'{"error":"storage_busy","message":"Storage maintenance in progress. Please wait."}'});
    if(url.pathname==="/api/tracking"&&request.method()==="POST"){const body=request.postDataJSON();
      if(body.action==="delete_archive"){if(held)await held;const answer=deleteAnswer;
        if(answer==="lost"){mock.tracking.archives=mock.tracking.archives.filter(item=>item.id!==body.archive_id);return route.abort("connectionreset");}
        if(answer.status)return route.fulfill({status:answer.status,contentType:"application/json",body:JSON.stringify(answer.body)});
        mock.tracking.archives=mock.tracking.archives.filter(item=>item.id!==body.archive_id);return route.fulfill({contentType:"application/json",body:JSON.stringify({archive_id:body.archive_id,freed_bytes:900,stakeout_cleanup:answer.cleanup})});}
      if(body.action==="verify_archive")return route.fulfill({contentType:"application/json",body:JSON.stringify(verifyAnswer)});
      if(body.action==="reactivate_archive"){const answer=reactivateAnswer;if(answer.status)return route.fulfill({status:answer.status,contentType:"application/json",body:JSON.stringify(answer.body)});
        const item=mock.tracking.archives.find(entry=>entry.id===body.archive_id);mock.tracking.projects.push({id:item.project_id,name:item.name,point_count:3,line_count:1});
        return route.fulfill({contentType:"application/json",body:JSON.stringify({cleanup_pending:true,result:{}})});}}
    return mock.fixture(route);
  });
  const sheet="dialog.archive-sheet[open]",dockItem='#feedback-dock .feedback-item[data-key="maintenance"]';
  const dock=async kind=>{await page.waitForFunction(([selector,kind])=>document.querySelector(selector)?.classList.contains(kind),[dockItem,kind],{timeout:15000});return page.locator(dockItem+" .feedback-text").innerText();};
  const openSheet=async name=>{await page.locator(`.archive-card[aria-label="${name}"] .kit-list-row-main`).click();await page.waitForSelector(sheet);};
  const remove=async item=>{await openSheet(item.name);await page.locator(sheet+' [data-archive-action="delete"]').click();const ask=page.locator("dialog.action-sheet[open]");await ask.waitFor();
    await ask.locator("input[name=confirm]").fill(item.name);await ask.locator("button[type=submit]").click();};
  const idle=()=>page.waitForFunction(()=>__projectsTest.storage().state==="idle",null,{timeout:15000});
  try{
    await page.goto("http://local.test/#archive");await page.waitForSelector(".archive-card");await idle();
    const t=await page.evaluate(()=>RtkI18n.dictionaries.en),fill=(key,name)=>t[key].replace("{name}",name);
    // Success: the running note while the answer is held (every lock with its reason), then the run's own answer.
    let release;held=new Promise(resolve=>release=resolve);deleteAnswer={cleanup:"done"};let item=mock.tracking.archives[0];await remove(item);
    assert.equal(await dock("running"),fill("projects.archive_deleting",item.name),"deleting: running");
    await openSheet(mock.tracking.archives[1].name);
    assert.deepStrictEqual(await page.locator(sheet+' [data-archive-action="delete"] .kit-reason').textContent(),t["projects.storage_running"],"a second storage run is locked with its reason");
    assert.deepStrictEqual(await auditDisabledReason(page),[],"disabled reasons during a run");await page.keyboard.press("Escape");await page.waitForSelector(sheet,{state:"detached"});
    held=null;release();assert.equal(await dock("ok"),fill("ui.archive_deleted",item.name),"deleting: own answer");
    await page.waitForSelector(`.archive-card[aria-label="${item.name}"]`,{state:"detached"});
    // stakeout_cleanup "pending": a success with the note.
    deleteAnswer={cleanup:"pending"};item=mock.tracking.archives[0];await remove(item);
    assert.equal(await dock("warn"),fill("ui.archive_deleted",item.name)+" "+t["projects.sets_pending"],"pending: success with a note");
    await page.waitForSelector(`.archive-card[aria-label="${item.name}"]`,{state:"detached"});
    // A refusal: the firmware's text, the row stays.
    mock.tracking.archives.push({id:"archive-r",project_id:"saved-r",name:"Synthetic archive r",point_count:2,line_count:0,archived_at:1793550000,size_bytes:512});
    await page.evaluate(()=>{location.hash="projects";});await page.waitForSelector(".project-list");await page.evaluate(()=>{location.hash="archive";});await page.waitForSelector('.archive-card[aria-label="Synthetic archive r"]');
    deleteAnswer={status:409,body:{error:"recording_active",message:"Synthetic refusal: finish the measurement first."}};await remove(mock.tracking.archives.at(-1));
    assert.equal(await dock("critical"),"Synthetic refusal: finish the measurement first.","refusal: the firmware's text");assert.equal(await page.locator('.archive-card[aria-label="Synthetic archive r"]').count(),1,"refusal: the row stays");
    // A lost answer: "not confirmed", then what the list read afterwards shows - never "deleted".
    await idle();deleteAnswer="lost";await remove(mock.tracking.archives.at(-1));
    assert.equal(await dock("warn"),t["projects.storage_unknown"],"lost: not confirmed");
    await page.waitForFunction(([selector,text])=>document.querySelector(selector+" .feedback-text")?.textContent===text,[dockItem,fill("projects.applied","Synthetic archive r")],{timeout:15000});
    // Verify: a listed archive whose file is missing.
    await idle();verifyAnswer={valid:false,error:"archive_missing"};await openSheet(mock.tracking.archives[0].name);await page.locator(sheet+' [data-archive-action="verify"]').click();
    await page.waitForFunction(([sheet,text])=>document.querySelector(sheet+" .archive-result")?.textContent.includes(text),[sheet,t["projects.archive_missing"]]);
    await page.keyboard.press("Escape");await page.waitForSelector(sheet,{state:"detached"});await idle();
    // Reactivation 409 storage_busy: the refusal, never "reactivated", Reactivate locked until an observation frees it.
    reactivateAnswer={status:409,body:{error:"storage_busy",message:"Storage maintenance in progress. Please wait."}};line="busy";item=mock.tracking.archives[0];
    await openSheet(item.name);await page.locator(sheet+' [data-archive-action="reactivate"]').click();const ask=page.locator("dialog.action-sheet[open]");await ask.waitFor();await ask.locator("button[type=submit]").click();
    assert.equal(await dock("critical"),"Storage maintenance in progress. Please wait.","busy: the refusal");
    await openSheet(item.name);assert.equal(await page.locator(sheet+' [data-archive-action="reactivate"]').isDisabled(),true,"busy: Reactivate locked");
    assert.equal(await page.locator(sheet+' [data-archive-action="reactivate"] .kit-reason').textContent(),t["projects.storage_running"],"busy: with its reason");
    await page.keyboard.press("Escape");await page.waitForSelector(sheet,{state:"detached"});line="free";await idle();
    assert(!(await page.locator("#feedback-dock").innerText()).includes("reactivated"),"busy: never reactivated");
    // Cleanup pending: the project is active, the archive stays listed and its row says so.
    reactivateAnswer={};await openSheet(item.name);assert.equal(await page.locator(sheet+' [data-archive-action="reactivate"]').isDisabled(),false,"free again");
    await page.locator(sheet+' [data-archive-action="reactivate"]').click();await ask.waitFor();await ask.locator("button[type=submit]").click();
    assert.equal(await dock("warn"),t["ui.reactivation_cleanup_pending"],"cleanup pending: warning");
    await page.waitForFunction(([name,text])=>document.querySelector(`.archive-card[aria-label="${name}"] .kit-row-status`)?.textContent.includes(text),[item.name,t["projects.archive_project_active"]]);
    assert.deepStrictEqual(errors,[],"page errors");
  }finally{await page.close();}
}
// Plan #116 E4 Task 4.3 (W30): the archive follows the storage owner across pages and reloads. A reactivation through the
// real monitor against this test's own device answers (progress with the run's request_id, the POST held): the row says
// "Reactivating …" while it runs and Reactivate is locked with the owner's reason everywhere; the instance that began the run
// rebuilds through the action, a later instance re-reads once when the run ends, an instance elsewhere reads nothing.
async function reactivationSync(browser,html){
  const cases=["stay","return","elsewhere","failed-here","failed-returned","reload"];
  for(const name of cases){
    const mock=withProjectsFixture(createMockBoard({html}));archives(mock);
    const context=await browser.newContext({viewport:{width:1280,height:800}}),page=await context.newPage(),errors=[],label="reactivationSync "+name;
    page.on("pageerror",error=>errors.push(error.message));
    const device={op:{operation:null,state:"idle",processed:0,total:0},posts:[],catalogReads:0,line:"free",lineHold:null,heldPost:null};
    await page.route("http://local.test/**",async route=>{
      const request=route.request(),url=new URL(request.url());
      if(url.pathname==="/api/tracking/line"){if(device.lineHold)await device.lineHold;return device.line==="busy"?route.fulfill({status:503,contentType:"application/json",body:'{"error":"storage_busy","message":"Storage maintenance in progress. Please wait."}'}):route.fulfill({status:404,contentType:"application/json",body:'{"error":"line_not_found","message":"Line not found."}'});}
      if(url.pathname==="/api/tracking"&&request.method()==="GET"&&url.searchParams.get("view")==="progress")return route.fulfill({contentType:"application/json",body:JSON.stringify({storage_operation:device.op,storage_boot_id:"boot-1"})});
      if(url.pathname==="/api/tracking"&&request.method()==="GET"&&!url.search)device.catalogReads++;
      if(url.pathname==="/api/tracking"&&request.method()==="POST"&&request.postDataJSON().action==="reactivate_archive"){
        const body=request.postDataJSON();device.posts.push(body);device.op={operation:"reactivate_archive",request_id:body.request_id,archive_id:body.archive_id,state:"writing",processed:1,total:3};
        await new Promise(resolve=>device.heldPost=resolve);return route.abort("connectionreset").catch(()=>{});
      }
      return mock.fixture(route);
    });
    const t=await (async()=>{await page.goto("http://local.test/#archive");await page.waitForSelector(".archive-card");return page.evaluate(()=>RtkI18n.dictionaries.en);})();
    const finish=state=>{const item=mock.tracking.archives[0];if(state==="complete"){mock.tracking.archives=mock.tracking.archives.slice(1);mock.tracking.projects.push({id:item.project_id,name:item.name,point_count:3,line_count:1});}
      device.op={...device.op,state,processed:3,...(state==="complete"?{result:{}}:{error:"Synthetic reactivation failure"})};};
    const start=async()=>{await page.locator(".archive-card").first().locator('[data-archive-action="reactivate"]').click();
      const ask=page.locator("dialog.action-sheet[open]");await ask.waitFor();
      assert.equal(await ask.locator("p.muted").innerText(),t["projects.reactivate_text"].replace("{name}",mock.tracking.archives[0].name).replace("{points}","3 points"),label+": the question names points and the duration");
      await ask.locator("button[type=submit]").click();await page.waitForFunction(()=>__projectsTest.storage().phase==="sent");};
    const running=async()=>{await page.waitForFunction(text=>document.querySelector(".archive-card .kit-row-status")?.textContent.includes(text),t["projects.reactivating"],{timeout:1500});
      const reasons=await page.locator('.archive-card [data-archive-action="reactivate"]').evaluateAll(list=>list.map(node=>[node.disabled,node.querySelector(".kit-reason").textContent]));
      reasons.forEach(([disabled,reason],index)=>assert.deepStrictEqual([disabled,reason],[true,t["projects.storage_running"]],label+": Reactivate locked with its reason "+index));
      assert.deepStrictEqual(await auditDisabledReason(page),[],label+": disabled reasons");
      assert.equal(await page.locator(".archive-card").nth(1).locator(".kit-row-status").count(),0,label+": only the own row names the run");};
    const readsAfter=async(before,expected)=>{await page.waitForTimeout(2500);assert.equal(device.catalogReads-before,expected,label+": catalogue reads after the end");};
    try{
      if(name==="reload"){
        // A foreign run holds the device: the line read is refused while it lasts, and this app's POST would get 409.
        device.op={operation:"reactivate_archive",request_id:"other",state:"writing",processed:1,total:3};device.line="busy";let free;device.lineHold=new Promise(resolve=>free=resolve);
        await page.reload();await page.waitForSelector(".archive-card");
        const reason=()=>page.locator(".archive-card").first().locator('[data-archive-action="reactivate"] .kit-reason').textContent();
        assert.equal(await reason(),t["projects.storage_unknown"],label+": after the reload Reactivate waits for the first observation");
        device.lineHold=null;free();await page.waitForFunction(text=>document.querySelector('.archive-card [data-archive-action="reactivate"] .kit-reason')?.textContent===text,t["projects.storage_running"]);
        assert.equal(await page.locator('.archive-card [data-archive-action="reactivate"]').first().isDisabled(),true,label+": 503 storage_busy keeps the lock");
        device.op={operation:"reactivate_archive",request_id:"other",state:"complete",processed:3,total:3,result:{}};device.line="free";
        await page.waitForFunction(()=>document.querySelector('.archive-card [data-archive-action="reactivate"]')?.disabled===false,null,{timeout:12000});
        // The owner marks "sent" before W0 emits the POST (its CSRF read comes first): wait for the device, then count.
        await start();for(let count=0;!device.posts.length&&count<250;count++)await page.waitForTimeout(20);await page.waitForTimeout(200);assert.equal(device.posts.length,1,label+": one tap, one run");finish("complete");
        await page.waitForSelector(`.archive-card[aria-label="${mock.tracking.projects.at(-1).name}"]`,{state:"detached",timeout:5000});
        await page.waitForFunction(()=>document.querySelector('#feedback-dock .feedback-item[data-key="maintenance"]')?.classList.contains("ok"));
      }else{
        await start();await running();
        if(name==="return"||name==="failed-returned"){await page.locator(".project-library-tabs a[role=tab]").first().click();await page.waitForSelector(".project-list");
          await page.locator(".project-library-tabs a[role=tab]").last().click();await page.waitForSelector(".archive-card");await running();}
        if(name==="elsewhere"){await page.evaluate(()=>{location.hash="device";});await page.waitForSelector(".device-page");}
        const before=device.catalogReads;finish(name.startsWith("failed")?"failed":"complete");
        await page.waitForFunction(()=>__projectsTest.storage().state==="idle",null,{timeout:5000});
        if(name.startsWith("failed")){
          await page.waitForFunction(()=>document.querySelector('#feedback-dock .feedback-item[data-key="maintenance"]')?.classList.contains("critical"));
          assert((await page.locator('#feedback-dock .feedback-item[data-key="maintenance"]').innerText()).includes("Synthetic reactivation failure"),label+": the firmware's text");
          // The instance that began the run rebuilds only on its own success; a later instance re-reads once.
          await readsAfter(before,name==="failed-here"?0:1);
          assert.equal(await page.locator('.archive-card [data-archive-action="reactivate"]:disabled').count(),0,label+": buttons free");
          assert.equal(await page.locator(".archive-card .kit-row-status").count(),0,label+": no row names a run");
        }else{
          await page.waitForFunction(()=>document.querySelector('#feedback-dock .feedback-item[data-key="maintenance"]')?.classList.contains("ok"));
          await readsAfter(before,name==="elsewhere"?0:1);
          if(name!=="elsewhere"){assert.equal(await page.locator(".archive-card").count(),2,label+": the row is gone");
            await page.locator(".project-library-tabs a[role=tab]").first().click();await page.waitForSelector(".project-list");
            assert(await page.locator(".project-card b").evaluateAll((list,name)=>list.some(node=>node.textContent===name),mock.tracking.projects.at(-1).name),label+": the project is in Current");}
        }
      }
      assert.deepStrictEqual(errors,[],label+": page errors");
    }finally{if(device.heldPost)device.heldPost();await context.close();}
  }
}
// Plan #116 E4 Task 4.3: the archive sheet's close matrix (as the new-project sheet's, Task 3.1): Back, Escape, Close and a
// reload each end the sheet without a write and the archive stays the route.
async function archiveSheetClose(browser,html){
  const mock=withProjectsFixture(createMockBoard({html}));archives(mock);
  const page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",route=>mock.fixture(route));
  const sheet="dialog.archive-sheet[open]",writes=()=>mock.requestLog.filter(row=>row.method==="POST").length;
  const open=async()=>{await page.locator(".archive-card").first().locator(".kit-list-row-main").click();await page.waitForSelector(sheet);};
  // After a reload the shell keeps the entry's own state (as for every sheet); the other closings leave no sheet entry.
  const closed=async(label,entry=true)=>{await page.waitForSelector("dialog.archive-sheet",{state:"detached"});if(entry)await page.waitForFunction(()=>!(history.state&&history.state.rtkSheet));
    assert.equal(await page.evaluate(()=>location.hash),"#archive",label+": the archive stays");assert.equal(writes(),0,label+": nothing written");};
  try{
    await page.goto("http://local.test/#archive");await page.waitForSelector(".archive-card");
    await open();await page.goBack();await closed("Back");
    await open();await page.keyboard.press("Escape");await closed("Escape");
    await open();await page.locator(sheet+" .sheet-actions button").first().click();await closed("Close");
    await open();await page.reload();await page.waitForSelector(".archive-card");await closed("reload",false);
    assert.deepStrictEqual(errors,[],"page errors");
  }finally{await page.close();}
}
async function catalogRefreshFocus(browser,html){
  const mock=withProjectsFixture(createMockBoard({html})),page=await browser.newPage();let held=false,release;
  await page.route("http://local.test/**",async route=>{
    const url=new URL(route.request().url());
    if(held&&url.pathname==="/api/tracking"&&route.request().method()==="GET"&&!url.search)await new Promise(resolve=>release=resolve);
    return mock.fixture(route);
  });
  try{
    await page.goto("http://local.test/#projects");await page.waitForSelector(".project-search input");
    for(const [name,id,change] of [
      ["append","p1",()=>mock.tracking.projects.push({id:"p3",name:"Later sibling",point_count:0,line_count:0})],
      ["remove sibling","p1",()=>mock.tracking.projects=mock.tracking.projects.filter(item=>item.id!=="p3")],
      ["append again","p1",()=>mock.tracking.projects.push({id:"p3",name:"Later sibling",point_count:0,line_count:0})],
      // Plan #116 E1: the active project stays on top, so the two others swap and the focused row really moves.
      ["move focused row","p2",()=>mock.tracking.projects=[mock.tracking.projects[0],mock.tracking.projects[2],mock.tracking.projects[1]]]
    ]){
      await page.locator(".project-library-tabs a[role=tab]").last().click();await page.waitForURL("http://local.test/#archive");await page.waitForSelector(".archive-library",{state:"attached"});await page.waitForSelector('.project-library-tabs [aria-selected="true"][href="/#archive"]');
      release=null;held=true;await page.locator(".project-library-tabs a[role=tab]").first().click();await page.waitForSelector(".project-list");
      for(let count=0;!release&&count<100;count++)await page.waitForTimeout(10);assert(release,"bounded SWR read held");
      const selector='.project-card[href="/#projects/'+id+'"]',before=await page.locator(selector).elementHandle(),top=()=>before.evaluate(node=>node.getBoundingClientRect().top);await before.focus();const was=await top();change();held=false;release();
      await page.waitForFunction(expected=>__projectsTest.view().tracking.projects.map(item=>item.id).join(",")===expected,mock.tracking.projects.map(item=>item.id).join(","));
      assert(await before.evaluate(node=>node.isConnected&&document.activeElement===node),name+" preserves exact focused control through actual async SWR");
      assert.equal(await page.locator(".project-list>.project-card-wrap").first().locator(".project-card").getAttribute("href"),"/#projects/p1",name+": the active project stays on top");
      if(name==="move focused row")assert.notEqual(await top(),was,name+": the focused row moved");
    }
  }finally{if(release)release();await page.close();}
}
// #116 E4 fix round 4 (R-244): Current reads nothing on its own. From its first paint on it compares the list with the live
// data (active project and its point/line counts) and says "not confirmed" in words, with a symbol and role=status, with
// one Reload of touch size; Reload is one mount (one GET), the confirming read hides the note; a failed list read shows
// it at once and a cached render keeps it. EN and DE.
async function currentUnconfirmed(browser,html){
  for(const language of ["en","de"]){
    const mock=withProjectsFixture(createMockBoard({html})),page=await browser.newPage({viewport:{width:390,height:844}}),errors=[],label="currentUnconfirmed "+language,device={reads:0,fail:false};
    page.on("pageerror",error=>errors.push(error.message));
    await page.route("http://local.test/**",async route=>{const request=route.request(),url=new URL(request.url());
      if(url.pathname==="/api/tracking"&&request.method()==="GET"&&!url.search){device.reads++;if(device.fail)return route.fulfill({status:500,contentType:"application/json",body:'{"error":"synthetic_failure","message":"Synthetic failure."}'});}
      return mock.fixture(route);});
    // Every state in which the list is in the document while the note is hidden although it must show (window.__unmarked);
    // the first paint must show it, so the expectation starts true.
    await page.addInitScript(()=>{window.__expectNote=true;window.__unmarked=0;addEventListener("DOMContentLoaded",()=>new MutationObserver(()=>{const list=document.querySelector(".project-list"),note=document.querySelector(".library-doubt");if(window.__expectNote&&list&&(!note||note.hidden))window.__unmarked++;}).observe(document.body,{childList:true,subtree:true,attributes:true,attributeFilter:["hidden"]}));});
    const note=()=>page.evaluate(()=>{const node=document.querySelector(".library-doubt"),button=node&&node.querySelector("button");return node&&{shown:!node.hidden&&node.checkVisibility(),text:node.textContent,role:node.getAttribute("role"),symbol:node.querySelector("[aria-hidden=true]")?.textContent,button:button&&button.textContent,height:button&&button.getBoundingClientRect().height};});
    const hidden=()=>page.waitForFunction(()=>{const node=document.querySelector(".library-doubt");return node&&node.hidden;},null,{timeout:15000}),shownNow=()=>page.waitForFunction(()=>{const node=document.querySelector(".library-doubt");return node&&!node.hidden;},null,{timeout:15000});
    const active=mock.tracking.projects.find(project=>project.id===mock.tracking.active_project_id),other=mock.tracking.projects.find(project=>project.id!==active.id);
    try{
      // First paint: the list names one active project, the live data (already in the store) another one with 90 points.
      mock.live.active_project={...mock.live.active_project,id:other.id,name:other.name,point_count:90,line_count:other.line_count};
      await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");if(language==="de")await page.evaluate(()=>RtkI18n.setLanguage("de"));
      await page.waitForFunction(id=>__projectsTest.live()?.active_project?.id===id,other.id,{timeout:15000});
      await page.goto("http://local.test/#projects");
      await page.waitForSelector(".project-list .project-card-wrap");await page.waitForFunction(()=>__projectsTest.storage().state==="idle",null,{timeout:15000});
      const t=await page.evaluate(language=>RtkI18n.dictionaries[language],language),first=await note();
      assert.equal(await page.evaluate(()=>window.__unmarked),0,label+": the note from the first paint on");
      assert.ok(first.shown&&first.text.includes(t["projects.list_unconfirmed"])&&first.symbol==="⚠"&&first.role==="status",label+": words and symbol "+JSON.stringify(first));
      assert.ok(first.button===t["projects.reload"]&&first.height>=48,label+": one Reload of touch size "+JSON.stringify(first));
      let before=device.reads;await page.waitForTimeout(3000);assert.equal(device.reads-before,0,label+": the contradiction alone reads nothing");
      // The device confirms: Reload reads once, the note goes.
      await page.evaluate(()=>{window.__expectNote=false;});mock.tracking.active_project_id=other.id;other.point_count=90;
      await page.click(".library-doubt button");await hidden();await page.waitForTimeout(1500);
      assert.equal(device.reads-before,1,label+": Reload reads once, the confirming read hides the note");
      // A live packet with other counts on the open list: the note, no read.
      before=device.reads;mock.live.active_project={...mock.live.active_project,point_count:95};await shownNow();await page.waitForTimeout(1500);
      assert.equal(device.reads-before,0,label+": other counts show the note without a read");
      // A failed list read: the note at once; leaving and coming back paints the cached list with the note.
      mock.live.active_project={...mock.live.active_project,point_count:90};await hidden();device.fail=true;before=device.reads;
      await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");await page.goto("http://local.test/#projects");
      await shownNow();
      assert.ok(device.reads-before>=1,label+": the failed read happened");
      await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");await page.evaluate(()=>{window.__expectNote=true;window.__unmarked=0;});
      await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list .project-card-wrap");await shownNow();
      assert.equal(await page.evaluate(()=>window.__unmarked),0,label+": the cached render keeps the note");
      await page.evaluate(()=>{window.__expectNote=false;});device.fail=false;await page.waitForTimeout(500);await page.click(".library-doubt button");await hidden();
      assert.deepStrictEqual(errors,[],label+": page errors");
    }finally{await page.close();}
  }
}
// Plan #116 E2 Task 2.1 (finding 15): the row's menu takes the project of the newest read, even when the list signature
// stays the same (a one-frame project's count is not part of it). The list comes from the cache, the revalidation brings 4.
async function menuContext(browser,html){
  const mock=withProjectsFixture(createMockBoard({html})),page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",route=>mock.fixture(route));
  const id=mock.tracking.projects[1].id;mock.tracking.projects[1].frames={ETRS89:3};
  try{
    await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list .project-card");
    const signature=()=>page.evaluate(()=>__projectsTest.signature(__projectsTest.view().tracking)),before=await signature();
    await page.goto("http://local.test/#device");await page.waitForSelector(".device-page");
    mock.tracking.projects[1].frames={ETRS89:4};
    await page.goto("http://local.test/#projects");
    await page.waitForFunction(id=>__projectsTest.view()?.tracking.projects.find(item=>item.id===id)?.frames?.ETRS89===4,id);
    assert.equal(await signature(),before,"the signature does not see the frame count");
    await page.locator('[data-project-menu="'+id+'"]').click();await page.waitForSelector(".project-sheet[open]");
    const t=await page.evaluate(()=>RtkI18n.dictionaries.en),frame=async()=>(await page.locator(".project-sheet .export-fact").evaluateAll(nodes=>nodes.map(node=>[node.querySelector("dt").textContent,node.querySelector("dd").textContent]))).find(([label])=>label===t["export.frame"]);
    assert.deepStrictEqual(await frame(),[t["export.frame"],"ETRS89 4"],"the menu shows the newest frame count");
    await page.keyboard.press("Escape");await page.waitForSelector(".project-sheet",{state:"detached"});
    // The same view renders a read whose only change is the frame count: the signature stops the rebuild, not the context.
    await page.evaluate(id=>{const fresh=structuredClone(__projectsTest.view().tracking);fresh.projects.find(item=>item.id===id).frames={ETRS89:5};__projectsTest.render(fresh);},id);
    assert.equal(await signature(),before,"still the same signature");
    await page.locator('[data-project-menu="'+id+'"]').click();await page.waitForSelector(".project-sheet[open]");
    assert.deepStrictEqual(await frame(),[t["export.frame"],"ETRS89 5"],"the same view's menu shows the newest read");
    await page.keyboard.press("Escape");await page.waitForSelector(".project-sheet",{state:"detached"});
    assert.deepStrictEqual(errors,[]);
  }finally{await page.close();}
}
// Plan #116 E2 Task 2.3: archiving from the sheet is the owner's run; while it is held, Optimize over the bridge is refused
// with its reason and the running notice names the project; the own answer shows the success in the dock, the row is gone.
async function archiveOwned(browser,html){
  const mock=withProjectsFixture(createMockBoard({html})),page=await browser.newPage({viewport:{width:390,height:844}}),errors=[];let release=null,posts=0;
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",async route=>{
    const url=new URL(route.request().url()),request=route.request();
    if(url.pathname==="/api/tracking"&&request.method()==="POST"&&request.postDataJSON().action==="archive_project"){posts++;await new Promise(resolve=>release=resolve);}
    if(url.pathname==="/api/tracking"&&request.method()==="POST"&&request.postDataJSON().action==="compact")posts++;
    return mock.fixture(route);
  });
  const item=key=>page.evaluate(key=>{const node=document.querySelector('#feedback-dock .feedback-item[data-key="'+key+'"]');return node?[[...node.classList].find(name=>["running","ok","warn","critical"].includes(name)),node.textContent]:null;},key);
  try{
    await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list .project-card");
    await page.waitForFunction(()=>__projectsTest.storage().state==="idle");
    const t=await page.evaluate(()=>RtkI18n.dictionaries.en),project=mock.tracking.projects.find(entry=>entry.id!==mock.tracking.active_project_id);
    await page.locator('[data-project-menu="'+project.id+'"]').click();await page.waitForSelector(".project-sheet[open]");
    await page.locator('.project-sheet [data-project-action="archive"]').click();
    const confirm=page.locator("dialog.action-sheet[open]").getByRole("button",{name:"Archive project",exact:true});await confirm.waitFor();await confirm.click();
    for(let count=0;!release&&count<200;count++)await page.waitForTimeout(10);assert(release,"archive POST held");
    const running=await item("maintenance");assert(running&&running[0]==="running"&&running[1].includes(t["export.archiving"].replace("{name}",project.name)),"the running notice names the project: "+JSON.stringify(running));
    await page.evaluate(()=>{document.querySelector("details.data-management").open=true;});
    await page.locator("details.data-management").getByRole("button",{name:"Optimize storage",exact:true}).click();
    await page.waitForFunction(text=>[...document.querySelectorAll("#feedback-dock .feedback-item")].some(node=>node.textContent.includes(text)),t["projects.storage_running"]);
    assert.equal(await page.locator("dialog.action-sheet[open]").count(),0,"no second dialog");assert.equal(posts,1,"one POST");
    assert.deepStrictEqual(await item("maintenance"),running,"the holder's notice stays");
    release();release=null;
    await page.waitForFunction(()=>__projectsTest.storage().state==="idle"&&__projectsTest.storage().last.outcome==="succeeded");
    await page.waitForFunction(text=>document.querySelector('#feedback-dock .feedback-item[data-key="maintenance"]')?.textContent.includes(text),"Project “"+project.name+"” archived");
    assert.equal((await item("maintenance"))[0],"ok","success in the dock");
    await page.waitForSelector('[data-project-menu="'+project.id+'"]',{state:"detached"});
    assert.deepStrictEqual(errors,[]);
  }finally{if(release)release();await page.close();}
}
// The storage owner (plan #116 E0) through the real page: the bridge's Optimize and Restore, the observation by path and query.
async function owner(browser,html){
  const mock=withProjectsFixture(createMockBoard({html})),page=await browser.newPage(),errors=[];let line="free",compact="held",release=null,lineRelease=null,compactPosts=0;
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",async route=>{
    const url=new URL(route.request().url()),request=route.request();
    if(url.pathname==="/api/tracking/line"&&url.search==="?project_id=0&line_id=0&limit=1"){
      if(line==="held")await new Promise(resolve=>lineRelease=resolve);
      return route.fulfill(line==="busy"?{status:503,contentType:"application/json",body:JSON.stringify({error:"storage_busy",message:"Storage maintenance in progress. Please wait."})}:{status:404,contentType:"application/json",body:JSON.stringify({error:"line_not_found",message:"Line not found."})}).catch(()=>{});
    }
    if(url.pathname==="/api/tracking"&&request.method()==="POST"&&request.postDataJSON().action==="compact"){
      compactPosts++;const mode=compact;if(mode==="timeout")return route.abort("timedout");
      if(mode==="held")await new Promise(resolve=>release=resolve);
      return route.fulfill({contentType:"application/json",body:JSON.stringify({ok:true})}).catch(()=>{});
    }
    return mock.fixture(route);
  });
  const storage=()=>page.evaluate(()=>__projectsTest.storage()),blocked=()=>page.evaluate(()=>__projectsTest.blocked());
  const waitState=(state,extra="")=>page.waitForFunction(([state,extra])=>{const s=__projectsTest.storage();return s.state===state&&(!extra||s.phase===extra||s.reason===extra);},[state,extra],{timeout:15000});
  const dock=text=>page.waitForFunction(text=>[...document.querySelectorAll("#feedback-dock .feedback-item")].some(item=>item.textContent.includes(text)),text,{timeout:15000});
  const maintenance=()=>page.evaluate(()=>{const item=document.querySelector('#feedback-dock .feedback-item[data-key="maintenance"]');return item?[...item.classList].find(name=>["running","ok","warn","critical"].includes(name))+": "+item.textContent:"";});
  const open=async()=>{await page.waitForSelector(".project-list");await page.evaluate(()=>{document.querySelector("details.data-management").open=true;});};
  const button=name=>page.locator("details.data-management").getByRole("button",{name,exact:true});
  const optimize=async()=>{await button("Optimize storage").click();const confirm=page.locator("dialog.action-sheet").getByRole("button",{name:"Optimize",exact:true});await confirm.waitFor();await confirm.click();};
  const running="A storage operation is running on the device",unconfirmed="The device has not confirmed its storage state yet";
  try{
    await page.goto("http://local.test/#projects");await open();await waitState("idle");
    // (a) a held optimize; a second start over the bridge and over the entry itself is refused with a notice of its own
    await optimize();await waitState("running","sent");for(let count=0;!release&&count<200;count++)await page.waitForTimeout(10);assert(release,"compact held");
    assert.notEqual(await blocked(),null,"(g) blocked while running");
    const serial=(await storage()).serial;await button("Restore backup").click();await dock(running);
    await page.evaluate(()=>{__projectsTest.compact();});await page.waitForTimeout(100);
    assert.equal((await storage()).serial,serial,"(a) the holder is unchanged");assert.equal(compactPosts,1,"(a) one POST");
    assert.equal(await page.locator("dialog.action-sheet").count(),0,"(a) no second dialog");assert.match(await maintenance(),/^running: /,"(a) the holder's running notice stays");
    // (b, c) leave while it runs, come back: the same run; the answer after leaving rebuilds nothing of the old page
    await page.goto("http://local.test/#device");await page.waitForTimeout(200);
    await page.goto("http://local.test/#projects");await open();assert.equal((await storage()).state,"running","(b) the page shown later sees the same run");
    release();release=null;await waitState("idle");await dock("Recording storage optimized");
    assert.equal((await storage()).last.outcome,"succeeded","(b) succeeded on its own answer");
    await optimize();for(let count=0;!release&&count<200;count++)await page.waitForTimeout(10);
    const list=await page.locator(".project-list").elementHandle();release();release=null;await waitState("idle");
    await page.waitForFunction(old=>!old.isConnected||document.querySelector(".project-list")!==old,list,{timeout:5000});
    await open();await optimize();for(let count=0;!release&&count<200;count++)await page.waitForTimeout(10);await page.goto("http://local.test/#device");await page.waitForTimeout(300);
    await page.evaluate(()=>{document.querySelector("#app-main").firstElementChild.__ownerMark=true;});release();release=null;await waitState("idle");
    assert(await page.evaluate(()=>Boolean(document.querySelector("#app-main").firstElementChild.__ownerMark)),"(c) an answer after leaving rebuilds nothing; before leaving, the list was rebuilt");
    // (d) the POST times out: unknown; an observation answered 503 keeps the lock, 404 frees it, then "ended without confirming"
    await page.goto("http://local.test/#projects");await open();line="busy";compact="timeout";await optimize();
    await waitState("unknown");await dock(unconfirmed);await waitState("unknown","busy");assert.notEqual(await blocked(),null,"(g) blocked while unknown");
    line="free";await waitState("idle");await dock("ended the storage operation without confirming");assert.equal((await storage()).last.outcome,"unknown","(d) never a success");
    // (e) reload during a held optimize: refused before the first observation and while busy, allowed after 404
    compact="held";await optimize();await waitState("running","sent");line="held";await page.reload();await open();
    await button("Restore backup").click();await dock(unconfirmed);assert.equal((await storage()).reason,"reload");
    line="busy";lineRelease();await waitState("unknown","busy");await button("Restore backup").click();await dock(running);
    line="free";await waitState("idle");
    // (f) the file picker is dismissed: idle, nothing sent
    const [chooser]=await Promise.all([page.waitForEvent("filechooser"),button("Restore backup").click()]);assert.equal((await storage()).state,"running");
    await chooser.setFiles([]);await waitState("idle");assert.equal((await storage()).last.outcome,"cancelled","(f) cancelled");
    assert.deepStrictEqual(errors,[]);
  }finally{if(release)release();if(lineRelease)lineRelease();await page.close();}
}
// Plan #116 E3 Task 3.1 (S32-1): "New project" is one sheet - name, the frame line of the field setup, "activate now" -
// and "Create and activate" writes create before select and lands on the new project. Back, Escape, Cancel and a reload
// close it without a write; an open line locks the switch with its reason.
async function newProject(browser,html){
  const mock=withProjectsFixture(createMockBoard({html}));mock.live.measurement_defaults={reference_frame:"SYNTH89",antenna_height_m:1.8,samples:3};
  const page=await browser.newPage({viewport:{width:1280,height:900}}),errors=[],writes=[];page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",route=>{const request=route.request(),url=new URL(request.url());
    if(url.pathname==="/api/tracking"&&request.method()==="POST"&&request.postDataJSON().action==="create_project"){
      writes.push("create_project");
      const {name,activate}=request.postDataJSON();
      const project={id:mock.tracking.active_line?"p-later":"p-new",name,line_count:0,point_count:0};
      mock.tracking.projects.push(project);
      // Old clients get immediate activation. The field app must keep the active state until its separate select.
      if(activate!==false){mock.tracking.active_project_id=project.id;mock.live.active_project=project;}
      const tracking_live={active_project:mock.live.active_project,active_line:mock.live.active_line};
      return route.fulfill({json:{id:project.id,tracking_live}});
    }
    if(url.pathname==="/api/tracking"&&request.method()==="POST")writes.push(request.postDataJSON().action);
    return mock.fixture(route);});
  // closed: the sheet is gone and its own history.back() has landed - a browser reload sent before that lands is aborted
  // by the traversal (R-240), as the app's own leaveDocument knows (src/15-store-api.js). A reload takes no step: the new
  // document starts on the sheet's entry.
  const SHEET="dialog.project-create-sheet[open]",sheet=page.locator(SHEET),open=async()=>{await page.locator("#header-extra button.primary").click();await sheet.waitFor();},
    closed=async label=>{await page.waitForSelector(SHEET,{state:"detached"});if(label!=="reload")await page.waitForFunction(()=>!(history.state&&history.state.rtkSheet));assert.deepStrictEqual(writes,[],label+": nothing written");},
    toggle=sheet.locator("button.kit-switch"),submit=sheet.locator(".sheet-actions button[type=submit]");
  try{
    await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list");
    await page.locator("#header-extra button.primary").dblclick();await sheet.waitFor();await page.waitForTimeout(100);
    assert.equal(await page.locator("dialog[open]").count(),1,"a double tap opens one sheet");
    assert.equal(await sheet.locator("h2").first().textContent(),"New project");
    assert.equal(await sheet.locator(".project-create-frame").textContent(),"New points: SYNTH89 (field setup) · antenna 1.800 m","the frame line of the field setup");
    assert.equal(await toggle.getAttribute("aria-checked"),"true","activate now is on");assert.equal((await submit.textContent()).trim(),"Create and activate");
    assert((await toggle.innerText()).includes(mock.tracking.projects.find(item=>item.id===mock.tracking.active_project_id).name),"the switch names the project that stays");
    assert((await toggle.innerText()).includes("is no longer active"),"on: the current project is no longer active");
    await toggle.click();assert.equal(await toggle.getAttribute("aria-checked"),"false");assert.equal((await submit.textContent()).trim(),"Create project","the submit follows the switch");
    assert(!(await toggle.innerText()).includes("no longer active"),"off: no “no longer active” (create only)");
    await toggle.click();assert((await toggle.innerText()).includes("is no longer active"),"on again: the explanation is back");
    const box=await sheet.boundingBox();assert(box.width<=520&&Math.abs(box.x+box.width/2-640)<=2,"a centred dialog of at most 520 px: "+JSON.stringify(box));
    assert.deepStrictEqual(await auditSinglePrimary(page,SHEET),[],"one primary in the sheet");assert.deepStrictEqual(await auditTargets(page),[],"targets");
    await page.goBack();await closed("Back");
    await open();await page.keyboard.press("Escape");await closed("Escape");
    await open();await sheet.locator(".sheet-actions button").first().click();await closed("Cancel");
    await open();await page.reload();await page.waitForSelector(".project-list");await closed("reload");
    await page.evaluate(()=>RtkI18n.setLanguage("de"));await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list");await open();
    assert.equal(await sheet.locator(".project-create-frame").textContent(),"Neue Punkte: SYNTH89 (Feldeinrichtung) · Antenne 1,800 m","German: the decimal comma");
    assert.deepStrictEqual(await auditLocaleText(page,"de",SHEET),[],"German sheet text");
    const keepsDe=await page.evaluate(()=>RtkI18n.t("projects.create_keeps",{name:""}).trim());
    assert((await toggle.innerText()).includes(keepsDe),"German, on: the current project is no longer active");
    await toggle.click();assert(!(await toggle.innerText()).includes(keepsDe),"German, off: no “no longer active”");
    await page.keyboard.press("Escape");await closed("Escape (de)");await page.evaluate(()=>RtkI18n.setLanguage("en"));
    const activeBefore=mock.tracking.active_project_id;
    mock.live.active_line=mock.tracking.active_line={id:"line-1",state:"recording"};await page.reload();await page.waitForSelector(".project-list");await page.waitForFunction(()=>Boolean((__projectsTest.tracking()||{}).active_line));await open();
    assert.equal(await toggle.getAttribute("aria-checked"),"false","an open line: activate now is off");assert(await toggle.isDisabled(),"and locked");
    assert((await sheet.innerText()).includes("Finish the open line first."),"with its reason");assert(!(await sheet.innerText()).includes("no longer active"),"an open line forces it off: no “no longer active”");assert.deepStrictEqual(await auditDisabledReason(page,SHEET),[],"a visible reason");
    await page.keyboard.press("Escape");await closed("Escape (open line)");await open();
    await sheet.locator("[name=name]").fill("Synthetic later");await submit.click();
    await page.waitForFunction(()=>location.hash==="#projects/p-later");
    await page.waitForFunction(()=>[...document.querySelectorAll(".feedback-item")].some(node=>node.textContent.includes("Project “Synthetic later” created")));
    assert.deepStrictEqual(writes,["create_project"],"an open line: create without a select");
    assert.equal(mock.tracking.active_project_id,activeBefore,"creating keeps the line's project active");
    assert.equal(await page.evaluate(()=>__projectsTest.live().active_line.id),"line-1");
    writes.length=0;mock.live.active_line=mock.tracking.active_line=null;
    await page.evaluate(()=>{location.hash="#projects";});
    await page.reload();await page.waitForSelector(".project-list");await page.waitForFunction(()=>!(__projectsTest.tracking()||{}).active_line);await open();
    await sheet.locator("[name=name]").fill("Synthetic new");await submit.click();
    await page.waitForFunction(()=>location.hash==="#projects/p-new");await page.waitForSelector('.project-activation a[href="/#measure"]');
    assert.deepStrictEqual(writes,["create_project","select_project"],"create before select, once each");
    assert.equal(mock.tracking.active_project_id,"p-new","the new project is active");
    await page.waitForFunction(()=>[...document.querySelectorAll(".feedback-item")].some(node=>node.textContent.includes("created and activated")));
    // Review P2-4: pagehide alone ends the flow - the sheet closes, the opener is free again, nothing is sent.
    writes.length=0;await page.evaluate(()=>{location.hash="#projects";});await page.waitForSelector(".project-list");await open();
    await page.evaluate(()=>dispatchEvent(new Event("pagehide")));await page.waitForSelector(SHEET,{state:"detached"});
    await page.waitForFunction(()=>{const button=document.querySelector("#header-extra button.primary");return button&&!button.disabled&&button.getAttribute("aria-busy")!=="true";});
    await page.waitForTimeout(200);assert.deepStrictEqual(writes,[],"pagehide: nothing sent");
    assert.deepStrictEqual(errors,[]);
  }finally{await page.close();}
}
// Plan #116 E3 Task 3.2: a lost create answer is never resent and never guessed - the list is filtered by the name for an
// explicit choice; a lost select answer is read back and worded as what the list shows, never "activated".
async function newProjectLost(browser,html){
  const mock=withProjectsFixture(createMockBoard({html})),page=await browser.newPage({viewport:{width:390,height:900}}),errors=[],writes=[];let lose="create_project";
  page.on("pageerror",error=>errors.push(error.message));
  await page.route("http://local.test/**",route=>{const request=route.request(),url=new URL(request.url());
    if(url.pathname==="/api/tracking"&&request.method()==="POST"){const body=request.postDataJSON();writes.push(body.action);
      if(body.action==="create_project"){const project={id:"p-lost-"+writes.length,name:body.name,line_count:0,point_count:0};mock.tracking.projects.push(project);
        return body.action===lose?route.abort("connectionreset"):route.fulfill({contentType:"application/json",body:JSON.stringify({id:project.id})});}
      if(body.action==="select_project"&&lose==="select_project"){mock.tracking.active_project_id=body.project_id;return route.abort("connectionreset");}}
    return mock.fixture(route);});
  const sheet=page.locator("dialog.project-create-sheet[open]"),create=async name=>{await page.locator("#header-extra button.primary").click();await sheet.waitFor();await sheet.locator("[name=name]").fill(name);await sheet.locator(".sheet-actions button[type=submit]").click();},
    notice=text=>page.waitForFunction(text=>[...document.querySelectorAll(".feedback-item")].some(node=>node.textContent.includes(text)),text);
  try{
    await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list");
    await create("Synthetic lost");await notice("Not confirmed whether “Synthetic lost” was created; new projects with this name: 1.");
    await page.waitForFunction(()=>document.querySelector(".project-search input").value==="Synthetic lost");
    assert.equal(await page.locator(".project-card:visible").count(),1,"the list shows the candidate for an explicit choice");
    assert.deepStrictEqual(writes,["create_project"],"never resent, never a select");assert.equal(await page.evaluate(()=>location.hash),"#projects","no navigation");
    writes.length=0;lose="select_project";await page.locator(".project-search input").fill("");
    await create("Synthetic chosen");await notice("Project “Synthetic chosen” created · Active");
    assert.deepStrictEqual(writes,["create_project","select_project"],"one select, never resent");
    assert.equal(await page.locator(".feedback-item",{hasText:"created and activated"}).count(),0,"never “activated” without the own answer");
    await page.waitForFunction(()=>/^#projects\/p-lost-/.test(location.hash));
    assert.deepStrictEqual(errors,[]);
  }finally{await page.close();}
}
// Review P2-1: a lost create answer, started from Current or from Archive, in English and German: the app shows Current
// with the name filter applied and the candidate visible.
async function newProjectLostFrom(browser,html){
  for(const [route,language] of [["projects","en"],["archive","en"],["projects","de"],["archive","de"]]){
    const mock=withProjectsFixture(createMockBoard({html})),page=await browser.newPage({viewport:{width:390,height:900}}),errors=[],writes=[],where=`#${route} (${language})`;
    mock.tracking.archives=[{id:"archive-1",project_id:"saved-1",name:"Synthetic archive",point_count:3,line_count:1,schema_version:5,archived_at:1793550000,size_bytes:1024}];
    page.on("pageerror",error=>errors.push(error.message));
    await page.route("http://local.test/**",route=>{const request=route.request(),url=new URL(request.url());
      if(url.pathname==="/api/tracking"&&request.method()==="POST"){const body=request.postDataJSON();writes.push(body.action);
        if(body.action==="create_project"){mock.tracking.projects.push({id:"p-lost",name:body.name,line_count:0,point_count:0});return route.abort("connectionreset");}}
      return mock.fixture(route);});
    try{
      await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list");await page.evaluate(language=>RtkI18n.setLanguage(language),language);
      await page.evaluate(route=>{location.hash="#"+route;},route);await page.waitForSelector(route==="archive"?".archive-library":".project-list");
      const sheet=page.locator("dialog.project-create-sheet[open]");await page.locator("#header-extra button.primary").click();await sheet.waitFor();
      await sheet.locator("[name=name]").fill("Synthetic lost");await sheet.locator(".sheet-actions button[type=submit]").click();
      const text=await page.evaluate(()=>RtkI18n.t("projects.create_candidates",{name:"Synthetic lost",count:1}));
      if(language==="en")assert.equal(text,"Not confirmed whether “Synthetic lost” was created; new projects with this name: 1.");
      await page.waitForFunction(text=>[...document.querySelectorAll(".feedback-item")].some(node=>node.textContent.includes(text)),text);
      await page.waitForFunction(()=>location.hash==="#projects"&&document.querySelector(".project-list")&&(document.querySelector(".project-search input")||{}).value==="Synthetic lost",null,{timeout:5000}).catch(()=>{});
      assert.equal(await page.evaluate(()=>location.hash),"#projects",where+": Current is shown");
      assert.equal(await page.locator(".project-search input").inputValue(),"Synthetic lost",where+": the name filter is applied");
      assert.equal(await page.locator(".project-card:visible").count(),1,where+": the candidate is visible for an explicit choice");
      assert.deepStrictEqual(writes,["create_project"],where+": never resent, never a select");
      assert.deepStrictEqual(errors,[],where);
    }finally{await page.close();}
  }
}
// R-240: after a lost create answer the list with the name filter and the candidate stays on screen while the library
// revalidates (the fresh catalogue the candidates came from is shown at once, no skeleton). The page's end wins in both
// orders: ended before the candidates read answers → nothing written (no filter, no cached catalogue); ended while the
// revalidation runs → Current is not painted again.
async function newProjectLostSlowRead(browser,html){
  for(const order of ["revalidation","candidates"]){
    const mock=withProjectsFixture(createMockBoard({html})),page=await browser.newPage({viewport:{width:390,height:900}}),errors=[],writes=[],held=order==="candidates"?1:2;
    let reads=-1,release,answered;const gate=new Promise(resolve=>{release=resolve;}),done=new Promise(resolve=>{answered=resolve;});
    page.on("pageerror",error=>errors.push(error.message));
    await page.route("http://local.test/**",async route=>{const request=route.request(),url=new URL(request.url());
      if(url.pathname==="/api/tracking"&&request.method()==="POST"){const body=request.postDataJSON();writes.push(body.action);
        if(body.action==="create_project"){mock.tracking.projects.push({id:"p-slow",name:body.name,line_count:0,point_count:0});reads=0;return route.abort("connectionreset");}}
      if(url.pathname==="/api/tracking"&&request.method()==="GET"&&reads>=0&&++reads===held){try{await gate;await mock.fixture(route).catch(()=>{});}finally{answered();}return;}
      return mock.fixture(route);});
    const ended=()=>page.evaluate(()=>{location.hash="#archive";window.__painted=0;new MutationObserver(records=>{for(const record of records)for(const node of record.addedNodes)if(node.nodeType===1&&(node.matches(".project-list")||node.querySelector(".project-list")))window.__painted++;}).observe(document.querySelector("#app-main"),{childList:true,subtree:true});});
    try{
      await page.goto("http://local.test/#projects");await page.waitForSelector(".project-list");
      await page.locator("#header-extra button.primary").click();const sheet=page.locator("dialog.project-create-sheet[open]");await sheet.waitFor();
      await sheet.locator("[name=name]").fill("Synthetic slow");await sheet.locator(".sheet-actions button[type=submit]").click();
      const notice=()=>page.waitForFunction(()=>[...document.querySelectorAll(".feedback-item")].some(node=>node.textContent.includes("new projects with this name: 1")));
      if(order==="revalidation"){
        await notice();
        await page.waitForFunction(()=>(document.querySelector(".project-search input")||{}).value==="Synthetic slow",null,{timeout:5000}).catch(()=>{});
        assert.equal(await page.evaluate(()=>(document.querySelector(".project-search input")||{}).value),"Synthetic slow","the name filter stays on screen while the library revalidates");
        assert.equal(await page.locator(".project-card:visible").count(),1,"the candidate stays visible while the library revalidates");
        await ended();release();await done;await page.waitForSelector(".archive-library",{state:"attached"});await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>setTimeout(resolve))));
        assert.equal(await page.evaluate(()=>window.__painted),0,"no paint of Current after the page ended");
      }else{
        await page.waitForFunction(()=>[...document.querySelectorAll(".feedback-item")].some(node=>node.textContent.includes("yet; checking")));await ended();await page.waitForSelector("#app-main .screen-skeleton, .archive-library",{state:"attached"});release();await done;await notice();await page.waitForSelector(".archive-library",{state:"attached"});
                assert.equal(await page.evaluate(()=>window.__painted),0,"no paint of Current after the page ended");
        await page.evaluate(()=>{location.hash="#projects";});await page.waitForSelector(".project-list .project-card");
        assert.equal(await page.locator(".project-search input").inputValue(),"","no filter written for an ended page");
        assert.equal(await page.locator(".stale-stamp").count(),0,"no catalogue cached for an ended page");
      }
      assert.equal(await page.evaluate(()=>location.hash),order==="revalidation"?"#archive":"#projects");
      assert.deepStrictEqual(writes,["create_project"],order+": never resent, never a select");assert.deepStrictEqual(errors,[],order);
    }finally{release();await page.close();}
  }
}
async function main(){
  const {chromium}=require("playwright"),html=fs.readFileSync(process.env.RTK_APP_HTML,"utf8"),mock=createMockBoard({html}),artifacts=process.env.RTK_PROJECT_ARTIFACT_DIR||path.join("/tmp","esp-rtk-projects-"+Date.now());fs.mkdirSync(artifacts,{recursive:true});let checked=0;
  mock.tracking.archives=[0,1,2].map(index=>({id:"archive-"+index,project_id:"saved-"+index,name:"Synthetic archive "+index,point_count:3,line_count:1,schema_version:5,archived_at:1793550000,size_bytes:index*1024}));
  const browser=await chromium.launch({headless:true});
  try{
    await chrome(browser,html);
    await rows(browser,html);
    await firstStart(browser,html);
    await firstStartFreshness(browser,html);
    await behavior(browser,html);
    await archiveRows(browser,html);
    await archiveSheet(browser,html);
    await archiveOutcomes(browser,html);
    await reactivationSync(browser,html);
    await archiveSheetClose(browser,html);
    await catalogRefreshFocus(browser,html);
    await owner(browser,html);
    await currentUnconfirmed(browser,html);
    await menuContext(browser,html);
    await archiveOwned(browser,html);
    await newProject(browser,html);
    await newProjectLost(browser,html);
    await newProjectLostFrom(browser,html);
    await newProjectLostSlowRead(browser,html);
    const page=await browser.newPage({viewport:{width:390,height:900}}),errors=[];
    page.on("pageerror",error=>errors.push(error.message));
    await page.route("http://local.test/**",route=>{
      if(new URL(route.request().url()).pathname==="/api/tracking"&&route.request().method()==="POST"&&route.request().postDataJSON().action==="verify_archive")return route.fulfill({contentType:"application/json",body:JSON.stringify({valid:false,error:"index_checksum_mismatch"})});
      return mock.fixture(route);
    });
    await page.goto("http://local.test/#projects");await page.waitForSelector(".project-search input");
    assert.equal(await page.locator(".project-card:visible").count(),2);
    await page.locator(".project-search input").fill("missing");assert.equal(await page.locator(".project-card-wrap:visible").count(),0);
    assert(await page.locator(".project-library-empty").isVisible());
    await page.locator(".project-library-empty button").click();assert.equal(await page.locator(".project-card:visible").count(),2);
    await page.locator(".project-library-tabs a[role=tab]").last().click();await page.waitForSelector(".archive-card");
    assert.equal(await page.locator(".archive-card").count(),3);assert(await page.locator(".project-search").isVisible(),"the archive has its search");
    await page.locator(".archive-card").first().locator(".kit-list-row-main").click();await page.locator('dialog.archive-sheet[open] [data-archive-action="verify"]').click();
    await page.waitForFunction(()=>document.querySelector("dialog.archive-sheet .archive-result").textContent.includes("index_checksum_mismatch"));
    await page.keyboard.press("Escape");await page.waitForSelector("dialog.archive-sheet",{state:"detached"});
    mock.tracking.projects[0].unknown_frames=true;mock.tracking.projects[0].name="Synthetic project with a very long name <&> "+"Long ".repeat(10);
    mock.tracking.archives[0].name="Synthetic archive with a very long name <&> "+"Long ".repeat(10);
    for(const language of ["en","de"]){
      await page.evaluate(language=>RtkI18n.setLanguage(language),language);
      for(const theme of ["light","dark","high-contrast"]){
        await page.evaluate(theme=>RtkI18n.setTheme(theme),theme);
        for(const width of [320,360,390,480,1280]){
          await page.setViewportSize({width,height:900});
          for(const [route,selector] of [["projects",".project-list"],["archive",".archive-library"]]){
            await page.goto("http://local.test/#"+route);await page.waitForSelector(selector);
            const label=[route,language,theme,width].join("-");
            assertLayout(await layoutAudit(page),label);
            assert.deepStrictEqual(await auditTargets(page),[],label+" targets");
            assert.deepStrictEqual(await auditContrast(page),[],label+" contrast");
            assert.deepStrictEqual(await auditNonText(page,"#app-main *"),[],label+" nontext contrast");
            assert.deepStrictEqual(await auditStateCueText(page),[],label+" state cues");
            assert.deepStrictEqual(await auditOverlap(page),[],label+" overlap");
            fs.writeFileSync(path.join(artifacts,label+".json"),JSON.stringify({route,language,theme,width,passed:true},null,2));
            if(width===320||width===1280)await page.screenshot({path:path.join(artifacts,label+".png")});checked++;
          }
        }
      }
    }
    // An empty archive keeps its empty card; no projects at all is the first start (plan #116 E1 Task 1.3).
    for(const route of ["projects","archive"]){
      mock.tracking.projects=[];mock.tracking.archives=[];mock.tracking.active_project_id=null;mock.live.active_project=null;await page.goto("http://local.test/#"+route);await page.waitForSelector(route==="archive"?".project-library-empty:visible":".projects-first-start:visible");
      if(route==="archive")assert.equal(await page.locator(".project-library-empty button:visible").count(),0,"empty is distinct from filtered no-match");
      else assert.deepStrictEqual([await page.locator(".project-library-empty").isVisible(),...await auditStateForm(page)],[false],"projects empty: the first start, not the empty card");
      assertLayout(await layoutAudit(page),route+" empty");assert.deepStrictEqual(await auditTargets(page),[]);assert.deepStrictEqual(await auditContrast(page),[]);
    }
    assert.deepStrictEqual(await auditFocus(page,12,{nonText:true}),[],"project library keyboard focus");
    assert.deepStrictEqual(errors,[]);fs.writeFileSync(path.join(artifacts,"summary.json"),JSON.stringify({checked,pendingVisualReferences:pendingVisualStates.map(state=>state.name)},null,2));
  }finally{await browser.close();}
  console.log("projects=ok");
}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={main,chrome,rows,firstStart,firstStartFreshness,behavior,archiveRows,archiveSheet,archiveOutcomes,reactivationSync,archiveSheetClose,catalogRefreshFocus,owner,currentUnconfirmed,menuContext,archiveOwned,newProject,newProjectLost,newProjectLostFrom,newProjectLostSlowRead,...require("./lib/visual").splitVisualStates(pendingVisualStates,["projects.current","projects.archive","projects.first-start"])};
