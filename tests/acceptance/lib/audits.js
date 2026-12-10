// SPDX-License-Identifier: AGPL-3.0-only
const assert = require("assert");

const MOBILE_WIDTHS=[320,360,390,480];

const LANDSCAPE=[{width:640,height:360},{width:844,height:390}];

async function auditTargets(page){
  return page.evaluate(()=>{
    const describe=el=>el.tagName.toLowerCase()+(el.id?"#"+el.id:"")+[...el.classList].map(name=>"."+name).join("");
    const found=[];
    for(const el of document.querySelectorAll("button,a,[role=button],summary,select,input:not([type=hidden])")){
      if(el.closest("svg"))continue;
      const rect=el.getBoundingClientRect();
      if(!rect.width||!rect.height||!el.checkVisibility())continue;
      if(rect.width<47.5||rect.height<47.5)found.push([describe(el),(el.textContent||el.getAttribute("aria-label")||el.name||"").trim().slice(0,30),Math.round(rect.width*10)/10,Math.round(rect.height*10)/10]);
    }
    return found;
  });
}

const CONTRAST_SCOPE="#app-main *,.app-header *,.mobile-nav *,.app-sidebar *,dialog *,.feedback-item *";

async function auditContrast(page,scope=CONTRAST_SCOPE){
  return page.evaluate(paintAudit,{scope});
}

async function auditFocus(page,count,{nonText=false}={}){
  await page.evaluate(()=>{window.scrollTo(0,0);if(document.activeElement)document.activeElement.blur();});
  const found=[];
  for(let index=0;index<count;index++){
    await page.keyboard.press("Tab");
    const result=await page.evaluate(()=>{
      const el=document.activeElement;if(!el||el===document.body)return null;
      const style=getComputedStyle(el),visible=style.outlineStyle!=="none"&&parseFloat(style.outlineWidth)>=2;
      return visible?null:[el.tagName.toLowerCase()+[...el.classList].map(name=>"."+name).join(""),(el.textContent||"").trim().slice(0,30)];
    });
    if(result)found.push(result);
    if(nonText)found.push(...await auditNonText(page,":focus-visible"));
  }
  return found;
}

async function layoutAudit(page){
  return page.evaluate(()=>{
    const main=document.querySelector("#app-main"),name=el=>el.tagName.toLowerCase()+[...el.classList].map(c=>"."+c).join("");
    const result={width:innerWidth,scrollWidth:document.documentElement.scrollWidth,outside:[],clipped:[],spill:[]};
    const add=(list,entry)=>{if(!list.includes(entry))list.push(entry);};
    // The kit's tab and jump rows are scroll containers only while they really have a scroll range.
    const scroller=node=>node.matches(".kit-tabs, .kit-jump")&&["auto","scroll"].includes(getComputedStyle(node).overflowX)&&node.scrollWidth>node.clientWidth+1;
    for(const el of main.querySelectorAll("*")){
      if(el.closest(".map-world")||el.closest("svg")||el.closest(".visually-hidden")||(el.parentElement&&el.parentElement.closest(".map-legend, .filter-chips")))continue;
      let owner=null;for(let box=el.parentElement;box&&box!==main&&!owner;box=box.parentElement)if(scroller(box))owner=box;
      const rect=el.getBoundingClientRect();
      if(rect.width>0&&rect.height>0){
        if(!owner&&(rect.left<-1||rect.right>innerWidth+1))add(result.outside,name(el));
        for(let box=el.parentElement;box&&box!==main&&box!==owner;box=box.parentElement){
          if(box.matches(".map-legend, .filter-chips")||getComputedStyle(box).overflowX==="visible")continue;
          const outer=box.getBoundingClientRect();
          if(rect.left<outer.left-1||rect.right>outer.right+1)add(result.clipped,name(el)+" in "+name(box));
        }
      }
      if(el.clientWidth>0&&el.scrollWidth>el.clientWidth+1&&!el.matches(".map-legend, .filter-chips, .readiness-hero")&&!scroller(el))add(result.spill,name(el)+" "+el.clientWidth+"/"+el.scrollWidth);
    }
    return result;
  });
}

function assertLayout(audit,label){
  assert(audit.scrollWidth<=audit.width+1&&!audit.outside.length&&!audit.clipped.length&&!audit.spill.length,
    `${label}: width ${audit.width}, scrollWidth ${audit.scrollWidth}, outside ${JSON.stringify(audit.outside)}, clipped ${JSON.stringify(audit.clipped)}, spill ${JSON.stringify(audit.spill)}`);
}

