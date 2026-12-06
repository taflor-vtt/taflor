import hashlib
import json
import posixpath
import re
import shutil
import tempfile
from pathlib import Path
from unittest import mock
from urllib.parse import urljoin

from django.contrib.staticfiles import finders
from django.template import Context, Template
from django.templatetags.static import static
from django.test import SimpleTestCase, override_settings

from taflor_server import bundled, importmap
from taflor_server.tests.test_bundled import (
    USER_BUNDLE,
    plugins_with_bundles,
    write_bundle,
)
from taflor_server.tests.utils import IMPORT

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "plugins"

# Core modules and the bundled plugins' modules (JS and JSON, ``bundled.MODULE_SUFFIXES``).
VERSIONED = re.compile(r"^(?P<url>.+\.(?:js|mjs|json))\?v=[0-9a-f]{12}$")


class ImportMapTest(SimpleTestCase):
    def setUp(self):
        importmap.MODULES.reset()
        importmap.reset_asset_versions()
        self.addCleanup(importmap.MODULES.reset)
        self.addCleanup(importmap.reset_asset_versions)

    def imports(self):
        return importmap.import_map()["imports"]

    def test_modules_map_to_their_content_versioned_urls(self):
        with tempfile.TemporaryDirectory() as directory:
            module = Path(directory, "table", "js", "probe.js")
            module.parent.mkdir(parents=True)
            module.write_text("export const a = 1;\n")
            with override_settings(STATICFILES_DIRS=[directory], DEBUG=False):
                first = importmap.module_url("table/js/probe.js")
                module.write_text("export const a = 2;\n")
                # Cached per process without DEBUG.
                self.assertEqual(importmap.module_url("table/js/probe.js"), first)
                importmap.MODULES.reset()
                second = importmap.module_url("table/js/probe.js")
                with override_settings(DEBUG=True):
                    module.write_text("export const a = 3;\n")
                    third = importmap.module_url("table/js/probe.js")
        self.assertRegex(first, VERSIONED)
        self.assertEqual(len({first, second, third}), 3)
        importmap.MODULES.reset()
        self.assertNotIn("?v=", importmap.module_url("table/js/missing.js"))

        # Every module maps to its versioned url (the bundled plugins' are
        # test_bundled's).
        with override_settings(STATIC_URL="/static/"), bundled.using(bundled.Bundle()):
            imports = self.imports()
        self.assertIn("/static/table/js/main.js", imports)
        self.assertIn("/static/table/js/objects/grid.js", imports)
        for key, value in imports.items():
            if key.startswith("@"):
                continue
            with self.subTest(key=key):
                self.assertEqual(VERSIONED.match(value)["url"], key)
        # The one core module a plugin may import by name (SPEC §10.8).
        self.assertEqual(
            imports["@taflor/api"], imports["/static/table/js/api/index.js"]
        )
        # Besides the bundled plugins' own names (``@plugin/<id>/<path>``).
        self.assertEqual(
            [
                key
                for key in imports
                if key.startswith("@") and not key.startswith("@plugin/")
            ],
            ["@taflor/api"],
        )
        # Dev harness modules are left out.
        self.assertFalse([key for key in imports if "/table/js/dev/" in key])

        with override_settings(STATIC_URL="https://public.example.org/static/"):
            imports = self.imports()
            main = importmap.module_url("table/js/main.js")
            html = Template(
                "{% load table_assets %}{% table_import_map %}"
                '<script type="module" '
                "src=\"{% table_module_url 'table/js/main.js' %}\">"
                "</script>"
            ).render(Context())
            import_map = importmap.import_map()
        # An absolute static URL matches the resolved relative imports.
        self.assertEqual(
            main, imports["https://public.example.org/static/table/js/main.js"]
        )
        # The browser resolves `import "./objects/grid.js"` in main.js against
        # main.js's URL (query dropped) and only then applies the import map.
        for specifier in ("./Table.js", "./objects/grid.js"):
            with self.subTest(specifier=specifier):
                self.assertIn(urljoin(main, specifier), imports)
        grid = imports["https://public.example.org/static/table/js/objects/grid.js"]
        self.assertIn(urljoin(grid, "../i18n.js"), imports)
        # The tags render the map before the versioned entry module.
        payload = re.search(r'<script type="importmap">(.*?)</script>', html).group(1)
        self.assertEqual(json.loads(payload), import_map)
        self.assertLess(html.index("importmap"), html.index(f'src="{main}"'))

        # The JSON cannot close the script element.
        evil = {"imports": {"/x/</script><b>.js": "/x/&.js"}}
        with mock.patch.object(importmap, "import_map", return_value=evil):
            html = Template("{% load table_assets %}{% table_import_map %}").render(
                Context()
            )
        self.assertEqual(html.count("</script>"), 1)
        self.assertNotIn("<b>", html)
        payload = html.removeprefix('<script type="importmap">').removesuffix(
            "</script>"
        )
        self.assertEqual(json.loads(payload), evil)


