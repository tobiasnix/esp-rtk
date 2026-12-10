// SPDX-License-Identifier: AGPL-3.0-only
// Rendered visibility and color-independent geometry are separate obligations.
async function browserEvidence(){
  const visible=el=>!!el&&el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})&&el.getBoundingClientRect().width>0;
  const box=el=>{const r=el.getBoundingClientRect();return {x:r.x+scrollX,y:r.y+scrollY,width:r.width,height:r.height};};
  const rgba=value=>{const m=/^rgba?\(([^)]+)\)$/.exec(value);if(!m)return null;const v=m[1].split(',').map(Number);return v.length===3?[...v,1]:v.length===4?v:null;};
  const plain=el=>{
    for(let node=el;node;node=node.parentElement){const c=getComputedStyle(node);
      if(Number(c.opacity)!==1||c.filter!=='none'||c.backdropFilter!=='none'||c.mixBlendMode!=='normal'||c.clip!=='auto'||c.clipPath!=='none'||c.maskImage!=='none')return false;
    }return true;
  };
  const unclipped=(el,rect)=>{
    const a=rect||el.getBoundingClientRect();
    for(let node=el;node;node=node.parentElement){const c=getComputedStyle(node),b=node.getBoundingClientRect();
      if(c.clip!=='auto'||c.clipPath!=='none'||c.maskImage!=='none')return false;
      if(['hidden','clip','scroll','auto'].includes(c.overflowX)&&(a.left<b.left||a.right>b.right))return false;
      if(['hidden','clip','scroll','auto'].includes(c.overflowY)&&(a.top<b.top||a.bottom>b.bottom))return false;
    }return true;
  };
  // This finite model refuses possible overpaint, including same-owner pseudos.
  // Hit-testing alone cannot detect a pseudo covering only part of a glyph.
  const elements=[...document.querySelectorAll('*')];
  const intersects=(a,b)=>Math.min(a.right,b.right)>Math.max(a.left,b.left)&&Math.min(a.bottom,b.bottom)>Math.max(a.top,b.top);
  // display:none removes the entire subtree's boxes, including generated content.
  // Opacity, visibility and zero owner bounds cannot establish this for a pseudo.
  const nonrendering=el=>{for(let n=el;n;n=n.parentElement)if(getComputedStyle(n).display==='none')return true;return false;};
  const uncovered=(el,rects)=>{
    if(elements.some(n=>n.shadowRoot))return false;
    // The only native modal paints above its document. Its own descendants
    // can still cover the cue. Ambiguous top layers keep the whole document in scope.
    const foreground=modal&&modal.contains(el)&&!document.fullscreenElement?modal:document;
    for(const n of elements){
      if(!foreground.contains(n)||nonrendering(n))continue;
      const related=n===el||n.contains(el),inside=el.contains(n),r=n.getBoundingClientRect(),touches=rects.some(a=>intersects(a,r));
      for(const pseudo of ['::before','::after']){const c=getComputedStyle(n,pseudo);if(c.content!=='none'&&c.content!=='normal'&&c.display!=='none'&&(related||touches||['absolute','fixed'].includes(c.position)))return false;}
      if(!visible(n)||related||(inside&&el.localName==='svg'))continue;
      const c=getComputedStyle(n),paints=c.backgroundImage!=='none'||(rgba(c.backgroundColor)?.[3]||0)>0||c.boxShadow!=='none'||['Top','Right','Bottom','Left'].some(side=>parseFloat(c['border'+side+'Width'])>0)||['svg','img','canvas','video','iframe','object','embed','input','select','textarea','button'].includes(n.localName)||[...n.childNodes].some(t=>t.nodeType===Node.TEXT_NODE&&t.textContent.trim());
      if(paints&&(touches||c.boxShadow!=='none'))return false;
    }return true;
  };
  const describe=el=>{if(el.id)return '#'+el.id;if(el.hasAttribute('data-slot'))return el.getAttribute('data-slot');if(el.hasAttribute('data-visual-id'))return el.getAttribute('data-visual-id');const parts=[];for(let n=el;n&&n!==document.body;n=n.parentElement)parts.unshift(n.tagName.toLowerCase()+':nth-child('+(n.parentElement?[...n.parentElement.children].indexOf(n)+1:1)+')');return parts.join('>');};
  const auditName=el=>el.id||el.getAttribute('data-visual-id')||el.tagName.toLowerCase()+'.'+[...el.classList].join('.');
  const roots=[document],modals=[],popovers=[];
  for(let i=0;i<roots.length;i++){const root=roots[i];modals.push(...root.querySelectorAll(':modal'));popovers.push(...root.querySelectorAll(':popover-open'));for(const el of root.querySelectorAll('*'))if(el.shadowRoot)roots.push(el.shadowRoot);}
  const candidate=modals.length===1?modals[0]:null,shadow=modals.some(d=>d.getRootNode()!==document||roots.slice(1).some(tree=>d.contains(tree.host)));
  const modal=!shadow&&candidate instanceof HTMLDialogElement&&candidate.open&&visible(candidate)&&!candidate.closest('[inert]')&&!popovers.length?candidate:null;
  const active=el=>visible(el)&&(!modal||modal.contains(el));
  const subjects=[],texts=new Map(),svgs=new Map(),patterns=new Map();
  const add=subject=>{const id=subjects.length;subjects.push(subject);return id;};
  // Raw source text is a distinction only in the untransformed, unmasked model.
  // CSS casing is locale sensitive and may expand characters; JS case folding
  // cannot establish rendered equivalence. Formatting pseudos can inherit from
  // a block ancestor even when this text node belongs to an inline descendant.
  const literalText=el=>{
    for(let n=el;n;n=n.parentElement)for(const pseudo of [null,'::first-letter','::first-line']){
      const c=getComputedStyle(n,pseudo);if(c.textTransform!=='none'||c.webkitTextSecurity!=='none')return false;
    }return true;
  };
  // A glyph mask can be compared only when its paint has one known opaque
  // foreground. Active highlights/editing and formatting-pseudo paint outside
  // this finite model cannot establish a cross-state text distinction.
  const textForeground=el=>{
    const c=getComputedStyle(el),color=rgba(c.webkitTextFillColor);
    if(!color||color[3]!==1||!getSelection()?.isCollapsed||globalThis.CSS?.highlights?.size||location.hash.includes(':~:text=')||el.closest('[contenteditable],input,textarea'))return null;
    for(let n=el;n;n=n.parentElement)for(const pseudo of ['::first-letter','::first-line']){
      const p=getComputedStyle(n,pseudo);if(p.webkitTextFillColor!==c.webkitTextFillColor||p.textShadow!=='none'||parseFloat(p.webkitTextStrokeWidth)!==0)return null;
    }return color.slice(0,3);
  };
  const writing=el=>{
    if(!visible(el))return [];
    const refs=[],walker=document.createTreeWalker(el,NodeFilter.SHOW_TEXT);
    for(let node=walker.nextNode();node;node=walker.nextNode()){
      // Metadata may trim whitespace; paint ownership must not. A font can
      // paint a space, including a standalone node introduced by a DOM split.
      const parent=node.parentElement,piece=node.textContent.replace(/\s+/g,' ').trim();if(!node.textContent.length||nonrendering(parent))continue;
      if(!texts.has(node)){
        const range=document.createRange();range.selectNodeContents(node);const rects=[...range.getClientRects()].filter(r=>r.width>0&&r.height>0);
        const c=getComputedStyle(parent),color=rgba(c.color),supported=visible(parent)&&!parent.closest('svg')&&literalText(parent)&&plain(parent)&&uncovered(parent,rects)&&rects.length>0&&rects.every(r=>unclipped(parent,r))&&!!color&&color[3]===1&&c.textShadow==='none'&&parseFloat(c.webkitTextStrokeWidth)===0;
        const characters=[];for(let i=0;i<node.textContent.length;i++){if(/\s/.test(node.textContent[i]))continue;const character=document.createRange();character.setStart(node,i);character.setEnd(node,i+1);characters.push([...character.getClientRects()].map(r=>({x:r.x+scrollX,y:r.y+scrollY,width:r.width,height:r.height})));}
        texts.set(node,add({ownerBox:box(parent),foreground:textForeground(parent),characters,kind:'text',node:parent,rects:rects.map(r=>({x:r.x+scrollX,y:r.y+scrollY,width:r.width,height:r.height})),text:piece,status:supported?'pending':'unknown'}));
      }refs.push(texts.get(node));
    }return refs;
  };
  const geometry=async svg=>{
    const absent={status:'absent',signature:''};if(!visible(svg)||!svg.getBoundingClientRect().height)return absent;
    const unknown={status:'unknown',signature:''};if(!plain(svg)||!unclipped(svg)||!uncovered(svg,[svg.getBoundingClientRect()]))return unknown;
    const ignored=new Set(['metadata','title','desc']),allowed=new Set(['svg','g','path','circle','ellipse','rect','line','polyline','polygon']);
    const nodes=[svg,...svg.querySelectorAll('*')].filter(n=>!ignored.has(n.localName)&&!n.closest('metadata'));
    if(nodes.length>128||nodes.some(node=>(getComputedStyle(node).d||'').length>4096))return unknown;
    if(nodes.some(node=>{const c=getComputedStyle(node);return !allowed.has(node.localName)||c.transform!=='none'||c.translate!=='none'||c.rotate!=='none'||c.scale!=='none'||c.filter!=='none'||c.clip!=='auto'||c.clipPath!=='none'||c.maskImage!=='none'||Number(c.opacity)!==1;}))return unknown;
    const colors=[];for(const node of nodes){const c=getComputedStyle(node);for(const name of ['fill','stroke']){const color=rgba(c[name]),opacity=Number(c[name+'Opacity']);if(c[name]!=='none'&&(!color||(color[3]>0&&opacity>0&&(color[3]!==1||opacity!==1))))return unknown;if(color&&color[3]===1&&opacity===1)colors.push(color.slice(0,3));}}
    if(new Set(colors.map(c=>JSON.stringify(c))).size>1)return unknown;
    const rootCss=getComputedStyle(svg);if(rootCss.backgroundImage!=='none'||rgba(rootCss.backgroundColor)?.[3]!==0||rootCss.boxShadow!=='none'||['Top','Right','Bottom','Left'].some(side=>parseFloat(rootCss['border'+side+'Width'])>0)||rootCss.outlineStyle!=='none'||rootCss.overflowX!=='hidden'||rootCss.overflowY!=='hidden')return unknown;
    const clone=svg.cloneNode(true);for(const n of clone.querySelectorAll('metadata,title,desc'))n.remove();const copies=[clone,...clone.querySelectorAll('*')];if(copies.length!==nodes.length)return unknown;
    for(let i=0;i<nodes.length;i++){
      const node=nodes[i],copy=copies[i],c=getComputedStyle(node);copy.removeAttribute('class');copy.removeAttribute('style');
      copy.setAttribute('display',node.checkVisibility({checkOpacity:true,checkVisibilityCSS:true})?'inline':'none');
      if(node.localName==='path'){const d=/^path\("(.*)"\)$/.exec(c.d);copy.setAttribute('d',d?d[1]:'');}
      const properties={circle:['cx','cy','r'],ellipse:['cx','cy','rx','ry'],rect:['x','y','width','height','rx','ry']};
      for(const name of properties[node.localName]||[]){const value=c.getPropertyValue(name);if(value&&value!=='auto')copy.setAttribute(name,value);}
      for(const [attr,key]of [['stroke-width','strokeWidth'],['stroke-linecap','strokeLinecap'],['stroke-linejoin','strokeLinejoin'],['stroke-dasharray','strokeDasharray'],['stroke-dashoffset','strokeDashoffset'],['fill-rule','fillRule']])copy.setAttribute(attr,c[key]);
      for(const name of ['fill','stroke']){const color=rgba(c[name]),opacity=Number(c[name+'Opacity']);copy.setAttribute(name,color&&color[3]===1&&opacity===1?'black':'none');}
      copy.setAttribute('opacity','1');copy.setAttribute('fill-opacity','1');copy.setAttribute('stroke-opacity','1');
    }
    clone.setAttribute('xmlns','http://www.w3.org/2000/svg');clone.setAttribute('width','32');clone.setAttribute('height','32');
    const img=new Image();img.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(clone));try{await img.decode();}catch{return unknown;}
    const canvas=document.createElement('canvas');canvas.width=canvas.height=32;const ctx=canvas.getContext('2d');ctx.drawImage(img,0,0,32,32);const pixels=ctx.getImageData(0,0,32,32).data,bits=[];let ink=0;
    for(let i=3;i<pixels.length;i+=4){const bit=pixels[i]>0?1:0;bits.push(bit);ink+=bit;}return ink?{status:'pending',signature:'svg:'+bits.join(''),colors}:absent;
  };
  const symbol=async svg=>{if(!svgs.has(svg))svgs.set(svg,add({kind:'svg',node:svg,rects:[box(svg)],...await geometry(svg)}));return svgs.get(svg);};
  const pattern=el=>{
    if(patterns.has(el))return patterns.get(el);const c=getComputedStyle(el),image=c.backgroundImage;if(image==='none')return null;
    let status='unknown',signature='',colors=[];const m=/^repeating-linear-gradient\(([-\d.]+)deg, (.+)\)$/.exec(image),stops=m&&m[2].match(/rgba?\([^)]+\) [\d.]+px/g);
    if(m&&stops?.length===4&&stops.join(', ')===m[2]&&plain(el)&&unclipped(el)&&c.backgroundSize==='auto'&&c.backgroundPosition==='0% 0%'&&c.backgroundRepeat==='repeat'&&c.backgroundOrigin==='padding-box'&&c.backgroundClip==='border-box'&&c.backgroundAttachment==='scroll'&&c.backgroundBlendMode==='normal'){
      const parsed=stops.map(s=>{const at=s.lastIndexOf(' ');return {color:rgba(s.slice(0,at)),p:parseFloat(s.slice(at+1))};}),[a,b,d,e]=parsed,rect=box(el),grey=v=>v.slice(0,3).reduce((sum,n,i)=>sum+n*[.2126,.7152,.0722][i],0);
      if(parsed.every(s=>s.color&&s.color[3]===1)&&a.p===0&&b.p>0&&b.p===d.p&&e.p>d.p&&e.p<=Math.min(rect.width,rect.height)&&JSON.stringify(a.color)===JSON.stringify(b.color)&&JSON.stringify(d.color)===JSON.stringify(e.color)&&Math.abs(grey(a.color)-grey(d.color))>=2){status='pending';signature='hatch:'+((Number(m[1])%180+180)%180)+':'+b.p+':'+e.p;colors=[a.color.slice(0,3),d.color.slice(0,3)];}
    }const ref=add({kind:'pattern',node:el,rects:[box(el)],status,signature,colors});patterns.set(el,ref);return ref;
  };
  const roles=[],controls=[],findings=shadow?[['dialog','unresolved shadow modal ownership']]:[];
  for(const el of document.querySelectorAll('[data-state]'))if(active(el)){
    const refs=[];for(const svg of [el,...el.querySelectorAll('svg')].filter(n=>n.localName==='svg')){const ref=await symbol(svg);refs.push({ref,named:!!(svg.getAttribute('aria-label')||svg.querySelector('title')?.textContent||el.getAttribute('aria-label')||el.getAttribute('title')||'').trim()});}
    const c=getComputedStyle(el);roles.push({id:describe(el),auditName:auditName(el),state:el.dataset.state,color:c.color,background:c.backgroundColor,image:c.backgroundImage,textRefs:writing(el),symbols:refs,pattern:pattern(el)});
  }
  // describe() is a cross-state namespace, not a unique DOM identity. Never
  // allow a repeated slot/visual-id/id/path to overwrite another role's proof.
  const roleIds=new Set();for(const role of roles){if(!role.id||roleIds.has(role.id))throw Error('ambiguous state cue role identifier: '+JSON.stringify(role.id));roleIds.add(role.id);}
  for(const el of document.querySelectorAll(':disabled,[aria-disabled=true]'))if(active(el)&&el.localName!=='fieldset'){
    const ids=(el.getAttribute('aria-describedby')||'').split(/\s+/).filter(Boolean);
    controls.push({name:auditName(el),own:writing(el),reasons:ids.map(id=>document.getElementById(id)).filter(node=>node&&node!==el).map(writing).concat([...el.querySelectorAll('[data-disabled-reason],.disabled-reason')].map(writing))});
  }
  if(subjects.length>2000)throw Error('state cue paint subject limit exceeded');
  // Simultaneous isolation cannot attribute overlapping subjects independently.
  for(let i=0;i<subjects.length;i++)for(let j=0;j<i;j++)if(subjects[i].kind===subjects[j].kind&&subjects[i].node!==subjects[j].node&&subjects[i].status==='pending'&&subjects[j].status==='pending'&&subjects[i].rects.some(a=>subjects[j].rects.some(b=>Math.min(a.x+a.width,b.x+b.width)>Math.max(a.x,b.x)&&Math.min(a.y+a.height,b.y+b.height)>Math.max(a.y,b.y))))subjects[i].status=subjects[j].status='unknown';
  const styled=[...new Set(subjects.filter(s=>s.status==='pending').flatMap(s=>s.kind==='svg'?[s.node,...s.node.querySelectorAll('*')]:[s.node]))].map(node=>({node,style:node.getAttribute('style')}));
  const identities=[...document.querySelectorAll('*')],focused=document.activeElement,selection=getSelection(),selectionState=selection&&[selection.anchorNode,selection.anchorOffset,selection.focusNode,selection.focusOffset,selection.rangeCount];
  const stableSelection=()=>{const s=getSelection();return !selectionState?!s:!!s&&[s.anchorNode,s.anchorOffset,s.focusNode,s.focusOffset,s.rangeCount].every((value,i)=>value===selectionState[i]);};
  const fingerprint=()=>JSON.stringify([document.documentElement.outerHTML,[...document.styleSheets].map(sheet=>{try{return [...sheet.cssRules].map(rule=>rule.cssText);}catch{return sheet.href;}}),[...document.querySelectorAll('input,select,textarea')].map(node=>[node.value,node.checked,node.selectedIndex,node.disabled]),innerWidth,innerHeight,scrollX,scrollY,subjects.map(s=>{const css=getComputedStyle(s.node);return [s.node.getBoundingClientRect().toJSON(),...[...css].map(name=>css.getPropertyValue(name))];})]);
  if(identities.length>5000)throw Error('state cue DOM inspection exceeds supported limit');
  const cssom=()=>JSON.stringify([...document.styleSheets].map(sheet=>{try{return [...sheet.cssRules].map(rule=>rule.cssText);}catch{return sheet.href;}}));
  const initialCssom=cssom(),originalStyles=new Map(styled.map(s=>[s.node,s.style]));
  const intermediate=(kind,reference,refs)=>{
    const selected=refs&&new Set(refs),chosen=(s,i)=>s.status==='pending'&&s.kind===kind&&(!selected||selected.has(i));
    const current=[...document.querySelectorAll('*')];
    if(cssom()!==initialCssom||document.activeElement!==focused||!stableSelection()||(kind==='text'&&globalThis.CSS?.highlights?.size)||current.length!==identities.length||current.some((n,i)=>n!==identities[i]))return null;
    const expected=new Map(styled.map(s=>{const copy=s.node.cloneNode(false);if(s.style===null)copy.removeAttribute('style');else copy.setAttribute('style',s.style);return [s.node,copy];}));
    for(const s of subjects.filter(chosen)){for(const n of s.kind==='svg'?[s.node,...s.node.querySelectorAll('*')]:[s.node])expected.get(n).style.setProperty(kind==='svg'?'visibility':kind==='pattern'?'background-image':'-webkit-text-fill-color',kind==='svg'?'hidden':kind==='pattern'?'none':'transparent','important');}
    if(styled.some(s=>s.node.getAttribute('style')!==expected.get(s.node).getAttribute('style')))return null;
    const clone=document.documentElement.cloneNode(true),copies=[clone,...clone.querySelectorAll('*')];
    // Normalize only our exact inline suppression; unrelated DOM remains exact.
    for(let i=0;i<identities.length;i++)if(originalStyles.has(identities[i])){const style=originalStyles.get(identities[i]);if(style===null)copies[i].removeAttribute('style');else copies[i].setAttribute('style',style);}
    const allowed=new Set(subjects.filter(chosen).flatMap(s=>s.kind==='svg'?[s.node,...s.node.querySelectorAll('*')]:[s.node]));
    // CSSOM values are copied strings. Compare them in their original order
    // without retaining/serializing another complete value matrix. Still read
    // every current property after a mismatch; row lengths remain significant.
    const sameValue=(a,b)=>a===b||((typeof a!=='string'||typeof b!=='string')&&JSON.stringify([a])===JSON.stringify([b]));
    const svgMode=kind==='svg',textMode=kind==='text',patternMode=kind==='pattern';
    const rows=reference?null:[];let same=!reference||current.length===reference.rows.length;
    for(let i=0;i<current.length;i++){
      const n=current[i],rect=n.getBoundingClientRect().toJSON(),row=reference?reference.rows[i]:[rect];
      if(reference&&JSON.stringify(rect)!==JSON.stringify(row[0]))same=false;
      // No await or tree mutation occurs in this row: reuse only its pure
      // suppression ownership predicates, never any current style value.
      let svgAllowed,textAllowed,patternAllowed;
      const pseudos=[null,'::before','::after','::first-letter','::first-line',...(n===document.documentElement||n===document.body?['::-webkit-scrollbar','::-webkit-scrollbar-thumb','::-webkit-scrollbar-track','::-webkit-scrollbar-track-piece','::-webkit-scrollbar-corner','::-webkit-resizer','::-webkit-scrollbar-button']:[])];
      if(reference&&row.length!==pseudos.length+1)same=false;
      for(let j=0;j<pseudos.length;j++){
        const pseudo=pseudos[j],c=getComputedStyle(n,pseudo),values=reference?row[j+1]:[];
        // The CSSOM list is live. Read its length once in this synchronous
        // pass while still visiting every property in Chromium's order.
        const propertyCount=c.length;
        if(reference&&values?.length!==propertyCount)same=false;
        for(let k=0;k<propertyCount;k++){
          const name=c.item(k);
          const suppressed=(svgMode&&name==='visibility'&&(svgAllowed??=allowed.has(n)))||(textMode&&name==='-webkit-text-fill-color'&&(textAllowed??=[...allowed].some(a=>a.contains(n))))||(patternMode&&(name==='background-image'||name==='background')&&(patternAllowed??=allowed.has(n))&&pseudo===null);
          const value=c.getPropertyValue(name),intendedText=!textMode||name!=='-webkit-text-fill-color'||value==='rgba(0, 0, 0, 0)';
          const normalized=suppressed&&reference&&intendedText?reference.rows[i][j+1][k]:value;
          if(reference){if(!sameValue(normalized,values?.[k]))same=false;}else values.push(normalized);
        }
        if(!reference)row.push(values);
      }
      if(!reference)rows.push(row);
    }
    const snapshot={dom:clone.outerHTML,rows,viewport:[innerWidth,innerHeight,scrollX,scrollY],controls:[...document.querySelectorAll('input,select,textarea')].map(n=>[n.value,n.checked,n.selectedIndex,n.disabled])};
    // Keep JSON's numeric/null/undefined and key-order semantics for the small
    // non-style fields; only guaranteed string comparisons use direct equality.
    return reference?same&&snapshot.dom===reference.dom&&JSON.stringify(snapshot.viewport)===JSON.stringify(reference.viewport)&&JSON.stringify(snapshot.controls)===JSON.stringify(reference.controls):snapshot;
  };
  const intermediateBase=intermediate(null),verifyIntermediate=(kind,refs)=>intermediate(kind,intermediateBase,refs)===true;
  const original=fingerprint(),verify=()=>{const current=[...document.querySelectorAll('*')];return original===fingerprint()&&document.activeElement===focused&&stableSelection()&&current.length===identities.length&&current.every((node,index)=>node===identities[index]);};
  // Complete role captures require a bounded static document. Other native
  // paint/pseudo surfaces are not owned by text-fill suppression in this model.
  const textCaptureSupported=!modals.length&&!popovers.length&&document.fonts.status==='loaded'&&!document.getAnimations().some(a=>a.playState==='running')&&!elements.some(n=>{
    const c=getComputedStyle(n);
    if(['canvas','video','img','iframe','object','embed','animate','animatemotion','animatetransform','set'].includes(n.localName.toLowerCase())||c.backgroundImage.includes('url('))return true;
    if(!visible(n))return false;
    return ['input','textarea','select','details'].includes(n.localName)||n.isContentEditable||c.display.includes('list-item')||(c.columnCount!=='auto'&&c.columnCount!=='1')||c.columnWidth!=='auto'||(c.scrollMarkerGroup&&c.scrollMarkerGroup!=='none')||(n!==document.body&&n!==document.documentElement&&(['auto','scroll'].includes(c.overflowX)&&n.scrollWidth>n.clientWidth||['auto','scroll'].includes(c.overflowY)&&n.scrollHeight>n.clientHeight));
  });
  return {roles,controls,findings,subjects,styled,verify,verifyIntermediate,textCaptureSupported,viewport:{width:innerWidth,height:innerHeight,scrollX,scrollY},size:{width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight}};
}

