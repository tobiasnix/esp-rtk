# SPDX-License-Identifier: AGPL-3.0-only
"""Pure presentation and command-boundary tests; native Kit behavior is in93 acceptance."""
import unittest

import navigation_fixtures
from stakeout_run_fixtures import mutated, run_mode, run_run
from stakeout_ui_fixtures import fixture, run_core


class GuideModelTests(unittest.TestCase):
    def test_four_courses_and_four_quadrants(self):
        import json
        vectors = fixture("stakeout_body_frame_vectors.json")["vectors"]
        out = run_core("out.rows=%s.map(v=>stakeoutBodyFrame(v,{valid:true,speed_mps:1,course_deg:v.course_deg},true));" % json.dumps(vectors))
        self.assertEqual(len(out["rows"]), 16)
        for vector, actual in zip(vectors, out["rows"]):
            self.assertAlmostEqual(actual["forward"], vector["forward_m"], places=12)
            self.assertAlmostEqual(actual["right"], vector["right_m"], places=12)
            self.assertAlmostEqual(actual["angle"], vector["angle_deg"], places=12)

    def test_invalid_stationary_or_unknown_motion_never_uses_heading(self):
        out = run_core("""
const g={dn_m:3,de_m:4,bearing_deg:53},base={valid:true,speed_mps:1,course_deg:90};
out.bad=[{},null,{...base,valid:false},{...base,course_deg:null},{...base,course_deg:NaN},{...base,course_deg:Infinity},{...base,course_deg:-1},{...base,course_deg:360},{...base,speed_mps:.49},{...base,speed_mps:null},{...base,speed_mps:NaN},{valid:true,speed_mps:1,heading:90}].map(m=>stakeoutBodyFrame(g,m,true));
out.stale=stakeoutBodyFrame(g,base,false);out.zero=stakeoutBodyFrame({dn_m:0,de_m:0,bearing_deg:null},base,true);
out.invalid=stakeoutBodyFrame({...g,dn_m:NaN},base,true);
""")
        self.assertEqual(out["bad"], [None] * 12)
        self.assertIsNone(out["stale"])
        self.assertIsNone(out["invalid"])
        self.assertEqual(out["zero"], {"forward": 0, "right": 0, "angle": None})

    def test_local_age_matches_receiver_exclusive_three_second_cutoff(self):
        out = run_core("""
const f={receivedAt:100,usable:true,rejected:null,packet:{target:{tid:'full/tid'},stale:false,fix_age_ms:0}};
out.edge=[100,3099,3100,3101].map(now=>stakeoutPositionFresh(f,now,'full/tid'));
out.bad=[null,-1,NaN,Infinity].map(age=>stakeoutPositionFresh({...f,packet:{...f.packet,fix_age_ms:age}},200,'full/tid'));
out.total=stakeoutPositionFresh({...f,packet:{...f.packet,fix_age_ms:2900}},200,'full/tid');
out.other=[stakeoutPositionFresh(f,100,'other/tid'),stakeoutPositionFresh({...f,rejected:'schema'},100,'full/tid'),stakeoutPositionFresh({...f,usable:false},100,'full/tid'),stakeoutPositionFresh(f,99,'full/tid')];
""", extra=("const FIX_STALE_AFTER_MS=",))
        self.assertEqual(out["edge"], [True, True, False, False])
        self.assertEqual(out["bad"] + out["other"] + [out["total"]], [False] * 9)

    def test_result_requires_stored_identity_and_position_policy(self):
        out = run_core("""
const body={action:'confirm',mode:'verified',project_id:'p1',tid:'full/tid',expect_gen:7},saved={persisted:true,status:'confirmed',mode:'verified',tid:'full/tid',gen:7,point_id:'point',actual:{lat_e8:5100000000,lon_e8:1000000000,alt_mm:null},quality:{fix_quality:'RTK_FIXED',samples:5,spread_max_m:0},dn_m:0,de_m:0,dist_m:0};
out.saved=stakeoutStoredResult(saved,body);out.bad=[{...saved,persisted:false},{...saved,tid:'different/tid'},{...saved,gen:8},{...saved,mode:'manual'},{...saved,actual:null},{...saved,point_id:null}].map(a=>stakeoutStoredResult(a,body));
const manual={...body,mode:'manual',record_position:false},empty={...saved,mode:'manual',point_id:null,actual:null,quality:null,dn_m:null,de_m:null,dist_m:null};
out.empty=stakeoutStoredResult(empty,manual);out.fake=[{...empty,dn_m:0},{...empty,actual:saved.actual},{...empty,quality:saved.quality},{...empty,point_id:'point'}].map(a=>stakeoutStoredResult(a,manual));
""")
        self.assertEqual(out["saved"]["quality"]["spread_max_m"], 0)
        self.assertEqual(out["bad"] + out["fake"], [None] * 10)
        for name in ("actual", "quality", "point_id", "dn_m", "de_m", "dist_m"):
            self.assertIsNone(out["empty"][name])

    def test_distance_far_unknown_and_whole_kilometres(self):
        out = run_core("out.rows=[{state:'far',dist_m:60000},{state:'fine',dist_m:0},{state:'coarse',dist_m:10000},{state:'coarse',dist_m:10001},{state:'coarse',dist_m:null}].map(stakeoutGuideDistance);")
        self.assertIn("coordinates", out["rows"][0])
        self.assertEqual(out["rows"][1], "0.00 m")
        self.assertEqual(out["rows"][3:], ["10 km", "—"])


