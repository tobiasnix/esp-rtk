# SPDX-License-Identifier: AGPL-3.0-only
"""Project plan layer: bounded device preferences and asynchronous read lifecycle."""

import host_fakes  # noqa: F401 - initializes the host import path and device fakes
import os
import subprocess
import unittest

from ui_fixtures import NODE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

STUBS = r'''
const assert=require('assert');
const saved=new Map();
const localStorage={getItem:key=>saved.get(key)||null,setItem:(key,value)=>saved.set(key,value)};
const store={state:{live:{system:{boot_id:'boot-1'}}}};
let currentDevice='receiver-1',accessReads=0,overviewReads=0,setReads=0,updates=0;
let holdOverview=null,activeOverviews=0,maxOverviews=0,damaged=false;
const api={json:async()=>{accessReads++;return{device_id:currentDevice};}};
const tr=(key,fallback)=>fallback;
const stakeoutSetCache=new Map();
async function loadStakeoutOverview(projectId,signal){
  overviewReads++;activeOverviews++;maxOverviews=Math.max(maxOverviews,activeOverviews);
  try{
    if(holdOverview)await holdOverview(signal);
    return{sets:[{set_id:'so-00000001',state:damaged?'damaged':'ok',imported_at:1}]};
  }finally{activeOverviews--;}
}
async function loadStakeoutSet(projectId,summary,signal){
  const key=projectId+'\n'+summary.set_id;if(stakeoutSetCache.has(key))return stakeoutSetCache.get(key);
  setReads++;const doc={set_id:summary.set_id,parts:[],targets:[{tid:'so-00000001/1/1',name:'Synthetic target',lon_e8:1000000000,lat_e8:4000000000}]};
  stakeoutSetCache.set(key,doc);return doc;
}
let stakeoutProgress=()=>({status:()=> 'unknown'});
const stakeoutMapExtent=set=>set.targets.map(target=>[target.lon_e8,target.lat_e8]);
const settle=async()=>{for(let i=0;i<20;i++)await Promise.resolve();};
'''


