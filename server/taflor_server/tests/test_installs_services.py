"""The install services (SPEC §10, M2-8): install, review, commit, remove, verify, preinstall
and the lock changes, over local folders, uploads, a local catalogue and a GitHub stub. No
network: ``installs.fetch`` is replaced by a router of canned answers."""

import dataclasses
import hashlib
import json
import os
import shutil
import sys
import tempfile
import types
from contextlib import ExitStack
from pathlib import Path
from unittest import mock

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

import taflor_server
from taflor_server.installs import fetch as net
from taflor_server.installs import game_scope, services, staging
from taflor_server.installs import review as reviews
from taflor_server.installs.fetch import FetchError
from taflor_server.installs.policy import STANDALONE_DEFAULTS
from taflor_server.installs.services import OPERATOR, Refused
from taflor_server.installs.tests.archives import plugin, zipped
from taflor_server.models import (
    AuditEntry,
    Document,
    PluginRecord,
    RemovedPluginVersion,
    TableObject,
    UserPrefs,
)
from taflor_server.testing.fixtures import make_game, make_table, make_user

CATALOG = "https://plugins.example.org/index.json"


def standalone(**plugins):
    """The standalone policy with ``plugins`` keys changed."""
    return {
        "plugins": {**STANDALONE_DEFAULTS["plugins"], **plugins},
        "security": dict(STANDALONE_DEFAULTS["security"]),
    }


def module(version="1.0.0", **fields):
    """A module (T3) plugin ``lantern``."""
    return plugin(
        {"main.js": "export default {activate() {}}"},
        id="lantern",
        version=version,
        kind="client",
        api="^1.0",
        entry="main.js",
        **fields,
    )


class FakeLocks(types.ModuleType):
    """``taflor_server.locks`` as M2-5 agreed it, with the pins in memory."""

    class LockRefused(Exception):
        def __init__(self, code, message):
            super().__init__(message)
            self.code, self.message = code, message

    def __init__(self):
        super().__init__("taflor_server.locks")
        self.pins = {}  # game pk -> {plugin id: version}
        self.forgotten = 0
        self.warmed = []
        self.refuse = None

    def _game_pins(self, game):
        return self.pins.setdefault(game.pk, {})

    def stored(self, game):
        return {"off": [], "pins": dict(self._game_pins(game))}

    def enabling_games(self, plugin_id, version=None, game=None):
        from taflor_server.models import Game

        keys = [
            pk
            for pk, pins in self.pins.items()
            if plugin_id in pins and (version is None or pins[plugin_id] == version)
        ]
        games = Game.objects.filter(pk__in=keys)
        return games.filter(pk=game.pk) if game is not None else games

    def forget_installed_assets(self):
        self.forgotten += 1

    def warm(self, record):
        self.warmed.append(f"{record.plugin_id}@{record.version}")

    def pinned_versions(self, plugin_id):
        return {pins[plugin_id] for pins in self.pins.values() if plugin_id in pins}

    def _check(self):
        if self.refuse:
            raise self.LockRefused(*self.refuse)

    def enable(self, game, plugin_id, version=None):
        self._check()
        self._game_pins(game)[plugin_id] = version or "1.0.0"
        return "lock"

    def disable(self, game, plugin_id):
        self._check()
        self._game_pins(game).pop(plugin_id, None)
        return "lock"

    def pin(self, game, plugin_id, version):
        self._check()
        self._game_pins(game)[plugin_id] = version
        return "lock"

    def disable_everywhere(self, plugin_id):
        games = list(self.enabling_games(plugin_id))
        for game in games:
            self._game_pins(game).pop(plugin_id)
        return games, []

    def update_all_games(self, plugin_id, version):
        games = list(self.enabling_games(plugin_id))
        for game in games:
            self._game_pins(game)[plugin_id] = version
        return games, []


class Network:
    """Canned answers by URL for ``installs.fetch``."""

    def __init__(self):
        self.answers = {}

    def fetch(self, url, **options):
        if url not in self.answers:
            raise FetchError(f"no answer for {url}", status=404)
        return self.answers[url]

    def fetch_json(self, url, **options):
        return json.loads(self.fetch(url, **options))

    def publish(
        self, files, version, base="https://plugins.example.org/lantern", sha=True
    ):
        """A manifest URL and its download for ``files``; the manifest's URL."""
        data = zipped(files)
        manifest = dict(json.loads(files["table-plugin.json"]))
        manifest["download"] = f"{base}/{version}.zip"
        if sha:
            manifest["sha256"] = hashlib.sha256(data).hexdigest()
        url = f"{base}/{version}/table-plugin.json"
        self.answers[url] = json.dumps(manifest).encode()
        self.answers[manifest["download"]] = data
        return url, hashlib.sha256(data).hexdigest()

    def catalogue(self, plugin_id, entries):
        self.answers[CATALOG] = json.dumps(
            [{"id": plugin_id, "versions": entries}]
        ).encode()


