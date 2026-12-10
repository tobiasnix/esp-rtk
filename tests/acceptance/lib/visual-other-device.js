// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),contract=require('./visual-other-contract');
const names=['wifi-primary','wifi-unseen-unknown','ntrip-streaming','ntrip-error','ntrip-off','fallback-unconfigured','fallback-configured','fallback-active','portal-zero','portal-failures','overview-no-errors','overview-stale','access-manual-copy','access-rotate-confirm'];
async function assertDevicePresentation(page,variant,c,name){
 const snapshot=await page.evaluate(()=>deviceVisual.snapshot());
 const stale=name==='overview-stale',overview=name.startsWith('overview-');
 assert.equal(snapshot.freshness.link,stale?'lost':'live','named live freshness');
 assert.equal(snapshot.freshness.never,false,'a real live packet was received');
 assert(Number.isFinite(snapshot.freshness.age)&&snapshot.freshness.age>=0);
 assert.equal(c.blockedLive,stale,'fresh input policy belongs to the named case');
 if(stale)assert(snapshot.freshness.age>=60000,'stale fixture is sixty seconds old');
 const expectedState=name==='ntrip-off'?'disabled':name==='ntrip-error'?'error':'streaming';
 assert.equal(c.mock.status.stats.ntrip_state,expectedState,'named status producer');
 assert.equal(c.mock.status.stats.ntrip_endpoint,name==='fallback-active'?'fallback':'primary','named active endpoint');
 assert.equal(snapshot.live.network.ntrip_state,expectedState,'actual live network producer');
 assert.equal(snapshot.live.network.ntrip_trial,null,'ordinary connection state has no trial');
 const words=await page.evaluate(()=>Object.fromEntries(['last','gnss_value','storage_value','receiving','at_load','standby','epoch_age','streaming','disabled','active','not_configured'].map(key=>[key,RtkI18n.t('device.'+key)])));
 const fill=(template,values)=>template.replace(/\{([^}]+)\}/g,(_,key)=>String(values[key]));
 const last=value=>fill(words.last,{value});
 if(overview){
  assert.equal(c.mock.status.log_counts.error,0);assert.equal(c.mock.status.log_counts.total,0);
  assert.deepEqual({qual:snapshot.live.current_fix.qual,text:snapshot.live.current_fix.fix_status_text,sats:snapshot.live.current_fix.sats},{qual:1,text:'GPS_FIX',sats:12});
  assert.equal(snapshot.live.gnss_accuracy.state,'receiving');
  assert.deepEqual({free:snapshot.live.board.fs_free_bytes,total:snapshot.live.board.fs_total_bytes,percent:snapshot.live.capacity.percent},{free:600000,total:1000000,percent:1});
  // #118: GNSS and storage are rows of words in the status section; a lost link marks them as last seen.
  const values=[fill(words.gnss_value,{fix:'GPS FIX',sats:12,state:words.receiving}),fill(words.storage_value,{free:variant.language==='de'?'0,6':'0.6',total:variant.language==='de'?'1,0':'1.0',percent:1})];
  const actual=await page.locator('[data-section="status"] .data-row > b').allTextContents();
  assert.deepEqual([actual[1],actual[3]],values.map(value=>stale?last(value):value),'fresh/stale receiver and storage presentation');
  assert.equal(await page.locator('.device-overview .kit-badge.critical').count(),0);return;
 }
 assert.equal(c.config.ntrip_host,'caster.invalid');assert.equal(c.config.ntrip_mount,'SYNTH');assert.equal(c.config.ntrip_port,2101);
 assert.equal(c.config.ntrip_fallback_host,name==='fallback-unconfigured'?'':'alternate.invalid');assert.equal(c.config.ntrip_fallback_mount,'ALT');assert.equal(c.config.ntrip_fallback_port,2101);
 assert.equal(snapshot.live.rtcm.epoch_age_sec,1.1);
 // #118: the state is a word beside the row; the fallback caster in use is a fact of the first read (marked at page load).
 const ntrip=page.locator('main a[href="/#device/connections/edit/ntrip"]'),alternative=page.locator('main a[href="/#device/connections/edit/fallback"]'),loaded=value=>fill(words.at_load,{value});
 const stateLabel=expectedState==='error'?'error':words[expectedState];
 assert.equal(await ntrip.locator('.kit-row-status > span:last-child').innerText(),stateLabel,'actual network state');
 assert.equal(await ntrip.locator('.kit-row-body > small').innerText(),'SYNTH @ caster.invalid:2101 · '+words.epoch_age+': 1.1 s','configured endpoint and epoch age');
 const active=name==='fallback-active',configured=name!=='fallback-unconfigured';
 assert.equal(await alternative.locator('.kit-row-status > span:last-child').innerText(),!configured?words.not_configured:loaded(active?words.active:words.standby),'actual alternate endpoint activation label');
 assert.equal(await alternative.locator('.kit-row-status').getAttribute('data-state'),active?'ok':'off','alternate endpoint state mark');
 for(const row of [ntrip,alternative])assert.equal(await row.getAttribute('aria-disabled'),'false','connection navigation remains available');
}
function states(){return names.map(name=>{const access=name.startsWith('portal-')||name.startsWith('access-'),overview=name.startsWith('overview-');const state={name:'device.'+name,route:access?'device/access':overview?'device':'device/connections',ready:access||overview?'.device-page[data-ready="true"]':'main a[href="/#device/connections/edit/ntrip"]',landmarks:[access?'[data-group=access]':overview?'.device-overview':'main a[href="/#device/connections/edit/ntrip"]','.app-header'],fixture:mock=>{
 const c=contract.control(mock,{config:{wifi_ssid:'Field',wifi_pass_set:true,wifi_networks:[{ssid:'Fallback',password_set:true}],ntrip_host:'caster.invalid',ntrip_port:2101,ntrip_mount:'SYNTH',ntrip_user:'synthetic',ntrip_pass_set:true,ntrip_fallback_host:name==='fallback-unconfigured'?'':'alternate.invalid',ntrip_fallback_port:2101,ntrip_fallback_mount:'ALT',staging:{keys:[],revision:'c0ffee01-0',restart_required:false}},portal:{auth_failures:name==='portal-zero'?0:7,blocked:name==='portal-zero'?0:1,since:'boot'},blockedLive:false});
 mock.status.log_counts={total:0,error:0,warn:0,info:0,debug:0};mock.status.wifi={role:name==='wifi-primary'?'primary':'fallback',profile:'network-2',unseen:name==='wifi-unseen-unknown'?['network-3']:[],scan_age_sec:null};mock.status.stats.ntrip_state=name==='ntrip-off'?'disabled':name==='ntrip-error'?'error':'streaming';mock.status.stats.ntrip_endpoint=name==='fallback-active'?'fallback':'primary';mock.live.network={ntrip_state:mock.status.stats.ntrip_state,ntrip_trial:null,ntrip_attempt:name==='ntrip-error'?3:null,last_ntrip_error_code:name==='ntrip-error'?'authentication_failed':null,ntrip_error_age_sec:name==='ntrip-error'?12:null};
 const original=mock.fixture;mock.fixture=route=>{const url=new URL(route.request().url());if(url.pathname==='/app.js'){const source=fs.readFileSync('app.js','utf8');return route.fulfill({contentType:'application/javascript',body:contract.unique(source,'addEventListener("hashchange",()=>renderRoute());','globalThis.deviceVisual={snapshot:()=>({live:store.state.live,freshness:liveView(livePollIntervalMs(currentRoute().path))}),stale:()=>{liveAt=performance.now()-60000;tickFreshness();}};addEventListener("hashchange",()=>renderRoute());')});}if(url.pathname==='/api/config'&&route.request().method()==='GET')return route.fulfill({contentType:'application/json',body:JSON.stringify(c.config)});if(url.pathname==='/api/access')return route.fulfill({contentType:'application/json',body:JSON.stringify({hostname:'synthetic.local',nmea_tcp:{canonical_port:10110,authentication_required:true},ble_nus:{name:'Synthetic'},portal:c.portal})});if(url.pathname==='/api/ui/live'&&c.blockedLive)return route.fulfill({status:503,body:'Unavailable'});return original(route);};return contract.bindOwner(c);
 },prepare:async(page,variant,c)=>{if(!access)await page.waitForFunction(()=>deviceVisual.snapshot().freshness.link==='live');
 // #118 E2: the stream key and the transport details are in the folded data streams of the access section.
 if(access){await page.locator('[data-section="access"] details.kit-disclosure > summary').click();await page.waitForSelector('.stream-details .stream-key');}if(name==='overview-stale'){await page.waitForFunction(()=>document.querySelector('.device-overview')&&document.querySelector('#live-state').dataset.link==='live');c.blockedLive=true;await page.evaluate(()=>deviceVisual.stale());}if(name==='access-manual-copy'){await page.getByRole('button',{name:await page.evaluate(()=>RtkI18n.t('device.reveal'))}).click();await page.waitForFunction(()=>document.querySelector('.stream-key').textContent!=='••••••••');}if(name==='access-rotate-confirm'){await page.locator('.stream-details button.danger').click();await page.waitForSelector('dialog[open]');}},assertState:async(page,variant,c)=>{
 await contract.prove(page,state,c);const text=await page.locator('main').innerText();if(access){assert.equal(c.portal.auth_failures,name==='portal-zero'?0:7);assert(text.includes(String(c.portal.auth_failures)));if(name==='access-manual-copy'){assert.equal(await page.locator('.stream-key').textContent(),'TOKEN');assert(await page.locator('.stream-details [role=status]').innerText());}else assert.equal(await page.locator('.stream-key').textContent(),'••••••••');if(name==='access-rotate-confirm'){await contract.visible(page,['dialog[open]']);assert.equal(c.mock.requestLog.filter(r=>r.path==='/api/stream-token/rotate').length,0);}}
 else{await assertDevicePresentation(page,variant,c,name);
 if(!overview){const row=page.locator('main a[href="/#device/connections/edit/ntrip"]');assert.equal(await row.locator('.kit-row-status').getAttribute('data-state'),name==='ntrip-off'?'off':name==='ntrip-error'?'warn':'ok');if(name==='ntrip-error')assert.match(await page.locator('.device-trial').innerText(),/3/);if(name==='wifi-unseen-unknown')assert.match(text,variant.language==='de'?/Unbekannt|unbekannt/:/unknown|Unknown/);if(name==='wifi-primary')assert.match(text,variant.language==='de'?/Hauptnetz/:/Primary|primary/);}
 }}};return state;});}
module.exports={states};