@unittest.skipIf(NODE is None, 'node unavailable')
class TestProjectTargetLayer(unittest.TestCase):
    def node(self, body, top=''):
        with open(os.path.join(ROOT, 'src', '65-map.js'), encoding='utf-8') as source:
            script = STUBS + top + '\n' + source.read() + '\n(async()=>{\n' + body + '\n})().catch(error=>{console.error(error);process.exit(1);});'
        done = subprocess.run([NODE, '-e', script], cwd=ROOT, text=True, capture_output=True, timeout=15)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_preferences_are_device_scoped_bounded_and_contain_no_geometry(self):
        self.node(r'''
assert.deepStrictEqual(projectTargetDevices(),[]);
saved.set(PROJECT_TARGET_PREFERENCE,'{"bad":true}');assert.deepStrictEqual(projectTargetDevices(),[]);
saved.set(PROJECT_TARGET_PREFERENCE,'[null,1,"receiver-1","receiver-1",""]');
assert.deepStrictEqual(projectTargetDevices(),['receiver-1']);
for(let i=0;i<20;i++)saveProjectTargetPreference('receiver-'+i,true);
assert.strictEqual(projectTargetDevices().length,8);
assert.deepStrictEqual(projectTargetDevices(),Array.from({length:8},(_,i)=>'receiver-'+(19-i)));
saveProjectTargetPreference('receiver-19',false);
assert(!projectTargetDevices().includes('receiver-19'));
assert(!saved.get(PROJECT_TARGET_PREFERENCE).includes('targets'));
''')

    def test_default_off_does_not_request_identity_overview_or_sets(self):
        self.node(r'''
const signal=new AbortController();
const layer=createProjectTargetLayer('synthetic-project',signal.signal,()=>updates++);
layer.start();await settle();
assert.deepStrictEqual([accessReads,overviewReads,setReads,updates],[0,0,0,0]);
assert.deepStrictEqual(layer.options(),{});
''')

    def test_off_on_reuses_set_cache_and_one_identity_across_routes(self):
        self.node(r'''
const controller=new AbortController(),layer=createProjectTargetLayer('synthetic-project',controller.signal,()=>updates++);
layer.toggle();await settle();
assert.strictEqual(layer.state.phase,'ready');assert.strictEqual(layer.state.progress.status('target'),'unknown');
assert.deepStrictEqual([accessReads,overviewReads,setReads],[1,1,1]);
layer.toggle();await settle();assert.strictEqual(layer.state.phase,'off');assert.deepStrictEqual(layer.options(),{});
layer.toggle();await settle();assert.deepStrictEqual([accessReads,overviewReads,setReads],[1,2,1]);
controller.abort();
const next=createProjectTargetLayer('synthetic-project',new AbortController().signal,()=>{});
next.start();await settle();assert.strictEqual(next.state.enabled,true);
assert.deepStrictEqual([accessReads,overviewReads,setReads],[1,3,1]);
''')

    def test_off_aborts_and_never_renders_late_target_data(self):
        self.node(r'''
let release;
holdOverview=()=>new Promise(resolve=>{release=resolve;});
const layer=createProjectTargetLayer('synthetic-project',new AbortController().signal,()=>updates++);
layer.toggle();await settle();assert.strictEqual(overviewReads,1);
layer.toggle();release();await settle();
assert.deepStrictEqual([layer.state.enabled,layer.state.phase,setReads],[false,'off',0]);
assert.deepStrictEqual(layer.state.sets,[]);
''')

    def test_rapid_off_on_serializes_successor_and_discards_cancelled_pass(self):
        self.node(r'''
let release;
holdOverview=()=>new Promise(resolve=>{release=resolve;});
const layer=createProjectTargetLayer('synthetic-project',new AbortController().signal,()=>updates++);
layer.toggle();await settle();layer.toggle();layer.toggle();await settle();
assert.strictEqual(overviewReads,1,'successor waits for cancelled predecessor');
holdOverview=null;release();await settle();
assert.deepStrictEqual([overviewReads,maxOverviews,setReads],[2,1,1]);
assert.strictEqual(layer.state.phase,'ready');
''')

    def test_route_abort_and_boot_change_clear_current_device_intent(self):
        self.node(r'''
saveProjectTargetPreference('receiver-1',true);
const route=new AbortController(),layer=createProjectTargetLayer('synthetic-project',route.signal,()=>updates++);
layer.start();await settle();assert.strictEqual(layer.state.enabled,true);
currentDevice='receiver-2';store.state.live.system.boot_id='boot-2';layer.checkBoot('boot-2');await settle();
assert.deepStrictEqual([layer.state.enabled,layer.state.phase,layer.state.sets.length],[false,'off',0]);
assert.strictEqual(overviewReads,1,'new device needs its own opt-in');
assert.strictEqual(accessReads,2);assert.strictEqual(stakeoutSetCache.size,0);
let release;holdOverview=()=>new Promise(resolve=>{release=resolve;});
layer.toggle();await settle();route.abort();release();await settle();
assert.strictEqual(setReads,1,'aborted route cannot gather target files');
''')

    def test_damaged_sets_are_explicit_partial_and_retryable(self):
        self.node(r'''
damaged=true;
const layer=createProjectTargetLayer('synthetic-project',new AbortController().signal,()=>updates++);
layer.toggle();await settle();
assert.deepStrictEqual([layer.state.phase,layer.state.partial,setReads],['empty',true,0]);
damaged=false;layer.refresh();await settle();
assert.deepStrictEqual([layer.state.phase,layer.state.partial,setReads],['ready',false,1]);
''')

    def test_removed_project_stops_reads_without_erasing_device_preference(self):
        self.node(r'''
let release;holdOverview=()=>new Promise(resolve=>{release=resolve;});
const layer=createProjectTargetLayer('synthetic-project',new AbortController().signal,()=>updates++);
layer.toggle();await settle();layer.dispose();release();await settle();
assert.deepStrictEqual([layer.state.enabled,layer.state.sets.length,setReads],[false,0,0]);
assert.deepStrictEqual(projectTargetDevices(),['receiver-1']);
''')

    def test_identity_reply_from_previous_boot_cannot_restore_another_device(self):
        self.node(r'''
const replies=[];api.json=()=>{accessReads++;return new Promise(resolve=>replies.push(resolve));};
saveProjectTargetPreference('receiver-1',true);
const layer=createProjectTargetLayer('synthetic-project',new AbortController().signal,()=>updates++);
layer.start();await settle();
store.state.live.system.boot_id='boot-2';layer.checkBoot('boot-2');await settle();
assert.strictEqual(replies.length,2);
replies[0]({device_id:'receiver-1'});await settle();
assert.deepStrictEqual([layer.state.enabled,overviewReads],[false,0]);
replies[1]({device_id:'receiver-2'});await settle();
assert.deepStrictEqual([layer.state.enabled,overviewReads],[false,0]);
assert.strictEqual(projectTargetIdentity.deviceId,'receiver-2');
''')

    def test_first_boot_discovery_preserves_cold_identity_and_reader(self):
        self.node(r'''
store.state.live=null;saveProjectTargetPreference('receiver-1',true);
const layer=createProjectTargetLayer('synthetic-project',new AbortController().signal,()=>updates++);
layer.start();await settle();assert.strictEqual(layer.state.phase,'ready');
store.state.live={system:{boot_id:'first-boot'}};layer.checkBoot('first-boot');await settle();
assert.deepStrictEqual([accessReads,overviewReads,setReads],[1,1,1]);
assert.strictEqual(layer.state.enabled,true);assert.strictEqual(projectTargetIdentity.bootId,'first-boot');
''')

    def test_first_boot_discovery_also_adopts_pending_identity(self):
        self.node(r'''
store.state.live=null;saveProjectTargetPreference('receiver-1',true);
let reply;api.json=()=>{accessReads++;return new Promise(resolve=>{reply=resolve;});};
const layer=createProjectTargetLayer('synthetic-project',new AbortController().signal,()=>updates++);
layer.start();await settle();layer.checkBoot('first-boot');reply({device_id:'receiver-1'});await settle();
assert.deepStrictEqual([accessReads,overviewReads,setReads],[1,1,1]);
assert.strictEqual(layer.state.enabled,true);
''')

    def test_reconnect_revalidates_device_before_restoring_cached_intent(self):
        self.node(r'''
saveProjectTargetPreference('receiver-1',true);
const oldRoute=new AbortController(),first=createProjectTargetLayer('synthetic-project',oldRoute.signal,()=>{});
first.start();await settle();oldRoute.abort();
resetProjectTargetConnection();currentDevice='receiver-2';
const next=createProjectTargetLayer('synthetic-project',new AbortController().signal,()=>{});
next.start();await settle();
assert.deepStrictEqual([next.state.enabled,accessReads,overviewReads],[false,2,1]);
next.checkBoot('boot-2');await settle();
assert.deepStrictEqual([next.state.enabled,accessReads,overviewReads],[false,2,1]);
assert.deepStrictEqual(projectTargetDevices(),['receiver-1']);
''')

    # #113 A1.3 (R-S14-07): the next open target of the session's walking order, marked on the project map.
    SEQUENCE = r'''
const ORDER_DOC={set_id:'so-00000001',parts:[{part_id:'so-00000001/1',name:'Part'}],targets:[1,2,3].map(n=>({tid:'so-00000001/1/'+n,part_id:'so-00000001/1',name:'T'+n,lon_e8:1000000000,lat_e8:4000000000+n}))};
let orders={'so-00000001':[1]},answered=0;
loadStakeoutOverview=async(projectId,signal)=>{overviewReads++;if(holdOverview)await holdOverview(signal);answered++;return{sets:[{set_id:'so-00000001',state:'ok',imported_at:1}],session:{target:null,orders}};};
loadStakeoutSet=async()=>ORDER_DOC;stakeoutProgress=()=>({status:()=>'open'});
projectTargetMapLayers=(sets,progress,selected)=>({selected});
const marked=layer=>(layer.options().layers||{}).selected;
'''

    def sequence_helpers(self):
        with open(os.path.join(ROOT, 'src', '95-stakeout.js'), encoding='utf-8') as source:
            lines = source.read().split('\n')
        return '\n'.join(next(line for line in lines if line.startswith(prefix))
                         for prefix in ('function stakeoutSequence(', 'function stakeoutNextTarget('))

    def test_project_map_marks_the_next_open_target(self):
        self.node(self.SEQUENCE + r'''
const controller=new AbortController(),layer=createProjectTargetLayer('synthetic-project',controller.signal,()=>updates++);
layer.toggle();await settle();
assert.strictEqual(marked(layer),'so-00000001/1/3','part 1 reversed: its last target is next');
layer.select({tid:'so-00000001/1/2'});assert.strictEqual(marked(layer),'so-00000001/1/2','a selection wins');
layer.toggle();assert.strictEqual(layer.state.orders,null,'off forgets the orders');
orders={};layer.toggle();await settle();assert.strictEqual(marked(layer),'so-00000001/1/1','import order: the first target');
layer.dispose();assert.strictEqual(layer.state.orders,null,'dispose forgets the orders');
const again=createProjectTargetLayer('synthetic-project',controller.signal,()=>updates++);again.checkBoot('boot-1');again.toggle();await settle();
assert.deepStrictEqual(again.state.orders,{});again.checkBoot('boot-2');assert.strictEqual(again.state.orders,null,'a device restart forgets the orders');
''', top=self.sequence_helpers())

    def test_map_orders_come_from_the_same_read_as_the_sets(self):
        self.node(self.SEQUENCE + r'''
const controller=new AbortController(),layer=createProjectTargetLayer('synthetic-project',controller.signal,()=>updates++);
layer.toggle();await settle();
assert.deepStrictEqual([overviewReads,layer.state.sets.length,layer.state.orders],[1,1,{'so-00000001':[1]}]);
let release;holdOverview=()=>new Promise(resolve=>{release=resolve;});orders={'so-00000001':[]};
layer.refresh();await settle();controller.abort();release();await settle();
assert.strictEqual(answered,2,'the aborted read answered');
assert.deepStrictEqual([layer.state.sets.length,layer.state.orders],[1,{'so-00000001':[1]}],'an aborted read changes neither sets nor orders');
''', top=self.sequence_helpers())

    def test_plan_symbols_meet_nontext_contrast_in_all_themes(self):
        from theme_fixtures import contrast, read_css, theme_tokens
        for theme, tokens in theme_tokens(read_css()).items():
            with self.subTest(theme=theme):
                self.assertGreaterEqual(contrast(tokens['--plan'], tokens['--surface-2']), 3)
                self.assertGreaterEqual(contrast(tokens['--plan'], tokens['--surface']), 3)


if __name__ == '__main__': unittest.main()
