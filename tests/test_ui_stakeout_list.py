# SPDX-License-Identifier: AGPL-3.0-only
"""#67 order, metadata, export and stored-result contracts; #113 A1 the project tab; synthetic data only."""
import unittest

from stakeout_ui_fixtures import run_core, run_import_tab, run_tab


class StakeoutList(unittest.TestCase):
    def test_distance_sort_is_an_explicit_stable_snapshot(self):
        out = run_core('''
let pos={lat_e8:5100000000,lon_e8:1000000000};
const doc={set_id:"so-00000001",parts:[{part_id:"so-00000001/1",name:"Part"}],targets:[3,1,2].map(n=>({tid:"so-00000001/1/"+n,part_id:"so-00000001/1",name:"T"+n,lat_e8:5100000000+n*100,lon_e8:1000000000}))};
const ctx={project:{id:"project/slash"},sets:[doc],overview:{session:{orders:{}}},frame:()=>({usable:true,receivedAt:performance.now(),packet:{position:pos}})};
const stakeoutOrder=id=>(stakeoutOrders.get(id)||{ids:[]}).ids.slice();
stakeoutArrange(ctx);out.initial=stakeoutOrder(ctx.project.id);
stakeoutArrange(ctx,"distance");out.distance=stakeoutOrder(ctx.project.id);
for(let i=0;i<10;i++){pos={...pos,lat_e8:5100000000+1000+i};stakeoutArrange(ctx);}
out.frozen=stakeoutOrder(ctx.project.id);stakeoutArrange(ctx,"distance");out.resorted=stakeoutOrder(ctx.project.id);
ctx.overview.session.orders[doc.set_id]=[1];stakeoutArrange(ctx,"import");out.reversed=stakeoutOrder(ctx.project.id);
''')
        prefix = "so-00000001/1/"
        self.assertEqual(out["initial"], [prefix + str(i) for i in [3, 1, 2]])
        self.assertEqual(out["distance"], [prefix + str(i) for i in [1, 2, 3]])
        self.assertEqual(out["frozen"], out["distance"])
        self.assertEqual(out["resorted"], [prefix + str(i) for i in [3, 2, 1]])
        self.assertEqual(out["reversed"], [prefix + str(i) for i in [2, 1, 3]])

    def test_stale_sort_does_not_invent_order_or_position(self):
        out = run_core('''
const ctx={project:{id:"p"},sets:[],overview:{},frame:()=>null};
stakeoutArrange(ctx);stakeoutArrange(ctx,"distance");out.mode=stakeoutOrders.get("p").mode;
out.frame=stakeoutFrameText({reference_frame:null,reference_frame_epoch:null});
out.known=stakeoutFrameText({reference_frame:"ETRS89",reference_frame_epoch:"2010.0"});
''')
        self.assertEqual(out["mode"], "import")
        self.assertEqual(out["frame"], "! Reference frame unknown")
        self.assertEqual(out["known"], "ETRS89 · 2010.0")

    def test_stored_deviations_never_derive_from_rover_or_manual_null(self):
        out = run_core('''
const tid="so-00000001/1/1",row=[tid,"confirmed",2,"manual",null,null,null,null],o={progress:{},stakeout_progress:{states:[row]}};
out.manual=stakeoutProgressView(o).deviation(tid);row[4]="point";row.splice(5,3,0,0,0);out.zero=stakeoutProgressView(o).deviation(tid);
row[5]=NaN;out.bad=stakeoutProgressView(o).deviation(tid);row[5]=.03;row[1]="open";out.reopened=stakeoutProgressView(o).deviation(tid);
row[1]="confirmed";row.length=5;out.legacy=stakeoutProgressView(o).deviation(tid);
''')
        self.assertIsNone(out["manual"])
        self.assertEqual(out["zero"], {"dist_m": 0, "dn_m": 0, "de_m": 0})
        self.assertIsNone(out["bad"])
        self.assertIsNone(out["reopened"])
        self.assertIsNone(out["legacy"])

    def test_incomplete_reads_never_replace_the_complete_navigation_order(self):
        out = run_core("""
const controller=new AbortController(),ids=["so-00000001","so-00000002"],docs=ids.map((set_id,i)=>({set_id,parts:[{part_id:set_id+"/1",name:"Part"}],targets:[0,1].map(j=>({tid:set_id+"/1/"+(j+1),part_id:set_id+"/1",lat_e8:[[3000,100],[1000,5000]][i][j],lon_e8:0}))}));
const ctx={project:{id:"p"},signal:controller.signal,sets:docs,setsState:"ready",overview:{sets:ids.map(set_id=>({set_id,state:"ok"})),session:{orders:{}}},progress:{status:()=>"open",mode:()=>null,gen:()=>0},frame:()=>({usable:true,receivedAt:performance.now(),packet:{position:{lat_e8:0,lon_e8:0}}}),notify:()=>{}};
const stakeoutOrder=id=>(stakeoutOrders.get(id)||{ids:[]}).ids.slice();
stakeoutArrange(ctx,"distance");out.saved=stakeoutOrder("p");const tid=docs[0].targets[1].tid,view={nextReason:()=>stakeoutNextReason(ctx),nextTid:()=>ctx.signal.aborted||stakeoutNextReason(ctx)?null:stakeoutNextTarget(ctx.sequence,tid,id=>ctx.progress.status(id))};
let release;loadStakeoutSet=async(id,summary)=>summary.set_id===ids[0]?docs[0]:new Promise(resolve=>release=resolve);
const pending=loadStakeoutSets(ctx);await Promise.resolve();await Promise.resolve();out.pending=[ctx.setsState,view.nextTid(),view.nextReason()];release(docs[1]);await pending;out.loaded=[ctx.setsState,view.nextTid(),stakeoutOrder("p")];
loadStakeoutSet=async(id,summary)=>{if(summary.set_id===ids[1])throw Error("synthetic read fault");return docs[0];};await loadStakeoutSets(ctx);out.partial=[ctx.setsState,view.nextTid(),view.nextReason(),stakeoutOrder("p")];
loadStakeoutSet=async(id,summary)=>docs[ids.indexOf(summary.set_id)];await loadStakeoutSets(ctx);out.recovered=[view.nextTid(),stakeoutOrder("p")];
loadStakeoutSet=async()=>new Promise(resolve=>release=resolve);const aborted=loadStakeoutSets(ctx);controller.abort();release(docs[0]);out.aborted=await aborted;out.afterAbort=stakeoutOrder("p");
""", asynchronous=True)
        expected = ["so-00000001/1/2", "so-00000002/1/1", "so-00000001/1/1", "so-00000002/1/2"]
        self.assertEqual(out["saved"], expected)
        self.assertEqual(out["pending"][:2], ["loading", None])
        self.assertIn("Loading", out["pending"][2])
        self.assertEqual(out["loaded"], ["ready", expected[1], expected])
        self.assertEqual(out["partial"][:2], ["partial", None])
        self.assertIn("unavailable", out["partial"][2])
        self.assertEqual(out["partial"][3], expected)
        self.assertEqual(out["recovered"], [expected[1], expected])
        self.assertIsNone(out["aborted"])
        self.assertEqual(out["afterAbort"], expected)



