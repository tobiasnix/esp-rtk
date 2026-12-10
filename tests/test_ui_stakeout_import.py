# SPDX-License-Identifier: AGPL-3.0-only
"""#113 A2 (S12): the import run owns file, preview and send; synthetic files and coordinates only."""
import contextlib
import unittest

import navigation_fixtures
from stakeout_ui_fixtures import run_import_tab


# Probes P20-P25 of the plan prototype: each body fills `out`, each check asserts on it (never inside Node, so a mutant
# is caught by an assertion and never by a runtime error).
RUN_SCENARIOS = {
    "count": r"""
await openRun(); const block = () => stakeoutImportBlock(run, ctx.overview, false);
out.before = block() !== null;
await stakeoutImportChoose(run, file("bad.geojson", '{"type":"Nope"}'), null, at_once); out.invalid = [block() !== null, run.selection.size];
await stakeoutImportChoose(run, file("good.geojson", geo(3)), null, at_once); out.valid = [block(), run.selection.size];
out.full = stakeoutImportBlock(run, {sets: [1, 2, 3, 4], limits: {sets: 4}}, false) !== null;
out.frame = stakeoutImportBlock(run, ctx.overview, true) !== null;
out.loading = stakeoutImportBlock(run, null, false) === tr("stakeout.loading", "");
""",
    "newer": r"""
await openRun(); const steps = [], held = () => new Promise(resolve => steps.push(resolve));
const older = stakeoutImportChoose(run, file("a.geojson", geo(40)), null, held); await settle();
out.second = await stakeoutImportChoose(run, file("b.geojson", geo(2)), null, at_once);
let done = false; older.then(() => { done = true; });
for (let k = 0; !done && k < 500; k++) { while (steps.length) steps.shift()(); await settle(2); }
out.first = await older; out.preview = [run.preview && run.preview.source.filename, run.selection.size];
""",
    "after_close": r"""
await openRun(); await stakeoutImportChoose(run, file("good.geojson", geo(3)), null, at_once);
const sending = stakeoutImportSend(ctx, run); await settle(); out.emitted = importPosts().length;
run.end(); importPosts()[0].answer(200, {ok: true, set_id: "so-0000000b"}); out.outcome = await sending; await settle();
out.messages = importedMessages(); out.sending = run.sending;
""",
    "before_close": r"""
await openRun(); await stakeoutImportChoose(run, file("good.geojson", geo(3)), null, at_once);
const before = overviewReads(), sending = stakeoutImportSend(ctx, run); await settle(); out.locked = run.sending;
importPosts()[0].answer(200, {ok: true, set_id: "so-0000000b"}); out.outcome = await sending; await settle();
out.messages = importedMessages(); out.sending = run.sending; out.reread = overviewReads() - before;
""",
    "while_sending": r"""
await openRun(); await stakeoutImportChoose(run, file("good.geojson", geo(3)), null, at_once);
const sending = stakeoutImportSend(ctx, run); await settle();
out.other = await stakeoutImportChoose(run, file("other.geojson", geo(5)), null, at_once);
out.preview = [run.preview.source.filename, run.selection.size];
importPosts()[0].answer(200, {ok: true, set_id: "so-0000000b"}); out.outcome = await sending; await settle();
out.posts = importPosts().length;
""",
    "token": r"""
await openRun(); await stakeoutImportChoose(run, file("good.geojson", geo(3)), null, at_once);
holdToken(); const sending = stakeoutImportSend(ctx, run); await settle(); out.tokenReads = reads("/api/session").length;
run.end(); await releaseToken(); out.posts = importPosts().length;
for (const entry of importPosts()) entry.answer(200, {ok: true, set_id: "so-0000000b"});
out.outcome = await sending; await settle(); out.messages = messages.length;
""",
    "e8": r"""
await openRun(); const text = geo(4, true);
await stakeoutImportChoose(run, file("precise.geojson", text), null, at_once);
const fit = fitImportPackage(run.preview, run.selection, "p1", 131072), source = JSON.parse(text).features;
out.targets = fit.package.targets.map((target, i) => { const [lon, lat] = source[i].geometry.coordinates;
  return [Number.isSafeInteger(target.lat_e8) && Number.isSafeInteger(target.lon_e8), target.lat_e8 === Math.round(lat * 1e8),
    target.lon_e8 === Math.round(lon * 1e8)]; });
out.literal = JSON.stringify(fit.package).includes('"lat_e8":98765432,"lon_e8":12345679,');
""",
}


