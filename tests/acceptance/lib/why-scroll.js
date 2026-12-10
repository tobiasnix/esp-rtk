// SPDX-License-Identifier: AGPL-3.0-only
// #112 B2: Why is a disclosure on the gate card, so its content scrolls with the page (no sheet scrollport). At short heights
// the first and the last part of the open disclosure stay reachable by scrolling, and its focused summary keeps a full ring.
const assert=require('assert');

async function assertWhyScroll(page,label){
  const result=await page.evaluate(()=>{
    const why=document.querySelector('.readiness-hero details.kit-disclosure'),body=why.querySelector('.kit-disclosure-body'),summary=why.querySelector('summary');
    const clipOf=node=>{
      const clip={left:0,top:0,right:innerWidth,bottom:innerHeight};
      for(let parent=node;parent;parent=parent.parentElement){
        const css=getComputedStyle(parent),box=parent.getBoundingClientRect();
        if(css.overflowX!=='visible'){clip.left=Math.max(clip.left,box.left+parent.clientLeft);clip.right=Math.min(clip.right,box.left+parent.clientLeft+parent.clientWidth);}
        if(css.overflowY!=='visible'){clip.top=Math.max(clip.top,box.top+parent.clientTop);clip.bottom=Math.min(clip.bottom,box.top+parent.clientTop+parent.clientHeight);}
      }
      return clip;
    };
    const children=[...body.children].filter(node=>node.checkVisibility());
    children[0].scrollIntoView({block:'start'});const head=children[0].getBoundingClientRect(),headClip=clipOf(children[0]);
    children.at(-1).scrollIntoView({block:'end'});const tail=children.at(-1).getBoundingClientRect(),tailClip=clipOf(children.at(-1));
    summary.focus();summary.scrollIntoView({block:'center'});
    const box=summary.getBoundingClientRect(),focusClip=clipOf(summary.parentElement),css=getComputedStyle(summary);
    const extent=summary.matches(':focus-visible')&&css.outlineStyle!=='none'?Math.max(0,parseFloat(css.outlineWidth)+parseFloat(css.outlineOffset)):0;
    return {open:why.open,dialogs:document.querySelectorAll('dialog[open]').length,headTop:head.top,headClip,tailBottom:tail.bottom,tailClip,
      focused:document.activeElement===summary,focusOutside:Math.max(focusClip.left-(box.left-extent),focusClip.top-(box.top-extent),box.right+extent-focusClip.right,box.bottom+extent-focusClip.bottom)};
  });
  assert(result.open&&result.dialogs===0,label+': Why is the open disclosure, no sheet '+JSON.stringify(result));
  assert(result.headTop>=result.headClip.top-.5&&result.headTop<result.headClip.bottom,label+': first content is reachable '+JSON.stringify(result));
  assert(result.tailBottom<=result.tailClip.bottom+.5&&result.tailBottom>result.tailClip.top,label+': final content is reachable '+JSON.stringify(result));
  assert(result.focused&&result.focusOutside<=.5,label+': the focused summary keeps a full ring '+JSON.stringify(result));
  return result;
}
module.exports={assertWhyScroll};