class AssetUrlTest(SimpleTestCase):
    """Non-module assets (the stylesheet) get the same content version as the
    modules."""

    def setUp(self):
        importmap.reset_asset_versions()
        self.addCleanup(importmap.reset_asset_versions)

    def test_version_follows_the_asset_content(self):
        with tempfile.TemporaryDirectory() as directory:
            asset = Path(directory, "table", "css", "probe.css")
            asset.parent.mkdir(parents=True)
            asset.write_text("a { color: red; }\n")
            with override_settings(STATICFILES_DIRS=[directory], DEBUG=False):
                first = importmap.asset_url("table/css/probe.css")
                asset.write_text("a { color: blue; }\n")
                # Cached per process without DEBUG.
                self.assertEqual(importmap.asset_url("table/css/probe.css"), first)
                importmap.reset_asset_versions()
                second = importmap.asset_url("table/css/probe.css")
                with override_settings(DEBUG=True):
                    asset.write_text("a { color: green; }\n")
                    third = importmap.asset_url("table/css/probe.css")
        self.assertRegex(first, r"/table/css/probe\.css\?v=[0-9a-f]{12}$")
        self.assertEqual(len({first, second, third}), 3)

    def test_unknown_asset_is_not_versioned(self):
        self.assertNotIn("?v=", importmap.asset_url("table/css/missing.css"))

        # The stylesheet's URL carries its content hash, also in the tag.
        with open(finders.find("table/css/table.css"), "rb") as file:
            digest = hashlib.sha256(file.read()).hexdigest()[:12]
        with override_settings(STATIC_URL="https://public.example.org/static/"):
            self.assertEqual(
                importmap.asset_url("table/css/table.css"),
                f"https://public.example.org/static/table/css/table.css?v={digest}",
            )
        with override_settings(STATIC_URL="/static/"):
            html = Template(
                "{% load table_assets %}{% table_asset_url 'table/css/table.css' %}"
            ).render(Context())
        self.assertEqual(html, f"/static/table/css/table.css?v={digest}")


