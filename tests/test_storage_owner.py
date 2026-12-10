# SPDX-License-Identifier: AGPL-3.0-only
"""The storage owner of plan #116 unit E0, run on the real declarations through tests/storage_owner_probe.js."""
import json
import re
from pathlib import Path
import subprocess
import unittest

from ui_fixtures import NODE

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "tests" / "storage_owner_probe.js"


def run_scenarios(*names, mutant=None, timeout=240):
    command = [NODE, str(PROBE), "--only", ",".join(names)]
    if mutant:
        command += ["--mutant", mutant]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise AssertionError(result.stderr[-4000:])
    return [json.loads(line) for line in result.stdout.splitlines() if line.strip()]


def describe(report):
    lines = ["%s · %s" % (report["id"], report["title"])]
    lines += ["  %s %s%s" % ("PASS" if ok else "FAIL", label, " — " + detail if detail else "")
              for ok, label, detail in report["checks"]]
    lines += ["  VIOLATION " + text for text in report["violations"]]
    lines += ["  trace: " + text for text in (report.get("trace") or [])[-60:]]
    return "\n".join(lines)


@unittest.skipUnless(NODE, "Node unavailable")
class ScenarioCase(unittest.TestCase):
    def assertScenarios(self, *names):
        reports = run_scenarios(*names)
        self.assertEqual([report["id"] for report in reports], list(names))
        for report in reports:
            with self.subTest(scenario=report["id"]):
                self.assertTrue(report["checks"], report["id"] + ": no check ran")
                self.assertTrue(report["ok"], describe(report))
        return reports


class StorageOwner(ScenarioCase):
    def test_reload_starts_unknown_and_one_observation_decides(self):
        self.assertScenarios("O-RELOAD", "I1")

    def test_observation_is_single_and_spaced_whoever_asks(self):
        self.assertScenarios("O-SPACING")

    def test_observation_leaves_nothing_armed(self):
        self.assertScenarios("O-ARMED")

    def test_second_begin_is_refused_for_every_pair_of_kinds(self):
        self.assertScenarios("O-PAIRS")

    def test_end_outcomes(self):
        self.assertScenarios("O-END")

    def test_asking_run_ends_with_its_page_and_with_pagehide(self):
        self.assertScenarios("O-PAGE")

    def test_older_token_changes_nothing(self):
        self.assertScenarios("O-OLDER")

    def test_no_run_begins_during_the_restart_hold(self):
        self.assertScenarios("O-HOLD", "O-HOLD-noVK")

    def test_the_owner_check_inside_send_does_not_refuse_the_own_restart(self):
        self.assertScenarios("O-SEND")

    def test_settled_check_reads_once_and_never_overwrites_a_newer_run(self):
        self.assertScenarios("O-SETTLED")

    def test_busy_keeps_the_lock_until_an_observation(self):
        self.assertScenarios("O-BUSY")

    def test_classification_by_action_and_code(self):
        self.assertScenarios("TABLE")


def declaration(name, source="60-projects.js"):
    text = (ROOT / "src" / source).read_text(encoding="utf-8")
    start = re.search(r"^(?:async )?(?:function|const|let) " + re.escape(name) + r"\b", text, re.M).start()
    line_end = text.index("\n", start)
    end = text.index("\n}\n", start) + 3 if text[start:line_end].endswith("{") else line_end + 1
    return text[start:end]


class OwnedEntries(ScenarioCase):
    def test_picker_has_one_settlement(self):
        self.assertScenarios("N4")

    def test_every_wait_before_sending_takes_the_token_signal(self):
        for name in ("restoreSurvey", "compactSurvey"):
            source = declaration(name)
            ask = source[source.index("ask:"):source.index("send:")]
            with self.subTest(entry=name):
                self.assertNotIn("signal:view", ask)
                self.assertIn("maintenanceAction(", source)
                for call in re.findall(r"modal\(\{[^}]*\}", ask):
                    self.assertRegex(call, r"\bsignal\b")
        self.assertScenarios("E-ASK", "A3")

    def test_restore_and_compact_run_through_the_owner(self):
        restore, compact = declaration("restoreSurvey"), declaration("compactSurvey")
        self.assertIn('api.write("/api/tracking/import","POST",file,"application/x-ndjson",300000,signal)', restore)
        self.assertIn('trackingAction("restore",{backup},undefined,signal)', restore)
        self.assertIn('trackingAction("compact",{},undefined,signal)', compact)
        self.assertScenarios("E-RC", "N3")

    def test_verify_hands_the_unfiltered_error_to_the_owner(self):
        source = declaration("verifyArchive")
        self.assertNotIn("catch", source)
        self.assertIn('trackingAction("verify_archive",{archive_id:item.id},undefined,owner)', source)
        self.assertScenarios("N7", "H1")

    def test_mount_observes_once(self):
        for name in ("mountProjects", "mountArchive"):
            with self.subTest(mount=name):
                self.assertRegex(declaration(name), r"^async function " + name + r"\(route,signal\)\{storageOperationReconcile\(\);")
        self.assertScenarios("E-MOUNT")


