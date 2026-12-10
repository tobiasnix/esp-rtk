// SPDX-License-Identifier: AGPL-3.0-only
// Finite boundary eligibility checks; no product/reference approval.
const assert=require("assert"),fs=require("fs"),path=require("path"),audits=require("./audits");

async function interactionRegression(browser,artifacts){
  const page=await browser.newPage({viewport:{width:500,height:400}}),rows=[];
  const cases=[
    ...["output","fieldset"].map(tag=>({name:tag+"-listener-only-action",html:`<${tag} id="target" data-field>Open details</${tag}>`,listener:'#target'})),
    {name:'output-descendant-listener-only-action',html:'<output id="target" data-field><span id="action">Open details</span></output>',listener:'#action',click:'#action'},
    ...["output","fieldset"].map(tag=>({name:tag+"-custom-button-ancestor",html:`<div role="button" tabindex="0" onclick="document.body.dataset.activated='yes'"><${tag} id="target" data-field>Open details</${tag}></div>`})),
    {name:'disabled-select-pointerdown-action',html:`<select id="target" disabled onpointerdown="document.body.dataset.activated='yes'"><option>Open details</option></select>`},
    {name:'disabled-select-pointerdown-aria-expanded-action',html:`<select id="target" disabled aria-expanded="false" onpointerdown="document.body.dataset.activated='yes';this.setAttribute('aria-expanded','true')"><option>Open details</option></select>`},
    {name:'output-native-button-ancestor-control',html:`<button onclick="document.body.dataset.activated='yes'"><output id="target" data-field>Open details</output></button>`},
    {name:'disabled-select-listener-only-action',html:'<select id="target" disabled><option>Open details</option></select>',listener:'#target',event:'pointerdown'},
    {name:'output-delegated-listener-action',html:'<output id="target" data-field>Open details</output>',listener:'body'},
    {name:'fieldset-delegated-listener-action',html:'<fieldset id="target" data-field>Open details</fieldset>',listener:'body'},
    {name:'disabled-select-custom-ancestor',html:`<div role="button" tabindex="0" onpointerdown="document.body.dataset.activated='yes'"><select id="target" disabled><option>Open details</option></select></div>`},
    ...['output','fieldset','select'].flatMap(tag=>[
      ['role','role="button"'],['tabindex','tabindex="0"'],['aria','aria-expanded="false"'],['inline','onpointerdown="document.body.dataset.activated=\'yes\'"']
    ].map(([name,attributes])=>({name:tag+'-'+name+'-ancestor-is-active',
      html:`<div id="owner" ${attributes}>`+(tag==='select'?'<select id="target" disabled><option>Open details</option></select>':`<${tag} id="target" data-field>Open details</${tag}>`)+'</div>',
      listener:name==='inline'?null:'#owner',event:'pointerdown',explicitOwner:true})))
  ];
  try{
    for(const item of cases){
      await page.setContent('<style>body{margin:24px;background:white;color:black;font:18px sans-serif}#target{display:block;width:240px;min-height:60px;border:1px solid white;background:white;color:black;padding:0}fieldset{margin:0}button{background:white;border:0}*:focus{outline:none}</style>'+item.html);
      if(item.listener)await page.locator(item.listener).evaluate((node,event)=>node.addEventListener(event,()=>{document.body.dataset.activated='yes';}),item.event||'click');
      const before=await audits.auditNonText(page,'#target');
      assert(before.length,item.name+' must reject before activation');
      if(item.explicitOwner)assert(before.some(row=>row[1]==='borderTop'),item.name+' explicit owner keeps ordinary boundary audit');
      const box=await page.locator(item.click||'#target').boundingBox();
      await page.mouse.click(box.x+Math.min(25,box.width/2),box.y+Math.min(15,box.height/2));
      assert.equal(await page.locator('body').getAttribute('data-activated'),'yes',item.name+' actual mouse action executes');
      const after=await audits.auditNonText(page,'#target');
      assert(after.length,item.name+' must reject after activation');
      rows.push({case:item.name,before,after,actualMouseAction:true});
    }
  }finally{await page.close();}
  fs.writeFileSync(path.join(artifacts,'native-interaction-regression.json'),JSON.stringify({referenceEligible:false,passivityProofStatus:"pending: no reviewed producer/listener provenance",nativePositivesApproved:false,pendingNativePassivity:["fieldset grouping","output readout","inactive select"],rows},null,2)+'\n');
  console.log('native-interaction-regression='+rows.length);
  return rows;
}