class ServiceTestCase(TestCase):
    # Without the official registry of the defaults: a test that reads a catalogue names it.
    policy = standalone(catalogs=[])

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user("root", is_superuser=True, is_staff=True)
        cls.someone = make_user("someone")

    def setUp(self):
        self.data_dir = Path(tempfile.mkdtemp())
        self.addCleanup(self._clean)
        self.locks = FakeLocks()
        self.network = Network()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(
            override_settings(
                TABLE_PLUGINS=self.policy, TABLE_DATA_DIR=str(self.data_dir)
            )
        )
        stack.enter_context(
            mock.patch.dict(sys.modules, {"taflor_server.locks": self.locks})
        )
        stack.enter_context(
            mock.patch.object(taflor_server, "locks", self.locks, create=True)
        )
        stack.enter_context(mock.patch.object(net, "fetch", self.network.fetch))
        stack.enter_context(
            mock.patch.object(net, "fetch_json", self.network.fetch_json)
        )

    def _clean(self):
        for directory, _folders, _files in os.walk(self.data_dir):
            os.chmod(directory, 0o755)
        shutil.rmtree(self.data_dir)

    @property
    def root(self):
        return self.data_dir / "plugins"

    def upload(self, files, actor=None, **kwargs):
        return services.install(
            {"type": "zip", "upload": zipped(files), "filename": "p.zip"},
            actor=actor or self.admin,
            **kwargs,
        )

    def installed(self, files, actor=None, trust_code=True, **kwargs):
        actor = actor or self.admin
        staged = self.upload(files, actor=actor, **kwargs)
        with self.captureOnCommitCallbacks(execute=True):
            return services.commit(staged, actor=actor, trust_code=trust_code)


class InstallTests(ServiceTestCase):
    def test_an_install_warms_the_files_after_the_commit(self):
        staged = self.upload(module())
        with self.captureOnCommitCallbacks() as callbacks:
            services.commit(staged, actor=self.admin, trust_code=True)
            self.assertEqual(self.locks.warmed, [])
        for callback in callbacks:
            callback()
        self.assertEqual(self.locks.warmed, ["lantern@1.0.0"])

    def test_an_upload_installs_unverified_with_its_record_files_and_audit_row(self):
        staged = self.upload(plugin({"a.json": {}}))
        self.assertTrue(staged.path.is_dir())
        self.assertIn(".staging", staged.path.parts)
        info = services.review(staged)
        self.assertEqual(info["tier"], "content")
        self.assertFalse(info["verified"])
        self.assertIsNone(info["update_of"])
        record = services.commit(staged, actor=self.admin)
        self.assertEqual(
            (record.plugin_id, record.version, record.tier),
            ("moss", "1.0.0", "content"),
        )
        self.assertFalse(record.verified)
        self.assertEqual(record.installed_by, self.admin)
        folder = self.root / "moss" / "1.0.0"
        self.assertTrue((folder / "a.json").is_file())
        self.assertTrue(staging.is_read_only(folder))
        self.assertFalse(staged.path.exists())
        install = json.loads((folder / staging.INSTALL_FILE).read_text())
        self.assertEqual(install["sha256"], record.sha256)
        self.assertFalse(install["verified"])
        row = AuditEntry.objects.get()
        self.assertEqual(
            (row.action, row.target, row.actor, row.sha256),
            ("plugin.install", "moss@1.0.0", self.admin, record.sha256),
        )
        self.assertEqual(row.detail["verified"], False)

    def test_a_game_scoped_install_has_its_own_namespace(self):
        game = make_game()
        record = self.installed(plugin({"a.json": {}}), game=game)
        self.assertEqual(record.game, game)
        self.assertTrue(
            (self.root / "g" / game.key / "moss" / "1.0.0" / "a.json").is_file()
        )
        # The instance may install another moss 1.0.0: another namespace.
        self.installed(plugin({"a.json": {"other": 1}}))
        self.assertEqual(PluginRecord.objects.count(), 2)
        self.assertEqual(services.verify(), [])
        with self.assertRaises(Refused) as refused:
            self.upload(module(), game=game)
        self.assertEqual(refused.exception.code, "tier")

    def test_bundled_is_no_source(self):
        with self.assertRaises(Refused) as refused:
            services.install({"type": "bundled", "id": "dice"}, actor=self.admin)
        self.assertEqual(refused.exception.code, "source")

    def test_the_same_version_with_other_bytes_is_refused(self):
        self.installed(plugin({"a.json": {}}))
        with self.assertRaises(Refused) as refused:
            self.upload(plugin({"a.json": {"other": 1}}))
        self.assertEqual(refused.exception.code, "invalid")
        self.assertIn("installed already with other bytes", refused.exception.errors[0])
        with self.assertRaises(Refused) as refused:
            self.upload(plugin({"a.json": {}}))
        self.assertEqual(refused.exception.code, "installed")
        self.assertEqual(os.listdir(self.root / ".staging"), [])

    def test_a_removed_version_comes_back_only_with_the_same_bytes(self):
        game = make_game()
        first = self.installed(plugin({"a.json": {}}))
        with self.captureOnCommitCallbacks(execute=True):
            services.remove("moss", actor=self.admin)
        tombstone = RemovedPluginVersion.objects.get()
        self.assertEqual(
            (tombstone.plugin_id, tombstone.version, tombstone.game, tombstone.sha256),
            ("moss", "1.0.0", None, first.sha256),
        )
        with self.assertRaises(Refused) as refused:
            self.upload(plugin({"a.json": {"other": 1}}))
        self.assertEqual(refused.exception.code, "invalid")
        self.assertIn("a new build needs a new version", refused.exception.message)
        self.assertEqual(os.listdir(self.root / ".staging"), [])
        # Another namespace has its own immutability (§10.5).
        self.installed(plugin({"a.json": {"other": 1}}), game=game)
        # The same bytes come back, and a new version is fine.
        self.assertEqual(self.installed(plugin({"a.json": {}})).sha256, first.sha256)
        self.installed(plugin({"a.json": {"other": 1}}, version="1.0.1"))

    def test_a_pruned_version_leaves_a_tombstone(self):
        for version in ("1.0.0", "1.1.0", "1.2.0"):
            self.installed(module(version))
        self.assertEqual(
            list(RemovedPluginVersion.objects.values_list("version", flat=True)),
            ["1.0.0"],
        )
        rebuilt = module()
        rebuilt["main.js"] += b" // rebuilt"
        with self.assertRaises(Refused) as refused:
            self.upload(rebuilt)
        self.assertIn("a new build needs a new version", refused.exception.message)

    def test_a_gm_never_installs_from_a_folder_on_the_server(self):
        game = make_game()
        folder = self.data_dir / "src"
        folder.mkdir()
        for path, content in plugin({"a.json": {}}).items():
            (folder / path).write_bytes(content)
        with (
            mock.patch.object(services, "_is_game_gm", return_value=True),
            mock.patch.object(services, "_fetch") as fetch,
            self.assertRaises(Refused) as refused,
        ):
            services.install(
                {"type": "folder", "path": str(folder)}, actor=self.someone, game=game
            )
        self.assertEqual(refused.exception.code, "permission")
        fetch.assert_not_called()
        self.assertEqual(
            services.install_options(self.someone, game=game)["sources"], []
        )
        with mock.patch.object(services, "_is_game_gm", return_value=True):
            options = services.install_options(self.someone, game=game)
        self.assertNotIn("folder", options["sources"])
        self.assertEqual(options["tiers"], ["content"])
        self.assertEqual(services.install_options(self.someone)["sources"], [])

    def test_validation_errors_come_line_by_line(self):
        with self.assertRaises(Refused) as refused:
            self.upload(plugin({"a.py": "print()"}))
        self.assertEqual(refused.exception.code, "invalid")
        self.assertTrue(refused.exception.errors)

    def test_commit_checks_the_policy_again(self):
        staged = self.upload(plugin({"a.json": {}}))
        with override_settings(TABLE_PLUGINS=standalone(sources=["bundled", "folder"])):
            with self.assertRaises(Refused) as refused:
                services.commit(staged, actor=self.admin)
        self.assertEqual(refused.exception.code, "source")
        self.assertFalse(staged.path.exists())
        self.assertFalse(PluginRecord.objects.exists())

    def test_commit_checks_the_actor_again(self):
        staged = self.upload(plugin({"a.json": {}}))
        with self.assertRaises(Refused) as refused:
            services.commit(staged, actor=self.someone)
        self.assertEqual(refused.exception.code, "permission")

    def test_a_module_needs_trust(self):
        staged = self.upload(module())
        self.assertEqual(staged.tier, "module")
        with self.assertRaises(Refused) as refused:
            services.commit(staged, actor=self.admin)
        self.assertEqual(refused.exception.code, "trust")
        self.assertTrue(staged.path.is_dir())
        record = services.commit(staged, actor=self.admin, trust_code=True)
        self.assertEqual(record.tier, "module")

    def test_a_folder_installs_with_its_tree_hash(self):
        folder = self.data_dir / "src" / "moss"
        folder.mkdir(parents=True)
        for name, content in plugin({"a.json": {}}).items():
            (folder / name).write_bytes(content)
        staged = services.install(
            {"type": "folder", "path": str(folder)}, actor=OPERATOR
        )
        record = services.commit(staged, actor=OPERATOR)
        self.assertEqual(record.source, {"type": "folder", "path": str(folder)})
        self.assertIsNone(record.installed_by)
        self.assertIsNone(AuditEntry.objects.get().actor)

    def test_the_operator_is_the_admin_and_a_user_is_not(self):
        self.assertTrue(services.is_admin(OPERATOR))
        self.assertTrue(services.is_admin(self.admin))
        self.assertFalse(services.is_admin(self.someone))
        self.assertFalse(services.is_admin(None))


