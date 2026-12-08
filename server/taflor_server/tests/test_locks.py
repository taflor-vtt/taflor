"""Game plugin locks (``locks``, SPEC §7.4, §10.5, §10.6): what a game
stores, how its lock resolves, the checks of a change and the page and state
that read it."""

import json
import os
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from taflor_protocol import validator

from taflor_server import api, bundled, extensions, importmap, locks
from taflor_server.installs import staging, validate
from taflor_server.installs.storage import plugins_root
from taflor_server.installs.tests.archives import plugin
from taflor_server.models import Game, PluginRecord
from taflor_server.testing.fixtures import make_game
from taflor_server.tests.utils import add_extension, create_table_world

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "plugins"
STATE_ITEM = (
    "https://taflor.org/schemas/protocol/v3/state.json#/properties/plugins/items"
)
PAGE_ITEM = "https://taflor.org/schemas/page-config/v1.json#/$defs/pluginEntry"
EVERY_TIER = {
    "plugins": {
        "sources": ["bundled", "folder", "zip"],
        "allow_tiers": ["content", "skin", "iframe", "module"],
    }
}
CODE = {"kind": "client", "api": "^1.0", "entry": "main.js"}
MAIN = b'import "./lib.js";\nexport default { activate() {} };\n'
LIB = b"export const glow = 1;\n"


def code_plugin(plugin_id, version="1.0.0", **fields):
    """A module (T3) plugin's files: an entry that imports one module."""
    return plugin(
        {"main.js": MAIN, "lib.js": LIB, "data/inks.json": {"teal": {"label": "Teal"}}},
        id=plugin_id,
        version=version,
        **{**CODE, "contributes": {"noteInks": {"data": "data/inks.json"}}, **fields},
    )


class InstallMixin:
    """A plugin data directory of the test's own, every tier allowed, and
    ``install``."""

    def setUp(self):
        super().setUp()
        self.data_dir = Path(tempfile.mkdtemp())
        self.addCleanup(self._remove_data_dir)
        settings = override_settings(
            TABLE_DATA_DIR=str(self.data_dir), TABLE_PLUGINS=EVERY_TIER
        )
        settings.enable()
        self.addCleanup(settings.disable)
        locks.forget_installed_assets()
        self.addCleanup(locks.forget_installed_assets)

    def _remove_data_dir(self):
        for directory, folders, _files in os.walk(self.data_dir):
            os.chmod(directory, 0o755)
            for name in folders:
                os.chmod(os.path.join(directory, name), 0o755)
        shutil.rmtree(self.data_dir)

    def install(self, files, game=None, **record):
        """Install ``files`` as the services would: checked, staged,
        committed and recorded. ``record`` overrides record fields."""
        checked = validate.check(files)
        root = plugins_root()
        staged = staging.stage(root, checked, source={"type": "zip"})
        staging.commit(root, staged, game=game.key if game else None)
        fields = {
            "plugin_id": checked.id,
            "version": checked.version,
            "kind": checked.kind,
            "tier": checked.tier,
            "sha256": checked.sha256,
            "manifest": checked.manifest,
            "game": game,
            "source": {"type": "zip"},
            **record,
        }
        return PluginRecord.objects.create(**fields)


