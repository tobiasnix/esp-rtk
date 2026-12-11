# SPDX-License-Identifier: AGPL-3.0-only
"""#72 actual backup provenance, wake lifecycle and unchanged restart default path."""
import json
from pathlib import Path
import subprocess
import unittest
from host_fakes import REPO
from navigation_fixtures import SETTINGS_KIT_STUB, TEXT_STUB, TREE_STUB, app_line, run_app_node
from ui_fixtures import NODE


class DisplayMaintenanceContracts(unittest.TestCase):
    def node(self, source):
        result = subprocess.run([NODE, "-e", source], cwd=REPO, text=True,
                                capture_output=True, check=True, timeout=20)
        return result.stdout

    def test_backup_scope_covers_actual_schema_and_export_only_credentials(self):
        from support import web
        backup = web.config_backup()
        source = (Path(REPO) / "src/84-maintenance.js").read_text()
        line = next(line for line in source.splitlines() if line.startswith("const MAINTENANCE_SCOPE="))
        sections = json.loads(line.split("=", 1)[1].rstrip(";"))
        self.assertEqual(set(sections), set(web.CONFIG_BACKUP_SECTIONS[backup["schema_version"]]) | {"credentials"})
        self.assertIs(backup["contains_plaintext_credentials"], True)       # #3 marker
        self.assertEqual(set(backup) - {"schema_version", "kind", "contains_plaintext_credentials"},
                         {"config" if key == "connections" else key for key in sections})
        self.assertTrue(all(key.startswith(("wifi_", "ntrip_")) for key in backup["config"]))
        self.assertEqual(set(backup["credentials"]), {"ap_pass", "device_code"})
        self.assertEqual(set(backup["field_setup"]), {"antenna_height_m", "reference_frame", "reference_frame_epoch"})
        self.assertEqual(set(backup["stakeout"]), {"tolerance_m", "fine_radius_m"})
        plan, error = web.backup_restore_plan(backup)
        self.assertIsNone(error)
        self.assertFalse({"ap_pass", "device_code", "ble_pin", "stream_key"} & set(plan["values"]))
        data = (Path(REPO) / "i18n/83-display.js").read_text()
        labels = json.loads(data[data.index("{"):data.rindex("}") + 1])
        self.assertEqual(labels["en"].keys(), labels["de"].keys())
        for language in labels.values():
            for key in ("maint.connections", "maint.credentials", "maint.stakeout", "maint.excluded", "maint.restore_scope", "maint.restart_scope"):
                self.assertTrue(language[key])
        self.assertIn("not restored", labels["en"]["maint.restore_scope"])
        self.assertIn("BLE PIN", labels["en"]["maint.excluded"])
        self.assertIn("stream key", labels["en"]["maint.excluded"])

    def test_display_section_is_browser_only(self):
        # #118 (R-S15-05): one container, two rows, one sentence for the browser scope and the wake lock; no request.
        out = run_app_node(("const tr=", "const V2_DE=", "function localText(", "function themeLabel(", "function themeControl(", "function displayLanguages(", "function fillDisplaySection("), r"""
const run=(lang,secure,lock)=>{RtkI18n.setLanguage(lang);globalThis.isSecureContext=secure;navigator.wakeLock=lock?{}:undefined;api.calls=[];listeners.length=0;wake.length=0;
 const section={body:settingsNode('div',{class:'device-section-body'})};fillDisplaySection(section,new AbortController().signal);return section.body;};
const notes=node=>walk(node).filter(item=>/display-note/.test((item.attrs||{}).class||'')).map(item=>item.attrs.textRaw);
const body=run('en',false,false),card=body.children[0],rows=card.children.filter(node=>/display-row/.test((node.attrs||{}).class||''));
eq('layout',[body.attrs.class,body.children.map(node=>node.attrs.class)],['device-section-body settings-layout',['kit-card']]);
eq('two rows',rows.map(node=>node.attrs['data-card']),['language','display']);
eq('one choice per row',rows.map(node=>walk(node).filter(item=>(item.attrs||{}).role==='radiogroup').length),[1,1]);
eq('row labels',rows.map(node=>node.children[0].attrs.textRaw),[dict.en['display.language'],dict.en['ui.theme_title']]);
eq('no device request',api.calls,[]);
eq('http sentence',notes(body),[dict.en['display.scope_http']+' '+dict.en['display.method_hint']]);
eq('no insecure wake control',[walk(body).some(node=>(node.attrs||{}).role==='switch'),wake],[false,[]]);
eq('no session card, no sign-out, no device rules',[walk(body).some(node=>(node.attrs||{})['data-card']==='session'),walk(body).some(node=>node.tag==='button'&&/Sign out/.test(textAll(node))),walk(body).some(node=>/measurement-choice|field-setup/.test((node.attrs||{}).class||''))],[false,false,false]);
const group=walk(rows[1]).find(node=>(node.attrs||{}).role==='radiogroup'),choices=group.children;
eq('theme group',[group.attrs.class,group.attrs['aria-label']],['kit-segmented theme-choice','Appearance']);
eq('four short theme choices',choices.map(node=>[node.attrs.textRaw,node.attrs['aria-checked']]),[['Auto','true'],['Light','false'],['Dark','false'],['Contrast','false']]);
eq('theme listener owned by the page',[listeners.length,listeners[0].type,listeners[0].options.signal instanceof AbortSignal],[1,'rtk-theme-change',true]);
choices[2].attrs.onclick();
eq('theme change remains browser only',[RtkI18n.getTheme(),api.calls,renderCalls],['dark',[],0]);
RtkI18n.setTheme('auto');listeners[0].handler();
eq('theme event updates selection',choices.map(node=>node.attrs['aria-checked']),['true','false','false','false']);
const german=run('de',true,false);
eq('german themes',walk(german).filter(node=>(node.attrs||{}).role==='radiogroup')[1].children.map(node=>node.attrs.textRaw),['display.theme_auto','ui.theme_light','ui.theme_dark','display.theme_contrast'].map(key=>dict.de[key]));
eq('unsupported sentence',notes(german),[dict.de['display.scope_unsupported']+' '+dict.de['display.method_hint']]);
const awake=run('en',true,true),toggle=walk(awake).filter(node=>(node.attrs||{}).role==='switch');
eq('supported sentence and one switch',[notes(awake),toggle.length,wake.length],[[dict.en['display.scope']+' '+dict.en['display.method_hint']],1,1]);
// The switch stores the preference and asks the wake-lock owner; it writes nothing into the page afterwards.
const before=JSON.stringify(walk(awake).map(node=>node.attrs));let done=false;const pending=toggle[0].attrs.handler(true).then(()=>{done=true;});
eq('preference stored before the lock answers',[keepAwake,stored,wake.length,done],[true,[['rtk-keep-awake','true']],2,false]);
wakeRelease();await pending;
eq('no page write after the lock answer',JSON.stringify(walk(awake).map(node=>node.attrs)),before);
RtkI18n.setLanguage('en');
""", stubs=TREE_STUB + TEXT_STUB + SETTINGS_KIT_STUB + r"""
ui.switchRow=model=>settingsNode('button',{role:'switch',textRaw:model.label,handler:model.onChange});
const api={calls:[],json:async path=>{api.calls.push(path);throw Error('display must not fetch');}};
let renderCalls=0,keepAwake=false,wakeRelease=()=>{};const wake=[],stored=[];
const syncWakeLock=()=>{const lock=new Promise(resolve=>{wakeRelease=resolve;});wake.push(lock);return lock;},renderRoute=()=>{renderCalls++;};
const localStorage={setItem:(key,value)=>stored.push([key,value])};
const listeners=[],document={addEventListener:(type,handler,options)=>listeners.push({type,handler,options})};
Object.defineProperty(globalThis,'navigator',{value:{},configurable:true});globalThis.isSecureContext=false;
""", asynchronous=True)
        self.assertEqual(out["failures"], [])
        section = app_line("function fillDisplaySection(")
        for gone in ('"/api/tracking"', '"/status"', "measurement-choice", "field-setup", "setConnection("):
            self.assertNotIn(gone, section)

    REFUSALS = {"storage_busy": "maint.refused_busy", "survey_loading": "maint.refused_loading", "recording_active": "maint.refused_recording",
                "restore_install_pending": "maint.refused_pending", "invalid_backup": "maint.refused_invalid"}

    def test_refusals_are_dictionary_texts_never_the_firmware_text(self):
        # #118 (r1-20, r2-20): known refusals by code, anything else by its HTTP status; the raw device message is never shown.
        out = run_app_node(("const tr=", "const deviceValue=", "function maintRefusalText(", "function restoreRefusedText("), r"""
const RAW="RAW DEVICE TEXT: synthetic section error";
for(const language of ["en","de"]){RtkI18n.setLanguage(language);
 for(const [code,key] of Object.entries(""" + json.dumps(self.REFUSALS) + r"""))eq(language+" "+code,maintRefusalText({status:409,code,message:RAW}),dict[language][key]);
 const other=maintRefusalText({status:503,code:"unavailable",message:RAW});
 eq(language+" other",[other,other.includes("503"),other.includes("RAW")],[dict[language]["maint.refused_other"].replace("{status}","503"),true,false]);
 eq(language+" nothing known",maintRefusalText(undefined).includes("RAW"),false);
 const restore=failure=>restoreRefusedText({state:"refused",failure});
 eq(language+" invalid backup",restore({status:400,code:"invalid_backup",message:"The backup is invalid: "+RAW}),dict[language]["maint.refused_invalid"]);
 eq(language+" busy",restore({status:409,code:"config_verification_running",message:RAW}),dict[language]["ui.guided_restore_busy"]);
 eq(language+" too large",restore({status:413,message:RAW}),dict[language]["ui.guided_restore_too_large"]);
 eq(language+" stage failed",restore({status:500,code:"stage_failed",message:RAW}),dict[language]["ui.guided_restore_stage_failed"]);
 eq(language+" unknown",restore({status:502,message:RAW}),dict[language]["maint.refused_other"].replace("{status}","502"));
 eq(language+" not sent",restoreRefusedText({state:"not_sent",failure:null}),dict[language]["ui.guided_not_sent"]);
 // R-181 b: a restart refused by the storage owner shows the owner's text.
 eq(language+" owner",restoreRefusedText({state:"not_sent",failure:null,reason:"synthetic owner text"}),"synthetic owner text");
}
RtkI18n.setLanguage("en");
""")
        self.assertEqual(out["failures"], [])
        source = (Path(REPO) / "src/84-maintenance.js").read_text()
        for raw in ("failure.message", "capacityText(", "Backup not restored"):
            self.assertNotIn(raw, source)

    def test_maintenance_failure_reaches_only_the_exact_successor(self):
        # #118 P31 (r1-7): after the restart hold the page is rebuilt; the notice goes to the page whose controller renderRoute
        # handed over and whose root is ready, otherwise to the dock; both orders of rebuild and leaving.
        out = run_app_node(("function maintenanceCurrent(", "function showRestoreNotice(", "async function maintenanceFailure("), r"""
const setup=(page="device")=>{notices.length=0;dock.length=0;renders=0;route={page};activeController=new AbortController();
 const controller=new AbortController(),op={node:{isConnected:true},page:"device",signal:controller.signal,left:false,successor:activeController};return{op,controller};};
// 1. The operation still owns its page: the notice goes straight into its card.
let t=setup();await maintenanceFailure(t.op,"refused",'[data-card="restart"]');
eq("alive: notice without a rebuild",[notices,dock,renders],[[['[data-card="restart"]',"refused"]],[],0]);
// 2. Answer first: the hold ended the page, the rebuild finishes, the notice goes into the rebuilt page.
t=setup();t.controller.abort();rebuild=next=>{root={ownerSignal:next.signal,dataset:{ready:"true"}};};
await maintenanceFailure(t.op,"refused");
eq("rebuilt: notice in the successor",[notices,dock,renders],[[[".config-backup","refused"]],[],1]);
// 3. End first: the user left and came back while the rebuild read; a newer page stands there.
t=setup();t.controller.abort();rebuild=next=>{activeController=new AbortController();root={ownerSignal:activeController.signal,dataset:{ready:"true"}};};
await maintenanceFailure(t.op,"refused");
eq("newer page: dock only",[notices,dock.map(item=>[item.kind,item.text]),renders],[[],[["critical","refused"]],1]);
// 4. The successor was aborted, is not ready, or shows no device page: dock.
for(const [name,make] of [["aborted",next=>{root={ownerSignal:next.signal,dataset:{ready:"true"}};next.abort();}],["not ready",next=>{root={ownerSignal:next.signal,dataset:{}};}],["no page",next=>{root=null;}],["foreign root",next=>{root={ownerSignal:new AbortController().signal,dataset:{ready:"true"}};}]]){
 t=setup();t.controller.abort();rebuild=make;await maintenanceFailure(t.op,"refused");eq(name+": dock only",[notices,dock.length],[[],1]);}
// 5. Another page is shown, or the document is hidden (its controller is aborted): dock without a rebuild.
t=setup("projects");t.controller.abort();await maintenanceFailure(t.op,"refused");eq("other page: dock, no rebuild",[notices,dock.length,renders],[[],1,0]);
t=setup();t.controller.abort();activeController.abort();await maintenanceFailure(t.op,"refused");eq("hidden document: dock, no rebuild",[notices,dock.length,renders],[[],1,0]);
// 6. pagehide ended the operation: nothing at all, also when it happens during the rebuild.
t=setup();t.controller.abort();t.op.left=true;await maintenanceFailure(t.op,"refused");eq("pagehide: nothing",[notices,dock,renders],[[],[],0]);
t=setup();t.controller.abort();rebuild=next=>{root={ownerSignal:next.signal,dataset:{ready:"true"}};t.op.left=true;};await maintenanceFailure(t.op,"refused");eq("pagehide during the rebuild: nothing",[notices,dock],[[],[]]);
// 7. Fix 1, finding 1: the user left and re-entered before the refusal arrived. The page standing there does not descend
// from the operation (the hold's successor was replaced): it is not rebuilt, its controller lives, the dock reports once.
t=setup();t.controller.abort();rebuild=()=>{};activeController.abort();activeController=new AbortController();let fresh=activeController;root={ownerSignal:fresh.signal,dataset:{ready:"true"}};
await maintenanceFailure(t.op,"refused");eq("re-entered before the refusal: dock only",[notices,dock.length,renders,fresh.signal.aborted],[[],1,0,false]);
// 8. No request was sent (no hold), the page ended and a new device page stands: dock, no rebuild.
t=setup();delete t.op.successor;t.controller.abort();activeController=new AbortController();fresh=activeController;root={ownerSignal:fresh.signal,dataset:{ready:"true"}};
await maintenanceFailure(t.op,"refused");eq("ended before the hold: dock only",[notices,dock.length,renders,fresh.signal.aborted],[[],1,0,false]);
""", stubs=r"""
const notices=[],dock=[];let renders=0,route={page:"device"},activeController=null,root=null,rebuild=()=>{};
const currentRoute=()=>route,showFeedback=item=>dock.push(item),notice=(message,kind)=>({message,kind,dataset:{}});
const main={querySelector:selector=>selector===".device-page"?root:{isConnected:true,selector,querySelector:()=>null,append:node=>notices.push([selector,node.message])}};
const renderRoute=async(retry,beforeReplace)=>{renders++;const previous=activeController,next=new AbortController();beforeReplace(previous,next);previous.abort();activeController=next;await null;rebuild(next);};
""", asynchronous=True)
        self.assertEqual(out["failures"], [])

    def test_wake_lock_insecure_pending_release_and_identity(self):
        source = (Path(REPO) / "src/10-core.js").read_text()
        start = source.index("let keepAwake=")
        source = source[start:source.index("\n}", start) + 2]
        output = self.node("""const assert=require('assert'),localStorage={getItem:()=>"true"},document={hidden:false};
const navigator={wakeLock:null};globalThis.isSecureContext=false;let requests=0,releases=0,resolve;
function sentinel(){return {listeners:[],release:async function(){releases++;this.listeners.forEach(f=>f());},addEventListener(type,fn){this.listeners.push(fn);}};}
navigator.wakeLock={request:()=>{requests++;return new Promise(r=>resolve=r);}};
""" + source + """
(async()=>{await syncWakeLock();assert.equal(requests,0);globalThis.isSecureContext=true;
const first=syncWakeLock(),duplicate=syncWakeLock();assert.equal(requests,1);keepAwake=false;resolve(sentinel());await first;await duplicate;assert.equal(releases,1);assert.equal(wakeLock,null);
keepAwake=true;const second=syncWakeLock(),old=sentinel();resolve(old);await second;assert.equal(wakeLock,old);
keepAwake=false;await syncWakeLock();keepAwake=true;const replacement=syncWakeLock(),current=sentinel();resolve(current);await replacement;old.listeners.forEach(f=>f());assert.equal(wakeLock,current,'late old release cannot clear new sentinel');
document.hidden=true;await syncWakeLock();assert.equal(releases,3);assert.equal(wakeLock,null);document.hidden=false;
const pending=syncWakeLock();document.hidden=true;resolve(sentinel());await pending;assert.equal(releases,4);assert.equal(wakeLock,null);
document.hidden=false;navigator.wakeLock={request:()=>{requests++;return Promise.reject(new Error('denied'));}};await syncWakeLock();assert.equal(wakeLock,null);assert.equal(wakeRequest,null);assert.equal(requests,5);
navigator.wakeLock=null;await syncWakeLock();assert.equal(requests,5);
wakeLock={release:()=>{throw new Error('release refused');}};keepAwake=false;await syncWakeLock();assert.equal(wakeLock,null);console.log('wake=ok');
})().catch(error=>{console.error(error);process.exitCode=1;});""")

        self.assertIn("wake=ok", output)

    def test_default_confirmation_path_keeps_legacy_fallback_and_modal(self):
        source = (Path(REPO) / "src/82-restart-panel.js").read_text()
        a = source.index("async function confirmRestart(")
        source = source[a:source.index("function restartSinceText", a)]
        self.node('''const assert=require('assert'),store={state:{live:{sentinel:true}}},RESTART_TIMING={requestTimeoutMs:9},calls=[];
const api={json:async(path,options)=>{calls.push([path,options]);throw new Error('offline');}},ui={confirm:()=>{throw new Error('optional branch ran');}},localText=x=>x,tr=(key,fallback)=>fallback,restartWarningText=live=>{assert(live.sentinel);return 'warning';};async function modal(options){assert.equal(options.description,'scope warning');assert.equal(options.submit,'Restart anyway');return {};}
''' + source + '''
(async()=>{assert.equal(await confirmRestart({title:'title',description:'scope',submit:'go'}),true);assert.deepEqual(calls,[['/api/ui/live',{timeout:9,cache:'no-store'}]]);})().catch(error=>{console.error(error);process.exitCode=1;});''')