class SourceTests(ServiceTestCase):
    policy = standalone(catalogs=[CATALOG])

    def test_a_catalogue_install_is_verified(self):
        manifest, sha = self.network.publish(plugin({"a.json": {}}), "1.0.0")
        self.network.catalogue(
            "moss", [{"version": "1.0.0", "manifest": manifest, "sha256": sha}]
        )
        staged = services.install({"type": "catalog", "id": "moss"}, actor=self.admin)
        self.assertTrue(staged.verified)
        record = services.commit(staged, actor=self.admin)
        self.assertTrue(record.verified)
        self.assertEqual(record.source["catalog"], CATALOG)

    def test_a_catalogue_not_configured_is_refused(self):
        with self.assertRaises(Refused) as refused:
            services.install(
                {
                    "type": "catalog",
                    "id": "moss",
                    "catalog": "https://other.example/i.json",
                },
                actor=self.admin,
            )
        self.assertEqual(refused.exception.code, "source")

    def test_an_archive_with_another_version_than_its_source_is_refused(self):
        files = plugin({"a.json": {}}, version="1.0.1")
        manifest, sha = self.network.publish(files, "1.0.0")
        # The remote manifest says 1.0.0, the archive's own manifest 1.0.1.
        self.network.answers[manifest] = json.dumps(
            {
                **json.loads(files["table-plugin.json"]),
                "version": "1.0.0",
                "download": "https://plugins.example.org/lantern/1.0.0.zip",
                "sha256": sha,
            }
        ).encode()
        self.network.catalogue(
            "moss", [{"version": "1.0.0", "manifest": manifest, "sha256": sha}]
        )
        with self.assertRaises(Refused) as refused:
            services.install({"type": "catalog", "id": "moss"}, actor=self.admin)
        self.assertEqual(refused.exception.code, "invalid")

    def test_a_failing_source_is_refused_with_its_reason(self):
        with self.assertRaises(Refused) as refused:
            services.install(
                {"type": "manifest_url", "manifest": "https://nowhere.example/m.json"},
                actor=self.admin,
            )
        self.assertEqual(refused.exception.code, "fetch")

    def test_a_github_release_asset(self):
        files = module("1.2.0")
        data = zipped(files)
        api = "https://api.github.com/repos/someone/lantern"
        self.network.answers.update(
            {
                f"{api}/releases/latest": json.dumps(
                    {"tag_name": "v1.2.0", "assets": [{"name": "lantern.zip", "id": 7}]}
                ).encode(),
                f"{api}/commits/v1.2.0": json.dumps({"sha": "c" * 40}).encode(),
                f"{api}/releases/assets/7": data,
            }
        )
        staged = services.install(
            {"type": "github", "repo": "someone/lantern"}, actor=self.admin
        )
        record = services.commit(staged, actor=self.admin, trust_code=True)
        self.assertEqual(record.version, "1.2.0")
        self.assertEqual(record.source["commit"], "c" * 40)
        self.assertFalse(record.verified)

    def test_a_dev_link_needs_debug_and_is_not_copied(self):
        folder = self.data_dir / "src" / "lantern"
        folder.mkdir(parents=True)
        for name, content in module().items():
            (folder / name).write_bytes(content)
        source = {"type": "folder", "path": str(folder), "dev": True}
        with self.assertRaises(Refused):
            services.install(source, actor=self.admin)
        with override_settings(DEBUG=True):
            staged = services.install(source, actor=self.admin)
            self.assertTrue(staged.version.startswith("0.0.0-dev+"))
            record = services.commit(staged, actor=self.admin, trust_code=True)
        self.assertTrue(record.source["dev"])
        self.assertFalse((self.root / "lantern").exists())