# #113 B1.1: probes P01-P17, P14b, P26, P26b, P36, P38b, P38d and P44 of the plan prototype on the target run (DOM-free).
# Each body fills `out`, each check asserts on it (never inside Node, so a mutant is caught by an assertion). Every held
# write is delivered before a body awaits its command, so a mutant never stalls a run.
RUN_SCENARIOS = {
    "card": r"""
await ready(); out.ready = isReady(); const p = stakeoutRunCommand(ctx, run, "confirm"); await settle(); out.emitted = pending("confirm").length;
await deliverAll("confirm"); await p; out.point = run.result && run.result.point_id; out.saved = said("stakeout.saved");
""",
    "own_selection": r"""
await enter(); await show(T(1)); dev.session = T(1); dev.near = true; await sendPacket(); out.before = isReady();
await deliverAll("select_target"); await sendPacket(); out.after = isReady();
dev.near = false; dev.session = null; await enter(); await show(T(1)); await deliverAll("select_target"); out.noPacket = isReady();
dev.near = true; await sendPacket(); out.packetLater = isReady();
dev.near = false; dev.session = null; await enter(); await show(T(1)); const refused = pending("select_target")[0]; refused.done = true;
refused.answer(409, {error: "recording_active"}); await settle(); dev.session = T(1); dev.near = true; await sendPacket(); out.refused = [run.busy, isReady()];
""",
    "select_late": r"""
await enter(); const old = await show(T(1)), first = pending("select_target")[0], next = await show(T(2)); await deliver(first);
out.late = [old.selected, next.selected]; await deliverAll("select_target"); out.own = next.selected;
dev.session = null; await enter(); const a = await show(T(1)); await deliverAll("select_target"); const b = await show(T(2));
out.early = [a.selected, a.signal.aborted, b.selected]; await deliverAll("select_target");
""",
    "confirm_late": r"""
await ready(); const own = run, p = stakeoutRunCommand(ctx, own, "confirm"); await settle(); const entry = pending("confirm")[0];
mode.abort(); await deliver(entry); await p; out.late = [Boolean(own.result), said("stakeout.saved"), stateOf(T(1))[1]];
await ready(T(2)); const q = stakeoutRunCommand(ctx, run, "confirm"); await settle(); await deliverAll("confirm"); await q;
const kept = run; mode.abort(); await settle(); out.early = [Boolean(kept.result), said("stakeout.saved")];
""",
    "token_end": r"""
await ready(); holdToken(); const before = reads("/api/session").length, p = stakeoutRunCommand(ctx, run, "skip"); await settle();
out.token = reads("/api/session").length - before; await show(T(2)); await releaseToken(); const sent = emitted("skip");
await deliverAll("skip"); const result = await p; out.r = [sent, result && result.outcome, stateOf(T(1))[1]];
out.marked = w0.some(call => call.notEmitted && call.body.action === "skip"); await deliverAll("select_target");
""",
    "token_then_end": r"""
await ready(); holdToken(); const p = stakeoutRunCommand(ctx, run, "skip"); await settle(); await releaseToken();
out.emitted = pending("skip").length; const entry = pending("skip")[0]; await show(T(2)); if (entry) await deliver(entry); await p;
out.saved = said("stakeout.saved"); await deliverAll("select_target");
""",
    "retry_unconfirmed": r"""
await ready(); const p = stakeoutRunCommand(ctx, run, "confirm"); await settle(); await lose(pending("confirm")[0]);
holdToken(); const before = reads("/api/session").length; await advance(1000); out.token = reads("/api/session").length - before;
mode.abort(); await releaseToken(); await deliverAll("confirm"); out.outcome = (await p).outcome;
""",
    "second_tap": r"""
await ready(); const a = stakeoutRunCommand(ctx, run, "skip"), b = stakeoutRunCommand(ctx, run, "skip"); await settle();
out.inflight = pending("skip").length; await deliverAll("skip"); await a; out.second = await b; out.busy = run.busy;
""",
    "undo_foreign": r"""
await ready(); await confirmed(); dev.points.push({kind: "asset", feature_id: "foreign", inventory_epoch: 1, index: 9, record_order: 99, tid: T(2)});
const p = stakeoutRunUndo(ctx, run); await settle(); out.sent = emitted("/api/tracking"); await deliverAll("/api/tracking");
out.outcome = await p; out.blocked = run.undoBlocked;
""",
    "undo_own": r"""
await ready(); await confirmed(); const p = stakeoutRunUndo(ctx, run); await settle(); out.sent = pending("/api/tracking").length;
await deliverAll("/api/tracking"); out.outcome = await p; out.after = [run.result, stateOf(T(1))[1], stateOf(T(1))[2], said("stakeout.guide.undone")];
""",
    "undo_late": r"""
await ready(); await confirmed(); const own = run, p = stakeoutRunUndo(ctx, own); await settle(); const entry = pending("/api/tracking")[0];
mode.abort(); await settle(); if (entry) await deliver(entry); out.outcome = await p; out.after = [said("stakeout.guide.undone"), Boolean(own.result)];
""",
    "skip_card": r"""
await ready(); const p = stakeoutRunCommand(ctx, run, "skip"); await settle(); await deliverAll("skip"); const result = await p;
out.r = [result.outcome, run.result];
""",
    "repeat": r"""
await ready(); const p = stakeoutRunCommand(ctx, run, "confirm"); await settle(); await lose(pending("confirm")[0]); await advance(1000);
out.again = pending("confirm").length; await deliverAll("confirm"); const result = await p;
out.r = [result.outcome, Boolean(run.result), cmds.size]; out.cmds = requests.filter(entry => entry.body && entry.body.action === "confirm").map(entry => entry.body.cmd);
""",
    "changed": r"""
await ready(); const row = stateOf(T(1)); row[1] = "confirmed"; row[3] = "manual";
const p = stakeoutRunCommand(ctx, run, "confirm"); await settle(); await deliverAll("confirm"); await p;
out.r = [Boolean(run.result), said("stakeout.changed")];
""",
    "unmeasured_undo": r"""
await ready(); const p = stakeoutRunCommand(ctx, run, "unmeasured"); await settle(); await deliverAll("confirm"); await p;
out.card = run.result ? run.result.point_id : "none"; const u = stakeoutRunUndo(ctx, run); await settle(); const entry = pending("reopen")[0];
out.gen = entry ? entry.body.expect_gen : null; await deliverAll("reopen"); out.outcome = await u;
""",
    "unmeasured_undo_late": r"""
await ready(); const p = stakeoutRunCommand(ctx, run, "unmeasured"); await settle(); await deliverAll("confirm"); await p;
const own = run, u = stakeoutRunUndo(ctx, own); await settle(); const entry = pending("reopen")[0]; mode.abort(); await settle();
if (entry) await deliver(entry); out.outcome = await u; out.after = [said("stakeout.guide.undone"), Boolean(own.result)];
""",
    "ready_lapsed": r"""
await ready(); dev.near = false; await sendPacket(); const p = stakeoutRunCommand(ctx, run, "confirm"); await settle();
out.sent = emitted("confirm"); await deliverAll("confirm"); out.r = await p;
""",
    "lapse_token": r"""
await ready(); holdToken(); const p = stakeoutRunCommand(ctx, run, "confirm"); await settle(); dev.near = false; await sendPacket();
await releaseToken(); out.sent = pending("confirm").length; await deliverAll("confirm"); const result = await p;
out.r = [result.outcome, Boolean(run.result), messages.filter(item => item[0] === "critical").length];
""",
    "late_undo_global": r"""
await ready(); await confirmed(); const p = stakeoutRunUndo(ctx, run); await settle(); const entry = pending("/api/tracking")[0];
out.sent = Boolean(entry); mode.abort(); await settle();
store.set({live: {...(store.state.live || {}), revision: 99, undo_candidate: {feature_id: "newer"}}}); if (entry) await deliver(entry); await p;
out.live = [store.state.live.revision, store.state.live.undo_candidate && store.state.live.undo_candidate.feature_id]; out.undone = said("stakeout.guide.undone");
""",
    "undo_delta": r"""
await ready(); await confirmed(); const p = stakeoutRunUndo(ctx, run); await settle(); await deliverAll("/api/tracking"); out.outcome = await p;
out.r = [store.state.live && store.state.live.revision, dev.revision];
""",
    "reactivation": r"""
await ready(); await confirmed(); reactivationRun = {}; const p = stakeoutRunUndo(ctx, run); await settle(); out.sent = emitted("/api/tracking");
await deliverAll("/api/tracking"); out.outcome = await p; reactivationRun = null; const last = messages[messages.length - 1];
out.message = [last[0], last[1] === tr("ui.reactivation_busy", "")]; out.card = Boolean(run.result);
""",
    "busy_sync": r"""
await ready(); syncs.length = 0; const p = stakeoutRunCommand(ctx, run, "skip"); await settle(); out.during = syncs.slice();
await deliverAll("skip"); await p; out.after = syncs.slice();
""",
    "w0_mark": r"""
await ready(); const p = stakeoutRunCommand(ctx, run, "skip"); await settle(); await fail(pending("skip")[0]); await advance(1000);
await deliverAll("skip"); out.outcome = (await p).outcome;
""",
    "late_command": r"""
await ready(); const old = run, p = stakeoutRunCommand(ctx, old, "skip"); await settle(); const entry = pending("skip")[0]; await show(T(2));
const before = syncs.length; if (entry) await deliver(entry); await p; out.r = [old.busy, syncs.length - before, said("stakeout.saved")];
await deliverAll("select_target");
""",
    "late_undo_run": r"""
await ready(); await confirmed(); const old = run, p = stakeoutRunUndo(ctx, old); await settle(); const entry = pending("/api/tracking")[0];
await show(T(2)); const before = syncs.length; if (entry) await deliver(entry); await p; out.r = [old.busy, syncs.length - before];
await deliverAll("select_target");
""",
    "undo_token": r"""
await ready(); await confirmed(); holdToken(); const before = reads("/api/session").length, p = stakeoutRunUndo(ctx, run); await settle();
const token = reads("/api/session").slice(before)[0]; out.token = Boolean(token); dev.hold.delete("/api/session");
if (token) token.fail(new TypeError("Failed to fetch")); await settle(); await deliverAll("/api/tracking"); out.outcome = await p;
out.sent = emitted("/api/tracking"); out.warned = said("stakeout.unconfirmed");
""",
    "card_fields": r"""
await ready(); await confirmed(); out.card = run.result; out.answer = answers.find(answer => answer.point_id);
out.cmd = requests.find(entry => entry.body && entry.body.action === "confirm").body.cmd;
""",
    "select_busy": r"""
await enter(); syncs.length = 0; await show(T(1)); out.during = [run.busy, syncs.slice()]; const skip = stakeoutRunCommand(ctx, run, "skip"); await settle();
out.skips = pending("skip").length; await deliverAll("skip"); await deliverAll("select_target"); out.skip = await skip;
out.after = [run.busy, syncs[syncs.length - 1], run.selected];
""",
    "ready_gen": r"""
dev.progressFails = true; await ready(); out.failed = isReady();
dev.progressFails = false; await ctx.refreshOverview(); await sendPacket(); out.recovered = isReady();
""",
    "latch_all": r"""
await ready(); await confirmed(); ctx.calm("stakeout_write_uncertain", "overview"); const before = requests.length;
const reopen = stakeoutRunCommand(ctx, run, "reopen"); await settle(); await deliverAll("reopen");
const undo = stakeoutRunUndo(ctx, run); await settle(); await deliverAll("/api/tracking"); out.result = [await reopen, await undo];
await show(T(2)); await deliverAll("select_target"); await sendPacket(); const from = requests.length;
const calls = ["skip", "found", "unmeasured", "confirm"].map(action => stakeoutRunCommand(ctx, run, action)); await settle();
for (const action of ["skip", "confirm"]) await deliverAll(action); out.commands = await Promise.all(calls);
out.sent = requests.slice(before).filter(entry => entry.method === "POST" && entry.body.action !== "select_target").length;
out.reads = requests.slice(before, from).filter(entry => entry.path === "/api/ui/live").length;
""",
}


def check_card(case, out):
    case.assertTrue(out["ready"], "ready after the own selection and a ready packet")
    case.assertEqual((out["emitted"], out["point"], out["saved"]), (1, "pt1", 1))


def check_own_selection(case, out):
    case.assertFalse(out["before"], "a packet naming the target never stands in for the own selection")
    case.assertTrue(out["after"])
    case.assertFalse(out["noPacket"], "not ready without a ready packet")
    case.assertTrue(out["packetLater"])
    case.assertEqual(out["refused"], [None, False], "a refused selection is no selection, though the device names the target")


def check_select_late(case, out):
    case.assertEqual(out["late"], [False, False], "the old answer selects neither the ended nor the new run")
    case.assertTrue(out["own"], "the new run is selected by its own answer")
    case.assertEqual(out["early"], [True, True, False])


def check_confirm_late(case, out):
    case.assertEqual(out["late"], [False, 0, "confirmed"], "no card and no message for an ended mode; the device kept it")
    case.assertEqual(out["early"], [True, 1])


def check_token_end(case, out):
    case.assertEqual(out["token"], 1)
    case.assertEqual(out["r"], [0, "not_sent", "open"])
    case.assertTrue(out["marked"], "not_sent carries W0's own mark")


def check_token_then_end(case, out):
    case.assertEqual(out["emitted"], 1)
    case.assertEqual(out["saved"], 0, "a late skip answer shows nothing")


def check_retry_unconfirmed(case, out):
    case.assertEqual(out["token"], 1, "the second attempt waits for a token")
    case.assertEqual(out["outcome"], "unconfirmed", "the first attempt reached the device")


def check_second_tap(case, out):
    case.assertEqual((out["inflight"], out["second"], out["busy"]), (1, None, None))


def check_undo_foreign(case, out):
    case.assertEqual((out["sent"], out["outcome"], out["blocked"]), (0, "not_last", True))


def check_undo_own(case, out):
    case.assertEqual(out["sent"], 1)
    case.assertEqual(out["outcome"], "undone")
    case.assertEqual(out["after"], [None, "open", 1, 1])


def check_undo_late(case, out):
    case.assertEqual(out["outcome"], "ended")
    case.assertEqual(out["after"], [0, True], "an ended run keeps its card state and reports nothing")


