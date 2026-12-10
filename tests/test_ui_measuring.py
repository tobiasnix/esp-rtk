# SPDX-License-Identifier: AGPL-3.0-only
"""Measurement presentation reads producer facts without assuming sample ownership."""
import hashlib
import json
from pathlib import Path
import subprocess
import unittest

from source_pins import assert_function_pins
from ui_fixtures import NODE, app_function_source
from measuring_ui_fixtures import model_run

ROOT=Path(__file__).resolve().parents[1]


class MeasuringModels(unittest.TestCase):
    def test_limit_messages_translate_only_the_two_exact_device_refusals(self):
        result=model_run(r'''
const result={};
for(const language of ['en','de']){
 RtkI18n.setLanguage(language);
 result[language]=['Line limit reached.','Tracking point limit reached.','Line limit reached','Line limit reached. More detail',null,42,{toString:()=>"Line limit reached."}].map(message=>measurementReason({message}).title);
}
console.log(JSON.stringify(result));
''')
        expected=json.loads((ROOT/'tests/fixtures/m3_measuring_limit_labels.json').read_text())
        self.assertEqual(result,expected)

    def test_only_actual_fixed_limits_produce_remaining_time(self):
        result=model_run(r'''
const values=[{mode:'fixed',total:5,elapsed_sec:8,limit_sec:20},
 {mode:'fixed',total:10,elapsed_sec:50,limit_sec:40},
 {mode:'fixed',total:5,elapsed_sec:8,limit_sec:null},
 {mode:'fixed',total:1,elapsed_sec:0,limit_sec:null},
 {mode:'quality',elapsed_sec:90,limit_sec:999},
 {mode:'fixed',total:5,elapsed_sec:'8',limit_sec:20}];
console.log(JSON.stringify(values.map(measurementTimeText)));
''')
        self.assertEqual(result,["Elapsed 00:08 · 12 s left · limit 20 s",
            "Elapsed 00:50 · 0 s left · limit 40 s","Elapsed 00:08","Elapsed 00:00",
            "Elapsed 01:30","Elapsed — · — s left · limit 20 s"])
        self.assertNotIn("Math.max(15",app_function_source("function measurementTimeText("))

    def test_samples_discriminate_shapes_without_zipping_or_live_accuracy(self):
        result=model_run(r'''
const full=measurementRows({mode:'fixed',active:true,phase:'collecting',collected:3,total:5,
 samples:[{h_sigma_m:.012,v_sigma_m:.023,qual:4},{h_sigma_m:.013,v_sigma_m:.024,qual:5},{h_sigma_m:null,v_sigma_m:null,qual:99}]},{});
const compact=measurementRows({mode:'quality',active:true,collected:12,total:null,samples:[[1,4,1,0],[2,5,1,0]]},{quality_window_samples:5});
const mixed=measurementRows({collected:2,samples:[[1,4,1,0],{qual:4,h_sigma_m:9,v_sigma_m:9}]},{});
const malformed=measurementRows({collected:1,samples:[{qual:'4',h_sigma_m:true,v_sigma_m:-1}]},{});
console.log(JSON.stringify({full,compact,mixed,malformed}));
''')
        rows=result["full"]["rows"]
        self.assertEqual(result["full"]["shape"],"full")
        self.assertEqual([r["number"] for r in rows],[1,2,3,4,5])
        self.assertEqual(rows[0]["value"],"H 0.012 · V 0.023 m")
        self.assertEqual(rows[1]["status"],"RTK FLOAT")
        self.assertEqual(rows[2]["status"],"—")
        self.assertEqual([r["state"] for r in rows],["ok","warn","na","busy","na"])
        self.assertEqual(result["compact"]["shape"],"compact")
        self.assertEqual([r["number"] for r in result["compact"]["rows"]],[11,12])
        self.assertEqual([r["value"] for r in result["compact"]["rows"]],["H — · V — m"]*2)
        self.assertEqual(result["mixed"]["shape"],"unknown")
        self.assertTrue(all(r["value"]=="H — · V — m" for r in result["mixed"]["rows"]))
        self.assertEqual(result["malformed"]["rows"][0]["status"],"—")
        self.assertEqual(result["malformed"]["rows"][0]["value"],"H — · V — m")
        source=app_function_source("function measurementRows(")
        self.assertNotIn("current_fix",source)
        self.assertNotIn("receiver_accuracy",source)

    def test_quality_window_and_single_keep_actual_counters(self):
        result=model_run(r'''
const quality=measurementRows({mode:'quality',active:true,phase:'waiting_fix',collected:2,total:null,samples:[[0,4,1,0],[1,4,1,0]]},{quality_window_samples:5});
const single=measurementRows({mode:'fixed',active:false,phase:'complete',collected:0,total:1,samples:[{h_sigma_m:.01,v_sigma_m:.02,qual:4}]},{});
const huge=measurementRows({mode:'fixed',collected:0,total:1000,samples:Array(1000).fill([0,4,1,0])},{});
console.log(JSON.stringify({quality,single,huge}));
''')
        self.assertEqual([r["state"] for r in result["quality"]["rows"]],["ok","ok","busy","na","na"])
        self.assertEqual(result["quality"]["window"],5)
        self.assertEqual([r["id"] for r in result["quality"]["rows"]],["sample-"+str(n) for n in range(5)])
        self.assertEqual(result["single"]["count"],0,"single producer does not populate the aggregate counter")
        self.assertEqual(result["single"]["rows"][0]["number"],1)
        self.assertEqual(len(result["single"]["rows"]),1)
        self.assertLessEqual(len(result["huge"]["rows"]),30)
        ids=model_run("console.log(JSON.stringify([30,300000].map(n=>measurementRows({mode:'quality',collected:n,samples:[[1,4,1,0],[2,4,1,0]]},{}).rows.map(r=>r.id))));")
        self.assertEqual(ids[0],ids[1],"visual slot identities remain bounded without joining sample data")

    def test_real_single_producer_keeps_one_accepted_row_and_actual_aggregate(self):
        import asyncio
        from measurement_fixtures import FakeReceiver, GGA, GST, fake_clock
        from measurement import MeasurementSession

        session=MeasurementSession(FakeReceiver(dict(GGA,utc="0",receiver_accuracy=GST)))
        with fake_clock(100000):
            asyncio.run(session.collect(1))
        full=session.snapshot(full=True)
        self.assertEqual(full,json.loads((ROOT/"tests/fixtures/m3_measuring_single_complete.json").read_text()))
        self.assertEqual(full["collected"],0)
        self.assertIsNone(full["mean_h_sigma_m"])
        self.assertIsNone(full["mean_v_sigma_m"])
        self.assertIsNone(full["mean_alt_m"])
        result=model_run("console.log(JSON.stringify(measurementRows("+json.dumps(full)+",{})));")
        self.assertEqual(result["count"],0)
        self.assertEqual(len(result["rows"]),1)
        self.assertEqual(result["rows"][0]["number"],1)
        self.assertEqual(result["rows"][0]["value"],"H 0.010 · V 0.020 m")
        inconsistent=dict(full,active=True,total=30,samples=full["samples"]*30)
        result=model_run("console.log(JSON.stringify(measurementRows("+json.dumps(inconsistent)+",{})));")
        self.assertEqual(len(result["rows"]),30,"combined full rows and placeholders stay bounded")
        self.assertEqual(len({row["id"] for row in result["rows"]}),30)
        self.assertEqual(result["count"],0,"occupancy never fabricates an accepted aggregate")

    def test_rejection_codes_are_actual_and_unknown_stays_unavailable(self):
        result=model_run(r'''
const labels=LIVE_WIRE_REASONS.map(code=>measurementLastReject({last_rejected_reasons:[code]}));
const compact=LIVE_WIRE_REASONS.map((code,index)=>measurementLastReject({last_reject_reason:index+1}));
console.log(JSON.stringify({labels,compact,none:measurementLastReject({last_reject_reason:0}),unknown:measurementLastReject({last_reject_reason:255}),bad:measurementLastReject({last_reject_reason:'1'})}));
''')
        self.assertEqual(len(result["labels"]),13)
        self.assertEqual(result["labels"],result["compact"])
        self.assertFalse(any(value.startswith("quality.") for value in result["labels"]))
        self.assertEqual(result["none"],"—")
        self.assertEqual(result["unknown"],"Reason unavailable")
        self.assertEqual(result["bad"],"Reason unavailable")

    def test_timeout_name_requires_bound_backend_declaration_not_foreign_counts(self):
        result=model_run(r'''
const error=Object.assign(new Error('Not enough valid GNSS samples were received.'),{status:400,code:'invalid_tracking_request',reasons:[]});
const before={message:error.message,status:error.status,code:error.code,reasons:error.reasons.slice()},timeout=measurementReason(error),ordinary=measurementReason({status:400,code:'invalid_tracking_request',message:'Measurement quality rejected.',reasons:['horizontal_spread_too_high']});
console.log(JSON.stringify({timeout,ordinary,unchanged:JSON.stringify(before)===JSON.stringify({message:error.message,status:error.status,code:error.code,reasons:error.reasons})}));
''')
        self.assertEqual(result["timeout"],dict(title="Time limit reached",detail="The device did not receive enough valid samples."))
        self.assertEqual(result["ordinary"]["title"],"The device did not accept the measurement.")
        self.assertTrue(result["unchanged"])
        source=app_function_source("function measurementReason(")
        self.assertNotIn("elapsed_sec",source)
        self.assertNotIn("collected",source)
        self.assertEqual(model_run("console.log(JSON.stringify(measurementReason({status:400,code:'invalid_tracking_request',message:'Untranslated backend diagnostic'})));"),dict(title="The device did not accept the measurement.",detail="Reason unavailable"))

    def test_progress_reads_never_adopt_global_state_or_new_transport(self):
        source=app_function_source("async function measuredAction(")
        for forbidden in ("store.set(","acceptLive(","updateGlobalStatus(","connectionState=","setConnection("):
            self.assertNotIn(forbidden,source)
        self.assertIn('timeout:2500,signal:request.signal',source)
        self.assertIn('setTimeout(update,650)',source)
        self.assertIn('captureRun===origin',source)
        self.assertIn('origin.requestId===values.request_id',source)
        self.assertIn('qualityMode?null:125000',source)
        self.assertIn('if(measurementCancelled(error))return null;',source)
        self.assertIn('throw error;',source)

    def test_native_descriptors_are_import_safe(self):
        script="const m=require('./tests/acceptance/40-measuring');console.log(JSON.stringify({live:m.visualStates,pending:m.pendingVisualStates.map(state=>state.name)}));"
        result=json.loads(subprocess.check_output([NODE,'-e',script],cwd=ROOT,text=True))
        self.assertEqual(result,dict(live=[],pending=[
            "measuring.starting", "measuring.fixed", "measuring.quality", "measuring.single",
            "measuring.compact", "measuring.waiting", "measuring.thirty", "measuring.refused",
            "measuring.timeout-float", "measuring.position-stale", "measuring.connection-lost",
            "measuring.cancelled",
        ]))

    def test_nonpresentation_sources_stay_at_reviewed_baseline(self):
        expected=json.loads((ROOT/'tests/fixtures/m3_measuring_protected.json').read_text())
        # Other owners' non-presentation logic is pinned per declaration; presentation is free (#110/#112).
        assert_function_pins(self,expected)
        for prefix,digest in expected['functions'].items():
            self.assertEqual(hashlib.sha256(app_function_source(prefix).encode()).hexdigest(),digest,prefix)