class ReviewAndVersionTests(ServiceTestCase):
    def test_the_review_lists_the_names_each_registry_gets(self):
        manifest = {
            "contributes": {
                "clothPatterns": {"names": ["waves", "dots"], "data": "patterns.json"},
                "noteInks": {"data": "inks.json"},
                "pingStyles": ["ripple"],
                "objectKinds": {"clock": {"dataSchema": "clock.json"}},
            }
        }
        files = {"inks.json": b'{"teal": {}, "rust": {}}'}
        info = reviews.summary(
            manifest,
            tier="content",
            source={},
            sha256="",
            verified=False,
            files=files,
        )
        self.assertEqual(
            info["contributes"],
            {
                "clothPatterns": ["waves", "dots"],
                "noteInks": ["teal", "rust"],
                "objectKinds": ["clock"],
                "pingStyles": ["ripple"],
            },
        )
        # Without the files, a data-only contribution shows its data file.
        info = reviews.summary(
            manifest, tier="content", source={}, sha256="", verified=False
        )
        self.assertEqual(info["contributes"]["noteInks"], ["inks.json"])
        # A path as validate.load reads it: "./inks.json" is inks.json.
        manifest["contributes"]["noteInks"] = {"data": "./inks.json"}
        info = reviews.summary(
            manifest, tier="content", source={}, sha256="", verified=False, files=files
        )
        self.assertEqual(info["contributes"]["noteInks"], ["teal", "rust"])

    def test_an_update_shows_what_grew(self):
        self.installed(
            module("1.0.0", permissions=[{"name": "sound", "reason": "bells"}])
        )
        staged = self.upload(
            module(
                "1.1.0",
                permissions=[
                    {"name": "sound", "reason": "bells"},
                    {"name": "network", "reason": "weather"},
                ],
                csp={"connect-src": ["https://weather.example"]},
            )
        )
        info = services.review(staged)
        self.assertEqual(info["update_of"], "1.0.0")
        self.assertTrue(info["grew"])
        self.assertEqual(info["growth"]["permissions"], ["network"])
        self.assertEqual(
            info["growth"]["csp"], {"connect-src": ["https://weather.example"]}
        )
        self.assertIsNone(info["growth"]["tier"])
        self.assertEqual(info["modules"], 1)

    def test_the_two_newest_and_every_pinned_version_stay(self):
        game = make_game()
        for version in ("1.0.0", "1.1.0", "1.2.0"):
            self.installed(module(version))
        self.assertEqual(
            sorted(PluginRecord.objects.values_list("version", flat=True)),
            ["1.1.0", "1.2.0"],
        )
        self.assertFalse((self.root / "lantern" / "1.0.0").exists())
        self.assertEqual(
            AuditEntry.objects.filter(action="plugin.remove").get().detail["note"],
            "pruned",
        )
        # The oldest again, to get back to it: it stays with its files.
        AuditEntry.objects.all().delete()
        record = self.installed(module("1.0.0"))
        self.assertTrue(PluginRecord.objects.filter(pk=record.pk).exists())
        self.assertTrue((self.root / "lantern" / "1.0.0" / "main.js").is_file())
        self.assertEqual(
            list(AuditEntry.objects.values_list("action", "target")),
            [("plugin.install", "lantern@1.0.0")],
        )
        # The next install prunes it, unless a game pins it by then.
        self.installed(module("1.3.0"))
        self.assertEqual(
            sorted(PluginRecord.objects.values_list("version", flat=True)),
            ["1.2.0", "1.3.0"],
        )
        self.locks.pins[game.pk] = {"lantern": "1.2.0"}
        self.installed(module("1.4.0"))
        self.assertEqual(
            sorted(PluginRecord.objects.values_list("version", flat=True)),
            ["1.2.0", "1.3.0", "1.4.0"],
        )