async function extract(page){
  const started=Date.now(),deadline=started+20000,handle=await page.evaluateHandle(browserEvidence);let restored=false,screenshotCount=0;
  const remaining=()=>{const left=deadline-Date.now();if(left<=0)throw Error('state cue paint proof exceeded host deadline');return Math.min(left,5000);};
  const restore=()=>handle.evaluate(data=>{for(const {node,style}of data.styled)if(node.getAttribute('style')!==style){if(style===null)node.removeAttribute('style');else node.setAttribute('style',style);}});
  try{
    const model=await handle.evaluate(data=>({...data,subjects:data.subjects.map(({node,...subject})=>subject),styled:undefined,verify:undefined,verifyIntermediate:undefined}));
    const modes=[...new Set(model.subjects.filter(s=>s.status==='pending').map(s=>s.kind))],proofs=Array(model.subjects.length).fill(false),masks=Array(model.subjects.length).fill(''),textPaints=new Map(),isolation=[],auditRects=model.subjects.filter(s=>s.status==='pending').flatMap(s=>s.rects);
    if(modes.length){
      if(model.size.width*model.size.height>16000000)throw Error('state cue paint capture area exceeds supported limit');
      const capture=()=>{++screenshotCount;return page.screenshot({fullPage:true,timeout:remaining(),caret:'initial'});},baseline=await capture();
      // Decode and compare inside Chromium; raw raster evidence stays transient.
      for(const mode of modes){
        remaining();await handle.evaluate((data,kind)=>{for(const s of data.subjects)if(s.status==='pending'&&s.kind===kind){if(kind==='svg'){for(const n of [s.node,...s.node.querySelectorAll('*')])n.style.setProperty('visibility','hidden','important');}else if(kind==='pattern')s.node.style.setProperty('background-image','none','important');else s.node.style.setProperty('-webkit-text-fill-color','transparent','important');}},mode);
        let hidden,isolated;try{isolated=await handle.evaluate((data,kind)=>data.verifyIntermediate(kind),mode);hidden=await capture();isolated=isolated&&await handle.evaluate((data,kind)=>data.verifyIntermediate(kind),mode);}finally{await restore();}
        isolation.push({kind:mode,valid:isolated});
        if(!isolated){for(const s of model.subjects)if(s.status==='pending'&&s.kind===mode)s.status='unknown';continue;}
        const activeSubjects=model.subjects.map((s,ref)=>({...s,ref})).filter(s=>s.status==='pending'&&s.kind===mode);
        if(activeSubjects.reduce((sum,s)=>sum+s.rects.reduce((area,r)=>area+r.width*r.height,0),0)>64000000)throw Error('state cue paint region area exceeds supported limit');
        const changed=await page.evaluate(async({before,after,subjects,width})=>{
          const load=async src=>{const img=new Image();img.src='data:image/png;base64,'+src;await img.decode();const c=document.createElement('canvas');c.width=img.width;c.height=img.height;const ctx=c.getContext('2d',{willReadFrequently:true});ctx.drawImage(img,0,0);return {width:c.width,height:c.height,pixels:ctx.getImageData(0,0,c.width,c.height).data};};
          const [a,b]=await Promise.all([load(before),load(after)]);if(a.width!==b.width||a.height!==b.height)throw Error('cue isolation changed capture dimensions');const scale=a.width/width;
          // Glyph/shape proof needs foreground ink, not incidental border AA.
          // A hatch instead needs actual alternating runs of BOTH source bands.
          const lum=rgb=>rgb.map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;}).reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0),contrast=(x,y)=>(Math.max(lum(x),lum(y))+.05)/(Math.min(lum(x),lum(y))+.05);
          return subjects.map(s=>{let changed=0,pattern=false;const characterProof=(s.characters||[]).map(()=>false);const mask=Array(1024).fill(0);for(const r of s.rects)for(let y=Math.max(0,Math.floor(r.y*scale));y<Math.min(a.height,Math.ceil((r.y+r.height)*scale));y++){let last=-1,length=0;const bands=[];for(let x=Math.max(0,Math.floor(r.x*scale));x<Math.min(a.width,Math.ceil((r.x+r.width)*scale));x++){const at=(y*a.width+x)*4,ink=[...a.pixels.slice(at,at+3)],base=[...b.pixels.slice(at,at+3)],different=[0,1,2,3].some(i=>a.pixels[at+i]!==b.pixels[at+i]),color=s.colors?.findIndex(c=>c.every((v,i)=>v===ink[i]))??-1;
            const proved=different&&(s.kind==='pattern'?color>=0:contrast(ink,base)>=3&&(s.kind!=='svg'||color>=0));
            if(proved){for(let i=0;i<characterProof.length;i++)if(s.characters[i].some(r=>x/scale>=r.x&&x/scale<r.x+r.width&&y/scale>=r.y&&y/scale<r.y+r.height))characterProof[i]=true;changed++;const mx=Math.max(0,Math.min(31,Math.floor((x/scale-r.x)/r.width*32))),my=Math.max(0,Math.min(31,Math.floor((y/scale-r.y)/r.height*32)));mask[my*32+mx]=1;}
            const band=proved&&s.kind==='pattern'&&x>=(r.x+2)*scale&&x<(r.x+r.width-2)*scale&&y>=(r.y+2)*scale&&y<(r.y+r.height-2)*scale?color:-1;
            if(band===last)length++;else{if(last>=0&&length>=2)bands.push(last);last=band;length=1;}
          }if(last>=0&&length>=2)bands.push(last);if(bands.some((band,i)=>i>=2&&band===bands[i-2]&&band!==bands[i-1]))pattern=true;}
          return {ref:s.ref,changed:(s.kind==='pattern'&&!pattern)||(s.kind==='text'&&characterProof.some(proved=>!proved))?0:changed,mask:s.kind==='pattern'?'painted-repeated-bands':mask.join('')};});
        },{before:baseline.toString('base64'),after:hidden.toString('base64'),subjects:activeSubjects,width:model.size.width});
        for(const result of changed){proofs[result.ref]=result.changed>0;masks[result.ref]=result.mask;}
      }
      // Text distinctions use complete group-local causal captures. Sampling
      // individual DOM ranges could omit overhangs or fabricate a distinction
      // when equivalent glyphs come from different text-node partitions.
      const textGroups=model.roles.map(role=>({id:role.id,refs:role.textRefs,role})).concat(model.controls.flatMap((c,i)=>[{id:'control-own:'+i,refs:c.own},...c.reasons.map((refs,j)=>({id:'control-reason:'+i+':'+j,refs}))]));
      if(model.textCaptureSupported)for(const group of textGroups){
        const refs=group.refs,parts=refs.map(ref=>model.subjects[ref]);
        if(!refs.length||(group.role&&refs.some(ref=>model.roles.some(other=>other!==group.role&&other.textRefs.includes(ref))))||refs.some(ref=>model.subjects[ref].status!=='pending'||(model.subjects[ref].text&&!proofs[ref]))||parts.some(s=>!s.foreground)||parts.some(s=>JSON.stringify(s.foreground)!==JSON.stringify(parts[0].foreground)))continue;
        remaining();await handle.evaluate((data,refs)=>{for(const ref of refs)data.subjects[ref].node.style.setProperty('-webkit-text-fill-color','transparent','important');},refs);
        let hidden,isolated;try{isolated=await handle.evaluate((data,refs)=>data.verifyIntermediate('text',refs),refs);hidden=await capture();isolated=isolated&&await handle.evaluate((data,refs)=>data.verifyIntermediate('text',refs),refs);}finally{await restore();}
        isolation.push({kind:group.role?'text-role':'text-control',id:group.id,valid:isolated});
        const restoredFrame=await capture();
        const paint=await page.evaluate(async({before,after,restored,foreground,rects,owners,width,isolated})=>{
          if(!isolated)return null;
          const load=async src=>{const img=new Image();img.src='data:image/png;base64,'+src;await img.decode();const c=document.createElement('canvas');c.width=img.width;c.height=img.height;const ctx=c.getContext('2d',{willReadFrequently:true});ctx.drawImage(img,0,0);return {width:c.width,height:c.height,pixels:ctx.getImageData(0,0,c.width,c.height).data};};
          const [a,b,c]=await Promise.all([load(before),load(after),load(restored)]);
          if(a.width!==b.width||a.height!==b.height||a.width!==c.width||a.height!==c.height)return null;
          let background=null,uniform=true;const points=[],scale=a.width/width;
          const surface=at=>{const color=[...b.pixels.slice(at,at+3)];if(b.pixels[at+3]!==255)uniform=false;if(background===null)background=color;else if(color.some((v,i)=>v!==background[i]))uniform=false;};
          // Any residual glyph or other paint anywhere in an owner box makes
          // its suppressed surface unresolved, including out-of-range ink.
          if(owners.reduce((area,r)=>area+r.width*r.height,0)>64000000)return null;
          for(const r of owners)for(let y=Math.max(0,Math.floor(r.y*scale));y<Math.min(a.height,Math.ceil((r.y+r.height)*scale));y++)for(let x=Math.max(0,Math.floor(r.x*scale));x<Math.min(a.width,Math.ceil((r.x+r.width)*scale));x++)surface((y*a.width+x)*4);
          for(let at=0;at<a.pixels.length;at+=4){
            // The complete capture must restore, including any overhang. This
            // rejects unrelated raster drift rather than attributing it to ink.
            if([0,1,2,3].some(i=>a.pixels[at+i]!==c.pixels[at+i]))return null;
            if([0,1,2,3].some(i=>a.pixels[at+i]!==b.pixels[at+i])){const x=at/4%a.width,y=Math.floor(at/4/a.width);if(!owners.some(r=>x>=Math.floor(r.x*scale)&&x<Math.ceil((r.x+r.width)*scale)&&y>=Math.floor(r.y*scale)&&y<Math.ceil((r.y+r.height)*scale)))return null;surface(at);points.push(at/4);}
          }
          if(!uniform||!background||!points.length)return null;
          // Supported monochrome glyph coverage must use the declared opaque
          // fill over this one surface. Exact 8-bit alpha composites only; no
          // near-color tolerance or arbitrary RGB hash qualifies text geometry.
          const colors=new Set(Array.from({length:256},(_,alpha)=>foreground.map((v,i)=>Math.round((v*alpha+background[i]*(255-alpha))/255)).join(',')));
          let fullInk=false;for(const pixel of points){const at=pixel*4,color=[...a.pixels.slice(at,at+3)];if(a.pixels[at+3]!==255||!colors.has(color.join(',')))return null;if(color.every((v,i)=>v===foreground[i]))fullInk=true;}
          if(!fullInk)return null;
          let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
          for(const at of points){const x=at%a.width,y=Math.floor(at/a.width);left=Math.min(left,x);top=Math.min(top,y);right=Math.max(right,x);bottom=Math.max(bottom,y);}
          const inkWidth=right-left+1,inkHeight=bottom-top+1;
          // No RGB hash, downsampling, source/ref ordering or container bounds.
          const mask=inkWidth+'x'+inkHeight+':'+points.map(at=>(Math.floor(at/a.width)-top)*inkWidth+at%a.width-left).join(',');
          return {model:'exact-monochrome-role-ink-v1',foreground,background,scale,mask};
        },{before:baseline.toString('base64'),after:hidden.toString('base64'),restored:restoredFrame.toString('base64'),foreground:parts[0].foreground,rects:parts.flatMap(s=>s.rects),owners:[...new Map(parts.map(s=>[JSON.stringify(s.ownerBox),s.ownerBox])).values()],width:model.size.width,isolated});
        if(paint)textPaints.set(refs,paint);
      }
      const after=await capture();if(!baseline.equals(after)){
        // Strict equality covers every pixel used by the proof. Unrelated
        // border rerasterization outside these regions cannot establish ink.
        const stable=await page.evaluate(async({before,after,rects,width})=>{const load=async src=>{const img=new Image();img.src='data:image/png;base64,'+src;await img.decode();const c=document.createElement('canvas');c.width=img.width;c.height=img.height;const ctx=c.getContext('2d',{willReadFrequently:true});ctx.drawImage(img,0,0);return {width:c.width,height:c.height,pixels:ctx.getImageData(0,0,c.width,c.height).data};};const [a,b]=await Promise.all([load(before),load(after)]);if(a.width!==b.width||a.height!==b.height)return false;const scale=a.width/width;for(const r of rects)for(let y=Math.max(0,Math.floor(r.y*scale));y<Math.min(a.height,Math.ceil((r.y+r.height)*scale));y++)for(let x=Math.max(0,Math.floor(r.x*scale));x<Math.min(a.width,Math.ceil((r.x+r.width)*scale));x++){const at=(y*a.width+x)*4;if([0,1,2,3].some(i=>a.pixels[at+i]!==b.pixels[at+i]))return false;}return true;},{before:baseline.toString('base64'),after:after.toString('base64'),rects:auditRects,width:model.size.width});
        if(!stable)throw Error('state cue paint did not restore to identical audited pixels');
      }
    }
    await restore();restored=true;
    remaining();if(!await handle.evaluate(data=>data.verify()))throw Error('state cue isolation changed DOM, CSSOM, identity or geometry');
    const writing=refs=>{const words=refs.filter(ref=>model.subjects[ref].text);return words.every(ref=>model.subjects[ref].status==='pending'&&proofs[ref])?words.map(ref=>model.subjects[ref].text).join(' ').replace(/\s+/g,' ').trim():'';};
    const uncertain=refs=>refs.some(ref=>model.subjects[ref].status==='unknown');
    const findings=[...model.findings],roles=model.roles.map(role=>{
      // Keep supported canonical geometry even when its actual paint is absent:
      // recoloring the same shape from background to foreground is color-only.
      const text=writing(role.textRefs),textPaint=textPaints.get(role.textRefs)||null,refs=role.symbols.map(s=>s.ref).concat(role.pattern===null?[]:[role.pattern]),shapes=refs.filter(ref=>model.subjects[ref].status==='pending').map(ref=>model.subjects[ref].signature);
      const svgPaint=role.symbols.map(({ref})=>({colors:[...new Set((model.subjects[ref].colors||[]).map(c=>JSON.stringify(c)))].sort(),proved:model.subjects[ref].status==='pending'&&proofs[ref]}));
      const named=role.symbols.some(s=>s.named&&model.subjects[s.ref].status==='pending'&&proofs[s.ref]);if(!text&&!named)findings.push([role.auditName,'state has no visible text or named symbol']);
      return {id:role.id,state:role.state,color:role.color,background:role.background,image:role.image,cue:JSON.stringify({text,textPaint,shapes,svgPaint,paintMasks:refs.filter(ref=>model.subjects[ref].status==='pending'&&proofs[ref]).map(ref=>masks[ref]),unknown:uncertain(refs),textUnknown:!textPaint})};
    });
    // A reason must add proved glyph geometry to the control's own writing.
    // Unknown own paint is not an empty label; source spelling never suffices.
    for(const c of model.controls){const own=writing(c.own),a=textPaints.get(c.own);if(!c.reasons.some(refs=>{const reason=writing(refs),b=textPaints.get(refs);return reason&&reason!==own&&a&&b&&a.scale===b.scale&&JSON.stringify(a.foreground)===JSON.stringify(b.foreground)&&JSON.stringify(a.background)===JSON.stringify(b.background)&&a.mask!==b.mask;}))findings.push([c.name,'disabled control has no visible reason']);}
    return {roles,findings,paintProof:{subjects:model.subjects.length,screenshots:screenshotCount,controlText:model.controls.map(c=>({name:c.name,own:textPaints.get(c.own)||null,reasons:c.reasons.map(refs=>textPaints.get(refs)||null)})),capture:'full-page',stability:'exact-audited-regions',fingerprint:'DOM/CSSOM/viewport/identity/subject-style-and-geometry',intermediate:'all-element-and-pseudo-computed-style/geometry/DOM/CSSOM',isolation,regions:auditRects,restored:true,wallMs:Date.now()-started}};
  }finally{try{if(!restored)await restore();}finally{await handle.dispose();}}
}
module.exports={extract,browserEvidence,harnessFiles:['visual-state-cues.js','visual-state-cue-checks.js','visual-state-cue-paint-checks.js']};