def check_skip_card(case, out):
    case.assertEqual(out["r"], ["saved", None])


def check_repeat(case, out):
    case.assertEqual(out["again"], 1, "the same body again")
    case.assertEqual(out["r"], ["saved", True, 1])
    case.assertEqual(len(set(out["cmds"])), 1)


def check_changed(case, out):
    case.assertEqual(out["r"], [False, 1])


def check_unmeasured_undo(case, out):
    case.assertIsNone(out["card"], "a card without a point")
    case.assertEqual((out["gen"], out["outcome"]), (0, "undone"))


def check_unmeasured_undo_late(case, out):
    case.assertEqual(out["outcome"], "ended")
    case.assertEqual(out["after"], [0, True])


def check_ready_lapsed(case, out):
    case.assertEqual((out["sent"], out["r"]), (0, None))


def check_lapse_token(case, out):
    case.assertEqual(out["sent"], 1, "the write leaves after the token (named boundary B-1)")
    case.assertEqual(out["r"], ["refused", False, 1])


def check_late_undo_global(case, out):
    case.assertTrue(out["sent"])
    case.assertEqual(out["live"], [99, "newer"], "the newer global live state stays")
    case.assertEqual(out["undone"], 0)


def check_undo_delta(case, out):
    case.assertEqual(out["outcome"], "undone")
    case.assertEqual(out["r"][0], out["r"][1], "the own answer applies its tracking delta")


def check_reactivation(case, out):
    case.assertEqual((out["sent"], out["outcome"], out["card"]), (0, "refused", True))
    case.assertEqual(out["message"], ["critical", True])


def check_busy_sync(case, out):
    case.assertEqual(out["during"], ["skip"])
    case.assertEqual(out["after"], ["skip", None])


def check_w0_mark(case, out):
    case.assertEqual(out["outcome"], "saved", "a transport failure is never not_sent")


def check_late_command(case, out):
    case.assertEqual(out["r"], ["skip", 0, 0], "the ended run keeps its mark; no switch refresh, no message")


def check_late_undo_run(case, out):
    case.assertEqual(out["r"], ["undo", 0])


def check_undo_token(case, out):
    case.assertTrue(out["token"])
    case.assertEqual((out["outcome"], out["sent"], out["warned"]), ("unconfirmed", 0, 1))


def check_card_fields(case, out):
    case.assertEqual(out["card"], {**out["answer"], "cmd": out["cmd"]}, "the card is the own answer field by field")


def check_select_busy(case, out):
    case.assertEqual(out["during"], ["select", ["select"]], "the selection is the run's busy state; the switch refreshed")
    case.assertEqual((out["skips"], out["skip"]), (0, None), "no command overlaps the selection")
    case.assertEqual(out["after"], [None, None, True], "free again with its own answer; the switch refreshed")


def check_ready_gen(case, out):
    case.assertFalse(out["failed"], "Record is never ready without the generation it needs (unreadable progress)")
    case.assertTrue(out["recovered"])


def check_latch_all(case, out):
    case.assertEqual(out["result"], [None, None], "Repeat and Undo refused at their entry while the write latch holds")
    case.assertEqual(out["commands"], [None] * 4, "Skip, Found, without position and Record refused at their entry")
    case.assertEqual((out["sent"], out["reads"]), (0, 0), "nothing sent, not even the undo's candidate read")


RUN_CHECKS = {name[len("check_"):]: value for name, value in globals().items() if name.startswith("check_")}


def run_red(scenarios, checks):
    """The names whose check fails; a runtime error in Node is raised, never counted as red."""
    red = []
    for name, body in scenarios.items():
        out = run_run(body)
        try:
            checks[name](unittest.TestCase(), out)
        except AssertionError:
            red.append(name)
    return red


class RunAutomaton(unittest.TestCase):
    """The target run (DOM-free): own selection, readiness, one command per run, owner-aware undo, W0's mark."""

    def check(self, name):
        RUN_CHECKS[name](self, run_run(RUN_SCENARIOS[name]))

    def test_select_then_ready_then_confirm_makes_the_card(self):
        self.check("card")

    def test_record_waits_for_the_own_selection(self):
        self.check("own_selection")

    def test_select_answer_after_a_target_change_selects_nothing(self):
        self.check("select_late")

    def test_confirm_answer_after_the_mode_ended_changes_nothing(self):
        self.check("confirm_late")

    def test_run_ending_during_the_token_sends_nothing(self):
        self.check("token_end")
        self.check("token_then_end")

    def test_retry_not_emitted_is_unconfirmed(self):
        self.check("retry_unconfirmed")

    def test_second_tap_while_busy_sends_nothing(self):
        self.check("second_tap")

    def test_undo_refuses_a_foreign_last_point(self):
        self.check("undo_foreign")

    def test_undo_removes_the_own_point_and_reopens(self):
        self.check("undo_own")

    def test_undo_answer_after_the_mode_ended_changes_nothing(self):
        self.check("undo_late")

    def test_unmeasured_undo_reopens_at_its_generation(self):
        self.check("unmeasured_undo")

    def test_unmeasured_undo_answer_after_mode_end_changes_nothing(self):
        self.check("unmeasured_undo_late")

    def test_skip_has_no_result_card(self):
        self.check("skip_card")

    def test_lost_answer_then_repeat_is_saved(self):
        self.check("repeat")

    def test_target_changed_meanwhile_warns_without_card(self):
        self.check("changed")

    def test_record_tap_after_readiness_ended_sends_nothing(self):
        self.check("ready_lapsed")

    def test_readiness_lapse_during_the_token_is_refused_by_the_device(self):
        self.check("lapse_token")

    def test_late_undo_keeps_newer_global_state(self):
        self.check("late_undo_global")

    def test_undo_answer_of_a_live_run_applies_its_delta(self):
        self.check("undo_delta")

    def test_reactivation_refuses_the_undo_locally(self):
        self.check("reactivation")

    def test_every_busy_transition_refreshes_the_switch(self):
        self.check("busy_sync")

    def test_not_sent_needs_the_w0_mark(self):
        self.check("w0_mark")

    def test_late_command_answer_touches_no_ended_run(self):
        self.check("late_command")

    def test_late_undo_answer_touches_no_ended_run(self):
        self.check("late_undo_run")

    def test_undo_token_failure_is_never_not_sent(self):
        self.check("undo_token")

    def test_result_card_is_the_own_answer_field_by_field(self):
        self.check("card_fields")

    def test_the_selection_is_part_of_the_busy_state(self):
        self.check("select_busy")

    def test_record_needs_the_generation_of_the_progress(self):
        self.check("ready_gen")

    def test_the_write_latch_refuses_every_command_at_its_entry(self):
        self.check("latch_all")

    def test_every_write_of_the_run_carries_its_signal(self):
        """Review focus 4: no stakeout POST without the owner's signal in the run's code."""
        import re
        text = navigation_fixtures.APP_JS
        self.assertEqual(re.findall(r'api\.post\("/api/stakeout",[^)]*\)', text),
                         ['api.post("/api/stakeout",payload,{signal})'])
        self.assertIn('api.post("/api/tracking",{action:"undo",expect},{signal})', text)


# Each rule of the run broken once (the prototype's mutants on the built bundle): exactly the named scenarios turn red.
P95 = "async function stakeoutRunCommand(ctx,run,action,note,options){\n  "
RUN_MUTANTS = {
    "w0off": ([('async function stakeoutAction(payload,signal){return api.post("/api/stakeout",payload,{signal});}',
                'async function stakeoutAction(payload,signal){return api.post("/api/stakeout",payload);}')], ["token_end", "retry_unconfirmed"]),
    "lateanswer": ([('sleep:options&&options.sleep});if(run.signal.aborted)return result;stakeoutRunBusy(ctx,run,null);',
                     'sleep:options&&options.sleep});stakeoutRunBusy(ctx,run,null);')], ["confirm_late", "late_command"]),
    "notsent": ([('if(failure&&failure.notEmitted)return attempt===1?{outcome:"not_sent",error:failure,left:left()}:{outcome:"unconfirmed",error,left:left()};',
                  'if(failure&&failure.notEmitted)return {outcome:"not_sent",error:failure,left:left()};')], ["retry_unconfirmed"]),
    "undoidentity": ([('if(!candidate||candidate.kind!=="asset"||candidate.feature_id!==result.point_id){run.undoBlocked=true;outcome="not_last";}else{',
                       'if(!candidate){run.undoBlocked=true;outcome="not_last";}else{')], ["undo_foreign"]),
    "readyselect": ([("return !run.signal.aborted&&run.selected&&!run.busy", "return !run.signal.aborted&&!run.busy")], ["own_selection"]),
    "resultidentity": ([('const saved=body.action==="confirm"?stakeoutStoredResult(result.answer,body):null;', "const saved=result.answer;")], ["skip_card"]),
    "selectlate": ([('return calm?"calm":"refused";}if(run.signal.aborted)return "ended";ctx.calm(null,"select");', 'return calm?"calm":"refused";}ctx.calm(null,"select");')], ["select_late"]),
    "readyguard": ([('||action==="confirm"&&!stakeoutRunReady(ctx,run,now)', "")], ["ready_lapsed"]),
    "busy": ([(P95 + "if(run.busy||run.signal.aborted)return null;", P95 + "if(run.signal.aborted)return null;")], ["second_tap", "select_busy"]),
    "undolate": ([('if(run.signal.aborted)return "ended";if(outcome==="undone"){', 'if(outcome==="undone"){')], ["unmeasured_undo_late"]),
    "undoowner": ([("return signal.aborted?null:applyTrackingMutation(result);}", "return applyTrackingMutation(result);}")], ["late_undo_global"]),
    "busysync": ([('ctx.notify("busy");fieldSyncModeSwitch();}', 'ctx.notify("busy");}')], ["busy_sync", "select_busy"]),
    "readygen": ([("&&Number.isInteger(ctx.progress.gen(run.tid))&&!stakeoutLatched(ctx);}", "&&!stakeoutLatched(ctx);}")], ["ready_gen"]),
    "selectbusy": ([('run.refusal=null;stakeoutRunBusy(ctx,run,"select");', "run.refusal=null;")], ["select_busy"]),
    "notsentflag": ([("if(failure&&failure.notEmitted)return attempt===1?", "if(failure&&(failure.notEmitted||failure.status==null))return attempt===1?")], ["retry_unconfirmed", "repeat", "w0_mark"]),
    "latebusy": ([('sleep:options&&options.sleep});if(run.signal.aborted)return result;stakeoutRunBusy(ctx,run,null);',
                   'sleep:options&&options.sleep});stakeoutRunBusy(ctx,run,null);if(run.signal.aborted)return result;')], ["late_command"]),
    "lateundobusy": ([("finally{if(!run.signal.aborted)stakeoutRunBusy(ctx,run,null);}", "finally{stakeoutRunBusy(ctx,run,null);}")], ["late_undo_run"]),
    "resultcopy": ([("if(saved){run.result={...saved,cmd:body.cmd};", "if(saved){run.result={...saved,actual:ctx.frame()&&ctx.frame().packet.position,cmd:body.cmd};")], ["card_fields"]),
    "undonotsent": ([('outcome=run.signal.aborted?"ended":error.notEmitted?"not_sent":',
                      'outcome=run.signal.aborted?"ended":error.notEmitted||error.status==null&&!error.code?"not_sent":')], ["undo_token"]),
}


