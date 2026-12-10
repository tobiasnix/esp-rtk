// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),visual=require('./visual'),policy=require('./visual-provisional');
async function selfChecks(browser){
  const page=await browser.newPage();const owner={},hold=visual.createHeldRequest(owner,{method:'GET',path:'/held?generation=1',count:1}),control={owner,heldRequests:[hold]};
  try{
    await visual.installDeterminism(page);
    await page.route('http://held.test/**',route=>{
      const url=new URL(route.request().url());
      if(url.pathname===policy.CSS_PATH)return route.fulfill({contentType:'text/css',body:policy.CSS});
      if(url.pathname==='/held')return hold.capture(route);
      return route.fulfill({contentType:'text/html',body:'<main id="app-main" aria-busy="true">Loading</main><script>window.generation=1;window.commands=1;fetch("/held?generation=1").then(r=>r.text()).then(text=>{if(window.generation===1)document.querySelector("main").textContent=text;}).catch(()=>{});</script>'});
    });
    await page.goto('http://held.test/');const request=await hold.arrived;
    assert.throws(()=>policy.assertBoundary(new Set([request]),{}),/unexpected/);
    assert.throws(()=>policy.assertBoundary(new Set(),control),/unexpected|missing/);
    assert.throws(()=>policy.assertBoundary(new Set([request,{}]),control),/unexpected/);
    assert.throws(()=>policy.expectedRequests({...control,owner:{}}),/wrong fixture owner/);
    const missing=visual.createHeldRequest(owner,{method:'POST',path:'/missing',count:1});
    assert.throws(()=>policy.expectedRequests({owner,heldRequests:[missing]}),/missing/);
    assert.throws(()=>policy.expectedRequests({owner,heldRequests:[hold,hold]}),/duplicate/);
    await visual.freezeCapture(page,control);visual.assertCaptureBoundary(page,control);
    const before=await page.screenshot();await new Promise(resolve=>setTimeout(resolve,60));
    assert(before.equals(await page.screenshot()),'held producer cannot repaint capture');
    assert.equal(await page.locator('main').textContent(),'Loading');
    // Retire the old owner before completing its response. This is the compact
    // mechanism boundary; native controller retirement also remains in suites.
    hold.retire();await page.evaluate(()=>{generation++;document.querySelector('main').textContent='Successor';});
    assert.throws(()=>policy.expectedRequests(control),/retired/);
    await hold.release({body:'Retired response'});await visual.freezeCapture(page);
    assert.equal(await page.locator('main').textContent(),'Successor');assert.equal(await page.evaluate(()=>commands),1);
    await visual.cleanupCapture(page,control); // disposal after release is idempotent
    // A rejected state assertion must still abort a real held request while
    // the browser clock is paused, before closing the page.
    const failedHold=visual.createHeldRequest(owner,{method:'GET',path:'/failed',count:1});
    const failedControl={owner,heldRequests:[failedHold]};
    await page.route('http://held.test/failed',route=>failedHold.capture(route));
    await page.evaluate(()=>{fetch('/failed').catch(()=>{});});await failedHold.arrived;
    await visual.freezeCapture(page,failedControl);
    let cleaned=false;
    await assert.rejects(async()=>{try{throw new Error('intentional proof failure');}finally{await visual.cleanupCapture(page,failedControl,async()=>{cleaned=true;});}},/intentional proof failure/);
    visual.assertCaptureBoundary(page,{});await failedHold.abort(); // repeated disposal is harmless
    assert.throws(()=>policy.expectedRequests(failedControl),/retired/);
    const duplicate=visual.createHeldRequest(owner,{method:'GET',path:'/duplicate',count:1});
    const fake={request:()=>({method:()=> 'GET',url:()=> 'http://held.test/duplicate'}),abort:async()=>{}};
    const pendingDuplicate=duplicate.capture(fake);
    assert.throws(()=>duplicate.capture(fake),/duplicate/);await duplicate.abort();await pendingDuplicate;
    assert(cleaned);await assert.rejects(policy.hostDeadline(()=>new Promise(()=>{}),20),/host deadline/);
  }finally{await page.close();}
  console.log('visual-held-mechanism=ok');
}
module.exports={selfChecks};
