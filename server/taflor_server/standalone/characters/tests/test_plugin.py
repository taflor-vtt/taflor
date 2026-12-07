"""The characters app's host plugin, ``standalone-characters`` (design-ex §6): the standalone
settings list its directory, and the server reads it with Taflor's bundled plugins under the same
checks. Its overlays are tested in ``tests/js/test_standalone_characters.mjs``."""

from pathlib import Path

from django.test import SimpleTestCase, override_settings

from taflor_server import bundled
from taflor_server.standalone import settings as standalone_settings

PLUGIN_DIRS = standalone_settings.TABLE_HOST_PLUGIN_DIRS


class HostPluginTests(SimpleTestCase):
    def test_the_standalone_settings_list_the_apps_plugin_directory(self):
        self.assertEqual(
            [Path(d) for d in PLUGIN_DIRS],
            [Path(__file__).resolve().parent.parent / "table_plugins"],
        )
        self.assertTrue(
            (
                Path(PLUGIN_DIRS[0]) / "standalone-characters" / "table-plugin.json"
            ).is_file()
        )

    def test_the_server_reads_it_beside_taflors_plugins(self):
        with override_settings(TABLE_HOST_PLUGIN_DIRS=PLUGIN_DIRS):
            found = bundled.load()
        plugin = found.by_id["standalone-characters"]
        self.assertEqual(plugin.entry, "main.js")
        self.assertEqual(
            plugin.manifest["contributes"], {"tokenOverlays": ["condition", "npc"]}
        )
        with bundled.using(found):
            self.assertEqual(
                [
                    i
                    for i in bundled.ids("tokenOverlays")
                    if i.startswith("standalone-")
                ],
                ["standalone-characters:condition", "standalone-characters:npc"],
            )

    def test_the_tests_see_what_a_preconfigured_host_sees(self):
        self.assertNotIn("standalone-characters", bundled.load().by_id)