def check_count(case, out):
    case.assertTrue(out["before"], "locked before a file")
    case.assertEqual(out["invalid"], [True, 0], "locked for an invalid file")
    case.assertEqual(out["valid"], [None, 3], "the count belongs to the valid preview")
    case.assertTrue(out["full"])
    case.assertTrue(out["frame"])
    case.assertTrue(out["loading"], "no import before the overview names the limits")


def check_newer(case, out):
    case.assertEqual(out["second"], "ready")
    case.assertEqual(out["first"], "ended")
    case.assertEqual(out["preview"], ["b.geojson", 2], "the newer file keeps the preview")


def check_after_close(case, out):
    case.assertEqual(out["emitted"], 1)
    case.assertEqual(out["outcome"], "ended")
    case.assertEqual(out["messages"], 0, "an ended run reports nothing")
    case.assertTrue(out["sending"], "the ended run keeps its mark")


def check_before_close(case, out):
    case.assertTrue(out["locked"])
    case.assertEqual(out["outcome"], "imported")
    case.assertEqual(out["messages"], 1, "one imported message for the own answer")
    case.assertFalse(out["sending"])
    case.assertEqual(out["reread"], 1, "the overview is read after the own success")


def check_while_sending(case, out):
    case.assertEqual(out["other"], "ended")
    case.assertEqual(out["preview"], ["good.geojson", 3], "no file is taken while sending")
    case.assertEqual(out["outcome"], "imported")
    case.assertEqual(out["posts"], 1)


def check_token(case, out):
    case.assertEqual(out["tokenReads"], 1)
    case.assertEqual(out["outcome"], "ended")
    case.assertEqual(out["posts"], 0, "nothing leaves after the run ended during the token")
    case.assertEqual(out["messages"], 0)


def check_e8(case, out):
    case.assertEqual(out["targets"], [[True, True, True]] * 4)
    case.assertTrue(out["literal"], "e8 integers go out as integer literals")


RUN_CHECKS = {"count": check_count, "newer": check_newer, "after_close": check_after_close, "before_close": check_before_close,
              "while_sending": check_while_sending, "token": check_token, "e8": check_e8}


@contextlib.contextmanager
def mutated(edits):
    """The built app.js with the edits applied (each anchor exactly once) for the Node runs of this block."""
    saved = navigation_fixtures.APP_JS, navigation_fixtures.APP_LINES
    text = saved[0]
    for before, after in edits:
        if text.count(before) != 1:
            raise AssertionError("mutant anchor not unique: " + before)
        text = text.replace(before, after)
    navigation_fixtures.APP_JS, navigation_fixtures.APP_LINES = text, text.split("\n")
    try:
        yield
    finally:
        navigation_fixtures.APP_JS, navigation_fixtures.APP_LINES = saved


def red_scenarios(scenarios, checks):
    """The names whose check fails; a runtime error in Node is raised, never counted as red."""
    red = []
    for name, body in scenarios.items():
        out = run_import_tab(body)
        try:
            checks[name](unittest.TestCase(), out)
        except AssertionError:
            red.append(name)
    return red


class ImportRun(unittest.TestCase):
    """The import run (DOM-free): one file at a time by token, the count only for a valid preview, one send on W0."""

    def check(self, name):
        RUN_CHECKS[name](self, run_import_tab(RUN_SCENARIOS[name]))

    def test_count_only_for_a_valid_preview_of_the_current_file(self):
        self.check("count")

    def test_newer_file_wins_over_an_unfinished_older_one(self):
        self.check("newer")

    def test_import_answer_after_close_changes_nothing(self):
        self.check("after_close")

    def test_import_answer_before_close_reports_once(self):
        self.check("before_close")

    def test_no_file_is_taken_while_sending(self):
        self.check("while_sending")

    def test_sheet_closed_during_the_token_sends_nothing(self):
        self.check("token")

    def test_package_keeps_the_e8_integers_of_the_source(self):
        self.check("e8")


