// SPDX-License-Identifier: AGPL-3.0-only
// Exact zero-pixel counterexamples retained from the independent d306 review.
const assert=require('assert'),fs=require('fs'),path=require('path');
const cueFont='@font-face{font-family:CueProof;src:url(data:font/ttf;base64,AAEAAAALAIAAAwAwR1NVQrEFtAkAAAC8AAAAUE9TLzJY71Q6AAABDAAAAE5jbWFwAML7wgAAAVwAAABMZ2x5Zg2bCz0AAAGoAAAAXGhlYWRjBkOhAAACBAAAADZoaGVhBwoD7QAAAjwAAAAkaG10eAqMAAAAAAJgAAAAEGxvY2EALgASAAACcAAAAAptYXhwAAcACgAAAnwAAAAgbmFtZQtsIAAAAAKcAAAAtHBvc3QAAwAAAAADUAAAACAAAQAAAAoAHgAsAAFERkxUAAgABAAAAAD//wABAAAAAWxpZ2EACAAAAAEAAAABAAQABAAAAAEACAABABIAAQAIAAEABAADAAIAAgABAAEAAgAAAlgBkAAFAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAABURVNUAEAAIPsAAyD/OAAAAyAAyAAAAAAAAQADAAEAAAAMAAQAQAAAAAwACAACAAQAIABBAEIAZvsA//8AAAAgAEEAQgBm+wD////h/8H/wP+cBQMAAQAAAAAAAAAAAAAAAAABAAAAAAGQArwAAwAAAQEBAQAAAZAAAP5wAAAAAAK8AAAAAAACAAAAAAPoArwAAwAHAAABAQEBAQEBAQAAAZAAAP5wAlgBkAAA/nAAAAAAArwAAP1EAAACvAAAAAEAAAABAAAtHVEPXw889QALA+gAAAAAAAAAAAAAAAAAAAAAAAAAAAPoArwAAAAIAAIAAAAAAAAAAQAAAyD/OAAABLAAAAAAA+gAAQAAAAAAAAAAAAAAAAAAAAQCWAAAASwAAAJYAAAEsAAAAAAAAAAAABIALgAAAAEAAAAEAAgAAgAAAAAAAgAAAAAAAAAAAAAAAAAAAAAAAAAFAEIAAwABBAkAAQAQAAAAAwABBAkAAgAOABAAAwABBAkAAwAkAB4AAwABBAkABAAQAEIAAwABBAkABgAgAFIAQwB1AGUAUAByAG8AbwBmAFIAZQBnAHUAbABhAHIAQwB1AGUAUAByAG8AbwBmACAAUgBlAGcAdQBsAGEAcgAgADEAQwB1AGUAUAByAG8AbwBmAEMAdQBlAFAAcgBvAG8AZgAtAFIAZQBnAHUAbABhAHIAAwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==)}';
async function selfChecks(browser,artifacts){
  const visual=require('./visual'),cues=require('./visual-state-cues'),page=await browser.newPage({viewport:{width:390,height:900}}),rows=[],failures=[];
  const base='<style>body{margin:20px;background:white;color:black}#mark{position:relative;width:100px;height:60px;background:white;color:black;border:0;padding:0}svg{width:24px;height:24px;fill:none;stroke:black;stroke-width:2}</style>';
  const fullview='<button id="mark" data-state="ready" aria-label="Full view">Action<svg viewBox="0 0 24 24"><path d="M8 3H3v5M16 3h5v5M21 16v5h-5M8 21H3v-5"/></svg></button>';
  const pixelDiff=async(a,b)=>{const diff=await visual.comparePng(page,a,b);delete diff.diff;return diff;};
  const check=(ok,message)=>{if(!ok)failures.push(message);};
  try{
    for(const [name,mutate] of [
      ['foreground-matches-background',()=>document.querySelector('svg').style.stroke='white'],
      ['ancestor-filter',()=>document.querySelector('button').style.filter='opacity(0)'],
      ['pseudo-cover',()=>{const style=document.createElement('style');style.textContent='#mark::after{content:"";position:absolute;inset:0;background:white}';document.head.append(style);}],
      ['background-cover-inside-svg',()=>{const n=document.createElementNS('http://www.w3.org/2000/svg','rect');for(const [k,v]of Object.entries({width:24,height:24,fill:'white',stroke:'none'}))n.setAttribute(k,v);document.querySelector('svg').append(n);}],
      ['css-circle-radius-zero',()=>document.querySelector('svg').innerHTML='<circle cx="12" cy="12" r="8" style="r:0px" fill="black"/>'],
      ['rect-css-zero-geometry',()=>document.querySelector('svg').innerHTML='<rect x="4" y="4" width="16" height="16" style="width:0px;height:0px" fill="black"/>'],
      ['path-individual-translate',()=>document.querySelector('path').style.translate='100px 0'],
      ['svg-clip-rect',()=>document.querySelector('svg').style.cssText='position:absolute;clip:rect(0px,0px,0px,0px)'],
    ]){
      await page.setContent(base+fullview.replace('Action',''));await page.evaluate(mutate);
      const actual=await page.locator('#mark').screenshot(),evidence=await cues.extract(page);
      await page.locator('svg').evaluate(el=>el.style.visibility='hidden');const hidden=await page.locator('#mark').screenshot(),diff=await pixelDiff(actual,hidden);
      check(diff.pixels===0,name+': reviewer zero-pixel premise');check(evidence.findings.some(row=>row[1].includes('state')),name+': invisible geometry must fail');rows.push({name,diff,findings:evidence.findings});
    }
    for(const [name,mutate] of [
      ['metadata-does-not-change-shape',()=>document.querySelector('svg').append(document.createElementNS('http://www.w3.org/2000/svg','metadata'))],
      ['identity-filter-is-not-a-difference',()=>document.querySelector('svg').style.filter='brightness(1)'],
      ['invisible-shape-pair',()=>document.querySelector('path').setAttribute('d','M6 6L18 18M18 6L6 18')],
      ['only-occluded-geometry-changes',()=>document.querySelector('path').setAttribute('d','M8 3H3v5M21 3L16 8M21 16L16 21M8 21H3v-5')],
    ]){
      await page.setContent(base+fullview);if(name==='invisible-shape-pair')await page.locator('svg').evaluate(el=>el.style.stroke='white');
      if(name==='only-occluded-geometry-changes')await page.addStyleTag({content:'#mark svg{position:absolute;left:8px;top:8px}#mark::after{content:"";position:absolute;left:20px;right:0;top:0;bottom:0;background:white}'});
      const before=await cues.extract(page),png=await page.locator('#mark').screenshot();await page.evaluate(mutate);await page.locator('#mark').evaluate(el=>el.dataset.state='other');
      const after=await cues.extract(page),diff=await pixelDiff(png,await page.locator('#mark').screenshot());let rejected=false;try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}
      check(diff.pixels===0,name+': reviewer zero-pixel premise');check(rejected,name+': no invented difference');rows.push({name,diff,rejected});
    }
    const hatch='repeating-linear-gradient(135deg,rgb(200,200,200) 0 6px,rgb(240,240,240) 6px 12px)';
    for(const [name,beforeCss,afterCss,pseudo] of [
      ['hatch-zero-size','background:white','background:white;background-image:'+hatch+';background-size:0 0'],
      ['hatch-background-position-outside','background:white','background:white;background-image:'+hatch+';background-size:100px 60px;background-position:200px 0;background-repeat:no-repeat'],
      ['hatch-solid-color-only','background:rgb(200,200,200)','background:repeating-linear-gradient(90deg,rgb(200,200,200) 0 6000px,rgb(240,240,240) 6000px 12000px)'],
      ['hatch-equivalent-angle','background-image:'+hatch,'background-image:'+hatch.replace('135deg','495deg')],
      ['hatch-filter-removes-color','background:white;filter:brightness(0)','background:white;filter:brightness(0);background-image:'+hatch],
      ['hatch-pseudo-covered','background:white','background:white;background-image:'+hatch,true],
    ]){
      await page.setContent(base+'<button id="mark" data-state="ready">Action</button>');if(pseudo)await page.addStyleTag({content:'#mark::after{content:"";position:absolute;inset:0;background:white}'});
      await page.locator('#mark').evaluate((el,css)=>el.style.cssText=css,beforeCss);const before=await cues.extract(page),png=await page.locator('#mark').screenshot();
      await page.locator('#mark').evaluate((el,css)=>{el.style.cssText=css;el.dataset.state='other';},afterCss);const after=await cues.extract(page),diff=await pixelDiff(png,await page.locator('#mark').screenshot());let rejected=false;try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}
      check(diff.pixels===0,name+': reviewer zero-pixel premise');check(rejected,name+': declaration is not painted form');rows.push({name,diff,rejected});
    }
    for(const name of ['same-geometry-invisible-to-visible-color','same-text-visible-to-invisible-color']){
      await page.setContent(base+fullview);if(name.startsWith('same-geometry'))await page.locator('svg').evaluate(el=>el.style.stroke='white');
      const before=await cues.extract(page);await page.locator('#mark').evaluate((el,name)=>{el.dataset.state='other';if(name.startsWith('same-geometry'))el.querySelector('svg').style.stroke='black';else el.style.color='white';},name);const after=await cues.extract(page);let rejected=false;try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}check(rejected,name+': color cannot create canonical form or text');rows.push({name,rejected});
    }
    for(const [name,css] of [['reason-clipped','clip-path:inset(100%)'],['reason-zero-height','height:0;overflow:hidden'],['reason-filter','filter:opacity(0)'],['reason-opacity-near-zero','opacity:.00001'],['reason-white-on-white','color:white']]){
      await page.setContent(base+'<button id="control" disabled aria-describedby="why">Capture</button><p id="why" style="'+css+'">Waiting for fix</p>');const evidence=await cues.extract(page),png=await page.screenshot();
      await page.locator('#why').evaluate(el=>el.style.visibility='hidden');const diff=await pixelDiff(png,await page.screenshot());check(diff.pixels===0,name+': reviewer zero-pixel premise');check(evidence.findings.some(row=>row[0]==='control'&&row[1].includes('reason')),name+': invisible reason must fail');rows.push({name,diff,findings:evidence.findings});
    }
    // R2-A: exact restored pixels do not validate the hidden intermediate frame.
    for(const kind of ['svg','text']){
      await page.setContent(base+(kind==='svg'?fullview.replace('Action',''):'<div id="mark" data-state="ready">Invisible state</div>')+'<style>'+(kind==='svg'?'svg{stroke:white}#mark:has(svg[style]){background:black}':'#mark{color:white}#mark[style]{background:black}')+'</style>');
      const evidence=await cues.extract(page),png=await page.locator('#mark').screenshot();
      await page.locator(kind==='svg'?'path':'#mark').evaluate(el=>{if(el.localName==='path')el.remove();else el.textContent='';});
      const diff=await pixelDiff(png,await page.locator('#mark').screenshot());
      check(diff.pixels===0,'isolation-style-'+kind+': invisible source premise');check(evidence.findings.some(r=>r[1].includes('state')),'isolation-style-'+kind+': induced background is not source ink');
      rows.push({name:'isolation-style-selector-'+kind,diff,findings:evidence.findings,intermediate:evidence.paintProof.intermediate,isolation:evidence.paintProof.isolation});
    }
    // R4-A: formatting pseudos participate in the intermediate paint surface.
    for(const [pseudo,text] of [['first-letter','X'],['first-line','Invisible state']]){
      await page.setContent(base+'<style>#mark{display:block;width:200px;color:white;font:16px monospace}#mark[style]::'+pseudo+'{background:black}</style><div id="mark" data-state="ready">'+text+'</div>');
      const evidence=await cues.extract(page),png=await page.locator('#mark').screenshot();
      await page.locator('#mark').evaluate(el=>el.textContent='');const diff=await pixelDiff(png,await page.locator('#mark').screenshot());
      check(diff.pixels===0,pseudo+': invisible source premise');check(evidence.findings.some(r=>r[1].includes('state')),pseudo+': reactive background is not text ink');
      check(evidence.paintProof.restored,pseudo+': restoration retained');
      rows.push({name:'reactive-'+pseudo,diff,findings:evidence.findings,isolation:evidence.paintProof.isolation});
    }
    // R4-B: source inequality is not rendered inequality after casing or masking.
    for(const [name,css,a,b] of [
      ['uppercase','text-transform:uppercase','Ready','READY'],['lowercase','text-transform:lowercase','Ready','READY'],
      ['capitalize','text-transform:capitalize','ready','Ready'],['uppercase-expansion','text-transform:uppercase','\u00df','SS'],
      ['security','-webkit-text-security:disc','READY','ERROR'],
      ['first-letter-transform','#mark::first-letter{text-transform:uppercase}','ready','Ready'],
      ['first-line-transform','#mark::first-line{text-transform:uppercase}','Ready','READY'],
    ]){
      const pseudo=css.startsWith('#');await page.setContent(base+'<style>#mark{display:block;width:200px;font:16px monospace;'+(pseudo?'':css)+'}'+(pseudo?css:'')+'</style><div id="mark" data-state="ready">'+a+'</div>');
      const before=await cues.extract(page),png=await page.locator('#mark').screenshot();await page.locator('#mark').evaluate((el,b)=>{el.textContent=b;el.dataset.state='failed';},b);
      const after=await cues.extract(page),diff=await pixelDiff(png,await page.locator('#mark').screenshot());let rejected=false;try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}
      check(diff.pixels===0,'text-'+name+': identical rendered glyph premise');check(rejected,'text-'+name+': transformed source is not a distinction');
      check(JSON.parse(before.roles[0].cue).textUnknown&&JSON.parse(after.roles[0].cue).textUnknown,'text-'+name+': unsupported text marked unknown');
      rows.push({name:'text-'+name,diff,rejected,before:before.findings,after:after.findings});
    }
    // R5-A: source spellings, shaping and DOM partitions are not glyph proofs.
    // Self-authored 4-glyph TTF: cmap A/B/f -> glyph 2; GSUB liga ff ->
    // glyph 3, and cmap U+FB00 -> glyph 3. Rectangular monochrome outlines.
    const textBase=base+'<style>'+cueFont+'#mark{display:block;width:260px;height:60px;font:24px serif}</style>';
    for(const [name,css,beforeHtml,afterHtml,afterCss] of [
      ['unicode-canonical','','Café','Cafe\u0301'],
      ['all-small-caps','font-variant-caps:all-small-caps','Ready','READY'],
      ['all-petite-caps','font-variant-caps:all-petite-caps','Ready','READY'],
      ['ligature-presentation','font-family:CueProof;font-variant-ligatures:common-ligatures','ff','ﬀ'],
      ['font-glyph-alias','font-family:CueProof','A','B'],
      ['split-text-nodes','font-family:monospace','Ready','Re<span>ady</span>'],
      ['collapsed-whitespace','font-family:monospace','State: Ready','State:   Ready'],
      ['reordered-subject-refs','font-family:monospace;display:flex','<span style="order:1">Re</span><span style="order:2">ady</span>','<span style="order:2">ady</span><span style="order:1">Re</span>'],
      ['invisible-container-geometry','font-family:monospace','Ready','Re<span>ady</span>','padding-left:20px;margin-left:-20px;width:280px'],
    ]){
      await page.setContent(textBase+'<style>#mark{'+css+'}</style><div id="mark" data-state="ready">'+beforeHtml+'</div>');await page.evaluate(()=>document.fonts.ready);
      const before=await cues.extract(page),png=await page.screenshot();await page.locator('#mark').evaluate((el,{afterHtml,afterCss})=>{el.innerHTML=afterHtml;el.style.cssText+=';'+(afterCss||'');el.dataset.state='other';},{afterHtml,afterCss});
      const after=await cues.extract(page),diff=await pixelDiff(png,await page.screenshot());let rejected=false;try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}
      check(diff.pixels===0,name+': exact identical-paint premise');check(rejected,name+': source/ref inequality cannot create a glyph distinction');
      const a=JSON.parse(before.roles[0].cue),b=JSON.parse(after.roles[0].cue);rows.push({name,diff,rejected,before:a,after:b});
    }
    await page.setContent(textBase+'<div id="mark" data-state="ready">Café</div><div id="other" data-state="stable">Ready</div>');
    const ownedBefore=await cues.extract(page),ownedPng=await page.locator('#mark').screenshot();await page.evaluate(()=>{const mark=document.querySelector('#mark');mark.textContent='Cafe\u0301';mark.dataset.state='other';document.querySelector('#other').textContent='Error';});
    const ownedAfter=await cues.extract(page),ownedDiff=await pixelDiff(ownedPng,await page.locator('#mark').screenshot());let ownedRejected=false;try{visual.assertCueDifferences([ownedBefore,ownedAfter]);}catch{ownedRejected=true;}
    check(ownedDiff.pixels===0&&ownedRejected,'other-role-cannot-finance-glyphs: selected role must own its complete delta');rows.push({name:'other-role-cannot-finance-glyphs',diff:ownedDiff,rejected:ownedRejected});
    for(const [name,afterCss] of [['equivalent-glyph-foreground-color','color:rgb(80,80,80)'],['equivalent-glyph-background-color','background:rgb(200,200,200)'],['different-glyph-and-color','color:red']]){
      await page.setContent(textBase+'<div id="mark" data-state="ready">Café</div>');const before=await cues.extract(page);
      await page.locator('#mark').evaluate((el,{name,afterCss})=>{el.textContent=name==='different-glyph-and-color'?'Error':'Cafe\u0301';el.style.cssText=afterCss;el.dataset.state='other';},{name,afterCss});
      const after=await cues.extract(page);let rejected=false;try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}
      check(rejected,name+': changed paint cannot finance glyph geometry');rows.push({name,rejected});
    }
    await page.setContent(textBase+'<div id="mark" data-state="ready" style="background:linear-gradient(90deg,white,#ccc)">Ready</div>');
    const nonuniform=await cues.extract(page);check(JSON.parse(nonuniform.roles[0].cue).textUnknown,'nonuniform-text-surface: cross-state geometry unsupported');rows.push({name:'nonuniform-text-surface',cue:JSON.parse(nonuniform.roles[0].cue)});
    await page.setContent(textBase+'<style>#mark{color:white}#mark[style]::first-letter{-webkit-text-fill-color:black}</style><div id="mark" data-state="ready">X</div>');
    const reactiveFill=await cues.extract(page),reactivePng=await page.screenshot();await page.locator('#mark').evaluate(el=>el.textContent='');const reactiveDiff=await pixelDiff(reactivePng,await page.screenshot());
    check(reactiveDiff.pixels===0,'reactive-formatting-fill: invisible source premise');check(reactiveFill.findings.length>0,'reactive-formatting-fill: only intended transparent fill may be normalized');rows.push({name:'reactive-formatting-fill',diff:reactiveDiff,findings:reactiveFill.findings});
    await page.setContent(textBase+'<style>#mark{font-family:CueProof}body:has(#mark[style]) input::placeholder{color:transparent}</style><div id="mark" data-state="ready">A</div><input placeholder="Unrelated paint">');await page.evaluate(()=>document.fonts.ready);
    const pseudoBefore=await cues.extract(page),pseudoPng=await page.screenshot();await page.locator('#mark').evaluate(el=>{el.textContent='B';el.dataset.state='other';});const pseudoAfter=await cues.extract(page),pseudoDiff=await pixelDiff(pseudoPng,await page.screenshot());let pseudoRejected=false;try{visual.assertCueDifferences([pseudoBefore,pseudoAfter]);}catch{pseudoRejected=true;}
    check(pseudoDiff.pixels===0&&pseudoRejected&&JSON.parse(pseudoBefore.roles[0].cue).textUnknown,'unowned-native-pseudo: unsupported surface cannot finance role glyphs');rows.push({name:'unowned-native-pseudo',diff:pseudoDiff,rejected:pseudoRejected});
    await page.setContent(textBase+'<div id="mark" data-state="ready"><span id="inner" data-state="ready">Ready</span></div>');const shared=await cues.extract(page);
    check(shared.roles.length===2&&shared.roles.every(r=>JSON.parse(r.cue).textUnknown),'shared-role-text: overlapping ownership is unresolved');rows.push({name:'shared-role-text',roles:shared.roles});
    // R6-A: a whitespace-only node can contain glyph ink. This is the exact
    // independent-review font: its sole cmap change maps space to glyph 2.
    const spaceFont='<style>@font-face{font-family:SpaceInk;src:url(data:font/ttf;base64,AAEAAAALAIAAAwAwR1NVQrEFtAkAAAC8AAAAUE9TLzJY71Q6AAABDAAAAE5jbWFwAMP7wgAAAVwAAABMZ2x5Zg2bCz0AAAGoAAAAXGhlYWRjBkOhAAACBAAAADZoaGVhBwoD7QAAAjwAAAAkaG10eAqMAAAAAAJgAAAAEGxvY2EALgASAAACcAAAAAptYXhwAAcACgAAAnwAAAAgbmFtZQtsIAAAAAKcAAAAtHBvc3QAAwAAAAADUAAAACAAAQAAAAoAHgAsAAFERkxUAAgABAAAAAD//wABAAAAAWxpZ2EACAAAAAEAAAABAAQABAAAAAEACAABABIAAQAIAAEABAADAAIAAgABAAEAAgAAAlgBkAAFAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAEAAAAAAAAAAAAAAABURVNUAEAAIPsAAyD/OAAAAyAAyAAAAAAAAQADAAEAAAAMAAQAQAAAAAwACAACAAQAIABBAEIAZvsA//8AAAAgAEEAQgBm+wD////i/8H/wP+cBQMAAQAAAAAAAAAAAAAAAAABAAAAAAGQArwAAwAAAQEBAQAAAZAAAP5wAAAAAAK8AAAAAAACAAAAAAPoArwAAwAHAAABAQEBAQEBAQAAAZAAAP5wAlgBkAAA/nAAAAAAArwAAP1EAAACvAAAAAEAAAABAAAtG1EPXw889QALA+gAAAAAAAAAAAAAAAAAAAAAAAAAAAPoArwAAAAIAAIAAAAAAAAAAQAAAyD/OAAABLAAAAAAA+gAAQAAAAAAAAAAAAAAAAAAAAQCWAAAASwAAAJYAAAEsAAAAAAAAAAAABIALgAAAAEAAAAEAAgAAgAAAAAAAgAAAAAAAAAAAAAAAAAAAAAAAAAFAEIAAwABBAkAAQAQAAAAAwABBAkAAgAOABAAAwABBAkAAwAkAB4AAwABBAkABAAQAEIAAwABBAkABgAgAFIAQwB1AGUAUAByAG8AbwBmAFIAZQBnAHUAbABhAHIAQwB1AGUAUAByAG8AbwBmACAAUgBlAGcAdQBsAGEAcgAgADEAQwB1AGUAUAByAG8AbwBmAEMAdQBlAFAAcgBvAG8AZgAtAFIAZQBnAHUAbABhAHIAAwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==)}#mark{font:20px/40px SpaceInk;white-space:pre;font-variant-ligatures:none}</style>';
    for(const [name,beforeHtml,afterHtml,css] of [
      ['painted-whitespace-owner-split','A ','<span>B</span> ',''],
      ['painted-leading-whitespace',' A',' <span>B</span>',''],
      ['painted-whitespace-child','A<span> </span>','<span>B</span> ',''],
      ['decorated-whitespace-owner-split','A ','<span>B</span> ','text-decoration:underline'],
    ]){
      await page.setContent(base+spaceFont+'<div id="mark" data-state="a" style="'+css+'">'+beforeHtml+'</div>');await page.evaluate(()=>document.fonts.ready);
      const before=await cues.extract(page),png=await page.screenshot();await page.locator('#mark').evaluate((el,html)=>{el.innerHTML=html;el.dataset.state='b';},afterHtml);
      const after=await cues.extract(page),diff=await pixelDiff(png,await page.screenshot());let rejected=false;try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}
      check(diff.pixels===0,name+': whole-page identical-paint premise');check(rejected,name+': complete whitespace ownership required');
      const a=JSON.parse(before.roles[0].cue),b=JSON.parse(after.roles[0].cue);
      if(!css)check(a.textPaint&&b.textPaint&&a.textPaint.mask===b.textPaint.mask,name+': complete role glyph unions agree');
      rows.push({name,diff,rejected,before:a,after:b});
    }
    await page.setContent(base+'<style>#mark{font:20px/40px monospace;white-space:pre}</style><div id="mark" data-state="a"><span>Ready</span> </div>');
    const blankBefore=await cues.extract(page);await page.locator('#mark span').evaluate(el=>{el.textContent='Error';el.parentElement.dataset.state='b';});const blankAfter=await cues.extract(page);let blankAccepted=true;try{visual.assertCueDifferences([blankBefore,blankAfter]);}catch{blankAccepted=false;}
    check(blankAccepted&&!blankBefore.findings.length&&!blankAfter.findings.length,'ordinary-whitespace-presence: unpainted spaces do not demand glyph ink');rows.push({name:'ordinary-whitespace-presence',accepted:blankAccepted});
    // R6-B: repeated namespace labels must fail before any paint-map insertion.
    for(const attribute of ['data-slot','data-visual-id']){
      await page.setContent(base+'<div id="first" style="font:24px serif"><div '+attribute+'="same" data-state="a">Café</div></div><div '+attribute+'="same" data-state="a" style="font:24px serif">Ready</div>');
      const original=await page.content(),node=await page.$('#first');let before,after,beforeError='',afterError='';try{before=await cues.extract(page);}catch(e){beforeError=e.message;}
      const unchanged=await page.content()===original&&await node.evaluate(n=>n===document.querySelector('#first')),png=await page.locator('#first').screenshot();
      await page.evaluate(attribute=>{const [first,second]=document.querySelectorAll('['+attribute+']');first.textContent='Cafe\u0301';second.textContent='Error';first.dataset.state=second.dataset.state='b';},attribute);
      try{after=await cues.extract(page);}catch(e){afterError=e.message;}const diff=await pixelDiff(png,await page.locator('#first').screenshot());let rejected=!!beforeError||!!afterError;if(!rejected)try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}
      check(diff.pixels===0,'duplicate-'+attribute+': unchanged first-role premise');check(/ambiguous state cue role identifier/.test(beforeError)&&/ambiguous state cue role identifier/.test(afterError)&&rejected,'duplicate-'+attribute+': namespace ambiguity must reject before proof');check(unchanged,'duplicate-'+attribute+': rejection retains DOM and identity');
      rows.push({name:'duplicate-'+attribute+'-other-role-finances-cue',diff,rejected,beforeError,afterError,unchanged});
    }
    // R4-C: only proven nonrendering ancestry removes possible pseudo overpaint.
    for(const [name,css,positive] of [['display-none','display:none',true],['owner-display-none','',true],['visibility-hidden','visibility:hidden',false],['zero-owner','width:0;height:0',false],['opacity-zero','opacity:0',false]]){
      await page.setContent(base+fullview.replace('Action','')+'<style>#unused::before{content:"";position:absolute;visibility:visible}</style><div id="unused-parent" style="'+css+'"><i id="unused"'+(name==='owner-display-none'?' style="display:none"':'')+'></i></div>');
      const before=await cues.extract(page),png=await page.locator('#mark').screenshot();await page.locator('#unused-parent').evaluate(el=>el.remove());
      const after=await cues.extract(page),diff=await pixelDiff(png,await page.locator('#mark').screenshot());
      check(diff.pixels===0,'unrelated-'+name+': control pixels unchanged');check(!after.findings.length,'unrelated-'+name+': ordinary symbol positive');
      check((before.findings.length===0)===positive,'unrelated-'+name+': only display:none is an exclusion proof');
      rows.push({name:'unrelated-'+name+'-pseudo',diff,findings:before.findings,positive});
    }
    // R2-B: every nonspace character needs paint and possible overpaint is unsupported.
    for(const cover of ['pseudo','descendant','sibling']){
      const css='<style>#mark{font:16px monospace;height:30px;text-align:left;width:200px}'+(cover==='pseudo'?'#mark::after{content:"";position:absolute;left:64px;right:0;top:0;bottom:0;background:white}':'.cover{position:absolute;left:84px;top:20px;width:136px;height:30px;background:white}')+'</style>';
      await page.setContent(base+css+'<div id="mark" data-state="ready">State: Ready'+(cover==='descendant'?'<i class="cover" style="left:64px;top:0"></i>':'')+'</div>'+(cover==='sibling'?'<i class="cover"></i>':''));
      const before=await cues.extract(page),png=await page.locator('#mark').screenshot();await page.locator('#mark').evaluate(el=>{el.firstChild.textContent='State: Error';el.dataset.state='failed';});
      const after=await cues.extract(page),diff=await pixelDiff(png,await page.locator('#mark').screenshot());let rejected=false;try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}
      check(diff.pixels===0,'covered-text-'+cover+': zero-pixel premise');check(rejected,'covered-text-'+cover+': hidden suffix is not state evidence');rows.push({name:'covered-text-'+cover,diff,rejected});
    }
    await page.setContent(base+'<style>#why{position:relative;font:16px monospace;width:300px;height:24px}#why::after{content:"";position:absolute;left:68px;right:0;top:0;bottom:0;background:white}</style><button id="control" disabled aria-describedby="why">Capture</button><p id="why">Status: waiting for receiver fix</p>');
    const prefix=await cues.extract(page);check(prefix.findings.some(r=>r[0]==='control'&&r[1].includes('reason')),'generic-prefix-is-not-reason');rows.push({name:'generic-prefix-is-not-reason',findings:prefix.findings});
    await page.setContent(base+'<button id="control" disabled aria-describedby="why">Capture</button><p id="why">Status: <span style="color:white">waiting for receiver fix</span></p>');
    const splitReason=await cues.extract(page);check(splitReason.findings.some(r=>r[0]==='control'&&r[1].includes('reason')),'split-hidden-suffix-is-not-reason');rows.push({name:'split-hidden-suffix-is-not-reason',findings:splitReason.findings});
    // R2-C: a hidden form edit cannot borrow unrelated visible color paint.
    for(const cover of ['pseudo','descendant']){
      await page.setContent(base+fullview+'<style>#mark svg{position:absolute;left:8px;top:8px;stroke:white}'+(cover==='pseudo'?'#mark::after{content:"";position:absolute;left:20px;width:12px;top:8px;height:24px;background:white}':'.cover{position:absolute;left:20px;width:12px;top:8px;height:24px;background:white}')+'</style>');
      if(cover==='descendant')await page.locator('#mark').evaluate(el=>el.insertAdjacentHTML('beforeend','<i class="cover"></i>'));
      const before=await cues.extract(page);await page.locator('path').evaluate(el=>el.setAttribute('d','M8 3H3v5M21 3L16 8M21 16L16 21M8 21H3v-5'));await page.locator('svg').evaluate(el=>el.style.stroke='black');await page.locator('#mark').evaluate(el=>el.dataset.state='other');
      const after=await cues.extract(page),png=await page.locator('#mark').screenshot();await page.locator('path').evaluate(el=>el.setAttribute('d','M8 3H3v5M16 3h5v5M21 16v5h-5M8 21H3v-5'));
      const diff=await pixelDiff(png,await page.locator('#mark').screenshot());let rejected=false;try{visual.assertCueDifferences([before,after]);}catch{rejected=true;}
      check(diff.pixels===0,'hidden-geometry-color-'+cover+': counterfactual premise');check(rejected,'hidden-geometry-color-'+cover+': unproved geometry cannot borrow color mask');rows.push({name:'hidden-geometry-color-'+cover,diff,rejected});
    }
    for(const kind of ['text','svg']){
      await page.setContent(base+(kind==='text'?'<div id="mark" data-state="ready">State: Ready</div>':fullview));const before=await cues.extract(page),png=await page.locator('#mark').screenshot();
      await page.locator('#mark').evaluate((el,kind)=>{el.dataset.state='other';if(kind==='text')el.textContent='State: Error';else el.querySelector('path').setAttribute('d','M6 6L18 18M18 6L6 18');},kind);
      const after=await cues.extract(page),diff=await pixelDiff(png,await page.locator('#mark').screenshot());let accepted=true;try{visual.assertCueDifferences([before,after]);}catch{accepted=false;}
      check(diff.pixels>0&&accepted&&!before.findings.length&&!after.findings.length,'fully-visible-'+kind+': real state distinction supported');rows.push({name:'fully-visible-'+kind,diff,accepted});
    }
    await page.setContent(base+fullview);const coloredBefore=await cues.extract(page);
    await page.locator('#mark').evaluate(el=>{el.dataset.state='other';el.querySelector('path').setAttribute('d','M6 6L18 18M18 6L6 18');el.querySelector('svg').style.stroke='red';});
    const coloredAfter=await cues.extract(page);let colorFormRejected=false;try{visual.assertCueDifferences([coloredBefore,coloredAfter]);}catch{colorFormRejected=true;}
    check(colorFormRejected,'changed-shape-and-paint: simultaneous color cannot finance geometry evidence');rows.push({name:'changed-shape-and-paint-conservative',rejected:colorFormRejected});
    for(const fault of ['screenshot-error','outside-region-CSSOM-change','rejected-isolation-restoration-pixels']){
      await page.setContent(base+(fault==='rejected-isolation-restoration-pixels'?fullview.replace('Action','')+'<style>svg{stroke:white}#mark:has(svg[style]){background:black}</style>':fullview));const original=await page.content(),svg=await page.$('svg'),shot=page.screenshot.bind(page);let count=0;
      page.screenshot=async options=>{++count;if(fault==='rejected-isolation-restoration-pixels'&&count===3){const style=await page.locator('#mark').getAttribute('style');try{await page.locator('#mark').evaluate(el=>el.style.setProperty('background','black','important'));return await shot(options);}finally{await page.locator('#mark').evaluate((el,style)=>{if(style===null)el.removeAttribute('style');else el.setAttribute('style',style);},style);}}if(count===2&&fault!=='rejected-isolation-restoration-pixels'){if(fault==='screenshot-error')throw Error('injected screenshot failure');await page.evaluate(()=>document.styleSheets[0].insertRule('body{outline:1px solid red}',0));}return shot(options);};
      let rejected=false;try{await cues.extract(page);}catch{rejected=true;}finally{page.screenshot=shot;}
      check(rejected,fault+': proof must reject');check(await svg.evaluate(node=>node===document.querySelector('svg')),fault+': original node retained');check(await page.content()===original,fault+': all inline attributes restored');rows.push({name:fault,rejected});
    }
  }finally{await page.close();fs.writeFileSync(path.join(artifacts,'state-cue-paint-checks.json'),JSON.stringify({rows,failures},null,2)+'\n');}
  await historyReasonChecks(browser,artifacts);
  assert.deepStrictEqual(failures,[]);console.log('visual-state-cue-paint-checks=ok');
}
// Native positives are a separate entry point because the mechanism-only suite
// has no compiled app shell. Use the same app HTML and assets as the visual run.
async function nativeChecks(browser,artifacts,{root=process.cwd(),html=fs.readFileSync(process.env.RTK_APP_HTML,'utf8'),textOnly=false}={}){
  const visual=require('./visual'),cues=require('./visual-state-cues'),policy=require('./visual-provisional'),{createMockBoard}=require('./mock-board');
  const name=textOnly?'setup.rules':'project.small-active';
  const state=visual.collectStates().find(s=>s.name===name)
    ||visual.collectStates(undefined,{pending:true}).find(s=>s.name===name);
  const rows=[],failures=[];
  assert(state,'native state descriptor required');
  try{for(const theme of textOnly?['high-contrast']:['light','high-contrast']){
    const variant={width:390,theme,language:'de'},context=await browser.newContext({viewport:{width:390,height:900},locale:'de-DE',timezoneId:'UTC',serviceWorkers:'block'}),page=await context.newPage(),errors=[];let control={};
    page.setDefaultTimeout(5000);page.on('pageerror',e=>errors.push(e.message));
    try{
      const mock=createMockBoard({root,html});control=await state.fixture(mock,variant)||{};
      await visual.installDeterminism(page,variant);await state.init?.(page,variant,control);await control.init?.(page,variant,control);
      await policy.routeLocal(page,mock,{origin:state.origin||'http://local.test',csp:policy.productionCsp(root),errors});
      await page.goto((state.origin||'http://local.test')+'/#'+state.route);await page.waitForFunction(()=>document.querySelector('#app-main')?.getAttribute('aria-busy')!=='true');
      await state.prepare?.(page,variant,control);if(typeof state.ready==='function')await state.ready(page,variant,control);else await page.waitForSelector(state.ready);
      await control.freezeProducer?.(page,variant,control);await state.assertState(page,variant,control);await visual.freezeCapture(page,control);await state.assertState(page,variant,control);
      const target=page.locator(textOnly?'.setup-reset>.btn':'.map-tools>.btn:has(>svg[aria-hidden="true"])');assert.equal(await target.count(),1);
      const id=await target.evaluate(el=>{if(el.id)return '#'+el.id;const parts=[];for(let n=el;n&&n!==document.body;n=n.parentElement)parts.unshift(n.tagName.toLowerCase()+':nth-child('+(n.parentElement?[...n.parentElement.children].indexOf(n)+1:1)+')');return parts.join('>');});
      const symbolIndex=await target.locator('svg').evaluateAll(nodes=>nodes.findIndex(n=>n.getAttribute('aria-hidden')==='true'));
      const evidence=await cues.extract(page),role=evidence.roles.find(r=>r.id===id),cue=role&&JSON.parse(role.cue);
      const original=await target.screenshot({path:path.join(artifacts,'state-cue-native-'+(textOnly?'text-':'')+theme+'.png')}),svg=textOnly?target:target.locator('svg[aria-hidden=true]'),style=await svg.getAttribute('style');
      let blank;try{await svg.evaluate((el,textOnly)=>{if(textOnly)el.style.setProperty('-webkit-text-fill-color','transparent','important');else el.style.visibility='hidden';},textOnly);blank=await target.screenshot();}finally{await svg.evaluate((el,style)=>{if(style===null)el.removeAttribute('style');else el.setAttribute('style',style);},style);}
      const diff=await visual.comparePng(page,original,blank);delete diff.diff;
      if(!(textOnly?cue&&cue.text&&!cue.textUnknown&&cue.textPaint?.mask:cue&&!cue.unknown&&cue.shapes.length&&cue.svgPaint[symbolIndex]?.proved))failures.push(theme+': '+(textOnly?'native Reset rules label must have proved glyph geometry':'native Fit project must have proved shape evidence'));
      if(diff.pixels<=0)failures.push(theme+': '+(textOnly?'native Reset rules label':'native Fit project')+' must have actual rendered ink');
      if(!textOnly&&evidence.findings.length)failures.push(theme+': native state cue findings '+JSON.stringify(evidence.findings));
      rows.push({theme,id,symbolIndex,cue,diff,findings:evidence.findings,paintProof:evidence.paintProof});
      await state.assertState(page,variant,control);assert.deepStrictEqual(errors,[]);
    }finally{await visual.cleanupCapture(page,control,()=>state.cleanup?.(page,variant,control));await context.close();}
  }}finally{fs.writeFileSync(path.join(artifacts,textOnly?'state-cue-native-text-checks.json':'state-cue-native-checks.json'),JSON.stringify({rows,failures},null,2)+'\n');}
  assert.deepStrictEqual(failures,[]);console.log(textOnly?'visual-state-cue-native-text-checks=ok':'visual-state-cue-native-checks=ok');
}
const nativeTextChecks=(browser,artifacts,options)=>nativeChecks(browser,artifacts,{...options,textOnly:true});
module.exports={selfChecks,nativeChecks,nativeTextChecks,historyReasonChecks};

