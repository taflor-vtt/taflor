"""The bundled plugins (``bundled``, SPEC §3.1, §7.4, §7.16, decisions D1 and
D2): discovery, checks, load order, the lock in ``state.plugins``, the
finder that serves them and the check that a host lists it."""

import base64
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.contrib.staticfiles import finders
from django.core.exceptions import SuspiciousFileOperation
from django.test import SimpleTestCase, TestCase, override_settings

from taflor_server import bundled, table_settings
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "plugins"


def fixture_bundle():
    return bundled.discover(FIXTURES)


#: A plugin's sources by the bundle format's test vector (design S5 "Bundle
#: format", pinned in scripts/bundle/tests/ too).
SOURCES_VECTOR = (
    {
        "main.js": 'import { x } from "./lib/x.js";\n',
        "lib/x.js": "export const x = 1;\n",
        "table-plugin.json": '{"id": "demo"}\n',
        "labels/en.json": "{}\n",
    },
    "792e4ffc1696758b78c74d79301564adec0a31bbd09d1d3f971badfda860b2c9",
)


def write_bundle(folder, modules, *, entry="main.js", **meta):
    """A bundle in ``folder/_bundle/`` as scripts/bundle writes it (format 1):
    ``modules`` ``{name: text}`` with a source map each, and ``bundle.json``
    for the current sources; ``meta`` overrides its fields."""
    directory = folder / bundled.BUNDLE_DIR
    directory.mkdir(exist_ok=True)
    for name, text in modules.items():
        (directory / name).parent.mkdir(parents=True, exist_ok=True)
        (directory / name).write_text(text)
        (directory / f"{name}.map").write_text('{"version": 3, "sources": []}\n')
    files = sorted([*modules, *(f"{name}.map" for name in modules)])
    sources = bundled.sources_digest(bundled.source_files(folder))
    meta = {
        "format": 1,
        "plugin": folder.name,
        "entry": entry,
        "sources": sources,
        "bundler": "esbuild@0.28.2",
        "files": files,
        **meta,
    }
    (directory / "bundle.json").write_text(json.dumps(meta, indent=2) + "\n")


#: fixture-base's bundle: its entry imports a chunk statically (preloaded)
#: and one dynamically (lazy), and leaves @taflor/api external.
BASE_BUNDLE = {
    "main.js": (
        # The banner's licence line, split so that REUSE doesn't read it.
        "// SPDX-"
        "License-Identifier: MPL-2.0\n"
        'import "@taflor/api";\n'
        'import { x } from "./chunk-static.js";\n'
        'export default { activate() { return import("./chunk-lazy.js").then(() => x); } };\n'
        "//# sourceMappingURL=main.js.map\n"
    ),
    "chunk-static.js": "export const x = 1;\n",
    "chunk-lazy.js": "export const y = 2;\n",
}

#: fixture-user's bundle imports fixture-base through its entry's name.
USER_BUNDLE = {
    "main.js": (
        'import base from "@plugin/fixture-base/main.js";\n'
        "export default { activate() { return base; } };\n"
    ),
}


def plugins_with_bundles(test):
    """A copy of the fixture plugins in which fixture-base (with a module
    ``lib/x.js``) and fixture-user (a second code plugin, which imports
    fixture-base's entry) have fresh bundles."""
    directory = tempfile.TemporaryDirectory()
    test.addCleanup(directory.cleanup)
    root = Path(directory.name) / "plugins"
    shutil.copytree(FIXTURES, root)
    base = root / "fixture-base"
    (base / "lib").mkdir()
    (base / "lib" / "x.js").write_text("export const x = 1;\n")
    (base / "main.js").write_text(
        'import "@taflor/api";\nimport { x } from "./lib/x.js";\n'
        "export default { activate() { return x; } };\n"
    )
    user = root / "fixture-user"
    user.mkdir()
    (user / "table-plugin.json").write_text(
        json.dumps(manifest("fixture-user", kind="client", api="^1.0", entry="main.js"))
    )
    (user / "main.js").write_text(USER_BUNDLE["main.js"])
    write_bundle(base, BASE_BUNDLE)
    write_bundle(user, USER_BUNDLE)
    return root