// Exact native-e619 R1: the sibling box is disjoint, but ordinary overflowing
// U+2588 ink removes every pixel of the target's otherwise strong top border.
async function overflowInkRegression(browser,artifacts){
  const page=await browser.newPage({viewport:{width:390,height:300},deviceScaleFactor:1});
  try{
    await page.setContent('<style>html,body{margin:0;background:white;color:black}#target{position:absolute;left:50px;top:100px;display:block;box-sizing:border-box;width:240px;height:60px;border:2px solid black;background:white}#ink{position:absolute;left:0;top:50px;width:1px;height:1px;white-space:pre;color:white;font:80px/1 monospace;overflow:visible}</style><output id="target" data-field>Reading</output>');
    const baseline=await audits.auditNonText(page,'#target');assert.deepStrictEqual(baseline,[],'ordinary complete CSS frame remains supported');
    const before=await page.screenshot({path:path.join(artifacts,'native-overflow-baseline.png')});
    await page.evaluate(()=>{const ink=document.createElement('div');ink.id='ink';ink.textContent='██████████';document.body.append(ink);});
    const findings=await audits.auditNonText(page,'#target');
    const after=await page.screenshot({path:path.join(artifacts,'native-overflow-occluded.png')});
    const geometry=await page.evaluate(()=>{const box=node=>{const r=node.getBoundingClientRect();return {left:r.left,top:r.top,right:r.right,bottom:r.bottom};},ink=document.querySelector('#ink'),range=document.createRange();range.selectNodeContents(ink);const r=range.getBoundingClientRect();return {target:box(document.querySelector('#target')),owner:box(ink),textLayout:{left:r.left,top:r.top,right:r.right,bottom:r.bottom}};});
    const pixels=await page.evaluate(async images=>{
      const count=async data=>{const image=new Image();image.src='data:image/png;base64,'+data;await image.decode();const canvas=document.createElement('canvas');canvas.width=image.width;canvas.height=image.height;const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);const values=ctx.getImageData(50,100,240,2).data;let black=0;for(let i=0;i<values.length;i+=4)if(values[i]<16&&values[i+1]<16&&values[i+2]<16&&values[i+3]===255)black++;return black;};
      return {baseline:await count(images[0]),occluded:await count(images[1]),total:480};
    },[before.toString('base64'),after.toString('base64')]);
    fs.writeFileSync(path.join(artifacts,'native-overflow-ink.json'),JSON.stringify({referenceEligible:false,baseline,findings,geometry,pixels},null,2)+'\n');
    assert.equal(pixels.baseline,480);assert.equal(pixels.occluded,0,'ordinary sibling ink really erases the top frame');
    assert(findings.some(row=>row[1]==='unresolved native readout interaction ownership'),'disjoint box never proves disjoint overflowing text ink');
  }finally{await page.close();}
}

