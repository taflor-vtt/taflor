"""The install records, the policy, the plugin storage and the services' policy gate
(SPEC §10.2, §10.5, §10.10, RK-4)."""

from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import Permission
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.files.storage import FileSystemStorage
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings

from taflor_server.installs import audit, services, storage
from taflor_server.installs.policy import (
    DEFAULTS,
    HOSTED_DEFAULTS,
    STANDALONE_DEFAULTS,
    TIER_CONTENT,
    TIER_IFRAME,
    TIER_MODULE,
    TIER_SKIN,
    check_policy,
    is_instance_admin,
    policy,
    problems,
)
from taflor_server.installs.services import Refused, Staged, check_install
from taflor_server.models import AuditEntry, PluginRecord
from taflor_server.testing.fixtures import make_game, make_user

HASH = "a" * 64
OTHER_HASH = "b" * 64


@contextmanager
def without_table_plugins():
    """A host that doesn't set ``TABLE_PLUGINS`` at all."""
    with override_settings():
        del settings.TABLE_PLUGINS
        yield


def custom_policy():
    return {"plugins": {"sources": ["bundled", "zip"], "max_archive_mb": 5}}


class PolicyTests(TestCase):
    # A TestCase: the standalone settings' policy reads instance settings from the database
    # (taflor_server.standalone.operator.plugin_policy).
    def test_a_host_that_sets_nothing_installs_nothing_and_no_modules(self):
        with without_table_plugins():
            pol = policy()
        self.assertEqual(pol.sources, ("bundled",))
        self.assertNotIn(TIER_MODULE, pol.allow_tiers)
        self.assertEqual(pol.gm_may_install, ())
        self.assertFalse(pol.allows_source("zip"))
        self.assertFalse(pol.allows_tier(TIER_MODULE))
        self.assertEqual(pol.plugin_csp, "allow")
        self.assertFalse(pol.safe_mode)

    def test_the_standalone_settings_opt_into_the_standalone_defaults(self):
        pol = policy()
        self.assertEqual(
            pol.sources,
            ("bundled", "folder", "zip", "github", "manifest_url", "catalog"),
        )
        self.assertIn(TIER_MODULE, pol.allow_tiers)
        self.assertEqual(pol.gm_may_install, (TIER_CONTENT,))
        self.assertEqual(pol.max_archive_mb, 50)

    def test_the_hosted_defaults_allow_no_modules(self):
        with override_settings(TABLE_PLUGINS=HOSTED_DEFAULTS):
            pol = policy()
        self.assertNotIn(TIER_MODULE, pol.allow_tiers)
        self.assertEqual(pol.sources, ("bundled", "catalog"))
        self.assertEqual(pol.plugin_csp, "deny")

    def test_keys_left_out_keep_the_package_default(self):
        with override_settings(
            TABLE_PLUGINS={"plugins": {"sources": ["bundled", "folder"]}}
        ):
            pol = policy()
        self.assertEqual(pol.sources, ("bundled", "folder"))
        self.assertEqual(pol.allow_tiers, tuple(DEFAULTS["plugins"]["allow_tiers"]))
        self.assertEqual(pol.gm_may_install, ())

    def test_a_callable_is_called_on_each_use(self):
        path = f"{__name__}.custom_policy"
        with override_settings(TABLE_PLUGINS=path):
            pol = policy()
            self.assertEqual(check_policy(), [])
        self.assertEqual(pol.sources, ("bundled", "zip"))
        self.assertEqual(pol.max_archive_mb, 5)
        self.assertNotIn(TIER_MODULE, pol.allow_tiers)

    def test_unknown_keys_and_wrong_types_are_refused(self):
        bad = [
            "everything",
            {"plugin": {}},
            {"plugins": []},
            {"plugins": {"source": ["bundled"]}},
            {"plugins": {"sources": "bundled"}},
            {"plugins": {"sources": ["bundled", "ftp"]}},
            {"plugins": {"allow_tiers": ["content", "code"]}},
            {"plugins": {"gm_may_install": ["module"]}},
            {"plugins": {"max_archive_mb": True}},
            {"plugins": {"max_archive_mb": "50"}},
            {"plugins": {"max_archive_mb": 0}},
            {"plugins": {"catalogs": ["http://plugins.example.org/index.json"]}},
            {"plugins": {"preinstalled": ["lantern"]}},
            {"plugins": {"required": ["Lantern"]}},
            {"plugins": {"plugin_csp": "maybe"}},
            {"plugins": {"frames_origin": "https://frames.example.net/path"}},
            {"plugins": {"github_token": None}},
            {"security": {"safe_mode": "yes"}},
            {"security": {"safe_mode": False, "lockdown": True}},
        ]
        for value in bad:
            with self.subTest(value=value):
                with override_settings(TABLE_PLUGINS=value):
                    with self.assertRaises(ImproperlyConfigured):
                        policy()
                    errors = check_policy()
                self.assertTrue(errors)
                self.assertEqual({error.id for error in errors}, {"taflor_server.E003"})

    def test_good_values_pass(self):
        value = {
            "plugins": {
                **STANDALONE_DEFAULTS["plugins"],
                "catalogs": ["https://plugins.example.org/index.json"],
                "preinstalled": ["lantern@^1.2"],
                "required": ["lantern"],
                "frames_origin": "https://frames.example.net",
                "github_token": "secret-token",
            },
            "security": {"safe_mode": True},
        }
        self.assertEqual(problems(value), [])
        with override_settings(TABLE_PLUGINS=value):
            pol = policy()
        self.assertTrue(pol.safe_mode)
        self.assertNotIn("secret-token", repr(pol))

    def test_a_callable_that_does_not_import_stops_the_start(self):
        for path in (
            "taflor_server.installs.policy.nothing_here",
            "taflor_server.installs.policy.TIERS",
        ):
            with self.subTest(path=path), override_settings(TABLE_PLUGINS=path):
                self.assertEqual([e.id for e in check_policy()], ["taflor_server.E003"])

    def test_a_callables_bad_result_fails_on_use(self):
        with override_settings(TABLE_PLUGINS=f"{__name__}.PolicyTests"):
            # A class is callable: the check passes, its result fails on use.
            self.assertEqual(check_policy(), [])
            with self.assertRaises(ImproperlyConfigured):
                policy()