class MonitorRows(ScenarioCase):
    ROWS = {"M1", "M1p", "M2", "M2c", "M3", "M3p", "M4", "M5", "M6", "M7", "M7b", "M8", "M9", "M9n", "L1", "D1", "D2", "D4"}

    def test_every_row_of_the_monitor_table(self):
        report = self.assertScenarios("N2")[0]
        self.assertEqual({label.split(":")[0] for ok, label, detail in report["checks"]}, self.ROWS)

    def test_the_own_answer_comes_first_and_nothing_is_sent_before_baseline_and_token(self):
        self.assertScenarios("A4", "A10", "A10b")

    def test_the_monitor_never_runs_for_ever(self):
        self.assertScenarios("A6", "A9", "J1")

    def test_another_sessions_run_is_not_followed(self):
        self.assertScenarios("A7")

    def test_the_late_answer_of_a_retired_monitor_changes_nothing(self):
        self.assertScenarios("D1")

    def test_observed_result_uses_the_result_formatter(self):
        self.assertScenarios("F1")


class EntryMatrix(ScenarioCase):
    def test_every_entry_is_refused_while_another_run_exists(self):
        report = self.assertScenarios("N1")[0]
        self.assertTrue(any(label.startswith("63 combinations") for ok, label, detail in report["checks"]))

    def test_archive_and_delete_outcomes(self):
        for name in ("archiveProject", "deleteArchive"):
            source = declaration(name, "70-project-detail.js")
            with self.subTest(entry=name):
                self.assertIn("maintenanceAction(", source)
                # Plan #116 E4 Task 4.2: deleting an archive reports in the dock (running, its own outcome); archiving still
                # hands a known refusal to its caller.
                if name == "archiveProject":
                    self.assertIn("raise:true", source)
                else:
                    self.assertNotIn("raise:", source)
                    self.assertIn("running:", source)
                self.assertRegex(source, r'send:signal=>trackingAction\("(archive_project|delete_archive)",\{[^}]*\},undefined,signal\)')
                self.assertNotIn("signal:view", source)
        self.assertScenarios("E-AD", "K3")


class CapacityFlow(ScenarioCase):
    def test_the_capacity_flow_is_the_asking_phase_of_one_archive_run(self):
        source = declaration("chooseCapacityProject", "45-capacity.js")
        self.assertIn("await archiveProject(null,true,async signal=>", source)
        self.assertIn('api.json("/api/tracking",{timeout:PROJECT_READ_TIMEOUT,signal})', source)
        self.assertScenarios("A1", "A1b", "A2", "A2b", "C-CHOOSE", "C-RELOAD")

    def test_the_retained_capacity_notice_starts_nothing_during_the_restart_hold(self):
        self.assertScenarios("U24-full-token", "U24-full-token-noVK", "U24-full-transit", "U24-full-transit-noVK")

    def test_apply_asks_the_owner_before_its_hold(self):
        # R-181 b (R-299): Apply is refused before sending during an own storage run (also one begun in its dialog or its
        # live read) and while the owner is not known to be idle; observed idle, it is sent.
        self.assertScenarios("U29", "U29-DIALOG", "U29-READ", "U29-UNKNOWN", "U29-IDLE")