async function selfChecks(browser,artifacts){
  const page=await browser.newPage({viewport:{width:390,height:600}}),rows=[];
  const fixture=html=>page.setContent('<style>body{margin:20px;background:white;color:black;font:18px sans-serif}fieldset{border:0;padding:0}input,select{width:120px;height:48px}#target{display:block;min-height:48px}button{min-width:80px;min-height:48px}:focus{outline:none}</style>'+html);
  const check=async(name,expect,scope="#target")=>{
    const found=await audits.auditNonText(page,scope);
    if(expect===null)assert.deepStrictEqual(found,[],name);
    else assert(found.some(row=>row[1]===expect),name+": "+JSON.stringify(found));
    rows.push({case:name,findings:found});
  };
  try{
    await interactionRegression(browser,artifacts);
    await overflowInkRegression(browser,artifacts);
    // Boundary contrast is a disjunction: an actual complete CSS frame does
    // not require a passivity assertion. The same active target with weak or
    // missing paint must still reject.
    for(const tag of ["fieldset","output","div"])for(const owner of ["target","body"]){
      await fixture('<'+tag+' id="target" data-field style="border:2px solid black">Reading</'+tag+'>');
      await page.evaluate(owner=>{const node=owner==="target"?document.querySelector("#target"):document.body;node.addEventListener("click",()=>{document.body.dataset.boundaryAction="yes";});},owner);
      await check(tag+" strong CSS frame with "+owner+" listener",null);
      await page.locator("#target").click();assert.equal(await page.locator("body").getAttribute("data-boundary-action"),"yes");
      await page.locator("#target").evaluate(node=>node.style.borderColor="#eee");
      await check(tag+" weak CSS frame with "+owner+" listener","borderTop");
      await page.locator("#target").evaluate(node=>node.style.border="0");
      const missing=await audits.auditNonText(page,"#target");assert(missing.length,tag+" listener never grants a missing-frame waiver");
      rows.push({case:tag+" missing CSS frame with "+owner+" listener",findings:missing});
    }
    for(const [name,style,overlay] of [
      ["one side only","border:0;border-top:2px solid black",false],
      ["rounded geometry","border:2px solid black;border-radius:10px",false],
      ["transformed geometry","border:2px solid black;transform:scale(.8)",false],
      ["potential occluder","border:2px solid black",true],
    ]){
      await fixture('<output id="target" data-field style="'+style+'">Reading</output>'+(overlay?'<aside style="position:fixed;inset:0;background:white"></aside>':''));
      await check("unproven CSS frame "+name,"unresolved native readout interaction ownership");
    }
    for(const disabled of [false,true]){
      await fixture('<fieldset id="target" '+(disabled?'disabled':'')+'><legend>Settings</legend><input style="border:0"></fieldset>');
      await check("unproven native fieldset group "+disabled,"unresolved native grouping interaction ownership");
      await check("group descendant boundary retained "+disabled,"missing field/segment boundary","#target input");
    }
    for(const [name,attributes] of [["focusable",'tabindex="0"'],["programmatically focusable",'tabindex="-1"'],["widget",'role="button"'],["inline action",'onclick="void 0"'],["pointer affordance",'style="cursor:pointer"']]){
      await fixture('<fieldset id="target" '+attributes+'><legend>Settings</legend></fieldset>');
      await check("fieldset "+name,"missing field/segment boundary");
    }
    for(const tag of ["div","span","output"]){
      await fixture('<'+tag+' id="target" data-field="reading"><small>Distance</small><strong>12 m</strong></'+tag+'>');
      await check("readout semantics "+tag,tag==="output"?"unresolved native readout interaction ownership":"unresolved data-field control semantics");
    }
    await fixture('<div id="target" data-field>12 m</div>');
    await page.locator('#target').evaluate(el=>{el.addEventListener('click',()=>{el.dataset.clicked='true';});el.click();});
    assert.equal(await page.locator('#target').getAttribute('data-clicked'),'true');
    await check("listener-only generic widget stays unresolved","unresolved data-field control semantics");
    await fixture('<span id="target" data-field style="border:2px solid black">12 m</span>');
    await check("complete CSS boundary proves contrast without asserting readout semantics",null);
    for(const attrs of ['tabindex="0"','role="button"','contenteditable="true"','onclick="void 0"']){
      await fixture('<output id="target" data-field '+attrs+'>12 m</output>');
      await check("output active override "+attrs,"missing field/segment boundary");
    }
    for(const attribute of ['aria-checked','aria-pressed','aria-selected','aria-expanded','aria-activedescendant','aria-haspopup'])for(const tag of ['fieldset','output']){
      await fixture('<'+tag+' id="target" data-field '+attribute+'="true" style="border:0">Reading</'+tag+'>');
      await check(tag+" interactive ARIA override "+attribute,"missing field/segment boundary");
    }
    const readout=attributes=>'<div id="target" data-field="reading" '+attributes+'><span>Distance</span><strong>12 m</strong></div>';
    for(const [name,attributes] of [["focusable",'tabindex="0"'],["programmatically focusable",'tabindex="-1"'],["widget",'role="button"'],["editable",'contenteditable="true"'],["inline action",'onclick="void 0"'],["segment",'data-segment'],["segment class",'class="segment"'],["pointer affordance",'style="cursor:pointer"']]){
      await fixture(readout(attributes));await check("readout "+name,"missing field/segment boundary");
    }
    await fixture(readout(''));
    await page.locator('#target').evaluate(el=>{el.onclick=()=>{};});
    await check("readout assigned action","missing field/segment boundary");
    await fixture('<button>'+readout('')+'</button>');
    await check("readout inside action","missing field/segment boundary");
    await fixture('<div id="target" data-field><button>Action</button></div>');
    await check("readout with action descendant","missing field/segment boundary");
    await fixture(readout(''));
    await page.locator('#target span').evaluate(el=>{el.style.color='#aaa';});
    assert((await audits.auditContrast(page,'#target span')).length,"readout text contrast retained");
    rows.push({case:"readout text contrast retained",pass:true});
    await fixture('<fieldset id="target"><legend style="color:#aaa">Settings</legend></fieldset>');
    assert((await audits.auditContrast(page,'#target legend')).length,"group text contrast retained");
    rows.push({case:"group text contrast retained",pass:true});
    await fixture(readout('tabindex="0" style="border:2px solid black"'));
    await page.locator('#target').focus();
    await check("readout focus regression retained","missing focus ring");
    await fixture(readout('data-state-mark style="color:white"'));
    await check("readout state-mark contrast retained","stateMark");
    const select=attributes=>'<select id="target" style="border:1px solid #eee;background:white;color:black" '+attributes+'><option>Option</option></select>';
    await fixture(select('disabled'));assert(await page.locator('#target').evaluate(el=>el.matches(':disabled')));
    await check("unproven actually disabled native select","unresolved inactive native select interaction ownership");
    await fixture('<fieldset disabled>'+select('')+'</fieldset>');
    await check("unproven inherited native select disabled","unresolved inactive native select interaction ownership");
    await fixture('<fieldset disabled><legend>'+select('')+'</legend></fieldset>');
    assert(!await page.locator('#target').evaluate(el=>el.matches(':disabled')));
    await check("first legend remains enabled","borderTop");
    for(const [name,attributes] of [["enabled",''],["aria disabled only",'aria-disabled="true"'],["class disabled only",'class="disabled"'],["disabled widget override",'disabled role="combobox"'],["disabled segment override",'disabled data-segment']]){
      await fixture(select(attributes));await check("select "+name,"borderTop");
    }
    await fixture(select('disabled'));
    await page.locator('#target').evaluate(el=>{el.style.appearance='none';});
    await check("disabled custom select remains audited","borderTop");
    await fixture('<button id="target" disabled style="color:#aaa;background:white">Unavailable</button>');
    assert((await audits.auditContrast(page,'#target')).length,"disabled text is audited");
    rows.push({case:"disabled text is audited",pass:true});
    await fixture(select('disabled data-state-mark'));
    await page.locator('#target').evaluate(el=>{el.style.background='transparent';el.style.color='white';});
    await check("disabled select state-mark remains audited","stateMark");
    for(const type of ["checkbox","radio"])for(const checked of [false,true]){
      await fixture('<input id="target" type="'+type+'" '+(checked?'checked':'')+' style="appearance:auto;border:2px solid black">');
      await check("UA paint explicitly unresolved "+type+" "+checked,"unresolved native control paint");
    }
    await fixture('<input id="target" type="checkbox" checked disabled>');
    await check("disabled UA checkbox remains unresolved","unresolved native control paint");
    await fixture('<input id="target" type="checkbox" checked style="appearance:none;border:0">');
    await check("custom checkbox cannot borrow UA boundary","missing field/segment boundary");
    await fixture('<input id="target" type="checkbox" style="appearance:none;border:2px solid black;background:white">');
    await check("custom checkbox CSS boundary",null);
    await fixture('<input id="target" type="checkbox" checked style="appearance:auto;opacity:0">');
    await check("transparent UA control is not certified","unresolved native control paint");
    await fixture('<input id="target" type="checkbox" checked style="appearance:auto;border:2px solid black"><aside style="position:fixed;inset:0;background:white"></aside>');
    await check("occluded UA control is not certified","unresolved native control paint");
    await fixture('<input id="target" type="checkbox" checked hidden>');
    await page.locator('#target').evaluate(el=>{el.style.display='none';});
    await check("non-rendered native control is not an audit target",null);
    await fixture(select(''));
    await page.locator('#target').evaluate(el=>{el.style.borderColor='black';el.focus();});
    await check("enabled native select focus retained","missing focus ring");
    for(const mode of ["modeless","modal","stacked"]){
      await fixture(select('')+'<dialog><button>Modal action</button></dialog>');
      await page.evaluate(mode=>{const d=document.querySelector('dialog');mode==='modeless'?d.show():d.showModal();if(mode==='stacked'){const second=document.createElement('dialog');second.textContent='Second';document.body.append(second);second.showModal();}},mode);
      await check(mode+" ownership does not waive active underlay boundary","borderTop");
      await page.evaluate(()=>{for(const d of document.querySelectorAll('dialog'))d.close();});
    }
    fs.writeFileSync(path.join(artifacts,"native-models.json"),JSON.stringify({referenceEligible:false,passivityProofStatus:"pending: no reviewed producer/listener provenance",nativePositivesApproved:false,pendingNativePassivity:["fieldset grouping","output readout","inactive select"],rows},null,2)+"\n");
  }finally{await page.close();}
  console.log("visual-native-models=ok cases="+rows.length+"; native-passivity=pending");
}
module.exports={selfChecks,interactionRegression,overflowInkRegression};