class StorageTests(SimpleTestCase):
    def test_without_storages_plugins_the_data_dir_holds_them(self):
        self.assertNotIn("plugins", settings.STORAGES)
        found = storage.plugins_storage()
        self.assertIsInstance(found, FileSystemStorage)
        expected = Path(settings.TABLE_DATA_DIR) / "plugins"
        self.assertEqual(storage.plugins_root(), expected.resolve())
        self.assertEqual(found.base_url, "/plugins/")

    def test_a_hosts_storage_wins(self):
        location = "/srv/taflor-plugins"
        storages = {
            **settings.STORAGES,
            "plugins": {
                "BACKEND": "django.core.files.storage.FileSystemStorage",
                "OPTIONS": {"location": location},
            },
        }
        with override_settings(STORAGES=storages):
            self.assertEqual(storage.plugins_root(), Path(location))

    def test_a_storage_without_local_paths_is_refused(self):
        storages = {
            **settings.STORAGES,
            "plugins": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
        }
        with override_settings(STORAGES=storages):
            with self.assertRaises(ImproperlyConfigured):
                storage.plugins_root()

    def test_without_either_installs_are_refused(self):
        with override_settings():
            del settings.TABLE_DATA_DIR
            with self.assertRaises(ImproperlyConfigured):
                storage.plugins_storage()


def staged(tier, game=None):
    return Staged(
        plugin_id="lantern",
        version="1.2.0",
        kind="client",
        tier=tier,
        source={"type": "folder", "path": "/srv/lantern"},
        sha256=HASH,
        verified=False,
        manifest={"id": "lantern"},
        path=Path("/data/plugins/.staging/lantern"),
        game=game,
    )