class FixtureBundleTests(SimpleTestCase):
    def setUp(self):
        self.bundle = fixture_bundle()

    def test_load_order(self):
        # Kind order alone puts the skin before the content plugin; its
        # loadAfter (a plugin that is not bundled is ignored) turns that round.
        self.assertEqual(
            self.bundle.plugin_ids(),
            ("fixture-base", "fixture-content", "fixture-skin"),
        )

    def test_lock(self):
        base, content, skin = self.bundle.lock()
        entry = (FIXTURES / "fixture-base" / "main.js").read_bytes()
        digest = base64.b64encode(hashlib.sha384(entry).digest()).decode()
        version = self.bundle.page_entries()[0]["asset_version"]
        self.assertRegex(version, r"^[0-9a-f]{12}$")
        self.assertEqual(
            base,
            {
                "id": "fixture-base",
                "version": "1.2.0",
                "url": f"/static/table/plugins/fixture-base/main.js?v={version}",
                "integrity": f"sha384-{digest}",
                "settings": {},
            },
        )
        self.assertEqual(
            content,
            {
                "id": "fixture-content",
                "version": "0.1.0",
                "url": None,
                "integrity": None,
                "settings": {},
            },
        )
        self.assertEqual(skin["id"], "fixture-skin")

    def test_page_entries_carry_the_manifest_fields_the_loader_reads(self):
        base, content, skin = self.bundle.page_entries()
        self.assertEqual(
            {
                key: value
                for key, value in base.items()
                if key not in ("manifest", "asset_version")
            },
            self.bundle.lock()[0],
        )
        # Every plugin has its own asset version, with or without code.
        self.assertEqual(
            len({entry["asset_version"] for entry in (base, content, skin)}), 3
        )
        self.assertEqual(
            base["manifest"],
            {
                "kind": "client",
                "contributes": {
                    "tableEffects": ["calm"],
                    "objectKinds": {
                        "lantern": {
                            "dataSchema": "kinds/lantern.json",
                            "layer": "objects",
                        }
                    },
                },
            },
        )
        self.assertEqual(
            content["manifest"]["requires"], [{"id": "fixture-base", "version": "^1.0"}]
        )
        # Nothing else of the manifest: no title, no loadAfter, no bundled claim.
        self.assertEqual(
            skin["manifest"],
            {
                "kind": "skin",
                "contributes": {"skins": {"names": ["harbour"], "data": "skins.json"}},
            },
        )

    def test_contributions(self):
        self.assertEqual(
            self.bundle.ids("tableEffects"),
            ("fixture-base:calm", "fixture-content:drift"),
        )
        self.assertEqual(
            self.bundle.ids("clothPatterns"),
            ("fixture-content:weave", "fixture-content:felt"),
        )
        self.assertEqual(self.bundle.ids("props"), ())
        self.assertEqual(
            self.bundle.kinds(),
            {
                "fixture-base:lantern": {
                    "plugin": "fixture-base",
                    "dataSchema": "kinds/lantern.json",
                    "layer": "objects",
                }
            },
        )

    def test_the_module_reads_the_bundled_folder(self):
        self.assertEqual(bundled.PLUGINS_DIR.name, "plugins")
        with bundled.using(bundled.discover(bundled.PLUGINS_DIR)):
            # The base plugins of SPEC §7.16 (row 1: the table effects, row 2: the
            # first content plugin, row 3: the dice skins and effects, row 4: the
            # markers, data and CSS, row 5: the paths, row 6: the procedural props,
            # row 7: the standard dice system, row 8: the dice placed on the table).
            for plugin_id in (
                "dice",
                "effects-magic",
                "effects-water",
                "effects-weather",
                "effects-wonders",
                "cloth-patterns",
                "dice-skins",
                "dice-effects",
                "standard",
                "markers",
                "paths",
                "props-basic",
            ):
                self.assertIn(plugin_id, bundled.plugin_ids())
            # A dice system's id is its plugin's (``Game.system``): standard is a
            # system with the plain declarative spec and no code (SPEC §8.5).
            standard = bundled.discover(bundled.PLUGINS_DIR).by_id["standard"]
            self.assertEqual(
                (standard.kind, standard.manifest["dice"], standard.integrity),
                ("system", {}, None),
            )
            self.assertEqual(standard.contributions("diceSystems"), ())
            plugin, pin = bundled.data("markerStyles")["markers:pin"]
            self.assertEqual((plugin, pin["group"]), ("markers", "marker-position"))
            self.assertEqual(
                [entry["id"] for entry in bundled.lock()], list(bundled.plugin_ids())
            )
        with bundled.using(self.bundle):
            self.assertEqual(
                bundled.ids("tableEffects"),
                ("fixture-base:calm", "fixture-content:drift"),
            )
            self.assertEqual(set(bundled.kinds()), {"fixture-base:lantern"})
            # A kind's data is checked against its dataSchema (§7.7, D17).
            validator = bundled.data_validator("fixture-base:lantern")
            self.assertEqual(
                validator.schema,
                json.loads(
                    (FIXTURES / "fixture-base" / "kinds" / "lantern.json").read_text()
                ),
            )
            with self.assertRaises(KeyError):
                bundled.data_validator("unknown")

    def test_the_offline_pages_load_every_bundled_plugin_in_load_order(self):
        # plugins/offline.js OFFLINE_PLUGIN_IDS: dev.html and the website demo (whose build
        # copies these folders) load them without a page config.
        source = (
            Path(finders.find("table/js/plugins/offline.js"))
            .read_text(encoding="utf-8")
            .split("OFFLINE_PLUGIN_IDS = Object.freeze([", 1)[1]
            .split("]);", 1)[0]
        )
        offline = tuple(json.loads(f"[{source.rstrip().rstrip(',')}]"))
        with bundled.using(bundled.discover(bundled.PLUGINS_DIR)):
            self.assertEqual(offline, bundled.plugin_ids())

    def test_every_plugin_stores_its_ids_prefixed(self):
        # N1: base plugins too; the page config needs no flag for it.
        with bundled.using(bundled.discover(bundled.PLUGINS_DIR)):
            for entry in bundled.page_entries():
                self.assertNotIn("namespaced", entry)
            self.assertIn("sea-pack:porthole", bundled.ids("tokenFrames"))
            self.assertIn("sea-pack:porthole", bundled.ids("imageFrames"))
            self.assertIn("token-frames:vine", bundled.ids("tokenFrames"))
            self.assertNotIn("porthole", bundled.ids("tokenFrames"))
            self.assertNotIn("vine", bundled.ids("tokenFrames"))
            self.assertIn("markers:marker", bundled.kinds())
            self.assertNotIn("marker", bundled.kinds())