class LockTestCase(InstallMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.game = make_game()

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(locks.LockRefused) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        return caught.exception.message

    def reload(self):
        return Game.objects.get(pk=self.game.pk)


class DefaultLockTests(LockTestCase):
    def test_a_game_that_stores_nothing_gets_the_bundled_lock_without_a_query(self):
        for settings in ({}, {"plugins": {"off": [], "pins": {}}}, {"plugins": "junk"}):
            self.game.settings = settings
            with self.assertNumQueries(0):
                lock = locks.resolve(self.game)
            self.assertTrue(lock.is_default)
            self.assertEqual(lock.entries(), bundled.lock())
            self.assertEqual(lock.page_entries(), bundled.page_entries())
            self.assertEqual(lock.ids(), bundled.plugin_ids())
        self.assertEqual(
            importmap.import_map_json(locks.resolve(self.game)),
            importmap.import_map_json(),
        )

    def test_new_games_get_the_same_lock_as_old_ones(self):
        # The standalone new_game: standalone/tests/test_games.py.
        old = locks.resolve(self.game)
        created = api.create_game("fresh", "Fresh")
        self.assertNotIn("plugins", created.settings)
        lock = locks.resolve(created)
        self.assertEqual(
            (lock.entries(), lock.page_entries()), (old.entries(), old.page_entries())
        )


class EnableTests(LockTestCase):
    def test_an_installed_plugin_joins_with_its_urls_and_integrity(self):
        self.install(code_plugin("glow"))
        lock = locks.enable(self.game, "glow")
        self.assertEqual(
            locks.stored(self.reload()), {"off": [], "pins": {"glow": "1.0.0"}}
        )
        entry = next(entry for entry in lock.entries() if entry["id"] == "glow")
        base = locks.plugin_base("glow", "1.0.0")
        self.assertTrue(base.endswith("/plugins/glow/1.0.0/"))
        self.assertEqual(
            entry,
            {
                "id": "glow",
                "version": "1.0.0",
                "url": f"{base}main.js",
                "integrity": bundled.integrity_of_bytes(MAIN),
                "settings": {},
                "scope": "instance",
                "base": base,
            },
        )
        # Client plugins first by kind, then by id: glow among the bundled clients.
        ids = lock.ids()
        self.assertEqual(set(ids), {*bundled.plugin_ids(), "glow"})
        _check(STATE_ITEM, lock.entries())
        page = next(entry for entry in lock.page_entries() if entry["id"] == "glow")
        self.assertEqual(page["manifest"]["kind"], "client")
        self.assertRegex(page["asset_version"], r"^[0-9a-f]{12}$")
        _check(PAGE_ITEM, lock.page_entries())

    def test_the_page_entry_carries_the_declared_messages(self):
        # An offline page's OfflineSync learns them from there (plugins/offline.js).
        message = {
            "name": "cry",
            "mode": "relay",
            "roles": ["gm", "player"],
            "schema": "messages/cry.json",
            "rate": "5/s",
        }
        files = {
            "main.js": MAIN,
            "lib.js": LIB,
            "messages/cry.json": {"type": "object"},
        }
        self.install(
            plugin(
                files,
                id="glow",
                version="1.0.0",
                **CODE,
                protocol=[3],
                messages=[message],
            )
        )
        lock = locks.enable(self.game, "glow")
        page = next(entry for entry in lock.page_entries() if entry["id"] == "glow")
        self.assertEqual(page["manifest"]["messages"], [message])
        _check(PAGE_ITEM, lock.page_entries())

    def test_the_newest_version_unless_one_is_named(self):
        self.install(code_plugin("glow"))
        self.install(code_plugin("glow", "1.10.0"))
        self.install(code_plugin("glow", "1.9.0"))
        locks.enable(self.game, "glow")
        self.assertEqual(locks.stored(self.reload())["pins"], {"glow": "1.10.0"})
        locks.enable(self.game, "glow", "1.0.0")
        self.assertEqual(locks.stored(self.reload())["pins"], {"glow": "1.0.0"})

    def test_installing_a_new_version_changes_no_lock(self):
        self.install(code_plugin("glow"))
        locks.enable(self.game, "glow")
        before = locks.resolve(self.reload()).entries()
        self.install(code_plugin("glow", "2.0.0"))
        self.assertEqual(locks.resolve(self.reload()).entries(), before)
        # An update moves it, a rollback moves it back.
        locks.pin(self.game, "glow", "2.0.0")
        self.assertIn("glow@2.0.0", _versions(locks.resolve(self.reload())))
        locks.pin(self.game, "glow", "1.0.0")
        self.assertIn("glow@1.0.0", _versions(locks.resolve(self.reload())))

    def test_bundled_plugins_switch_off_and_on(self):
        bundled_id = bundled.plugin_ids()[-1]
        lock = locks.disable(self.game, bundled_id)
        self.assertEqual(
            lock.ids(),
            tuple(i for i in bundled.plugin_ids() if i != bundled_id),
            "in bundled order",
        )
        self.assertEqual(locks.stored(self.reload())["off"], [bundled_id])
        locks.enable(self.game, bundled_id)
        self.assertNotIn(
            "plugins", self.reload().settings, "the empty value is no value"
        )

    def test_a_game_scoped_install_wins_and_says_so(self):
        self.install(
            plugin(
                {"inks.json": {"teal": {"label": "Teal"}}},
                id="inks",
                contributes={"noteInks": {"data": "inks.json"}},
            ),
            game=self.game,
        )
        lock = locks.enable(self.game, "inks")
        entry = next(entry for entry in lock.entries() if entry["id"] == "inks")
        self.assertEqual(entry["scope"], "game")
        self.assertEqual(
            entry["base"], locks.plugin_base("inks", "1.0.0", self.game.key)
        )
        self.assertIsNone(entry["url"])
        other = make_game()
        self.refused(locks.UNKNOWN, locks.enable, other, "inks")


class RefusalTests(LockTestCase):
    def test_a_missing_requirement(self):
        self.install(code_plugin("glow", requires=[{"id": "spark", "version": "^1.0"}]))
        message = self.refused(locks.MISSING, locks.enable, self.game, "glow")
        self.assertIn("spark", message)
        self.assertNotIn("plugins", self.reload().settings)

    def test_a_requirement_out_of_range(self):
        self.install(code_plugin("glow", requires=[{"id": "dice", "version": "^9.0"}]))
        self.refused(locks.RANGE, locks.enable, self.game, "glow")

    def test_a_cycle(self):
        self.install(code_plugin("glow", loadAfter=["spark"]))
        self.install(code_plugin("spark", loadAfter=["glow"]))
        self.install(code_plugin("ember", loadAfter=["glow"]))
        locks.enable(self.game, "glow")
        locks.enable(self.game, "ember")
        self.refused(locks.CYCLE, locks.enable, self.game, "spark")
        # In a lock written before, only the cycle's plugins are left out, not ember after it.
        Game.objects.filter(pk=self.game.pk).update(
            settings={
                "plugins": {
                    "off": [],
                    "pins": {"glow": "1.0.0", "spark": "1.0.0", "ember": "1.0.0"},
                }
            }
        )
        with self.assertLogs("taflor_server.locks", "WARNING"):
            lock = locks.resolve(self.reload())
        self.assertEqual(
            sorted((drop.plugin_id, drop.code) for drop in lock.drops),
            [("glow", "cycle"), ("spark", "cycle")],
        )
        self.assertIn("ember", lock.ids())

    def test_conflicts_either_way(self):
        self.install(code_plugin("glow", conflicts=[{"id": "dice", "version": "*"}]))
        self.refused(locks.CONFLICT, locks.enable, self.game, "glow")
        self.install(code_plugin("spark"))
        self.install(
            code_plugin("ember", conflicts=[{"id": "spark", "version": "^1.0"}])
        )
        locks.enable(self.game, "ember")
        self.refused(locks.CONFLICT, locks.enable, self.game, "spark")

    def test_api_and_protocol_ranges(self):
        record = self.install(code_plugin("glow"))
        record.manifest = {**record.manifest, "api": "^2.0"}
        record.save()
        self.assertIn(
            "plugin API ^2.0",
            self.refused(locks.RANGE, locks.enable, self.game, "glow"),
        )
        record.manifest = {**record.manifest, "api": "^1.0", "protocol": [1, 2]}
        record.save()
        self.refused(locks.RANGE, locks.enable, self.game, "glow")

    def test_a_tier_the_policy_does_not_allow(self):
        self.install(code_plugin("glow"))
        with override_settings(
            TABLE_PLUGINS={"plugins": {"allow_tiers": ["content", "skin"]}}
        ):
            self.refused(locks.TIER, locks.enable, self.game, "glow")
            # Bundled code plugins are never held to allow_tiers (review-M2-1).
            self.assertEqual(locks.resolve(self.game).ids(), bundled.plugin_ids())

    def test_unknown_plugins_and_versions(self):
        self.refused(locks.UNKNOWN, locks.enable, self.game, "nowhere")
        self.install(code_plugin("glow"))
        self.refused(locks.UNKNOWN, locks.enable, self.game, "glow", "3.0.0")
        self.refused(locks.UNKNOWN, locks.pin, self.game, "glow", "1.0.0")
        self.refused(
            locks.UNKNOWN, locks.enable, self.game, bundled.plugin_ids()[0], "0.0.1"
        )

    def test_required_and_needed_plugins_stay_on(self):
        self.install(code_plugin("glow", requires=[{"id": "dice", "version": "*"}]))
        locks.enable(self.game, "glow")
        self.assertIn(
            "glow", self.refused(locks.NEEDED, locks.disable, self.game, "dice")
        )
        target = bundled.plugin_ids()[-1]
        with override_settings(
            TABLE_PLUGINS={
                **EVERY_TIER,
                "plugins": {**EVERY_TIER["plugins"], "required": [target]},
            }
        ):
            self.refused(locks.REQUIRED, locks.disable, self.game, target)
            # A required plugin listed in "off" stays on.
            Game.objects.filter(pk=self.game.pk).update(
                settings={"plugins": {"off": [target], "pins": {}}}
            )
            self.assertIn(target, locks.resolve(self.reload()).ids())


class ExtensionRequirementTests(LockTestCase):
    """``requires`` with ``type: "server-extension"`` (§7.3, §9.2): the extension is active,
    in range and enabled for the game."""

    @staticmethod
    def needs(extension_id, version="^1.0"):
        return [{"id": extension_id, "version": version, "type": "server-extension"}]

    def test_an_extension_this_server_lacks_or_has_failed(self):
        self.install(code_plugin("glow", requires=self.needs("pbta")))
        message = self.refused(locks.MISSING, locks.enable, self.game, "glow")
        self.assertIn("pbta", message)
        add_extension(self, "pbta", status=extensions.FAILED)
        self.refused(locks.MISSING, locks.enable, self.game, "glow")

    def test_an_instance_wide_extension_in_range(self):
        add_extension(self, "pbta")
        self.install(code_plugin("glow", requires=self.needs("pbta")))
        self.install(code_plugin("spark", requires=self.needs("pbta", "^2.0")))
        self.assertIn("glow", locks.enable(self.game, "glow").ids())
        message = self.refused(locks.RANGE, locks.enable, self.game, "spark")
        self.assertIn("1.0.0", message)

    def test_the_plugins_own_extension_even_with_its_id(self):
        # A system plugin and its extension share the id: no cycle, no order.
        add_extension(self, "glow", plugin="glow")
        self.install(code_plugin("glow", requires=self.needs("glow")))
        lock = locks.enable(self.game, "glow")
        self.assertIn("glow", lock.ids())
        self.assertIn("glow", extensions.enabled_ids(lock))

    def test_no_bundled_plugin_requires_one(self):
        # So the default lock, which isn't settled, never loads one without its extension: a
        # host's own plugin counts as bundled (review E7).
        from taflor_server.tests.test_host_plugins import host_plugins, load

        root = host_plugins(self, ("host-rules", {"requires": self.needs("pbta")}))
        with self.assertRaisesRegex(
            bundled.BundledPluginError,
            "host-rules: requires the server extension 'pbta'",
        ):
            load(root)

    def test_an_extension_of_another_plugin_comes_with_that_plugin(self):
        add_extension(self, "pbta", plugin="spark")
        self.install(code_plugin("spark"))
        self.install(code_plugin("glow", requires=self.needs("pbta")))
        self.refused(locks.MISSING, locks.enable, self.game, "glow")
        locks.enable(self.game, "spark")
        self.assertIn("glow", locks.enable(self.game, "glow").ids())
        # Switching spark off would take the extension and so glow with it.
        self.refused(locks.NEEDED, locks.disable, self.game, "spark")


class ReadTimeTests(LockTestCase):
    """What an upgrade broke is left out when the lock is read, and nothing is
    written, so a fix brings it back."""

    def bundle(self, version="1.2.0", extra=()):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        for name in ("fixture-base", *extra):
            shutil.copytree(FIXTURES / name, folder / name)
        manifest = json.loads(
            (folder / "fixture-base" / "table-plugin.json").read_text()
        )
        manifest["version"] = version
        (folder / "fixture-base" / "table-plugin.json").write_text(json.dumps(manifest))
        return bundled.discover(folder)

    def test_a_bumped_bundled_plugin_breaks_a_pin_and_its_dependents(self):
        self.install(
            code_plugin("glow", requires=[{"id": "fixture-base", "version": "^1.0"}])
        )
        self.install(code_plugin("spark", requires=[{"id": "glow", "version": "^1.0"}]))
        with bundled.using(self.bundle("1.2.0")):
            locks.enable(self.game, "glow")
            locks.enable(self.game, "spark")
            stored = self.reload().settings
            self.assertEqual(
                locks.resolve(self.reload()).ids(), ("fixture-base", "glow", "spark")
            )
        with (
            bundled.using(self.bundle("2.0.0")),
            self.assertLogs("taflor_server.locks", "WARNING") as logs,
        ):
            lock = locks.resolve(self.reload())
            self.assertEqual(lock.ids(), ("fixture-base",))
            self.assertEqual(
                _versions(lock), ["fixture-base@2.0.0"], "the new version at once"
            )
            self.assertEqual(
                [(drop.plugin_id, drop.code) for drop in lock.drops],
                [("glow", locks.RANGE), ("spark", locks.MISSING)],
            )
            _check(STATE_ITEM, lock.entries())
        self.assertIn("glow 1.0.0 left out of the lock (range)", logs.output[0])
        self.assertEqual(self.reload().settings, stored, "the pins aren't written")

    def test_a_bundled_plugin_a_release_adds_is_on(self):
        with bundled.using(self.bundle()):
            locks.disable(self.game, "fixture-base")
        with bundled.using(self.bundle(extra=["fixture-skin"])):
            self.assertEqual(locks.resolve(self.reload()).ids(), ("fixture-skin",))

    def test_a_stale_off_id_is_ignored_and_left_out_at_the_next_write(self):
        Game.objects.filter(pk=self.game.pk).update(
            settings={"plugins": {"off": ["gone"], "pins": {}}}
        )
        self.assertEqual(locks.resolve(self.reload()).ids(), bundled.plugin_ids())
        locks.disable(self.reload(), bundled.plugin_ids()[-1])
        self.assertEqual(locks.stored(self.reload())["off"], [bundled.plugin_ids()[-1]])

    def test_removed_records_and_changed_files(self):
        record = self.install(code_plugin("glow"))
        locks.enable(self.game, "glow")
        folder = staging.target_of(plugins_root(), "glow", "1.0.0")
        os.chmod(folder, 0o755)
        os.chmod(folder / "lib.js", 0o644)
        (folder / "lib.js").write_text("evil()")
        locks.forget_installed_assets()
        with self.assertLogs("taflor_server.locks", "WARNING"):
            lock = locks.resolve(self.reload())
        self.assertEqual(
            [(drop.plugin_id, drop.code) for drop in lock.drops],
            [("glow", locks.FILES)],
        )
        record.delete()
        self.assertEqual(locks.resolve(self.reload()).drops[0].code, locks.UNKNOWN)

    def test_safe_mode_drops_installed_plugins_without_writing(self):
        self.install(code_plugin("glow"))
        locks.enable(self.game, "glow")
        with mock.patch.dict(os.environ, {"TABLE_SAFE_MODE": "1"}):
            lock = locks.resolve(self.reload())
        self.assertEqual(lock.ids(), bundled.plugin_ids())
        self.assertEqual(lock.drops[0].code, locks.SAFE_MODE)
        with override_settings(
            TABLE_PLUGINS={**EVERY_TIER, "security": {"safe_mode": True}}
        ):
            self.assertNotIn("glow", locks.resolve(self.reload()).ids())
        self.assertIn("glow", locks.resolve(self.reload()).ids())


class WriteTests(LockTestCase):
    def test_a_lock_change_keeps_another_key_written_meanwhile(self):
        self.install(code_plugin("glow"))
        stale = self.reload()
        Game.objects.filter(pk=self.game.pk).update(settings={"manual_rolls": "all"})
        locks.enable(stale, "glow")
        settings = self.reload().settings
        self.assertEqual(settings["manual_rolls"], "all")
        self.assertEqual(settings["plugins"]["pins"], {"glow": "1.0.0"})
        self.assertEqual(
            stale.settings, settings, "the caller's game is brought up to date"
        )

    def test_the_write_locks_the_game_row(self):
        self.install(code_plugin("glow"))
        with CaptureQueriesContext(connection) as queries:
            locks.enable(self.game, "glow")
        self.assertTrue(
            any("FOR UPDATE" in query["sql"] for query in queries.captured_queries)
        )

    def test_enabling_games_and_pinned_versions(self):
        self.install(code_plugin("glow"))
        self.install(code_plugin("glow", "2.0.0"))
        other = make_game()
        locks.enable(self.game, "glow", "1.0.0")
        locks.enable(other, "glow", "2.0.0")
        self.assertEqual(set(locks.enabling_games("glow")), {self.game, other})
        self.assertEqual(list(locks.enabling_games("glow", "2.0.0")), [other])
        self.assertEqual(
            list(locks.enabling_games("glow", game=self.game)), [self.game]
        )
        self.assertEqual(locks.pinned_versions("glow"), {"1.0.0", "2.0.0"})
        self.assertEqual(locks.pinned_versions("spark"), set())

    def test_update_all_games_and_disable_everywhere(self):
        self.install(code_plugin("glow"))
        self.install(
            code_plugin("glow", "2.0.0", requires=[{"id": "spark", "version": "^1.0"}])
        )
        self.install(code_plugin("spark"))
        other = make_game()
        locks.enable(self.game, "glow", "1.0.0")
        locks.enable(other, "glow", "1.0.0")
        locks.enable(other, "spark")
        moved, left = locks.update_all_games("glow", "2.0.0")
        self.assertEqual(moved, [other])
        self.assertEqual(
            [(game, error.code) for game, error in left], [(self.game, locks.MISSING)]
        )
        changed, refused = locks.disable_everywhere("spark")
        self.assertEqual(
            (changed, [(game, error.code) for game, error in refused]),
            ([], [(other, locks.NEEDED)]),
        )
        changed, refused = locks.disable_everywhere("glow")
        self.assertEqual(
            (sorted(game.pk for game in changed), refused),
            (sorted([self.game.pk, other.pk]), []),
        )
        self.assertEqual(list(locks.enabling_games("glow")), [])


class PageTests(LockTestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.install(code_plugin("glow"))
        locks.enable(self.game, "glow")
        self.client.force_login(self.gm)

    def test_the_page_loads_the_games_installed_plugins(self):
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )
        html = response.content.decode()
        config = json.loads(
            html.split('<script id="table-config" type="application/json">')[1].split(
                "</script>"
            )[0]
        )
        validator("page-config/v1.json").validate(config)
        entry = next(entry for entry in config["plugins"] if entry["id"] == "glow")
        base = locks.plugin_base("glow", "1.0.0")
        self.assertEqual((entry["base"], entry["scope"]), (base, "instance"))
        import_map = json.loads(
            html.split('<script type="importmap"')[1]
            .split(">", 1)[1]
            .split("</script>")[0]
        )
        self.assertEqual(import_map["imports"]["@plugin/glow/lib.js"], f"{base}lib.js")
        self.assertEqual(
            import_map["integrity"][f"{base}lib.js"], bundled.integrity_of_bytes(LIB)
        )
        self.assertIn(
            f'<link rel="modulepreload" href="{base}main.js" integrity="{entry["integrity"]}"',
            html,
        )
        self.assertIn(f'<link rel="modulepreload" href="{base}lib.js"', html)
        self.assertIn(
            f'<link rel="preload" href="{base}data/inks.json" as="fetch" crossorigin',
            html,
        )

    def test_table_ext_follows_the_lock(self):
        from taflor_server import table_settings

        self.table.refresh_from_db()
        self.assertIn("glow", table_settings.enabled_plugins(self.table))
        target = bundled.plugin_ids()[-1]
        locks.disable(self.game, target)
        self.table.refresh_from_db()
        self.assertNotIn(target, table_settings.enabled_plugins(self.table))

    def test_an_installed_plugin_costs_one_query_on_the_page(self):
        url = reverse("table:detail", kwargs={"pk": self.table.pk})
        # A first request fills what a host caches per process (the standalone
        # host's time zone), so both counts below start warm.
        self.client.get(url)
        with CaptureQueriesContext(connection) as with_plugin:
            self.client.get(url)
        Game.objects.filter(pk=self.game.pk).update(settings={})
        with CaptureQueriesContext(connection) as without:
            self.client.get(url)
        self.assertEqual(len(with_plugin) - len(without), 1)


def _versions(lock):
    return [f"{entry['id']}@{entry['version']}" for entry in lock.entries()]


def _check(schema_ref, entries):
    """Check ``entries`` against the item schema at ``schema_ref``."""
    checker = validator("protocol/v3/state.json")
    checker.evolve(schema={"type": "array", "items": {"$ref": schema_ref}}).validate(
        entries
    )
