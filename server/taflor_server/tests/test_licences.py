"""The wheel declares every licence of what it bundles (server/pyproject.toml): the licences
REUSE.toml gives the files under ``server/taflor_server/`` are in ``license`` and their texts in
``license-files``."""

import re
import tomllib
from pathlib import Path

from django.test import SimpleTestCase

REPOSITORY = Path(__file__).resolve().parents[3]


class WheelLicenceTests(SimpleTestCase):
    def test_the_bundled_licences_are_declared(self):
        reuse = tomllib.loads((REPOSITORY / "REUSE.toml").read_text(encoding="utf-8"))
        project = tomllib.loads(
            (REPOSITORY / "server" / "pyproject.toml").read_text(encoding="utf-8")
        )["project"]
        bundled = {"GPL-3.0-or-later"}
        for annotation in reuse["annotations"]:
            paths = annotation["path"]
            paths = [paths] if isinstance(paths, str) else paths
            if any(path.startswith("server/taflor_server/") for path in paths):
                bundled.update(
                    re.findall(
                        r"[A-Za-z0-9.+-]+", annotation["SPDX-License-Identifier"]
                    )
                )
        bundled -= {"AND", "OR", "WITH"}
        declared = set(re.findall(r"[A-Za-z0-9.+-]+", project["license"])) - {
            "AND",
            "OR",
        }
        self.assertLessEqual(bundled, declared)
        files = {Path(name).stem for name in project["license-files"]}
        self.assertLessEqual(bundled, files)
        for name in project["license-files"]:
            with self.subTest(name=name):
                self.assertTrue((REPOSITORY / name).is_file())