class PluginImportMapTest(SimpleTestCase):
    """The bundled plugins in the import map (SPEC §10.8): ``@plugin/<id>/``,
    every module versioned like the lock's ``url``, an ``integrity`` section,
    and the nonce of a page that has one (B11)."""

    def setUp(self):
        importmap.MODULES.reset()
        self.addCleanup(importmap.MODULES.reset)

    def test_without_plugins_there_is_no_integrity_section(self):
        with bundled.using(bundled.Bundle()):
            self.assertNotIn("integrity", importmap.import_map())

    def fixture_copy(self):
        """A copy of the fixture plugins, with more modules and a stylesheet."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name) / "plugins"
        shutil.copytree(Path(__file__).resolve().parent / "fixtures" / "plugins", root)
        base = root / "fixture-base"
        (base / "util.mjs").write_text("export const a = 1;\n")
        (base / "data").mkdir()
        (base / "data" / "table.json").write_text('{"a": 1}')
        (base / "look.css").write_text("a {}\n")
        return root

    def test_the_plugins_modules_are_mapped_with_their_integrity(self):
        with (
            bundled.using(bundled.discover(self.fixture_copy())),
            override_settings(STATIC_URL="/static/", DEBUG=False),
        ):
            import_map = importmap.import_map()
            lock = bundled.lock()
            version = bundled.page_entries()[0]["asset_version"]
        imports, integrity = import_map["imports"], import_map["integrity"]
        folder = "/static/table/plugins/fixture-base/"
        main = f"{folder}main.js?v={version}"
        self.assertEqual(lock[0]["url"], main)
        self.assertEqual(imports["@plugin/fixture-base/main.js"], main)
        # A relative import resolves to the static URL, which maps to the same
        # versioned URL as the entry: one module instance.
        self.assertEqual(imports[f"{folder}main.js"], main)
        self.assertEqual(integrity[main], lock[0]["integrity"])
        # .mjs and JSON modules are modules too; a stylesheet and the tests are not.
        for path in ("util.mjs", "data/table.json"):
            with self.subTest(path=path):
                url = f"{folder}{path}?v={version}"
                self.assertEqual(imports[f"@plugin/fixture-base/{path}"], url)
                self.assertEqual(imports[f"{folder}{path}"], url)
                self.assertRegex(integrity[url], r"^sha384-")
        self.assertFalse([key for key in imports if "/tests/" in key or ".css" in key])
        # No prefix entry: nothing of a plugin resolves to an unversioned URL.
        self.assertFalse([key for key in imports if key.endswith("/")])
        for key, value in imports.items():
            if "/table/plugins/" in value:
                with self.subTest(key=key):
                    self.assertIn(value, integrity)

    def test_a_changed_file_changes_every_url_of_its_plugin(self):
        root = self.fixture_copy()
        with bundled.using(bundled.discover(root)), override_settings(DEBUG=False):
            before = bundled.page_entries()
            map_before = importmap.import_map()["imports"]
            (root / "fixture-base" / "look.css").write_text("b {}\n")
            # Cached per process without DEBUG, like the core's modules.
            self.assertEqual(bundled.page_entries(), before)
            with override_settings(DEBUG=True):
                after = bundled.page_entries()
                map_after = importmap.import_map()["imports"]
        # Even a file that is no module (a stylesheet) changes the plugin's URLs.
        self.assertNotEqual(after[0]["asset_version"], before[0]["asset_version"])
        self.assertNotEqual(after[0]["url"], before[0]["url"])
        self.assertTrue(after[0]["url"].endswith(f"?v={after[0]['asset_version']}"))
        key = "@plugin/fixture-base/main.js"
        self.assertNotEqual(map_after[key], map_before[key])
        # The other plugins keep theirs.
        self.assertEqual(after[1]["asset_version"], before[1]["asset_version"])
        # A fresh process sees the change too.
        with bundled.using(bundled.discover(root)), override_settings(DEBUG=False):
            self.assertEqual(bundled.page_entries()[0]["url"], after[0]["url"])

    def test_the_tags_carry_the_pages_csp_nonce(self):
        fixtures = Path(__file__).resolve().parent / "fixtures" / "plugins"
        template = Template(
            "{% load table_assets %}{% table_import_map %}{% table_plugin_preloads %}"
        )
        with bundled.using(bundled.discover(fixtures)):
            config = {"plugins": bundled.page_entries()}
            html = template.render(Context({"config": config, "csp_nonce": "n0nce"}))
            plain = template.render(Context({"config": config}))
        base = config["plugins"][0]
        self.assertIn('<script type="importmap" nonce="n0nce">', html)
        self.assertIn(
            f'<link rel="modulepreload" href="{base["url"]}" '
            f'integrity="{base["integrity"]}" nonce="n0nce">',
            html,
        )
        # Only entries with code are preloaded.
        self.assertEqual(html.count("modulepreload"), 1)
        self.assertNotIn("nonce", plain)


class PluginModulePreloadTest(SimpleTestCase):
    """The modules a plugin's entry imports are preloaded with it (§10.8), so
    the browser fetches a plugin's module graph at once, not level by level."""

    def plugin_with_modules(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name) / "plugins"
        shutil.copytree(Path(__file__).resolve().parent / "fixtures" / "plugins", root)
        base = root / "fixture-base"
        (base / "lib").mkdir()
        (base / "main.js").write_text(
            "import { a } from './lib/a.js';\n"
            'import {\n  b,\n  c,\n} from "./lib/b.js";\n'
            "export { d } from './d.mjs';\n"
            "import '@taflor/api';\n"
            "/* import { x } from './commented.js'; */\n"
            "/** @typedef {import('./typed.js').T} T */\n"
            "const later = () => import('./lazy.js');\n"
            "export default { activate() {} };\n"
        )
        # A sub-module's own imports count too; ../ inside the folder is fine.
        (base / "lib" / "a.js").write_text(
            "import { b } from '../lib/b.js';\n"
            "import { e } from '../e.js';\n"
            "import { out } from '../../fixture-skin/out.js';\n"
            "import { core } from '../../../static/table/js/Emitter.js';\n"
            "export const a = 1;\n"
        )
        for name in (
            "lib/b.js",
            "d.mjs",
            "e.js",
            "commented.js",
            "typed.js",
            "lazy.js",
        ):
            (base / name).write_text("export const b = 1, c = 2, d = 3, e = 4;\n")
        (root / "fixture-skin" / "out.js").write_text("export const out = 1;\n")
        return root

    def test_an_entrys_static_module_graph_is_preloaded_inside_its_folder(self):
        with (
            bundled.using(bundled.discover(self.plugin_with_modules())),
            override_settings(DEBUG=False),
        ):
            config = {"plugins": bundled.page_entries()}
            preloads = bundled.page_preloads()["modules"]["fixture-base"]
            imports = importmap.import_map()["imports"]
            integrity = importmap.import_map()["integrity"]
            html = Template(
                "{% load table_assets %}{% table_plugin_preloads %}"
            ).render(Context({"config": config}))
        base = config["plugins"][0]
        folder = static("table/plugins/fixture-base/")
        version = base["asset_version"]
        # Breadth first from the entry: its imports, then theirs. Not the
        # commented, typed or dynamic ones, nor what leaves the folder.
        self.assertEqual(
            [url for url, _ in preloads],
            [
                f"{folder}{path}?v={version}"
                for path in ("lib/a.js", "lib/b.js", "d.mjs", "e.js")
            ],
        )
        for url, hash_ in preloads:
            with self.subTest(url=url):
                # What a relative import resolves to through the import map.
                self.assertEqual(imports[url.partition("?")[0]], url)
                self.assertEqual(integrity[url], hash_)
                self.assertIn(
                    f'<link rel="modulepreload" href="{url}" integrity="{hash_}">', html
                )
        self.assertNotIn("fixture-skin/out.js", html)
        self.assertNotIn("Emitter.js", html)
        self.assertEqual(
            html.count(f'rel="modulepreload" href="{static("table/plugins/")}'), 5
        )
        self.assertLess(html.index(base["url"]), html.index("lib/a.js"))
        # It imports @taflor/api: the core modules behind it that main.js
        # doesn't load come with it, versioned (no integrity: core modules
        # have none in the import map).
        self.assertIn(
            f'<link rel="modulepreload" href="{importmap.module_url(importmap.API_MODULE)}">',
            html,
        )
        self.assertIn(importmap.module_url("table/js/objects/pathStyles.js"), html)
        self.assertNotIn(importmap.module_url("table/js/Table.js"), html)

    def test_the_data_files_are_preloaded_as_the_loader_fetches_them(self):
        template = Template("{% load table_assets %}{% table_plugin_preloads %}")
        with bundled.using(bundled.discover(FIXTURES)), override_settings(DEBUG=False):
            config = {"plugins": bundled.page_entries()}
            html = template.render(Context({"config": config, "csp_nonce": "n0nce"}))
        skin = next(
            entry for entry in config["plugins"] if entry["id"] == "fixture-skin"
        )
        # fixture-skin has no code, and its skins.json is preloaded all the same:
        # the URL the loader builds (`?v=<asset version>`), CORS with same-origin
        # credentials like its `fetch(url)`.
        url = static("table/plugins/fixture-skin/skins.json")
        self.assertIn(
            f'<link rel="preload" href="{url}?v={skin["asset_version"]}" '
            'as="fetch" crossorigin nonce="n0nce">',
            html,
        )
        self.assertEqual(html.count('rel="preload"'), 1)

    def test_the_core_behind_the_api_that_main_js_doesnt_load(self):
        api = importmap.core_graph(importmap.API_MODULE)
        main = importmap.core_graph(importmap.MAIN_MODULE)
        # main.js's graph is the page's own; the api's path modules are not in it.
        self.assertIn("table/js/Table.js", main)
        self.assertIn("table/js/objects/pathStyles.js", api - main)
        self.assertTrue(all(path.startswith("table/js/") for path in api | main))
        self.assertFalse([path for path in main if path.startswith("table/js/dev/")])
        with bundled.using(bundled.discover(FIXTURES)):
            # No plugin imports @taflor/api: nothing of the core is preloaded.
            self.assertFalse(bundled.page_preloads()["imports_api"])
            self.assertEqual(importmap.plugin_core_preloads(), [])
        self.assertTrue(bundled.page_preloads()["imports_api"])
        self.assertEqual(
            importmap.plugin_core_preloads(),
            [importmap.module_url(path) for path in sorted(api - main)],
        )

    @override_settings(DEBUG=True)
    def test_with_debug_graphs_pruned_by_another_render_are_no_error(self):
        class PrunedMeanwhile(dict):
            """Another render prunes the old graphs right after this one
            listed them."""

            def __iter__(self):
                keys = list(super().__iter__())
                yield from keys
                for key in keys:
                    super().pop(key, None)

        old = (importmap.API_MODULE, (("table/js/gone.js", "0"),))
        graphs = PrunedMeanwhile({old: frozenset()})
        with mock.patch.object(importmap, "_core_graphs", graphs):
            graph = importmap.core_graph(importmap.API_MODULE)
        self.assertIn(importmap.API_MODULE, graph)
        self.assertEqual(list(dict.keys(graphs)), [(importmap.API_MODULE, mock.ANY)])

    def test_module_graph_refuses_paths_out_of_the_folder(self):
        modules = {
            "main.js": b"import './a.js';\nimport '../other/x.js';\nimport './../../y.js';",
            "a.js": b"export * from './main.js';\nimport \"./missing.js\";",
        }
        self.assertEqual(bundled.module_graph(modules, "main.js"), ["main.js", "a.js"])
        self.assertEqual(
            bundled.static_imports(
                "import x from 'a';\nexport * from \"b\";\nimport 'c';"
            ),
            ["a", "b", "c"],
        )