TID = "so-0000000a/1/"
CONFIRMED = '["so-0000000a/1/1", "confirmed", 1, "verified", "pt1", 0.012, 0.01, 0.006]'


class ProjectTargetsTab(unittest.TestCase):
    """#113 A1 (S14): the target list is the project's third tab, owned by the page signal and ended with pagehide."""

    def test_lead_needs_the_active_project_and_a_next_open_target(self):
        out = run_tab(r"""
await mount();
out.active = [label(lead()), lead().disabled, lead().opts.reason, q(".targets-next").textContent,
  tr("stakeout.list.next", "", {name: "T1", distance: stakeoutDistanceText(stakeoutDistance(0, 0, 100000, 0))}), dict.en["stakeout.list.lead"]];
tap(lead()); out.navigated = shell.navigations.slice();
await fresh({tracking: {active_project_id: "p2", projects: []}});
out.inactive = [lead().disabled, lead().opts.reason === dict.en["stakeout.list.lead_inactive"], rows().map(node => node.getAttribute("href"))];
tap(lead()); out.inactiveNavigations = shell.navigations.length;
dev.states = [%s, ["so-0000000a/1/2", "skipped", 1, null, null], ["so-0000000a/1/3", "confirmed", 1, "manual", null, null, null, null]];
await fresh(); out.done = [lead().disabled, lead().opts.reason === dict.en["stakeout.all_done"], q(".targets-next").textContent];
dev.states = []; dev.progressFails = true;
await fresh(); out.failed = [lead().disabled, lead().opts.reason === dict.en["stakeout.progress_failed"]];
""" % CONFIRMED)
        self.assertEqual(out["active"][:3], [out["active"][5], False, None])
        self.assertEqual(out["active"][3], out["active"][4])
        self.assertIn("T1", out["active"][3])
        self.assertEqual(out["navigated"], ["measure/stakeout/so-0000000a%2F1%2F1"])
        self.assertEqual(out["inactive"], [True, True, [None, None, None]])
        self.assertEqual(out["inactiveNavigations"], 1)
        self.assertEqual(out["done"], [True, True, ""])
        self.assertEqual(out["failed"], [True, True])

    def test_rows_carry_status_word_and_value(self):
        out = run_tab(r"""
dev.docs["so-0000000a"].targets[0].props = {description: "D", code: "C", type: "Y"};
dev.docs["so-0000000a"].targets.push(target("so-0000000a", 4, "T4", 400000)); dev.sets[0].targets = 4;
dev.states = [%s, ["so-0000000a/1/2", "confirmed", 1, "manual", null, null, null, null], ["so-0000000a/1/3", "skipped", 1, null, null]];
await mount();
out.rows = rows().map(node => [rowText(node), node.opts.status.kind, node.dataset.status, node.getAttribute("href")]);
out.words = ["confirmed", "skipped", "open"].map(status => dict.en["stakeout.status." + status]);
out.manual = dict.en["stakeout.list.manual"]; out.far = [3, 4].map(n => stakeoutDistanceText(stakeoutDistance(0, 0, n * 100000, 0)));
""" % CONFIRMED)
        confirmed, skipped, open_word = out["words"]
        far3, far4 = out["far"]
        link = "/#measure/stakeout/so-0000000a%2F1%2F"
        self.assertEqual(out["rows"], [
            ["T1 | C · Y · D | %s | Δ 0.01 m" % confirmed, "ok", "confirmed", link + "1"],
            ["T2 | Part A | %s | %s" % (confirmed, out["manual"]), "ok", "confirmed", link + "2"],
            ["T3 | Part A | %s | %s" % (skipped, far3), "off", "skipped", link + "3"],
            ["T4 | Part A | %s | %s" % (open_word, far4), "na", "open", link + "4"]])

    def test_row_status_has_a_word_without_a_dictionary(self):
        # The kit refuses a status without text (list-status); the status keys keep an explicit "" fallback, so without a
        # dictionary the row names the plain status.
        out = run_tab(r"""
globalThis.RtkI18n = undefined; await mount(); out.words = rows().map(node => node.opts.status.text);
""")
        self.assertEqual(out["words"], ["open", "open", "open"])

    def test_frame_banner_once_for_sets_without_frame(self):
        out = run_tab(r"""
addSet("so-0000000b", null, ["U1"]); addSet("so-0000000c", null, ["V1", "V2"]);
await mount(); await advance(4500);
const banners = () => kitOf("callout").filter(node => node.opts.variant === "warn").map(node => node.opts.text);
out.banners = banners(); out.expected = tr("stakeout.list.frame_banner", "", {count: 2}); out.rows = rows().length;
out.perRow = rows().filter(node => rowText(node).includes(dict.en["stakeout.list.frame_unknown"])).length;
dev.sets = dev.sets.slice(0, 1); await fresh(); out.framed = banners();
""")
        self.assertEqual(out["banners"], [out["expected"]])
        self.assertIn("2", out["expected"])
        self.assertEqual((out["rows"], out["perRow"]), (6, 0))
        self.assertEqual(out["framed"], [])

    def test_empty_state_has_one_action(self):
        # #113 A2: the one action opens the import sheet above the tab (no navigation).
        out = run_import_tab(r"""
dev.sets = []; await mount();
const empty = q(".targets-empty"), filled = q(".targets-filled");
out.shown = [empty.hidden, filled.hidden];
const buttons = empty.querySelectorAll("button"); out.buttons = buttons.map(node => [node.opts.variant, label(node) === dict.en["stakeout.list.import_targets"]]);
out.text = empty.querySelector("p").textContent === dict.en["stakeout.no_sets"];
tap(buttons[0]); await settle(); out.navigated = shell.navigations; out.sheets = sheets.map(sheet => [sheet.open, sheet.className || sheet.opts.className]);
""")
        self.assertEqual(out["shown"], [False, True])
        self.assertEqual(out["buttons"], [["primary", True]])
        self.assertIs(out["text"], True)
        self.assertEqual(out["navigated"], [])
        self.assertEqual(out["sheets"], [[True, "stakeout-import-sheet"]])

    def test_progress_counts_survive_unavailable_bodies(self):
        out = run_tab(r"""
dev.failSets.add("so-0000000a"); dev.states = [%s, ["so-0000000a/1/2", "skipped", 1, null, null]];
await mount();
const bar = kitOf("progress")[0]; out.bar = [bar.opts.label, bar.opts.value, tr("stakeout.list.confirmed_count", "", {done: 2, total: 3})];
out.lead = [lead().disabled, lead().opts.reason === dict.en["stakeout.list.unavailable_order"]]; out.rows = rows().length;
""" % CONFIRMED)
        self.assertEqual(out["bar"][:2], [out["bar"][2], 67])
        self.assertEqual(out["lead"], [True, True])
        self.assertEqual(out["rows"], 0)

    def test_hidden_tab_reads_nothing_until_shown(self):
        out = run_tab(r"""
await mount({hidden: true}); await advance(10000); out.hidden = requests.length;
host.hidden = false; await settle(); out.shown = [overviewReads(), reads("/api/stakeout/live").length];
page.abort(); const before = requests.length; await advance(10000); out.after = requests.length - before;
page = new AbortController(); requests.length = 0; await mount({hidden: true}); page.abort(); host.hidden = false; await settle(); await advance(5000);
out.endedFirst = requests.length;
""")
        self.assertEqual(out["hidden"], 0)
        self.assertEqual(out["shown"], [1, 1])
        self.assertEqual(out["after"], 0)
        self.assertEqual(out["endedFirst"], 0)

    def test_tab_overview_read_after_leaving_changes_nothing(self):
        out = run_tab(r"""
dev.hold.add("/api/stakeout?project_id"); await mount(); page.abort();
reads("/api/stakeout?project_id")[0].answer(200, overviewBody()); await settle();
out.after = [rows().length, lead().disabled, reads("/api/stakeout/progress").length, q(".targets-filled").hidden, q(".targets-empty").hidden];
""")
        # The scaffold stays as it was before the read: no rows, the lead locked, never the empty state.
        self.assertEqual(out["after"], [0, True, 0, False, True])

    def test_calm_first_overview_offers_one_retry(self):
        # E27: a calm answer (503 stakeout_busy) is no error: one calm notice, no automatic retry, a tap loads again.
        out = run_tab(r"""
dev.overviewAnswers = [[503, {error: "stakeout_busy", message: "busy"}]]; await mount(); await advance(10000);
const retry = () => kitOf("callout").map(node => node.querySelector("button")).find(Boolean);
out.calm = [qa('[data-notice="stakeout-calm"]').length, overviewReads(), Boolean(retry()), rows().length, messages.length];
tap(retry()); await settle();
out.after = [qa('[data-notice="stakeout-calm"]').length, overviewReads(), Boolean(retry()), rows().length];
""")
        self.assertEqual(out["calm"], [1, 1, True, 0, 0])
        self.assertEqual(out["after"], [0, 2, False, 3])

    def test_set_row_is_a_disclosure_with_exports_delete_and_switches(self):
        out = run_tab(r"""
dev.orders = {"so-0000000a": [1]}; await mount();
const card = setCard();
out.card = [card.opts.title, card.opts.sub, card.dataset.setId, [tr("stakeout.set_targets", "", {count: 3}), "ETRS89"].join(" · ")];
out.links = card.querySelectorAll("a").map(node => [node.textContent, node.getAttribute("href")]);
out.hrefs = ["geojson", "csv"].map(format => stakeoutExportHref("p1", format, "so-0000000a"));
out.remove = [label(removeButton()) === dict.en["stakeout.delete"], removeButton().disabled];
out.switches = card.querySelectorAll("[data-part-id]").map(node => [node.opts.label, node.opts.checked, node.dataset.partId]);
dev.noSetProgress = true; dev.progressFails = true; await fresh();
out.locked = [removeButton().disabled, removeButton().opts.reason === dict.en["stakeout.delete_blocked_unknown"]];
""")
        self.assertEqual(out["card"][:3], ["alpha.geojson", out["card"][3], "so-0000000a"])
        self.assertEqual(out["links"], [["GeoJSON", out["hrefs"][0]], ["CSV", out["hrefs"][1]]])
        self.assertEqual(out["remove"], [True, False])
        self.assertEqual(out["switches"], [["Part A", True, "so-0000000a/1"]])
        self.assertEqual(out["locked"], [True, True])

    def test_set_writes_carry_the_page_signal(self):
        # Each tab write goes through W0 with the instance signal: the page ending while the token is read sends nothing.
        out = run_tab(r"""
await mount(); tap(setSwitch(), true); await settle(); out.sent = posts("set_order").map(entry => entry.body);
await fresh(); holdToken(); tap(setSwitch(), false); await settle(); page.abort(); await releaseToken();
await fresh(); holdToken(); tap(removeButton()); confirms.at(-1).answer(true); await settle(); page.abort(); await releaseToken();
await fresh(); tap(toleranceButton()); await settle(); holdToken(); tap(sheets.at(-1).querySelector('[data-action="save-settings"]')); await settle();
page.abort(); await releaseToken();
out.writes = requests.filter(entry => entry.method !== "GET").map(entry => entry.body && entry.body.action || entry.method);
out.messages = messages;
""")
        self.assertEqual(out["sent"], [{"action": "set_order", "part_id": "so-0000000a/1", "reversed": True, "project_id": "p1"}])
        self.assertEqual(out["writes"], ["set_order"])
        self.assertEqual(out["messages"], [])

    def test_set_writes_after_leaving_change_nothing(self):
        out = run_tab(r"""
// The answer after the page ended: no success, no refusal, no read.
await mount(); tap(removeButton()); confirms.at(-1).answer(true); await settle(); let reads0 = overviewReads(); page.abort();
posts("delete_set")[0].answer(200, {persisted: true}); await settle(); out.deleteLate = [messages.length, overviewReads() - reads0];
await fresh(); tap(setSwitch(), true); await settle(); reads0 = overviewReads(); page.abort();
posts("set_order").at(-1).answer(409, {error: "recording_active"}); await settle();
out.orderLate = [setSwitch().opts.checked, setError().hidden, overviewReads() - reads0];
// The confirmation after the page ended sends nothing.
await fresh(); tap(removeButton()); page.abort(); confirms.at(-1).answer(true); await settle(); out.confirmLate = posts("delete_set").length;
// The other order: the answer first, then the end.
await fresh(); tap(removeButton()); confirms.at(-1).answer(true); await settle(); reads0 = overviewReads();
posts("delete_set").at(-1).answer(200, {persisted: true}); await settle();
out.deleteFirst = [messages.slice(), overviewReads() - reads0, dict.en["stakeout.delete_done"]];
page.abort(); const before = requests.length; await advance(6000); out.afterEnd = [messages.length, requests.length - before];
""")
        self.assertEqual(out["deleteLate"], [0, 0])
        self.assertEqual(out["orderLate"], [True, True, 0])
        self.assertEqual(out["confirmLate"], 1)
        self.assertEqual(out["deleteFirst"][:2], [[["ok", out["deleteFirst"][2]]], 1])
        self.assertEqual(out["afterEnd"], [1, 0])

    def test_not_emitted_set_order_keeps_the_switch_quiet(self):
        out = run_tab(r"""
await mount(); holdToken(); tap(setSwitch(), true); await settle(); const reads0 = overviewReads(); page.abort(); await releaseToken();
out.ended = [setSwitch().opts.checked, setError().hidden, overviewReads() - reads0, posts("set_order").length];
await fresh(); tap(setSwitch(), true); await settle(); const reads1 = overviewReads();
posts("set_order").at(-1).answer(409, {error: "recording_active", message: "Synthetic refusal"}); await settle();
out.refused = [setSwitch().opts.checked, setError().hidden, setError().textContent.length > 0, overviewReads() - reads1];
""")
        self.assertEqual(out["ended"], [True, True, 0, 0])
        self.assertEqual(out["refused"], [False, False, True, 1])

    def test_ordinary_pageshow_keeps_the_restore(self):
        out = run_tab(r"""
await mount(); await fire("pageshow", {persisted: false}); await fire("pagehide");
const quiet = requests.length; await advance(6000); out.quiet = requests.length - quiet;
await fire("pageshow", {persisted: true}); await settle(); out.reads = overviewReads(); out.rows = rows().length;
await fire("pageshow", {persisted: true}); await settle(); out.once = overviewReads();
""")
        self.assertEqual(out["quiet"], 0)
        self.assertEqual((out["reads"], out["rows"], out["once"]), (2, 3, 2))

    def test_tab_return_reads_the_overview(self):
        out = run_tab(r"""
await mount(); host.hidden = true; await settle(); const hidden = overviewReads(); dev.states = [%s];
host.hidden = false; await settle(); out.reads = [hidden, overviewReads()]; out.status = rows()[0].dataset.status;
""" % CONFIRMED)
        self.assertEqual(out["reads"], [1, 2])
        self.assertEqual(out["status"], "confirmed")

    def test_document_return_reads_the_overview(self):
        out = run_tab(r"""
await mount(); await setDocumentHidden(true); const hidden = overviewReads(); dev.states = [%s];
await setDocumentHidden(false); await settle(); out.reads = [hidden, overviewReads()]; out.status = rows()[0].dataset.status;
""" % CONFIRMED)
        self.assertEqual(out["reads"], [1, 2])
        self.assertEqual(out["status"], "confirmed")

    def test_tab_return_before_the_first_show_reads_once(self):
        out = run_tab(r"""
await mount({hidden: true}); await setDocumentHidden(true); await setDocumentHidden(false); out.before = requests.length;
host.hidden = false; host.hidden = true; host.hidden = false; await settle(); await advance(500); out.after = overviewReads();
""")
        self.assertEqual((out["before"], out["after"]), (0, 1))

    def test_tab_return_after_the_end_reads_nothing(self):
        out = run_tab(r"""
await mount(); page.abort(); const before = requests.length;
host.hidden = true; await settle(); host.hidden = false; await settle(); await setDocumentHidden(true); await setDocumentHidden(false);
await advance(5000); out.after = requests.length - before;
""")
        self.assertEqual(out["after"], 0)

    def test_tab_writes_end_with_pagehide_during_the_token(self):
        out = run_tab(r"""
await mount(); holdToken(); tap(removeButton()); confirms.at(-1).answer(true); await settle(); await fire("pagehide"); await releaseToken();
await fresh(); holdToken(); tap(setSwitch(), true); await settle(); await fire("pagehide"); await releaseToken();
out.writes = requests.filter(entry => entry.method !== "GET").length; out.messages = messages.length; out.error = setError().hidden;
""")
        self.assertEqual((out["writes"], out["messages"], out["error"]), (0, 0, True))

    def test_tab_answer_after_pagehide_changes_nothing(self):
        out = run_tab(r"""
await mount(); tap(removeButton()); confirms.at(-1).answer(true); await settle(); const reads0 = overviewReads();
await fire("pagehide"); posts("delete_set")[0].answer(200, {persisted: true}); await settle(); await advance(5000);
out.after = [posts("delete_set").length, messages.length, overviewReads() - reads0];
""")
        self.assertEqual(out["after"], [1, 0, 0])

    def test_tab_distances_expire_without_replies(self):
        # Finding 8: one fresh packet, then no answer at all: at receivedAt + 4 s + 1 ms "Distance" is locked with its
        # reason and the rows show no distance, without any further packet.
        out = run_tab(r"""
await mount(); const sort = () => kitOf("segmented")[0], distance = () => sort().opts.options.find(option => option.value === "distance");
dev.live = false; const at = clock; await advance(2000); out.held = reads("/api/stakeout/live").length;
await advance(1900); out.fresh = [distance().disabled, rowText(rows()[0]).endsWith(" m")];
await advance(101 + 1); out.stale = [distance().disabled, distance().reason === dict.en["stakeout.list.needs_position"], rows().map(rowText).filter(text => text.endsWith("—")).length, clock - at];
""")
        self.assertEqual(out["held"], 2)
        self.assertEqual(out["fresh"], [False, True])
        self.assertEqual(out["stale"][:3], [True, True, 3])

    def test_tab_poll_costs_30_reads_a_minute(self):
        out = run_tab(r"""
const live = () => reads("/api/stakeout/live").length;
await mount(); let from = live(); await advance(60000); out.shown = live() - from;
host.hidden = true; await settle(); from = live(); await advance(60000); out.hiddenTab = live() - from;
host.hidden = false; await settle(); await setDocumentHidden(true); from = live(); await advance(60000); out.hiddenDocument = live() - from;
await setDocumentHidden(false); await settle(); page.abort(); from = live(); await advance(60000); out.ended = live() - from;
""")
        self.assertGreaterEqual(out["shown"], 29)
        self.assertLessEqual(out["shown"], 31)
        self.assertEqual((out["hiddenTab"], out["hiddenDocument"], out["ended"]), (0, 0, 0))

    def test_expiry_timer_ends_with_the_instance(self):
        out = run_tab(r"""
await mount(); out.before = timers.size; const text = rowText(rows()[0]); page.abort(); await settle();
out.after = timers.size; await advance(10000); out.same = rowText(rows()[0]) === text;
""")
        self.assertGreaterEqual(out["before"], 2)
        self.assertEqual(out["after"], 0)
        self.assertIs(out["same"], True)

    def test_restore_from_the_back_forward_cache_mounts_a_fresh_tab(self):
        out = run_tab(r"""
await mount(); await fire("pagehide"); const hidden = requests.length; await advance(6000); out.quiet = requests.length - hidden;
await fire("pageshow", {persisted: true}); await settle(); out.reads = overviewReads(); out.rows = rows().length;
const live = reads("/api/stakeout/live").length; await advance(4500); out.polling = reads("/api/stakeout/live").length - live;
page.abort(); await fire("pagehide"); await fire("pageshow", {persisted: true}); await settle(); out.ended = overviewReads();
""")
        self.assertEqual(out["quiet"], 0)
        self.assertEqual((out["reads"], out["rows"]), (2, 3))
        self.assertGreaterEqual(out["polling"], 2)
        self.assertEqual(out["ended"], 2)

    def test_tab_poll_never_restores_an_older_global_live_state(self):
        # Fix round 1, finding 1: the project page's reader owns the global live state; the tab's poll keeps its frame
        # local. Both delivery orders: the newer global answer (seq 20, stale, rejected) stays.
        out = run_tab(r"""
const newer = {current_fix: {fix_seq: 20, fix_rev: 0, stale: true, qual: 0}, current_quality: {accepted: false, reasons: ["fix_stale"]}};
const global = () => [store.state.live.current_fix.fix_seq, store.state.live.current_fix.stale, store.state.live.current_quality.accepted];
await mount(); dev.live = false; dev.fixSeq = 10; await advance(2000); let held = reads("/api/stakeout/live").at(-1);
store.set({live: structuredClone(newer)}); held.answer(200, packet()); await settle();
out.projectFirst = [global(), rowText(rows()[0]).endsWith(" m")];
await fresh(); store.set({live: null}); dev.fixSeq = 10; await advance(2000); held = reads("/api/stakeout/live").at(-1);
held.answer(200, packet()); await settle(); store.set({live: {...(store.state.live || {}), ...structuredClone(newer)}});
out.tabFirst = [global(), rowText(rows()[0]).endsWith(" m")];
""")
        self.assertEqual(out["projectFirst"], [[20, True, False], True])
        self.assertEqual(out["tabFirst"], [[20, True, False], True])

    def _superseded_start(self, leave, back):
        return run_tab(r"""
dev.hold.add("/api/stakeout?project_id"); await mount(); const old = {...overviewBody(), sets: []};
%s; await settle(); %s; await settle(); dev.hold.delete("/api/stakeout?project_id");
const held = reads("/api/stakeout?project_id").filter(entry => !entry.path.includes("set_id=") && !entry.answered);
out.parallel = held.length; if (held[1]) { held[1].answer(200, overviewBody()); await settle(); }
held[0].answer(200, old); await settle(); await advance(100);
out.after = [rows().length, q(".targets-empty").hidden, q(".targets-filled").hidden];
""" % (leave, back))

    def test_initial_overview_never_overwrites_a_tab_return(self):
        # Finding 3: the held first read, a tab return, then the old answer: the newer rows stay.
        out = self._superseded_start("host.hidden = true", "host.hidden = false")
        self.assertEqual(out["after"], [3, True, False])

    def test_initial_overview_never_overwrites_a_document_return(self):
        out = self._superseded_start("await setDocumentHidden(true)", "await setDocumentHidden(false)")
        self.assertEqual(out["after"], [3, True, False])

    def test_tolerance_waits_for_the_first_overview(self):
        # Finding 4: before the first overview the tolerance control is locked with its visible reason and sends nothing.
        out = run_tab(r"""
dev.hold.add("/api/stakeout?project_id"); await mount(); const button = toleranceButton();
out.before = [button.disabled, typeof button.opts.reason === "string" && button.opts.reason.length > 0];
tap(button); await settle(); out.sent = [reads("/api/stakeout/settings").length, requests.filter(entry => entry.method === "PUT").length, sheets.length];
dev.hold.delete("/api/stakeout?project_id"); reads("/api/stakeout?project_id")[0].answer(200, overviewBody()); await settle();
out.after = [button.disabled, button.opts.reason || null]; tap(button); await settle(); out.opened = sheets.length;
""")
        self.assertEqual(out["before"], [True, True])
        self.assertEqual(out["sent"], [0, 0, 0])
        self.assertEqual(out["after"], [False, None])
        self.assertEqual(out["opened"], 1)

    def test_inactive_project_leaves_the_primary_action_to_the_page(self):
        # Finding 5: on an inactive project "Activate for measurement" in the bar is the page's one primary action; the
        # tab's buttons are secondary. On the active project the tab's lead or import is the one primary.
        out = run_tab(r"""
const shown = node => { for (let n = node; n && n !== host; n = n.parentNode) if (n.hidden) return false; return true; };
const primaries = () => kitOf("button").filter(node => node.opts.variant === "primary" && shown(node)).map(node => label(node));
const inactive = {tracking: {active_project_id: "p2", projects: []}};
await mount(inactive); out.inactiveFilled = primaries();
dev.sets = []; await fresh(inactive); out.inactiveEmpty = [primaries(), q(".targets-empty").querySelectorAll("button").length];
await fresh(); out.activeEmpty = primaries();
dev.sets = [{set_id: "so-0000000a", state: "ok", targets: 3, imported_at: 1, reference_frame: "ETRS89", source: {filename: "alpha.geojson"}}];
await fresh(); out.activeFilled = primaries(); out.words = [dict.en["stakeout.list.lead"], dict.en["stakeout.list.import_targets"]];
""")
        lead_word, import_word = out["words"]
        self.assertEqual(out["inactiveFilled"], [])
        self.assertEqual(out["inactiveEmpty"], [[], 1])
        self.assertEqual(out["activeEmpty"], [import_word])
        self.assertEqual(out["activeFilled"], [lead_word])

    def test_next_line_shows_the_target_name_literally(self):
        # Finding 6: textContent takes the plain text (trText), never the HTML-escaped tr() output.
        out = run_tab(r"""
dev.docs["so-0000000a"].targets[0].name = "T & <X>"; await mount(); out.en = q(".targets-next").textContent;
RtkI18n.setLanguage("de"); await fresh(); out.de = q(".targets-next").textContent;
""")
        for language in ("en", "de"):
            self.assertIn("T & <X>", out[language], language)
            self.assertNotIn("&amp;", out[language], language)


if __name__ == "__main__":
    unittest.main()