class InstallGateTests(TestCase):
    """The service refuses what the policy or the actor's role doesn't allow. The steps behind
    the gate (fetch, validate, stage) come with M2-2 and M2-3 and are stubbed here."""

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user("root", is_superuser=True, is_staff=True)
        cls.someone = make_user("someone")
        cls.game = make_game()

    def gate(self, tier, **kwargs):
        """``install`` with the pipeline steps stubbed: the plugin comes out with ``tier``."""
        found = staged(tier, kwargs.get("game"))
        with (
            mock.patch.object(services, "_fetch", return_value=b"zip") as fetch,
            mock.patch.object(services, "_validate_and_stage", return_value=found),
            mock.patch.object(services, "_discard") as discard,
        ):
            source = kwargs.pop("source", {"type": "folder", "path": "/srv/lantern"})
            try:
                return services.install(source, **kwargs), fetch, discard
            except Refused as error:
                error.fetch, error.discard = fetch, discard
                raise

    def test_without_table_plugins_a_module_install_is_refused(self):
        """RK-4: a host that sets nothing never installs a module (T3) plugin, from any source,
        before anything is fetched."""
        with without_table_plugins():
            for source_type in ("folder", "zip", "github", "manifest_url", "catalog"):
                with self.subTest(source=source_type):
                    with self.assertRaises(Refused) as refused:
                        self.gate(
                            TIER_MODULE, actor=self.admin, source={"type": source_type}
                        )
                    self.assertEqual(refused.exception.code, "source")
                    refused.exception.fetch.assert_not_called()

    def test_with_sources_but_without_the_module_tier_a_module_is_refused_and_discarded(
        self,
    ):
        with override_settings(
            TABLE_PLUGINS={"plugins": {"sources": ["bundled", "folder"]}}
        ):
            with self.assertRaises(Refused) as refused:
                self.gate(TIER_MODULE, actor=self.admin)
        self.assertEqual(refused.exception.code, "tier")
        refused.exception.discard.assert_called_once()

    def test_the_hosted_defaults_refuse_a_module_from_the_catalogue(self):
        with override_settings(TABLE_PLUGINS=HOSTED_DEFAULTS):
            with self.assertRaises(Refused) as refused:
                self.gate(TIER_MODULE, actor=self.admin, source={"type": "catalog"})
        self.assertEqual(refused.exception.code, "tier")

    def test_standalone_stages_a_module_and_commit_wants_trust(self):
        result, fetch, discard = self.gate(TIER_MODULE, actor=self.admin)
        self.assertEqual(result.tier, TIER_MODULE)
        fetch.assert_called_once()
        discard.assert_not_called()
        with self.assertRaises(Refused) as refused:
            services.commit(result, actor=self.admin)
        self.assertEqual(refused.exception.code, "trust")

    def test_only_the_instance_admin_installs_for_everyone(self):
        with self.assertRaises(Refused) as refused:
            self.gate(TIER_CONTENT, actor=self.someone)
        self.assertEqual(refused.exception.code, "permission")
        refused.exception.fetch.assert_not_called()

    def test_a_user_who_is_no_gm_installs_nothing_into_a_game(self):
        with mock.patch.object(services, "_is_game_gm", return_value=False):
            with self.assertRaises(Refused) as refused:
                self.gate(TIER_CONTENT, actor=self.someone, game=self.game)
        self.assertEqual(refused.exception.code, "permission")
        refused.exception.fetch.assert_not_called()

    def test_a_gm_installs_content_into_their_game(self):
        # A zip: a folder on the server is the admin's only (M2-10).
        upload = {"type": "zip", "upload": b"zip"}
        with mock.patch.object(services, "_is_game_gm", return_value=True):
            result, _fetch, _discard = self.gate(
                TIER_CONTENT, actor=self.someone, game=self.game, source=upload
            )
            self.assertEqual(result.tier, TIER_CONTENT)
            with self.assertRaises(Refused) as refused:
                self.gate(TIER_SKIN, actor=self.someone, game=self.game, source=upload)
        self.assertEqual(refused.exception.code, "permission")
        refused.exception.discard.assert_called_once()

    def test_check_install_rules(self):
        pol = policy()
        game = self.game
        allowed = [
            dict(source_type="zip", tier=TIER_MODULE, admin=True),
            dict(source_type="zip", tier=TIER_SKIN, admin=True, game=game),
            dict(
                source_type="zip",
                tier=TIER_CONTENT,
                admin=False,
                game=game,
                game_gm=True,
            ),
        ]
        for kwargs in allowed:
            with self.subTest(**kwargs):
                self.assertIsNone(check_install(pol, **kwargs))
        refused = [
            (dict(source_type="ftp", tier=TIER_CONTENT, admin=True), "source"),
            (dict(source_type="zip", tier=TIER_CONTENT, admin=False), "permission"),
            (dict(source_type="zip", tier=TIER_IFRAME, admin=True, game=game), "tier"),
            (dict(source_type="zip", tier=TIER_MODULE, admin=True, game=game), "tier"),
            (
                dict(
                    source_type="zip",
                    tier=TIER_SKIN,
                    admin=False,
                    game=game,
                    game_gm=True,
                ),
                "permission",
            ),
            (
                dict(source_type="zip", tier=TIER_CONTENT, admin=False, game=game),
                "permission",
            ),
        ]
        for kwargs, code in refused:
            with self.subTest(**kwargs), self.assertRaises(Refused) as error:
                check_install(pol, **kwargs)
            self.assertEqual(error.exception.code, code)


