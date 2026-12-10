# SPDX-License-Identifier: AGPL-3.0-only
"""Every project source file declares the AGPL SPDX identifier."""
from host_fakes import temporary_directory
import os
import shutil
import subprocess
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _is_git_checkout(repo=REPO):
    """True if `repo` has a .git entry, i.e. `git ls-files` will work.

    The entry is a directory in a normal clone and a file in a linked
    worktree. A release tarball (the export checkout after its files are
    extracted elsewhere, or any exported copy without its .git) has neither,
    so tests that shell out to git must not crash there.
    """
    return os.path.exists(os.path.join(repo, ".git"))


class TestGitCheckoutDetection(unittest.TestCase):
    def test_a_plain_directory_is_not_a_git_checkout(self):
        repo = temporary_directory(self, prefix="esp-rtk-nogit-")
        self.addCleanup(shutil.rmtree, repo, True)
        self.assertFalse(_is_git_checkout(repo))

    def test_a_directory_with_dot_git_is_a_git_checkout(self):
        repo = temporary_directory(self, prefix="esp-rtk-git-")
        self.addCleanup(shutil.rmtree, repo, True)
        os.makedirs(os.path.join(repo, ".git"))
        self.assertTrue(_is_git_checkout(repo))

    def test_a_worktree_with_a_dot_git_file_is_a_git_checkout(self):
        # A linked worktree has a .git *file* ("gitdir: ...") instead of a
        # directory; git ls-files works there just the same.
        repo = temporary_directory(self, prefix="esp-rtk-worktree-")
        self.addCleanup(shutil.rmtree, repo, True)
        with open(os.path.join(repo, ".git"), "w", encoding="utf-8") as handle:
            handle.write("gitdir: /elsewhere/.git/worktrees/sample\n")
        self.assertTrue(_is_git_checkout(repo))


class TestSpdxHeaders(unittest.TestCase):
    @unittest.skipUnless(_is_git_checkout(), "needs a git checkout")
    def test_active_project_sources_declare_agpl_spdx(self):
        root = REPO
        names = subprocess.check_output(
            ["git", "ls-files", "-z", "*.py", "*.js", "*.css", "*.sh", "tools/hooks/pre-push"],
            cwd=root).decode().split("\0")
        excluded = {"qr.js"}
        missing = []
        for name in filter(None, names):
            if name in excluded or name.startswith("backup/"):
                continue
            with open(os.path.join(root, name), encoding="utf-8") as fh:
                header = "".join(fh.readline() for _ in range(2))
            if "SPDX-License-Identifier: AGPL-3.0-only" not in header:
                missing.append(name)
        self.assertEqual(missing, [], "missing AGPL SPDX header")

    @unittest.skipUnless(_is_git_checkout(), "needs a git checkout")
    def test_executable_files_and_shebangs_agree(self):
        listing = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=REPO).decode()
        mismatches = []
        for entry in filter(None, listing.split("\0")):
            metadata, name = entry.split("\t", 1)
            mode = metadata.split()[0]
            with open(os.path.join(REPO, name), "rb") as source:
                shebang = source.readline().startswith(b"#!")
            if (mode == "100755") != shebang:
                mismatches.append(name)
        self.assertEqual(mismatches, [], "a shebang requires mode 100755; libraries have neither")


if __name__ == "__main__":
    unittest.main()