class RemoveTests(ServiceTestCase):
    def setUp(self):
        super().setUp()
        self.installed(plugin({"a.json": {}}))
        self.fixture = make_table(objects=[{"kind": "moss:stone"}, {"kind": "image"}])
        image = self.fixture.objects[1]
        image.data = {"ext": {"moss": {"glow": 1}, "other": {}}}
        image.save()
        self.fixture.table.settings = {"ext": {"moss": {"a": 1}}}
        self.fixture.table.save()
        UserPrefs.objects.create(
            user=self.someone, values={"moss.size": 2, "core.x": 1}
        )
        state = Document.objects.create(
            game=self.fixture.game,
            system="moss",
            type="plugin-state",
            subtype="garden",
            schema_version=1,
            name="Garden",
        )
        Document.objects.create(
            game=self.fixture.game,
            system="moss",
            type="plugin-state",
            subtype="garden",
            schema_version=1,
            name="Bed",
            parent=state,
        )
        Document.objects.create(
            game=self.fixture.game,
            system="other",
            type="plugin-state",
            subtype="x",
            schema_version=1,
            name="Other",
        )

    def test_refused_while_a_game_enables_it(self):
        self.locks.pins[self.fixture.game.pk] = {"moss": "1.0.0"}
        with self.assertRaises(Refused) as refused:
            services.remove("moss", actor=self.admin)
        self.assertEqual(refused.exception.code, "enabled")
        self.assertEqual(refused.exception.detail["games"], [self.fixture.game.key])

    def test_a_bundled_plugin_is_refused(self):
        with self.assertRaises(Refused) as refused:
            services.remove("dice", actor=self.admin)
        self.assertEqual(refused.exception.code, "bundled")

    def test_keep_is_the_default_and_reports_the_data(self):
        with self.captureOnCommitCallbacks(execute=True):
            result = services.remove("moss", actor=self.admin)
        self.assertEqual(result["removed"], ["1.0.0"])
        self.assertEqual(
            result["data"],
            {
                "objects": 1,
                "object_data": 1,
                "table_data": 1,
                "prefs": 1,
                "documents": 2,
            },
        )
        self.assertFalse(PluginRecord.objects.exists())
        self.assertFalse((self.root / "moss" / "1.0.0").exists())
        # locks reads the installed files again: the same version may come back.
        self.assertEqual(self.locks.forgotten, 1)
        self.assertTrue(TableObject.objects.filter(kind="moss:stone").exists())
        row = AuditEntry.objects.filter(action="plugin.remove").get()
        self.assertEqual(row.detail["data"], "kept")

    def test_delete_needs_a_backup_and_deletes_in_one_go(self):
        with self.assertRaises(Refused) as refused:
            services.remove("moss", actor=self.admin, delete_data=True)
        self.assertEqual(refused.exception.code, "backup")
        services.remove("moss", actor=self.admin, delete_data=True, backup_done=True)
        self.assertFalse(TableObject.objects.filter(kind="moss:stone").exists())
        self.fixture.objects[1].refresh_from_db()
        self.assertEqual(self.fixture.objects[1].data["ext"], {"other": {}})
        self.fixture.table.refresh_from_db()
        self.assertEqual(self.fixture.table.settings["ext"], {})
        self.assertEqual(UserPrefs.objects.get().values, {"core.x": 1})
        self.assertEqual(
            list(Document.objects.values_list("system", flat=True)), ["other"]
        )

    def test_delete_keeps_data_while_a_game_has_its_own_install(self):
        self.installed(plugin({"a.json": {}}), game=self.fixture.game)
        with self.assertRaises(Refused) as refused:
            services.remove(
                "moss", actor=self.admin, delete_data=True, backup_done=True
            )
        self.assertEqual(refused.exception.code, "data")
        self.assertTrue(TableObject.objects.filter(kind="moss:stone").exists())
        self.assertEqual(Document.objects.count(), 3)

    def test_only_the_admin_removes(self):
        with self.assertRaises(Refused) as refused:
            services.remove("moss", actor=self.someone)
        self.assertEqual(refused.exception.code, "permission")


class VerifyTests(ServiceTestCase):
    def test_a_changed_and_a_missing_folder_are_reported(self):
        self.installed(plugin({"a.json": {}}))
        self.assertEqual(services.verify(), [])
        folder = self.root / "moss" / "1.0.0"
        os.chmod(folder, 0o755)
        os.chmod(folder / "a.json", 0o644)
        (folder / "a.json").write_text('{"changed": true}')
        self.assertEqual(
            services.verify("moss"),
            ["moss@1.0.0: a.json: changed since it was installed"],
        )
        shutil.rmtree(folder)
        self.assertEqual(services.verify(), ["moss@1.0.0: its folder is missing"])