class ProjectChoice(ScenarioCase):
    # Plan #116 unit E3a: every select_project goes out through selectProject(id,projectChoice(signal)) - probes U26 and U28
    # for the project page's activation (the stakeout view's retired with #113 B1; "New project" follows with unit E3).
    def test_an_activation_whose_page_ended_is_not_sent(self):
        self.assertScenarios("U26")

    def test_a_newer_choice_supersedes_an_older_one_not_yet_sent(self):
        self.assertScenarios("U26-SUPERSEDE")

    def test_an_activation_ends_with_the_document(self):
        self.assertScenarios("U26-PAGEHIDE")

    def test_choice_listeners_go_with_the_choice(self):
        self.assertScenarios("U26-LISTENERS")

    def test_the_answer_of_an_ended_choice_is_not_adopted_or_shown(self):
        # U28-CREATE (unit E3): the third sender, an older "New project" run, and an old answer arriving while a newer
        # create waits for its dependent select.
        self.assertScenarios("U28", "U28-CREATE")

    def test_every_select_goes_out_through_the_one_owner(self):
        sources = {path.name: path.read_text(encoding="utf-8") for path in sorted((ROOT / "src").glob("*.js"))}
        code = {name: [line for line in text.splitlines() if not line.startswith("//")] for name, text in sources.items()}
        # A send names the action in its payload; createProject classifies a lost select answer with the action's name
        # (trackingWriteUncertain("select_project",error), unit E3 Task 3.2) - that is no send.
        senders = [(name, line) for name, lines in code.items() for line in lines if 'action:"select_project"' in line]
        self.assertEqual([line.strip().split(")", 1)[0] for lines in code.values() for line in lines
                          if "select_project" in line and 'action:"select_project"' not in line],
                         ['else if(trackingWriteUncertain("select_project",error'])
        self.assertEqual([(name, line.split("{", 1)[0]) for name, line in senders],
                         [("60-projects.js", "async function selectProject(id,choice)")])
        select = declaration("selectProject")
        self.assertIn('{signal:choice});}catch(error){error.retired=choice.aborted&&!error.notEmitted;throw error;}'
                      'if(choice.aborted){delete result.tracking_live;result.retired=true;}return applyTrackingMutation(result);}',
                      select)
        # Each caller sends on the choice it begins with its own signal (the project page); "New project"
        # (unit E3) begins its choice with its run's signal when the sheet is confirmed with "activate now".
        calls = [line for lines in code.values() for line in lines if "selectProject(" in line
                 and not line.startswith("async function selectProject(")]
        self.assertEqual(len(calls), 2)
        create = [line for line in calls if "selectProject(id,choice)" in line]
        self.assertEqual(len(create), 1)
        self.assertIn("choice=activate&&projectChoice(run.signal)", declaration("createProject"))
        for line in calls:
            if line in create:
                continue
            self.assertEqual(len(re.findall(r"selectProject\((?:ctx\.)?project\.id,projectChoice\(signal\)\)", line)),
                             line.count("selectProject("), line[:80])
        self.assertIn("const run=projectChoiceRun=new AbortController(),stop=()=>run.abort(),options={signal:run.signal};"
                      'signal.addEventListener("abort",stop,options);addEventListener("pagehide",stop,options);',
                      declaration("projectChoice"))


WALKS = ROOT / "tests" / "storage_owner_walks.js"


