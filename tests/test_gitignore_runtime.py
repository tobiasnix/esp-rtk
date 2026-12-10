# SPDX-License-Identifier: AGPL-3.0-only
"""Keep firmware runtime ownership and Git's ignore contract in sync."""
import fnmatch
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from support import cfg
import cfg_factory
import field_diagnostics
import identity
import parallel_benchmark
import stakeout
import tracking

REPO = Path(__file__).resolve().parents[1]
START = "# Board runtime state, not source code. Checked against cfg_factory.runtime_paths."
END = "# End board runtime state."


def representative(pattern):
    path = pattern.replace("*", "00000001")
    return path + "nested/runtime.txt" if path.endswith("/") else path


def ignore_contract_errors(repo, text, inventory):
    """Check coverage with Git and reject unowned rules in the runtime block."""
    (repo / ".gitignore").write_text(text, encoding="utf-8")
    samples = {representative(pattern) for pattern, _reset, current in inventory if current}
    result = subprocess.run(["git", "check-ignore", "--no-index", "--stdin", "-z"],
                            input="\0".join(sorted(samples)) + "\0", cwd=repo,
                            text=True, capture_output=True, check=False)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr)
    ignored = set(result.stdout.rstrip("\0").split("\0"))
    missing = sorted(samples - ignored)
    block = text.split(START + "\n", 1)[1].split(END, 1)[0]
    rules = [line for line in block.splitlines() if line and not line.startswith("#")]
    unowned = [rule for rule in rules
               if not any(fnmatch.fnmatchcase(sample, rule + "*" if rule.endswith("/") else rule)
                          for sample in samples)]
    return missing, unowned


class TestRuntimeIgnoreContract(unittest.TestCase):
    def setUp(self):
        # Export gates supply their own index. Fixtures must never inherit it.
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        patch = mock.patch.dict(os.environ, environment, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        directory = tempfile.TemporaryDirectory(prefix="esp-rtk-runtime-ignore-")
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.text = (REPO / ".gitignore").read_text(encoding="utf-8")
        self.inventory = tuple(cfg_factory.runtime_paths())

    def test_all_current_owner_paths_are_ignored_and_no_runtime_rule_is_dead(self):
        self.assertEqual(ignore_contract_errors(self.repo, self.text, self.inventory), ([], []))
        self.assertFalse(any(line.startswith("tracking.jsonl") for line in self.text.splitlines()))

    def test_missing_rule_and_dead_rule_both_break_the_contract(self):
        text = self.text.replace("tracking.journal-history.json\n", "")
        missing, _unowned = ignore_contract_errors(self.repo, text, self.inventory)
        self.assertIn("tracking.journal-history.json", missing)
        text = self.text.replace(END, "dead-runtime-state.json\n" + END)
        _missing, unowned = ignore_contract_errors(self.repo, text, self.inventory)
        self.assertEqual(unowned, ["dead-runtime-state.json"])

    def test_actual_new_runtime_names_and_host_outputs_are_ignored(self):
        names = ("tracking.points-v1.jsonl.g00000001-0001.pjs",
                 "tracking.points-v1.jsonl.segments.json",
                 "tracking.points-v1.jsonl.recovered.json", "tracking.upload.ndjson",
                 "tracking.checkpoint.json.v4.tmp", "tracking.journal-history.json.tmp",
                 "tracking.reactivate.commit.json.tmp", "identity.json.previous",
                 "field-diagnostics.state.previous",
                 "tracking.reactivate.stage.points-v1.jsonl.g00000001-0001.pjs",
                 "tracking.reactivate-synthetic.checkpoint.json",
                 "tracking.archives/synthetic.ndjson", "stakeout.sets/project/progress.jsonl.tmp",
                 "stakeout.conflict-9/project/set.json", "parallel-benchmark-v15.result.json",
                 "config.apply.result.json", "bootcount.json.previous",
                 "test-results/result.txt", "app.js.tmp")
        (self.repo / ".gitignore").write_text(self.text, encoding="utf-8")
        result = subprocess.run(["git", "check-ignore", "--no-index", "--stdin"],
                                input="\n".join(names) + "\n", cwd=self.repo,
                                text=True, capture_output=True, check=True)
        self.assertEqual(set(result.stdout.splitlines()), set(names))
        self.assertEqual(subprocess.run(["git", "check-ignore", "--no-index",
                                        "tracking/__init__.py", "stakeout.py"],
                                       cwd=self.repo, capture_output=True).returncode, 1)

    def test_owner_paths_and_retention_flags_are_authoritative(self):
        records = {pattern: (reset, current) for pattern, reset, current in self.inventory}
        for name in (identity.IDENTITY_FILE, cfg.CONFIG["config_file"], cfg.BOOTCOUNT_FILE,
                     cfg.PLANNED_RESET_FILE, cfg.ERRORLOG_FILE, cfg.CONFIG_RESULT_FILE,
                     parallel_benchmark.CONFIG_PATH, parallel_benchmark.RESULT_PATH,
                     identity.IDENTITY_FILE + ".previous"):
            self.assertFalse(records[name][0], name)
        self.assertEqual(records[tracking.tracker.path + ".jsonl"], (True, False))
        self.assertTrue(records[tracking.tracker.point_store.quarantine_path][0])
        self.assertTrue(records[stakeout.store.root + "/"][0])
        self.assertTrue(records[field_diagnostics.recorder.prefix + ".state.previous"][0])
        with mock.patch.object(tracking.tracker, "archive_dir", "owned-archives"), \
                mock.patch.object(field_diagnostics.recorder, "prefix", "owned-recorder"):
            renamed = {pattern for pattern, reset, _current in cfg_factory.runtime_paths() if reset}
        self.assertIn("owned-archives/", renamed)
        self.assertIn("owned-recorder-*.jsonl", renamed)
        self.assertNotIn("field-diagnostics-*.jsonl", renamed)


if __name__ == "__main__":
    unittest.main()
