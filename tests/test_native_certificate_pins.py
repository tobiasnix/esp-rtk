# SPDX-License-Identifier: AGPL-3.0-only
"""The native visual certificate pins match the tree, and their refresh tool only writes on request."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools/refresh_native_pins.py"
PINS = "tests/acceptance/lib/visual-native-certificate-pins.json"
EXPLICIT = ("assets.py", "i18n-pl.json", "push.py", "ui.py", "web.py")
DEPENDENCIES = ("index.js", "package.json", "browsers.json", "lib/bootstrap.js", "lib/coreBundle.js", "lib/utilsBundle.js")


def run(*args, root=ROOT):
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return subprocess.run([sys.executable, str(TOOL), "--root", str(root), *args],
                          capture_output=True, text=True, timeout=60, env=environment)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


class NativeCertificatePins(unittest.TestCase):
    def test_native_certificate_pins_match_tree(self):
        # R-15: lanes never refresh native pins; the integrator does, after each reviewed merge.
        if os.environ.get("ESP_RTK_LANE") == "1":
            self.skipTest("ESP_RTK_LANE=1: native pins are refreshed by the integrator after the merge (R-15)")
        # A pinned file changed without `python3 tools/refresh_native_pins.py --write` in the same change.
        result = run("--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(json.loads((ROOT / PINS).read_text())), 271)

    def test_lane_mode_skips_only_with_the_exact_marker(self):
        source = Path(__file__).read_text()
        self.assertIn('os.environ.get("ESP_RTK_LANE") == "1"', source)
        self.assertIn("ESP_RTK_LANE=1", run("--help").stdout)



GIT_IDENTITY = dict(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                    GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")


class RefreshTool(unittest.TestCase):
    def git(self, root, *args):
        environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        environment.update(GIT_IDENTITY)
        return subprocess.run(["git", *args], cwd=root, check=True, env=environment, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, root, message="change"):
        self.git(root, "add", "-A")
        self.git(root, "commit", "-q", "--allow-empty", "-m", message)
        return self.git(root, "rev-parse", "HEAD")

    def tree(self, files, dependencies=True):
        directory = tempfile.TemporaryDirectory(prefix="esp-rtk-native-pins-")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name) / "repo"
        files = dict({name: name + "\n" for name in EXPLICIT}, **files)
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        self.package = Path(directory.name) / "playwright-core"
        for name in DEPENDENCIES:
            (self.package / name).parent.mkdir(parents=True, exist_ok=True)
            (self.package / name).write_text("dependency " + name + "\n")
        records = [{"path": name, "sha256": digest(text)} for name, text in sorted(files.items())]
        if dependencies:
            records += [{"path": "@playwright-core/" + name, "sha256": digest("dependency " + name + "\n")} for name in DEPENDENCIES]
        (root / PINS).parent.mkdir(parents=True, exist_ok=True)
        self.save(root, records)
        self.git(root, "init", "-q")
        self.commit(root, "fixture")
        return root

    def save(self, root, records):
        (root / PINS).write_text(json.dumps(records, indent=2) + "\n")

    def pins(self, root):
        return (root / PINS).read_text()

    def records(self, root):
        return json.loads(self.pins(root))

    def tool(self, root, *args):
        return run(*args, "--playwright-core", str(self.package), root=root)

    def test_check_passes_then_fails_after_an_unrefreshed_change(self):
        root = self.tree({"app.js": "one\n", "src/10-a.js": "two\n"})
        result = self.tool(root, "--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        (root / "src/10-a.js").write_text("changed\n")
        before = self.pins(root)
        result = self.tool(root, "--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("changed     src/10-a.js", result.stdout)
        self.assertEqual(self.pins(root), before)

    def test_default_mode_is_a_dry_run_that_refuses_to_write(self):
        root = self.tree({"app.js": "one\n"})
        (root / "app.js").write_text("two\n")
        before = self.pins(root)
        result = self.tool(root)
        self.assertEqual(result.returncode, 2)
        self.assertIn("--write", result.stderr)
        self.assertEqual(self.pins(root), before)

    def test_write_refreshes_only_changed_digests_and_keeps_the_format(self):
        root = self.tree({"app.js": "one\n", "src/10-a.js": "two\n", "src/20-b.js": "three\n"})
        (root / "src/10-a.js").write_text("changed\n")
        head = self.commit(root)
        result = self.tool(root, "--write")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("hashing the files of commit " + head, result.stdout)
        records = self.records(root)
        self.assertEqual(self.pins(root), json.dumps(records, indent=2) + "\n")
        by_path = {record["path"]: record["sha256"] for record in records}
        self.assertEqual(by_path["src/10-a.js"], digest("changed\n"))
        self.assertEqual(by_path["src/20-b.js"], digest("three\n"))
        self.assertEqual(self.tool(root, "--check").returncode, 0)

    def test_path_limited_write_refuses_other_changes(self):
        root = self.tree({"src/10-a.js": "a\n", "src/20-b.js": "b\n"})
        (root / "src/10-a.js").write_text("a2\n")
        (root / "src/20-b.js").write_text("b2\n")
        self.commit(root)
        before = self.pins(root)
        result = self.tool(root, "--write", "--path", "src/10-a.js")
        self.assertEqual(result.returncode, 1)
        self.assertIn("other pinned files changed", result.stderr)
        self.assertEqual(self.pins(root), before)
        self.assertEqual(self.tool(root, "--write", "--path", "src/10-a.js", "--path", "src/20-b.js").returncode, 0)
        self.assertEqual(self.tool(root, "--write", "--path", "src/30-unpinned.js").returncode, 1)

    def test_membership_addition_is_detected_and_added_by_write(self):
        root = self.tree({"src/10-a.js": "a\n"})
        (root / "src/20-new.js").write_text("new\n")
        self.commit(root)
        result = self.tool(root, "--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unpinned    src/20-new.js", result.stdout)
        self.assertEqual(self.tool(root, "--write").returncode, 0)
        self.assertIn({"path": "src/20-new.js", "sha256": digest("new\n")}, self.records(root))
        self.assertEqual(self.tool(root, "--check").returncode, 0)
        # Excluded and unrelated tracked files are not part of the closure.
        (root / "tests/gst_display_acceptance.js").write_text("x\n")
        (root / "README.md").write_text("x\n")
        self.commit(root)
        self.assertEqual(self.tool(root, "--check").returncode, 0)

    def test_untracked_and_ignored_additions_are_rejected(self):
        for ignored in (False, True):
            root = self.tree({"src/10-a.js": "a\n"})
            if ignored:
                (root / ".gitignore").write_text("src/20-stray.js\n")
                self.commit(root)
            (root / "src/20-stray.js").write_text("stray\n")
            result = self.tool(root, "--check")
            self.assertEqual(result.returncode, 1, ignored)
            self.assertIn("untracked   src/20-stray.js", result.stdout)
            before = self.pins(root)
            self.assertEqual(self.tool(root, "--write", "--allow-dirty").returncode, 1, ignored)
            self.assertEqual(self.pins(root), before)

    def test_membership_needs_a_git_checkout(self):
        root = self.tree({"src/10-a.js": "a\n"})
        for item in sorted((root / ".git").rglob("*"), reverse=True):
            item.unlink() if item.is_file() or item.is_symlink() else item.rmdir()
        (root / ".git").rmdir()
        result = self.tool(root, "--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("needs a Git checkout", result.stderr)

    def test_membership_removal_of_a_record_is_detected(self):
        root = self.tree({"src/10-a.js": "a\n", "src/20-b.js": "b\n"})
        self.save(root, [record for record in self.records(root) if record["path"] != "src/20-b.js"])
        result = self.tool(root, "--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unpinned    src/20-b.js", result.stdout)
        dependency = self.tree({"src/10-a.js": "a\n"})
        self.save(dependency, [record for record in self.records(dependency) if record["path"] != "@playwright-core/index.js"])
        self.assertIn("unpinned    @playwright-core/index.js", self.tool(dependency, "--check").stdout)
        self.assertEqual(self.tool(dependency, "--write", "--allow-dirty").returncode, 1)

    def test_removed_file_needs_a_committed_deletion_before_its_record_is_dropped(self):
        root = self.tree({"src/10-a.js": "a\n", "src/20-b.js": "b\n"})
        (root / "src/20-b.js").unlink()
        result = self.tool(root, "--check")
        self.assertEqual(result.returncode, 1)
        # Still tracked: an uncommitted deletion is a missing file, never a dropped record.
        self.assertIn("missing     src/20-b.js", result.stdout)
        before = self.pins(root)
        # An uncommitted deletion combined with a committed refresh is refused as a whole.
        (root / "src/10-a.js").write_text("a2\n")
        self.git(root, "add", "src/10-a.js")
        self.git(root, "commit", "-q", "-m", "refresh only a")
        for args in (("--write",), ("--write", "--allow-dirty")):
            dirty = self.tool(root, *args)
            self.assertEqual(dirty.returncode, 1, args)
            self.assertIn("expected files are missing: src/20-b.js", dirty.stderr)
            self.assertEqual(self.pins(root), before)
        self.commit(root, "delete b")
        self.assertIn("removed     src/20-b.js", self.tool(root, "--check").stdout)
        self.assertEqual(self.tool(root, "--write").returncode, 0)
        self.assertNotIn("src/20-b.js", self.pins(root))
        self.assertEqual(self.tool(root, "--check").returncode, 0)
        (root / "push.py").unlink()
        self.commit(root, "delete an explicit file")
        before = self.pins(root)
        self.assertEqual(self.tool(root, "--check").returncode, 1)
        self.assertEqual(self.tool(root, "--write").returncode, 1)
        self.assertEqual(self.pins(root), before)

    def test_substituted_record_is_detected(self):
        root = self.tree({"src/10-a.js": "a\n", "src/20-b.js": "b\n"})
        (root / "notes.txt").write_text("unrelated\n")
        self.commit(root)
        records = self.records(root)
        for record in records:
            if record["path"] == "src/20-b.js":
                record.update(path="notes.txt", sha256=digest("unrelated\n"))
        self.save(root, records)
        result = self.tool(root, "--check")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unexpected  notes.txt", result.stdout)
        self.assertIn("unpinned    src/20-b.js", result.stdout)
        before = self.pins(root)
        self.assertEqual(self.tool(root, "--write", "--allow-dirty").returncode, 1)
        self.assertEqual(self.pins(root), before)

    def test_traversal_absolute_and_symlink_escapes_are_rejected(self):
        for bad in ("../outside.js", "/etc/hostname", "src/../src/10-a.js", "src//10-a.js", "./app.js",
                    "@playwright-core/../escape.js"):
            root = self.tree({"src/10-a.js": "a\n", "app.js": "x\n"})
            (root.parent / "outside.js").write_text("outside\n")
            self.save(root, self.records(root) + [{"path": bad, "sha256": digest("outside\n")}])
            result = self.tool(root, "--check")
            self.assertEqual(result.returncode, 1, bad)
            self.assertIn("invalid", result.stdout, bad)
            self.assertEqual(self.tool(root, "--write", "--allow-dirty").returncode, 1, bad)
        # A recorded symlink and a newly discovered (tracked) symlink are both refused before hashing.
        for recorded in (True, False):
            root = self.tree({"src/10-a.js": "a\n"})
            (root.parent / "outside.js").write_text("outside\n")
            (root / "src/20-link.js").symlink_to(root.parent / "outside.js")
            self.commit(root)
            if recorded:
                self.save(root, self.records(root) + [{"path": "src/20-link.js", "sha256": digest("outside\n")}])
            result = self.tool(root, "--check")
            self.assertEqual(result.returncode, 1, recorded)
            self.assertIn("invalid     src/20-link.js", result.stdout)
            before = self.pins(root)
            self.assertEqual(self.tool(root, "--write", "--allow-dirty").returncode, 1, recorded)
            self.assertEqual(self.pins(root), before)

    def test_dependency_pins_are_verified_when_resolvable_and_never_rewritten(self):
        root = self.tree({"src/10-a.js": "a\n"})
        self.assertEqual(self.tool(root, "--check").returncode, 0)
        (self.package / "index.js").write_text("patched\n")
        self.assertEqual(self.tool(root, "--check").returncode, 1)
        before = self.pins(root)
        result = self.tool(root, "--write", "--allow-dirty")
        self.assertEqual(result.returncode, 1)
        self.assertIn("dependency pins differ", result.stderr)
        self.assertEqual(self.pins(root), before)
        missing = run("--check", "--require-dependencies", root=root)
        self.assertEqual(missing.returncode, 1)

    def test_noncanonical_pin_file_is_refused(self):
        root = self.tree({"src/10-a.js": "a\n"})
        (root / PINS).write_text(json.dumps(self.records(root)))
        self.assertEqual(self.tool(root, "--check").returncode, 1)

    def test_write_refuses_uncommitted_inputs_unless_allowed(self):
        root = self.tree({"src/10-a.js": "a\n"})
        (root / "src/10-a.js").write_text("a3 uncommitted\n")
        before = self.pins(root)
        dirty = self.tool(root, "--write")
        self.assertEqual(dirty.returncode, 1)
        self.assertIn("uncommitted changes in pinned inputs: src/10-a.js", dirty.stderr)
        self.assertEqual(self.pins(root), before)
        allowed = self.tool(root, "--write", "--allow-dirty")
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertIn("uncommitted changes (--allow-dirty)", allowed.stdout)


if __name__ == "__main__":
    unittest.main()
