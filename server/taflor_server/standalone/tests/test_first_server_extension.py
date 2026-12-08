"""The tutorial "Your first server extension" (docs/extending/first-server-extension.md) as a
test (SPEC §13.1): its shell blocks run as written, against the finished example in
docs/examples/extensions/clocks/ and docs/examples/plugins/clocks/, and then the clocks are used
at a table, as the game master and as a player.

``taflor extension install`` runs the real command and pipeline. uv and git are replaced by
``ExampleRunner``, which reads the example's ``pyproject.toml``, so nothing reaches the network.
The restart is the server's start: the example's app is imported from its folder, checked as
``extensions.load`` checks it, and its ``ready()`` registers what it has.

The zip block runs in bash and needs ``zip``, as in test_first_plugin.
"""

import importlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings

from taflor_server import api, bundled, extensions, registry
from taflor_server.models import Table, TableObject
from taflor_server.standalone import operator
from taflor_server.standalone.ext_install import lockfile
from taflor_server.standalone.management.commands import extension as extension_command
from taflor_server.standalone.tests.test_extension_install import FakeRunner
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.test_installs_services import standalone
from taflor_server.tests.utils import create_table_world

ROOT = Path(__file__).resolve().parents[4]
PAGE = ROOT / "docs" / "extending" / "first-server-extension.md"
EXTENSION = ROOT / "docs" / "examples" / "extensions" / "clocks"
PLUGIN = ROOT / "docs" / "examples" / "plugins" / "clocks"
BLOCK = re.compile(r"^```sh\n(.*?)^```", re.MULTILINE | re.DOTALL)
KIND = "clocks:clock"


def shell_blocks():
    """The page's ``sh`` blocks, in order, each as its lines."""
    return [block.strip().splitlines() for block in BLOCK.findall(PAGE.read_text())]


def pyproject():
    return tomllib.loads((EXTENSION / "pyproject.toml").read_text())


class ExampleRunner(FakeRunner):
    """``FakeRunner`` with the example's package as its ``pyproject.toml`` describes it: a
    folder with that file builds its wheel."""

    def __init__(self):
        project = pyproject()["project"]
        (app,) = project["entry-points"]["taflor.extensions"].values()
        super().__init__(
            {
                project["name"]: {
                    "version": project["version"],
                    "requires": project["dependencies"],
                    "app": app,
                },
                "setuptools": {"version": "80.0.0"},
            }
        )

    def build_wheel(self, folder, out_dir, build_constraints):
        name = tomllib.loads((Path(folder) / "pyproject.toml").read_text())["project"][
            "name"
        ]
        version = self.packages[name]["version"]
        self.calls.append(("build", name, build_constraints))
        wheel = Path(out_dir) / f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
        wheel.write_bytes(f"{name} {version}".encode())


class TheExampleTests(TestCase):
    """The two halves fit each other, as the page says."""

    def test_the_plugin_and_the_extension_describe_the_same_kind(self):
        sys.path.insert(0, str(EXTENSION))
        self.addCleanup(sys.path.remove, str(EXTENSION))
        clocks = importlib.import_module("clocks_table.clocks")
        manifest = json.loads((PLUGIN / "table-plugin.json").read_text())
        kind = dict(manifest["contributes"]["objectKinds"]["clock"])
        schema = json.loads((PLUGIN / kind.pop("dataSchema")).read_text())
        self.assertEqual(kind, clocks.SPEC)
        self.assertEqual(schema, clocks.SCHEMA)
        self.assertEqual(clocks.KIND, f"{manifest['id']}:clock")

    def test_the_descriptor_and_the_package_agree(self):
        sys.path.insert(0, str(EXTENSION))
        self.addCleanup(sys.path.remove, str(EXTENSION))
        apps = importlib.import_module("clocks_table.apps")
        descriptor = apps.ClocksConfig.table_extension
        project = pyproject()["project"]
        self.assertEqual(descriptor["version"], project["version"])
        manifest = json.loads((PLUGIN / "table-plugin.json").read_text())
        self.assertEqual(descriptor["plugin"], manifest["id"])
        self.assertEqual(
            manifest["requires"],
            [
                {
                    "id": descriptor["id"],
                    "version": "^1.0",
                    "type": "server-extension",
                    "reason": "creates and fills the clocks on the server",
                }
            ],
        )