@override_settings(DEBUG=False, TAFLOR_PLUGIN_BUNDLES="auto", STATIC_URL="/static/")
class PluginBundleImportMapTest(SimpleTestCase):
    """A plugin that runs its bundle (design S5): the import map has only
    the bundle's modules, its entry's name leads to the bundle, and the page
    preloads the bundle's static graph instead of the sources'."""

    def setUp(self):
        importmap.MODULES.reset()
        self.addCleanup(importmap.MODULES.reset)
        self.root = plugins_with_bundles(self)

    def render(self):
        template = Template(
            "{% load table_assets %}{% table_import_map %}{% table_plugin_preloads %}"
        )
        with bundled.using(bundled.discover(self.root)) as bundle:
            config = {"plugins": bundle.page_entries()}
            html = template.render(Context({"config": config, "csp_nonce": "n0nce"}))
            entries = {entry["id"]: entry for entry in config["plugins"]}
            return bundle.import_map(), entries, html

    def plugin_part(self, import_map, plugin_id):
        imports = {
            name: url
            for name, url in import_map["imports"].items()
            if f"/{plugin_id}/" in name
        }
        integrity = {
            url: value
            for url, value in import_map["integrity"].items()
            if f"/{plugin_id}/" in url
        }
        return imports, integrity

    def test_only_the_bundles_modules_are_mapped(self):
        import_map, entries, _html = self.render()
        version = entries["fixture-base"]["asset_version"]
        prefix = static("table/plugins/fixture-base/")
        imports, integrity = self.plugin_part(import_map, "fixture-base")
        modules = ("main.js", "chunk-static.js", "chunk-lazy.js")
        self.assertEqual(
            imports,
            {
                "@plugin/fixture-base/main.js": f"{prefix}_bundle/main.js?v={version}",
                **{
                    f"{prefix}_bundle/{name}": f"{prefix}_bundle/{name}?v={version}"
                    for name in modules
                },
            },
        )
        # No source module, no source map, no bundle.json, no data file.
        bundle_dir = self.root / "fixture-base" / "_bundle"
        self.assertEqual(
            integrity,
            {
                f"{prefix}_bundle/{name}?v={version}": bundled.integrity_of_bytes(
                    (bundle_dir / name).read_bytes()
                )
                for name in modules
            },
        )
        self.assertEqual(
            entries["fixture-base"]["url"], imports["@plugin/fixture-base/main.js"]
        )

    def test_another_plugins_entry_leads_to_what_that_plugin_runs(self):
        bundle_main = (self.root / "fixture-user" / "_bundle" / "main.js").read_text()
        self.assertIn('from "@plugin/fixture-base/main.js"', bundle_main)
        import_map, entries, _html = self.render()
        self.assertIn("/_bundle/main.js?v=", entries["fixture-base"]["url"])
        self.assertEqual(
            import_map["imports"]["@plugin/fixture-base/main.js"],
            entries["fixture-base"]["url"],
        )
        # fixture-base's bundle goes stale: the name leads to its sources.
        main = self.root / "fixture-base" / "main.js"
        main.write_text(main.read_text() + "// edited\n")
        import_map, entries, _html = self.render()
        version = entries["fixture-base"]["asset_version"]
        source = f"{static('table/plugins/fixture-base/main.js')}?v={version}"
        self.assertEqual(entries["fixture-base"]["url"], source)
        self.assertEqual(import_map["imports"]["@plugin/fixture-base/main.js"], source)
        imports, _integrity = self.plugin_part(import_map, "fixture-base")
        self.assertIn("@plugin/fixture-base/lib/x.js", imports)
        # A plugin that runs its sources maps none of its bundle's files.
        self.assertFalse([name for name in imports if "/_bundle/" in name])

    def test_an_entry_in_a_subfolder_keeps_its_name(self):
        user = self.root / "fixture-user"
        manifest = json.loads((user / "table-plugin.json").read_text())
        manifest["entry"] = "src/main.js"
        (user / "table-plugin.json").write_text(json.dumps(manifest))
        (user / "src").mkdir()
        (user / "main.js").rename(user / "src" / "main.js")
        shutil.rmtree(user / "_bundle")
        write_bundle(user, USER_BUNDLE)
        import_map, entries, _html = self.render()
        version = entries["fixture-user"]["asset_version"]
        bundle_entry = (
            f"{static('table/plugins/fixture-user/_bundle/main.js')}?v={version}"
        )
        self.assertEqual(entries["fixture-user"]["url"], bundle_entry)
        imports, _integrity = self.plugin_part(import_map, "fixture-user")
        self.assertEqual(imports["@plugin/fixture-user/src/main.js"], bundle_entry)
        self.assertNotIn("@plugin/fixture-user/main.js", imports)

    def test_the_bundles_static_graph_is_preloaded(self):
        _import_map, entries, html = self.render()
        prefix = static("table/plugins/fixture-base/")
        version = entries["fixture-base"]["asset_version"]
        preloads = re.findall(r'<link rel="modulepreload" href="([^"]+)"', html)
        base = [url for url in preloads if url.startswith(prefix)]
        # The entry and the chunk it imports statically; the lazy chunk and
        # the sources are not preloaded.
        self.assertEqual(
            base,
            [
                f"{prefix}_bundle/main.js?v={version}",
                f"{prefix}_bundle/chunk-static.js?v={version}",
            ],
        )
        self.assertEqual(len(preloads), len(set(preloads)))
        # The bundle imports @taflor/api: the core behind it is preloaded.
        self.assertIn(importmap.module_url(importmap.API_MODULE), preloads)
        with override_settings(TAFLOR_PLUGIN_BUNDLES="off"):
            _import_map, entries, html = self.render()
        preloads = re.findall(r'<link rel="modulepreload" href="([^"]+)"', html)
        self.assertEqual(
            [url for url in preloads if url.startswith(prefix)],
            [
                f"{prefix}main.js?v={version}",
                f"{prefix}lib/x.js?v={version}",
            ],
        )


