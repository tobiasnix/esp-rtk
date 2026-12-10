// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),common=require('./visual-measure-common');
function states(seeds){return seeds.map(seed=>({...seed,
 fixture(mock,variant){
  const control=seed.fixture(mock,variant)||{mock,name:seed.name},original=mock.fixture,cssPath='/__visual-measure-gallery.css';
  const template=fs.readFileSync('tests/acceptance/fixtures/kit-gallery.html','utf8'),styles=[...template.matchAll(/<style>([\s\S]*?)<\/style>/g)];
  assert.equal(styles.length,1,'exact existing gallery fixture stylesheet');
  mock.fixture=route=>{
   const url=new URL(route.request().url());if(url.pathname===cssPath){assert.equal(url.search,'');return route.fulfill({contentType:'text/css',body:styles[0][1]});}
   if(url.pathname!=='/')return original(route);
   return original(new Proxy(route,{get(target,key){if(key==='fulfill')return options=>{const html=String(options.body);assert.equal(html.split(styles[0][0]).length,2,'move only the gallery fixture style to same-origin CSS');return target.fulfill({...options,body:html.replace(styles[0][0],'<link rel="stylesheet" href="'+cssPath+'">')});};const value=Reflect.get(target,key);return typeof value==='function'?value.bind(target):value;}}));
  };return control;
 },
 coverage:common.coverage(52,['gallery'],'20-kit main/lifecycleChecks; native gallery component contracts'),
 assertState:async(page,variant)=>{
  await common.visible(page,'#kit-gallery');
  const proof=await page.evaluate(()=>({groups:[...document.querySelectorAll('[data-demo]')].map(n=>n.dataset.demo),marks:[...document.querySelectorAll('[data-demo=marks] .kit-mark')].map(n=>n.dataset.state),dialogs:[...document.querySelectorAll('dialog[open]')].map(n=>({text:n.innerText,fields:n.querySelectorAll('input').length,disabled:[...n.querySelectorAll('button[type=submit]')].map(b=>b.disabled),consequences:n.querySelectorAll('li').length}))}));
  assert.deepEqual(proof.groups,['marks','badges','metric','hero','list','segmented','switch','fields','callout','buttons','actions','capture','steps','progress','samples','tabs','disclosure','jump','gate','drop','sheets'],'all native gallery families');
  for(const mark of ['ok','fail','warn','off','stale','na','busy'])assert.equal(proof.marks.filter(s=>s===mark).length,3,'three sizes for '+mark);
  assert.equal(proof.dialogs.length,seed.name==='kit.catalogue'?0:1,'native modal count');
  if(seed.name==='kit.sheet')assert.equal(proof.dialogs[0].fields,1,'native editable sheet');
  if(seed.name==='kit.confirm'){assert.equal(proof.dialogs[0].fields,0);const key='Delete',expected=variant.language==='de'?JSON.parse(fs.readFileSync('tests/fixtures/m3_kit_gallery.json','utf8'))[key]:key;assert.equal(typeof expected,'string');assert(proof.dialogs[0].text.includes(expected));}
  if(seed.name==='kit.sheet-blocked'){assert.deepEqual(proof.dialogs[0].disabled,[true]);const key='Waiting for receiver data',expected=variant.language==='de'?JSON.parse(fs.readFileSync('tests/fixtures/m3_kit_gallery.json','utf8'))[key]:key;assert.equal(typeof expected,'string');assert(proof.dialogs[0].text.includes(expected));}
  return proof;
 },
 cleanup:async page=>page.evaluate(()=>{window.__gallery?.owner.abort();window.__gallery?.completeBusy?.();})
}));}
module.exports={states};
