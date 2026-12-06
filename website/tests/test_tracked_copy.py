"""scripts/check.sh tracked-copy: the website unit builds from what git tracks.

The website build copies whole directories (the demo takes the table client and the plugins with
``cp -R``). Run on the checkout itself, an empty directory or an untracked file only that checkout
has can make it pass where a clean checkout fails, as an empty ``static/table/fonts/`` did
(S4-F10). The check therefore builds from ``tracked-copy``: the tracked files as they are in the
working tree, nothing git doesn't see. Standard library only, like the other website tests.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

CHECK_SH = Path(__file__).resolve().parents[2] / "scripts" / "check.sh"


def git(repo, *args):
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "check",
        "GIT_AUTHOR_EMAIL": "check@example.org",
        "GIT_COMMITTER_NAME": "check",
        "GIT_COMMITTER_EMAIL": "check@example.org",
    }
    subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
    )


class TrackedCopyTests(unittest.TestCase):
    def setUp(self):
        if shutil.which("git") is None:
            self.skipTest("git is not installed")
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name) / "repo"
        self.out = Path(scratch.name) / "out"
        (self.repo / "scripts").mkdir(parents=True)
        shutil.copy2(CHECK_SH, self.repo / "scripts" / "check.sh")
        files = {
            "client/js/table.js": "committed\n",
            "client/fonts/OFL.txt": "a font's licence\n",
            "client/gone.js": "deleted in the working tree\n",
            ".gitignore": "dist/\n*.pyc\n",
            "with space/a file.txt": "spaces\n",
        }
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        git(self.repo, "init", "-q")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "start")

    def copy(self):
        subprocess.run(
            ["bash", str(self.repo / "scripts" / "check.sh"), "tracked-copy", self.out],
            check=True,
            capture_output=True,
        )
        return sorted(
            str(path.relative_to(self.out))
            for path in self.out.rglob("*")
            if path.is_file() or not any(path.iterdir())
        )

    def test_tracked_files_as_they_are_in_the_working_tree(self):
        (self.repo / "client/js/table.js").write_text("changed, not committed\n")
        (self.repo / "client/js/new.js").write_text("staged\n")
        git(self.repo, "add", "client/js/new.js")
        (self.repo / "client/gone.js").unlink()
        copied = self.copy()
        self.assertEqual(
            copied,
            [
                ".gitignore",
                "client/fonts/OFL.txt",
                "client/js/new.js",
                "client/js/table.js",
                "scripts/check.sh",
                "with space/a file.txt",
            ],
        )
        self.assertEqual(
            (self.out / "client/js/table.js").read_text(), "changed, not committed\n"
        )

    def test_what_git_does_not_see_stays_behind(self):
        # The case of S4-F10: a directory git no longer tracks, left empty in one checkout.
        (self.repo / "client/fonts/OFL.txt").unlink()
        git(self.repo, "rm", "-q", "--cached", "client/fonts/OFL.txt")
        (self.repo / "client/empty").mkdir()
        (self.repo / "client/js/untracked.js").write_text("not added\n")
        (self.repo / "dist").mkdir()
        (self.repo / "dist/index.html").write_text("ignored build output\n")
        (self.repo / "client/js/cache.pyc").write_text("ignored\n")
        copied = self.copy()
        self.assertFalse((self.out / "client/fonts").exists())
        self.assertNotIn("client/empty", copied)
        self.assertNotIn("client/js/untracked.js", copied)
        self.assertNotIn("dist/index.html", copied)
        self.assertNotIn("client/js/cache.pyc", copied)
        # So a build step that copies the directory fails, as on a clean checkout.
        build = subprocess.run(
            ["cp", "-R", "client/fonts", str(self.out / "dist-fonts")],
            cwd=self.out,
            capture_output=True,
        )
        self.assertNotEqual(build.returncode, 0)

    def test_outside_a_git_checkout_it_refuses(self):
        plain = self.out.parent / "plain"
        (plain / "scripts").mkdir(parents=True)
        shutil.copy2(CHECK_SH, plain / "scripts" / "check.sh")
        result = subprocess.run(
            ["bash", str(plain / "scripts" / "check.sh"), "tracked-copy", self.out],
            capture_output=True,
            text=True,
            env={**os.environ, "GIT_CEILING_DIRECTORIES": str(plain.parent)},
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no git checkout", result.stderr)


if __name__ == "__main__":
    unittest.main()
