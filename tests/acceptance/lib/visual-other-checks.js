// SPDX-License-Identifier: AGPL-3.0-only
// Import/descriptor contracts; no browser launch and no final registration.
const assert=require('assert'),fs=require('fs'),path=require('path');
const suites=['60-projects','68-project-export','70-project-detail','75-device','80-ntrip','83-display','85-diag','87-changelog','93-stakeout-guide','94-stakeout-projection','95-stakeout-list'];
const detail=['empty','small-active','small-inactive','large-simplified','frame-known','tools','layers-off','fullscreen','line-detail','point-detail','activate-confirm','frame-prefilled','frame-empty','frame-unavailable','frame-assigned','map-loading','map-failed'];
function collect(){return suites.flatMap(suite=>{const mod=require('../'+suite);assert.deepEqual(mod.visualStates,[],suite+' final registration remains inactive');return mod.pendingVisualStates.map(state=>({...state,suite}));});}
async function main(){
 if(process.env.RTK_VISUAL_LIBRARY){const filename=require.resolve('./visual');require.cache[filename]={id:filename,filename,loaded:true,exports:require(path.resolve(process.env.RTK_VISUAL_LIBRARY))};}
 const playwright=require('playwright'),launch=playwright.chromium.launch;playwright.chromium.launch=()=>{throw Error('import must not launch Chromium');};let states;try{states=collect();}finally{playwright.chromium.launch=launch;}
 assert.equal(new Set(states.map(state=>state.name)).size,states.length,'exact unique identities');
 for(const name of detail.map(name=>'project.'+name).concat(['current','history','loading','notes-error'].map(name=>'changelog.'+name)))assert(states.some(state=>state.name===name),'required missing-view proposal '+name);
 for(const state of states){assert.equal(typeof state.fixture,'function',state.name);assert.equal(typeof state.assertState,'function',state.name);assert(state.landmarks.length&&state.ready&&typeof state.route==='string');}
 assert.deepEqual(states.filter(state=>state.document==='login').map(state=>state.name).sort(),['login.blocked','login.checking','login.default','login.invalid']);assert.deepEqual(states.filter(state=>state.allowBusy).map(state=>state.name),['project.map-loading','changelog.loading']);
 const stale=states.find(state=>state.name==='diag.rtcm-stale');assert.equal(stale.ready,'.diag-rtcm-state');assert.equal(states.filter(state=>state.suite==='85-diag').length,15);assert.equal(states.find(state=>state.name==='diag.transfer-failed').ready,'.diag-footer .diag-transfer [data-part=cause]');
 const {createMockBoard}=require('./mock-board'),html=fs.readFileSync(process.env.RTK_APP_HTML||path.join(process.cwd(),'.superpowers/sdd/m3-53-other-descriptors/app.html'),'utf8');
 for(const state of states){const mock=createMockBoard({html}),c=await state.fixture(mock,{width:390,theme:'light',language:'de'});assert.equal(c.mock,mock,state.name+' uses the runner supplied mock');assert.equal(c.owner.mock,mock);assert.equal(typeof c.cleanup,'function',state.name+' bounded native cleanup');let served;const route={request:()=>({url:()=>'http://local.test/app.js',method:()=>'GET'}),fulfill:options=>{served=options.body;}};await mock.fixture(route);assert.equal(typeof served,'string');assert(served.includes('globalThis.__visualOtherOwner='),state.name+' uniquely exposes real owner');assert(served.includes('function renderRoute(')||served.includes('async function renderRoute('));}
 console.log('visual-other-contracts=ok cases='+states.length);
 return states;
}
if(require.main===module)main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports={collect,main};