// R8: keep every same-state observation and compare actual own/reason glyphs.
async function historyReasonChecks(browser,artifacts){
  const visual=require('./visual'),cues=require('./visual-state-cues'),page=await browser.newPage({viewport:{width:390,height:900}}),rows=[],failures=[];
  const base='<style>body{margin:20px;background:white;color:black}#mark{display:block;width:200px;height:60px;background:white;color:black;border:0;padding:0;font:24px serif}</style>';
  const compare=values=>{try{visual.assertCueDifferences(values);return true;}catch{return false;}},check=(ok,message)=>{if(!ok)failures.push(message);};
  const diff=async(a,b)=>{const d=await visual.comparePng(page,a,b);delete d.diff;return d;};
  try{
    await page.setContent(base+'<div id="mark" data-state="a">Café</div>');
    const first=await cues.extract(page),png=await page.screenshot();
    await page.locator('#mark').evaluate(el=>el.textContent='Error');const repeated=await cues.extract(page);
    await page.locator('#mark').evaluate(el=>{el.dataset.state='b';el.textContent='Cafe\u0301';});const other=await cues.extract(page),sameRendering=await diff(png,await page.screenshot());
    const states=[first,repeated,other],orders=[[0,1,2],[1,0,2],[0,2,1],[2,0,1],[2,1,0],[1,2,0]],permutations=orders.map(order=>({order,accepted:compare(order.map(i=>states[i]))}));
    check(sameRendering.pixels===0,'history: identical actual paint premise');check(!compare([first,other]),'history: direct pair rejects');
    check(permutations.every(p=>!p.accepted),'history: every permutation rejects');check(states.every(s=>!s.findings.length),'history: individual observations remain valid');
    rows.push({name:'history-all-observations',sameRendering,permutations,states});
    await page.setContent(base+'<button id="mark" data-state="ready">Ready</button>');const ready=await cues.extract(page);
    await page.locator('#mark').evaluate(el=>{el.textContent='Error';el.dataset.state='error';});const error=await cues.extract(page);
    check(compare([ready,error])&&!ready.findings.length&&!error.findings.length,'native Ready/Error: actual text positive');rows.push({name:'native-ready-error',accepted:compare([ready,error])});
    // Reversing the repeated observations catches a first-wins replacement.
    const positive=[{roles:[{...repeated.roles[0],state:'b'}]},first,{roles:[{...first.roles[0],state:'a'}]}];
    check(compare(positive),'history: repeated supported positive');rows.push({name:'history-repeated-positive',accepted:compare(positive)});

    for(const [name,own,reason,css] of [
      ['canonical','Café','Cafe\u0301','font:24px/40px serif'],
      ['small-caps','Ready','READY','font:24px/40px serif;font-variant-caps:all-small-caps'],
      ['font-alias','A','B','font:24px/40px CueProof'],
      ['same-spelling','Café','Café','font:24px/40px serif'],
      ['distinct','Capture','Waiting for fix','font:20px/40px serif'],
    ]){
      await page.setContent('<style>'+cueFont+'body{margin:20px;background:white;color:black}#control,#why{display:block;width:240px;height:40px;margin:0;padding:0;color:black;background:white;'+css+'}</style><div id="control" aria-disabled="true" aria-describedby="why">'+own+'</div><div id="why">'+reason+'</div>');await page.evaluate(()=>document.fonts.ready);
      const source=await page.content(),node=await page.$('#control'),evidence=await cues.extract(page),sameRendering=await diff(await page.locator('#control').screenshot(),await page.locator('#why').screenshot()),rejected=evidence.findings.some(f=>f[1].includes('reason'));
      check(name==='distinct'?sameRendering.pixels>0:sameRendering.pixels===0,name+': actual glyph premise');check(rejected===(name!=='distinct'),name+': rendered reason distinction');check(await page.content()===source&&await node.evaluate(n=>n===document.querySelector('#control')),name+': source and identity restored');
      rows.push({name:'reason-'+name,sameRendering,rejected,evidence});
    }
    for(const [name,own,reason,extra,expectRejected] of [
      ['native-distinct','Capture','Waiting for fix','',false],
      ['native-canonical','Café','Cafe\u0301','',true],
      ['unknown-own-transform','READY','Ready','#control{text-transform:capitalize}',true],
      ['unknown-own-hidden','Capture','Waiting for fix','#control{color:white}',true],
      ['unknown-own-surface','Capture','Waiting for fix','#control{background:linear-gradient(90deg,white,#eee)}',true],
      ['reason-hidden-suffix','Capture','Capture<span style="color:white"> Waiting for fix</span>','',true],
      ['reason-color-alias','Café','Cafe\u0301','#why{color:rgb(60,60,60)}',true],
    ]){
      await page.setContent('<style>body{margin:20px;background:white;color:black}#control,#why{display:block;box-sizing:border-box;width:240px;height:40px;margin:0;padding:0;border:0;font:20px/40px serif;text-align:left;color:black;background:white}'+extra+'</style><button id="control" disabled aria-describedby="why">'+own+'</button><div id="why">'+reason+'</div>');
      const source=await page.content(),evidence=await cues.extract(page),rejected=evidence.findings.some(f=>f[1].includes('reason'));
      check(rejected===expectRejected,name+': native positive or conservative boundary');check(await page.content()===source,name+': source restored');rows.push({name,rejected,evidence});
    }
  }finally{await page.close();fs.writeFileSync(path.join(artifacts,'state-cue-history-reason-checks.json'),JSON.stringify({rows,failures},null,2)+'\n');}
  assert.deepStrictEqual(failures,[]);console.log('visual-state-cue-history-reason-checks=ok');
}