# Each rule of the run broken once: exactly its scenario turns red through an assertion.
RUN_MUTANTS = {
    "importlate": ([('if(run.signal.aborted)return "ended";run.sending=false;showSuccess(', 'run.sending=false;showSuccess(')],
                   ["after_close"]),
    "importtoken": ([("alive=()=>!run.signal.aborted&&token===run.token;", "alive=()=>!run.signal.aborted;")], ["newer"]),
    "importsending": ([("async function stakeoutImportChoose(run,file,setupRead,yieldStep){if(run.sending||run.signal.aborted)return \"ended\";",
                        "async function stakeoutImportChoose(run,file,setupRead,yieldStep){if(run.signal.aborted)return \"ended\";")],
                      ["while_sending"]),
    "importw0": ([('"application/json",60000,run.signal)', '"application/json",60000)')], ["token"]),
}


# The real sheet opened through the tab's "Import more targets" (findings 2 and 7 of the plan reviews; probes P29/P29b,
# P33/P33b, P38, P38c, P41c and the bookmark W15).
SHEET_SCENARIOS = {
    "new_file": r"""
await mount(); const s = await openSheet(); await choose(s.zone, file("good.geojson", geo(3)));
out.valid = [label(s.submit), s.submit.opts.disabled];
let release; const held = {name: "held.geojson", size: 10, text: () => new Promise(resolve => { release = resolve; })};
const pending = drop(s.zone, held); await settle();
out.reading = [label(s.submit), s.submit.opts.disabled, s.submit.opts.reason, s.zone.opts.file.name, s.zone.opts.file.detail, s.slot.children.length];
release(geo(2)); await until(pending); out.second = [label(s.submit), s.submit.opts.disabled];
out.texts = [tr("stakeout.import_submit", "", {count: 3}), tr("stakeout.import_submit_plain", ""), tr("stakeout.import_blocked_file", ""),
  tr("stakeout.import_checking", ""), tr("stakeout.import_submit", "", {count: 2})];
""",
    "locked": r"""
await mount(); const s = await openSheet(); await choose(s.zone, file("good.geojson", geo(3)));
tap(s.submit); await settle(); out.posts = importPosts().length;
out.locked = [s.zone.opts.disabled, s.zone.opts.reason, s.fields().map(field => [field.opts.disabled, field.opts.reason]), s.submit.opts.disabled,
  s.submit.opts.reason, label(s.submit)];
out.guard = await requestSheetClose(s.sheet); s.sheet.cancel(); s.sheet.close(); out.open = s.sheet.open;
importPosts()[0].answer(200, {ok: true, set_id: "so-0000000b"}); await settle();
out.after = [s.sheet.open, importedMessages(), runs[runs.length - 1].signal.aborted];
out.texts = [tr("ui.saving", ""), tr("stakeout.import_submit_plain", "")];
""",
    "zone_while_sending": r"""
await mount(); const s = await openSheet(); await choose(s.zone, file("good.geojson", geo(3)));
tap(s.submit); await settle(); const shown = s.slot.children.length;
out.through = drop(s.zone, file("other.geojson", geo(5)));
await until(s.zone.opts.onFile(file("other.geojson", geo(5))));
const own = runs[runs.length - 1];
out.after = [shown > 0, s.slot.children.length === shown, s.zone.opts.file.name, own.preview.source.filename, own.selection.size];
importPosts()[0].answer(200, {ok: true, set_id: "so-0000000b"}); await settle();
""",
    "pagehide_token": r"""
await mount(); const s = await openSheet(); await choose(s.zone, file("good.geojson", geo(3)));
holdToken(); const before = reads("/api/session").length; tap(s.submit); await settle(); out.token = reads("/api/session").length - before;
await fire("pagehide", {persisted: true}); await releaseToken(); await settle();
out.after = [importPosts().length, runs[runs.length - 1].signal.aborted, s.sheet.open, importedMessages()];
""",
    "pagehide_answer": r"""
await mount(); const s = await openSheet(); await choose(s.zone, file("good.geojson", geo(3)));
tap(s.submit); await settle(); out.posts = importPosts().length;
await fire("pagehide", {persisted: true}); importPosts()[0].answer(200, {ok: true, set_id: "so-0000000b"}); await settle();
out.after = [importedMessages(), s.sheet.open, messages.length];
""",
    "bookmark": r"""
location.hash = "#projects/p1/import"; await mount();
out.first = [sheets.length, location.hash, historyLog.slice(), history.length];
host.hidden = true; await settle(); host.hidden = false; await settle(); await setDocumentHidden(true); await setDocumentHidden(false);
out.returns = sheets.length;
await fresh(); out.reload = [sheets.length, location.hash];
""",
    "setup_after_close": r"""
dev.hold.add("/api/field-setup"); await mount(); const s = await openSheet(), own = runs[runs.length - 1];
const read = reads("/api/field-setup")[0]; out.pending = Boolean(read);
let release; read.answerWith({...respond(200, {}), json: () => new Promise(resolve => { release = () => resolve({values: {reference_frame: "ETRS89"}}); })});
await settle(); s.sheet.close(); await settle(); out.ended = own.signal.aborted; release(); await settle();
out.setup = own.setup;
""",
    "late_answer": r"""
await mount(); const s = await openSheet(); await choose(s.zone, file("good.geojson", geo(3)));
tap(s.submit); await settle(); const own = runs[runs.length - 1]; out.sending = own.sending;
page.abort(); await settle(); importPosts()[0].answer(200, {ok: true, set_id: "so-0000000b"}); await settle();
out.after = [own.sending, importedMessages()];
""",
    "count_label": r"""
await mount(); const s = await openSheet(); await choose(s.zone, file("good.geojson", geo(3)));
out.valid = [label(s.submit), s.submit.opts.disabled];
const frame = s.fields()[0]; frame.input.value = "x".repeat(41); frame.opts.onInput();
out.frame = [label(s.submit), s.submit.opts.disabled, s.submit.opts.reason];
frame.input.value = "ETRS89"; frame.opts.onInput(); out.again = [label(s.submit), s.submit.opts.disabled];
await choose(s.zone, file("bad.geojson", '{"type":"Nope"}'));
out.invalid = [label(s.submit), s.submit.opts.disabled, s.submit.opts.reason === s.zone.opts.file.detail, s.zone.opts.file.state];
out.texts = [tr("stakeout.import_submit", "", {count: 3}), tr("stakeout.import_submit_plain", ""), tr("stakeout.import_frame_error", "")];
""",
    "overview_first": r"""
dev.hold.add("/api/stakeout?"); await mount(); const s = await openSheet(); await choose(s.zone, file("good.geojson", geo(3)));
out.waiting = [label(s.submit), s.submit.opts.disabled, s.submit.opts.reason, importPosts().length];
tap(s.submit); await settle(); out.posts = importPosts().length;
dev.hold.delete("/api/stakeout?"); for (const entry of reads("/api/stakeout?")) entry.answer(200, overviewBody()); await settle();
out.ready = [label(s.submit), s.submit.opts.disabled];
out.texts = [tr("stakeout.import_submit_plain", ""), tr("stakeout.loading", ""), tr("stakeout.import_submit", "", {count: 3})];
""",
    # Fix round 1 (R-218): success is terminal; the sheet closes before the tab reads the new set.
    "success_terminal": r"""
location.hash = "#projects/p1/import"; await mount(); const s = sheetParts(sheets[0]), own = runs[0];
await choose(s.zone, file("good.geojson", geo(3))); tap(s.submit); await settle(); out.posts = importPosts().length;
const newSet = "/api/stakeout?project_id=p1&set_id=so-0000000b"; addSet("so-0000000b", "ETRS89", ["N1"]); dev.hold.add(newSet);
importPosts()[0].answer(200, {ok: true, set_id: "so-0000000b"}); await settle();
out.held = reads(newSet).length; out.after = [s.sheet.open, importedMessages(), own.signal.aborted];
s.submit.opts.onActivate(); await settle(); out.again = [importPosts().length, stakeoutImportSend({overview: {}, project}, own)];
out.again[1] = await out.again[1]; await settle(); out.again.push(importPosts().length);
""",
    "summary": r"""
const line = JSON.stringify({type: "LineString", coordinates: Array.from({length: 1000}, (_, i) => [i * 1e-6, 0])});
await mount(); const more = importMore(); let s = await openSheet(); await choose(s.zone, file("line.geojson", line));
out.en = s.zone.opts.file.detail; s.sheet.close(); await settle(); RtkI18n.setLanguage("de");
tap(more); await settle(); s = sheetParts(sheets[sheets.length - 1]); await choose(s.zone, file("line.geojson", line));
out.de = s.zone.opts.file.detail;
""",
    "repeated_entry": r"""
await mount(); const more = importMore(); tap(more); tap(more); await settle();
out.open = [sheets.filter(node => node.open).length, runs.filter(own => !own.signal.aborted).length];
for (const sheet of [...sheets]) { const s = sheetParts(sheet); await choose(s.zone, file("good.geojson", geo(3))); tap(s.submit); await settle(); }
out.posts = importPosts().length;
""",
    # Fix round 2 (R-219): the context lets go of a sheet that closed or whose page ended; a reopen gets a fresh one.
    "released": r"""
const contexts = [], realContext = createStakeoutContext;
createStakeoutContext = (...args) => { const made = realContext(...args); contexts.push(made); return made; };
await mount(); const tab = contexts[contexts.length - 1], more = importMore();
const first = await openSheet(); out.held = tab.importSheet === first.sheet;
first.sheet.close(); await settle(); out.closed = [first.sheet.open, tab.importSheet === first.sheet, tab.importSheet == null];
tap(more); tap(more); await settle(); const second = sheetParts(sheets[sheets.length - 1]);
out.reopen = [sheets.length, second.sheet !== first.sheet, second.sheet.open, tab.importSheet === second.sheet];
page.abort(); await settle(); out.ended = [second.sheet.open, tab.importSheet === second.sheet, tab.importSheet == null];
""",
    # A browser dialog reports its close later: the first sheet's late end must not let go of the second one.
    "released_late": r"""
const contexts = [], realContext = createStakeoutContext;
createStakeoutContext = (...args) => { const made = realContext(...args); contexts.push(made); return made; };
await mount(); const tab = contexts[contexts.length - 1], more = importMore(), first = await openSheet();
first.sheet.open = false; tap(more); await settle(); const second = sheetParts(sheets[sheets.length - 1]);
for (const fn of [...(first.sheet.listeners.close || [])]) fn({type: "close"}); await settle();
out.late = [runs[0].signal.aborted, tab.importSheet === second.sheet];
tap(more); await settle(); out.open = sheets.filter(node => node.open).length;
""",
}