class InstanceAdminTests(TestCase):
    def test_superusers_and_the_permission_make_the_instance_admin(self):
        root = make_user("root", is_superuser=True)
        keeper = make_user("keeper")
        keeper.user_permissions.add(
            Permission.objects.get(
                content_type__app_label="table", codename="manage_instance"
            )
        )
        keeper = type(keeper).objects.get(pk=keeper.pk)  # the permission cache
        sleeper = make_user("sleeper", is_superuser=True, is_active=False)
        self.assertTrue(is_instance_admin(root))
        self.assertTrue(is_instance_admin(keeper))
        self.assertFalse(is_instance_admin(make_user("someone")))
        self.assertFalse(is_instance_admin(sleeper))
        self.assertFalse(is_instance_admin(None))


class PluginRecordTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.nordlicht = make_game()
        cls.suedwind = make_game()

    def record(self, **fields):
        values = dict(
            plugin_id="lantern",
            version="1.2.0",
            kind="content",
            tier=TIER_CONTENT,
            sha256=HASH,
        )
        values.update(fields)
        return PluginRecord.objects.create(**values)

    def assertRefused(self, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.record(**fields)

    def test_one_version_per_namespace(self):
        self.record()
        self.assertRefused(sha256=OTHER_HASH)
        self.record(game=self.nordlicht, sha256=OTHER_HASH)
        self.record(game=self.suedwind)
        self.assertRefused(game=self.nordlicht)
        self.record(version="1.3.0")
        self.assertEqual(PluginRecord.objects.count(), 4)

    def test_the_hash_tier_kind_and_id_are_checked(self):
        self.assertRefused(sha256="")
        self.assertRefused(sha256="A" * 64)
        self.assertRefused(tier="code")
        self.assertRefused(kind="sheet")
        self.assertRefused(plugin_id="Lantern")
        self.record(plugin_id="harbour-skin", bundled=True, sha256="")

    def test_a_game_takes_content_and_skins_only(self):
        self.record(game=self.nordlicht, tier=TIER_SKIN, kind="skin")
        self.assertRefused(game=self.nordlicht, tier=TIER_IFRAME, version="2.0.0")
        self.assertRefused(game=self.nordlicht, tier=TIER_MODULE, version="2.0.0")
        self.assertRefused(
            game=self.nordlicht, bundled=True, sha256="", version="2.0.0"
        )

    def test_str(self):
        self.assertEqual(str(self.record()), "lantern@1.2.0")


class AuditTests(TestCase):
    def test_a_row_keeps_who_did_it(self):
        admin = make_user("root", is_superuser=True)
        game = make_game()
        entry = audit.record(
            audit.PLUGIN_INSTALL,
            actor=admin,
            target="lantern@1.2.0",
            game=game,
            detail={"tier": "module"},
            sha256=HASH,
        )
        admin.delete()
        entry.refresh_from_db()
        self.assertIsNone(entry.actor)
        self.assertEqual(entry.actor_name, "root")
        self.assertEqual(entry.action, "plugin.install")
        self.assertEqual(entry.game, game)
        self.assertEqual(str(entry), "plugin.install lantern@1.2.0")

    def test_the_operator_and_failed_logins_have_no_actor(self):
        entry = audit.record("login.failed", target="anna")
        self.assertIsNone(entry.actor)
        self.assertEqual(entry.actor_name, "")

    def test_a_bad_action_or_hash_is_refused(self):
        for kwargs in (
            {"action": "Plugin.Install"},
            {"action": "plugin install"},
            {"action": "plugin.install", "sha256": "abc"},
        ):
            with self.subTest(**kwargs), self.assertRaises(ValidationError):
                audit.record(**kwargs)
        self.assertFalse(AuditEntry.objects.exists())