class RunMutants(unittest.TestCase):
    def test_every_rule_of_the_run_broken_once_is_caught(self):
        self.assertEqual(run_red(RUN_SCENARIOS, RUN_CHECKS), [], "the unmutated tree is green")
        for name, (edits, expected) in RUN_MUTANTS.items():
            with self.subTest(mutant=name), mutated(edits):
                self.assertEqual(run_red(RUN_SCENARIOS, RUN_CHECKS), expected)


# #113 B1.2: the mode on the frame's slots (provider mount, instance, route, number block, status line, bar, map per target,
# notes, "Select again", restore); probes P27-P27c, P30, P31 (map part), P31c, P32, P32b, P35, P37, P37b of the prototype.
MODE_SCENARIOS = {
    "mount_target": r"""
await mountMode(); out.root = run && run.tid; out.write = routeWrites.map(item => [item.path, item.ok]);
await mountMode("#" + stakeoutGuidePath(T(2))); out.routed = run && run.tid;
dev.session = T(3); await mountMode(); out.session = run && run.tid; dev.session = null;
await mountMode("#" + stakeoutGuidePath("so-0000000f/1/1")); out.foreign = [run && run.tid, leadText().includes(tr("stakeout.guide.foreign_target", ""))];
dev.active = null; await mountMode(); out.none = [stakeoutModeNow && stakeoutModeNow.run, leadText().includes(tr("field.mode_no_project", ""))];
""",
    "mount_ends": r"""
dev.hold.add("/api/tracking"); await mountMode(); frameCtl.abort(); await settle(); dev.hold.delete("/api/tracking");
for (const entry of reads("/api/tracking")) entry.answer(200, {active_project_id: "p1", projects: [project]}); await settle();
out.tracking = [stakeoutModeNow, overviewReads(), Boolean(slots.lead.querySelector("[data-problem]"))];
dev.hold.add("/api/stakeout?project_id"); await mountMode(); frameCtl.abort(); await settle(); dev.hold.delete("/api/stakeout?project_id");
for (const entry of reads("/api/stakeout?project_id")) entry.answer(200, {}); await settle(20);
out.overview = [stakeoutModeNow, posts("select_target").length, buttons("skip").length, Boolean(slots.lead.querySelector("[data-problem]"))];
""",
    "number_block": r"""
await modeReady(); const ordinal = () => slots.lead.querySelector(".guide-ordinal").textContent;
const prev = () => kitNodes.filter(node => node.kind === "button" && node.opts.label === "‹").pop();
out.first = [ordinal(), prev().opts.disabled, prev().opts.reason === tr("stakeout.guide.first", "")];
await showTid(T(2)); await deliverAll("select_target"); out.second = [ordinal(), prev().opts.disabled];
""",
    "distance_held": r"""
await modeReady(); const fresh = {...metricOf().opts}; dev.hold.add("/api/stakeout/live"); await advance(4000); const held = {...metricOf().opts};
await showTid(T(2)); const other = {...metricOf().opts};
out.r = [fresh.value != null, fresh.state, held.value != null, held.state, other.value];
""",
    "deltas_status": r"""
await modeReady(); const text = leadText();
out.r = [text.split("ΔN").length - 1, text.split("ΔE").length - 1, slots.lead.querySelectorAll(".guide-state").length,
  slots.lead.querySelectorAll(".guide-reason").length, slots.lead.querySelector(".guide-state").textContent.length > 0];
""",
    "record_reason": r"""
await mountMode(); const record = () => buttons("confirm")[0];
out.before = [record().opts.disabled, record().opts.reason === tr("stakeout.guide.selecting", ""), record().opts.subtitle];
await deliverAll("select_target"); dev.near = true; await advance(1100);
out.ready = [record().opts.disabled, record().opts.reason, record().opts.subtitle === tr("stakeout.guide.ready_sub", "", {count: 5})];
dev.near = false; await advance(1100); out.after = [record().opts.disabled, Boolean(record().opts.reason), record().opts.subtitle];
out.bars = bars.length > 0 && bars[bars.length - 1].kind === "actionBar";
""",
    "accuracy": r"""
// The shared packet carries #122's accuracy_age_ms; "without" takes it out of a copy of the position.
const packet = runPacket(), {accuracy_age_ms: _age, ...position} = packet.position, base = {...packet, position};
out.without = "accuracy_age_ms" in stakeoutLiveDelta(null, base, false).current_fix;
out.with = stakeoutLiveDelta(null, {...base, position: {...base.position, accuracy_age_ms: 700}}, false).current_fix.accuracy_age_ms;
""",
    "switch_lock": r"""
await modeReady(); syncs.length = 0; tap(buttons("skip")[0]); await settle(); out.locked = fieldModeLocked(store.state.live);
out.during = syncs.slice(); await deliverAll("skip"); await settle(20); await deliverAll("select_target"); await settle(20); out.after = syncs.slice(); out.saving = tr("stakeout.saving", "");
""",
    "pagehide_token": r"""
await modeReady(); holdToken(); tap(buttons("skip")[0]); await settle(); await fire("pagehide", {persisted: true}); await releaseToken();
const sent = emitted("skip"); await deliverAll("skip"); out.r = [sent, said("stakeout.saved"), stateOf(T(1))[1]];
""",
    "pagehide_answer": r"""
await modeReady(); tap(buttons("skip")[0]); await settle(); out.sent = emitted("skip"); await fire("pagehide", {persisted: true});
await deliverAll("skip"); await settle(10); out.saved = said("stakeout.saved");
""",
    "restore": r"""
await modeReady(); const old = stakeoutModeNow; await fire("pagehide", {persisted: true}); out.ended = old.signal.aborted;
await fire("pageshow", {persisted: true}); await settle(30); await deliverAll("select_target"); const now = stakeoutModeNow;
out.fresh = [!!now && now !== old, !!now && !now.signal.aborted, !!now && !!now.run && !now.run.signal.aborted];
""",
    "late_skip": r"""
await modeReady(); tap(buttons("skip")[0]); await settle(); const entry = pending("skip")[0]; await showTid(T(2)); await deliverAll("select_target");
if (entry) await deliver(entry); await settle(20); syncRun(); out.tid = run.tid;
""",
    "map_target": r"""
await modeReady(); out.first = layerTids[layerTids.length - 1]; await showTid(T(2)); out.second = layerTids[layerTids.length - 1];
await deliverAll("select_target");
""",
    "foreign_note": r"""
const note = () => leadText().includes(tr("stakeout.guide.foreign_target", ""));
await mountMode("#" + stakeoutGuidePath("so-0000000f/1/1")); await deliverAll("select_target"); dev.near = true; await advance(1100);
out.shown = note(); await showTid(T(2)); await deliverAll("select_target"); out.gone = !note();
""",
    "reselect_foreign": r"""
await modeReady(); await advance(100); dev.session = T(2); await advance(1100); const again = buttons("reselect"); out.count = again.length;
if (again[0]) tap(again[0]); await settle(); const entry = pending("select_target")[0]; out.tid = entry ? entry.body.tid : null;
await deliverAll("select_target"); await advance(1100); out.after = [run.selected, !slots.lead.querySelector('[data-notice="target-lost"]')];
""",
    "reselect_restart": r"""
await modeReady(); await advance(100); dev.fixSeq = 1; dev.session = null; await advance(1100); const again = buttons("reselect"); out.count = again.length;
await showTid(T(2)); await deliverAll("select_target"); const before = emitted("select_target"); if (again[0]) again[0].opts.onActivate();
await settle(); out.extra = emitted("select_target") - before; await deliverAll("select_target");
""",
    "restore_route": r"""
await mountMode("#" + stakeoutGuidePath(T(1))); await deliverAll("select_target"); await showTid(T(2)); await deliverAll("select_target");
await fire("pagehide", {persisted: true}); await fire("pageshow", {persisted: true}); await settle(30); syncRun(); out.tid = run && run.tid;
await deliverAll("select_target");
""",
    "ordinary_pageshow": r"""
await modeReady(); await fire("pageshow", {persisted: false}); const old = stakeoutModeNow; await fire("pagehide", {persisted: true});
await fire("pageshow", {persisted: true}); await settle(30); const now = stakeoutModeNow; out.fresh = !!now && now !== old && !now.signal.aborted;
await deliverAll("select_target");
""",
    "reselect_late": r"""
const again = () => kitNodes.filter(node => node.kind === "button" && node.opts.label === tr("stakeout.reselect", "") && !node.opts.signal.aborted).pop();
await modeReady(); await advance(100); dev.session = T(2); await advance(1100); tap(again()); await settle();
frameCtl.abort(); await settle(); await deliverAll("select_target"); await settle(20); out.lost = slots.lead.querySelectorAll('[data-notice="target-lost"]').length;
dev.session = null; await mountMode(); const refused = pending("select_target")[0]; refused.done = true; refused.answer(409, {error: "recording_active"}); await settle(20);
tap(again()); await settle(); frameCtl.abort(); await settle(); await deliverAll("select_target"); await settle(20);
out.refused = slots.lead.querySelectorAll('[role="alert"]').length;
""",
    "overview_retry": r"""
const retry = () => buttons("retry-overview").pop();
dev.overviewAnswers = [[503, {error: "stakeout_busy"}]]; await mountMode();
out.first = [!!retry(), !slots.lead.querySelector("[data-skeleton]"), leadText().includes(tr("stakeout.calm.stakeout_busy", ""))];
tap(retry()); await settle(30); syncRun(); out.mounted = [!!run, pending("select_target").length]; await deliverAll("select_target");
dev.overviewAnswers = [[503, {error: "stakeout_busy"}]]; await mountMode(); const old = retry(); frameCtl.abort(); await settle();
const before = reads("/api/stakeout?project_id").length; tap(old); await settle(30); out.ended = [!!old, reads("/api/stakeout?project_id").length - before];
""",
    "select_retry": r"""
await mountMode(); const refused = pending("select_target")[0]; refused.done = true; refused.answer(503, {error: "stakeout_busy"}); await settle(20);
const again = buttons("reselect"); out.count = again.length; if (again[0]) tap(again[0]); await settle(); out.sent = pending("select_target").length;
await deliverAll("select_target"); await settle(20); out.selected = run.selected;
""",
    "repeat_finished": r"""
const shown = () => { const bar = bars[bars.length - 1]; return bar ? bar.items.map(node => node.dataset.action) : null; };
stateOf(T(2))[1] = "skipped"; stateOf(T(3))[1] = "confirmed"; stateOf(T(3))[3] = "manual";
await modeReady(); tap(buttons("skip")[0]); await settle(); await deliverAll("skip"); await settle(20); await advance(1100); syncRun();
out.last = [run.tid, shown(), buttons("repeat")[0].opts.disabled, buttons("next")[0].opts.disabled];
await showTid(T(3)); await deliverAll("select_target"); await advance(1100); out.revisit = [shown(), buttons("repeat")[0].opts.disabled];
tap(buttons("repeat")[0]); await settle(); out.sent = pending("reopen").map(entry => entry.body.tid); await deliverAll("reopen"); await settle(20);
await advance(1100); out.after = [shown(), stateOf(T(3))[1]];
""",
    "progress_unavailable": r"""
const state = action => { const node = buttons(action).pop(); return [node.opts.disabled, node.opts.reason]; }; out.failed = tr("stakeout.progress_failed", "");
dev.progressFails = true; await mountMode(); out.none = [run, slots.lead.querySelector(".guide-name").textContent];
dev.progressFails = false; await advance(11000); syncRun(); out.recovered = run && run.tid; await deliverAll("select_target");
dev.progressFails = true; await mountMode("#" + stakeoutGuidePath(T(2))); await deliverAll("select_target"); dev.near = true; await advance(1100);
out.locked = [run && run.tid, state("confirm"), state("skip")];
dev.progressFails = false; await advance(11000); out.free = [state("confirm")[0], state("skip")[0]];
""",
    "select_lock": r"""
const following = () => kitNodes.filter(node => node.kind === "button" && node.opts.label === "›" && !node.opts.signal.aborted).pop();
const rows = () => [...slots.context.querySelector(".stakeout-next-list").children].map(row => [row.opts.disabled, row.opts.reason]);
await mountMode(); out.selecting = tr("stakeout.guide.selecting", ""); out.during = [fieldModeLocked(store.state.live), following().opts.disabled, following().opts.reason, rows()];
const before = run; tap(following()); await settle(); out.tap = run === before;
await deliverAll("select_target"); await settle(20); out.after = [fieldModeLocked(store.state.live), following().opts.disabled, rows()];
""",
    "route_after_end": r"""
await modeReady(); stakeoutShowTarget(stakeoutModeNow, T(2)); stakeoutShowTarget(stakeoutModeNow, T(3)); await settle(20);
out.writes = routeWrites.filter(item => item.ok).map(item => [item.path, stakeoutGuidePath(item.current)]); await deliverAll("select_target");
""",
    "map_truth": r"""
const svg = () => slots.map.querySelector(".stakeout-map"), mark = svg => svg.querySelector('.stakeout-target[data-tid="' + T(2) + '"]');
const look = () => [mark(svg()).dataset.status, mark(svg()).dataset.shape, mark(svg()).getAttribute("aria-label")];
await modeReady(); out.before = [look()[0], svg().stale]; stateOf(T(2))[1] = "confirmed"; await ctx.refreshOverview(); await advance(1100);
out.status = look(); out.expected = ["confirmed", "disc", "T2: " + stakeoutStatusMark("confirmed").text];
ctx.accept({...runPacket(), stale: true}, clock); await settle(); out.stalePacket = svg().stale; await advance(1100); out.back = svg().stale;
ctx.accept({schema: 99}, clock); await settle(); out.rejected = svg().stale; await advance(1100);
dev.hold.add("/api/stakeout/live"); await advance(4500); out.silent = svg().stale;
""",
    "corrections_missing": r"""
LIVE_TAB_PACKET.gate = {accepted: false, reasons: ["corrections_missing"]}; await modeReady();
out.r = [slots.lead.querySelector(".guide-reason").textContent, tr("stakeout.guide.reason.corrections_missing", "")];
out.conditions = kitNodes.filter(node => node.kind === "metric" && node.opts.variant === tr("stakeout.quality_correction", "")).pop().opts.value === out.r[1];
""",
    "corrections_conditions": r"""
const text = tr("stakeout.guide.reason.corrections_missing", "");
LIVE_TAB_PACKET.guidance.reasons = ["session_error"]; LIVE_TAB_PACKET.gate = {accepted: false, reasons: ["corrections_missing"]}; await modeReady();
const correction = kitNodes.filter(node => node.kind === "metric" && node.opts.variant === tr("stakeout.quality_correction", "")).pop();
out.both = [slots.lead.querySelector(".guide-reason").textContent === tr("stakeout.guide.reason.session_error", ""), correction.opts.value === text];
""",
    "map_controls": r"""
const svg = () => slots.map.querySelector(".stakeout-map"), points = name => svg().querySelector(name).getAttribute("points");
const follow = () => kitNodes.filter(node => node.kind === "button" && node.dataset.tool === "follow" && !node.opts.signal.aborted).pop();
await modeReady(); const state = projectMapState.get("stakeout:" + ctx.project.id), look = () => [follow().getAttribute("aria-pressed"), state.follow];
out.start = look(); state.panX = 40; svg().gesture("pan"); out.panned = look(); tap(follow()); out.followed = [...look(), state.panX];
state.zoom = 2; svg().gesture("zoom"); out.scale = [svg().scaleText.textContent, stakeoutScaleText(50, 2)]; out.dot = svg().querySelector(".map-position").style.transform || null;
await advance(2200); out.lines = [points(".stakeout-aim") !== "", points(".stakeout-track").split(" ").length];
dev.hold.add("/api/stakeout/live"); await advance(4000); out.heldAim = points(".stakeout-aim");
""",
}