class PreinstallTests(ServiceTestCase):
    policy = standalone(
        catalogs=[CATALOG], preinstalled=["moss@^1.0", "dice@*", "fern@^2"]
    )

    def test_twice_installs_once_and_failures_go_on(self):
        manifest, sha = self.network.publish(
            plugin({"a.json": {}}, version="1.1.0"), "1.1.0"
        )
        self.network.catalogue(
            "moss",
            [
                {"version": "1.1.0", "manifest": manifest, "sha256": sha},
                {"version": "2.0.0", "manifest": manifest, "sha256": sha},
            ],
        )
        with self.assertLogs("taflor_server.installs.services", "WARNING"):
            first = dict(services.preinstall())
        self.assertEqual(first["moss@^1.0"], "installed 1.1.0")
        self.assertEqual(first["dice@*"], "bundled")
        self.assertTrue(first["fern@^2"].startswith("failed: "))
        row = AuditEntry.objects.get(action="plugin.install")
        self.assertEqual(row.detail["note"], "preinstalled")
        with self.assertLogs("taflor_server.installs.services", "WARNING"):
            second = dict(services.preinstall())
        self.assertEqual(second["moss@^1.0"], "present")
        self.assertEqual(PluginRecord.objects.count(), 1)


class LockTests(ServiceTestCase):
    def setUp(self):
        super().setUp()
        self.game = make_game()
        self.installed(module("1.0.0"))
        self.installed(
            module("1.1.0", permissions=[{"name": "sound", "reason": "bells"}])
        )

    def test_a_rollback_that_shows_players_secrets_asks_first(self):
        policy = {"kind": "token", "key": "depth", "visible_to": "gm"}
        sound = [{"name": "sound", "reason": "bells"}]
        self.installed(module("1.2.0", dataPolicies=[policy], permissions=sound))
        services.enable(self.game, "lantern", actor=self.admin, version="1.2.0")
        with self.assertRaises(Refused) as refused:
            services.rollback(self.game, "lantern", "1.1.0", actor=self.admin)
        self.assertEqual(refused.exception.code, "confirm")
        self.assertIn("shows players data", refused.exception.message)
        self.assertEqual(refused.exception.detail["shown"], ["token: depth"])
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.2.0")
        services.rollback(
            self.game, "lantern", "1.1.0", actor=self.admin, confirm_growth=True
        )
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.1.0")
        row = AuditEntry.objects.get(action="plugin.rollback")
        self.assertEqual(row.detail["growth"]["shown"], ["token: depth"])

    def test_enable_update_rollback_and_disable_write_audit_rows(self):
        services.enable(self.game, "lantern", actor=self.admin, version="1.0.0")
        with self.assertRaises(Refused) as refused:
            services.update(self.game, "lantern", "1.1.0", actor=self.admin)
        self.assertEqual(refused.exception.code, "confirm")
        self.assertEqual(refused.exception.detail["permissions"], ["sound"])
        services.update(
            self.game, "lantern", "1.1.0", actor=self.admin, confirm_growth=True
        )
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.1.0")
        services.rollback(self.game, "lantern", actor=self.admin)
        self.assertEqual(self.locks.pins[self.game.pk]["lantern"], "1.0.0")
        services.disable(self.game, "lantern", actor=self.admin)
        actions = list(
            AuditEntry.objects.filter(game=self.game)
            .order_by("pk")
            .values_list("action", "target")
        )
        self.assertEqual(
            actions,
            [
                ("plugin.enable", "lantern@1.0.0"),
                ("plugin.update", "lantern@1.1.0"),
                ("plugin.rollback", "lantern@1.0.0"),
                ("plugin.disable", "lantern"),
            ],
        )

    def test_a_lock_refusal_keeps_its_code_and_writes_nothing(self):
        self.locks.refuse = ("conflict", "lantern conflicts with candle")
        with self.assertRaises(Refused) as refused:
            services.enable(self.game, "lantern", actor=self.admin)
        self.assertEqual(refused.exception.code, "conflict")
        self.assertFalse(AuditEntry.objects.filter(game=self.game).exists())

    def test_only_the_operator_changes_a_locked_plugin(self):
        other = make_game()
        services.enable(self.game, "lantern", actor=self.admin, version="1.1.0")
        with override_settings(TABLE_PLUGINS=standalone(locked=["lantern"])):
            for call in (
                lambda: services.rollback(self.game, "lantern", actor=self.admin),
                lambda: services.update(
                    self.game, "lantern", "1.0.0", actor=self.admin
                ),
                lambda: services.update_all_games(
                    "lantern", "1.0.0", actor=self.admin, confirm_growth=True
                ),
                lambda: services.enable(self.game, "lantern", actor=self.admin),
                lambda: services.enable(
                    self.game, "lantern", actor=self.admin, version="1.0.0"
                ),
                lambda: services.disable(self.game, "lantern", actor=self.admin),
                lambda: services.disable_everywhere("lantern", actor=self.admin),
                lambda: services.enable(other, "lantern", actor=self.admin),
            ):
                with self.assertRaises(Refused) as refused:
                    call()
                self.assertEqual(refused.exception.code, "locked")
        self.assertEqual(self.locks.pins, {self.game.pk: {"lantern": "1.1.0"}})
        self.assertFalse(AuditEntry.objects.filter(action="plugin.disable").exists())

    def test_a_player_changes_no_lock(self):
        with mock.patch.object(services, "_is_game_gm", return_value=False):
            with self.assertRaises(Refused) as refused:
                services.enable(self.game, "lantern", actor=self.someone)
        self.assertEqual(refused.exception.code, "permission")

    def test_everywhere_and_all_games(self):
        other = make_game()
        self.locks.pins = {
            self.game.pk: {"lantern": "1.0.0"},
            other.pk: {"lantern": "1.0.0"},
        }
        moved, left = services.update_all_games(
            "lantern", "1.1.0", actor=self.admin, confirm_growth=True
        )
        self.assertEqual({game.pk for game in moved}, {self.game.pk, other.pk})
        self.assertEqual(left, [])
        games, left = services.disable_everywhere("lantern", actor=self.admin)
        self.assertEqual(len(games), 2)
        self.assertEqual(AuditEntry.objects.filter(action="plugin.disable").count(), 2)