def manifest(plugin_id, **fields):
    return {
        "manifestVersion": 2,
        "id": plugin_id,
        "version": "1.0.0",
        "kind": "content",
        "title": {"en": plugin_id},
        **fields,
    }


@override_settings(DEBUG=False, TAFLOR_PLUGIN_BUNDLES="auto", STATIC_URL="/static/")
class PluginBundleTests(SimpleTestCase):
    """A bundled plugin runs its pre-built bundle (``_bundle/``) where it is
    fresh and bundles are on, else its sources (design S5, option A)."""

    def setUp(self):
        self.root = plugins_with_bundles(self)
        self.base = self.root / "fixture-base"

    def lock(self):
        with bundled.using(bundled.discover(self.root)) as bundle:
            return {entry["id"]: entry for entry in bundle.page_entries()}

    def assert_runs_sources(self, why_not):
        plugin = bundled.discover(self.root).by_id["fixture-base"]
        self.assertEqual(bundled.bundle_of(plugin), (None, why_not))
        entry = self.lock()["fixture-base"]
        self.assertEqual(
            entry["url"],
            f"/static/table/plugins/fixture-base/main.js?v={entry['asset_version']}",
        )
        main = (self.base / "main.js").read_bytes()
        self.assertEqual(entry["integrity"], bundled.integrity_of_bytes(main))

    def test_the_sources_hash_is_the_formats(self):
        files, digest = SOURCES_VECTOR
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for name, text in files.items():
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_text(text)
            # Not sources: the bundle, the plugin's tests, Python's caches.
            for name in ("_bundle/main.js", "tests/test_main.mjs", "lib/__pycache__/x"):
                (folder / name).parent.mkdir(parents=True, exist_ok=True)
                (folder / name).write_text("x")
            self.assertEqual(
                [name for name, _ in bundled.source_files(folder)],
                ["labels/en.json", "lib/x.js", "main.js", "table-plugin.json"],
            )
            self.assertEqual(
                bundled.sources_digest(bundled.source_files(folder)), digest
            )
            # Dotfiles and dot folders are none: the packages leave them out.
            (folder / ".editorconfig").write_text("root = true\n")
            (folder / "lib" / ".cache").mkdir()
            (folder / "lib" / ".cache" / "x.js").write_text("x")
            self.assertEqual(
                bundled.sources_digest(bundled.source_files(folder)), digest
            )
            # A tests/ deeper down is.
            (folder / "lib" / "tests").mkdir()
            (folder / "lib" / "tests" / "x.js").write_text("x")
            self.assertNotEqual(
                bundled.sources_digest(bundled.source_files(folder)), digest
            )

    def test_a_fresh_bundle_is_what_the_plugin_runs(self):
        lock = self.lock()
        base, user = lock["fixture-base"], lock["fixture-user"]
        version = base["asset_version"]
        self.assertEqual(
            base["url"],
            f"/static/table/plugins/fixture-base/_bundle/main.js?v={version}",
        )
        bundle_main = (self.base / "_bundle" / "main.js").read_bytes()
        self.assertEqual(base["integrity"], bundled.integrity_of_bytes(bundle_main))
        self.assertTrue(
            user["url"].startswith(
                "/static/table/plugins/fixture-user/_bundle/main.js?v="
            )
        )
        # The plugins without code have no bundle.
        self.assertIsNone(lock["fixture-content"]["url"])
        with bundled.using(bundled.discover(self.root)) as bundle:
            found, why_not = bundle.bundles()["fixture-base"]
            self.assertEqual(set(bundle.bundles()), {"fixture-base", "fixture-user"})
        self.assertIsNone(why_not)
        self.assertEqual(found.entry, "main.js")
        self.assertEqual(found.bundler, "esbuild@0.28.2")
        self.assertIn("chunk-lazy.js.map", found.files)

    def test_the_bundlers_version_doesnt_count(self):
        write_bundle(self.base, BASE_BUNDLE, bundler="esbuild@99.0.0")
        self.assertIn("/_bundle/main.js?v=", self.lock()["fixture-base"]["url"])

    def test_a_source_edited_after_bundling_makes_it_stale(self):
        main = self.base / "main.js"
        main.write_text(main.read_text() + "// edited\n")
        self.assert_runs_sources("its bundle is stale (the sources changed since)")

    def test_a_new_source_file_makes_it_stale(self):
        (self.base / "lib" / "y.js").write_text("export const y = 2;\n")
        self.assert_runs_sources("its bundle is stale (the sources changed since)")

    def test_a_missing_file(self):
        (self.base / "_bundle" / "chunk-lazy.js.map").unlink()
        self.assert_runs_sources("its bundle lacks chunk-lazy.js.map")

    def test_a_bundle_linked_from_outside_the_plugin(self):
        # Not served (it resolves out of the folder): the sources run, no 404.
        outside = self.root.parent / "outside"
        (self.base / "_bundle").rename(outside)
        (self.base / "_bundle").symlink_to(outside, target_is_directory=True)
        self.assert_runs_sources("its bundle lacks chunk-lazy.js")

    def test_no_bundle(self):
        shutil.rmtree(self.base / "_bundle")
        self.assert_runs_sources("no bundle")

    def test_another_plugins_bundle(self):
        write_bundle(self.base, BASE_BUNDLE, plugin="fixture-user")
        self.assert_runs_sources("its bundle is for 'fixture-user'")

    def test_another_format(self):
        for meta in ({"format": 2}, {"format": "1"}):
            with self.subTest(meta):
                write_bundle(self.base, BASE_BUNDLE, **meta)
                self.assert_runs_sources("its bundle is not of format 1")
        (self.base / "_bundle" / "bundle.json").write_text("{")
        self.assert_runs_sources("its bundle.json is not JSON")

    def test_files_that_name_no_entry_or_leave_the_bundle(self):
        why_not = "its bundle.json lists no entry module among its files"
        for meta in (
            {"entry": "other.js"},
            {"entry": "main.js.map", "files": ["main.js.map"]},
            {"files": ["main.js", "../main.js"]},
            {"files": ["main.js", "/etc/passwd"]},
            {"files": "main.js"},
        ):
            with self.subTest(meta):
                write_bundle(self.base, BASE_BUNDLE, **meta)
                self.assert_runs_sources(why_not)

    def test_bundles_off_or_debug_run_the_sources(self):
        cases = (("off", False, False), ("auto", True, False), ("on", True, True))
        for mode, debug, runs_bundle in cases:
            with (
                self.subTest(mode=mode, debug=debug),
                override_settings(TAFLOR_PLUGIN_BUNDLES=mode, DEBUG=debug),
            ):
                url = self.lock()["fixture-base"]["url"]
                self.assertEqual("/_bundle/main.js?v=" in url, runs_bundle)

    @override_settings(DEBUG=True, TAFLOR_PLUGIN_BUNDLES="on")
    @mock.patch.object(bundled, "RACY_NS", 0)
    def test_with_debug_an_edit_counts_at_once(self):
        with bundled.using(bundled.discover(self.root)) as bundle:
            self.assertIn("/_bundle/", bundle.lock()[0]["url"])
            main = self.base / "main.js"
            main.write_text(main.read_text() + "// edited\n")
            self.assertNotIn("/_bundle/", bundle.lock()[0]["url"])
            write_bundle(self.base, BASE_BUNDLE)
            self.assertIn("/_bundle/", bundle.lock()[0]["url"])

    def test_source_maps_and_bundle_json_are_served(self):
        bundle = bundled.discover(self.root)
        for name in ("main.js", "main.js.map", "bundle.json"):
            self.assertEqual(
                bundled.served_file(
                    f"table/plugins/fixture-base/_bundle/{name}", bundle
                ),
                (self.base / "_bundle" / name).resolve(),
            )

    def test_the_check_warns_where_plugins_run_their_sources(self):
        with bundled.using(bundled.discover(self.root)):
            self.assertEqual(bundled.check_plugin_bundles(), [])
            main = self.base / "main.js"
            main.write_text(main.read_text() + "// edited\n")
            shutil.rmtree(self.root / "fixture-user" / "_bundle")
            (warning,) = bundled.check_plugin_bundles()
            self.assertEqual(warning.id, "taflor_server.W001")
            self.assertIn(
                "slower. fixture-base: its bundle is stale (the sources changed "
                "since). fixture-user: no bundle.",
                warning.msg,
            )
            # Sources on purpose, or DEBUG: nothing to warn about.
            for changed in ({"TAFLOR_PLUGIN_BUNDLES": "off"}, {"DEBUG": True}):
                with self.subTest(changed), override_settings(**changed):
                    self.assertEqual(bundled.check_plugin_bundles(), [])
            with override_settings(TAFLOR_PLUGIN_BUNDLES="yes"):
                (error,) = bundled.check_plugin_bundles()
                self.assertEqual(error.id, "taflor_server.E002")


