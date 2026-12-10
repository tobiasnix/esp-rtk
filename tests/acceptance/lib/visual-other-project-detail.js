// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),contract=require('./visual-other-contract');
const names=['empty','small-active','small-inactive','large-simplified','frame-known','tools','layers-off','fullscreen','line-detail','point-detail','activate-confirm','frame-prefilled','frame-empty','frame-unavailable','frame-assigned','map-loading','map-failed'];
const LINE_FACTS='dialog.project-line-sheet[open] .project-line-body .kit-card';
function states(){return names.map(name=>{
 const id=name==='empty'?'p2':name==='large-simplified'?'p3':'p1',frame=name.startsWith('frame-')&&name!=='frame-known';
 const state={name:'project.'+name,route:'projects/'+id,landmarks:[name==='map-loading'?'[data-project-map-loading]':name==='map-failed'?'[data-project-fallback]':'.project-workspace','.app-header',...(name==='line-detail'?[LINE_FACTS]:[])],ready:name==='map-loading'?'[data-project-map-loading]':name==='map-failed'?'[data-project-fallback]':'.project-tabs',allowBusy:name==='map-loading',fixture:mock=>{
  const c=contract.control(mock,{posts:[],defaults:name.slice(6),preview:{total:3397,other_unknown:134,recorded_frame_count:2,points:1,lines:[],scope_token:'scope65'}});
  mock.tracking.projects[0].updated_at=846720000;mock.tracking.projects[0].name='Survey <&> "field"';mock.tracking.projects[0].frames={unknown:3531};mock.tracking.projects[0].unknown_frames=true;
  if(name==='small-inactive'||name==='activate-confirm')mock.tracking.active_project_id='p2';
  if(name==='frame-known'){mock.tracking.projects[0].frames={ETRS89:1};mock.tracking.projects[0].unknown_frames=false;}
  mock.tracking.projects.push({id:'p3',name:'Large project',line_count:1,point_count:600,updated_at:846720000});
  if(name==='frame-assigned')c.preview.assignment={reference_frame:'Existing statement',reference_frame_epoch:'2020.0',count:3397};
  if(name==='map-loading'){const visual=require('./visual');c.heldRequests=[visual.createHeldRequest(c.owner,{method:'GET',path:'/api/tracking/map?limit=500&project_id=p1',count:1})];}
  const original=mock.fixture;mock.fixture=async route=>{const url=new URL(route.request().url()),request=route.request(),json=body=>route.fulfill({contentType:'application/json',body:JSON.stringify(body)});
   if(url.pathname==='/api/tracking/map'&&name==='map-loading')return c.heldRequests[0].capture(route);
   if(url.pathname==='/api/tracking/map'&&name==='map-failed')return route.fulfill({status:503,contentType:'application/json',body:'{"message":"Synthetic map unavailable"}'});
   if(url.pathname==='/api/field-setup'){if(name==='frame-unavailable')return route.fulfill({status:503,body:'Unavailable'});return json({values:name==='frame-empty'?{}:{reference_frame:'Synthetic ETRS89',reference_frame_epoch:'2010.0'}});}
   if(url.pathname==='/api/tracking'&&request.method()==='POST'){const body=request.postDataJSON();c.posts.push(body);if(body.action==='frame_assignment_preview')return json(c.preview);}
   return original(route);
  };return contract.bindOwner(c);
 },prepare:async(page,variant,c)=>{
  if(['tools','layers-off','fullscreen'].includes(name)){await page.locator('.map-menu > summary').click();if(name==='layers-off')for(const button of await page.locator('.map-layers button').all())await button.click();if(name==='fullscreen'){await page.locator('.map-menu > button').click();await page.waitForFunction(()=>!!document.fullscreenElement);}}
  if(name==='line-detail'){await page.locator('[data-project-tab="lines"]').click();await page.locator('.line-row').first().click();await page.waitForSelector(LINE_FACTS);}
  if(name==='point-detail'){await page.locator('[data-project-tab="points"]').click();await page.locator('.point-row').first().click();await page.waitForSelector('.point-card');}
  if(name==='activate-confirm'){await page.locator('#shell-action-bar .btn.primary').click();await page.waitForSelector('.project-stakeout-confirm[open]');}
  if(frame){await page.locator('[data-action="assign-frame"]').click();await page.waitForSelector('.frame-assignment-sheet[open]');}
 },assertState:async(page,variant,c)=>{
  await contract.prove(page,state,c);assert.equal(await page.locator('#view-title').textContent(),id==='p2'?'Archive':id==='p3'?'Large project':'Survey <&> "field"');
  assert.equal(c.mock.tracking.active_project_id,name==='small-inactive'||name==='activate-confirm'?'p2':'p1');
  if(name==='empty')assert.equal(await page.locator('.line-row,.point-row').count(),0);
  if(name==='small-active')await contract.visible(page,['.project-activation a[href="/#measure"]','.line-row']);
  if(name==='small-inactive')await contract.visible(page,['#shell-action-bar .btn.primary']);
  if(name==='large-simplified'){assert.equal(c.mock.tracking.projects.find(p=>p.id==='p3').point_count,600);assert.match(await page.locator('.project-workspace').innerText(),/500/);}
  if(name==='frame-known')assert.equal(await page.locator('[data-action="assign-frame"]').count(),0);
  if(name==='tools')await contract.visible(page,['.map-layers']);
  if(name==='layers-off')assert.equal(await page.locator('.map-menu-state').textContent(),'0/3');
  if(name==='fullscreen')assert(await page.evaluate(()=>!!document.fullscreenElement));
  if(name==='line-detail')await contract.visible(page,[LINE_FACTS,'.line-row.selected']);
  if(name==='point-detail'){await contract.visible(page,['.point-card']);assert.match(await page.locator('.point-card').innerText(),/98[.,]200 m/);}
  if(name==='activate-confirm'){await contract.visible(page,['.project-stakeout-confirm[open]']);assert.equal(c.posts.length,0);}
  if(frame){assert.deepEqual(await page.locator('[data-frame-count] b').allTextContents(),variant.language==='de'?['3.397','134','2']:['3,397','134','2']);assert.equal(await page.locator('[name="reference_frame"]').inputValue(),name==='frame-assigned'?'Existing statement':name==='frame-prefilled'?'Synthetic ETRS89':'');assert.equal(c.posts.filter(p=>p.action==='frame_assignment_preview').length,1);assert.equal(c.posts.filter(p=>p.action==='assign_reference_frame').length,0);}
  if(name==='map-loading'){await contract.visible(page,['[data-loading-cancel]']);assert.equal(await page.locator('.project-tabs').count(),0);}
  if(name==='map-failed'){assert.equal(await page.locator('.project-tabs').count(),0);assert.match(await page.locator('[data-project-fallback]').innerText(),/Synthetic map unavailable/);}
 },cleanup:async(page,variant,c)=>{if(name==='fullscreen'&&!page.isClosed())await page.evaluate(()=>document.fullscreenElement&&document.exitFullscreen());await contract.retire(page);}};
 if(name==='map-loading')state.ready=async(page,variant,c)=>{await c.heldRequests[0].arrived;await page.waitForSelector('[data-loading-cancel]:visible');};
 return state;
});}
module.exports={states};
