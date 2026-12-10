# SPDX-License-Identifier: AGPL-3.0-only
"""Tracked file enumeration keeps local captures out of host policy and CI."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from source_checks import repository_files
import test_language_policy as language


class TestRepositorySources(unittest.TestCase):
    def setUp(self):
        # Export gates supply their own index. Fixtures must never inherit it.
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        patch = mock.patch.dict(os.environ, environment, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        directory = tempfile.TemporaryDirectory(prefix="esp-rtk-sources-")
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)

    def write(self, name, text=""):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def tracked_checkout(self):
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.write("push.py", 'HOST_TOOLS = ("host.py",)\n')
        self.write("host.py", "value = 'sample'\n")
        self.write("state/__init__.py")
        self.write("src/10-sample.js", "const sample = 1;\n")
        self.write("with space.py", "value = 1\n")
        subprocess.run(["git", "add", "."], cwd=self.repo, check=True)
        # Syntax errors and policy hazards must never be read or compiled.
        for name in ("untracked.py", "backup/capture.py", "artifacts/capture.py",
                     ".worktrees/checkout/capture.py", ".superpowers/capture.py"):
            self.write(name, "# flug" + "schreiber\ndef invalid syntax\n")

    def test_index_is_shared_by_all_language_checks_and_host_registry(self):
        self.tracked_checkout()
        names = set(repository_files(str(self.repo)))
        self.assertEqual(names, {"push.py", "host.py", "state/__init__.py",
                                 "src/10-sample.js", "with space.py"})
        with mock.patch.object(language, "REPO", str(self.repo)):
            self.assertEqual({name for name, _path in language.repository_sources()}, names)
            self.assertEqual(language.host_source_names(), ["host.py"])
            policy = language.TestCanonicalNames()
            policy.test_removed_german_identifiers_do_not_return()
            policy.test_production_runtime_strings_are_not_german()
            policy.test_all_source_text_is_english()
            policy.test_host_identifier_components_are_english()
            policy.test_host_comments_and_runtime_words_are_english()

    def test_fixture_git_commands_do_not_mutate_an_inherited_index(self):
        self.tracked_checkout()
        index = self.repo / ".git/index"
        before = index.read_bytes()
        root = Path(__file__).resolve().parents[1]
        command = [sys.executable, "-m", "unittest",
                   "test_repository_sources.TestRepositorySources."
                   "test_index_is_shared_by_all_language_checks_and_host_registry"]
        subprocess.run(command, cwd=root / "tests", env=dict(os.environ, GIT_INDEX_FILE=str(index)),
                       capture_output=True, text=True, check=True)
        self.assertEqual(index.read_bytes(), before)

    def test_ci_compiles_only_tracked_python_and_handles_spaces(self):
        self.tracked_checkout()
        root = Path(__file__).resolve().parents[1]
        import yaml
        workflow = yaml.safe_load((root / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        command = next(step["run"] for step in workflow["jobs"]["verify"]["steps"]
                       if step.get("name") == "Compile Python")
        environment = dict(os.environ)
        environment.pop("PYTHONDONTWRITEBYTECODE", None)
        subprocess.run(["bash", "-o", "pipefail", "-c", command], cwd=self.repo,
                       env=environment, capture_output=True, text=True, check=True)
        bytecode = [path.relative_to(self.repo).as_posix() for path in self.repo.rglob("*.pyc")]
        self.assertEqual(len(bytecode), 4)
        self.assertFalse(any(name.startswith(("backup/", "artifacts/", ".worktrees/", ".superpowers/"))
                             for name in bytecode))
        self.assertFalse(any("untracked" in name for name in bytecode))

    def test_ci_checks_each_tracked_javascript_file_and_skips_local_captures(self):
        self.tracked_checkout()
        tracked = ("root.js", "src/10-sample.js", "tests/sample.js")
        for name in tracked:
            self.write(name, "const sample = 1;\n")
        subprocess.run(["git", "add", "--", *tracked], cwd=self.repo, check=True)
        for name in ("untracked.js", "backup/capture.js", "artifacts/capture.js",
                     ".worktrees/checkout/capture.js", ".superpowers/capture.js"):
            self.write(name, "const = ;\n")
        import yaml
        root = Path(__file__).resolve().parents[1]
        workflow = yaml.safe_load((root / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        command = next(step["run"] for step in workflow["jobs"]["verify"]["steps"]
                       if step.get("name") == "Check JavaScript syntax")
        subprocess.run(["bash", "-o", "pipefail", "-c", command], cwd=self.repo,
                       capture_output=True, text=True, check=True)
        for name in tracked:
            with self.subTest(name=name):
                self.write(name, "const = ;\n")
                result = subprocess.run(["bash", "-o", "pipefail", "-c", command],
                                        cwd=self.repo, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.write(name, "const sample = 1;\n")

    def test_source_archive_fallback_keeps_checks_usable(self):
        self.write("push.py", 'HOST_TOOLS = ("host.py",)\n')
        self.write("host.py", "value = 1\n")
        self.write("tracking/__init__.py")
        self.write("tests/test_sample.py")
        self.write("backup/capture.py", "def invalid syntax\n")
        self.write("artifacts/capture.py", "def invalid syntax\n")
        self.assertEqual(set(repository_files(str(self.repo))),
                         {"push.py", "host.py", "tracking/__init__.py", "tests/test_sample.py"})
        with mock.patch.object(language, "REPO", str(self.repo)):
            self.assertEqual(language.host_source_names(), ["host.py"])
            self.assertEqual(len(list(language.repository_sources())), 4)
            policy = language.TestCanonicalNames()
            policy.test_removed_german_identifiers_do_not_return()
            policy.test_production_runtime_strings_are_not_german()
            policy.test_all_source_text_is_english()


if __name__ == "__main__":
    unittest.main()