# #113 B1.3: the result card of the own answer (marker on the map, Undo with its identity, Repeat, Continue to …) and the
# "…" sheet (Found on site, Mark found without a position); probes P31 (marker part), P31b of the prototype.
RESULT_WORLD = r"""
const card = () => kitNodes.filter(node => node.kind === "card" && node.classList.contains("guide-result")).pop();
const shownCard = () => !!card() && !card().hasAttribute("hidden"), markers = () => slots.map.querySelectorAll(".stakeout-actual").length;
const record = async () => { tap(buttons("confirm")[0]); await settle(); await deliverAll("confirm"); await settle(20); };
const realSheet = ui.sheet; ui.sheet = model => { const node = realSheet(model); node.result = new Promise(resolve => { node.answer = resolve; }); return node; };
const more = () => kitNodes.filter(node => node.kind === "button" && node.opts.label === "…" && !node.opts.signal.aborted).pop();
const rowOf = key => kitNodes.filter(node => node.kind === "listRow" && node.opts.title === tr(key, "")).pop();
const manual = () => posts("confirm").filter(entry => entry.body.mode === "manual").length;
"""
RESULT_SCENARIOS = {
    "result_own": r"""
await modeReady(); out.before = [shownCard(), markers()]; await record(); const content = card().opts.content || [];
out.own = [shownCard(), markers(), content.some(node => String(node.textContent).startsWith(tr("stakeout.guide.inside", ""))),
  buttons("repeat").length, buttons("next").length, buttons("undo").length];
await showTid(T(2)); await deliverAll("select_target"); await advance(1100); out.next = [shownCard(), markers()];
tap(buttons("confirm")[0]); await settle(); await lose(pending("confirm")[0]); await settle(20); out.lost = [shownCard(), markers()];
await showTid(T(3)); await deliverAll("select_target"); await advance(1100); tap(buttons("confirm")[0]); await settle();
const entry = pending("confirm")[0]; await showTid(T(1)); await deliverAll("select_target"); if (entry) await deliver(entry); await settle(20);
out.late = [shownCard(), markers(), run.tid];
""",
    "continue_next": r"""
stateOf(T(2))[1] = "skipped"; await modeReady(); await record(); const row = ctx.sequence.find(item => item.tid === T(3)), fix = store.state.live.current_fix;
out.label = buttons("next")[0].opts.label; out.expected = tr("stakeout.guide.continue", "", {name: row.name, distance: stakeoutDistanceText(stakeoutDistance(fix.lat_e8, fix.lon_e8, row.lat_e8, row.lon_e8))});
tap(buttons("next")[0]); await settle(20); syncRun(); out.after = [run.tid, shownCard()]; await deliverAll("select_target");
""",
    "continue_lock": r"""
await modeReady(); await record(); await advance(1100); const free = buttons("next")[0].opts; out.free = [free.disabled, free.reason];
tap(buttons("repeat")[0]); await settle(); const busy = buttons("next")[0].opts; out.during = [busy.disabled, busy.reason === tr("stakeout.saving", "")];
const before = run; tap(buttons("next")[0]); await settle(20); out.tap = [run === before, pending("select_target").length]; await deliverAll("reopen");
""",
    "repeat_target": r"""
await modeReady(); await record(); await advance(1100); out.points = dev.points.length; tap(buttons("repeat")[0]); await settle(); out.sent = pending("reopen").map(entry => entry.body.tid);
await deliverAll("reopen"); await settle(20); out.after = [shownCard(), markers(), run.tid, dev.points.length, emitted("/api/tracking"), stateOf(T(1))[1]];
""",
    "undo_locked": r"""
await modeReady(); await record(); dev.points.push({kind: "asset", feature_id: "pt9", inventory_epoch: 1, index: 1, record_order: 2, tid: T(3)});
out.free = [buttons("undo")[0].opts.disabled, buttons("undo")[0].opts.reason]; tap(buttons("undo")[0]); await settle(30);
const undo = buttons("undo")[0]; out.locked = [undo.opts.disabled, undo.opts.reason === tr("stakeout.guide.undo_not_last", ""), emitted("/api/tracking"), shownCard()];
""",
    "more_changed": r"""
await modeReady(); tap(more()); await settle(); tap(rowOf("stakeout.guide.unmeasured")); await settle(); confirms.pop().answer(true); await settle(20);
out.control = manual(); await deliverAll("confirm"); await settle(20); await showTid(T(2)); await deliverAll("select_target"); await advance(1100);
tap(more()); await settle(); tap(rowOf("stakeout.guide.unmeasured")); await settle(); const ask = confirms.pop();
await showTid(T(3)); await deliverAll("select_target"); ask.answer(true); await settle(20); out.afterTarget = manual() - out.control;
tap(more()); await settle(); tap(rowOf("stakeout.guide.unmeasured")); await settle(); const again = confirms.pop();
stateOf(T(3))[2] += 1; await ctx.refreshOverview(); await settle(20); again.answer(true); await settle(20); out.afterGen = manual() - out.control;
""",
    "found_fresh": r"""
await modeReady(); tap(more()); await settle(); out.fresh = [rowOf("stakeout.action.found").opts.disabled, rowOf("stakeout.action.found").opts.reason];
tap(rowOf("stakeout.action.found")); await settle(); const sheet = sheets[sheets.length - 1]; dev.hold.add("/api/stakeout/live"); await advance(4000);
sheet.answer({note: "n"}); await settle(20); out.sent = manual(); sheets.forEach(node => node.close && node.close());
tap(more()); await settle(); const stale = rowOf("stakeout.action.found"); out.stale = [stale.opts.disabled, stale.opts.reason === tr("stakeout.state_stale", "")];
""",
    "undo_marker": r"""
await modeReady(); await record(); out.before = [markers(), shownCard()]; tap(buttons("undo")[0]); await settle(30);
await deliverAll("/api/tracking"); await advance(1100); out.after = [markers(), shownCard(), dev.points.length, stateOf(T(1))[1]];
""",
    "held_guidance": r"""
const deltas = () => slots.lead.querySelector(".guide-deltas").textContent, arrow = () => slots.lead.querySelector(".guide-arrow").hasAttribute("hidden");
await modeReady(); out.fresh = [deltas().includes("—"), arrow()]; ctx.accept({...runPacket(), stale: true}, clock); await settle();
out.stale = [deltas(), arrow()]; await advance(1100); await record(); await advance(1100); const label = () => buttons("next")[0].opts.label;
out.free = label(); dev.hold.add("/api/stakeout/live"); await advance(4000); const row = ctx.sequence.find(item => item.tid === T(2));
out.held = [label(), tr("stakeout.guide.continue", "", {name: row.name, distance: stakeoutDistanceText(null)})];
""",
    "latch_controls": r"""
const state = node => [node.opts.disabled, node.opts.reason]; out.latch = tr("stakeout.calm.stakeout_write_uncertain", "");
await modeReady(); await record(); await advance(1100); ctx.calm("stakeout_write_uncertain", "overview"); await advance(1100);
out.result = [state(buttons("repeat")[0]), state(buttons("undo")[0])];
await showTid(T(2)); await deliverAll("select_target"); await advance(1100);
out.open = [state(buttons("confirm")[0]), state(buttons("skip")[0]), state(more())];
""",
    "latch_orders": r"""
const state = node => [node.opts.disabled, node.opts.reason], look = () => [state(buttons("confirm")[0]), state(buttons("skip")[0]), state(more())];
const press = async () => { const before = requests.length; tap(buttons("confirm")[0]); tap(buttons("skip")[0]); await stakeoutRunCommand(ctx, run, "skip"); await settle(); return requests.length - before; };
out.latch = tr("stakeout.calm.stakeout_write_uncertain", ""); await modeReady(); out.free = state(buttons("confirm")[0])[0];
ctx.calm("stakeout_write_uncertain", "overview"); ctx.calmAnswer("stakeout_busy", clock); await settle(); out.latchFirst = [look(), await press()];
ctx.calm(null, "overview"); ctx.calm(null, "live"); await settle();
ctx.calmAnswer("stakeout_busy", clock); ctx.calm("stakeout_write_uncertain", "overview"); await settle(); out.busyFirst = [look(), await press()];
""",
}
MODE_SCENARIOS.update({name: RESULT_WORLD + body for name, body in RESULT_SCENARIOS.items()})