def check_new_file(case, out):
    counted3, plain, choose_file, checking, counted2 = out["texts"]
    case.assertEqual(out["valid"], [counted3, False])
    case.assertEqual(out["reading"], [plain, True, choose_file, "held.geojson", checking, 0],
                     "a new file takes the count and the old preview away at once")
    case.assertEqual(out["second"], [counted2, False])


def check_locked(case, out):
    saving, plain = out["texts"]
    case.assertEqual(out["posts"], 1)
    case.assertEqual(out["locked"], [True, saving, [[True, saving], [True, saving]], True, saving, plain],
                     "zone, frame fields and the button are locked with a reason while sending")
    case.assertFalse(out["guard"], "the sheet cannot be closed while sending")
    case.assertTrue(out["open"], "neither Escape nor the kit's Close (a direct close) ends the sheet while sending")
    case.assertEqual(out["after"], [False, 1, True], "the own answer closes the sheet once")


def check_zone_while_sending(case, out):
    case.assertIsNone(out["through"])
    case.assertEqual(out["after"], [True, True, "good.geojson", "good.geojson", 3], "no file is taken while sending")


def check_pagehide_token(case, out):
    case.assertEqual(out["token"], 1)
    case.assertEqual(out["after"], [0, True, False, 0], "pagehide during the token sends nothing and closes the sheet")


