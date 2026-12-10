# SPDX-License-Identifier: AGPL-3.0-only
"""Issue #105: display continuity must never change measurement data or approval."""
import json
import time
import unittest
from unittest import mock

from gate_consistency_fixtures import GGA, GST
from held_value_fixtures import HOLD_EXPORTS, HOLD_PREFIXES
from support import state, web
from state.receiver import GST_GRACE_MS
from ui_fixtures import NODE, run_gate_node


class AccuracyDisplayTests(unittest.TestCase):
    def setUp(self):
        self.app = state.AppState()
        self.app.stats["gst_output_state"] = "receiving"
        self.now = 100_000
        clock = mock.patch.object(time, "ticks_ms", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        tracker = mock.patch("tracking.tracker")
        self.tracker = tracker.start()
        self.tracker.enqueue_fix.return_value = False
        self.addCleanup(tracker.stop)
        app = mock.patch.object(web, "app", self.app)
        app.start()
        self.addCleanup(app.stop)

    def publish(self, epoch, at, **changes):
        self.now = 100_000 + at
        self.app.update_fix(dict(GGA, utc=epoch, **changes))

    def attach(self, epoch, at, **changes):
        self.now = 100_000 + at
        return self.app.attach_gst(dict(GST, utc=epoch, **changes))

    def view(self):
        return web.current_fix_view(self.now)

    def test_blocked_gga_keeps_explicit_previous_epoch_for_display_only(self):
        for qual in (1, 5, 4):
            with self.subTest(qual=qual):
                self.publish("120000.00", 0, qual=qual)
                self.attach("120000.00", 100, horizontal_sigma_m=10.0, altitude_sigma_m=15.0)
                self.publish("120001.00", 1000, qual=qual, sats=3)
                fix, quality = self.view()
                previous = fix.get("previous_receiver_accuracy")
                self.assertIsNotNone(previous)
                self.assertEqual(previous["utc"], "120000.00")
                self.assertEqual(previous["age_ms"], 900)
                self.assertEqual(previous["horizontal_sigma_m"], 10.0)
                self.assertNotIn("receiver_accuracy", fix)
                self.assertNotIn("receiver_accuracy", self.app.last_fix)
                self.assertFalse(quality["accepted"])
                self.assertIn("too_few_satellites", quality["reasons"])
                self.assertIn("gst_required", quality["reasons"])
                self.assertFalse(self.app.gate_state()["pending_gst"])
                queued = self.tracker.enqueue_fix.call_args.args
                self.assertNotIn("previous_receiver_accuracy", queued[0])
                self.assertFalse(queued[1]["accepted"])
                self.app = state.AppState()
                self.app.stats["gst_output_state"] = "receiving"
                web.app = self.app

    @unittest.skipIf(NODE is None, "node is unavailable")
    def test_missing_accuracy_is_unknown_even_when_the_device_omits_hv_reasons(self):
        result = run_gate_node(r'''
const missing={...fix,receiver_accuracy:undefined};
const rows=g.gateRows(reasonLive(["rtk_fixed_required","gst_required"],{current_fix:missing}));
out.accuracy=rows.find(row=>row.id==="accuracy");
out.metrics=g.metricStates(rows,false);
''', extra_prefixes=("function metricStates(",), extra_exports=("metricStates",))
        self.assertEqual(result["accuracy"]["state"], "unknown")
        self.assertEqual(result["metrics"]["horizontal"], "unknown")
        self.assertEqual(result["metrics"]["vertical"], "unknown")

    def seed(self):
        self.publish("120000.00", 0)
        self.assertTrue(self.attach("120000.00", 100))

    def test_repeated_bare_positions_do_not_extend_the_display_deadline(self):
        self.seed()
        self.publish("120001.00", 1000)
        previous = self.view()[0]["previous_receiver_accuracy"]
        previous["horizontal_sigma_m"] = 99
        self.assertEqual(self.view()[0]["previous_receiver_accuracy"]["horizontal_sigma_m"], .01)
        self.publish("120002.00", 2000)
        self.now = 102_099
        self.assertEqual(self.view()[0]["previous_receiver_accuracy"]["age_ms"], 1999)
        self.now += 1
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])
        # Gate grace remains independent and unchanged; its old compatibility
        # metadata must not override the shorter display deadline in the browser.
        self.assertTrue(self.app.gate_state()["pending_gst"])
        self.publish("120003.00", 3000)
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])
        self.assertIn("gst_required", self.view()[1]["reasons"])
        self.assertFalse(self.view()[1]["accepted"])

    def test_late_current_gst_replaces_previous_without_relabeling_the_position(self):
        self.seed()
        self.publish("120001.00", 1000, qual=5, fix_status_text="RTK_FLOAT")
        seq = self.app.fix_version()[0]
        self.now = 102_100
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])
        self.assertTrue(self.attach("120001.00", 2200, horizontal_sigma_m=.03))
        fix, quality = self.view()
        self.assertEqual(fix["receiver_accuracy"]["utc"], fix["utc"])
        self.assertEqual(fix["receiver_accuracy"]["horizontal_sigma_m"], .03)
        self.assertNotIn("previous_receiver_accuracy", fix)
        self.assertEqual(self.app.fix_version()[0], seq)
        self.assertEqual(fix["fix_age_ms"], 1200)
        self.assertFalse(quality["accepted"])
        self.assertIn("rtk_fixed_required", quality["reasons"])

    def test_wrong_epoch_gst_never_refreshes_the_previous_estimate(self):
        self.seed()
        self.publish("120001.00", 1000)
        self.assertFalse(self.attach("115959.00", 1900, horizontal_sigma_m=.04))
        self.assertEqual(self.view()[0]["previous_receiver_accuracy"]["utc"], "120000.00")
        self.now = 102_100
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])
        self.assertNotIn("receiver_accuracy", self.app.last_fix)

    def test_incomplete_current_gst_is_never_filled_from_an_older_epoch(self):
        self.seed()
        self.publish("120001.00", 1000)
        self.assertTrue(self.attach("120001.00", 1100, altitude_sigma_m=None))
        fix, quality = self.view()
        self.assertIsNone(fix["receiver_accuracy"]["altitude_sigma_m"])
        self.assertNotIn("previous_receiver_accuracy", fix)
        self.assertFalse(quality["accepted"])
        self.assertIn("gst_required", quality["reasons"])

    def test_receiver_silence_no_fix_and_stale_positions_withhold_the_previous_estimate_from_the_wire(self):
        """Device contract (#105). The browser may hold the last shown value (D12); the wire never carries it."""
        self.seed()
        self.publish("120001.00", 1000)
        self.app.stats["gst_output_state"] = "requested"
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])
        # The GST grace (GST_GRACE_MS) keeps the verdict meanwhile; once it ran out the epoch is rejected.
        self.now = 101_000 + GST_GRACE_MS
        self.assertFalse(self.view()[1]["accepted"])
        self.app.stats["gst_output_state"] = "receiving"
        self.publish("120002.00", 2000, qual=0, fix_status_text="NO_FIX")
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])
        self.assertTrue(self.app._display_accuracy_expired)
        self.assertFalse(self.view()[1]["accepted"])
        self.publish("120003.00", 3000)
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])
        self.attach("120003.00", 3100)
        self.publish("120004.00", 4000)
        self.now = 107_000
        self.assertTrue(self.view()[0]["stale"])
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])
        self.assertFalse(self.view()[1]["accepted"])
        self.assertFalse(self.attach("120004.00", 7000))

    @unittest.skipIf(NODE is None, "node is unavailable")
    def test_withheld_previous_estimate_stays_grey_in_the_browser_and_never_passes(self):
        """Decision I (#111): the same phases in the browser hold the last value grey; approval never reads it."""
        frames = []

        def frame(name):
            fix, quality = self.view()
            frames.append({"name": name, "t": self.now, "fix": fix, "quality": quality})

        self.seed()
        frame("seed")
        self.publish("120001.00", 1000)
        self.app.stats["gst_output_state"] = "requested"
        frame("silence")
        self.now = 101_000 + GST_GRACE_MS
        frame("silence_expired")
        self.app.stats["gst_output_state"] = "receiving"
        self.publish("120002.00", 2000, qual=0, fix_status_text="NO_FIX")
        frame("no_fix")
        self.publish("120003.00", 3000)
        self.attach("120003.00", 3100)
        self.publish("120004.00", 4000)
        self.now = 107_000
        frame("stale")
        self.publish("120005.00", 7100)
        self.assertTrue(self.attach("120005.00", 7200, horizontal_sigma_m=.02))
        frame("new_epoch")
        result = run_gate_node("const frames=" + json.dumps(frames) + r''';
out.rows = [];
for (const frame of frames) {
  const live = {current_fix: frame.fix, current_quality: frame.quality, system: {boot_id: "boot"}};
  g.noteLiveAnswer(live, frame.t);
  const saved = [...g.liveHold];
  g.liveHold.clear();
  const empty = g.measurementApproved(live);
  for (const [key, entry] of saved) g.liveHold.set(key, entry);
  const h = g.holdLiveMetrics(live, frame.t, false, {source: "live"}).h, quality = g.metricStates(g.gateRows(live), false).horizontal;
  out.rows.push({name: frame.name, t: frame.t, h, model: g.liveMetricModel(h, quality), note: g.heldValueAge(h.ageMs),
                 empty, held: g.measurementApproved(live), display: g.displayAccuracy(live.current_fix)});
}
''', extra_prefixes=HOLD_PREFIXES, extra_exports=HOLD_EXPORTS)
        self.assertEqual(result["failures"], [])
        rows = {row["name"]: row for row in result["rows"]}
        seed = frames[0]
        observed = seed["t"] - seed["fix"]["fix_age_ms"]
        self.assertEqual(rows["seed"]["h"], {"value": GST["horizontal_sigma_m"], "ageMs": seed["fix"]["fix_age_ms"],
                                             "origin": "current"})
        for row in result["rows"]:
            with self.subTest(phase=row["name"]):
                self.assertEqual(row["held"], row["empty"])
                if row["name"] in ("seed", "new_epoch"):
                    self.assertEqual(row["model"]["state"], "ok")
                    self.assertFalse(row["model"]["held"])
                    continue
                self.assertEqual(row["h"]["origin"], "held")
                self.assertEqual(row["h"]["value"], GST["horizontal_sigma_m"])
                self.assertEqual(row["h"]["ageMs"], row["t"] - observed)
                self.assertEqual(row["model"], {"held": True, "note": row["note"], "state": "stale"})
                # Within the GST grace the device keeps its verdict; afterwards approval is refused.
                self.assertIs(row["held"], row["name"] == "silence")
        self.assertEqual(rows["no_fix"]["display"], {})
        # Published at +7100, its own GST at +7200, rendered at +7200: the epoch is 100 ms old.
        self.assertEqual(rows["new_epoch"]["h"], {"value": .02, "ageMs": 100, "origin": "current"})
        self.assertTrue(rows["new_epoch"]["held"])

    def test_current_complete_estimate_is_not_presented_as_previous(self):
        self.publish("120000.00", 0, receiver_accuracy=dict(GST, utc="120000.00"))
        fix, quality = self.view()
        self.assertNotIn("previous_receiver_accuracy", fix)
        self.assertTrue(quality["accepted"])
        self.publish("120001.00", 1000)
        self.assertEqual(self.view()[0]["previous_receiver_accuracy"]["utc"], "120000.00")

    @unittest.skipIf(NODE is None, "node is unavailable")
    def test_partial_invalid_unheld_or_late_previous_and_stale_values_never_get_success_marks(self):
        result = run_gate_node(r'''
const run=current=>{const rows=g.gateRows(reasonLive([],{current_fix:current}));return{row:rows.find(row=>row.id==="accuracy").state,metric:g.metricStates(rows,false)};};
const bad=[null,undefined,0,-1,NaN,Infinity,"0.01",true];
out.invalid=bad.map(value=>run({...fix,receiver_accuracy:{horizontal_sigma_m:value,altitude_sigma_m:.02}}));
const previous={utc:"120000.00",age_ms:900,horizontal_sigma_m:.01,altitude_sigma_m:.02};
const pending={...fix,utc:"120001.00",receiver_accuracy:undefined,previous_receiver_accuracy:previous};
out.previous=g.displayAccuracy(pending);
out.previousStates=run(pending);
// #105: while the device holds its verdict (pending_gst) a previous estimate younger than 1500 ms is judged
// like its own GST frame by the held verdict; from 1500 ms (GST late) it is explicit and never passes.
const held={...pending,pending_gst:true};
out.heldStates=run(held);
out.ownStates=run({...fix,utc:"120001.00",receiver_accuracy:{utc:"120001.00",horizontal_sigma_m:.01,altitude_sigma_m:.02}});
out.lateStates=run({...held,previous_receiver_accuracy:{...previous,age_ms:1500}});
out.expired=g.displayAccuracy({...pending,previous_receiver_accuracy:{...previous,age_ms:2000}});
out.expiredFrame=g.previousAccuracy(pending,1100);
out.beforeDeadline=g.previousAccuracy(pending,1099);
out.sameEpoch=g.displayAccuracy({...pending,utc:previous.utc});
out.stale=g.displayAccuracy({...pending,stale:true});
out.noFix=g.displayAccuracy({...pending,qual:0});
out.legacyHeld=g.displayAccuracy({...pending,previous_receiver_accuracy:undefined,pending_gst:true,held_receiver_accuracy:previous});
out.ownWins=g.displayAccuracy({...pending,receiver_accuracy:{horizontal_sigma_m:.04,altitude_sigma_m:null}});
out.axes=run({...fix,receiver_accuracy:{horizontal_sigma_m:.04,altitude_sigma_m:null}});
out.mismatch=run({...fix,utc:"120001.00",receiver_accuracy:{utc:"120000.00",horizontal_sigma_m:.01,altitude_sigma_m:.02}});
const delayed=g.agePreviousAccuracy({current_fix:pending},1100);
out.delayed=g.displayAccuracy(delayed.current_fix);
out.originalAge=previous.age_ms;
''', extra_prefixes=("function metricStates(", "function agePreviousAccuracy("), extra_exports=("metricStates", "previousAccuracy", "agePreviousAccuracy"))
        for invalid in result["invalid"]:
            self.assertEqual(invalid["row"], "unknown")
            self.assertEqual(invalid["metric"]["horizontal"], "unknown")
            self.assertEqual(invalid["metric"]["vertical"], "unknown")
        self.assertEqual(result["previous"]["utc"], "120000.00")
        self.assertEqual(result["previousStates"]["row"], "unknown")
        self.assertEqual(result["previousStates"]["metric"]["horizontal"], "unknown")
        self.assertEqual(result["previousStates"]["metric"]["vertical"], "unknown")
        self.assertEqual(result["heldStates"], result["ownStates"])
        self.assertEqual(result["lateStates"]["row"], "unknown")
        self.assertEqual(result["lateStates"]["metric"]["horizontal"], "unknown")
        self.assertEqual(result["lateStates"]["metric"]["vertical"], "unknown")
        for key in ("expired", "sameEpoch", "stale", "noFix", "legacyHeld"):
            self.assertEqual(result[key], {}, key)
        self.assertIsNone(result["expiredFrame"])
        self.assertEqual(result["beforeDeadline"]["age_ms"], 900)
        self.assertEqual(result["ownWins"], {"horizontal_sigma_m": .04, "altitude_sigma_m": None})
        self.assertEqual(result["axes"]["metric"]["horizontal"], "unknown")
        self.assertEqual(result["axes"]["metric"]["vertical"], "unknown")
        self.assertEqual(result["mismatch"]["metric"]["horizontal"], "unknown")
        self.assertEqual(result["mismatch"]["metric"]["vertical"], "unknown")
        self.assertEqual(result["delayed"], {})
        self.assertEqual(result["originalAge"], 900)

    def test_repeated_gst_and_gga_for_the_same_utc_do_not_rejuvenate_previous_data(self):
        self.seed()
        self.assertTrue(self.attach("120000.00", 900))
        self.publish("120000.00", 1000, receiver_accuracy=dict(GST, utc="120000.00"))
        self.assertTrue(self.attach("120000.00", 1900))
        self.publish("120002.00", 2000)
        self.assertEqual(self.view()[0]["previous_receiver_accuracy"]["age_ms"], 1900)
        self.assertFalse(self.attach("120000.00", 2050))
        self.now = 102_100
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])
        self.assertFalse(self.attach("120000.00", 2500))
        self.publish("120003.00", 3000)
        self.assertNotIn("previous_receiver_accuracy", self.view()[0])

    def test_invalid_accuracy_and_utc_mismatch_never_seed_display_history(self):
        for value in (None, 0, -1, float("inf"), float("nan"), True, ".01"):
            with self.subTest(value=repr(value)):
                app = state.AppState()
                app._remember_display_accuracy(dict(GGA, utc="120000.00", receiver_accuracy={
                    "horizontal_sigma_m": value, "altitude_sigma_m": .02}), self.now)
                self.assertIsNone(app._display_accuracy)
        app = state.AppState()
        app._remember_display_accuracy(dict(GGA, utc="120001.00", receiver_accuracy=dict(
            GST, utc="120000.00")), self.now)
        self.assertIsNone(app._display_accuracy)

    def test_previous_estimate_preserves_epoch_provenance_in_the_bounded_sse_frame(self):
        import json
        import events
        from b_live_fixtures import common_live_worst_case, running_live_snapshot
        with common_live_worst_case() as now, mock.patch.object(web, "app", state.app):
            full = running_live_snapshot(now, sse=False)
            full["active_project"] = web.tracker.live_status(compact=True)["active_project"]
            app = state.app
            app.stats["gst_output_state"] = "receiving"
            bare = dict(app.last_fix, utc="120002.00")
            bare.pop("receiver_accuracy", None)
            with mock.patch.object(time, "ticks_ms", return_value=now + 1000):
                app.update_fix(bare)
            full["current_fix"], full["current_quality"] = web.current_fix_view(now + 1000)
            wire = events.live_wire(full)
            fix = wire["current_fix"]
            self.assertEqual(fix["utc"], "120002.00")
            self.assertEqual(fix["previous_receiver_accuracy"]["utc"], "120001.00")
            self.assertEqual(fix["previous_receiver_accuracy"]["age_ms"], 1000)
            self.assertNotIn("receiver_accuracy", fix)
            self.assertNotIn("held_receiver_accuracy", fix)
            frame = events.frame("live", json.dumps(wire, ensure_ascii=False, separators=(",", ":")))
            self.assertLessEqual(len(frame), 4608)