# #113 B1.4: the context column (next open targets, tolerance, conditions); probe P42 of the prototype. Six targets, T3 skipped.
CONTEXT_WORLD = r"""
for (const n of [4, 5, 6]) { dev.docs["so-0000000a"].targets.push(target("so-0000000a", n, "T" + n, n * 100000)); dev.states.push([T(n), "open", 0, null, null]); }
dev.sets[0].targets = 6; stateOf(T(3))[1] = "skipped";
const rows = () => { const list = slots.context.querySelector(".stakeout-next-list"); return list ? list.children : []; };
const titles = () => rows().map(row => row.opts.title), locks = () => rows().map(row => [row.opts.disabled, row.opts.reason]);
"""
# The packet as the firmware sends it from rc32 on (with #122's accuracy_age_ms).
CONDITIONS = r"""
await modeReady(); const metric = label => kitNodes.filter(node => node.kind === "metric" && node.opts.variant === tr(label, "")).pop();
const all = () => ["stakeout.quality_fix", "stakeout.quality_sigma", "stakeout.quality_correction"].map(key => { const o = metric(key).opts; return [o.value, o.state, Boolean(o.held)]; });
out.inside = kitNodes.some(node => node.kind === "disclosure" && [...slots.context.children].includes(node) && [node.opts.content].flat().includes(metric("stakeout.quality_sigma")));
out.fresh = all(); dev.hold.add("/api/stakeout/live"); await advance(4000); out.held = all();
"""
CONTEXT_SCENARIOS = {
    "context_next": r"""
await modeReady(); out.first = titles(); tap(rows()[0]); await settle(20); syncRun(); out.tapped = run.tid; await deliverAll("select_target");
await advance(1100); out.second = titles(); const g = ctx.frame().packet.guidance;
out.tolerance = slots.context.textContent.includes(tr("stakeout.guide.capture_tolerance", "", {tolerance: stakeoutNumberText(g.tolerance_m, 2)}));
""",
    "context_lock": r"""
await modeReady(); out.free = locks(); tap(buttons("skip")[0]); await settle(); out.saving = tr("stakeout.saving", ""); out.during = locks();
const before = run; tap(rows()[0]); await settle(); out.tap = run === before;
stateOf(T(4))[1] = "skipped"; await ctx.refreshOverview(); await advance(1100); out.changed = [titles(), locks()];
await deliverAll("skip"); await settle(20); await deliverAll("select_target"); await advance(1100); out.after = locks();
""",
    "conditions": CONDITIONS,
    # The world before #122: a packet without accuracy_age_ms.
    "conditions_no_age": "delete LIVE_TAB_PACKET.position.accuracy_age_ms;\n" + CONDITIONS,
}
MODE_SCENARIOS.update({name: CONTEXT_WORLD + body for name, body in CONTEXT_SCENARIOS.items()})

ENC = "so-0000000a%2F1%2F"


def check_mount_target(case, out):
    case.assertEqual(out["root"], "so-0000000a/1/1", "the next open target")
    case.assertEqual(out["write"], [["measure/stakeout/" + ENC + "1", True]])
    case.assertEqual(out["routed"], "so-0000000a/1/2", "the target of the route")
    case.assertEqual(out["session"], "so-0000000a/1/3", "the open session target of the device")
    case.assertEqual(out["foreign"], ["so-0000000a/1/1", True], "a foreign target: a note and the next open target")
    case.assertEqual(out["none"], [None, True])


def check_mount_ends(case, out):
    case.assertEqual(out["tracking"], [None, 0, False], "ended during the tracking read: nothing read, nothing shown")
    case.assertEqual(out["overview"], [None, 0, 0, False], "ended during the overview read: no view, no selection")


def check_number_block(case, out):
    case.assertEqual(out["first"], ["1/3", True, True])
    case.assertEqual(out["second"], ["2/3", False])


def check_distance_held(case, out):
    fresh, fresh_state, kept, held_state, other = out["r"]
    case.assertTrue(fresh)
    case.assertNotIn(fresh_state, ("ok", "good"), "the distance is never shown green")
    case.assertEqual((kept, held_state), (True, "stale"), "an outdated distance stays as a held value")
    case.assertIsNone(other, "the hold belongs to its target")