class BrokenBundleTests(SimpleTestCase):
    def discover(self, *plugins, files=()):
        """Errors of a folder with ``plugins`` (``(folder, manifest or text)``)."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for folder, data in plugins:
                (root / folder).mkdir()
                if data is not None:
                    text = data if isinstance(data, str) else json.dumps(data)
                    (root / folder / "table-plugin.json").write_text(text)
            for path in files:
                (root / path).write_text("export default {};")
            with self.assertRaises(bundled.BundledPluginError) as raised:
                bundled.discover(root)
        return str(raised.exception)

    def test_a_broken_manifest_names_the_field(self):
        error = self.discover(("broken", manifest("broken", titel={"en": "x"})))
        self.assertIn("broken: unknown field 'titel' in table-plugin.json", error)
        self.assertIn("did you mean 'title'?", error)
        error = self.discover(("broken", manifest("broken", version="one")))
        self.assertIn("broken: version in table-plugin.json", error)

    def test_the_id_core_is_reserved(self):
        error = self.discover(("core", manifest("core")))
        self.assertIn(
            "core: id in table-plugin.json: 'core' is reserved for the core", error
        )

    def test_files_and_ids(self):
        for plugins, files, expected in (
            ([("empty", None)], (), "empty: no table-plugin.json"),
            ([("text", "{nope")], (), "text/table-plugin.json: not JSON"),
            (
                [("folder", manifest("other"))],
                (),
                "id 'other' is not the folder's name",
            ),
            (
                [
                    (
                        "coded",
                        manifest("coded", kind="client", api="^1.0", entry="main.js"),
                    )
                ],
                (),
                "entry 'main.js' is not a file of the plugin",
            ),
            (
                [
                    (
                        "outside",
                        manifest(
                            "outside", kind="client", api="^1.0", entry="x/../../a.js"
                        ),
                    )
                ],
                ("a.js",),
                "is not",
            ),
            (
                [("old", manifest("old", protocol=[1]))],
                (),
                "protocol [1] lacks this server's 3",
            ),
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, self.discover(*plugins, files=files))

    def test_an_object_kinds_data_schema_is_a_json_schema_of_the_plugin(self):
        def errors(schema_text, path="kinds/buoy.json"):
            kinds = {"buoy": {"dataSchema": path}}
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "pack" / "kinds").mkdir(parents=True)
                (root / "pack" / "table-plugin.json").write_text(
                    json.dumps(manifest("pack", contributes={"objectKinds": kinds}))
                )
                if schema_text is not None:
                    (root / "pack" / "kinds" / "buoy.json").write_text(schema_text)
                with self.assertRaises(bundled.BundledPluginError) as raised:
                    bundled.discover(root)
            return str(raised.exception)

        self.assertIn(
            "dataSchema 'kinds/buoy.json' of buoy is not a file of the plugin",
            errors(None),
        )
        self.assertIn(
            "dataSchema 'kinds/buoy.json' of buoy is not JSON", errors("{nope")
        )
        self.assertIn(
            "dataSchema 'kinds/buoy.json' of buoy is no JSON Schema",
            errors('{"type": "nothing"}'),
        )

    def test_data_files(self):
        def errors(data_text, names=("a",), path="data.json"):
            contribution = {"names": list(names), "data": path}
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "pack").mkdir()
                (root / "pack" / "table-plugin.json").write_text(
                    json.dumps(
                        manifest("pack", contributes={"markerStyles": contribution})
                    )
                )
                if data_text is not None:
                    (root / "pack" / "data.json").write_text(data_text)
                with self.assertRaises(bundled.BundledPluginError) as raised:
                    bundled.discover(root)
            return str(raised.exception)

        self.assertIn("markerStyles data 'data.json' is not a file", errors(None))
        self.assertIn("markerStyles data 'data.json' is not JSON", errors("{nope"))
        self.assertIn("is not an object", errors("[1]"))
        self.assertIn(
            "markerStyles data names ['b'] it does not declare",
            errors('{"a": {}, "b": {}}'),
        )

    def test_requirements_conflicts_and_names(self):
        error = self.discover(
            ("needy", manifest("needy", requires=[{"id": "gone", "version": "^1"}]))
        )
        self.assertIn("needy: requires 'gone', which is not bundled", error)
        error = self.discover(
            ("one", manifest("one", conflicts=[{"id": "two", "version": "*"}])),
            ("two", manifest("two")),
        )
        self.assertIn("one: conflicts with the bundled 'two'", error)
        # Two plugins may use one name: each stores it under its own prefix (N1).
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for plugin_id, contribution in (
                ("one", ["fog"]),
                ("two", {"names": ["fog"]}),
            ):
                (root / plugin_id).mkdir()
                (root / plugin_id / "table-plugin.json").write_text(
                    json.dumps(
                        manifest(
                            plugin_id,
                            protocol=[3],
                            contributes={"tableEffects": contribution},
                        )
                    )
                )
            with bundled.using(bundled.discover(root)):
                self.assertEqual(bundled.ids("tableEffects"), ("one:fog", "two:fog"))
        error = self.discover(
            (
                "ext",
                manifest(
                    "ext",
                    requires=[
                        {"id": "srv", "version": "*", "type": "server-extension"}
                    ],
                ),
            )
        )
        self.assertIn("requires the server extension 'srv'", error)

    def test_a_cycle_is_named(self):
        error = self.discover(
            ("aa", manifest("aa", requires=[{"id": "bb", "version": "*"}])),
            ("bb", manifest("bb", loadAfter=["cc"])),
            ("cc", manifest("cc", requires=[{"id": "aa", "version": "*"}])),
            ("dd", manifest("dd", loadAfter=["aa"])),
        )
        self.assertIn("requires/loadAfter form a cycle: aa → bb → cc → aa", error)

    def test_kind_order_then_id(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for plugin_id, kind in (
                ("zz-system", "system"),
                ("bb-content", "content"),
                ("aa-content", "content"),
                ("mm-skin", "skin"),
                ("yy-client", "client"),
            ):
                (root / plugin_id).mkdir()
                data = manifest(plugin_id, kind=kind)
                if kind in ("client", "system"):
                    data["api"] = "^1.0"
                (root / plugin_id / "table-plugin.json").write_text(json.dumps(data))
            self.assertEqual(
                bundled.discover(root).plugin_ids(),
                ("zz-system", "yy-client", "mm-skin", "aa-content", "bb-content"),
            )


class RacyTests(SimpleTestCase):
    """``is_racy``: within ``RACY_NS`` of a change another edit could keep
    the file's stamp."""

    S = 10**9

    def status(self, mtime, ctime=None, size=1):
        return SimpleNamespace(
            st_mtime_ns=mtime, st_ctime_ns=ctime or mtime, st_ino=1, st_size=size
        )

    def setUp(self):
        self.path = f"/plugins/{self.id()}.js"
        self.addCleanup(bundled._ahead.pop, self.path, None)

    def test_a_file_is_racy_within_racy_ns_of_its_change(self):
        now = 1000 * self.S
        for changed, racy in (
            (now, True),
            (now - self.S, True),
            (now - 3 * self.S, False),
        ):
            with self.subTest(changed=changed):
                self.assertIs(
                    bundled.is_racy(self.path, self.status(changed), now), racy
                )
        # The change time counts too: it moves with every write.
        status = self.status(now - 10 * self.S, ctime=now)
        self.assertTrue(bundled.is_racy(self.path, status, now))

    def test_a_file_ahead_of_the_clock_is_racy_once(self):
        now, ahead = 1000 * self.S, 4600 * self.S
        status = self.status(ahead)
        self.assertTrue(bundled.is_racy(self.path, status, now))
        self.assertTrue(bundled.is_racy(self.path, status, now + self.S))
        # RACY_NS after it was first seen, though its time is still ahead.
        self.assertFalse(bundled.is_racy(self.path, status, now + 2 * self.S))
        self.assertFalse(bundled.is_racy(self.path, status, now + 60 * self.S))
        # A new stamp, still ahead: racy once more.
        edited = self.status(ahead, size=2)
        self.assertTrue(bundled.is_racy(self.path, edited, now + 61 * self.S))
        self.assertFalse(bundled.is_racy(self.path, edited, now + 63 * self.S))
        # Once the clock passes it, the usual rule, and it is forgotten.
        self.assertTrue(bundled.is_racy(self.path, edited, ahead + self.S))
        self.assertNotIn(self.path, bundled._ahead)
        self.assertFalse(bundled.is_racy(self.path, edited, ahead + 3 * self.S))

    def test_files_gone_while_ahead_are_forgotten_as_it_grows(self):
        now, ahead = 1000 * self.S, 4600 * self.S
        with tempfile.TemporaryDirectory() as folder:
            kept = str(Path(folder) / "kept.js")
            Path(kept).write_text("")
            gone = [f"{folder}/gone-{i}.js" for i in range(3)]
            with (
                mock.patch.object(bundled, "_ahead", {}),
                mock.patch.object(bundled, "_prune_at", 4),
            ):
                for path in [kept, *gone]:
                    bundled.is_racy(path, self.status(ahead), now)
                self.assertEqual(len(bundled._ahead), 4)
                # The fifth file finds four entries: the three gone are dropped.
                self.assertTrue(bundled.is_racy(self.path, self.status(ahead), now))
                self.assertEqual(set(bundled._ahead), {kept, self.path})
                self.assertEqual(bundled._prune_at, 64)
                # The kept file's window goes on from its first sight.
                status = self.status(ahead)
                self.assertFalse(bundled.is_racy(kept, status, now + 2 * self.S))