def check_pagehide_answer(case, out):
    case.assertEqual(out["posts"], 1)
    case.assertEqual(out["after"], [0, False, 0], "an answer after pagehide shows nothing")


def check_bookmark(case, out):
    case.assertEqual(out["first"], [1, "#projects/p1/stakeout", ["/#projects/p1/stakeout"], 1],
                     "the bookmark is replaced before the sheet opens, without a history entry")
    case.assertEqual(out["returns"], 1, "returns of the tab or the document open no second sheet")
    case.assertEqual(out["reload"], [1, "#projects/p1/stakeout"], "a reload lands in the tab without a sheet")


def check_setup_after_close(case, out):
    case.assertTrue(out["pending"])
    case.assertTrue(out["ended"], "the run ends with the sheet")
    case.assertIsNone(out["setup"], "the ended run takes no setup body")


def check_late_answer(case, out):
    case.assertTrue(out["sending"])
    case.assertEqual(out["after"], [True, 0], "the ended run keeps sending and reports nothing")


def check_count_label(case, out):
    counted3, plain, frame_error = out["texts"]
    case.assertEqual(out["valid"], [counted3, False])
    case.assertEqual(out["frame"], [plain, True, frame_error], "a locked button names no count")
    case.assertEqual(out["again"], [counted3, False])
    case.assertEqual(out["invalid"], [plain, True, True, "fail"])


