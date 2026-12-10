# SPDX-License-Identifier: AGPL-3.0-only
"""Field setup mirrors the device contract and keeps method writes independent."""
import hashlib
from api_body_signal_contract import original_api_source
import json
from pathlib import Path
import subprocess
import unittest

from source_pins import Source, assert_function_pins, resolve
from ui_fixtures import APP_JS, NODE, app_function_source, tr_stub

ROOT = Path(__file__).resolve().parents[1]


class FieldSetupContracts(unittest.TestCase):
    def node(self, script):
        return json.loads(subprocess.check_output([NODE, '-e', script], cwd=ROOT, text=True))

    def test_explicit_decimal_validation_without_clamping_or_inference(self):
        script = tr_stub()
        script += app_function_source('function setupValidation(')
        script += r'''
const check=(height,language='en',extra={})=>setupValidation({antenna_height_m:height,reference_frame:'',reference_frame_epoch:'',...extra},language);
console.log(JSON.stringify({valid:['0','3','1.825','.5','+2.0'].map(v=>check(v)),
 comma:check('1,85','de'),englishComma:check('1,85'),
 invalid:['3.001','-0.01','NaN','Infinity','1e0','1.2.3','1,2,3','2 m'].map(v=>check(v,'de')),
 empty:check(''),epochs:['2010.0','service epoch','', '2020,0'].map(reference_frame_epoch=>check('2','en',{reference_frame_epoch})),
 long:check('2','en',{reference_frame_epoch:'x'.repeat(17)}),control:check('2','en',{reference_frame:'ETR\nS89'}),
 messages:{height:TR_STUB_TEXTS['setup.height_error'],text:TR_STUB_TEXTS['setup.text_error']}}));
'''
        got = self.node(script)
        self.assertTrue(all(not row['errors'] for row in got['valid']))
        self.assertEqual(got['empty'], {'errors': {}, 'height': None})
        self.assertEqual(got['comma'], {'errors': {}, 'height': '1.85'})
        self.assertIn('antenna_height_m', got['englishComma']['errors'])
        self.assertTrue(all('antenna_height_m' in row['errors'] for row in got['invalid']))
        # The actual backend validates epoch text length/controls, not a guessed numeric year format.
        self.assertTrue(all(not row['errors'] for row in got['epochs']))
        self.assertIn('reference_frame_epoch', got['long']['errors'])
        self.assertIn('reference_frame', got['control']['errors'])
        # The messages are the dictionary texts (literal calls, no fallback in the shipped build).
        self.assertTrue(got['messages']['height'] and '{count}' in got['messages']['text'])
        self.assertTrue(all(row['errors']['antenna_height_m'] == got['messages']['height'] for row in got['invalid']))
        self.assertEqual(got['long']['errors']['reference_frame_epoch'], got['messages']['text'].replace('{count}', '16'))
        self.assertEqual(got['control']['errors']['reference_frame'], got['messages']['text'].replace('{count}', '40'))

    def test_methods_save_immediately_and_field_save_has_its_own_baseline(self):
        method = app_function_source('async function saveMeasurementSamples(')
        field = app_function_source('async function saveFieldSetup(')
        self.assertIn('api.put("/api/measurement-gate",{samples:value},{signal:setupCommandSignal()})', method)
        self.assertIn('adoptMeasurementSamples((saved||{}).samples)', method)
        self.assertIn('if(!gone())lock(false);', method)
        self.assertNotIn('localStorage', method)
        self.assertIn('api.put("/api/field-setup",body,{signal:write&&write.owner.signal})', field)
        self.assertNotIn('samples', field)
        self.assertIn('if(!gone()){const values=', field)
        self.assertIn('fieldSetupBaseline(section)', field)
        adoption = app_function_source('async function adoptFrameSuggestion(')
        self.assertIn('fieldSetupBaseline(section,["reference_frame","reference_frame_epoch"])', adoption)
        self.assertIn('{reference_frame:info.frame,reference_frame_epoch:info.epoch},{signal:write&&write.owner.signal})', adoption)
        guard = app_function_source('function fieldSetupDirtyGuard(')
        self.assertNotIn('configuration-layout', guard)
        self.assertIn('sessionDescription', guard)
        self.assertIn('return owner', guard)

    def test_editor_authority_survives_detached_and_read_aborted_presentations(self):
        code='\n'.join(app_function_source(prefix) for prefix in (
            'function fieldSetupValues(','function fieldSetupCapture(',
            'function fieldSetupEditorDirty(','function fieldSetupReconcileWrite(','function fieldSetupDirtyGuard(',
            'function fieldSetupOwn(','function fieldSetupClose('))
        script=r"""
let fieldSetupOwner=null,fieldSetupDraft=null;
const setupText=(key,fallback)=>fallback,fieldSetupTrackEntry=()=>{},fieldSetupEntry=()=>({key:'entry'}),setupValidate=()=>{},syncSaveLock=()=>{};
const section=()=>({isConnected:true,setupBaseline:{antenna_height_m:'2',reference_frame:'',reference_frame_epoch:''},inputs:[{name:'antenna_height_m',value:'2'},{name:'reference_frame',value:''},{name:'reference_frame_epoch',value:''}],querySelectorAll(){return this.inputs;}});
"""+code+r"""
const first=section(),network=new AbortController(),owner=fieldSetupOwn(first,{path:'measure/setup'},network.signal);
first.inputs[1].value='actual typed draft';fieldSetupDirtyGuard();first.isConnected=false;network.abort();
const detached={guard:fieldSetupDirtyGuard()===owner,alive:owner.alive(),editorAborted:owner.signal.aborted,readAborted:owner.presentationSignal.aborted,draft:fieldSetupDraft.values.reference_frame};
const replacement=section(),again=fieldSetupOwn(replacement,{path:'measure/setup'},new AbortController().signal);
const current={same:again===owner,value:replacement.inputs[1].value,baseline:replacement.setupBaseline.reference_frame,dirty:fieldSetupDirtyGuard()===owner};
fieldSetupClose(owner);const closed={alive:owner.alive(),aborted:owner.signal.aborted,guard:fieldSetupDirtyGuard(),draft:fieldSetupDraft};
console.log(JSON.stringify({detached,current,closed}));
"""
        self.assertEqual(self.node(script),dict(
            detached=dict(guard=True,alive=True,editorAborted=False,readAborted=True,draft='actual typed draft'),
            current=dict(same=True,value='actual typed draft',baseline='',dirty=True),
            closed=dict(alive=False,aborted=True,guard=None,draft=None)))

    def test_clean_reads_rebase_but_dirty_and_newer_write_authority_survive(self):
        code='\n'.join(app_function_source(prefix) for prefix in (
            'function fieldSetupValues(','function fieldSetupCapture(',
            'function fieldSetupReconcileWrite(','function fieldSetupEditorDirty(',
            'function fieldSetupReadStart(','function fieldSetupReadCurrent(',
            'function fieldSetupWriteStart(','function fieldSetupWriteEnd(',
            'function fieldSetupOwn(','function fieldSetupClose('))
        script=r"""
let fieldSetupOwner=null,fieldSetupDraft=null;
const fieldSetupTrackEntry=()=>{},fieldSetupEntry=()=>({key:'entry'}),setupValidate=()=>{},syncSaveLock=()=>{};
const make=(frame='',epoch='',height='2')=>({isConnected:true,setupBaseline:{antenna_height_m:height,reference_frame:frame,reference_frame_epoch:epoch},inputs:[{name:'antenna_height_m',value:height},{name:'reference_frame',value:frame},{name:'reference_frame_epoch',value:epoch}],querySelectorAll(){return this.inputs;}}),signal=()=>new AbortController().signal;
"""+code+r"""
const first=make(),owner=fieldSetupOwn(first,{path:'measure/setup'},signal()),fresh=fieldSetupReadStart(owner),remote=make('Remote frame','2022.5');first.isConnected=false;
fieldSetupOwn(remote,{path:'measure/setup'},signal(),fresh);fieldSetupCapture(owner);
const clean={values:{...owner.draft.values},baseline:{...owner.draft.baseline},dirty:fieldSetupEditorDirty(owner)};
remote.inputs[1].value='Intentional draft';fieldSetupCapture(owner);const dirtyRead=fieldSetupReadStart(owner),other=make('Other remote','2025.0');remote.isConnected=false;fieldSetupOwn(other,{path:'measure/setup'},signal(),dirtyRead);
const dirty={frame:owner.draft.values.reference_frame,baseline:owner.draft.baseline.reference_frame,dirty:fieldSetupEditorDirty(owner)};
fieldSetupClose(owner);const original=make(),current=fieldSetupOwn(original,{path:'measure/setup'},signal()),oldRead=fieldSetupReadStart(current),write=fieldSetupWriteStart(original,['antenna_height_m','reference_frame','reference_frame_epoch']);original.isConnected=false;
fieldSetupWriteEnd(write,{values:{antenna_height_m:1.5,reference_frame:'Own acknowledged frame',reference_frame_epoch:'2015.0'}});const stale=make();fieldSetupOwn(stale,{path:'measure/setup'},signal(),oldRead);
const own={frame:current.draft.values.reference_frame,height:current.draft.values.antenna_height_m,dirty:fieldSetupEditorDirty(current),pending:current.pendingWrite};
const later=fieldSetupReadStart(current),latest=make('Latest confirmed remote','2026.0');stale.isConnected=false;fieldSetupOwn(latest,{path:'measure/setup'},signal(),later);fieldSetupCapture(current);
const after={frame:current.draft.values.reference_frame,baseline:current.draft.baseline.reference_frame,dirty:fieldSetupEditorDirty(current)};
const abandonedRead=fieldSetupReadStart(current),abandonedWrite=fieldSetupWriteStart(latest,['reference_frame']);fieldSetupClose(current);const replacement=fieldSetupOwn(make('New editor'),{path:'measure/setup'},signal());fieldSetupWriteEnd(abandonedWrite,{values:{reference_frame:'Old command'}});
const rejected=fieldSetupOwn(make('Old response'),{path:'measure/setup'},signal(),abandonedRead);
console.log(JSON.stringify({clean,dirty,own,after,fenced:{rejected,frame:replacement.draft.values.reference_frame,current:fieldSetupReadCurrent(abandonedRead,signal())}}));
"""
        self.assertEqual(self.node(script),dict(
            clean=dict(values=dict(antenna_height_m='2',reference_frame='Remote frame',reference_frame_epoch='2022.5'),baseline=dict(antenna_height_m='2',reference_frame='Remote frame',reference_frame_epoch='2022.5'),dirty=False),
            dirty=dict(frame='Intentional draft',baseline='Remote frame',dirty=True),
            own=dict(frame='Own acknowledged frame',height='1.5',dirty=False,pending=None),
            after=dict(frame='Latest confirmed remote',baseline='Latest confirmed remote',dirty=False),
            fenced=dict(rejected=None,frame='New editor',current=False)))

    def test_aborted_owners_cannot_start_a_write_or_focus_preflight(self):
        code='\n'.join(app_function_source(prefix) for prefix in (
            'async function saveFieldSetup(','async function adoptFrameSuggestion(',
            'async function saveMeasurementSamples(','async function editMeasurementGate(',
            'async function resetMeasurementGate('))
        script="let methodWrite=null,calls=0;const sectionTarget=()=>({section:{},signal:{aborted:true}});const api={put:()=>{calls++;},json:()=>{calls++;}};const ui={confirm:()=>{calls++;}};\n"+code+"\n(async()=>{await saveFieldSetup();await adoptFrameSuggestion({});await saveMeasurementSamples(5);await editMeasurementGate();await resetMeasurementGate();console.log(JSON.stringify(calls));})();"
        self.assertEqual(self.node(script),0)

    def rule_commands(self, body):
        from navigation_fixtures import run_app_node
        return run_app_node(RULE_COMMAND_PREFIXES, body, stubs=RULE_COMMAND_STUBS + tr_stub(), asynchronous=True)

    def rule_commands_mounted(self, body):
        from navigation_fixtures import run_app_node
        return run_app_node(RULE_COMMAND_PREFIXES + MOUNT_PREFIXES, body, stubs=RULE_COMMAND_STUBS + tr_stub() + MOUNT_STUBS,
                            asynchronous=True)

    def rule_commands_real_api(self, body):
        from navigation_fixtures import run_app_node
        return run_app_node(RULE_COMMAND_PREFIXES + MOUNT_PREFIXES + REAL_API_PREFIXES, body, stubs=real_api_stubs(),
                            asynchronous=True)

    def test_one_rule_command_at_a_time(self):
        out = self.rule_commands(r"""
const busy=dict.en['setup.rules_busy'],locked=[{disabled:true,reason:busy},{disabled:true,reason:busy}],free=[{disabled:false,reason:''},{disabled:false,reason:''}];
// Order 1: reset first. While its DELETE is held, an edit opens no sheet, reads nothing and sends nothing.
eq('the reason is a dictionary text in both languages',[dict.en,dict.de].map(words=>typeof words['setup.rules_busy']==='string'&&words['setup.rules_busy'].length>0),[true,true]);
page();eq('a fresh card is free',buttons(),free);
let release=hold('DELETE');const reset=resetMeasurementGate();await settled();
eq('the reset asks once',confirms.length,1);eq('locked while the reset asks',buttons(),locked);
confirms[0].settle(true);await settled();eq('the DELETE is under way',[count('CSRF'),count('DELETE')],[1,1]);
await editMeasurementGate();await settled();
eq('edit during the reset: no sheet, no read, no write',[sheets.length,count('GET'),puts.length],[0,0,0]);
eq('both buttons name the running command',buttons(),locked);
release();await reset;
eq('the reset ended',[gateRun,count('GET'),successes.length,errors.length],[null,1,1,0]);eq('free after the reset',buttons(),free);
const signal=activeController.signal,edit=editMeasurementGate();await settled();
eq('the edit sheet opens after the reset',sheets.length,1);eq('locked while the sheet is open',buttons(),locked);
field(sheets[0],'quality_window_samples').value='9';sheets[0].settle({});await edit;
eq('exactly one PUT with the typed value',puts.map(put=>[put.path,put.values.quality_window_samples]),[['/api/measurement-gate',9]]);
eq('the PUT carries the owner of the route, not the signal of the drawing',[puts[0].signal===signal,puts[0].signal.aborted],[false,false]);
eq('the edit ended',[gateRun,successes.length,errors.length],[null,2,0]);eq('free after the edit',buttons(),free);

// Order 2: edit first. While its sheet is open a reset returns at once; the card is replaced under the open sheet
// (what a finishing reset did before), and Save still sends and refreshes the card that is on the page now.
const first=main.card,second=editMeasurementGate();await settled();eq('second sheet',sheets.length,2);
await resetMeasurementGate();await settled();eq('reset during the edit: no question',confirms.length,1);
await fillGateCard(first,activeController.signal);eq('the card under the sheet was replaced',main.card!==first&&!first.isConnected,true);
eq('the replacement starts locked',buttons(),locked);
const current=main.card,reads=count('GET');release=hold('PUT');field(sheets[1],'quality_window_samples').value='11';sheets[1].settle({});await settled();
eq('Save sends although its card is gone',puts.length,2);eq('held PUT keeps the lock',buttons(),locked);
release();await second;
eq('the typed value reached the device',[puts[1].values.quality_window_samples,device.quality_window_samples],[11,11]);
eq('exactly one refresh, of the current card',[count('GET')-reads,main.card!==current,current.isConnected],[1,true,false]);
eq('the second edit ended',[gateRun,successes.length,errors.length],[null,3,0]);eq('free at the end',buttons(),free);

// A page that was left sends nothing: after the sheet, and after the token wait of the reset.
// The sheet was submitted, its result arrives after the page was left (the sheet settles with its own history step).
const third=editMeasurementGate();await settled();field(sheets[2],'quality_window_samples').value='13';sheets[2].settle({});leave();await third;
eq('left after the sheet: no PUT, no message',[puts.length,successes.length,errors.length,gateRun],[2,3,0,null]);
page();release=hold('CSRF');const fourth=resetMeasurementGate();await settled();confirms.at(-1).settle(true);await settled();
eq('the reset waits for its token',[count('CSRF'),count('DELETE')],[2,1]);
leave();release();await fourth;
eq('left during the token wait: no DELETE, no message',[count('DELETE'),successes.length,errors.length,gateRun],[1,3,0,null]);
// Each answer may arrive in the turn in which the page is left: the first read opens no sheet, the confirmed question
// fetches no token, the answer of a sent DELETE reports and reads nothing. A redraw before the sheet opens no sheet either.
for(const end of [leave,redraw]){page();let sheetsBefore=sheets.length;const fifth=editMeasurementGate();end();await fifth;
eq('ended with the first read: no sheet',[sheets.length-sheetsBefore,gateRun],[0,null]);}
page();let tokens=count('CSRF');const sixth=resetMeasurementGate();await settled();confirms.at(-1).settle(true);leave();await sixth;
eq('left with the confirmation: no token, no DELETE',[count('CSRF')-tokens,count('DELETE'),gateRun],[0,1,null]);
page();release=hold('DELETE');const seventh=resetMeasurementGate();await settled();confirms.at(-1).settle(true);await settled();
const before=[count('GET'),deviations.length];leave();release();await seventh;
eq('left after the DELETE was sent: it is not repeated, nothing is shown or read',[count('DELETE'),count('GET')-before[0],deviations.length-before[1],successes.length,errors.length,gateRun],[2,0,0,3,0,null]);
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_a_redraw_keeps_a_submitted_rule_command(self):
        # R-166 finding 1: a redraw (language, offline/online, hidden/visible) ends the drawing, not the command. Whether
        # the sheet's result, the token or the answer comes after the redraw, the Save and the reset are sent and reported
        # once and the card on the page then shows the device value; leaving the route before the emission sends nothing.
        out = self.rule_commands(r"""
const free=[{disabled:false,reason:''},{disabled:false,reason:''}],shown=()=>walk(main.card).filter(node=>node.tag==='dd')[1].attrs.textRaw;
const since=()=>{const at=[puts.length,count('DELETE'),successes.length,errors.length];return()=>[puts.length-at[0],count('DELETE')-at[1],successes.length-at[2],errors.length-at[3]];};
let value=20;
for(const order of ['sheet','token','emission']){
 page();let delta=since(),release=order==='sheet'?()=>{}:hold(order==='token'?'TOKEN':'PUT'),sheet=opened(sheets),run=editMeasurementGate();await sheet;
 const point=arrived(order==='token'?'TOKEN':'PUT');field(sheets.at(-1),'quality_window_samples').value=String(++value);sheets.at(-1).settle({});
 if(order!=='sheet')await point;redraw();release();await run;await settled();
 eq(order+': the Save is sent once and reported, the card shows the device value',[delta(),gateRun,shown(),buttons()],[[1,0,1,0],null,String(value),free]);
 const last=puts.at(-1)||{signal:activeController.signal};
 eq(order+': the write is owned by the route, not by the drawing',[last.signal===activeController.signal,last.signal.aborted],[false,false]);
 if(order==='sheet')continue;
 page();delta=since();release=hold(order==='token'?'CSRF':'DELETE');const question=opened(confirms);run=resetMeasurementGate();await question;
 const asked=arrived(order==='token'?'CSRF':'DELETE');confirms.at(-1).settle(true);await asked;redraw();release();await run;await settled();
 eq(order+': the reset is sent once and reported, the card shows the device value',[delta(),gateRun,shown(),buttons()],[[0,1,1,0],null,'5',free]);
}
// Leaving the route while the write waits for its token: nothing is sent, nothing is said.
page();let delta=since(),release=hold('TOKEN'),sheet=opened(sheets),run=editMeasurementGate();await sheet;const token=arrived('TOKEN');field(sheets.at(-1),'quality_window_samples').value='29';sheets.at(-1).settle({});await token;
leave();release();await run;await settled();
eq('left before the token: no PUT, no message',[delta(),gateRun],[[0,0,0,0],null]);
page();eq('a later command has a living owner again',[shown()],['5']);sheet=opened(sheets);run=editMeasurementGate();await sheet;sheets.at(-1).settle({});await run;
eq('the next Save is sent',[puts.at(-1).signal.aborted,successes.length>0],[false,true]);
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_only_the_newest_refresh_has_authority(self):
        # R-166 finding 2: a Save of 9 whose page is drawn again during its PUT leaves the new card a refresh after it
        # (held, it carries 9). A newer Save of 11 starts and its refresh is held too. Whatever the reply order, the page
        # ends on 11; an older refresh that fails says nothing, also not before the newer refresh has answered.
        out = self.rule_commands(r"""
const free=[{disabled:false,reason:''},{disabled:false,reason:''}],shown=()=>walk(main.card).filter(node=>node.tag==='dd')[1].attrs.textRaw;
const race=async(order,lateError)=>{page();device.quality_window_samples=7;const before=[successes.length,errors.length];
 const put=hold('PUT'),first=opened(sheets),a=editMeasurementGate();await first;const sent=arrived('PUT');field(sheets.at(-1),'quality_window_samples').value='9';sheets.at(-1).settle({});await sent;
 page();const older=hold('GET'),olderSent=arrived('GET');put();await a;await olderSent;
 const second=opened(sheets),b=editMeasurementGate();await second;field(sheets.at(-1),'quality_window_samples').value='11';const newer=hold('GET'),newerSent=arrived('GET');sheets.at(-1).settle({});await newerSent;
 eq(order+': both refreshes are under way',[device.quality_window_samples,Boolean(gateRun)],[11,true]);
 const releaseOlder=async()=>{if(lateError)refusals.GET=new Error('older refresh failed');older();await settled();};
 if(order==='newer first'){newer();await b;await settled();await releaseOlder();}else{await releaseOlder();newer();await b;await settled();}
 return[shown(),gateRun,buttons(),successes.length-before[0],errors.length-before[1]];};
for(const order of ['older first','newer first'])eq(order+': the page shows the newest Save',await race(order,false),['11',null,free,2,0]);
for(const order of ['older first','newer first'])eq(order+': a failing older refresh changes nothing',await race(order,true),['11',null,free,2,0]);
// Starting a command invalidates every earlier refresh: one that fails while the newer sheet is open says nothing.
page();const put=hold('PUT'),first=opened(sheets),a=editMeasurementGate();await first;const sent=arrived('PUT');sheets.at(-1).settle({});await sent;
page();const older=hold('GET'),olderSent=arrived('GET');put();await a;await olderSent;
const second=opened(sheets),b=editMeasurementGate();await second;const before=errors.length;refusals.GET=new Error('older refresh failed');older();await settled();
eq('an older refresh failing during a newer command: silent, the command still runs',[errors.length-before,Boolean(gateRun),sheets.at(-1).open],[0,true,true]);
sheets.at(-1).settle(null);await b;eq('the newer command ends',[gateRun,buttons()],[null,free]);
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_the_card_ends_on_a_read_issued_after_the_last_command(self):
        # R-166 round 2 (one rule): a read applies only if no command started or ended since it was issued and it is the
        # newest; every end of a command issues one fresh read of the open page. Save 9, a redraw (card 7), its refresh
        # held; a second command ends without a write (Cancel, a refusal before emission, a cancelled reset). In both
        # orders the card ends on 9; the one success is the Save's own answer.
        out = self.rule_commands(r"""
const free=[{disabled:false,reason:''},{disabled:false,reason:''}],shown=()=>walk(main.card).filter(node=>node.tag==='dd')[1].attrs.textRaw;
const saved=async()=>{page();device.quality_window_samples=7;const put=hold('PUT'),first=opened(sheets),a=editMeasurementGate();await first;const sent=arrived('PUT');
 field(sheets.at(-1),'quality_window_samples').value='9';sheets.at(-1).settle({});await sent;page();const refresh=hold('GET'),refreshSent=arrived('GET');put();await a;await refreshSent;return refresh;};
const strand=async(second,order)=>{const before=[successes.length,errors.length,puts.length],refresh=await saved();
 eq(second+', '+order+': the redrawn card shows the old rules while its refresh is held',shown(),'7');
 const asked=opened(second==='reset'?confirms:sheets),b=second==='reset'?resetMeasurementGate():editMeasurementGate();await asked;
 const end=async()=>{if(second==='reset')confirms.at(-1).settle(false);else if(second==='cancel')sheets.at(-1).settle(null);
  else{refusals.TOKEN=Object.assign(new Error('Request cancelled'),{name:'AbortError',notEmitted:true});sheets.at(-1).settle({});}await b;await settled();};
 if(order==='refresh first'){refresh();await settled();await end();}else{await end();refresh();await settled();}
 return[shown(),gateRun,buttons(),successes.length-before[0],errors.length-before[1],puts.length-before[2]];};
for(const second of ['cancel','refusal','reset'])for(const order of ['refresh first','end first'])
 eq(second+', '+order+': the card ends on the device value',await strand(second,order),['9',null,free,1,0,1]);
// A held read released after the page was left changes nothing and issues nothing.
let refresh=await saved();const card=main.card,reads=count('GET'),said=[successes.length,errors.length];leave();refresh();await settled();
eq('left: the late read changes nothing and issues nothing',[shown(),main.card===card,count('GET')-reads,successes.length-said[0],errors.length-said[1]],['7',true,0,0,0]);
// An older read's error after a newer successful command: the success message and the new value stay.
refresh=await saved();refusals.GET=null;const late=Object.assign(new Error('older read failed'),{status:500});
const second=opened(sheets),b=editMeasurementGate();await second;field(sheets.at(-1),'quality_window_samples').value='11';sheets.at(-1).settle({});await b;await settled();
const now=[successes.length,errors.length];refusals.GET=late;refresh();await settled();
eq('an older read failing after a newer Save: silent, the newer value stays',[shown(),successes.length-now[0],errors.length-now[1],gateRun],['11',0,0,null]);
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_a_command_ending_during_the_skeleton_issues_its_fresh_read(self):
        # R-173 finding 1: a redraw shows its skeleton while its rules read (held with the old rules 7, or failing) or its
        # field setup read is held; a Save of 9 / a reset to 5 ends meanwhile. The end issues exactly one fresh read at
        # once, the page is drawn from its answer, the held read changes nothing when it comes, nothing is read again.
        out = self.rule_commands_mounted(r"""
for(const kind of ['save','reset'])for(const held of ['rules read','failing rules read','setup read']){
 const label=kind+', '+held,value=kind==='save'?'9':'5',name=held==='setup read'?'SETUP':'GET';page();device.quality_window_samples=7;
 const before=[puts.length,count('DELETE'),successes.length,errors.length],command=kind==='save'?await beginSave(9):await beginReset();
 const release=hold(name,held==='failing rules read'?new Error('held read failed'):undefined),started=arrived(name),drawing=redrawn();await started;await settled();
 const reads=count('GET'),setups=count('SETUP');eq(label+': the skeleton is the page',shown(),null);
 command.put();await command.run;await settled();
 eq(label+': the end issues one fresh read at once',count('GET')-reads,1);
 eq(label+': the page is drawn from it while the held read waits',shown(),name==='GET'?value:null);
 release();await drawing;await settled();
 eq(label+': the page ends on the fresh read, nothing is read again',[shown(),count('GET')-reads,count('SETUP')-setups,gateRun],[value,1,0,null]);
 eq(label+': one write, its own message, no error',[puts.length-before[0]+count('DELETE')-before[1],successes.length-before[2],errors.length-before[3]],[1,1,0]);
}
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_a_read_error_acts_only_under_the_rule_of_its_answer(self):
        # R-173 finding 2: an error of a read changes the page only in the step in which its answer could: newest read, no
        # command started or ended since, page open. Every displayed error is recorded with the counter of that moment.
        out = self.rule_commands_mounted(r"""
// The refresh after a Save fails; the page is left some microtask turns after the error came: it is reported only
// while the page is open (when it is, then at once), never after leaving.
for(let turns=0;turns<=12;turns++){
 page();device.quality_window_samples=7;const command=await beginSave(9);page();const at=[];
 const release=hold('GET',lateError('late read failed',at,()=>activeController.signal.aborted?'after leaving':'open')),started=arrived('GET');command.put();await command.run;await started;
 release();for(let i=0;i<turns;i++)await Promise.resolve();leave();await settled();
 eq('left '+turns+' turns after the error: nothing is reported after leaving',at.filter(value=>value!=='open'),[]);
}
// The refresh after a Save fails while a method tap runs; the tap ends just before or after the error comes (both
// orders, several turns apart). The error is shown only while it is still the newest read, never after the tap's end;
// the card ends on the tap's fresh read.
for(const order of ['tap ends first','error first'])for(let turns=0;turns<=8;turns++){
 const label=order+', '+turns+' turns';page();device.quality_window_samples=7;const command=await beginSave(9);
 const releaseTap=hold('PUT'),tapSent=arrived('PUT'),tap=saveMeasurementSamples(10);await tapSent;const at=[];
 const releaseRead=hold('GET',lateError('older read failed',at)),readSent=arrived('GET');command.put();await readSent;const issued=gateRefresh,said=successes.length;
 if(order==='tap ends first'){releaseTap();for(let i=0;i<turns;i++)await Promise.resolve();releaseRead();}else{releaseRead();for(let i=0;i<turns;i++)await Promise.resolve();releaseTap();}
 await tap;await command.run;await settled();
 eq(label+': an error is shown only at the counter of its read',at.filter(value=>value!==issued),[]);
 eq(label+': the card ends on the tap\'s fresh read, the tap reports once',[shown(),successes.length-said,gateRun],['9',1,null]);
}
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_command_ends_while_a_redraw_waits_for_a_field_write_issue_their_fresh_reads(self):
        # R-175 finding 1 (the reviewer's probe, real request wrapper): a redraw waits on its skeleton for an older field
        # setup write; a rule Save of 9 and a method tap end meanwhile. Each end issues exactly one fresh read at once; once
        # the write has settled, only the field setup is read again and the page is drawn from the newest read (also when
        # the device changed in between: another client's 11).
        out = self.rule_commands_real_api(r"""
for(const foreign of [null,11]){
 const label=foreign?'changed on the device':'unchanged';page();device.quality_window_samples=7;fieldSetupOwner=null;
 const command=await beginSave(9),said=[successes.length,errors.length];
 const releaseTap=hold('PUT'),tapSent=arrived('PUT'),tap=saveMeasurementSamples(10);await tapSent;
 let finish;const pending=new Promise(resolve=>{finish=()=>{fieldSetupOwner.pendingWrite=null;resolve();};});
 fieldSetupOwner={readSerial:0,writeRevision:1,pendingWrite:pending,alive:()=>true,departing:false};
 let done=false;const drawing=redrawn().then(()=>{done=true;});await settled();const reads=count('GET'),setups=count('SETUP');
 eq(label+': the redraw waits for the field write on its skeleton, its rules read stays in force',[shown(),done,Boolean(gateMount)],[null,false,true]);
 command.put();await command.run;await settled();
 eq(label+': the Save ends: exactly one fresh read at once',[count('GET')-reads,shown()],[1,null]);
 if(foreign)device.quality_window_samples=foreign;releaseTap();await tap;await settled();
 eq(label+': the tap ends: exactly one fresh read at once',[count('GET')-reads,shown()],[2,null]);
 finish();await drawing;await settled();
 eq(label+': the write settles: the field setup is read again, the page ends on the newest read',
  [shown(),done,count('GET')-reads,count('SETUP')-setups,gateMount],[String(foreign||9),true,2,1,null]);
 eq(label+': each command reports once, no error',[successes.length-said[0],errors.length-said[1],gateRun],[2,0,null]);
}
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_an_outdated_mount_error_never_reaches_the_router(self):
        # R-175 finding 2 (the reviewer's three-attempt probe, real request wrapper and router): the first two attempts of a
        # mount fail, the third attempt's rules read fails as well; a rule Save of 9 ends some microtask turns after that
        # error came and issues its fresh read. The router retries or shows its notice only for an error that is still
        # valid when it acts (counter of its read); an outdated error is dropped. Either way the fresh read draws the card.
        out = self.rule_commands_real_api(r"""
const attempt=async turns=>{page();store.state.live={};device.quality_window_samples=7;
 const command=await beginSave(9),at=[],before=[successes.length,errors.length,notices.length];
 refusals.GET=new Error('first mount failure');const drawing=renderRoute();await settled();
 eq(turns+' turns: the first failure is retried',retries().length,1);refusals.GET=new Error('second mount failure');runRetry();await settled();
 eq(turns+' turns: the second failure is retried',retries().length,1);
 const release=hold('GET',lateError('third mount read failed',at)),started=arrived('GET');runRetry();await started;await settled();
 const issued=gateRefresh,reads=count('GET'),setups=count('SETUP');release();for(let i=0;i<turns;i++)await Promise.resolve();
 command.put();await command.run;await drawing;await settled();
 return{issued,at,reads:count('GET')-reads,setups:count('SETUP')-setups,shown:shown(),notices:notices.length-before[2],
  successes:successes.length-before[0],errors:errors.length-before[1],retries:retries().length};};
// The probe: the error is issued at its counter, the Save ends one turn after it came.
const probe=await attempt(1);
eq('probe: no critical notice, the card shows 9 from the one fresh read, the Save reports once',
 [probe.at,probe.notices,probe.shown,probe.reads,probe.setups,probe.successes,probe.errors,probe.retries],[[],0,'9',1,0,1,0,0]);
for(let turns=0;turns<=8;turns++){const result=await attempt(turns);
 eq(turns+' turns: an error acts only at the counter of its read',result.at.filter(value=>value!==result.issued),[]);
 // A notice the router showed for a still valid error is replaced by the fresh read of the later end, too.
 eq(turns+' turns: the card ends on the one fresh read',[result.shown,result.reads,result.notices===result.at.length],['9',1,true]);
 eq(turns+' turns: the Save reports once, no further retry',[result.successes,result.errors,result.retries],[1,0,0]);
}
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_a_mount_draws_in_the_step_of_its_check(self):
        # R-176 (the reviewer's probes, real request wrapper and router): a mount's held rules read (GET) or field setup
        # read (SETUP) is released; a rule Save of 9 ends 0-12 microtask turns later (or before), or the page is left.
        # The mount draws only in the step in which its answer is still valid: the card ends on the Save's fresh read
        # (never the older 7), and a page left meanwhile is never overwritten by the field setup.
        out = self.rule_commands_real_api(r"""
for(const order of ['read first','save first'])for(const held of ['GET','SETUP'])for(let turns=0;turns<=12;turns++){
 const label=order+', '+held+' +'+turns;testRoute.view='field-setup';testRoute.path='measure/setup';page();store.state.live={};
 fieldSetupOwner=null;device.quality_window_samples=7;const command=await beginSave(9),said=[successes.length,errors.length,notices.length];
 const release=hold(held),started=arrived(held),drawing=renderRoute();await started;await settled();const reads=count('GET');
 if(order==='read first'){release();for(let i=0;i<turns;i++)await Promise.resolve();command.put();}
 else{command.put();for(let i=0;i<turns;i++)await Promise.resolve();release();}
 await command.run;await drawing;await settled();
 eq(label+': the card ends on the Save\'s one fresh read',[shown(),count('GET')-reads,gateMount,gateRun],['9',1,null,null]);
 eq(label+': the Save reports once, no error, no notice',[successes.length-said[0],errors.length-said[1],notices.length-said[2]],[1,0,0]);
}
VIEW_MOUNTS.other=async()=>{replace(main,h('other-page',{}));};
for(const held of ['GET','SETUP'])for(let turns=0;turns<=16;turns++){
 const label='left, '+held+' +'+turns;testRoute.view='field-setup';testRoute.path='measure/setup';page();store.state.live={};fieldSetupOwner=null;
 const said=[errors.length,notices.length],release=hold(held),started=arrived(held),drawing=renderRoute();await started;await settled();
 release();for(let i=0;i<turns;i++)await Promise.resolve();testRoute.view='other';testRoute.path='other';const moving=renderRoute();
 await drawing;await moving;await settled();
 eq(label+': the destination stays the page, nothing of the field setup is drawn over it',[shown(),store.state.route.view,errors.length-said[0],notices.length-said[1]],[null,'other',0,0]);
}
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_rule_lock_is_released_on_every_failure(self):
        out = self.rule_commands(r"""
const free=[{disabled:false,reason:''},{disabled:false,reason:''}],failed=text=>Object.assign(new Error(text),{status:500});
const editWith=async()=>{const run=editMeasurementGate();await settled();if(sheets.at(-1)&&sheets.at(-1).open)sheets.at(-1).settle({});await run;};
const resetWith=async()=>{const run=resetMeasurementGate();await settled();confirms.at(-1).settle(true);await run;};
page();
refusals.GET=failed('first read');await editWith();eq('edit: first read',[gateRun,errors,buttons(),sheets.length],[null,['first read'],free,0]);
refusals.PUT=failed('write');await editWith();eq('edit: write',[gateRun,errors.length,errors.at(-1),buttons(),puts.length],[null,2,'write',free,1]);
let reads=count('GET');refusals.GET=null;await editWith();reads=count('GET')-reads;eq('a normal edit follows',[gateRun,errors.length,successes.length,reads],[null,2,1,2]);
const pending=editMeasurementGate();await settled();refusals.GET=failed('refresh');sheets.at(-1).settle({});await pending;
eq('edit: refresh read',[gateRun,errors.length,errors.at(-1),buttons()],[null,3,'refresh',free]);
refusals.CSRF=failed('token');await resetWith();eq('reset: token',[gateRun,errors.length,errors.at(-1),buttons(),count('DELETE')],[null,4,'token',free,0]);
refusals.DELETE=failed('delete');await resetWith();eq('reset: delete',[gateRun,errors.length,errors.at(-1),buttons()],[null,5,'delete',free]);
await resetWith();eq('a normal reset follows',[gateRun,errors.length,successes.length,count('DELETE')],[null,5,3,2]);
// A write that was certainly never sent (the owner ended first) is silent; any other failure of a live page is reported.
refusals.PUT=Object.assign(new Error('Request cancelled'),{name:'AbortError',notEmitted:true});await editWith();
eq('never sent: silent, released',[gateRun,errors.length,buttons()],[null,5,free]);
refusals.PUT=Object.assign(new Error('Request cancelled'),{name:'AbortError'});await editWith();
eq('a cancelled sent write is reported',[gateRun,errors.length,errors.at(-1)],[null,6,'Request cancelled']);
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_card_mounted_during_a_foreign_rule_command_owns_its_refresh(self):
        out = self.rule_commands(r"""
const busy=dict.en['setup.rules_busy'],locked=[{disabled:true,reason:busy},{disabled:true,reason:busy}],free=[{disabled:false,reason:''},{disabled:false,reason:''}];
const start=async()=>{page();const run=editMeasurementGate();await settled();const release=hold('PUT');sheets.at(-1).settle({});await settled();return{run,release,reads:count('GET')};};
// The command's page is replaced while its PUT is held: the new card starts locked and refreshes itself once.
let command=await start(),card=page();
eq('a card mounted meanwhile starts locked',buttons(),locked);
command.release();await command.run;await settled();
eq('one refresh by the new card, none by the ended page',[count('GET')-command.reads,main.card!==card,gateRun],[1,true,null]);
eq('the answer is reported once on the page that is there now',[successes.length,errors.length],[1,0]);eq('the refreshed card is free',buttons(),free);
// Its refresh fails: one message, the card keeps its values and is free.
command=await start();card=page();refusals.GET=new Error('refresh refused');command.release();await command.run;await settled();
eq('a failed refresh is reported once',[errors,main.card===card,card.isConnected,gateRun],[['refresh refused'],true,true,null]);eq('the kept card is free',buttons(),free);
// Its page ends before the refresh answers: nothing is reported, nothing is replaced.
command=await start();card=page();const release=hold('GET');command.release();await command.run;await settled();
eq('the refresh is under way',count('GET')-command.reads,1);
activeController.abort();refusals.GET=new Error('late');release();await settled();
eq('an ended card is silent',[errors.length,main.card===card,gateRun],[1,true,null]);
// Its card was replaced by a newer one of the same living page before the refresh fails: the old card is silent.
command=await start();card=page();const stale=hold('GET');command.release();await command.run;await settled();
mount(gateCard({values:{...device},deviations:[]},activeController.signal));refusals.GET=new Error('stale');stale();await settled();
eq('a replaced card reports nothing',[errors.length,main.card!==card,card.isConnected],[1,true,false]);
// Its page ends before the command settles: no refresh at all.
command=await start();card=page();activeController.abort();command.release();await command.run;await settled();
eq('no refresh for an ended card',[count('GET')-command.reads,errors.length],[0,1]);
// The command's own page never refreshes twice: the card it replaces itself is not a foreign one.
page();const reads=count('GET'),own=editMeasurementGate();await settled();sheets.at(-1).settle({});await own;await settled();
eq('own command: the first read and one refresh',count('GET')-reads,2);
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_changed_rule_sheet_asks_once_and_stay_keeps_the_values(self):
        out = self.rule_commands(r"""
eq('the question is a dictionary text in both languages',[dict.en,dict.de].map(words=>typeof words['setup.rules_discard']==='string'&&words['setup.rules_discard'].length>0),[true,true]);
page();const signal=activeController.signal,edit=editMeasurementGate();await settled();
const sheet=sheets[0],guard=sheet.node.closeGuard,input=field(sheet,'quality_window_samples');
eq('the sheet has a close guard',typeof guard,'function');
eq('unchanged: closes without a question',[guard(),confirms.length],[true,0]);
input.value='9';
const first=guard(),second=guard();
eq('changed: one question for two close requests',[confirms.length,first===second],[1,true]);
eq('the question',[confirms[0].options.title,confirms[0].options.cancelLabel,confirms[0].options.danger,confirms[0].options.signal===signal],
  [dict.en['setup.rules_discard'],dict.en['shell.sign_out_stay'],true,true]);
confirms[0].settle(false);
eq('Stay: the sheet does not close, the value stays',[await first,input.value,sheet.open,puts.length],[false,'9',true,0]);
const again=guard();eq('a later close asks again',confirms.length,2);confirms[1].settle(true);eq('Discard closes',await again,true);
sheet.settle(null);await edit;eq('a discarded sheet sends nothing',[puts.length,gateRun,errors.length],[0,null,0]);
// Stay, then Save: the kept value is sent.
const next=editMeasurementGate();await settled();const other=sheets[1],value=field(other,'quality_window_samples');value.value='12';
const asked=other.node.closeGuard();confirms[2].settle(false);await asked;other.settle({});await next;
eq('the kept value is saved',puts.map(put=>put.values.quality_window_samples),[12]);
eq('no unhandled rejection',rejections,0);
""")
        self.assertEqual(out['failures'], [])

    def test_rules_route_is_a_focus_of_the_one_page(self):
        from navigation_fixtures import AREA_PREFIXES, APP_JS, app_line, run_app_node
        out = run_app_node(AREA_PREFIXES, r"""
const route=resolveRoute("measure/setup/rules");
eq("the rules are a focus of the field setup page",[route.view,route.page,route.path,route.params],["field-setup","field-setup","measure/setup/rules",{focus:"rules"}]);
eq("its parent is the field page",routeParent(route),{href:"/#measure",title:"Field"});
eq("no bridge row",BRIDGES.filter(row=>row.view==="measurement-rules"||row.page==="field-setup").length,0);
eq("no bridge title",Object.prototype.hasOwnProperty.call(ROUTE_META,"measurement-rules"),false);
eq("the old view name builds no hash of its own",routeHash("measurement-rules",{}),"measure");
eq("the focus keeps its hash",routeHash("field-setup",{focus:"rules"}),"measure/setup/rules");
""")
        self.assertEqual(out['failures'], [])
        self.assertNotIn('"measurement-rules":', app_line('Object.assign(VIEW_MOUNTS,'))
        self.assertNotIn('measurement-rules', app_line('const VIEW_MOUNTS='))
        for gone in ('mountRulesRoute', 'mountMeasurementRules', 'setup-rules-layout', 'rulesDetail'):
            self.assertNotIn(gone, APP_JS, gone)
        self.assertNotIn('setup-rules-layout', (ROOT / 'app.css').read_text())
        self.assertIn("focus===\"rules\"?card&&card.querySelector('[data-action=\"edit-rules\"]')", app_function_source('async function mountFieldSetup('))

    def test_setup_mount_is_never_shared_with_another_view(self):
        # R-108: shellReplaceMount writes in place only between routes of one mount. The field setup guard is safe
        # as long as no route outside the page shares a mount with a route inside it. Routes, not view names.
        from navigation_fixtures import app_declarations
        tables = app_declarations(('const VIEW_MOUNTS=', 'Object.assign(VIEW_MOUNTS,'))
        routes = app_declarations(('const MEASURE_ROUTE=', 'const ROUTES=', 'const BRIDGES=',
                                   'function bridgeRow(', 'function resolveRoute(', 'function routeHash(', 'function fieldSetupInternal('))
        later = [line for line in (ROOT / 'app.js').read_text().split('\n') if line.startswith('VIEW_MOUNTS[')]
        script = r"""
// Every free name of the mount tables is its own stub function, so two views are equal only if the app says so.
const names={},scope=new Proxy({},{has:(_,key)=>typeof key==="string"&&!(key in globalThis)&&key!=="VIEW_MOUNTS",get:(_,key)=>typeof key==="string"?names[key]||(names[key]=function(){}):undefined});
const VIEW_MOUNTS=new Function("scope","with(scope){"+""" + json.dumps(tables + '\n' + '\n'.join(later)) + r"""+"\nreturn VIEW_MOUNTS;}")(scope);
""" + routes + r"""
const paths=new Set();
for(const route of ROUTES){const path=route.path.replace(":id","p1");paths.add(path);for(const focus of route.focus||[])paths.add(path+"/"+focus);}
for(const row of BRIDGES)paths.add(routeHash(row.page,{id:"p1",focus:row.focus||undefined}));
const sample=[...paths].map(path=>({path,route:resolveRoute(path)})),inside=sample.filter(item=>fieldSetupInternal(item.route)),outside=sample.filter(item=>!fieldSetupInternal(item.route));
const mixedPairs=table=>inside.flatMap(a=>outside.filter(b=>table[a.route.view]&&table[a.route.view]===table[b.route.view]).map(b=>[a.path,b.path]));
const display=resolveRoute("device/display").view,mutant=Object.assign({},VIEW_MOUNTS,{[display]:VIEW_MOUNTS["field-setup"]});
console.log(JSON.stringify({inside:inside.map(item=>item.path),outside:outside.map(item=>item.path),mounted:inside.every(item=>typeof VIEW_MOUNTS[item.route.view]==="function"),
 mixed:mixedPairs(VIEW_MOUNTS),mutant:mixedPairs(mutant),display,views:Object.keys(VIEW_MOUNTS).length}));
"""
        got = self.node(script)
        for path in ('measure/setup', 'measure/setup/rules', 'measure/setup/frame'):
            self.assertIn(path, got['inside'])
        self.assertIn('device/display', got['outside'])
        self.assertTrue(got['inside'] and got['outside'] and got['mounted'], got)
        self.assertGreater(got['views'], 5)
        self.assertEqual(got['mixed'], [])
        # The check must see a shared mount: the view that device/display resolves to today gets the setup mount.
        self.assertIn(['measure/setup', 'device/display'], got['mutant'])
        source = (ROOT / 'src/76-field-setup.js').read_text()
        for call in ('shell.replaceMount(', 'shell.replaceRoute(', 'shell.onFocus('):
            self.assertNotIn(call, source)

    def test_setup_and_rules_share_one_dirty_owner(self):
        # A rules refresh replaces only the rules section: the editor, its draft and the very input nodes stay.
        from navigation_fixtures import run_app_node
        prefixes = ('const setupText=', 'function setupCard(', 'function setupRuleRows(', 'function gateCard(', 'async function fillGateCard(',
                    'let gateRun=', 'function syncGateLock(', 'function gateCardLock(', 'function fieldSetupValues(', 'function fieldSetupCapture(',
                    'function fieldSetupReconcileWrite(', 'function fieldSetupEditorDirty(', 'function fieldSetupDirtyGuard(', 'function fieldSetupOwn(')
        out = run_app_node(prefixes, r"""
const queried=[],lookup=main.querySelector.bind(main);main.querySelector=selector=>{queried.push(selector);return lookup(selector);};
const old=mount(gateCard({values:{...device},deviations:[]},activeController.signal));
const owner=fieldSetupOwn(section,{path:"measure/setup"},activeController.signal),height=section.inputs[0];
height.value="1.85";device.quality_window_samples=12;
await fillGateCard(old,activeController.signal);
eq("the rules section was replaced",[main.card!==old,old.isConnected,main.card.attrs["data-card"]],[true,false,"gate"]);
eq("the new section shows the new rule",walk(main.card).some(node=>node.attrs.textRaw==="12"),true);
eq("the editor is the same",[fieldSetupOwner===owner,owner.alive(),section.setupEditor===owner],[true,true,true]);
eq("the guard still owns a dirty draft",[fieldSetupDirtyGuard()===owner,fieldSetupEditorDirty(owner)],[true,true]);
eq("the typed value and its node stay",[section.inputs[0]===height,height.value,owner.draft.values.antenna_height_m,owner.draft.baseline.antenna_height_m],[true,"1.85","1.85","2"]);
eq("the refresh looked up the method card only",queried,['[data-card="method"]']);
""", stubs=RULE_COMMAND_STUBS + tr_stub() + r"""
let fieldSetupOwner=null,fieldSetupDraft=null;
const fieldSetupTrackEntry=()=>{},fieldSetupEntry=()=>({key:"entry"}),setupValidate=()=>{},syncSaveLock=()=>{},currentRoute=()=>({path:"measure/setup"});
const editMeasurementGate=()=>{},resetMeasurementGate=()=>{};
const section={isConnected:true,setupBaseline:{antenna_height_m:"2",reference_frame:"",reference_frame_epoch:""},inputs:[{name:"antenna_height_m",value:"2"},{name:"reference_frame",value:""},{name:"reference_frame_epoch",value:""}],querySelectorAll(){return this.inputs;}};
""", asynchronous=True)
        self.assertEqual(out['failures'], [])

    def test_intro_is_one_sentence_without_the_scope_phrase(self):
        # The page says once whom the values apply to; "for new measurements" belongs to the save state alone.
        texts = self.node("const d=require('./i18n.js').dictionaries;console.log(JSON.stringify(['en','de'].map(l=>[d[l]['setup.intro'],d[l]['ui.new_measurements_only']])));")
        for intro, scope in texts:
            self.assertIsInstance(intro, str)
            self.assertRegex(intro, r'^[^.!?]+[.]$')
            self.assertNotIn('\n', intro)
            self.assertNotIn(scope.lower(), intro.lower())
        self.assertNotIn('new measurements', texts[0][0].lower())
        self.assertNotIn('neue messungen', texts[1][0].lower())
        mount = app_function_source('async function mountFieldSetup(')
        self.assertIn('h("p",{class:"field-setup-intro",textRaw:tr("setup.intro")})', mount)
        self.assertNotIn('shell.setHeader', mount)
        self.assertNotIn('/#device/display', mount)
        src = (ROOT / 'src/76-field-setup.js').read_text()
        self.assertNotIn('scope-badge', src)
        self.assertNotIn('ui.new_measurements_only', src)

    def test_method_write_that_was_never_sent_is_silent(self):
        # W0: the method PUT is owned by the field-setup route (R-166), not by the drawing of its click: a redraw keeps
        # that owner, leaving the route ends it. Only the mark of the write boundary means "never sent".
        from navigation_fixtures import METHOD_PREFIXES, STORE_STUB, run_app_node
        out = run_app_node(METHOD_PREFIXES, r"""
store.state.live={measurement_defaults:{samples:5}};store.state.route={view:"field-setup"};
const attempt=async error=>{failure=error;const before=[errors.length,successes.length];const result=await saveMeasurementSamples(10);return[result,errors.length-before[0],successes.length-before[1],methodWrite,locks.at(-1),liveMethod(store.state.live)];};
eq("the PUT carries the owner of the route",[(await attempt(null))[0],puts.length,puts[0][2].signal===controller.signal,puts[0][2].signal.aborted],[{samples:10},1,false,false]);
const owner=puts[0][2].signal;controller.abort();controller=new AbortController();store.set({route:{view:"field-setup"}});
eq("a redraw keeps the owner",owner.aborted,false);
store.set({route:{view:"device"}});eq("leaving the route ends it",owner.aborted,true);
store.set({route:{view:"field-setup"}});store.state.live={measurement_defaults:{samples:5}};
store.state.live={measurement_defaults:{samples:5}};
eq("never sent: no message, unlocked, value unchanged",await attempt(Object.assign(new Error("Request cancelled"),{name:"AbortError",notEmitted:true})),[null,0,0,null,false,5]);
eq("a cancelled sent write is reported",await attempt(Object.assign(new Error("Request cancelled"),{name:"AbortError"})),[null,1,0,null,false,5]);
eq("a refusal is reported",await attempt(new Error("refused")),[null,1,0,null,false,5]);
eq("exactly the two real failures were reported",errors,["Request cancelled","refused"]);
""", stubs=STORE_STUB + tr_stub(text=False) + r"""
const locks=[],puts=[],successes=[],errors=[];let failure=null;const gateTouch=()=>{};
const setupText=(key,fallback)=>fallback,syncMethodLock=(card,locked)=>locks.push(locked),methodFocusReturn=()=>()=>{};
let controller=new AbortController();const card={isConnected:true},sectionTarget=()=>({section:card,signal:controller.signal});
const main={querySelectorAll:()=>[]};
const api={put:(path,payload,options)=>{puts.push([path,payload,options]);return failure?Promise.reject(failure):Promise.resolve({samples:payload.samples});}};
const showSuccess=message=>successes.push(message),showError=error=>errors.push(error.message);
""", asynchronous=True)
        self.assertEqual(out['failures'], [])

    def test_changed_count_agrees_with_the_editor_dirty_rule(self):
        # The save bar counts with the rule of the pinned guard (fieldSetupEditorDirty): count > 0 exactly when dirty.
        code = '\n'.join(app_function_source(prefix) for prefix in (
            'function fieldSetupEditorDirty(', 'function fieldSetupChangedCount(', 'function fieldSetupReconcileWrite('))
        script = code + r"""
const base={antenna_height_m:'2',reference_frame:'Synthetic frame',reference_frame_epoch:'2010.0'};
const owner=values=>({draft:{baseline:Object.assign({},base),values:Object.assign({},base,values)}});
const missing=owner({});delete missing.draft.values.reference_frame_epoch;
const reconciled={draft:{baseline:Object.assign({},base),values:Object.assign({},base,{antenna_height_m:'1.80'})},writeRevision:1,
 confirmedWrite:{revision:1,fields:['antenna_height_m'],sent:{antenna_height_m:'1.80'},values:{antenna_height_m:1.8}}};
const before=[fieldSetupChangedCount(reconciled),fieldSetupEditorDirty(reconciled)];fieldSetupReconcileWrite(reconciled);
const rows=[owner({}),owner({antenna_height_m:' 2 '}),owner({antenna_height_m:''}),owner({antenna_height_m:'1.5'}),
 owner({reference_frame:'Other frame'}),owner({reference_frame_epoch:'2020.0'}),owner({antenna_height_m:'1.5',reference_frame:'Other frame'}),
 owner({antenna_height_m:'1.5',reference_frame:'Other frame',reference_frame_epoch:'2020.0'}),missing,reconciled];
console.log(JSON.stringify({counts:rows.map(fieldSetupChangedCount),agree:rows.every(row=>(fieldSetupChangedCount(row)>0)===fieldSetupEditorDirty(row)),
 before,none:[fieldSetupChangedCount(null),fieldSetupEditorDirty(null)]}));
"""
        self.assertEqual(self.node(script), dict(counts=[0, 0, 1, 1, 1, 1, 2, 3, 1, 0], agree=True, before=[1, True], none=[0, False]))

    def test_save_bar_writes_only_for_its_owner(self):
        # Only the connected section of the live editor, under its own route signal, writes the shell bar, and only when
        # "shown" changes; a clean frame adoption never shows it; every change repaints the status rows (the saved line
        # hides while the bar shows), and hiding the bar moves a focus inside it to the saved line (T2.2).
        from navigation_fixtures import run_app_node
        out = run_app_node(("let frameAdoptPending=", "let fieldSetupSaving=", "function fieldSetupWriting(",
                            "function fieldSetupChangedCount(", "function syncSaveBar("), r"""
const text=(key,count)=>dict.en[key].replace('{count}',count);
const scene=()=>{const controller=new AbortController(),section={isConnected:true,setupSignal:controller.signal,setupSave:{update:patch=>subtitles.push(patch.subtitle)},
 setupBar:{name:'bar',contains:node=>node==='in-bar'},setupSaved:{focus:()=>focused.push('saved')},setupCorrection:()=>painted.push(section.setupBarShown)};const owner={alive:()=>true,section,draft:{baseline:{antenna_height_m:'2',reference_frame:''},values:{antenna_height_m:'2',reference_frame:''}}};
 section.setupEditor=owner;return{controller,section,owner};};
const s=scene();
syncSaveBar(s.section);eq('a first clean sync hides the bar once',[calls.splice(0),painted.splice(0)],[[['empty','single',true]],[false]]);
syncSaveBar(s.section);eq('no change, no call',calls.length,0);
s.owner.draft.values.antenna_height_m='1.5';syncSaveBar(s.section);eq('a change shows the bar once and hides the saved line',[calls.splice(0),painted.splice(0)],[[['bar','single',true]],[true]]);
eq('one change',subtitles.at(-1),text('setup.change',1));
s.owner.draft.values.reference_frame='Other frame';syncSaveBar(s.section);eq('a second change keeps the bar',calls.length,0);
eq('two changes',subtitles.at(-1),text('setup.changes',2));
s.owner.draft.values=Object.assign({},s.owner.draft.baseline);active='in-bar';syncSaveBar(s.section);
eq('back to clean hides the bar and moves the focus from it to the saved line',[calls.splice(0),focused.splice(0),painted.splice(0)],[[['empty','single',true]],['saved'],[false]]);
active='input';s.owner.draft.values.antenna_height_m='1.5';syncSaveBar(s.section);calls.length=0;s.owner.draft.values.antenna_height_m='2';syncSaveBar(s.section);
eq('a focus outside the bar stays',[calls.splice(0).length,focused.length],[1,0]);
frameAdoptPending=s.section;syncSaveBar(s.section);eq('a clean adoption shows no bar',calls.length,0);frameAdoptPending=null;
fieldSetupSaving=s.section;syncSaveBar(s.section);eq('an ordinary save keeps the bar while it runs',calls.splice(0),[['bar','single',true]]);
fieldSetupSaving=null;active=document.body;syncSaveBar(s.section);eq('its end hides the bar and returns a lost focus to the saved line',[calls.splice(0),focused.splice(0)],[[['empty','single',true]],['saved']]);
const dirty=()=>{const t=scene();t.section.setupBarShown=false;t.owner.draft.values.antenna_height_m='1.5';return t;};
const aborted=dirty();aborted.controller.abort();syncSaveBar(aborted.section);
const detached=dirty();detached.section.isConnected=false;syncSaveBar(detached.section);
const foreign=dirty();foreign.owner.section={};syncSaveBar(foreign.section);
const closed=dirty();closed.owner.alive=()=>false;syncSaveBar(closed.section);
const ownerless=dirty();ownerless.section.setupEditor=null;syncSaveBar(ownerless.section);
eq('aborted, detached, foreign, closed or missing owners write nothing',calls.length,0);
const refused=dirty();refuse=true;syncSaveBar(refused.section);refuse=false;eq('a refused write is not remembered',refused.section.setupBarShown,false);
syncSaveBar(refused.section);eq('so the next sync writes again',calls.splice(0).length,2);
""", stubs=tr_stub() + r"""
const calls=[],subtitles=[],focused=[],painted=[];let active=null,refuse=false;
const document={body:'body',get activeElement(){return active;}};
const shell={setActionBar:(nodes,layout,signal)=>{calls.push([Array.isArray(nodes)?'empty':nodes.name,layout,signal instanceof AbortSignal&&!signal.aborted]);return refuse?null:{};}};
""")
        self.assertEqual(out['failures'], [])

    def test_correction_status_claims_nothing_unknown(self):
        # The correction row (R-S05-07) claims a state only from a live view while the browser is online; a held, late
        # or offline view says "last known", a missing or never-seen view and any state it does not know say "unknown".
        from navigation_fixtures import run_app_node
        out = run_app_node(("const HELP_ROUTES=", "function wifiErrorText(", "function ntripErrorText(", "function correctionsCause(",
                            "function correctionStatus("), r"""
const words=dict.en,held=key=>['stale',words['setup.correction_held'].replace('{state}',words[key])];
const net=(state,extra)=>({network:Object.assign({ntrip_state:state},extra)}),live={link:'live',never:false},run=(l,v)=>{const s=correctionStatus(l,v);return[s.state,s.text];};
eq('no network view',run({},live),['na',words['setup.correction_unknown']]);
eq('no live answer yet',run(net('streaming'),{link:'connecting',never:true}),['na',words['setup.correction_unknown']]);
eq('streaming and live',run(net('streaming'),live),['ok',words['setup.correction_ok']]);
eq('streaming but late',run(net('streaming'),{link:'delayed',never:false}),held('setup.correction_ok'));
eq('streaming but lost',run(net('streaming'),{link:'lost',never:false}),held('setup.correction_ok'));
navigator.onLine=false;eq('streaming but offline',run(net('streaming'),live),held('setup.correction_ok'));navigator.onLine=true;
eq('switched off',run(net('disabled',{ntrip_config:'switched_off'}),live),['off',words['ui.cause_off_short']]);
eq('waits for Wi-Fi',run(net('waiting_wifi'),live),['warn',words['ui.cause_waiting_wifi_short']]);
eq('caster error',run(net('backoff',{last_ntrip_error_code:'connect_failed'}),live),['fail',words['ui.cause_failed_short']]);
eq('a held cause stays a cause',run(net('backoff'),{link:'delayed',never:false}),held('ui.cause_failed_short'));
eq('connecting without an error',run(net('connecting'),live),['busy',words['setup.correction_connecting']]);
eq('a state it does not know',run(net('mystery'),live),['na',words['setup.correction_unknown']]);
eq('no state',run(net(null),live),['na',words['setup.correction_unknown']]);
eq('an unknown state is never held',run(net('mystery'),{link:'lost',never:false}),['na',words['setup.correction_unknown']]);
eq('no live copy',run(null,live),['na',words['setup.correction_unknown']]);
""", stubs=tr_stub() + "const navigator={onLine:true};\n")
        self.assertEqual(out['failures'], [])
        status = app_function_source('function correctionStatus(')
        for word in ('rtcm', 'mount', 'endpoint'):
            self.assertNotIn(word, status)

    def test_saved_line_reports_foreign_values(self):
        # The saved line compares the device values of the live copy with the editor's own base: true when the device
        # holds other values, false when they agree (numbers as numbers, text trimmed), null when the copy has none.
        script = app_function_source('function fieldSetupDiffers(') + r"""
const base={antenna_height_m:'1.8',reference_frame:'Synthetic frame',reference_frame_epoch:'2010.0'};
const live=values=>({measurement_defaults:Object.assign({antenna_height_m:1.8,reference_frame:'Synthetic frame',reference_frame_epoch:'2010.0',samples:5},values)});
const noFrame=live({});delete noFrame.measurement_defaults.reference_frame;
const noHeight=live({});delete noHeight.measurement_defaults.antenna_height_m;
console.log(JSON.stringify([
 fieldSetupDiffers(base,live({})),fieldSetupDiffers(Object.assign({},base,{antenna_height_m:'1.80'}),live({})),
 fieldSetupDiffers(Object.assign({},base,{antenna_height_m:'1,8'}),live({})),fieldSetupDiffers(base,live({antenna_height_m:2})),
 fieldSetupDiffers(base,live({reference_frame:'Other frame'})),fieldSetupDiffers(base,live({reference_frame:' Synthetic frame '})),
 fieldSetupDiffers(base,live({reference_frame_epoch:'2020.0'})),fieldSetupDiffers(Object.assign({},base,{antenna_height_m:''}),live({antenna_height_m:null})),
 fieldSetupDiffers(Object.assign({},base,{antenna_height_m:''}),live({})),fieldSetupDiffers(base,noHeight),
 fieldSetupDiffers(base,noFrame),fieldSetupDiffers(base,{}),fieldSetupDiffers(base,null)]));
"""
        self.assertEqual(self.node(script), [False, False, False, True, True, False, True, False, True, False, None, None, None])

    def test_load_failure_cause_classes(self):
        # N7 (R-S41-04): a failed field setup read is one state form – the state word, a cause that is never the state
        # word, one action. An HTTP status names the error; a transport error or a timeout is "no answer"; an answer
        # that could not be decoded is "not readable", never "no answer"; anything else, also no error, is "unknown".
        from navigation_fixtures import run_app_node
        out = run_app_node(("function requestAbortError(", "function fieldSetupCard("), r"""
const words=dict.en,state=words['setup.load_failed'],text=node=>node.attrs.text??node.attrs.textRaw;
const shown=failure=>{const card=fieldSetupCard(null,{aborted:false},failure),forms=card.children.filter(node=>node.attrs&&'data-state-form'in node.attrs),form=forms[0],part=name=>form.children.filter(node=>node.attrs&&node.attrs['data-part']===name).map(text);
 return{forms:forms.length,state:part('state'),cause:part('cause'),actions:form.children.filter(node=>node.tag==='button').map(node=>node.label)};};
const expect=cause=>({forms:1,state:[state],cause:[cause],actions:['Try again']});
eq('HTTP 500',shown(Object.assign(new Error('Internal error'),{status:500})),expect(words['setup.cause_http'].replace('{status}','500')));
eq('transport error',shown(new TypeError('Failed to fetch')),expect(words['setup.cause_network']));
eq('timeout',shown(requestAbortError(true)),expect(words['setup.cause_network']));
eq('undecodable answer',shown(new SyntaxError('Unexpected end of JSON input')),expect(words['setup.cause_unreadable']));
eq('plain error',shown(new Error('Session expired')),expect(words['setup.cause_unknown']));
eq('error without a name',shown(Object.assign(new Error('synthetic'),{name:''})),expect(words['setup.cause_unknown']));
eq('no error',shown(null),expect(words['setup.cause_unknown']));
eq('nothing given',shown(undefined),expect(words['setup.cause_unknown']));
const keys=['setup.load_failed','setup.cause_http','setup.cause_network','setup.cause_unreadable','setup.cause_unknown'];
out.distinct=new Set(keys.map(key=>words[key])).size;out.texts=Object.fromEntries(keys.map(key=>[key,[dict.en[key],dict.de[key]]]));
out.retry=(()=>{let routed=0;globalThis.renderRoute=()=>{routed++;};const form=fieldSetupCard(null,{aborted:false},null).children[0];form.children.find(node=>node.tag==='button').onActivate();return routed;})();
""", stubs=tr_stub() + r"""
const h=(tag,attrs,...children)=>({tag,attrs:attrs||{},children:children.flat()});
const setupCard=(title,content,kind)=>h('section',{'data-card':kind},...content),localText=text=>text;
const ui={button:(kind,options)=>({tag:'button',kind,label:options.label,onActivate:options.onActivate,attrs:{}})};
var renderRoute=()=>{};
""")
        self.assertEqual(out['failures'], [])
        self.assertEqual(out['distinct'], 5, 'every cause differs from the state word and from each other')
        self.assertEqual(out['retry'], 1, 'Try again renders the route once')
        for key, (english, german) in out['texts'].items():
            self.assertTrue(english and german, key)
            self.assertNotEqual(english, german, key)
        mount = app_function_source('async function mountFieldSetup(')
        self.assertNotIn('optionalJson', mount)
        self.assertIn('fieldSetupCard(setup,signal,failure)', mount)

    def test_setup_text_stays_only_in_the_pinned_guard(self):
        # Literal translation calls everywhere else: the build can drop their English fallback (Z1d); only the pinned
        # guard (fieldSetupDirtyGuard, fieldSetupNavigationError) keeps the helper, byte for byte.
        users = [line.split('(', 1)[0] for line in APP_JS.split('\n') if 'setupText(' in line]
        self.assertEqual(users, ['function fieldSetupDirtyGuard', 'function fieldSetupNavigationError'])
        self.assertEqual(APP_JS.count('setupText('), 3)
        self.assertEqual(APP_JS.count('const setupText='), 1)

    def test_native_kit_raw_captions_and_actual_limits(self):
        src=(ROOT/'src/76-field-setup.js').read_text()
        self.assertIn('trText("setup."+key,fallback,params)', src)
        self.assertIn('ui.segmented({', src)
        self.assertNotIn('keydown',app_function_source('function methodCard('))
        self.assertIn('getAttribute("aria-checked")',src)
        self.assertIn('gateLimitFormat(value,digits)', src)
        self.assertIn('shell.setActionBar(shown?section.setupBar:[],"single",signal)',app_function_source('function syncSaveBar('))
        self.assertIn('ui.sheet({signal,',src)
        self.assertIn('ui.confirm({signal,',src)
        self.assertNotIn('not reported',src.lower())
        self.assertNotIn('measurements/',app_function_source('async function saveFieldSetup('))

    def test_shared_hooks_leave_every_existing_router_api_and_configuration_byte(self):
        seams=json.loads((ROOT/'tests/fixtures/m3_setup_shared_seams.json').read_text())
        hooks=seams.pop('hook_pins')
        for name,spec in seams.items():
            data=(ROOT/name).read_bytes()
            for seam in spec['seams']:
                current,baseline=seam['current'].encode(),seam['baseline'].encode()
                self.assertEqual(data.count(current),1,name)
                data=data.replace(current,baseline,1)
            if name!='src/15-store-api.js':
                continue
            # 15-store-api stays whole (R-15): independently reviewed #66 opt-in guards, original #63 baseline.
            data=original_api_source(data.decode()).encode()
            self.assertEqual(hashlib.sha256(data).hexdigest(),spec['baseline_sha256'],name)
        # 90-live-router and 99-boot: the #63 entry, click and route hooks are pinned per construct (R-19 finding 4).
        assert_function_pins(self,hooks)
        self.assertEqual(sorted(hooks['function_owners']),['src/90-live-router.js','src/99-boot.js'])
        for name in ('src/90-live-router.js','src/99-boot.js'):
            self.assertEqual(hooks['function_owners'][name]['baseline_sha256'],seams[name]['baseline_sha256'])
            source=Source.read(ROOT/name)
            pinned=[]
            for key in hooks['pins']:
                if key.startswith(name+'|'):
                    start,end,_=resolve(key)[1][-1]
                    pinned.append((source.tokens[start].start,source.tokens[end].end))
            for seam in seams[name]['seams']:
                if 'displayLanguageRender' in seam['current']:
                    continue  # language re-render: its seam stays checked by the count above
                offset=source.text.index(seam['current'])
                inside=[token for token in source.tokens if offset<=token.start<offset+len(seam['current'])]
                self.assertTrue(inside,(name,seam['current']))
                for token in inside:
                    self.assertTrue(any(start<=token.start<end for start,end in pinned),(name,seam['current'],token.text))

    def test_native_descriptors_are_import_safe(self):
        result=self.node("const m=require('./tests/acceptance/76-field-setup');console.log(JSON.stringify({live:m.visualStates.map(state=>state.name),pending:m.pendingVisualStates.length}));")
        self.assertCountEqual(result['live'],['setup.current','setup.rules'])
        self.assertGreaterEqual(result['pending'],8)


# #115 T1.0/T1.1: the real rule commands under Node. The page is one current gate card; every device answer can be held.
RULE_COMMAND_PREFIXES = (
    'const setupText=', 'function setupCard(', 'function setupRuleRows(', 'function gateCard(',
    'async function fillGateCard(', 'let gateRun=', 'function gateRunStart(', 'function syncGateLock(', 'function gateCardLock(',
    'function rulesCloseGuard(', 'async function editMeasurementGate(', 'async function resetMeasurementGate(',
    'function sectionTarget(', 'async function refreshSection(', 'function fieldSetupInternal(', 'let setupRouteOwner=')
RULE_COMMAND_STUBS = r"""
let rejections=0;process.on('unhandledRejection',()=>{rejections++;});
const localText=value=>value,arrivals=[],openings=[];
const notify=(waits,matches)=>{for(const wait of waits.splice(0)){if(matches(wait))wait.resolve();else waits.push(wait);}};
const walk=(node,found=[])=>{found.push(node);node.children.forEach(child=>walk(child,found));return found;};
const h=(tag,attrs,...children)=>({tag,attrs:attrs||{},dataset:{},isConnected:false,children:children.flat(Infinity).filter(child=>child&&typeof child==='object'),
 classList:{add(){}},setAttribute(name,value){this.attrs[name]=value;},append(...nodes){this.children.push(...nodes);},
 querySelector(){return null;},querySelectorAll(selector){return selector==='button'?walk(this).filter(node=>node.tag==='button'):[];},
 replaceWith(next){if(main.card===this)mount(next);else this.isConnected=false;}});
const main={card:null,querySelector(selector){return selector==='[data-card="gate"]'?this.card:null;}};
const mount=card=>{if(main.card)main.card.isConnected=false;main.card=card;if(card)card.isConnected=true;return card;};
let activeController=new AbortController();
const sheets=[],confirms=[],closes=[],successes=[],errors=[],deviations=[];
const dialog=(list,options,closed)=>{let settle;const entry={options,open:true,result:new Promise(resolve=>{settle=value=>{entry.open=false;resolve(value);};})};entry.settle=settle;
 if(options.signal&&options.signal.aborted)settle(closed);else if(options.signal)options.signal.addEventListener('abort',()=>settle(closed),{once:true});list.push(entry);notify(openings,wait=>wait.list===list);return entry;};
const ui={card:options=>h('section',{},...options.content),sectionLabel:text=>h('h2',{text}),badge:(kind,text)=>h('span',{class:'kit-badge',text}),
 listRow:options=>h('a',{href:options.href}),
 button:(kind,options)=>{const node=h('button',{text:options.label});node.model={disabled:Boolean(options.disabled),reason:options.reason||''};node.update=patch=>{Object.assign(node.model,patch);};return node;},
 sheet:options=>{const entry=dialog(sheets,options,null);entry.node={addEventListener(){}};if(options.onCreate)options.onCreate(entry.node,{cancel:{addEventListener(){}}});return entry;},
 confirm:options=>dialog(confirms,options,false)};
const setupRuleField=field=>({input:{name:field.name,value:String(field.value)}});
const requestSheetClose=node=>{closes.push(node);};
const gateLimitFormat=value=>String(value),gateDeviationText=()=>'',frameMixHint=()=>'';
let settingsGateDeviations=[];
const refreshGateDeviations=items=>{deviations.push(items);},showSuccess=message=>{successes.push(message);},showError=error=>{errors.push(error&&error.message);};
const device={required_fix:'RTK_FIXED',quality_window_samples:5,min_satellites:10,max_hdop:1.5,max_correction_age_sec:5,max_gst_horizontal_sigma_m:.05,max_gst_vertical_sigma_m:.1,max_horizontal_spread_m:.05};
const log=[],puts=[],holds={},refusals={};
// A hold keeps the next request of that name until its release; later requests pass. With an error, it fails then.
const hold=(name,error)=>{let release;const held=holds[name]=new Promise(resolve=>{release=resolve;});held.error=error;return()=>{if(holds[name]===held)delete holds[name];release();};};
const arrive=async name=>{log.push(name);notify(arrivals,wait=>wait.name===name);const held=holds[name];if(held){delete holds[name];await held;if(held.error)throw held.error;}if(refusals[name]){const error=refusals[name];delete refusals[name];throw error;}};
const count=name=>log.filter(item=>item===name).length;
// A read refuses an owner that has ended before it starts; an answer that is already there is delivered (the caller checks).
// The device answers a read with its values at the arrival of the request.
const api={json:async(path,options)=>{if(options&&options.signal&&options.signal.aborted)throw Object.assign(new Error('Request cancelled'),{name:'AbortError'});if(path==='/api/field-setup'){await arrive('SETUP');return{values:{}};}const values={...device};await arrive('GET');return{values,deviations:[]};},
 // W0: the write waits for its token; an owner that ended by then sends nothing (notEmitted).
 put:async(path,values,options)=>{const signal=options&&options.signal;await arrive('TOKEN');if(signal&&signal.aborted)throw Object.assign(new Error('Request cancelled'),{name:'AbortError',notEmitted:true});
  puts.push({path,values,signal});await arrive('PUT');Object.assign(device,values);return{values:{...device},deviations:[]};},
 csrf:async()=>{await arrive('CSRF');return'token';},
 request:async(path,options)=>{await arrive(options.method);device.quality_window_samples=5;return{json:async()=>({deviations:[]})};}};
const buttons=()=>main.card.querySelectorAll('button').map(node=>({disabled:node.model.disabled,reason:node.model.reason}));
// The router publishes the route after it ended the drawing. A redraw (language, offline/online, hidden/visible) draws
// the field setup page again; leaving publishes another route.
const store={state:{route:{view:'field-setup'}},listeners:new Set(),set(patch){Object.assign(this.state,patch);this.listeners.forEach(fn=>fn(this.state));},subscribe(fn){this.listeners.add(fn);return()=>this.listeners.delete(fn);}};
const page=()=>{activeController.abort();activeController=new AbortController();store.set({route:{view:'field-setup'}});return mount(gateCard({values:{...device},deviations:[]},activeController.signal));};
const redraw=()=>page(),leave=()=>{activeController.abort();store.set({route:{view:'device'}});};
// Settlement is explicit: the harness has no timers, so once the microtask queue is empty (one macrotask turn) every
// step the code can take without a new answer has run. arrived(name) and opened(list) wait for the next request of
// that name and the next dialog of that list; register them before the step that causes them.
const settled=()=>new Promise(resolve=>setImmediate(resolve));
const arrived=name=>new Promise(resolve=>arrivals.push({name,resolve})),opened=list=>new Promise(resolve=>openings.push({list,resolve}));
const field=(sheet,name)=>sheet.options.content.find(item=>item.input.name===name).input;
"""


# R-173: the same harness with the real mount (also a redraw) and the real method tap. The page is the skeleton until
# the mount draws; the rules card of the drawn page is main.card. The field setup read ('SETUP') can be held as well.
MOUNT_PREFIXES = ('async function mountFieldSetup(', 'function fieldSetupReadStart(', 'function fieldSetupReadCurrent(',
                  'let methodWrite=', 'async function saveMeasurementSamples(')
MOUNT_STUBS = r"""
const replace=(target,node)=>{if(target.card)target.card.isConnected=false;target.card=walk(node).find(item=>item.attrs['data-card']==='gate')||null;if(target.card)target.card.isConnected=true;};
const skeleton=()=>h('i',{}),methodCard=()=>h('section',{'data-card':'method'}),fieldSetupCard=()=>h('section',{'data-card':'field-setup'});
const liveMethod=()=>5,syncMethodChoice=()=>{},frameSuggestionFor=()=>null,fieldSetupWriting=()=>false,setConnection=()=>{},fieldSetupFocusAllowed=()=>false;
let fieldSetupOwner=null;
const methodFocusReturn=()=>()=>{},syncMethodLock=()=>{},adoptMeasurementSamples=()=>{},methodNode={isConnected:true,querySelector(){return null;}};
main.querySelector=selector=>selector==='[data-card="gate"]'?main.card:selector==='[data-card="method"]'?methodNode:null;
const shown=()=>main.card?walk(main.card).filter(node=>node.tag==='dd')[1].attrs.textRaw:null;
const redrawn=()=>{activeController.abort();activeController=new AbortController();return mountFieldSetup({path:'measure/setup'},activeController.signal);};
// A command whose write (PUT / DELETE) has been sent and is held: put() lets it answer, run settles after its end.
const beginSave=async number=>{const put=hold('PUT'),sheet=opened(sheets),run=editMeasurementGate();await sheet;const sent=arrived('PUT');field(sheets.at(-1),'quality_window_samples').value=String(number);sheets.at(-1).settle({});await sent;return{put,run};};
const beginReset=async()=>{const put=hold('DELETE'),question=opened(confirms),run=resetMeasurementGate();await question;const sent=arrived('DELETE');confirms.at(-1).settle(true);await sent;return{put,run};};
// An error whose display is recorded (showError reads its message then): by default the counter of that moment.
const lateError=(text,at,what=()=>gateRefresh)=>Object.defineProperty(new Error(text),'message',{get(){at.push(what());return text;}});
"""


# R-175: the mounted harness on the real request wrapper of src/15-store-api.js (api) and the real router
# (renderRoute); only the network below the wrapper is faked. The request names stay those of the test api (GET is the
# rules read, SETUP the field setup read, TOKEN the session, PUT and DELETE the writes); holds, refusals and the device's
# answer with its values at the arrival of the request work as before. The router's retry waits are run by the test.
REAL_API_PREFIXES = ('function requestAbortError(', 'async function optionalJson(', 'async function renderRoute(')
REAL_API_NETWORK = r"""
let csrfToken=null;const restartHoldActive=()=>false,signInRedirect=()=>{};
const answerOf=data=>({ok:true,status:200,body:null,json:async()=>data,text:async()=>JSON.stringify(data),blob:async()=>null,arrayBuffer:async()=>null});
const fetch=(path,options={})=>new Promise((resolve,reject)=>{const signal=options.signal,method=options.method||'GET',values={...device},
 aborted=()=>reject(Object.assign(new Error('aborted'),{name:'AbortError'}));if(signal.aborted)return aborted();signal.addEventListener('abort',aborted,{once:true});
 (async()=>{if(path==='/api/session'){await arrive('TOKEN');return{csrf_token:'token'};}if(path==='/api/field-setup'){await arrive('SETUP');return{values:{}};}
  if(method==='GET'){await arrive('GET');return{values,deviations:[]};}
  if(method==='PUT'){const body=JSON.parse(options.body);puts.push({path,values:body});await arrive('PUT');Object.assign(device,body);return{values:{...device},deviations:[]};}
  await arrive(method);device.quality_window_samples=5;return{deviations:[]};})().then(data=>resolve(answerOf(data)),reject);});
"""
REAL_API_ROUTER = r"""
const testRoute={view:'field-setup',path:'measure/setup',params:{}},timerJobs=[],notices=[];
const currentRoute=()=>testRoute,canonicalizeRoute=()=>testRoute,viewFallback=()=>null,setHeader=()=>{},scrollTo=()=>{},startPolling=()=>{},pollLive=()=>{};
const shell={finishRoute(){}},VIEW_MOUNTS={'field-setup':(route,signal)=>mountFieldSetup(route,signal)};
// Timers are recorded, never run by themselves: the router's retry waits (< 5 s) are run by runRetry(), request deadlines never.
const setTimeout=(fn,delay)=>{timerJobs.push({fn,delay});return timerJobs.length;},clearTimeout=()=>{};
const retries=()=>timerJobs.filter(job=>job.delay<5000),runRetry=()=>{const job=retries()[0];timerJobs.splice(timerJobs.indexOf(job),1);job.fn();};
const notice=(message,kind)=>{notices.push([message,kind]);return h('notice',{message,kind});},iconButton=()=>h('button',{});
main.setAttribute=()=>{};
"""


def real_api_stubs():
    app = (ROOT / "app.js").read_text(encoding="utf-8")
    start = app.index("\nconst api={") + 1
    real_api = app[start:app.index("\n};\n", start) + 3]
    stub_start = RULE_COMMAND_STUBS.index("const api={json:async(")
    stub_end = RULE_COMMAND_STUBS.index("return{json:async()=>({deviations:[]})};}};\n", stub_start)
    stub_end = RULE_COMMAND_STUBS.index("\n", stub_end) + 1
    rules = RULE_COMMAND_STUBS[:stub_start] + REAL_API_NETWORK + real_api + RULE_COMMAND_STUBS[stub_end:]
    return rules + tr_stub() + MOUNT_STUBS + REAL_API_ROUTER


from support import TempCwdTestCase, FakeHttpWriter, cfg, web
from unittest import mock
import asyncio
import tracking
from fakes import FIX


class FieldSetupStoredPoints(TempCwdTestCase):
    def test_real_handlers_keep_a_bounded_recorded_survey_byte_identical(self):
        with mock.patch.object(tracking.Tracker, 'storage_capacity', return_value={
                'free_flash_bytes': 8_000_000, 'required_flash_reserve_bytes': 3_000_000,
                'estimated_temporary_bytes': 16_384, 'writable': True}):
            cfg._CONFIG_FILE_PROTECTED = False
            cfg.save_config()
            tracker=tracking.Tracker('survey.jsonl')
            project=tracker.create_project('Synthetic field setup ownership')
            tracker.start_line('Recorded line',1,fix=FIX)
            tracker.add_vertex(dict(FIX,lon_e8=800002000))
            tracker.add_asset('tap','Recorded object','',FIX,link_to_active_line=False)
            before_map=''.join(tracker.iter_map_data(project_id=project['id']))
            before_backup=''.join(tracker.iter_backup_ndjson())
            survey_files={path:path.read_bytes() for path in Path('.').rglob('*')
                          if path.is_file() and not path.name.startswith('config.json')}
            self.assertGreater(len(json.loads(before_map)['points']),0)
            self.assertTrue(survey_files)
            for handler,body in (
                (web._handle_field_setup_request,{'antenna_height_m':'1.85','reference_frame':'ETRS89','reference_frame_epoch':'2010.0'}),
                (web._handle_measurement_gate_request,{'samples':'quality'}),
                (web._handle_field_setup_request,{'reference_frame':'ITRF2020','reference_frame_epoch':'2020.0'}),
                (web._handle_measurement_gate_request,dict(web.measurement_gate(),quality_window_samples=7))):
                writer=FakeHttpWriter()
                with mock.patch.object(web,'_admin_allowed',return_value=True),mock.patch.object(web,'frame_suggestion_view',return_value=None),mock.patch.object(web.app,'reevaluate_gate'):
                    asyncio.run(handler(writer,'PUT',json.dumps(body).encode(),False,{}))
                self.assertIn(b'200',bytes(writer.data).split(b'\r\n',1)[0],str(body))
                self.assertEqual(''.join(tracker.iter_map_data(project_id=project['id'])),before_map)
                self.assertEqual(''.join(tracker.iter_backup_ndjson()),before_backup)
                for path,content in survey_files.items():
                    self.assertEqual(path.read_bytes(),content,str(path))
