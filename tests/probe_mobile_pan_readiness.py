#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Generate isolated browser controls for the map pan readiness fence.

Run from any directory, then run the generated scripts like app_v2_acceptance.js
with --mobile-layout-only and the usual RTK_APP_HTML/NODE_PATH environment.
Expected outcomes: unfenced rejects the original pan assertion, fenced passes,
and disabled-pointer rejects the original pan assertion. No application code changes.
The transition control pauses an observed animation at fractional progress and
finishes it on the first map pointer move; it does not wait for a fixed duration.
"""
from pathlib import Path
p=Path(__file__).resolve().parent;source=(p/'app_v2_acceptance.js').read_text()
fence='  // Hit-test the rendered zoom: the inline transform changes before its CSS transition finishes.\n  await page.locator(".map-canvas .map-world").evaluate(node=>Promise.all(node.getAnimations().map(animation=>animation.finished)));\n'
control='''
    if(innerWidth===320&&document.documentElement.lang==="en"&&!window.__panTransitionControlDone){
    window.__panTransitionControlDone=true;
    const world=svg.querySelector(".map-world"),animations=world.getAnimations();
    for(const animation of animations){animation.pause();animation.currentTime=animation.effect.getTiming().duration*.35;}
    let finalSpot=null;
    for(let y=r.top+20;y<Math.min(r.bottom-20,innerHeight)&&!finalSpot;y+=12)for(let x=r.right-20;x>r.left+20;x-=12){const centre=[Math.round(x),Math.round(y)];if([[0,0],[4,0],[-4,0],[0,4],[0,-4]].every(([dx,dy])=>clear(centre[0]+dx,centre[1]+dy))){finalSpot=centre;break;}}
    if(!finalSpot)throw Error("control could not find exposed map");
    const origin=getComputedStyle(world).transformOrigin.split(" ").map(Number.parseFloat),end=new DOMPoint(...finalSpot).matrixTransform(svg.getScreenCTM().inverse()),hit=document.createElementNS(svg.namespaceURI,"rect");
    hit.setAttribute("x",origin[0]+(end.x-origin[0])/2-8);hit.setAttribute("y",origin[1]+(end.y-origin[1])/2-8);hit.setAttribute("width",16);hit.setAttribute("height",16);hit.setAttribute("fill","transparent");hit.setAttribute("class","map-line");hit.id="pan-transition-control";hit.style.fill="transparent";hit.style.pointerEvents="all";world.append(hit);
    window.__panTransitionControl={finalSpot,animations:animations.length,atSample:getComputedStyle(world).transform,events:[]};
    document.addEventListener("pointermove",event=>{if(event.target.closest?.("svg.survey-map"))for(const animation of animations)animation.finish();},{capture:true,once:true});
    document.addEventListener("pointerdown",event=>{window.__panTransitionControl.events.push({type:event.type,target:event.target.id||event.target.getAttribute("class"),hit:document.elementFromPoint(event.clientX,event.clientY)?.id||null,xy:[event.clientX,event.clientY],computed:getComputedStyle(world).transform});},{capture:true,once:true});
    }
'''
needle='    for(let y=r.top+20;y<Math.min(r.bottom-20,innerHeight);y+=12)for(let x=r.right-20;x>r.left+20;x-=12){'
assert source.count(fence) == 1, 'the readiness fence must occur exactly once'
assert source.count(needle) == 1, 'the actual map sampler must occur exactly once'
for name,fenced in [('unfenced',False),('fenced',True)]:
 s=source if fenced else source.replace(fence,'')
 s=s.replace(needle,control+needle,1)
 s=s.replace('  const moved=await mapTransform(page);','  const moved=await mapTransform(page);\n  console.log("CONTROL",JSON.stringify({label,moved,control:await page.evaluate(()=>window.__panTransitionControl)}));',1)
 (p/f'.mobile-pan-transition-{name}.js').write_text(s)
s=source.replace('  await page.mouse.down();','  await page.evaluate(()=>document.addEventListener("pointerdown",event=>{if(event.target.closest?.("svg.survey-map"))event.stopImmediatePropagation();},{capture:true,once:true}));\n  await page.mouse.down();',1)
(p/'.mobile-pan-disabled.js').write_text(s)
print('three actual harness controls prepared')