def check_overview_first(case, out):
    plain, loading, counted3 = out["texts"]
    case.assertEqual(out["waiting"], [plain, True, loading, 0], "nothing is importable before the overview")
    case.assertEqual(out["posts"], 0)
    case.assertEqual(out["ready"], [counted3, False], "the arriving overview unlocks the button")


def check_success_terminal(case, out):
    case.assertEqual(out["posts"], 1)
    case.assertEqual(out["held"], 1, "the tab reads the new set (held)")
    case.assertEqual(out["after"], [False, 1, True], "the own success closes the sheet and ends the run before the set read")
    case.assertEqual(out["again"], [1, "ended", 1], "no second POST from the finished run")


def check_summary(case, out):
    case.assertEqual(out["en"], "1000 targets in 1 parts", "the summary names the file's total, not the selection")
    case.assertEqual(out["de"], "1000 Ziele in 1 Teilen")


def check_repeated_entry(case, out):
    case.assertEqual(out["open"], [1, 1], "a second entry reuses the open import sheet")
    case.assertEqual(out["posts"], 1)


def check_released(case, out):
    case.assertTrue(out["held"], "the open sheet is the context's sheet")
    case.assertEqual(out["closed"], [False, False, True], "Close drops the reference to the detached sheet")
    case.assertEqual(out["reopen"], [2, True, True, True], "a reopen (two activations) gives one fresh sheet")
    case.assertEqual(out["ended"], [False, False, True], "the page end drops the reference to the detached sheet")


def check_released_late(case, out):
    case.assertEqual(out["late"], [True, True], "the first run ends, the context keeps the second sheet")
    case.assertEqual(out["open"], 1, "a further entry reuses the second sheet")


SHEET_CHECKS = {"new_file": check_new_file, "locked": check_locked, "zone_while_sending": check_zone_while_sending,
                "pagehide_token": check_pagehide_token, "pagehide_answer": check_pagehide_answer, "bookmark": check_bookmark,
                "setup_after_close": check_setup_after_close, "late_answer": check_late_answer, "count_label": check_count_label,
                "overview_first": check_overview_first, "success_terminal": check_success_terminal, "summary": check_summary,
                "repeated_entry": check_repeated_entry, "released": check_released,
                "released_late": check_released_late}


class ImportSheet(unittest.TestCase):
    """The import sheet above the target list: it follows its run at once and is locked while the send runs."""

    def check(self, name):
        SHEET_CHECKS[name](self, run_import_tab(SHEET_SCENARIOS[name]))

    def test_new_file_clears_the_count_at_once(self):
        self.check("new_file")

    def test_controls_locked_while_sending(self):
        self.check("locked")

    def test_no_file_is_taken_while_sending_through_the_zone(self):
        self.check("zone_while_sending")

    def test_import_ends_with_pagehide_during_the_token(self):
        self.check("pagehide_token")

    def test_import_answer_after_pagehide_changes_nothing(self):
        self.check("pagehide_answer")

    def test_import_bookmark_opens_the_sheet_once(self):
        self.check("bookmark")

    def test_setup_body_after_the_sheet_closed_is_dropped(self):
        self.check("setup_after_close")

    def test_late_import_answer_keeps_the_ended_run(self):
        self.check("late_answer")

    def test_count_label_follows_the_preview_even_when_disabled(self):
        self.check("count_label")

    def test_nothing_is_importable_before_the_overview(self):
        self.check("overview_first")

    def test_success_closes_the_sheet_before_the_new_set_is_read(self):
        self.check("success_terminal")

    def test_file_summary_names_the_total_in_en_and_de(self):
        self.check("summary")

    def test_repeated_entry_reuses_the_open_sheet(self):
        self.check("repeated_entry")

    def test_closed_or_ended_sheet_is_released(self):
        self.check("released")

    def test_late_close_of_an_older_sheet_keeps_the_newer(self):
        self.check("released_late")


