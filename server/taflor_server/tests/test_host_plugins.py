"""A host's own plugins (``TABLE_HOST_PLUGIN_DIRS``, SPEC §2.3, §2.5, §10.5):
bundled plugins from directories outside taflor-server, under the same rules
as Taflor's: checked alike, ordered with them, their ids under their prefix,
served, in the import map and in the page, and no id taken twice."""

import json
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from taflor_server import bundled, table_settings
from taflor_server.tests.test_page_config import page_config
from taflor_server.tests.utils import create_table_world

#: A host's plugins: ``host-cloth`` (content, a cloth pattern) and
#: ``host-lantern`` (code, requires Taflor's ``dice``).
HOST_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "host-plugins"


def host_plugins(test, *extra):
    """A copy of the host's plugins in a directory outside taflor-server, with
    ``extra`` ``(id, manifest fields)`` plugins added; removed after the test."""
    directory = tempfile.TemporaryDirectory()
    test.addCleanup(directory.cleanup)
    root = Path(directory.name) / "host-plugins"
    shutil.copytree(HOST_FIXTURES, root)
    for plugin_id, fields in extra:
        (root / plugin_id).mkdir()
        (root / plugin_id / "table-plugin.json").write_text(
            json.dumps(
                {
                    "manifestVersion": 2,
                    "id": plugin_id,
                    "version": "1.0.0",
                    "kind": "content",
                    "title": {"en": plugin_id},
                    **fields,
                }
            )
        )
    return root


def load(*directories):
    """What the server reads with ``TABLE_HOST_PLUGIN_DIRS`` = ``directories``."""
    with override_settings(TABLE_HOST_PLUGIN_DIRS=[str(d) for d in directories]):
        return bundled.load()


class HostPluginDirsTests(SimpleTestCase):
    def setUp(self):
        self.root = host_plugins(self)

    def test_without_the_setting_only_taflors_plugins(self):
        self.assertEqual(bundled.host_plugin_dirs(), ())
        self.assertEqual(
            bundled.load().plugin_ids(),
            bundled.discover(bundled.PLUGINS_DIR).plugin_ids(),
        )

    def test_the_hosts_plugins_join_taflors_in_load_order(self):
        bundle = load(self.root)
        ids = bundle.plugin_ids()
        taflors = bundled.discover(bundled.PLUGINS_DIR).plugin_ids()
        self.assertEqual([i for i in ids if i in taflors], list(taflors))
        self.assertIn("host-cloth", ids)
        # Its requirement, one of Taflor's plugins, comes first (§7.4).
        self.assertLess(ids.index("dice"), ids.index("host-lantern"))
        self.assertEqual(
            bundle.by_id["host-lantern"].folder, self.root / "host-lantern"
        )

    def test_their_ids_are_under_their_prefix_as_everyones(self):
        with bundled.using(load(self.root)):
            self.assertIn("host-cloth:felt", bundled.ids("clothPatterns"))
            self.assertNotIn("felt", bundled.ids("clothPatterns"))
            self.assertIn("host-lantern:glow", bundled.ids("tableEffects"))
            self.assertIn("host-cloth:felt", table_settings.pattern_keys())
            self.assertIn(
                "host-lantern",
                table_settings.enabled_plugins(
                    SimpleNamespace(game=SimpleNamespace(settings={}))
                ),
            )

    def test_their_files_are_served_as_bundled_plugins_files(self):
        with bundled.using(load(self.root)):
            self.assertEqual(
                Path(finders.find("table/plugins/host-lantern/main.js")),
                self.root / "host-lantern" / "main.js",
            )
            self.assertEqual(
                Path(finders.find("table/plugins/host-cloth/tiles/felt.svg")),
                self.root / "host-cloth" / "tiles" / "felt.svg",
            )
            self.assertIsNone(
                bundled.served_file("table/plugins/host-cloth/../host-lantern/main.js")
            )
            listed = {
                path
                for path, _storage in bundled.BundledPluginsFinder().list([])
                if path.startswith("table/plugins/host-")
            }
            self.assertIn("table/plugins/host-lantern/i18n/en.json", listed)
            self.assertIn("table/plugins/host-cloth/patterns.json", listed)

    def test_an_id_of_taflors_is_refused(self):
        root = host_plugins(self, ("dice", {}))
        # The manifest's id must be its folder's name, so the copy is a "dice".
        with self.assertRaisesMessage(
            bundled.BundledPluginError,
            f"dice: {bundled.PLUGINS_DIR} and {root} both have a plugin of this id",
        ):
            load(root)

    def test_an_id_in_two_host_directories_is_refused(self):
        other = host_plugins(self)
        with self.assertRaisesMessage(
            bundled.BundledPluginError,
            f"host-cloth: {self.root} and {other} both have a plugin of this id",
        ):
            load(self.root, other)

    def test_the_same_checks_as_taflors(self):
        root = host_plugins(
            self,
            ("host-broken", {"requires": [{"id": "elsewhere", "version": "^1.0"}]}),
        )
        with self.assertRaisesMessage(
            bundled.BundledPluginError,
            "host-broken: requires 'elsewhere', which is not bundled",
        ):
            load(root)
        (root / "host-broken" / "table-plugin.json").write_text('{"id": "host-broken"}')
        with self.assertRaisesMessage(bundled.BundledPluginError, "host-broken: "):
            load(root)

    def test_the_setting_lists_existing_directories(self):
        missing = self.root / "missing"
        with self.assertRaisesMessage(
            bundled.BundledPluginError,
            f"TABLE_HOST_PLUGIN_DIRS names what is no directory: {missing}",
        ):
            load(self.root, missing)
        for value in (str(self.root), [None], None, 1, {str(self.root): 1}):
            with (
                self.subTest(value=value),
                override_settings(TABLE_HOST_PLUGIN_DIRS=value),
                self.assertRaisesMessage(
                    bundled.BundledPluginError, "a list of directories was expected"
                ),
            ):
                bundled.load()


@override_settings(TAFLOR_PLUGIN_BUNDLES="off", STATIC_URL="/static/")
class HostPluginsPageTests(TestCase):
    """The table page loads the host's plugins as it loads Taflor's."""

    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.root = host_plugins(self)

    def test_a_hosts_content_and_code_plugin_are_in_the_page(self):
        self.client.force_login(self.gm)
        with bundled.using(load(self.root)):
            response = self.client.get(self.url)
            lock = bundled.lock()
            imports = bundled.import_map()["imports"]
        config = page_config(response)
        entries = {entry["id"]: entry for entry in config["plugins"]}
        self.assertEqual(list(entries), [entry["id"] for entry in lock])
        lantern, cloth = entries["host-lantern"], entries["host-cloth"]
        self.assertEqual(
            lantern["url"],
            f"/static/table/plugins/host-lantern/main.js?v={lantern['asset_version']}",
        )
        self.assertTrue(lantern["integrity"].startswith("sha384-"))
        self.assertEqual(lantern["manifest"]["contributes"], {"tableEffects": ["glow"]})
        self.assertIsNone(cloth["url"])
        self.assertEqual(
            cloth["manifest"]["contributes"]["clothPatterns"]["names"], ["felt"]
        )
        self.assertEqual(
            imports["@plugin/host-lantern/main.js"],
            f"/static/table/plugins/host-lantern/main.js?v={lantern['asset_version']}",
        )
        self.assertContains(response, "@plugin/host-lantern/main.js")
        self.assertContains(
            response,
            f"/static/table/plugins/host-cloth/patterns.json?v={cloth['asset_version']}",
        )
