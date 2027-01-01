"""scripts/check.sh node-packages: runs side by side in one checkout share the node packages.

``npm ci`` empties node_modules before it installs. A second run must not do that while the first
one's tests read the folder (TF-28), and a folder that isn't what the lock file installs must still
be replaced. A stand-in for npm counts its calls. Standard library only.
"""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

CHECK_SH = Path(__file__).resolve().parents[1] / "check.sh"
NPM = """#!/bin/sh
echo "$@" >>"$NPM_LOG"
rm -rf node_modules
sleep 0.3
mkdir -p node_modules/ajv
echo "module" >node_modules/ajv/index.js
"""


class NodePackagesTests(unittest.TestCase):
    def setUp(self):
        for tool in ("flock", "node"):
            if shutil.which(tool) is None:
                self.skipTest(f"{tool} is not installed")
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        base = Path(scratch.name)
        self.log = base / "npm.log"
        self.log.touch()
        (base / "bin").mkdir()
        npm = base / "bin" / "npm"
        npm.write_text(NPM)
        npm.chmod(0o755)
        self.dir = base / "a package"
        self.dir.mkdir()
        (self.dir / "package.json").write_text("{}")
        (self.dir / "package-lock.json").write_text("{}")
        self.module = self.dir / "node_modules" / "ajv" / "index.js"
        self.env = {
            **os.environ,
            "PATH": f"{base / 'bin'}:{os.environ['PATH']}",
            "NPM_LOG": str(self.log),
        }

    def start(self):
        return subprocess.Popen(
            ["bash", str(CHECK_SH), "node-packages", str(self.dir), "--ignore-scripts"],
            env=self.env,
        )

    def install(self):
        self.assertEqual(self.start().wait(), 0)
        self.assertEqual(self.module.read_text(), "module\n")

    def installs(self):
        return self.log.read_text().splitlines()

    def test_runs_side_by_side_install_once(self):
        runs = [self.start() for _ in range(4)]
        self.assertEqual([run.wait() for run in runs], [0] * 4)
        self.assertEqual(len(self.installs()), 1)
        self.assertIn("ci --ignore-scripts", self.installs()[0])

    def test_a_changed_folder_or_lock_file_installs_again(self):
        self.install()
        changes = (
            lambda: self.module.write_text("edited by hand\n"),
            lambda: self.module.unlink(),
            lambda: (self.module.parent / "extra.js").touch(),
            lambda: shutil.rmtree(self.dir / "node_modules"),
            lambda: (self.dir / "package-lock.json").write_text('{"new": 1}'),
            lambda: (self.dir / "package.json").write_text('{"new": 1}'),
        )
        for count, change in enumerate(changes, 2):
            with self.subTest(change=count):
                change()
                self.install()
                self.assertEqual(len(self.installs()), count)
                self.install()
                self.assertEqual(len(self.installs()), count)

    def test_a_failed_install_fails_and_leaves_no_stamp(self):
        (self.dir.parent / "bin" / "npm").write_text(
            "#!/bin/sh\nmkdir -p node_modules\nexit 1\n"
        )
        self.assertNotEqual(self.start().wait(), 0)
        self.assertFalse((self.dir / "node_modules" / ".taflor-check").exists())


if __name__ == "__main__":
    unittest.main()