// Runs inside the browser. Enumerate every resolved gradient stop, including
// repeated hatch layers, against the fully composed ancestor surface. Unknown
// image backgrounds produce a finding instead of optimistic contrast numbers.
function paintAudit({scope,nonText=false,certificate=null}) {
  const canvas=document.createElement("canvas"),ctx=canvas.getContext("2d",{willReadFrequently:true});canvas.width=canvas.height=1;
  const parse=value=>{if(!CSS.supports("color",value))return null;ctx.clearRect(0,0,1,1);ctx.fillStyle=value;ctx.fillRect(0,0,1,1);const data=[...ctx.getImageData(0,0,1,1).data];data[3]/=255;return data;};
  const blend=(a,b,alpha=a[3])=>a.slice(0,3).map((v,i)=>v*alpha+b[i]*(1-alpha));
  const lum=rgb=>rgb.slice(0,3).map(c=>{c/=255;return c<=.04045?c/12.92:((c+.055)/1.055)**2.4;}).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0);
  const ratio=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
  const describe=el=>el.tagName.toLowerCase()+(el.id?"#"+el.id:"")+[...el.classList].map(c=>"."+c).join("");
  const visible=el=>el.checkVisibility()&&el.getBoundingClientRect().width>0;
  // DOM semantics do not reveal addEventListener or delegated actions. Explicit
  // widget owners keep ordinary boundary checks; quiet native grouping/readout
  // and disabled selects remain unresolved until producer ownership is proved.
  const activeOverrides='[tabindex],[contenteditable]:not([contenteditable="false"]),[role]:not([role="group"]):not([role="status"]):not([role="img"]),[aria-checked],[aria-pressed],[aria-selected],[aria-expanded],[aria-activedescendant],[aria-haspopup],[aria-controls],[aria-owns],[aria-valuenow],[aria-valuetext],[aria-autocomplete],[data-segment],.segment,.segmented';
  const activeSelector='button,a[href],input,select,textarea,summary,label,'+activeOverrides;
  const explicitAction=el=>{
    if(el.isContentEditable||getComputedStyle(el).cursor==="pointer"||el.getAttributeNames().some(name=>name.startsWith('on')))return true;
    for(const name in el)if(name.startsWith('on')&&typeof el[name]==="function")return true;
    return false;
  };
  const activeOwner=(el,nativeSelectSelf=false)=>{
    for(let node=el;node;node=node.parentElement){
      if(node.matches(node===el&&nativeSelectSelf?activeOverrides:activeSelector)||explicitAction(node))return true;
    }
    return false;
  };
  // "quiet" is only an explicit-override guard, never proof of passivity.
  const quietTree=el=>[el,...el.querySelectorAll('*')].every(node=>!activeOwner(node));
  const chain=el=>{const nodes=[];for(let n=el;n;n=n.parentElement)nodes.unshift(n);return nodes;};
  const splitTop=value=>{const parts=[];let depth=0,start=0;for(let i=0;i<value.length;i++){if(value[i]==="(")depth++;else if(value[i]===")")depth--;else if(value[i]===","&&!depth){parts.push(value.slice(start,i).trim());start=i+1;}}parts.push(value.slice(start).trim());return parts;};
  const stop=value=>{
    let end=0;
    if(/^[a-z-]+\(/i.test(value)){let depth=0;for(;end<value.length;end++){if(value[end]==="(")depth++;if(value[end]===")"&&!--depth){end++;break;}}}
    else end=(value.match(/^[^\s]+/)||[""])[0].length;
    const token=value.slice(0,end),color=parse(token),positions=value.slice(end).trim().split(/\s+/).filter(Boolean);
    if(!color||positions.some(p=>!/^[-+]?(?:\d*\.)?\d+(?:%|px|em|rem|vh|vw)?$/.test(p)))return null;
    // Wider-gamut/interpolation functions need a modeled color space; never
    // silently keep only the RGB stops from a mixed supported/unsupported list.
    return {color,positions,supported:/^(?:rgba?\(|color\(srgb\s|#)/i.test(token)};
  };
  const gradient=part=>{
    const match=/^(repeating-)?linear-gradient\((.*)\)$/.exec(part);if(!match)return {colors:[],unknown:true,continuous:false};
    const pieces=splitTop(match[2]);
    if(!stop(pieces[0])){const direction=pieces.shift();if(!/^(?:to (?:left|right|top|bottom)(?: (?:left|right|top|bottom))?|[-+]?[\d.]+(?:deg|grad|rad|turn))$/.test(direction))return {colors:[],unknown:true,continuous:false};}
    const stops=pieces.map(stop);if(stops.length<2||stops.some(value=>!value))return {colors:[],unknown:true,continuous:false};
    let continuous=false;const colors=stops.map(value=>value.color),unknown=stops.some(value=>!value.supported);
    for(let i=1;i<stops.length;i++){
      const a=stops[i-1],b=stops[i],same=a.color.every((v,k)=>v===b.color[k]);
      const hard=a.positions.length&&b.positions.length&&a.positions.at(-1)===b.positions[0];
      if(same||hard)continue;
      continuous=true;
      // RGB/alpha box corners bound every intermediate composited channel.
      // Ranges are compared below, so an interior equal-luminance ink cannot
      // disappear between two individually safe endpoint contrast ratios.
      for(let mask=0;mask<16;mask++)colors.push(a.color.map((v,k)=>(mask&(1<<k))?Math.min(v,b.color[k]):Math.max(v,b.color[k])));
    }
    return {colors,unknown,continuous};
  };
  const layers=new Map();
  const localPaints=el=>{
    if(layers.has(el))return layers.get(el);
    const css=getComputedStyle(el),groups=[];let unknown=false,continuous=false;
    if(css.backgroundImage!=="none")for(const part of splitTop(css.backgroundImage).reverse()){
      if(part==="none")continue;
      const parsed=gradient(part);unknown ||= parsed.unknown;continuous ||= parsed.continuous;
      if(parsed.colors.length)groups.push(parsed.colors);
    }
    const result={color:parse(css.backgroundColor),groups,unknown,continuous,opacity:Number(css.opacity)};layers.set(el,result);return result;
  };
  // Paint each ancestor as a group. Both the ink and its underlying surface
  // are composited through opacity over the ancestor's surrounding surface.
  // Multiplying opacity into text alone gives the wrong answer on dark fills.
  const render=(nodes,ink=null,outside=false)=>{
    const walk=(index,under)=>{
      if(index===nodes.length)return [{ink:under.color,surface:under.color,unknown:under.unknown}];
      const paint=localPaints(nodes[index]);let bases=[under];
      const skip=outside&&index===nodes.length-1;
      if(paint.color&&!skip)bases=bases.map(base=>({color:blend(paint.color,base.color),unknown:paint.color[3]===1?false:base.unknown}));
      for(const stops of skip?[]:paint.groups)bases=stops.flatMap(stop=>bases.map(base=>({color:blend(stop,base.color),unknown:stop[3]===1?false:base.unknown})));
      return bases.flatMap(base=>{
        base={color:base.color,unknown:base.unknown||paint.unknown};
        const pairs=index===nodes.length-1&&ink?[{ink:blend(ink,base.color),surface:base.color,unknown:base.unknown}]:walk(index+1,base);
        return pairs.map(pair=>({ink:blend(pair.ink,under.color,paint.opacity),surface:blend(pair.surface,under.color,paint.opacity),unknown:pair.unknown||(paint.opacity<1&&under.unknown)}));
      });
    };
    return walk(0,{color:[255,255,255],unknown:false});
  };
  const pseudoPaints=(nodes,target,focusOutside=false)=>{
    const colors=[];let unknown=false,ancestorOpacity=1;
    for(const node of nodes){
      ancestorOpacity*=Number(getComputedStyle(node).opacity);
      for(const selector of ["::before","::after"]){
        const css=getComputedStyle(node,selector);
        if(["none","normal"].includes(css.content)||css.display==="none"||css.visibility!=="visible"||Number(css.opacity)===0)continue;
        // An ordinary flow glyph cannot cover its neighbouring text. Positioned,
        // transformed or negatively spaced pseudo paint can; unknown images are
        // an explicit finding, while simple paint is bounded above/below ink.
        const margins=[css.marginLeft,css.marginRight,css.marginTop,css.marginBottom];
        const moved=style=>style.transform!=="none"||style.translate!=="none"||style.rotate!=="none"||style.scale!=="none"||style.offsetPath!=="none"||Number(style.zoom)!==1;
        const mayOverlap=css.position!=="static"||moved(css)||margins.some(v=>parseFloat(v)<0);
        const background=parse(css.backgroundColor),emptyContent=css.content==='""'||css.content==="''";
        const outlinePaint=css.outlineStyle!=="none"&&parseFloat(css.outlineWidth)>0;
        const hasPaint=outlinePaint||css.borderImageSource!=="none"||css.textShadow!=="none"||css.backgroundImage!=="none"||css.boxShadow!=="none"||(focusOutside&&!emptyContent)||(background&&background[3]>0)||["Top","Right","Bottom","Left"].some(side=>parseFloat(css["border"+side+"Width"])>0&&!["none","hidden"].includes(css["border"+side+"Style"])&&parse(css["border"+side+"Color"])?.[3]>0);
        if(!hasPaint)continue; // Ordinary nonoverlapping flow glyphs remain supported.
        // Both disjointness shortcuts require the COMPLETE painted extent to
        // fit the modeled border box. Generated content/markers, outlines,
        // shadows, filters, reflections and border-image outsets have no extent model here.
        // Fail conservatively before either inside or outside box pruning.
        const simpleBoxPaint=emptyContent&&!outlinePaint&&css.borderImageSource==="none"&&css.boxShadow==="none"&&css.textShadow==="none"&&css.filter==="none"&&css.backdropFilter==="none"&&css.mixBlendMode==="normal"&&css.getPropertyValue("-webkit-box-reflect")==="none"&&!moved(css)&&["block","inline-block","flex","inline-flex","grid","inline-grid","flow-root"].includes(css.display);
        if(!simpleBoxPaint){unknown=true;continue;}
        if(!mayOverlap){unknown=true;continue;} // Flow paint is not geometrically modeled.
        const zeroMargins=margins.every(value=>parseFloat(value)===0);
        const plain=style=>!moved(style)&&style.perspective==="none"&&style.filter==="none"&&style.backdropFilter==="none"&&style.writingMode==="horizontal-tb"&&style.direction==="ltr"&&style.contain==="none"&&style.containerType==="normal"&&style.contentVisibility==="visible"&&style.willChange==="auto";
        const plainCoordinates=plain(css)&&nodes.every(el=>plain(getComputedStyle(el)));
        const owner=getComputedStyle(node);
        const knownContainingBlock=css.position==="fixed"||(css.position==="absolute"&&owner.position!=="static"&&["block","flex","grid","inline-block","inline-flex","inline-grid","flow-root"].includes(owner.display)&&node.getClientRects().length===1);
        const logicalCoordinates=css.insetInlineStart===css.left&&css.insetInlineEnd===css.right&&css.insetBlockStart===css.top&&css.insetBlockEnd===css.bottom;
        let provenGeometry=false;
        if(knownContainingBlock&&plainCoordinates&&zeroMargins&&logicalCoordinates&&css.boxShadow==="none"){
          const number=value=>/^-?[\d.]+px$/.test(value)?parseFloat(value):null;
          let width=number(css.width),height=number(css.height);
          if(width!==null&&height!==null){
            if(css.boxSizing!=="border-box"){width+=[css.paddingLeft,css.paddingRight,css.borderLeftWidth,css.borderRightWidth].reduce((sum,v)=>sum+parseFloat(v),0);height+=[css.paddingTop,css.paddingBottom,css.borderTopWidth,css.borderBottomWidth].reduce((sum,v)=>sum+parseFloat(v),0);}
            const rect=node.getBoundingClientRect(),base=getComputedStyle(node),fixed=css.position==="fixed";
            const left=fixed?0:rect.left+parseFloat(base.borderLeftWidth)-node.scrollLeft,top=fixed?0:rect.top+parseFloat(base.borderTopWidth)-node.scrollTop,availableWidth=fixed?innerWidth:node.clientWidth,availableHeight=fixed?innerHeight:node.clientHeight;
            const x=number(css.left)!==null?left+number(css.left):number(css.right)!==null?left+availableWidth-number(css.right)-width:null;
            const y=number(css.top)!==null?top+number(css.top):number(css.bottom)!==null?top+availableHeight-number(css.bottom)-height:null;
            const box=target.getBoundingClientRect();
            provenGeometry=x!==null&&y!==null;
            if(provenGeometry){
              // A positive-offset outline occupies a ring outside the border
              // box. Test its paint and immediately adjacent surfaces, rather
              // than treating an inset indicator as paint over the outline.
              // Never use this shortcut for unproven geometry or clipping.
              if(focusOutside){
                const targetStyle=getComputedStyle(target),offset=parseFloat(targetStyle.outlineOffset),ring=parseFloat(targetStyle.outlineWidth);
                const clearOverflow=css.overflowX==="visible"&&css.overflowY==="visible"&&nodes.every(el=>{const style=getComputedStyle(el);return style.overflowX==="visible"&&style.overflowY==="visible";});
                if(clearOverflow&&Number.isFinite(offset)&&Number.isFinite(ring)){
                  const outer=offset+ring+1;
                  if(x+width<box.left-outer||x>box.right+outer||y+height<box.top-outer||y>box.bottom+outer)continue;
                  // Restrict the new interior proof to the actual pseudo owner.
                  // Ancestor pseudo/containing-block paint stays conservative.
                  // Rounded outlines can bend inside the border rectangle.
                  // Only a proven zero radius on both axes of every corner
                  // permits this rectangular interior proof.
                  const square=["borderTopLeftRadius","borderTopRightRadius","borderBottomRightRadius","borderBottomLeftRadius"].every(key=>targetStyle[key].split(/\s+/).every(value=>/^0(?:px|%)$/.test(value)));
                  const inner=offset-1;
                  if(square&&node===target&&inner>=0&&x>=box.left-inner&&y>=box.top-inner&&x+width<=box.right+inner&&y+height<=box.bottom+inner)continue;
                }
              }else if(x+width<box.left-1||x>box.right+1||y+height<box.top-1||y>box.bottom+1)continue;
            }
          }
        }
        if(css.backgroundImage!=="none"||css.boxShadow!=="none"){unknown=true;continue;}
        const paints=[parse(css.backgroundColor)];
        for(const side of ["Top","Right","Bottom","Left"])if(parseFloat(css["border"+side+"Width"])>0&&!["none","hidden"].includes(css["border"+side+"Style"]))paints.push(parse(css["border"+side+"Color"]));
        if(paints.some(color=>color&&color[3]>0)&&!provenGeometry){unknown=true;continue;}
        for(const color of paints)if(color&&color[3]>0)colors.push([...color.slice(0,3),color[3]*Number(css.opacity)*ancestorOpacity]);
      }
    }
    return {colors,unknown};
  };
  // This proves only a finite CSS frame. It makes no passivity claim: a
  // listener-owned target still satisfies this local contrast obligation when
  // all four actual sides and their surfaces are supported. UA paint does not.
  const plainBoundary=(el,css,nodes,sides)=>{
    if(sides.length!==4||el.getClientRects().length!==1)return false;
    if(el instanceof HTMLSelectElement&&css.appearance!=="none")return false;
    if(el instanceof HTMLFieldSetElement&&[...el.children].some(node=>node.tagName==="LEGEND"&&visible(node)))return false;
    if(sides.some(side=>css["border"+side+"Style"]!=="solid"))return false;
    if(["TopLeft","TopRight","BottomLeft","BottomRight"].some(corner=>css["border"+corner+"Radius"].split(/\s+/).some(value=>!/^0(?:px|%)$/.test(value))))return false;
    for(const node of nodes){
      const style=getComputedStyle(node);
      if(style.transform!=="none"||style.translate!=="none"||style.rotate!=="none"||style.scale!=="none"||style.offsetPath!=="none"||!["1","normal"].includes(style.zoom)||style.filter!=="none"||style.backdropFilter!=="none"||style.perspective!=="none"||style.clip!=="auto"||style.clipPath!=="none"||style.maskImage!=="none"||style.mixBlendMode!=="normal"||style.borderImageSource!=="none"||style.boxShadow!=="none"||style.textShadow!=="none"||(style.outlineStyle!=="none"&&parseFloat(style.outlineOffset)<0)||style.overflowX!=="visible"||style.overflowY!=="visible")return false;
    }
    const box=el.getBoundingClientRect(),inner={left:box.left+parseFloat(css.borderLeftWidth),right:box.right-parseFloat(css.borderRightWidth),top:box.top+parseFloat(css.borderTopWidth),bottom:box.bottom-parseFloat(css.borderBottomWidth)};
    if(inner.left>=inner.right||inner.top>=inner.bottom)return false;
    // Reject potential DOM occluders; transparency is deliberately not inferred.
    for(const other of document.querySelectorAll("body *")){
      if(nodes.includes(other)||!visible(other))continue;
      const style=getComputedStyle(other);
      // Extents outside a box (including descendant ink) are not modeled by
      // this finite positive. A remote shadow is not proven disjoint merely
      // because its owner's box is disjoint.
      if(style.boxShadow!=="none"||style.textShadow!=="none"||style.filter!=="none"||style.backdropFilter!=="none"||style.outlineStyle!=="none"||style.borderImageSource!=="none"||style.transform!=="none"||style.translate!=="none"||style.rotate!=="none"||style.scale!=="none"||other.closest("svg"))return false;
      for(const pseudo of ["::before","::after"]){const paint=getComputedStyle(other,pseudo);if(!["none","normal"].includes(paint.content)&&paint.display!=="none"&&paint.visibility==="visible"&&Number(paint.opacity)>0)return false;}
      // Ordinary glyph ink can overflow a disjoint element box. This finite
      // proof has no glyph-ink extent model, so that box cannot justify pruning.
      if([...other.childNodes].some(node=>node.nodeType===Node.TEXT_NODE&&node.textContent.trim()))return false;
      for(const rect of other.getClientRects()){
        if(rect.right<=box.left||rect.left>=box.right||rect.bottom<=box.top||rect.top>=box.bottom)continue;
        if(el.contains(other)&&rect.left>=inner.left&&rect.right<=inner.right&&rect.top>=inner.top&&rect.bottom<=inner.bottom)continue;
        return false;
      }
    }
    return true;
  };
  const found=[];let checked=0;
  for(const el of document.querySelectorAll(scope)){
    if((!nonText&&el.closest("svg,[aria-hidden=true]"))||!visible(el))continue;
    const css=getComputedStyle(el),nodes=chain(el);let paints=[];
    if(nonText){
      if(el.matches("[data-state-mark],.state-mark,.stateMark")){
        const fill=parse(css.backgroundColor);
        paints.push(["stateMark",fill&&fill[3]>0?fill:(el.closest("svg")?parse(css.fill)||parse(css.color):parse(css.color)),3,!!(fill&&fill[3]>0)]);
      }
      if(el.matches("input:not([type=hidden]),select,textarea,fieldset,[data-field],[data-segment],.segment,.segmented,[role=tab]")){
        // :disabled constrains native activation, not arbitrary author handlers.
        // Its interaction ownership is unknown without a reviewed producer proof.
        const inactiveNativeSelect=el instanceof HTMLSelectElement&&el.matches(":disabled")&&css.appearance==="auto"&&!el.hasAttribute("role")&&!activeOwner(el,true);
        const sides=["Top","Right","Bottom","Left"].filter(side=>parseFloat(css["border"+side+"Width"])>0&&!["none","hidden"].includes(css["border"+side+"Style"]));
        // CSS border declarations do not describe UA checkbox/radio paint.
        // Keep this unsupported case explicit, including when author borders
        // exist; proving native ink requires a separate actual-paint model.
        const nativeCheck=el instanceof HTMLInputElement&&["checkbox","radio"].includes(el.type)&&css.appearance!=="none";
        const cssFrame=!nativeCheck&&plainBoundary(el,css,nodes,sides),certified=certificate?.(el);
        if(nativeCheck)found.push([describe(el),"unresolved native control paint"]);
        else if(!cssFrame&&inactiveNativeSelect)found.push([describe(el),"unresolved inactive native select interaction ownership"]);
        else if(!certified&&!cssFrame&&el instanceof HTMLFieldSetElement&&!activeOwner(el))found.push([describe(el),"unresolved native grouping interaction ownership"]);
        else if(!cssFrame&&el instanceof HTMLOutputElement&&el.hasAttribute('data-field')&&quietTree(el))found.push([describe(el),"unresolved native readout interaction ownership"]);
        // A generic DIV/SPAN has no native readout contract. An apparently
        // passive DOM cannot disprove addEventListener-only widget behavior.
        // Only exact source-bound Kit constructor identities can waive this
        // applicability check; all other copied/unknown DOM remains open.
        else if(!certified&&!cssFrame&&el.matches("div[data-field],span[data-field]")&&quietTree(el))found.push([describe(el),"unresolved data-field control semantics"]);
        else if(!certified&&!sides.length)found.push([describe(el),"missing field/segment boundary"]);
        paints.push(...sides.map(side=>["border"+side,parse(css["border"+side+"Color"]),3]));
      }
      if(el.matches(":focus-visible")){
        if(css.outlineStyle==="none"||parseFloat(css.outlineWidth)<2)found.push([describe(el),"missing focus ring"]);
        else {
          // Top-layer backdrop paint is not part of the DOM ancestor stack.
          // Do not certify a ring crossing it using the ordinary page surface.
          const modal=el.closest("dialog:modal"),extent=parseFloat(css.outlineWidth)+parseFloat(css.outlineOffset);
          const box=el.getBoundingClientRect(),bounds=modal?.getBoundingClientRect();
          let backdropUnknown=false;
          if(bounds){
            const surface=getComputedStyle(modal),fill=parse(surface.backgroundColor);
            const round=["top-left","top-right","bottom-left","bottom-right"].every(corner=>{
              const property="corner-"+corner+"-shape",value=surface.getPropertyValue(property).trim();
              return value==="round"||(!value&&!CSS.supports(property,"round"));
            });
            const plain=style=>style.transform==="none"&&style.translate==="none"&&style.rotate==="none"&&style.scale==="none"&&style.offsetPath==="none"&&["1","normal"].includes(style.zoom)&&style.perspective==="none"&&style.filter==="none"&&style.backdropFilter==="none"&&style.clip==="auto"&&style.clipPath==="none"&&style.maskImage==="none"&&style.mixBlendMode==="normal"&&Number(style.opacity)===1;
            const ring={left:box.left-extent,top:box.top-extent,right:box.right+extent,bottom:box.bottom+extent};
            backdropUnknown=!round||!Number.isFinite(extent)||nodes.some(node=>!plain(getComputedStyle(node)))||!fill||fill[3]!==1||surface.backgroundImage!=="none"||surface.backgroundClip!=="border-box"||ring.left<bounds.left||ring.top<bounds.top||ring.right>bounds.right||ring.bottom>bounds.bottom;
            if(el!==modal){
              const corners=[["TopLeft",false,false],["TopRight",true,false],["BottomLeft",false,true],["BottomRight",true,true]].map(([corner,right,bottom])=>{
                const parts=surface["border"+corner+"Radius"].trim().split(/\s+/);
                if(parts.some(value=>!/^\d+(?:\.\d+)?px$/.test(value)))return null;
                const x=parseFloat(parts[0]),y=parseFloat(parts[1]||parts[0]);
                if((x===0)!==(y===0))return null;
                return {x,y,right,bottom};
              });
              if(corners.some(corner=>!corner))backdropUnknown=true;
              else{
                // CSS fits overlapping corner radii by one common factor.
                const size=(a,b,axis,limit)=>corners[a][axis]+corners[b][axis]>0?limit/(corners[a][axis]+corners[b][axis]):1;
                const factor=Math.min(1,size(0,1,"x",bounds.width),size(2,3,"x",bounds.width),size(0,2,"y",bounds.height),size(1,3,"y",bounds.height));
                // Rounded rectangles are convex: all four bounding corners
                // inside their fitted ellipses prove the whole ring rectangle.
                for(const corner of corners){
                  const x=corner.x*factor,y=corner.y*factor;if(!x||!y)continue;
                  const dx=corner.right?ring.right-(bounds.right-x):bounds.left+x-ring.left;
                  const dy=corner.bottom?ring.bottom-(bounds.bottom-y):bounds.top+y-ring.top;
                  if(dx>0&&dy>0&&((dx/x)**2+(dy/y)**2)>1)backdropUnknown=true;
                }
              }
            }
          }
          if(backdropUnknown)
            found.push([describe(el),"focus","unresolved native modal backdrop"]);
          else paints.push(["focus",parse(css.outlineColor),3,false,parseFloat(css.outlineOffset)>0]);
        }
      }
    }else{
      if(![...el.childNodes].some(n=>n.nodeType===3&&n.textContent.trim()))continue;
      const size=parseFloat(css.fontSize),large=size>=24||(size>=18.66&&Number(css.fontWeight)>=700);
      paints=[[el.textContent.trim().slice(0,30),parse(css.color),large?3:4.5]];
    }
    for(const [kind,color,min,outerOnly=false,outside=false] of paints){
      checked++;
      const painted=color?render(nodes,outerOnly?null:color,outside):[];
      if(!color||painted.some(pair=>pair.unknown)){found.push([describe(el),kind,"unresolved paint/background"]);continue;}
      const values=outerOnly?[]:painted.map(pair=>ratio(pair.ink,pair.surface));
      const pseudos=pseudoPaints(nodes,el,kind==="focus"&&outside);
      if(pseudos.unknown){found.push([describe(el),kind,"unresolved overlapping pseudo paint"]);continue;}
      for(const overlay of pseudos.colors)for(const pair of painted){const surface=blend(overlay,pair.surface);values.push(ratio(pair.ink,surface),ratio(blend(overlay,pair.ink),surface));}
      if(!outerOnly&&nodes.some(node=>localPaints(node).continuous)){
        const inkL=painted.map(pair=>lum(pair.ink)),baseL=painted.map(pair=>lum(pair.surface));
        const a=[Math.min(...inkL),Math.max(...inkL)],b=[Math.min(...baseL),Math.max(...baseL)];
        values.push(a[0]<=b[1]&&b[0]<=a[1]?1:a[0]>b[1]?(a[0]+.05)/(b[1]+.05):(b[0]+.05)/(a[1]+.05));
      }
      if(nonText&&el.parentElement){
        const outer=render(nodes.slice(0,-1));
        if(outer.some(pair=>pair.unknown))found.push([describe(el),kind,"unresolved surrounding background"]);
        else values.push(...painted.flatMap(pair=>outer.map(base=>ratio(pair.ink,base.surface))));
      }
      const worst=Math.min(...values);if(worst<min)found.push([describe(el),kind,Math.round(worst*100)/100]);
    }
  }
  if(!nonText)window.__contrastChecked=checked;
  return found;
}

async function auditNonText(page,scope="body *") {return page.evaluate(paintAudit,{scope,nonText:true,certificate:require("./visual-native-certificate").verifier(page)});}

// RC5 state cue audit for the functional suites: visible text or a named
// symbol per [data-state] element and a visible reason per disabled control.
// The conservative paint-proof model (auditStateCues) stays with the visual
// suite: it needs a frozen clock and leaves app-shell pages unresolved.
async function auditStateCueText(page) {
  return page.evaluate(()=>{
    const found=[],visible=el=>el.checkVisibility()&&el.getBoundingClientRect().width>0;
    const text=el=>el&&visible(el)?el.innerText.trim():"";
    const describe=el=>el.id||el.getAttribute("data-visual-id")||el.tagName.toLowerCase()+"."+[...el.classList].join(".");
    for(const el of document.querySelectorAll("[data-state]"))if(visible(el)){
      const symbols=[...el.querySelectorAll("[data-state-cue],svg,[role=img]")].filter(visible);
      const cue=text(el)||symbols.map(node=>node.getAttribute("aria-label")||node.textContent.trim()).join("");
      if(!cue)found.push([describe(el),"state has no visible text or named symbol"]);
    }
    for(const el of document.querySelectorAll(":disabled,[aria-disabled=true]"))if(visible(el)){
      const ids=(el.getAttribute("aria-describedby")||"").split(/\s+/).filter(Boolean);
      const described=ids.some(id=>(document.getElementById(id)?.textContent||"").trim());
      const inline=[...el.querySelectorAll("[data-disabled-reason],.disabled-reason")].some(node=>text(node));
      // A control's own action label is not a reason why that action is disabled.
      if(!described&&!inline)found.push([describe(el),"disabled control has no visible reason"]);
    }
    return found;
  });
}

// RC5 structure-snapshot roles (877d502 visual.js structureSnapshot), passed
// as evidence by functional suites so their artifacts never run the model.
async function stateCueTextRoles(page) {
  return page.evaluate(()=>{
    const visible=el=>el.checkVisibility()&&el.getBoundingClientRect().width>0;
    const describe=el=>{
      if(el.id)return "#"+el.id;
      if(el.hasAttribute("data-slot"))return el.getAttribute("data-slot");
      if(el.hasAttribute("data-visual-id"))return el.getAttribute("data-visual-id");
      const parts=[];for(let n=el;n&&n!==document.body;n=n.parentElement)parts.unshift(n.tagName.toLowerCase()+":nth-child("+(n.parentElement?[...n.parentElement.children].indexOf(n)+1:1)+")");return parts.join(">");
    };
    const roles=[...document.querySelectorAll("[data-state]")].filter(visible).map(el=>{const css=getComputedStyle(el);return {id:describe(el),state:el.dataset.state,color:css.color,background:css.backgroundColor,image:css.backgroundImage,cue:el.innerText.trim()+[...el.querySelectorAll("[data-state-cue],svg,[role=img]")].filter(visible).map(node=>node.getAttribute("aria-label")||node.textContent.trim()).join("")};});
    return roles;
  });
}

async function auditStateCues(page,evidence) {
  return (evidence||await require("./visual-state-cues").extract(page)).findings;
}

async function auditOverlap(page) {
  return page.evaluate(()=>{
    const protectedNodes=new Set(document.querySelectorAll('[data-slot="readiness"],[data-slot="measurement-gate"],[data-slot="action-bar"],.readiness-hero,.action-bar'));
    const found=[],visible=el=>el.checkVisibility()&&el.getBoundingClientRect().width>0;
    // Native modal dialogs make the rest of the document implicitly inert.
    // An open/modeless or aria-modal element does not establish this ownership.
    // Inspect open shadow roots too; multiple modal/top-layer owners remain
    // ambiguous and keep the ordinary conservative geometric audit.
    const roots=[document],modals=[],popovers=[];
    for(let index=0;index<roots.length;index++){
      const tree=roots[index];modals.push(...tree.querySelectorAll(":modal"));popovers.push(...tree.querySelectorAll(":popover-open"));
      for(const el of tree.querySelectorAll("*"))if(el.shadowRoot)roots.push(el.shadowRoot);
    }
    const candidate=modals.length===1?modals[0]:null;
    const shadowOwnership=modals.some(dialog=>dialog.getRootNode()!==document||roots.slice(1).some(tree=>dialog.contains(tree.host)));
    if(shadowOwnership)found.push(["dialog","unresolved shadow modal ownership"]);
    const modal=!shadowOwnership&&candidate instanceof HTMLDialogElement&&candidate.open&&visible(candidate)&&!candidate.closest("[inert]")&&!popovers.length?candidate:null;
    // Protect actual modal controls as well as explicitly marked slots. Keeping
    // these targets when ownership is ambiguous avoids a blanket modal pass.
    for(const dialog of modals)if(dialog instanceof HTMLDialogElement)for(const control of dialog.querySelectorAll('button,a[href],input:not([type="hidden"]),select,textarea,summary,[role="button"],[tabindex]:not([tabindex="-1"])'))protectedNodes.add(control);
    for(const el of document.querySelectorAll("body *")){
      if(modal&&!modal.contains(el))continue;
      if(!visible(el)||!["fixed","absolute"].includes(getComputedStyle(el).position))continue;
      const a=el.getBoundingClientRect();
      for(const target of protectedNodes){
        if(modal&&!modal.contains(target))continue;
        if(el===target||el.contains(target)||target.contains(el)||!visible(target))continue;
        const b=target.getBoundingClientRect();
        if(Math.min(a.right,b.right)-Math.max(a.left,b.left)>.5&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>.5)found.push([el.id||el.className,target.id||target.getAttribute("data-slot")||target.className]);
      }
    }
    return found;
  });
}

// Everything a screen owns, including the shell action footer.
const SCREEN_SCOPE="#app-main *,dialog[open] *,.shell-bottom *";

// Redesign audits (#109). Every screen suite calls auditDisabledReason and auditMinFontSize;
// auditLocaleText, auditSinglePrimary and auditStateForm are used where their subject exists.
// Each returns a list of findings; an empty list passes.

// More than one visible primary action outside dialogs, or inside one open dialog.
async function auditSinglePrimary(page,scope="#app-main,.shell-bottom") {
  return page.evaluate(scope=>{
    const describe=el=>el.tagName.toLowerCase()+(el.id?"#"+el.id:"")+[...el.classList].map(name=>"."+name).join("");
    const visible=el=>el.checkVisibility()&&el.getBoundingClientRect().width>0,found=[];
    const primaries=root=>[...root.querySelectorAll(".btn.primary,.kit-button.primary")].filter(visible);
    const report=list=>list.slice(1).forEach(el=>found.push([describe(el),el.innerText.trim().slice(0,30)]));
    report([...new Set([...document.querySelectorAll(scope)].flatMap(primaries))].filter(el=>!el.closest("dialog")));
    for(const dialog of document.querySelectorAll("dialog[open]"))report(primaries(dialog));
    return found;
  },scope);
}

// Visible text below the secondary-text floor (13 px) or body text below 14 px. Exactly the
// section label and the badge may use 12 px (canvas exception, ruling R-7); not configurable.
async function auditMinFontSize(page,{scope=SCREEN_SCOPE,min=13,body=14}={}) {
  return page.evaluate(({scope,min,body})=>{
    const describe=el=>el.tagName.toLowerCase()+(el.id?"#"+el.id:"")+[...el.classList].map(name=>"."+name).join("");
    const found=[],micro=".kit-section-label,.kit-badge",prose="p,li,dd,td,.kit-list-row b,.kit-disclosure summary b,.kit-field>span",nodes=document.querySelectorAll(scope);
    if(!nodes.length)throw Error("audit scope matched nothing: "+scope);
    for(const el of nodes){
      if(el.closest("svg")||!el.checkVisibility()||el.getBoundingClientRect().width<=0)continue;
      const text=[...el.childNodes].filter(node=>node.nodeType===3).map(node=>node.textContent).join("").trim();
      if(!text)continue;
      // an inline run belongs to its containing block: it may not be smaller than running text there
      const inline=getComputedStyle(el).display.startsWith("inline");let block=el.parentElement;while(inline&&block&&getComputedStyle(block).display.startsWith("inline"))block=block.parentElement;
      const size=parseFloat(getComputedStyle(el).fontSize),floor=el.closest(micro)?12:el.matches(prose)||(inline&&block&&(block.matches(prose)||parseFloat(getComputedStyle(block).fontSize)>=body))?body:min;
      if(size<floor)found.push([describe(el),text.slice(0,30),size]);
    }
    return found;
  },{scope,min,body});
}

// A state-form container carries one state word (semibold), one cause and at most one visible action.
async function auditStateForm(page,selector="[data-state-form]") {
  return page.evaluate(selector=>{
    const describe=el=>el.tagName.toLowerCase()+(el.id?"#"+el.id:"")+[...el.classList].map(name=>"."+name).join("");
    const visible=el=>el.checkVisibility()&&el.getBoundingClientRect().width>0,found=[];
    for(const form of document.querySelectorAll(selector)){
      const parts=name=>[...form.querySelectorAll('[data-part="'+name+'"]')].filter(el=>visible(el)&&el.innerText.trim());
      const state=parts("state"),cause=parts("cause"),actions=[...form.querySelectorAll("button,a[href]")].filter(visible);
      if(state.length!==1)found.push([describe(form),"needs exactly one state word, has "+state.length]);
      else if(Number(getComputedStyle(state[0]).fontWeight)<600)found.push([describe(form),"state word is not semibold"]);
      if(cause.length!==1)found.push([describe(form),"needs exactly one cause, has "+cause.length]);
      if(actions.length>1)found.push([describe(form),"has "+actions.length+" visible actions"]);
    }
    return found;
  },selector);
}

// German pages must not show an English decimal point or a 12-hour clock (R-9 A1). User data is
// exempt when an ancestor carries data-locale-exempt; inputs, code and pre are never inspected.
async function auditLocaleText(page,language,scope=SCREEN_SCOPE) {
  if(language!=="de")return [];
  return page.evaluate(scope=>{
    const describe=el=>el.tagName.toLowerCase()+(el.id?"#"+el.id:"")+[...el.classList].map(name=>"."+name).join("");
    const found=[],decimal=/(?<![\d.])\d*\.\d+(?!\.\d|\d)/,clock=/\b(AM|PM)\b/,skip="[data-locale-exempt],input,code,pre",inline=node=>getComputedStyle(node).display.startsWith("inline");
    // text of a block across its inline children (other blocks are judged on their own), without exempt or invisible subtrees
    const textOf=node=>[...node.childNodes].map(child=>child.nodeType===3?child.textContent:child.nodeType===1&&child.checkVisibility()?(child.matches(skip)?"":inline(child)?textOf(child):" "):"").join("");
    for(const el of document.querySelectorAll(scope)){
      if(inline(el)||el.closest(skip)||!el.checkVisibility()||el.getBoundingClientRect().width<=0)continue;
      const text=textOf(el);
      if(decimal.test(text)||clock.test(text))found.push([describe(el),text.trim().slice(0,40)]);
    }
    return found;
  },scope);
}

// A visible disabled control names its reason through aria-describedby pointing at visible text.
async function auditDisabledReason(page,scope=SCREEN_SCOPE) {
  return page.evaluate(scope=>{
    const describe=el=>el.tagName.toLowerCase()+(el.id?"#"+el.id:"")+[...el.classList].map(name=>"."+name).join("");
    const visible=el=>el.checkVisibility({opacityProperty:true,visibilityProperty:true})&&el.getBoundingClientRect().width>0,found=[],nodes=document.querySelectorAll(scope);
    if(!nodes.length)throw Error("audit scope matched nothing: "+scope);
    for(const el of nodes){
      if(!el.matches('button:disabled,[aria-disabled="true"],input:disabled,select:disabled,textarea:disabled')||!el.checkVisibility()||el.getBoundingClientRect().width<=0)continue;
      const ids=(el.getAttribute("aria-describedby")||"").split(/\s+/).filter(Boolean);
      const reason=ids.some(id=>{const target=document.getElementById(id);return target&&visible(target)&&target.innerText.trim();});
      if(!reason)found.push([describe(el),(el.innerText||el.getAttribute("aria-label")||"").trim().slice(0,30)]);
    }
    return found;
  },scope);
}

// The jump bar scrolls the page (window); inside a scrollable sheet it would do nothing, so it never belongs in a dialog.
async function auditJumpPlacement(page) {
  return page.evaluate(()=>[...document.querySelectorAll("dialog .kit-jump")].map(node=>[node.className,"jump bar inside a dialog"]));
}

// rc31 fix round 1: text enlarged by a factor (every HTML text box scaled, as a phone's text-size setting does); factor 1 restores it.
const enlargeText=(page,factor)=>page.evaluate(factor=>{const nodes=[...document.querySelectorAll('body *')].filter(node=>!(node instanceof SVGElement)),marked=window.__rtkEnlarged||(window.__rtkEnlarged=new WeakSet());
 for(const node of nodes)if(marked.has(node)){node.style.fontSize='';node.style.lineHeight='';}
 const base=nodes.map(node=>{const style=getComputedStyle(node);return[parseFloat(style.fontSize),style.lineHeight];});
 nodes.forEach((node,i)=>{const [size,line]=base[i];marked.add(node);node.style.fontSize=size*factor+'px';if(/px$/.test(line))node.style.lineHeight=parseFloat(line)*factor+'px';});
 return new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));},factor);
module.exports = {enlargeText, auditJumpPlacement, auditNonText, auditStateCues, auditStateCueText, stateCueTextRoles, auditOverlap, MOBILE_WIDTHS, LANDSCAPE, CONTRAST_SCOPE, auditTargets, auditContrast, auditFocus, layoutAudit, assertLayout, auditSinglePrimary, auditMinFontSize, auditStateForm, auditLocaleText, auditDisabledReason};
