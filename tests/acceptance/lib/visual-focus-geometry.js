// SPDX-License-Identifier: AGPL-3.0-only
const assert=require('assert'),fs=require('fs'),path=require('path'),audits=require('./audits');
async function selfChecks(browser,artifacts){
  const page=await browser.newPage({viewport:{width:180,height:180}}),results=[];
  try{
    for(const [name,radius,extra,fails] of [
      ['square','0','',false],['rounded','30px','',true],
      ['elliptical','0 30px','',true],['one-corner','0','border-top-left-radius:30px;',true],
      ['outer-disjoint-rounded','30px','--pseudo-left:100px;',false],
      ['outside-ring','0','--pseudo-top:-5px;--pseudo-height:3px;',true],
      ['transformed','0','--pseudo-transform:translateY(-5px);',true],
      ['negative-margin','0','--pseudo-margin:-5px;',true],
      ['shadow','0','--pseudo-shadow:0 -5px white;',true],
      ['pseudo-outline','0','--pseudo-outline:3px solid white;--pseudo-outline-offset:2px;',true],
      ['outer-outline','0','--pseudo-left:100px;--pseudo-outline:120px solid white;',true],
      ['generated-text','0','--pseudo-content:"MMMMMMMMMMMM";',true],
      ['outer-text-shadow','0','--pseudo-left:100px;--pseudo-content:"M";--pseudo-text-shadow:-120px 0 white;',true],
      ['filter','0','--pseudo-filter:drop-shadow(0 -5px white);',true],
      ['outer-border-image','0','--pseudo-left:100px;--pseudo-border:1px solid transparent;--pseudo-border-image:linear-gradient(white,white) 1 / 1 / 120;',true],
      ['marker','0','--pseudo-display:list-item;',true],
      ['reflection','0','--pseudo-reflect:below 0;',true],
    ]){
      await page.setContent(`<style>body{margin:50px;background:white}a{position:relative;display:block;width:60px;height:60px;background:white;border-radius:${radius};${extra}}a:focus-visible{outline:3px solid black;outline-offset:2px}a::before{content:var(--pseudo-content,"");display:var(--pseudo-display,block);font:80px sans-serif;color:white;text-shadow:var(--pseudo-text-shadow,none);outline:var(--pseudo-outline,none);outline-offset:var(--pseudo-outline-offset,0);filter:var(--pseudo-filter,none);-webkit-box-reflect:var(--pseudo-reflect,none);border:var(--pseudo-border,none);border-image:var(--pseudo-border-image,none);position:absolute;left:var(--pseudo-left,0);top:var(--pseudo-top,0);width:60px;height:var(--pseudo-height,60px);background:white;z-index:1;transform:var(--pseudo-transform,none);margin-top:var(--pseudo-margin,0);box-shadow:var(--pseudo-shadow,none)}a[data-uncovered]::before{display:none}</style><a href="#" aria-label="Geometry control"></a>`);
      await page.keyboard.press('Tab');const findings=await audits.auditNonText(page,':focus-visible');
      assert.equal(findings.length>0,fails,name);
      const result={name,findings};
      if(['square','rounded','pseudo-outline'].includes(name)){
        const covered=await page.screenshot({path:path.join(artifacts,'focus-'+name+'-covered.png')});
        await page.locator('a').evaluate(el=>el.setAttribute('data-uncovered',''));
        const uncovered=await page.screenshot({path:path.join(artifacts,'focus-'+name+'-uncovered.png')});
        result.pixels=await page.evaluate(async([before,after])=>{
          const read=async data=>{const img=new Image();img.src='data:image/png;base64,'+data;await img.decode();const c=document.createElement('canvas');c.width=img.width;c.height=img.height;const ctx=c.getContext('2d');ctx.drawImage(img,0,0);return ctx.getImageData(0,0,c.width,c.height).data;};
          const a=await read(before),b=await read(after);let black=0,erased=0;
          for(let i=0;i<a.length;i+=4)if(a[i]===0&&a[i+1]===0&&a[i+2]===0){black++;if(b[i]!==0||b[i+1]!==0||b[i+2]!==0)erased++;}
          return {black,erased};
        },[uncovered.toString('base64'),covered.toString('base64')]);
        assert(result.pixels.black>0,name+' has rendered ring');
        assert.equal(result.pixels.erased>0,name!=='square',name+' rendered occlusion oracle');
        if(name==='pseudo-outline')assert.equal(result.pixels.erased,result.pixels.black,'own pseudo outline erases the whole ring');
      }
      results.push(result);
    }
    for(const [name,offset,fails,extra=''] of [['native-backdrop-outside','2px',true],['native-backdrop-partial','-1px',true],['native-backdrop-inset','-5px',false],['native-backdrop-content-clip','-5px',true,'background-clip:content-box;'],['native-backdrop-legacy-clip','-5px',true,'clip:rect(0px,0px,0px,0px);']]){
      await page.setContent(`<style>body{background:white}dialog{width:80px;height:80px;padding:10px;border:2px solid black;background:white;${extra}}dialog::backdrop{background:rgba(0,0,0,.7)}dialog:focus-visible{outline:3px solid #0b5ea8;outline-offset:${offset}}</style><dialog tabindex="0" aria-label="Native focus">Rules</dialog>`);
      await page.keyboard.press('Tab');await page.locator('dialog').evaluate(node=>node.showModal());
      assert(await page.locator('dialog').evaluate(node=>node.matches(':focus-visible')),'actual native modal focus');
      const findings=await audits.auditNonText(page,':focus-visible');
      assert.equal(findings.some(row=>row.includes('unresolved native modal backdrop')),fails,name);
      if(!fails)assert.deepEqual(findings,[],name);
      results.push({name,findings});
    }
    for(const [name,offset,left,fails,extra=''] of [
      ['native-child-contained','2px',10,false],['native-child-outside','2px',80,true],
      ['native-child-inset','-5px',80,true],['native-child-zero-extent','-3px',80,true],
      ['native-child-scaled','2px',60,true,'transform:scale(2);'],
      ['native-child-zoom','2px',10,true,'zoom:2;'],
      ['native-child-rounded','2px',0,true,'border-radius:60px;'],
      ['native-child-rounded-contained','2px',35,false,'border-radius:20px;'],
      ['native-child-rounded-arc-inside','2px',12,false,'border-radius:24px;'],
      ['native-child-round-canonical','2px',12,false,'border-radius:24px;corner-shape:superellipse(1);'],
      ['native-child-bevel','2px',12,true,'border-radius:24px;corner-shape:bevel;'],
      ['native-child-scoop','2px',12,true,'border-radius:24px;corner-shape:scoop;'],
      ['native-child-notch','2px',12,true,'border-radius:24px;corner-shape:notch;'],
      ['native-child-corner-longhand','2px',12,true,'border-radius:24px;corner-top-left-shape:bevel;'],
      ['native-child-corner-alternating','2px',12,true,'border-radius:24px;corner-shape:round bevel;'],
      ['native-child-corner-asymmetric','2px',12,true,'border-radius:24px;corner-bottom-right-shape:scoop;'],
      ['native-child-percent-radius','2px',35,true,'border-radius:50%;'],
      ['native-child-transparent','2px',10,true,'background:transparent;']]){
      await page.setContent(`<style>body{background:white}dialog{width:80px;height:80px;padding:10px;border:2px solid black;background:white;overflow:visible;${extra}}dialog::backdrop{background:rgba(0,0,0,.7)}button{position:absolute;left:${left}px;top:10px;width:30px;height:30px;background:white}button:focus-visible{outline:3px solid #0b5ea8;outline-offset:${offset}}</style><dialog><button aria-label="Native child"></button></dialog>`);
      await page.keyboard.press('Tab');await page.locator('dialog').evaluate(node=>node.showModal());
      assert(await page.locator('button').evaluate(node=>node.matches(':focus-visible')),'actual native modal child focus');
      const findings=await audits.auditNonText(page,':focus-visible');
      assert.equal(findings.some(row=>row.includes('unresolved native modal backdrop')),fails,name);
      if(!fails)assert.deepEqual(findings,[],name);
      results.push({name,findings});
    }
    fs.writeFileSync(path.join(artifacts,'focus-geometry.json'),JSON.stringify(results,null,2)+'\n');
  }finally{await page.close();}
  console.log('visual-focus-geometry=ok');
}
module.exports={selfChecks};
