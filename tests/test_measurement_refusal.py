# SPDX-License-Identifier: AGPL-3.0-only
"""Originating timeout facts, independent of mutable global progress."""
import asyncio
import json
import subprocess
from pathlib import Path
from unittest import mock

from http_fixtures import MeasurementEndpointsFixture
from measurement_fixtures import FakeReceiver, GGA, GST, fake_clock
from support import exact_fix
from wait_capture_fixtures import VirtualClock
from measurement import MeasurementSession, measurement_limit, GST_GRACE_MS
from support import web
from tracking import MeasurementRejected
from ui_fixtures import NODE, APP_JS, app_function_source
from measuring_ui_fixtures import model_run


def timeout_session():
    receiver = FakeReceiver(dict(GGA, utc="1", qual=5, receiver_accuracy=GST))
    session = MeasurementSession(receiver)

    def accept_later(clock):
        if clock["sleeps"] == 1:
            receiver.last_fix = dict(GGA, utc="2", receiver_accuracy=GST)

    return session, receiver, accept_later


class OwnTimeoutRefusal(MeasurementEndpointsFixture):
    def test_fixed_post_bound_covers_actual_producer_limits_and_single_gst_wait(self):
        limits = [measurement_limit(count) for count in range(1, 31)]
        self.assertIsNone(limits[0])
        self.assertEqual(max(limit for limit in limits if limit is not None), 120)
        self.assertTrue(all(measurement_limit(count, True) is None for count in range(1, 31)))
        receiver = FakeReceiver(dict(GGA, utc="single"), pending_gst=True)
        with fake_clock(100000) as clock:
            asyncio.run(MeasurementSession(receiver).collect(1))
        single_wait_ms = clock["now"] - 100000
        self.assertEqual(single_wait_ms, GST_GRACE_MS)
        self.assertLess(single_wait_ms, 125000)
        self.assertEqual(max(limit for limit in limits if limit is not None) * 1000 + 5000, 125000)
        source = app_function_source("async function measuredAction(")
        call = 'await trackingAction(action,Object.assign({},values,{samples}),qualityMode?null:125000,fence)'
        self.assertEqual(source.count(call), 1)
        self.assertIn('return result;', source)
        # Global API defaults remain15s; only this fixed operation gets120s+5s.
        self.assertIn('timeout=15000', APP_JS)

    def test_immutable_timeout_survives_waiting_clear_cancel_and_new_run(self):
        session, receiver, later = timeout_session()
        with fake_clock(100000, later):
            with self.assertRaises(MeasurementRejected) as caught:
                asyncio.run(session.collect(5))
        error = caught.exception
        facts = error.measurement_refusal
        self.assertEqual(facts, ("timeout", 20, 1, 5, ("rtk_fixed_required",)))
        self.assertEqual(error.reasons, ())  # accepted sample cleared waiting
        self.assertEqual(str(error), "Not enough valid GNSS samples were received.")
        self.assertEqual(session.progress["waiting_reasons"], [])
        self.assertIsInstance(facts, tuple)
        self.assertIsInstance(facts[4], tuple)
        with self.assertRaises(TypeError):
            facts[4][0] = "gst_required"
        session.progress.update(collected=30, total=30, limit_sec=120)
        session._last_rejected_reasons[:] = ["no_position"]
        async def next_run():
            session.cancel()
            return await session.collect(1)
        with fake_clock(200000):
            asyncio.run(next_run())
        self.assertEqual(error.measurement_refusal, facts)
        self.assertEqual(facts, ("timeout", 20, 1, 5, ("rtk_fixed_required",)))
        self.assertNotIn("measurement_refusal", session.snapshot(full=True))

    def wait_timeout(self, session, receiver):
        """A waiting fixed-5 run: open with one sample, then one rejection, then time out."""
        later = dict(GGA, utc="3", lat=GGA["lat"] + 1e-6, receiver_accuracy=GST)
        later = exact_fix(later)

        async def scenario(clock):
            token = session.begin(30, "own_62")
            task = asyncio.create_task(session.collect(5, 30, token=token))
            await clock.advance(100)
            receiver.last_fix = dict(later, sats=3)
            await clock.run_until(task.done, 60_000)
            session.release(token, False)
            return task.exception()

        with VirtualClock(100000) as clock:
            return asyncio.run(scenario(clock))

    def test_wait_facts_are_a_six_tuple_and_plain_facts_stay_five(self):
        receiver = FakeReceiver(dict(GGA, utc="1", receiver_accuracy=GST))
        error = self.wait_timeout(MeasurementSession(receiver), receiver)
        self.assertEqual(error.measurement_refusal,
                         ("timeout", 20, 1, 5, ("too_few_satellites",), "collecting"))
        session, _, later = timeout_session()
        with fake_clock(100000, later):
            with self.assertRaises(MeasurementRejected) as caught:
                asyncio.run(session.collect(5))
        self.assertEqual(len(caught.exception.measurement_refusal), 5)

    def test_wait_facts_survive_cancel_and_new_run(self):
        receiver = FakeReceiver(dict(GGA, utc="1", receiver_accuracy=GST))
        session = MeasurementSession(receiver)
        error = self.wait_timeout(session, receiver)
        facts = error.measurement_refusal
        self.assertIsInstance(facts, tuple)
        self.assertIsInstance(facts[4], tuple)
        session._last_rejected_reasons[:] = ["no_position"]
        session.progress.update(collected=30, total=30, limit_sec=120, phase="collecting")

        async def next_run():
            session.cancel()
            return await session.collect(1)
        with fake_clock(200000):
            asyncio.run(next_run())
        self.assertEqual(error.measurement_refusal,
                         ("timeout", 20, 1, 5, ("too_few_satellites",), "collecting"))
        self.assertEqual(error.reasons, ("too_few_satellites",))

    def test_cancel_at_deadline_has_no_timeout_facts(self):
        session, _, _ = timeout_session()
        def cancel(clock):
            if clock["now"] >= 120000:
                session.cancel()
        with fake_clock(100000, cancel):
            with self.assertRaisesRegex(ValueError, "^Measurement cancelled.$") as caught:
                asyncio.run(session.collect(5))
        self.assertFalse(hasattr(caught.exception, "measurement_refusal"))

    def test_actual_producer_to_post_to_api_to_translated_owned_summary(self):
        session, _, later = timeout_session()
        with mock.patch.object(web, "measurement_session", session), fake_clock(100000, later):
            status, body = self.post({"action": "add_asset", "samples": 5, "request_id": "own_61"})
        self.assertIn(b"400 Bad Request", status)
        self.assertEqual(body, {"error": "invalid_tracking_request",
            "message": "Not enough valid GNSS samples were received.", "reasons": [],
            "measurement_refusal": {"request_id": "own_61", "cause": "timeout",
                "limit_sec": 20, "collected": 1, "total": 5,
                "last_rejected_reasons": ["rtk_fixed_required"]}})
        self.assertEqual(body, json.loads((Path(__file__).parent /
            "fixtures/m3_measuring_own_timeout.json").read_text()))
        source = APP_JS[APP_JS.index("let csrfToken="):APP_JS.index("const apiJsonBase=")]
        script = r'''
const payload=JSON.parse(process.argv[2]);
const fetch=async()=>({status:400,ok:false,body:null,text:async()=>JSON.stringify(payload),json:async()=>payload,blob:async()=>null,arrayBuffer:async()=>null});
const probe=new Function('fetch',process.argv[1]+';return api;')(fetch);
probe.request('/api/tracking',{method:'POST'}).then(()=>{throw Error('expected refusal');},error=>{
 console.log(JSON.stringify({message:error.message,status:error.status,code:error.code,reasons:error.reasons,measurement_refusal:error.measurement_refusal}));});
'''
        error = json.loads(subprocess.check_output([NODE, "-e", script, source, json.dumps(body)], text=True))
        self.assertEqual(error["measurement_refusal"], body["measurement_refusal"])
        self.assertEqual(error["message"], body["message"])
        self.assertEqual(error["reasons"], [])
        self.assertEqual(error["status"], 400)
        self.assertEqual(error["code"], body["error"])
        result = model_run("const error="+json.dumps(error)+";console.log(JSON.stringify(measurementOwnRefusal(error,'own_61')));")
        self.assertEqual(result["title"], "Time limit 20 s reached: 1 of 5 valid samples.")
        self.assertEqual(result["detail"], "Last discarded: RTK FIXED required")

    def test_absent_or_invalid_request_id_never_gets_owned_facts(self):
        for request in ({}, {"request_id": "bad request"}):
            session, _, later = timeout_session()
            with mock.patch.object(web, "measurement_session", session), fake_clock(100000, later):
                status, body = self.post(dict(action="add_asset", samples=5, **request))
            self.assertIn(b"400 Bad Request", status)
            self.assertNotIn("measurement_refusal", body)
            if request:
                self.assertEqual(session.generation(), 0)

    def test_invalid_foreign_or_unknown_facts_never_make_an_owned_summary(self):
        result = model_run(r'''
const error={status:400,code:'invalid_tracking_request'};
const p={request_id:'own',cause:'timeout',limit_sec:20,collected:1,total:5,last_rejected_reasons:['rtk_fixed_required']};
const invalid=[null,[],{}, {...p,request_id:'foreign'}, {...p,cause:'cancelled'}, {...p,limit_sec:NaN}, {...p,limit_sec:true}, {...p,limit_sec:121}, {...p,limit_sec:14}, {...p,limit_sec:20.5}, {...p,collected:true}, {...p,collected:NaN}, {...p,collected:1.1}, {...p,collected:-1}, {...p,collected:5}, {...p,total:true}, {...p,total:NaN}, {...p,total:31}, {...p,total:1}, {...p,last_rejected_reasons:[true]}, {...p,last_rejected_reasons:Array(14).fill('gst_required')}, {...p,last_rejected_reasons:['x'.repeat(65)]}];
console.log(JSON.stringify({invalid:invalid.map(measurement_refusal=>measurementOwnRefusal({...error,measurement_refusal},'own')),missingOwner:measurementOwnRefusal({...error,measurement_refusal:p},null),empty:measurementOwnRefusal({...error,measurement_refusal:{...p,last_rejected_reasons:[]}},'own')}));
''')
        self.assertTrue(all(value is None for value in result["invalid"]))
        self.assertIsNone(result["missingOwner"])
        self.assertEqual(result["empty"]["detail"], "Last discarded: Reason unavailable")