def check_deltas_status(case, out):
    case.assertEqual(out["r"], [1, 1, 1, 1, True])


def check_record_reason(case, out):
    case.assertEqual(out["before"], [True, True, None])
    case.assertEqual(out["ready"], [False, None, True])
    case.assertEqual(out["after"], [True, True, None])
    case.assertTrue(out["bars"], "the bar goes through the frame's actions slot")


def check_accuracy(case, out):
    case.assertFalse(out["without"], "no provenance without the packet's accuracy_age_ms (R-21)")
    case.assertEqual(out["with"], 700)


def check_switch_lock(case, out):
    case.assertEqual(out["locked"], out["saving"], "the switch names the provider's reason, not Working")
    case.assertEqual(out["during"][:1], [out["saving"]], "refreshed when the write began")
    case.assertGreaterEqual(len(out["after"]), 2)
    case.assertIsNone(out["after"][-1], "refreshed when it ended: free again")


def check_pagehide_token(case, out):
    case.assertEqual(out["r"], [0, 0, "open"])


def check_pagehide_answer(case, out):
    case.assertEqual((out["sent"], out["saved"]), (1, 0))


def check_restore(case, out):
    case.assertTrue(out["ended"])
    case.assertEqual(out["fresh"], [True, True, True])


def check_late_skip(case, out):
    case.assertEqual(out["tid"], "so-0000000a/1/2", "the late skip answer keeps the current target")


def check_map_target(case, out):
    case.assertEqual([out["first"], out["second"]], ["so-0000000a/1/1", "so-0000000a/1/2"])


def check_foreign_note(case, out):
    case.assertTrue(out["shown"])
    case.assertTrue(out["gone"], "the note goes with the next target")


def check_reselect_foreign(case, out):
    case.assertEqual((out["count"], out["tid"]), (1, "so-0000000a/1/1"))
    case.assertEqual(out["after"], [True, True])


def check_reselect_restart(case, out):
    case.assertEqual(out["count"], 1)
    case.assertEqual(out["extra"], 0, "the old control selects nothing for the next run")


def check_restore_route(case, out):
    case.assertEqual(out["tid"], "so-0000000a/1/2", "restored on the target shown last")


def check_ordinary_pageshow(case, out):
    case.assertTrue(out["fresh"])


def check_reselect_late(case, out):
    case.assertEqual((out["lost"], out["refused"]), (1, 1), "a Select again answer after its mode ended paints nothing")


def check_overview_retry(case, out):
    case.assertEqual(out["first"], [True, True, True], "a calm overview refusal: its text and a retry, no eternal skeleton")
    case.assertEqual(out["mounted"], [True, 1], "the retry mounts the mode")
    case.assertEqual(out["ended"], [True, 0], "the retry belongs to its mode: nothing read after the mode ended")


def check_select_retry(case, out):
    case.assertEqual((out["count"], out["sent"], out["selected"]), (1, 1, True), "a calm selection refusal offers Select again")


def check_repeat_finished(case, out):
    finished = ["repeat", "next"]
    case.assertEqual(out["last"], ["so-0000000a/1/1", finished, False, True], "the last target after a skip offers Repeat")
    case.assertEqual(out["revisit"], [finished, False], "a confirmed target visited again offers Repeat")
    case.assertEqual(out["sent"], ["so-0000000a/1/3"])
    case.assertEqual(out["after"], [["skip", "confirm"], "open"], "reopened: Skip | Record again")


def check_progress_unavailable(case, out):
    case.assertEqual(out["none"], [None, out["failed"]], "unreadable progress is not 'No open target'")
    case.assertEqual(out["recovered"], "so-0000000a/1/1", "the mode chooses its target once the progress reads again")
    locked = [True, out["failed"]]
    case.assertEqual(out["locked"], ["so-0000000a/1/2", locked, locked], "the actions wait with that reason")
    case.assertEqual(out["free"], [False, False])


def check_select_lock(case, out):
    busy = [True, out["selecting"]]
    case.assertEqual(out["during"], [out["selecting"], True, out["selecting"], [busy, busy]], "mode switch and target changes locked while selecting")
    case.assertTrue(out["tap"], "a tap on a locked target control changes nothing")
    case.assertEqual(out["after"], [None, False, [[False, None], [False, None]]])


def check_route_after_end(case, out):
    case.assertTrue(out["writes"])
    for path, expected in out["writes"]:
        case.assertEqual(path, expected, "a route write names the target of the run alive at the write")


def check_map_truth(case, out):
    case.assertEqual(out["before"], ["open", False])
    case.assertEqual(out["status"], out["expected"], "a mark follows its status: shape and accessible label")
    case.assertEqual([out["stalePacket"], out["back"], out["rejected"], out["silent"]], [True, False, True, True],
                     "the rover shows a stale packet, a rejection and silence")


def check_corrections_missing(case, out):
    case.assertTrue(out["r"][1])
    case.assertEqual(out["r"][0], out["r"][1], "the missing corrections are explained in the status reason")
    case.assertTrue(out["conditions"], "the conditions name the missing corrections")


def check_corrections_conditions(case, out):
    case.assertEqual(out["both"], [True, True], "a session reason leads, the conditions still name the missing corrections")


def check_map_controls(case, out):
    case.assertEqual(out["start"], ["true", True])
    case.assertEqual(out["panned"], ["false", False], "panning stops following")
    case.assertEqual(out["followed"], ["true", True, 0], "the control follows again (pan reset)")
    case.assertEqual(out["scale"][0], out["scale"][1], "the scale label follows the zoom")
    case.assertEqual(out["dot"], "scale(0.5)", "the rover dot keeps its size on zoom, like the target marks")
    case.assertTrue(out["lines"][0], "the aim line is drawn")
    case.assertGreaterEqual(out["lines"][1], 2, "the walked track is drawn")
    case.assertEqual(out["heldAim"], "", "no aim line from a held position")


def check_result_own(case, out):
    case.assertEqual(out["before"], [False, 0])
    case.assertEqual(out["own"], [True, 1, True, 1, 1, 1], "card, marker, tolerance line, Repeat / Continue / Undo")
    case.assertEqual(out["next"], [False, 0], "the next target shows no old card or marker")
    case.assertEqual(out["lost"], [False, 0], "a lost answer makes no card")
    case.assertEqual(out["late"], [False, 0, "so-0000000a/1/1"], "an answer of an ended run makes no card")


def check_continue_next(case, out):
    case.assertEqual(out["label"], out["expected"], "names the next OPEN target and its distance")
    case.assertNotIn("—", out["label"])
    case.assertEqual(out["after"], ["so-0000000a/1/3", False])


def check_continue_lock(case, out):
    case.assertEqual(out["free"], [False, None])
    case.assertEqual(out["during"], [True, True], "Continue is disabled with the reason Saving… while Repeat runs")
    case.assertEqual(out["tap"], [True, 0], "a tap on the locked Continue changes nothing")


def check_repeat_target(case, out):
    case.assertEqual(out["sent"], ["so-0000000a/1/1"], "Repeat reopens the target")
    case.assertEqual(out["after"], [False, 0, "so-0000000a/1/1", out["points"], 0, "open"], "the point stays, nothing undone")


def check_undo_locked(case, out):
    case.assertEqual(out["free"], [False, None])
    case.assertEqual(out["locked"], [True, True, 0, True], "locked with its reason, nothing sent")


def check_more_changed(case, out):
    case.assertEqual(out["control"], 1, "the sheet's command is sent while the target is unchanged")
    case.assertEqual(out["afterTarget"], 0, "nothing after the target changed")
    case.assertEqual(out["afterGen"], 0, "nothing after the target's generation changed")


def check_found_fresh(case, out):
    case.assertEqual(out["fresh"], [False, None])
    case.assertEqual(out["sent"], 0, "the position went stale while the sheet was open: nothing sent")
    case.assertEqual(out["stale"], [True, True])


def check_undo_marker(case, out):
    case.assertEqual(out["before"], [1, True])
    case.assertEqual(out["after"], [0, False, 0, "open"], "the marker goes with the result")


def check_held_guidance(case, out):
    case.assertEqual(out["fresh"], [False, False])
    case.assertEqual(out["stale"], ["ΔN — m · ΔE — m", True], "a stale packet's offsets and bearing are not shown as current")
    case.assertNotIn("—", out["free"])
    case.assertEqual(out["held"][0], out["held"][1], "Continue names no distance from a held position")


def check_latch_controls(case, out):
    locked = [True, out["latch"]]
    case.assertEqual(out["result"], [locked, locked], "Repeat and Undo disabled with the latch's reason")
    case.assertEqual(out["open"], [locked, locked, locked], "Record, Skip and … disabled with the latch's reason")


def check_latch_orders(case, out):
    locked = [True, out["latch"]]
    case.assertFalse(out["free"], "control: Record is free without a calm code")
    for key in ("latchFirst", "busyFirst"):
        case.assertEqual(out[key], [[locked, locked, locked], 0], key + ": the latch wins over a live busy; nothing sent")


def check_context_next(case, out):
    case.assertEqual(out["first"], ["T2", "T4", "T5"], "at most three, without the current one, only open ones")
    case.assertEqual(out["tapped"], "so-0000000a/1/2", "a tap shows that target")
    case.assertEqual(out["second"], ["T4", "T5", "T6"])
    case.assertTrue(out["tolerance"])


def check_context_lock(case, out):
    free, locked = [False, None], [True, out["saving"]]
    case.assertEqual(out["free"], [free] * 3)
    case.assertEqual(out["during"], [locked] * 3, "disabled with the reason Saving… while the skip runs")
    case.assertTrue(out["tap"], "a tap on a locked row changes nothing")
    case.assertEqual(out["changed"], [["T2", "T5", "T6"], [locked] * 3], "new rows of a list change keep the lock")
    case.assertTrue(out["after"], "the next target T2 lists T5 and T6 (T1, T3, T4 are skipped)")
    case.assertEqual(out["after"], [free] * len(out["after"]), "free again without a reason")