class FinderTests(SimpleTestCase):
    def setUp(self):
        self.enterContext(bundled.using(fixture_bundle()))
        self.finder = bundled.BundledPluginsFinder()

    def test_find(self):
        found = self.finder.find("table/plugins/fixture-base/main.js")
        self.assertEqual(Path(found), FIXTURES / "fixture-base" / "main.js")
        self.assertEqual(
            self.finder.find("table/plugins/fixture-base/main.js", find_all=True),
            [found],
        )
        for path in (
            "table/plugins/fixture-base/tests/test_main.mjs",
            "table/plugins/fixture-base/missing.js",
            "table/plugins/fixture-base/../fixture-skin/table-plugin.json",
            "table/plugins/unknown/main.js",
            "table/plugins/fixture-base",
            "table/js/main.js",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.finder.find(path), [])

    def test_list(self):
        listed = {path: storage for path, storage in self.finder.list(["*.json"])}
        self.assertEqual(
            set(listed),
            {
                "table/plugins/fixture-base/main.js",
                "table/plugins/fixture-skin/harbour.css",
            },
        )
        listed = {path: storage for path, storage in self.finder.list([])}
        self.assertIn("table/plugins/fixture-skin/table-plugin.json", listed)
        self.assertIn("table/plugins/fixture-base/kinds/lantern.json", listed)
        self.assertNotIn("table/plugins/fixture-base/tests/test_main.mjs", listed)
        path = "table/plugins/fixture-base/main.js"
        with listed[path].open(path) as file:
            self.assertIn(b"export default", file.read())

    def test_nothing_leaves_the_plugin_or_reaches_its_tests_or_dotfiles(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            secret = root / "secret.txt"
            secret.write_text("secret")
            (root / "outside").mkdir()
            (root / "outside" / "key.pem").write_text("key")
            plugins = root / "plugins"
            folder = plugins / "linky"
            (folder / "sub").mkdir(parents=True)
            (folder / "tests").mkdir()
            (folder / "tests" / "t.mjs").write_text("// test")
            (folder / "main.js").write_text("export default {};")
            (folder / "table-plugin.json").write_text(
                json.dumps(
                    manifest("linky", kind="client", api="^1.0", entry="main.js")
                )
            )
            (folder / "leak.txt").symlink_to(secret)
            (folder / "outside").symlink_to(root / "outside", target_is_directory=True)
            (folder / "sub" / "tests").symlink_to(
                folder / "tests", target_is_directory=True
            )
            (folder / "alias.js").symlink_to(folder / "main.js")
            (folder / ".hidden.js").write_text("// hidden")
            (folder / ".git").mkdir()
            (folder / ".git" / "config").write_text("[core]")
            (folder / "shown.js").symlink_to(folder / ".hidden.js")
            with bundled.using(bundled.discover(plugins)):
                finder = bundled.BundledPluginsFinder()
                prefix = "table/plugins/linky/"
                for path in (
                    "leak.txt",
                    "outside/key.pem",
                    "sub/../tests/t.mjs",
                    "sub/tests/t.mjs",
                    "./tests/t.mjs",
                    "../../secret.txt",
                    ".hidden.js",
                    ".git/config",
                    "shown.js",
                ):
                    with self.subTest(path=path):
                        self.assertEqual(finder.find(prefix + path), [])
                        with self.assertRaises(SuspiciousFileOperation):
                            bundled._PluginStorage().path(prefix + path)
                listed = {path for path, _storage in finder.list([])}
                self.assertEqual(
                    listed,
                    {
                        prefix + "main.js",
                        prefix + "alias.js",
                        prefix + "table-plugin.json",
                    },
                )
                # A link that stays in the plugin is served.
                self.assertEqual(
                    Path(finder.find(prefix + "alias.js")),
                    (folder / "main.js").resolve(),
                )

    @override_settings(
        STATICFILES_FINDERS=[
            "django.contrib.staticfiles.finders.AppDirectoriesFinder",
            bundled.FINDER,
        ]
    )
    def test_staticfiles_finds_the_plugins(self):
        finders.get_finder.cache_clear()
        self.addCleanup(finders.get_finder.cache_clear)
        self.assertEqual(
            Path(finders.find("table/plugins/fixture-base/main.js")),
            FIXTURES / "fixture-base" / "main.js",
        )

    def test_a_host_without_the_finder_is_told(self):
        with override_settings(STATICFILES_FINDERS=[bundled.FINDER]):
            self.assertEqual(bundled.check_finder(), [])
        with override_settings(
            STATICFILES_FINDERS=[
                "django.contrib.staticfiles.finders.AppDirectoriesFinder"
            ]
        ):
            (error,) = bundled.check_finder()
            self.assertEqual(error.id, "taflor_server.E001")
            with bundled.using(bundled.Bundle()):
                self.assertEqual(bundled.check_finder(), [])


class BundledTableTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_state_sends_the_lock_and_table_ext_takes_bundled_plugins(self):
        with bundled.using(fixture_bundle()):
            lock = bundled.lock()
            self.assertEqual(
                table_settings.enabled_plugins(self.table),
                {"fixture-base", "fixture-content", "fixture-skin"},
            )
            gm = self.sockets.open(self.table, self.gm)
            self.assertTrue(gm.connect()[0])
            # The sockets check the state against state.json (server-message.json).
            state = gm.receive_json_from()
            self.assertEqual(state["plugins"], lock)
            gm.send_json_to(
                {"type": "table.ext", "plugin": "fixture-base", "value": {"lit": True}}
            )
            self.assertEqual(
                gm.receive_json_from()["table"]["ext"], {"fixture-base": {"lit": True}}
            )
            gm.send_json_to({"type": "table.ext", "plugin": "elsewhere", "value": {}})
            self.assertEqual(gm.receive_json_from()["code"], "plugin.disabled")

    def test_without_bundled_plugins_nothing_changes(self):
        with bundled.using(bundled.Bundle()):
            self.assertEqual(table_settings.enabled_plugins(self.table), frozenset())
            socket = self.sockets.open(self.table, self.player)
            self.assertTrue(socket.connect()[0])
            state = socket.receive_json_from()
            self.assertEqual(state["plugins"], [])


class StylesheetUrlTests(SimpleTestCase):
    """A file a stylesheet names (a font) carries its own content hash in
    ``?v``: the bundled plugins' styles and the core's static CSS. A relative
    URL in CSS keeps no query of its stylesheet's, so ``?v=<asset version>``
    on the sheet alone would leave a changed font under its old, cached URL
    (review-S4-E4c, S4-F3)."""

    URL_RE = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)'"\s]*))\s*\)""")
    STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

    def check_sheet(self, sheet, root):
        """The relative ``url()``s of ``sheet``, each a file under ``root``
        with ``?v=<its sha256[:12]>``; how many there are, the wrong ones too."""
        checked = 0
        for match in self.URL_RE.finditer(sheet.read_text()):
            url = next(group for group in match.groups() if group is not None)
            if re.match(r"^([a-z][a-z0-9+.-]*:|/|#)", url, re.IGNORECASE):
                continue
            # Counted before the checks: a wrong URL fails once, in its subTest, not once
            # more in the caller's "nothing checked".
            checked += 1
            path, _, query = url.partition("?")
            file = sheet.parent.joinpath(path).resolve()
            with self.subTest(sheet=str(sheet.relative_to(root)), url=url):
                self.assertTrue(file.is_file(), f"{url}: no such file")
                self.assertTrue(file.is_relative_to(root), f"{url}: outside {root}")
                version = hashlib.sha256(file.read_bytes()).hexdigest()
                expected = f"{path}?v={version[: bundled.ASSET_VERSION_LENGTH]}"
                self.assertEqual(url, expected, f"{sheet.name}: use url({expected!r})")
        return checked

    def test_every_relative_url_of_a_plugin_carries_its_files_hash(self):
        checked = 0
        for plugin in bundled.discover(bundled.PLUGINS_DIR).plugins:
            folder = plugin.folder.resolve()
            for sheet in plugin.manifest.get("styles", ()):
                checked += self.check_sheet((folder / sheet).resolve(), folder)
        self.assertGreater(checked, 0, "the papers' fonts at least")

    def test_every_relative_url_of_the_core_carries_its_files_hash(self):
        root = self.STATIC_DIR.resolve()
        sheets = sorted(root.rglob("*.css"))
        self.assertIn(root / "table" / "css" / "table.css", sheets)
        # The design system's fonts and its hall picture (UI-0).
        self.assertIn(root / "taflor_ui" / "ui.css", sheets)
        # None since Pirata One went to sea-pack (D18); any the core gets is checked here.
        for sheet in sheets:
            self.check_sheet(sheet, root)