# Anchors are the built app.js (Z1d: fallback texts are gone, a fallback with values reads null). Each mutant names every
# scenario it turns red: a lock left open lets the zone take a file, a count kept on a locked button shows in three.
SHEET_MUTANTS = {
    "importrender": ([("const choice=stakeoutImportChoose(run,file,setupRead);update();", "update();const choice=stakeoutImportChoose(run,file,setupRead);")],
                     ["new_file"]),
    "importlock": ([("const sending=stakeoutImportSend(ctx,run);update();", "const sending=stakeoutImportSend(ctx,run);")],
                   ["locked", "zone_while_sending"]),
    "importsending": ([("async function stakeoutImportChoose(run,file,setupRead,yieldStep){if(run.sending||run.signal.aborted)return \"ended\";",
                        "async function stakeoutImportChoose(run,file,setupRead,yieldStep){if(run.signal.aborted)return \"ended\";"),
                       ("onFile:async file=>{if(run.sending||run.signal.aborted)return;", "onFile:async file=>{")], ["zone_while_sending"]),
    "latesetup": ([(".then(body=>{if(!run.signal.aborted)run.setup=body;}", ".then(body=>{run.setup=body;}")], ["setup_after_close"]),
    "latesending": ([('if(run.signal.aborted)return "ended";run.sending=false;showSuccess(',
                      'run.sending=false;if(run.signal.aborted)return "ended";showSuccess(')], ["late_answer"]),
    "importcount": ([('submit.update({label:block?tr("stakeout.import_submit_plain"):tr("stakeout.import_submit",null,{count:run.selection.size}),disabled:!!block,reason:block});',
                      'submit.update(block?{disabled:true,reason:block}:{label:tr("stakeout.import_submit",null,{count:run.selection.size}),disabled:false,reason:null});')],
                     ["new_file", "locked", "count_label"]),
    "pagehide": ([('owner.addEventListener("abort",end,{once:true,signal});addEventListener("pagehide",end,{once:true,signal});',
                   'owner.addEventListener("abort",end,{once:true,signal});')], ["pagehide_token", "pagehide_answer"]),
    "importoverview": ([("ctx.onOverview(update)", "(()=>{})")], ["overview_first"]),
    "importclose": ([("node.close=value=>{if(!run.sending||run.signal.aborted)close(value);};", "")], ["locked"]),
    # Fix round 1 (R-218): success ends the run (and its sheet), the summary names the file total, one sheet per context.
    "importend": ([("showSuccess(tr(\"stakeout.import_done\"));run.end();", "showSuccess(tr(\"stakeout.import_done\"));")],
                  ["locked", "success_terminal"]),
    "importtotal": ([("{count:run.preview.parts.reduce((n,part)=>n+stakeoutPartSize(part),0),", "{count:run.selection.size,")], ["summary"]),
    "importreuse": ([("if(ctx.importSheet?.open)return ctx.importSheet;", "")], ["repeated_entry", "released", "released_late"]),
    # Fix round 2 (R-219): the closed or ended sheet is let go, but only while the context still names it.
    "importrelease": ([("if(ctx.importSheet===node)ctx.importSheet=null;", "")], ["released"]),
    "importidentity": ([("if(ctx.importSheet===node)ctx.importSheet=null;", "ctx.importSheet=null;")], ["released_late"]),
}


class Mutants(unittest.TestCase):
    def test_every_rule_of_the_run_broken_once_is_caught(self):
        self.assertEqual(red_scenarios(RUN_SCENARIOS, RUN_CHECKS), [], "the unmutated tree is green")
        for name, (edits, expected) in RUN_MUTANTS.items():
            with self.subTest(mutant=name), mutated(edits):
                self.assertEqual(red_scenarios(RUN_SCENARIOS, RUN_CHECKS), expected)

    def test_every_rule_of_the_sheet_broken_once_is_caught(self):
        self.assertEqual(red_scenarios(SHEET_SCENARIOS, SHEET_CHECKS), [], "the unmutated tree is green")
        for name, (edits, expected) in SHEET_MUTANTS.items():
            with self.subTest(mutant=name), mutated(edits):
                self.assertEqual(red_scenarios(SHEET_SCENARIOS, SHEET_CHECKS), expected)


if __name__ == "__main__":
    unittest.main()