def held_conditions(case, out):
    """The checks both packet worlds share; returns the fresh accuracy text."""
    (fix, fix_state, _), (sigma, sigma_state, _), (corr, corr_state, _) = out["fresh"]
    case.assertTrue(out["inside"], "the conditions are a disclosure of the context column")
    case.assertTrue(fix and sigma and corr)
    case.assertNotIn("stale", (fix_state, sigma_state, corr_state))
    case.assertEqual(out["held"][0], [fix, "stale", True], "the fix is held as an outdated value")
    case.assertEqual(out["held"][2], [corr, "stale", True], "the correction age is held as an outdated value")
    return sigma


def check_conditions(case, out):
    sigma = held_conditions(case, out)
    case.assertEqual(out["held"][1], [sigma, "stale", True], "accuracy with a known age is held as an outdated value (#111 F3, #122)")


def check_conditions_no_age(case, out):
    held_conditions(case, out)
    case.assertEqual(out["held"][1], [None, "na", False], "accuracy without provenance is neutral and never held (R-21)")


MODE_CHECKS = {name: globals()["check_" + name] for name in MODE_SCENARIOS}


def mode_red(scenarios, checks):
    red = []
    for name, body in scenarios.items():
        out = run_mode(body)
        try:
            checks[name](unittest.TestCase(), out)
        except AssertionError:
            red.append(name)
    return red


class ModeView(unittest.TestCase):
    """The stakeout mode: mount, instance and restore, route, number block, status line, bar, map, notes, Select again."""

    def check(self, name):
        MODE_CHECKS[name](self, run_mode(MODE_SCENARIOS[name]))

    def test_stakeout_mode_mounts_the_active_project_target(self):
        self.check("mount_target")

    def test_mode_mount_ends_quietly_when_the_mode_ends_during_each_read(self):
        self.check("mount_ends")

    def test_number_block_counts_position_in_the_sequence(self):
        self.check("number_block")

    def test_distance_is_held_per_target_and_never_green_when_held(self):
        self.check("distance_held")

    def test_deltas_once_and_one_status_line_with_one_reason(self):
        self.check("deltas_status")

    def test_record_carries_its_reason_and_the_ready_subtitle(self):
        self.check("record_reason")

    def test_accuracy_without_provenance_stays_neutral(self):
        self.check("accuracy")

    def test_mode_switch_is_locked_while_a_stakeout_write_runs(self):
        self.check("switch_lock")

    def test_mode_writes_end_with_pagehide_during_the_token(self):
        self.check("pagehide_token")

    def test_mode_answer_after_pagehide_changes_nothing(self):
        self.check("pagehide_answer")

    def test_restore_mounts_a_fresh_mode(self):
        self.check("restore")

    def test_late_skip_keeps_the_current_target(self):
        self.check("late_skip")

    def test_same_set_target_rebuilds_the_map(self):
        self.check("map_target")

    def test_foreign_route_target_note_stays(self):
        self.check("foreign_note")

    def test_reselect_after_another_client_selected(self):
        self.check("reselect_foreign")

    def test_reselect_after_a_restart_is_bound_to_the_current_run(self):
        self.check("reselect_restart")

    def test_restore_takes_the_current_route(self):
        self.check("restore_route")

    def test_ordinary_pageshow_keeps_the_mode_restore(self):
        self.check("ordinary_pageshow")

    def test_a_reselect_answer_after_the_mode_ended_paints_nothing(self):
        self.check("reselect_late")

    def test_a_calm_overview_refusal_offers_an_owner_bound_retry(self):
        self.check("overview_retry")

    def test_a_calm_selection_refusal_offers_select_again(self):
        self.check("select_retry")

    def test_a_finished_target_can_be_repeated_without_a_result_card(self):
        self.check("repeat_finished")

    def test_unreadable_progress_is_not_no_open_target(self):
        self.check("progress_unavailable")

    def test_mode_and_target_switching_are_locked_while_selecting(self):
        self.check("select_lock")

    def test_route_follows_the_current_run(self):
        self.check("route_after_end")

    def test_the_map_follows_status_and_freshness_on_every_update(self):
        self.check("map_truth")

    def test_missing_corrections_are_explained(self):
        self.check("corrections_missing")

    def test_missing_corrections_stay_in_the_conditions_behind_a_session_reason(self):
        self.check("corrections_conditions")

    def test_map_follow_control_scale_and_paths(self):
        self.check("map_controls")

    def test_result_card_only_from_the_own_answer(self):
        self.check("result_own")

    def test_continue_names_the_next_open_target_and_its_distance(self):
        self.check("continue_next")

    def test_continue_is_locked_while_a_command_runs(self):
        self.check("continue_lock")

    def test_repeat_reopens_and_keeps_the_point(self):
        self.check("repeat_target")

    def test_undo_button_is_locked_with_reason_when_not_the_last_point(self):
        self.check("undo_locked")

    def test_more_sheet_sends_nothing_after_the_target_changed(self):
        self.check("more_changed")

    def test_found_needs_a_fresh_position(self):
        self.check("found_fresh")

    def test_undo_removes_the_result_marker(self):
        self.check("undo_marker")

    def test_bearing_offsets_and_continue_distance_are_never_held_values(self):
        self.check("held_guidance")

    def test_the_write_latch_locks_every_action_with_its_reason(self):
        self.check("latch_controls")

    def test_the_write_latch_wins_over_a_live_busy_in_both_orders(self):
        self.check("latch_orders")

    def test_context_lists_the_next_open_targets(self):
        self.check("context_next")

    def test_context_rows_are_disabled_with_a_reason_while_saving(self):
        self.check("context_lock")

    def test_conditions_use_the_held_metrics_model(self):
        self.check("conditions")

    def test_conditions_without_an_accuracy_age_keep_the_accuracy_neutral(self):
        self.check("conditions_no_age")


MODE_MUTANTS = {
    "pagehide": ([('owner.addEventListener("abort",end,{once:true,signal});addEventListener("pagehide",end,{once:true,signal});',
                  'owner.addEventListener("abort",end,{once:true,signal});')], ["pagehide_token", "pagehide_answer", "restore", "ordinary_pageshow"]),
    "skiprun": ([("own===run&&!own.signal.aborted&&!signal.aborted", "run&&!run.signal.aborted&&!signal.aborted")], ["late_skip"]),
    "mapkey": ([("if(doc&&key!==mapKey){", "if(doc&&doc!==set){")], ["map_target"]),
    "note": ([("stakeoutShowTarget(mode,tid,note);", "stakeoutShowTarget(mode,tid);")], ["mount_target", "foreign_note"]),
    "reselect": ([("if(lost&&lostFor!==run){", "if(false&&lost&&lostFor!==run){")], ["reselect_foreign", "reselect_restart", "reselect_late"]),
    "reselectrun": ([("signal:owner.signal,onActivate:()=>{if(asking||owner!==run||owner.busy)return;asking=true;stakeoutRunSelect(ctx,owner,true).then(next=>{asking=false;view.selected(owner,next);});}",
                      "signal,onActivate:()=>{if(asking||run.busy)return;asking=true;stakeoutRunSelect(ctx,run,true).then(next=>{asking=false;view.selected(run,next);});}")], ["reselect_restart"]),
    "busyreason": ([("busy&&busy()||(", "busy&&busy()||"), (":null);return reason&&measureText(", ":null;return reason&&measureText(")], ["switch_lock", "select_lock"]),
    "routeafterend": ([("{beforeWrite:()=>!run.signal.aborted}", "{}")], ["route_after_end"]),
    "restoreroute": ([("()=>mountStakeoutMode({...slots,route:currentRoute()})", "()=>mountStakeoutMode(slots)")], ["restore_route"]),
    "marker": ([("if(actual){actual.remove();actual=null;}", "")], ["repeat_target", "undo_marker"]),
    "contextlock": ([("if(nextLock!==locked){nextLock=locked;for(const row of nextList.children)row.update({disabled:!!locked,reason:locked});}", "")], ["select_lock", "context_lock"]),
    "continuelock": ([("disabled:!id||!!run.busy,", "disabled:!id,")], ["continue_lock"]),
    "selectedowner": ([("selected(own,outcome){if(own!==run||own.signal.aborted)return;", "selected(own,outcome){if(own!==run)return;")], ["reselect_late"]),
    "overviewretry": ([("return stakeoutModeProblem(mode,failure,load);", "return stakeoutModeProblem(mode,failure);")], ["overview_retry"]),
    "calmretry": ([('else if(refusal||outcome==="calm"){', "else if(refusal){")], ["select_retry"]),
    "repeatfinished": ([('const finished=!!run.result||status==="confirmed"||status==="skipped";', "const finished=!!run.result;")], ["repeat_finished"]),
    "progresschoose": ([('ctx.subscribe((frame,now,reason)=>{if(reason==="progress")choose();});choose();', "choose();")], ["progress_unavailable"]),
    "progresslock": ([('stakeoutProgressFailed(ctx.overview)?tr("stakeout.progress_failed"):stakeoutLatched(ctx)', "stakeoutLatched(ctx)")], ["progress_unavailable"]),
    "restoreonce": ([('addEventListener("pageshow",restore,{signal:owner});', 'addEventListener("pageshow",restore,{once:true,signal:owner});')], ["ordinary_pageshow"]),
}


class ModeMutants(unittest.TestCase):
    def test_every_rule_of_the_mode_broken_once_is_caught(self):
        self.assertEqual(mode_red(MODE_SCENARIOS, MODE_CHECKS), [], "the unmutated tree is green")
        for name, (edits, expected) in MODE_MUTANTS.items():
            with self.subTest(mutant=name), mutated(edits):
                self.assertEqual(mode_red(MODE_SCENARIOS, MODE_CHECKS), expected)


if __name__ == "__main__":
    unittest.main()