@unittest.skipUnless(NODE, "Node unavailable")
class Walks(unittest.TestCase):
    # Seed and size of every walk set; a finding is replayed with: node tests/storage_owner_walks.js --seed <n> --runs 1 --tail 400
    SETS = (("plain", ["--runs", "300", "--steps", "80", "--seed", "1"]),
            ("late", ["--late", "--runs", "150", "--steps", "80", "--seed", "300001"]),
            ("restart", ["--focus", "restart", "--runs", "300", "--steps", "80", "--seed", "600001"]),
            # plan #116 E3: "New project", its sheet and the other senders of select_project around create and select.
            ("e3", ["--focus", "e3", "--runs", "300", "--steps", "80", "--seed", "400001"]),
            # #116 E4 fix round 4 (R-244): Current among live changes (active project, counts), restarts, storage runs, own
            # selections and Reload - C2 (no read after its end), C3 (never two route reads), C5 (the note exactly then).
            ("current", ["--focus", "current", "--runs", "300", "--steps", "80", "--seed", "700001"]))

    def test_seeded_walks_hold_every_invariant(self):
        for name, options in self.SETS:
            with self.subTest(walks=name):
                result = subprocess.run([NODE, str(WALKS), "--show", "1", *options], cwd=ROOT, capture_output=True, text=True, timeout=900)
                summary = json.loads(result.stdout.strip().splitlines()[-1]) if result.stdout.strip() else {}
                self.assertEqual(result.returncode, 0, result.stdout[-6000:] + result.stderr[-2000:])
                self.assertEqual(summary["bad"], 0, result.stdout[-6000:])
                self.assertEqual(summary["walks"], int(options[options.index("--runs") + 1]))
                self.assertGreater(summary["posts"], 0)
                if name != "e3":
                    self.assertGreater(sum(summary["outcomes"].values()), 0)
                if name == "e3":
                    # The e3 focus drops the storage entries: it counts selects instead of storage outcomes.
                    self.assertGreater(summary["selects"], 0, result.stdout[-2000:])
                    # late answers of retired create runs and ended choices are delivered and checked against I8
                    self.assertGreater(summary["lateCreates"], 0, result.stdout[-2000:])
                    self.assertGreater(summary["lateChoices"], 0, result.stdout[-2000:])
                if name == "current":
                    # Current really read its route and really showed the note.
                    self.assertGreater(summary["currentReads"], 0, result.stdout[-2000:])
                    self.assertGreater(summary["currentNotes"], 0, result.stdout[-2000:])
                if name == "late":
                    # --late holds an own reactivation answer until its run retired, so at these fixed counts late answers of
                    # retired runs are actually delivered and checked against I8 (finding 2 of the E0 review: 0 before).
                    self.assertGreater(summary["lateAnswers"], 0, result.stdout[-2000:])

    def test_the_current_walks_catch_a_missing_count_comparison(self):
        # R-244 (r3 P3): C5 judges every paint from the first one on and the counts as well - without the count comparison
        # (mutant curcounts) the same seeded Current walks turn red.
        options = dict(self.SETS)["current"]
        result = subprocess.run([NODE, str(WALKS), "--show", "1", *options, "--mutant", "curcounts"], cwd=ROOT,
                                capture_output=True, text=True, timeout=900)
        summary = json.loads(result.stdout.strip().splitlines()[-1])
        self.assertEqual(result.returncode, 1, result.stdout[-2000:] + result.stderr[-2000:])
        self.assertGreater(summary["bad"], 0)
        self.assertIn("C5 Current shows its list unmarked although it shows", result.stdout)


MUTANT_NAMES = ("page", "pagehide", "sent", "second", "catalogue", "unknownok", "busyfree", "loading", "spacing",
                 "inflight", "line", "late", "stall", "older", "restartguard", "activateowner", "selectdelta",
                 "retiredshown", "epoch", "selectpage", "createpage", "localrefusal", "createpagehide", "choicepagehide",
                 "stalecreate", "supersede", "curcounts", "curfailmark", "curfresh", "curreload", "curended", "restartowner")


@unittest.skipUnless(NODE, "Node unavailable")
class Mutants(unittest.TestCase):
    # Every rule of the owner broken once on purpose (tests/storage_owner_mutants.js): each edit must turn at least one
    # named scenario red, and the unmutated tree keeps every scenario green.
    def test_every_rule_broken_once_is_caught(self):
        source = "".join((ROOT / "src" / name).read_text(encoding="utf-8") for name in ("40-tracking-actions.js", "60-projects.js",
                                                                                 "70-project-detail.js", "82-restart-panel.js",
                                                                                 "95-stakeout.js"))
        listed = subprocess.run([NODE, "-e", "console.log(JSON.stringify(require('./tests/storage_owner_mutants').MUTANTS))"],
                                cwd=ROOT, capture_output=True, text=True, timeout=60, check=True)
        mutants = json.loads(listed.stdout)
        self.assertEqual(tuple(mutants), MUTANT_NAMES)
        self.assertTrue(all(report["ok"] for report in run_scenarios(*self.scenarios())), "the unmutated tree is green")
        for name in MUTANT_NAMES:
            with self.subTest(mutant=name):
                for before, after in mutants[name]["edits"]:
                    self.assertEqual(source.count(before), 1, "anchor of " + name)
                red = [report["id"] for report in run_scenarios(*self.scenarios(), mutant=name) if not report["ok"]]
                self.assertTrue(red, name + ": " + mutants[name]["breaks"] + " - no scenario failed")

    @staticmethod
    def scenarios():
        listed = subprocess.run([NODE, "-e", "console.log(JSON.stringify([...require('./tests/storage_owner_probe').SCENARIOS.keys()]))"],
                                cwd=ROOT, capture_output=True, text=True, timeout=60, check=True)
        return json.loads(listed.stdout)


if __name__ == "__main__":
    unittest.main()