class OfflinePagesImportMapTest(SimpleTestCase):
    """The sandbox and the preview ship to production: everything they import is in the
    import map, so no module comes from the dev harness, which collectstatic leaves out."""

    def setUp(self):
        importmap.MODULES.reset()
        self.addCleanup(importmap.MODULES.reset)

    def test_every_import_of_the_offline_pages_is_in_the_import_map(self):
        versions = importmap.module_versions()
        for entry, expected in (
            (
                "table/js/sandbox/main.js",
                {"table/js/sandbox/SandboxSync.js", "table/js/OfflineSync.js"},
            ),
            ("table/js/preview/main.js", {"table/js/preview/PreviewSync.js"}),
        ):
            with self.subTest(entry=entry):
                seen = set()
                pending = [entry]
                while pending:
                    module = pending.pop()
                    if module in seen:
                        continue
                    seen.add(module)
                    self.assertIn(module, versions)
                    with open(finders.find(module), encoding="utf-8") as file:
                        source = file.read()
                    for match in IMPORT.finditer(source):
                        pending.append(
                            posixpath.normpath(
                                posixpath.join(posixpath.dirname(module), match["path"])
                            )
                        )
                self.assertLessEqual(expected, seen)
                self.assertFalse(
                    [module for module in seen if module.startswith("table/js/dev/")]
                )