class GameScopeTests(ServiceTestCase):
    """Game-scoped installs (§10.5, ``installs.game_scope``) through the services."""

    def setUp(self):
        super().setUp()
        self.game = make_game()
        self.other = make_game()
        self.gm = make_user("gm")
        gm_of = {self.gm.pk: {self.game.pk}}
        patcher = mock.patch.object(
            services,
            "_is_game_gm",
            lambda game, user: game.pk in gm_of.get(getattr(user, "pk", None), ()),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def own(self, game, version="1.0.0", files=None):
        return self.installed(
            plugin(files or {"a.json": {}}, version=version), actor=self.gm, game=game
        )

    def test_the_gm_installs_into_their_game_only(self):
        record = self.own(self.game)
        self.assertEqual((record.game, record.installed_by), (self.game, self.gm))
        for game in (self.other, None):
            with self.subTest(game=game), self.assertRaises(Refused) as refused:
                self.upload(plugin({"a.json": {}}), actor=self.gm, game=game)
            self.assertEqual(refused.exception.code, "permission")
        with self.assertRaises(Refused) as refused:
            services.remove("moss", actor=self.gm, game=self.other)
        self.assertEqual(refused.exception.code, "permission")

    def test_code_and_csp_stay_out_of_a_game(self):
        with self.assertRaises(Refused) as refused:
            self.upload(module(), game=self.game)
        self.assertEqual(refused.exception.code, "tier")
        staged = self.upload(plugin({"a.json": {}}), actor=self.gm, game=self.game)
        # Validation refuses them for content already: the game's own check doesn't rely on it.
        for field, value in (
            ("csp", {"img-src": ["https://x.org"]}),
            ("entry", "main.js"),
            ("frames", [{"name": "x"}]),
        ):
            changed = dataclasses.replace(
                staged, manifest={**staged.manifest, field: value}
            )
            with self.subTest(field=field), self.assertRaises(Refused) as refused:
                game_scope.check_staged(changed)
            self.assertEqual(refused.exception.code, "tier")
        self.assertFalse(PluginRecord.objects.exists())

    def test_the_quota_counts_the_games_own_installs_only(self):
        big = os.urandom(350 * 1024).hex()  # 700 KB that a zip can't squeeze
        self.installed(plugin({"big.json": {"x": big}}))  # the instance's: not counted
        with override_settings(TABLE_PLUGINS=standalone(game_quota_mb=1)):
            self.own(self.game, files={"big.json": {"x": big}})
            self.installed(plugin({"big.json": {"x": big}}), game=self.other)
            with self.assertRaises(Refused) as refused:
                self.upload(
                    plugin({"big.json": {"x": big}}, version="1.1.0"),
                    actor=self.gm,
                    game=self.game,
                )
        self.assertEqual(refused.exception.code, "quota")
        self.assertIn("1 MB", refused.exception.message)
        self.assertNotIn(self.other.key, refused.exception.message)
        self.assertEqual(PluginRecord.objects.filter(game=self.game).count(), 1)

    def test_commits_into_one_game_check_the_quota_under_a_lock_on_its_row(self):
        big = os.urandom(300 * 1024).hex()  # 600 KB that a zip can't squeeze
        game_table = type(self.game)._meta.db_table
        locked_before_check = []
        check_staged = game_scope.check_staged

        def check(staged):
            # The query right before the check is the lock on the game's row.
            last = queries.captured_queries[-1]["sql"]
            locked_before_check.append(
                connection.in_atomic_block
                and game_table in last
                and "FOR UPDATE" in last
            )
            return check_staged(staged)

        with override_settings(TABLE_PLUGINS=standalone(game_quota_mb=1)):
            # Both staged before either commits, as two GMs' reviews would be.
            first, second = (
                self.upload(
                    plugin({"big.json": {"x": big}}, version=version),
                    actor=self.gm,
                    game=self.game,
                )
                for version in ("1.0.0", "1.1.0")
            )
            with (
                CaptureQueriesContext(connection) as queries,
                mock.patch.object(game_scope, "check_staged", check),
            ):
                services.commit(first, actor=self.gm)
                with self.assertRaises(Refused) as refused:
                    services.commit(second, actor=self.gm)
        self.assertEqual(refused.exception.code, "quota")
        self.assertEqual(locked_before_check, [True, True])
        self.assertFalse(second.path.exists())
        self.assertEqual(
            list(
                PluginRecord.objects.filter(game=self.game).values_list(
                    "version", flat=True
                )
            ),
            ["1.0.0"],
        )

    def test_one_namespace_at_a_time(self):
        self.installed(plugin({"a.json": {}}))
        self.installed(plugin({"a.json": {}}, version="1.1.0"))
        services.enable(self.game, "moss", actor=self.gm, version="1.0.0")
        # The game uses the instance's moss: its own install waits until it is off.
        with self.assertRaises(Refused) as refused:
            self.upload(
                plugin({"a.json": {}}, version="2.0.0"), actor=self.gm, game=self.game
            )
        self.assertEqual(refused.exception.code, "conflict")
        services.disable(self.game, "moss", actor=self.gm)
        self.own(self.game, version="2.0.0")
        # "Enable" picks the game's own, and a pin doesn't cross over to the instance's.
        services.enable(self.game, "moss", actor=self.gm)
        self.assertEqual(self.locks.pins[self.game.pk]["moss"], "2.0.0")
        with self.assertRaises(Refused) as refused:
            services.update(self.game, "moss", "1.1.0", actor=self.gm)
        self.assertEqual(refused.exception.code, "conflict")
        self.assertEqual(self.locks.pins[self.game.pk]["moss"], "2.0.0")
        # Another game's own install is no version this game can pin.
        self.own(self.game, version="2.1.0")
        services.enable(self.other, "moss", actor=self.admin, version="1.0.0")
        with self.assertRaises(Refused) as refused:
            services.update(self.other, "moss", "2.1.0", actor=self.admin)
        self.assertEqual(refused.exception.code, "missing")

    def test_a_locked_plugin_keeps_its_version(self):
        self.installed(plugin({"a.json": {}}))
        self.installed(plugin({"a.json": {}}, version="1.1.0"))
        services.enable(self.game, "moss", actor=self.admin, version="1.0.0")
        with override_settings(TABLE_PLUGINS=standalone(locked=["moss"])):
            for call in (
                lambda: services.update(self.game, "moss", "1.1.0", actor=self.admin),
                lambda: services.update_all_games("moss", "1.1.0", actor=self.admin),
            ):
                with self.assertRaises(Refused) as refused:
                    call()
                self.assertEqual(refused.exception.code, "locked")
            # Nor does a game's own copy of it.
            with self.assertRaises(Refused) as refused:
                self.upload(plugin({"a.json": {}}), game=self.other)
            self.assertEqual(refused.exception.code, "locked")
        self.assertEqual(self.locks.pins[self.game.pk]["moss"], "1.0.0")

    def test_instance_wide_changes_leave_a_games_own_pin_alone(self):
        self.installed(plugin({"a.json": {}}))
        self.installed(plugin({"a.json": {}}, version="1.1.0"))
        self.own(self.game)  # the game's own moss 1.0.0
        services.enable(self.game, "moss", actor=self.gm)
        services.enable(self.other, "moss", actor=self.admin, version="1.0.0")
        moved, left = services.update_all_games("moss", "1.1.0", actor=self.admin)
        self.assertEqual(([g.pk for g in moved], left), ([self.other.pk], []))
        self.assertEqual(self.locks.pins[self.game.pk]["moss"], "1.0.0")
        # The instance's 1.0.0 is unused now, though the game pins its own 1.0.0.
        self.assertEqual(
            services.remove("moss", "1.0.0", actor=self.admin)["removed"], ["1.0.0"]
        )
        self.assertTrue(PluginRecord.objects.filter(game=self.game).exists())
        games, left = services.disable_everywhere("moss", actor=self.admin)
        self.assertEqual(([g.pk for g in games], left), ([self.other.pk], []))
        self.assertEqual(self.locks.pins[self.game.pk], {"moss": "1.0.0"})

    def test_the_lists_name_each_pin_in_its_namespace(self):
        self.installed(plugin({"a.json": {}}))
        self.own(self.game)  # moss 1.0.0 in both namespaces
        services.enable(self.game, "moss", actor=self.gm)
        services.enable(self.other, "moss", actor=self.admin, version="1.0.0")

        def users(plugins):
            return [g.pk for g in plugins[0]["versions"][0]["games"]]

        self.assertEqual(users(services.installed()), [self.other.pk])
        self.assertEqual(users(services.installed(game=self.game)), [self.game.pk])

    def test_removing_the_games_own_names_no_other_game(self):
        self.own(self.game)
        self.installed(plugin({"a.json": {}}), game=self.other)
        services.enable(self.other, "moss", actor=self.admin)
        # Before §10.5's namespaces, the other game's install refused this ("data").
        with self.captureOnCommitCallbacks(execute=True):
            result = services.remove(
                "moss",
                actor=self.gm,
                game=self.game,
                delete_data=True,
                backup_done=True,
            )
        self.assertEqual((result["removed"], result["deleted"]), (["1.0.0"], True))
        self.assertTrue(PluginRecord.objects.filter(game=self.other).exists())
        self.assertFalse((self.root / "g" / self.game.key / "moss" / "1.0.0").exists())
        self.assertTrue((self.root / "g" / self.other.key / "moss" / "1.0.0").exists())

    def test_the_games_own_pin_keeps_its_install(self):
        self.own(self.game)
        services.enable(self.game, "moss", actor=self.gm)
        with self.assertRaises(Refused) as refused:
            services.remove("moss", actor=self.gm, game=self.game)
        self.assertEqual(refused.exception.code, "enabled")
        self.assertEqual(refused.exception.detail, {"games": [self.game.key]})