@override_settings(TABLE_PLUGINS=standalone())
class FirstServerExtensionTutorialTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.data = self.work / "data"
        self.data.mkdir()
        self.enterContext(override_settings(TABLE_DATA_DIR=self.data, TAFLOR_CONFIG=""))
        operator.reset()
        self.addCleanup(operator.reset)
        path = list(sys.path)
        self.addCleanup(sys.path.__setitem__, slice(None), path)
        self.addCleanup(setattr, lockfile, "_used", None)
        self.runner = ExampleRunner()
        self.enterContext(
            mock.patch.object(extension_command.Command, "runner", self.runner)
        )
        # The reader's folders: the finished examples, the plugin's tests included.
        self.extension_folder = self.work / "src" / "clocks"
        shutil.copytree(EXTENSION, self.extension_folder)
        self.plugin_folder = self.work / "clocks"
        shutil.copytree(PLUGIN, self.plugin_folder)
        self.extension_block, self.plugin_block = shell_blocks()

    def taflor(self, line, **values):
        """One ``taflor …`` line of the page, with its placeholders filled in. Returns what it
        printed."""
        for placeholder, value in values.items():
            line = line.replace(placeholder, value)
        command, *args = shlex.split(line)
        self.assertEqual(command, "taflor", line)
        out = io.StringIO()
        with mock.patch("builtins.input", return_value="y"):
            stdin = io.StringIO()
            stdin.isatty = lambda: True
            with mock.patch("sys.stdin", stdin):
                call_command(*args, stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def install_extension(self):
        (line,) = self.extension_block
        return self.taflor(line, **{"/path/to/clocks": str(self.extension_folder)})

    def start(self):
        """The start after the restart: the app loads from the installed package (here: the
        example's folder), is checked and registers its parts."""
        sys.path.insert(0, str(EXTENSION))
        module = importlib.import_module("clocks_table")
        config = importlib.import_module("clocks_table.apps").ClocksConfig(
            "clocks_table", module
        )
        extension = extensions.check(config, taken=set(bundled.plugin_ids()))
        self.assertEqual((extension.status, extension.reasons), (extensions.ACTIVE, []))
        self.enterContext(
            mock.patch.object(
                extensions, "_extensions", [*extensions.all_extensions(), extension]
            )
        )
        self.addCleanup(registry.drop, "clocks")
        config.ready()

    def run_zip(self):
        if shutil.which("zip") is None:
            if os.environ.get("CI"):
                self.fail("CI needs zip for the tutorial's zip block")
            self.skipTest("zip isn't installed")
        subprocess.run(
            ["bash", "-euc", self.plugin_block[0]],
            cwd=self.work,
            check=True,
            capture_output=True,
        )
        return self.work / "clocks.zip"

    def install_plugin(self):
        archive = self.run_zip()
        install, enable = self.plugin_block[1:]
        out = self.taflor(install, **{"clocks.zip": str(archive)})
        self.taflor(enable, **{"<game key>": self.game.key})
        return out

    def test_the_install_as_the_page_says(self):
        out = self.install_extension()
        # "It prints Installed taflor-clocks 1.0.0 as clocks_table."
        self.assertIn("Installed taflor-clocks 1.0.0 as clocks_table.", out)
        entry = lockfile.read_lock(self.data)["extensions"]["clocks_table"]
        self.assertEqual(
            (entry["distribution"], entry["version"], entry["status"]),
            ("taflor-clocks", "1.0.0", lockfile.INSTALLED),
        )
        # Taflor's own package is on the server already: the install leaves it out.
        self.assertEqual(entry.get("requirements", []), [])
        (build,) = self.runner.names("build")
        self.assertEqual(build[1], "taflor-clocks")

    def test_the_plugin_needs_the_extension_after_the_restart(self):
        self.install_extension()
        archive = self.run_zip()
        install, enable = self.plugin_block[1:]
        out = self.taflor(install, **{"clocks.zip": str(archive)})
        # "The review shows the tier T3 module ... and lists the requirement and the
        # permission."
        self.assertIn("clocks 1.0.0 (module, T3)", out)
        self.assertIn("requires:    clocks ^1.0", out)
        self.assertIn("permission:  messages", out)
        # "A game can switch it on only while the server runs the extension clocks 1.x."
        with self.assertRaisesMessage(
            CommandError, "clocks needs the server extension clocks."
        ):
            self.taflor(enable, **{"<game key>": self.game.key})
        self.start()
        self.taflor(enable, **{"<game key>": self.game.key})

    def started_with_both(self):
        self.install_extension()
        self.start()
        self.install_plugin()
        gm, player = self.join(self.gm), self.join(self.player)
        gm.receive_all()
        player.receive_all()
        return gm, player

    def send(self, socket, message_type, request, **payload):
        socket.send_json_to(
            {"type": message_type, "payload": payload, "request": request}
        )
        messages = socket.receive_all()
        done = [m for m in messages if m.get("request") == request]
        self.assertEqual(len(done), 1, messages)
        return done[0]

    def upserted(self, socket):
        return [
            m["object"] for m in socket.receive_all() if m["type"] == "object.upserted"
        ]

    def test_at_the_table_as_game_master_and_as_player(self):
        gm, player = self.started_with_both()
        # "choose Add a clock with 6 segments": centred where the game master clicked.
        done = self.send(gm, "x.clocks.add", "a1", x=300, y=200, segments=6)
        self.assertEqual(done["type"], "message.done", done)
        clock_id = done["reply"]["id"]
        (seen,) = self.upserted(player)
        self.assertEqual(
            (seen["id"], seen["kind"], seen["x"], seen["y"], seen["data"]),
            (clock_id, KIND, 252, 152, {"segments": 6, "filled": 0}),
        )
        # "choose Fill a segment: the first segment turns red, at your table and at your
        # players'."
        for request, filled in (("f1", 1), ("f2", 2)):
            done = self.send(gm, "x.clocks.tick", request, id=clock_id, by=1)
            self.assertEqual(done["reply"], {"filled": filled})
        self.assertEqual(
            [obj["data"]["filled"] for obj in self.upserted(player)], [1, 2]
        )
        # "Clear a segment takes it back." "it takes the table's lock first".
        with mock.patch.object(api, "table_lock", wraps=api.table_lock) as lock:
            done = self.send(gm, "x.clocks.tick", "c1", id=clock_id, by=-1)
        self.assertEqual(done["reply"], {"filled": 1})
        self.assertEqual(lock.call_args_list[0].args[0].pk, self.table.pk)
        # "Players see the clocks and every change": they can't send the commands.
        player.receive_all()
        refused = self.send(player, "x.clocks.tick", "p1", id=clock_id, by=1)
        self.assertEqual(refused["code"], "role.denied")
        refused = self.send(player, "x.clocks.add", "p2", x=0, y=0, segments=4)
        self.assertEqual(refused["code"], "role.denied")
        self.assertEqual(TableObject.objects.get(pk=clock_id).data["filled"], 1)

    def test_the_refusals(self):
        gm, _player = self.started_with_both()
        clock_id = self.send(gm, "x.clocks.add", "a1", x=0, y=0, segments=4)["reply"][
            "id"
        ]
        self.assertEqual(
            self.send(gm, "x.clocks.tick", "e1", id=clock_id, by=-1)["code"],
            "x.clocks.empty",
        )
        for request in ("f1", "f2", "f3", "f4"):
            self.send(gm, "x.clocks.tick", request, id=clock_id, by=1)
        self.assertEqual(
            self.send(gm, "x.clocks.tick", "f5", id=clock_id, by=1)["code"],
            "x.clocks.full",
        )
        self.assertEqual(
            self.send(gm, "x.clocks.add", "a2", x=0, y=0, segments=5)["code"],
            "payload.invalid",
        )
        # "clean ... a clock never has more segments filled than it has segments", whoever
        # changes it.
        with self.assertRaises(api.ProtocolError) as refused:
            api.update_object(
                Table.objects.get(pk=self.table.pk),
                clock_id,
                {"data": {"segments": 4, "filled": 5}},
            )
        self.assertEqual(refused.exception.code, "x.clocks.overfilled")
        # A wrong type is the schema's refusal: clean never compares a text with a number.
        for data in ({"filled": "lots"}, {"segments": None}):
            with self.assertRaisesMessage(api.ProtocolError, "doesn't match"):
                api.update_object(
                    Table.objects.get(pk=self.table.pk), clock_id, {"data": data}
                )
        token = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_NOTE, x=0, y=0, width=10, height=10
        )
        self.assertEqual(
            self.send(gm, "x.clocks.tick", "n1", id=str(token.pk), by=1)["code"],
            "x.clocks.no-clock",
        )
