"""The app uses the core's public surface only, as a host of an integrator
would, so the integration guide can show its code."""

import ast
from pathlib import Path

from django.test import SimpleTestCase

import taflor_server.standalone.characters as app

#: Of the core: the API, the host interface, the models as foreign key targets
#: and the declarative dice, which the characters' dice extend (``dice.py``).
#: Of the standalone host: anything, an integrator has their own.
ALLOWED = (
    "taflor_server.api",
    "taflor_server.dice_spec",
    "taflor_server.host",
    "taflor_server.models",
)


class ImportTests(SimpleTestCase):
    def test_only_the_public_surface_of_the_core(self):
        root = Path(app.__file__).parent
        for path in sorted(root.glob("*.py")):
            tree = ast.parse(path.read_text())
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                    if node.module == "taflor_server":
                        names = [f"taflor_server.{alias.name}" for alias in node.names]
                elif isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                else:
                    continue
                for name in names:
                    if not name.startswith("taflor_server"):
                        continue
                    with self.subTest(file=path.name, module=name):
                        self.assertTrue(
                            name in ALLOWED
                            or name.startswith("taflor_server.standalone"),
                            name,
                        )
