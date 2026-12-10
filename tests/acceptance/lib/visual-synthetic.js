// SPDX-License-Identifier: AGPL-3.0-only
// Exercise the complete registry -> matrix -> reference -> artifact pipeline
// with synthetic HTML. Nothing here is an approved application reference.
const assert=require("assert"),fs=require("fs"),os=require("os"),path=require("path");

async function matrixSelfChecks(run,{fullProfile=false}={}){
  const temporary=fs.mkdtempSync(path.join(os.tmpdir(),"esp-rtk-visual-synthetic-")),saved={...process.env};
  let offset=0;
  const states=[{suite:"synthetic",name:"fixture.ready",route:"synthetic",landmarks:["header","main","nav",'[data-slot="action-bar"]'],fixture:mock=>{
    mock.fixture=route=>route.fulfill({contentType:"text/html",body:`<!doctype html><html><head><style>body{margin:8px;background:white;color:black;font:16px sans-serif}button{width:80px;height:48px;border:2px solid black;background:white;color:black}button:focus-visible{outline:2px solid black;outline-offset:2px}main{position:relative;top:${offset}px}</style></head><body><header>Synthetic header</header><main id="app-main" aria-busy="false"><span id="state" data-state="ok">✓ Ready</span><div data-slot="action-bar"><button>Capture</button></div></main><nav>Synthetic nav</nav></body></html>`});
  }}];
  try{
    process.env.RTK_VISUAL_PIXELS="1";process.env.RTK_VISUAL_REASON="Synthetic mechanism self-test; no screen references";
    process.env.RTK_VISUAL_UPDATE="1";process.env.RTK_VISUAL_ARTIFACT_DIR=path.join(temporary,"actual");
    const options={synthetic:true,mode:"foundation",profile:"ci",states,references:path.join(temporary,"references"),mechanismChecks:false};
    // When nested under a provisional lead run, the mechanism fixtures use their own inventory.
    process.env.RTK_VISUAL_STATE_SET="lead";
    await run(options);
    const baseline=path.join(options.references,"synthetic"),files=fs.readdirSync(baseline);
    assert.equal(files.filter(name=>name.endsWith(".json")).length,2);assert.equal(files.filter(name=>name.endsWith(".png")).length,2);
    const hashes=files.map(name=>fs.readFileSync(path.join(baseline,name)));
    process.env.RTK_VISUAL_UPDATE="0";await run(options);await run(options);
    if(fullProfile){
      await run({...options,profile:"full"});
      const actualFiles=fs.readdirSync(path.join(temporary,"actual/synthetic"));
      assert.equal(actualFiles.filter(name=>name.endsWith(".json")).length,30,"full profile records all 30 structures");
      assert.equal(actualFiles.filter(name=>name.endsWith(".png")&&!name.includes("-grayscale")).length,30,"full profile captures all 30 normal PNGs");
      assert.equal(fs.readdirSync(baseline).length,4,"full profile never invents 28 additional references");
    }
    offset=4;await assert.rejects(run(options),/Visual regression failures/);
    const artifacts=fs.readdirSync(process.env.RTK_VISUAL_ARTIFACT_DIR+"/synthetic");
    assert.equal(artifacts.filter(name=>name.endsWith("-diff.png")).length,2,"4px change emits both CI pixel diffs");
    assert(artifacts.some(name=>name.endsWith("-grayscale.png")),"grayscale capture exists");
    for(let i=0;i<files.length;i++)assert(hashes[i].equals(fs.readFileSync(path.join(baseline,files[i]))),"failed comparison leaves references intact");
    // Keep one representative diff artifact in the caller's artifact directory.
    const output=saved.RTK_VISUAL_ARTIFACT_DIR||"/tmp/esp-rtk-visual-artifacts";fs.mkdirSync(output,{recursive:true});
    const diff=artifacts.find(name=>name.endsWith("-diff.png"));fs.copyFileSync(path.join(temporary,"actual/synthetic",diff),path.join(output,"selfcheck-4px-diff.png"));
    console.log("visual-synthetic-matrix=ok (2 JSON / 2 PNG; two unchanged runs; 4px negative)");
  }finally{
    for(const key of Object.keys(process.env))if(!Object.hasOwn(saved,key))delete process.env[key];
    Object.assign(process.env,saved);fs.rmSync(temporary,{recursive:true,force:true});
  }
}
module.exports={matrixSelfChecks};
