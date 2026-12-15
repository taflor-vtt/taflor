"""The registry on the server (SPEC §10.12): the official index, read unsigned without a trusted
key and signed with one, the statuses of every catalogue, the banner and the catalogue browser's
fields. No network: the canned answers of the install services' tests, and a test key pair."""

import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from taflor_server.installs import catalogues, services, signing, sources
from taflor_server.installs.services import Refused
from taflor_server.installs.tests.archives import plugin, zipped
from taflor_server.manage.csp import manage_policy
from taflor_server.models import CatalogueState, PluginRecord
from taflor_server.testing.fixtures import make_game, make_user
from taflor_server.tests.test_installs_services import (
    CATALOG,
    ServiceTestCase,
    standalone,
)

OFFICIAL = catalogues.OFFICIAL_INDEX
#: Where the authors' release zips lie: the index names their downloads (SPEC §10.12).
RELEASES = "https://plugins.example.org/moss/releases/"


def minisign_key(private, key_id=b"\x01\x02\x03\x04\x05\x06\x07\x08"):
    """The minisign public key line of ``private``."""
    public = private.public_key().public_bytes_raw()
    return base64.b64encode(b"Ed" + key_id + public).decode()


CI_KEY = Ed25519PrivateKey.generate()
BACKUP_KEY = Ed25519PrivateKey.generate()
OTHER_KEY = Ed25519PrivateKey.generate()
KEYS = [minisign_key(CI_KEY), minisign_key(BACKUP_KEY, b"\x09" * 8)]


def stamp(moment):
    return moment.isoformat().replace("+00:00", "Z")


CATALOGUE_SCHEMA = None


def valid(value):
    """``value``, after checking it against ``catalogue/v1.json``: the tests publish only
    catalogues the schema takes, as the registry's CI writes them."""
    global CATALOGUE_SCHEMA
    if CATALOGUE_SCHEMA is None:
        import taflor_protocol

        CATALOGUE_SCHEMA = taflor_protocol.validator("catalogue/v1.json")
    errors = [error.message for error in CATALOGUE_SCHEMA.iter_errors(value)]
    if errors:
        raise AssertionError(f"not a valid catalogue: {errors}")
    return value


def unsigned(value):
    """A catalogue of another source, valid, as bytes."""
    return json.dumps(valid(value)).encode()


def signed(index, *, key=CI_KEY, generated=None, expires=None):
    """``index`` with ``generated``, ``expires`` and a signature of ``key``, as bytes."""
    now = timezone.now()
    body = {
        "catalogueVersion": 1,
        "generated": stamp(generated or now - timedelta(minutes=1)),
        "expires": stamp(expires or now + timedelta(days=14)),
        "plugins": [],
        **index,
    }
    signature = key.sign(signing.canonical(body))
    body["signatures"] = [
        {
            "algorithm": "ed25519",
            "keyId": "0807060504030201",
            "value": base64.b64encode(signature).decode(),
        }
    ]
    return json.dumps(valid(body), ensure_ascii=False, indent=1).encode()


class SigningTests(TestCase):
    def keys(self):
        return [signing.key_from_minisign(text) for text in KEYS]

    def test_the_key_id_is_minisigns_little_endian_number(self):
        self.assertEqual(self.keys()[0].key_id, "0807060504030201")
        with self.assertRaises(ValueError):
            signing.key_from_minisign("RWQ=")

    def test_canonical_bytes_sort_keys_and_keep_text(self):
        self.assertEqual(
            signing.canonical({"b": "ä/ ", "a": [1, True, None], "c": "\n\x1f"}),
            '{"a":[1,true,null],"b":"ä/ ","c":"\\n\\u001f"}'.encode(),
        )

    def test_a_good_index_is_accepted_with_either_key(self):
        for key in (CI_KEY, BACKUP_KEY):
            with self.subTest(key=key):
                accepted = signing.check(
                    signed({"plugins": []}, key=key), keys=self.keys()
                )
                self.assertEqual(accepted.index["plugins"], [])

    def test_a_changed_or_foreign_index_is_refused(self):
        data = signed({"plugins": []}).replace(b'"plugins": []', b'"plugins": [{}]')
        for case, payload in (
            ("changed", data),
            ("foreign key", signed({"plugins": []}, key=OTHER_KEY)),
            ("unsigned", json.dumps({"plugins": []}).encode()),
        ):
            with self.subTest(case), self.assertRaises(signing.IndexRefused):
                signing.check(payload, keys=self.keys())

    def test_without_a_trusted_key_nothing_verifies(self):
        with self.assertRaisesMessage(signing.IndexRefused, "no registry key"):
            signing.check(signed({"plugins": []}), keys=[])
        # This release ships no key: the official index is read unsigned.
        self.assertEqual(signing.trusted_keys(), [])
        with override_settings(TABLE_REGISTRY_KEYS=KEYS):
            self.assertEqual(len(signing.trusted_keys()), 2)

    def test_numbers_that_jcs_writes_differently_are_refused(self):
        for text in (
            b'{"a": 1.5}',
            b'{"a": 1e3}',
            b'{"a": NaN}',
            b'{"a": Infinity}',
            b'{"a": 9007199254740992}',
            '{"ä": 1}'.encode(),
            b'{"a": "\\ud800"}',
            b"[]",
        ):
            with self.subTest(text=text), self.assertRaises(signing.IndexRefused):
                signing.parse(text)
        self.assertEqual(signing.parse(b'{"a": 9007199254740991}')["a"], 2**53 - 1)

    def test_times(self):
        now = timezone.now()
        keys = self.keys()
        with self.assertRaisesMessage(signing.IndexRefused, "expired"):
            signing.check(
                signed(
                    {},
                    generated=now - timedelta(days=15),
                    expires=now - timedelta(days=1),
                ),
                keys=keys,
            )
        with self.assertRaisesMessage(signing.IndexRefused, "future"):
            signing.check(signed({}, generated=now + timedelta(minutes=10)), keys=keys)
        # Four minutes ahead is a clock that differs a little.
        signing.check(signed({}, generated=now + timedelta(minutes=4)), keys=keys)
        old = now - timedelta(hours=2)
        with self.assertRaisesMessage(signing.IndexRefused, "old copy"):
            signing.check(
                signed({}, generated=old), keys=keys, newest=now - timedelta(hours=1)
            )
        accepted = signing.check(signed({}, generated=old), keys=keys, newest=old)
        self.assertEqual(accepted.generated, old.replace(microsecond=old.microsecond))


class ParsingTests(TestCase):
    def test_a_bad_entry_is_left_out_not_the_index(self):
        index = {
            "plugins": [
                "nonsense",
                {"id": 7},
                {
                    "id": "moss",
                    "versions": [
                        {
                            "version": "1.0.0",
                            "sha256": "a" * 64,
                            "download": "https://x/1.zip",
                        },
                        {
                            "version": "1.1.0",
                            "sha256": "short",
                            "download": "https://x/2.zip",
                        },
                        {"version": "1.2.0", "sha256": "b" * 64, "status": "odd"},
                        {"version": "1.3.0", "sha256": "c" * 64, "status": "blocked"},
                        {
                            "version": "1.4.0",
                            "sha256": "d" * 64,
                            "manifest": "http://x/m",
                        },
                    ],
                },
            ]
        }
        every = sources.catalogue_versions(index)["moss"]
        self.assertEqual([e["version"] for e in every], ["1.0.0", "1.3.0", "1.4.0"])
        # A block without its reasonType counts as "other".
        self.assertEqual(every[1]["reasonType"], "other")
        installable = sources.parse_catalogue(index)["moss"]
        self.assertEqual([e["version"] for e in installable], ["1.0.0"])

    def test_a_blocked_listing_blocks_every_version(self):
        index = {
            "plugins": [
                {
                    "id": "moss",
                    "status": "blocked",
                    "reason": "stolen art",
                    "reasonType": "license",
                    "versions": [
                        {
                            "version": "1.0.0",
                            "sha256": "a" * 64,
                            "download": "https://x/1.zip",
                        },
                        {
                            "version": "1.1.0",
                            "sha256": "b" * 64,
                            "status": "blocked",
                            "reason": "a miner",
                            "reasonType": "malware",
                        },
                    ],
                }
            ]
        }
        found = catalogues.statuses_of_index(index, catalog=OFFICIAL, signed=True)
        self.assertEqual(
            [(s.version, s.reason_type, s.reason) for s in found],
            [("1.0.0", "license", "stolen art"), ("1.1.0", "malware", "a miner")],
        )
        self.assertEqual(sources.parse_catalogue(index), {})


@override_settings(TABLE_REGISTRY_KEYS=KEYS)
class RegistryTestCase(ServiceTestCase):
    policy = standalone(catalogs=[OFFICIAL, CATALOG])

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)

    def release(self, version, **fields):
        """An archive of ``moss`` at ``version`` on its author's host: its index entry."""
        data = zipped(plugin({"a.json": {}}, version=version))
        url = f"{RELEASES}{version}.zip"
        self.network.answers[url] = data
        return {
            "version": version,
            "download": url,
            "sha256": hashlib.sha256(data).hexdigest(),
            "api": "^1.0",
            "tier": "content",
            **fields,
        }

    def publish(self, versions, listing=None, **options):
        self.network.answers[OFFICIAL] = signed(
            {"plugins": [{"id": "moss", "versions": versions, **(listing or {})}]},
            **options,
        )

    def block(self, entry, reason_type="malware", reason="It mines coins."):
        blocked = {
            key: value
            for key, value in entry.items()
            if key not in ("download", "manifest")
        }
        return {
            **blocked,
            "status": "blocked",
            "reason": reason,
            "reasonType": reason_type,
        }

    def install_moss(self, version="1.0.0", game=None):
        staged = services.install(
            {"type": "catalog", "catalog": OFFICIAL, "id": "moss", "version": version},
            actor=self.admin,
            game=game,
        )
        with self.captureOnCommitCallbacks(execute=True):
            return services.commit(staged, actor=self.admin)


class OfficialIndexTests(RegistryTestCase):
    def test_an_install_from_the_signed_index(self):
        entry = self.release("1.0.0")
        self.publish([entry])
        record = self.install_moss()
        self.assertTrue(record.verified)
        self.assertEqual(record.source["download"], entry["download"])
        state = CatalogueState.objects.get(url=OFFICIAL)
        self.assertIsNotNone(state.generated)
        self.assertIsNotNone(state.expires)
        self.assertEqual(state.problem, "")

    def test_a_trusted_key_refuses_an_unsigned_index(self):
        entry = self.release("1.0.0")
        self.network.answers[OFFICIAL] = unsigned(
            {"catalogueVersion": 1, "plugins": [{"id": "moss", "versions": [entry]}]}
        )
        with self.assertRaises(Refused) as refused:
            self.install_moss()
        self.assertIn("not signed", refused.exception.message)
        self.assertFalse(PluginRecord.objects.exists())
        self.assertIn("not signed", CatalogueState.objects.get(url=OFFICIAL).problem)

    def test_a_refused_index_says_why_and_an_old_one_is_refused_after_a_restart(self):
        entry = self.release("1.0.0")
        self.publish([entry])
        catalogues.load(OFFICIAL, fresh=True)
        self.publish([entry], generated=timezone.now() - timedelta(days=1))
        cache.clear()
        with self.assertRaises(signing.IndexRefused):
            catalogues.load(OFFICIAL)
        self.assertIn("old copy", CatalogueState.objects.get(url=OFFICIAL).problem)
        self.network.answers[OFFICIAL] = signed({"plugins": []}, key=OTHER_KEY)
        # A failure is cached like an index: the next fetch comes after CACHE_SECONDS.
        self.assertIn(
            "old copy", services.catalogue(actor=self.admin)["problems"][0]["message"]
        )
        cache.clear()
        found = services.catalogue(actor=self.admin)
        self.assertIn("No signature", found["problems"][0]["message"])

    def test_an_unreachable_index_changes_nothing_installed(self):
        entry = self.release("1.0.0")
        self.publish([entry])
        self.install_moss()
        del self.network.answers[OFFICIAL]
        self.assertEqual(catalogues.refresh()[0][0], OFFICIAL)
        self.assertTrue(catalogues.refresh()[0][1])
        self.assertTrue(PluginRecord.objects.filter(plugin_id="moss").exists())


class StatusTests(RegistryTestCase):
    def test_a_yanked_version_is_never_the_newest_but_installs_when_named(self):
        old, new = self.release("1.0.0"), self.release("1.1.0")
        self.publish([old, {**new, "status": "yanked", "reason": "A broken tile."}])
        self.assertEqual(
            services.catalogue(actor=self.admin)["entries"][0]["version"], "1.0.0"
        )
        staged = services.install(
            {"type": "catalog", "catalog": OFFICIAL, "id": "moss"}, actor=self.admin
        )
        self.assertEqual(staged.version, "1.0.0")
        services.discard(staged)
        staged = services.install(
            {"type": "catalog", "catalog": OFFICIAL, "id": "moss", "version": "1.1.0"},
            actor=self.admin,
        )
        self.assertEqual(services.review(staged)["yanked"]["reason"], "A broken tile.")

    def test_a_blocked_version_is_refused_from_every_source(self):
        entry = self.release("1.0.0")
        data = self.network.answers[entry["download"]]
        self.publish([self.block(entry, "license", "Stolen art.")])
        with self.assertRaises(Refused) as refused:
            self.install_moss()
        self.assertEqual(refused.exception.code, "blocked")
        catalogues.load(OFFICIAL, fresh=True)
        with self.assertRaises(Refused) as refused:
            services.install(
                {"type": "zip", "upload": data, "filename": "moss.zip"},
                actor=self.admin,
            )
        self.assertEqual(refused.exception.code, "blocked")
        self.assertIn("Stolen art.", refused.exception.message)

    def test_statuses_stored_with_a_kind_count_for_plugins_only(self):
        # The development code before RS-1 stored a "kind" with each status.
        entry = self.release("1.0.0")
        self.publish([self.block(entry, "broken", "It crashes.")])
        catalogues.load(OFFICIAL, fresh=True)
        state = CatalogueState.objects.get(url=OFFICIAL)
        (item,) = state.statuses
        state.statuses = [
            {**item, "kind": "plugin"},
            {**item, "id": "pbta_table", "kind": "extension"},
        ]
        state.save()
        found = catalogues.statuses()
        self.assertEqual([(s.id, s.reason) for s in found], [("moss", "It crashes.")])

    def check_a_block_keeps_it_running_but_out_of_new_games(self, reason_type):
        entry = self.release("1.0.0")
        self.publish([entry])
        self.install_moss()
        playing, other = make_game(), make_game()
        services.enable(playing, "moss", actor=self.admin)
        self.publish([self.block(entry, reason_type, "It breaks maps.")])
        catalogues.load(OFFICIAL, fresh=True)
        self.assertEqual(self.locks.pins[playing.pk], {"moss": "1.0.0"})
        for call in (
            lambda: services.enable(other, "moss", actor=self.admin),
            lambda: services.update(other, "moss", "1.0.0", actor=self.admin),
        ):
            with self.assertRaises(Refused) as refused:
                call()
            self.assertEqual(refused.exception.code, "blocked")
        listed = services.installed()[0]["versions"][0]
        self.assertEqual(listed["status"].reason, "It breaks maps.")

    def test_a_block_keeps_it_running_but_out_of_new_games(self):
        self.check_a_block_keeps_it_running_but_out_of_new_games("broken")

    def test_a_malware_block_of_the_signed_index_does_the_same(self):
        # Nothing switches it off: the admin decides (SPEC §10.12).
        self.check_a_block_keeps_it_running_but_out_of_new_games("malware")

    def test_another_catalogues_malware_block_refuses_and_warns(self):
        data = zipped(plugin({"a.json": {}}, version="1.0.0"))
        sha = hashlib.sha256(data).hexdigest()
        self.network.answers["https://plugins.example.org/moss.zip"] = data
        self.network.answers[CATALOG] = unsigned(
            [
                {
                    "id": "moss",
                    "versions": [
                        {
                            "version": "1.0.0",
                            "sha256": sha,
                            "download": "https://plugins.example.org/moss.zip",
                        }
                    ],
                }
            ]
        )
        staged = services.install(
            {"type": "catalog", "catalog": CATALOG, "id": "moss"}, actor=self.admin
        )
        with self.captureOnCommitCallbacks(execute=True):
            services.commit(staged, actor=self.admin)
        self.network.answers[CATALOG] = unsigned(
            [
                {
                    "id": "moss",
                    "versions": [
                        {
                            "version": "1.0.0",
                            "sha256": sha,
                            "status": "blocked",
                            "reason": "Coins.",
                            "reasonType": "malware",
                        }
                    ],
                }
            ]
        )
        catalogues.load(CATALOG, fresh=True)
        self.assertTrue(PluginRecord.objects.filter(plugin_id="moss").exists())
        self.assertTrue(catalogues.refusal("moss", "1.0.0", sha))


class ExpiryTests(RegistryTestCase):
    """A signed index ends the use of its yanks at ``expires``, never of its blocks."""

    def setUp(self):
        super().setUp()
        self.entry = self.release("1.0.0")
        self.publish([self.entry])
        self.install_moss()
        self.game = make_game()
        services.enable(self.game, "moss", actor=self.admin)

    def expire(self):
        CatalogueState.objects.filter(url=OFFICIAL).update(
            expires=timezone.now() - timedelta(minutes=1)
        )

    def test_an_expired_index_keeps_its_blocks(self):
        self.publish([self.block(self.entry)])
        catalogues.load(OFFICIAL, fresh=True)
        self.expire()
        # Offline for weeks: the block stays until a newer index lifts it.
        status = catalogues.status_of("moss", "1.0.0", self.entry["sha256"])
        self.assertTrue(status.blocked and status.signed)

    def test_an_expired_index_keeps_refusing_a_blocked_install(self):
        data = self.network.answers[self.entry["download"]]
        services.disable(self.game, "moss", actor=self.admin)
        services.remove("moss", actor=self.admin)
        self.publish([self.block(self.entry)])
        catalogues.load(OFFICIAL, fresh=True)
        self.expire()
        with self.assertRaises(Refused) as refused:
            services.install(
                {"type": "zip", "upload": data, "filename": "moss.zip"},
                actor=self.admin,
            )
        self.assertEqual(refused.exception.code, "blocked")

    def test_an_expired_index_lets_its_yanks_lapse(self):
        self.publish([{**self.entry, "status": "yanked", "reason": "Old."}])
        catalogues.load(OFFICIAL, fresh=True)
        self.assertEqual(
            catalogues.status_of("moss", "1.0.0", self.entry["sha256"]).status, "yanked"
        )
        self.expire()
        self.assertIsNone(catalogues.status_of("moss", "1.0.0", self.entry["sha256"]))


class BrowserTests(RegistryTestCase):
    def test_the_browser_shows_the_registrys_fields(self):
        self.publish(
            [self.release("1.0.0")],
            listing={
                "title": {"en": "Moss"},
                "category": "maps",
                "systems": [{"id": "dnd5e", "version": "^2.0"}, {"id": "fate"}],
                "license": "MIT",
                "media": [{"type": "video", "url": "https://video.example/v"}],
                "status": "deprecated",
                "reason": "Use Fern.",
            },
        )
        entry = services.catalogue(actor=self.admin)["entries"][0]
        self.assertEqual(entry["videos"], ["https://video.example/v"])
        self.assertEqual(
            (entry["category"], entry["systems"], entry["license"]),
            ("maps", ["dnd5e ^2.0", "fate"], "MIT"),
        )
        self.assertEqual(entry["deprecated"], "Use Fern.")

    def test_the_browser_shows_no_pictures(self):
        # Neither the official index nor another catalogue brings pictures into the
        # management interface: their icons and screenshots aren't read.
        self.publish(
            [self.release("1.0.0")],
            listing={
                "title": {"en": "Moss"},
                "icon": "https://taflor.org/registry/files/moss/icon.svg",
                "media": [
                    {
                        "type": "screenshot",
                        "url": "https://taflor.org/registry/files/moss/a.png",
                    }
                ],
            },
        )
        entry = services.catalogue(actor=self.admin)["entries"][0]
        self.assertNotIn("icon", entry)
        self.assertNotIn("screenshots", entry)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("manage:plugin_catalogue"))
        self.assertContains(page, "Moss")
        self.assertNotContains(page, "<img")
        self.assertNotContains(page, "registry/files")

    def test_the_plugin_screens_show_pictures_from_no_other_origin(self):
        self.publish(
            [self.release("1.0.0")],
            listing={"icon": "https://taflor.org/registry/files/moss/icon.svg"},
        )
        self.install_moss()
        self.client.force_login(self.admin)
        own = manage_policy()["img-src"]
        for name, args in (
            ("manage:plugins", []),
            ("manage:plugin_install", []),
            ("manage:plugin_catalogue", []),
            ("manage:plugin", ["moss"]),
        ):
            with self.subTest(name):
                page = self.client.get(reverse(name, args=args))
                self.assertEqual(page.status_code, 200)
                directives = dict(
                    (part.split()[0], part.split()[1:])
                    for part in page["Content-Security-Policy"].split(";")
                    if part.strip()
                )
                self.assertEqual(directives["img-src"], own)


class CheckCommandTests(RegistryTestCase):
    def test_the_command_reads_every_catalogue(self):
        self.publish([self.release("1.0.0")])
        from io import StringIO

        out = StringIO()
        call_command("taflor_catalogues_check", stdout=out)
        self.assertIn(f"{OFFICIAL}: ok", out.getvalue())
        self.assertIn(f"{CATALOG}: no answer", out.getvalue())

    def test_the_dashboard_checks_once_a_day(self):
        self.publish([self.release("1.0.0")])
        with override_settings(TABLE_INSTALL_JOBS_INLINE=True):
            self.assertTrue(catalogues.refresh_if_due())
            self.assertFalse(catalogues.refresh_if_due())
        self.assertTrue(
            CatalogueState.objects.filter(url=OFFICIAL, problem="").exists()
        )


class BannerTests(RegistryTestCase):
    def test_the_admin_sees_a_blocked_plugin(self):
        from taflor_server.manage.access import access_of
        from taflor_server.manage.plugins import notices

        entry = self.release("1.0.0")
        self.publish([entry])
        self.install_moss()
        game = make_game()
        services.enable(game, "moss", actor=self.admin)

        class Request:
            pass

        request = Request()
        request.manage = access_of(self.admin)
        self.assertIsNone(notices.banner(request))
        self.publish(
            [
                {
                    **{k: v for k, v in entry.items() if k != "download"},
                    "status": "blocked",
                    "reason": "Coins.",
                    "reasonType": "malware",
                }
            ]
        )
        catalogues.load(OFFICIAL, fresh=True)
        banner = notices.banner(request)
        self.assertEqual(banner.title, "A catalogue blocks an installed plugin")
        self.assertTrue(banner.count_items)
        self.assertIn("moss 1.0.0", banner.items[0])
        request.manage = access_of(make_user("stranger"))
        self.assertIsNone(notices.banner(request))


class ScreenTests(RegistryTestCase):
    def test_the_plugin_page_says_a_malware_block_keeps_it_running(self):
        entry = self.release("1.0.0")
        self.publish([entry])
        self.install_moss()
        self.publish([self.block(entry)])
        catalogues.load(OFFICIAL, fresh=True)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("manage:plugin", args=["moss"]))
        self.assertContains(page, "It mines coins.")
        self.assertContains(page, "It keeps running where it is on")
        self.assertNotContains(page, "switch-on")


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "registry"


class SampleIndexTests(TestCase):
    """The sample the registry's signer made (RG-3): minisign key files, its printed key id."""

    def test_the_registrys_sample_verifies(self):
        key_line = (FIXTURES / "sample-key.pub").read_text().splitlines()[1]
        key = signing.key_from_minisign(key_line)
        self.assertIn(key.key_id, (FIXTURES / "sample-key.pub").read_text())
        data = (FIXTURES / "sample-index.json").read_bytes()
        accepted = signing.check(
            data, keys=[key], now=datetime(2026, 12, 12, tzinfo=UTC)
        )
        self.assertEqual(accepted.key_id, key.key_id)
        self.assertEqual(accepted.index["signatures"][0]["keyId"], key.key_id)
        self.assertTrue(sources.parse_catalogue(accepted.index))
        changed = data.replace(b'"category": "tools"', b'"category": "tool"')
        with self.assertRaises(signing.IndexRefused):
            signing.check(changed, keys=[key], now=datetime(2026, 12, 12, tzinfo=UTC))


class CompatibilityTests(RegistryTestCase):
    def test_a_version_without_an_api_range_is_compatible(self):
        entry = self.release("1.0.0")
        del entry["api"]
        self.publish([entry])
        self.assertTrue(
            services.catalogue(actor=self.admin)["entries"][0]["compatible"]
        )


@override_settings(TABLE_REGISTRY_KEYS=None)
class UnsignedIndexTests(RegistryTestCase):
    """This release trusts no registry key: the official index is read unsigned, like any other
    catalogue, and its statuses work as before. Only a signed index expires."""

    def publish(self, versions, listing=None, **options):
        self.network.answers[OFFICIAL] = unsigned(
            {
                "catalogueVersion": 1,
                "plugins": [{"id": "moss", "versions": versions, **(listing or {})}],
            }
        )

    def test_an_install_from_the_unsigned_index(self):
        entry = self.release("1.0.0")
        self.publish([entry])
        record = self.install_moss()
        self.assertTrue(record.verified)
        state = CatalogueState.objects.get(url=OFFICIAL)
        self.assertIsNone(state.expires)
        self.assertEqual(state.problem, "")

    def test_a_signature_is_ignored(self):
        self.network.answers[OFFICIAL] = signed(
            {"plugins": [{"id": "moss", "versions": [self.release("1.0.0")]}]},
            key=OTHER_KEY,
        )
        self.assertEqual(self.install_moss().version, "1.0.0")

    def test_yanks_keep_working_and_never_expire(self):
        old, new = self.release("1.0.0"), self.release("1.1.0")
        self.publish([old, {**new, "status": "yanked", "reason": "A broken tile."}])
        self.assertEqual(
            services.catalogue(actor=self.admin)["entries"][0]["version"], "1.0.0"
        )
        status = catalogues.status_of("moss", "1.1.0", new["sha256"])
        self.assertEqual((status.status, status.signed), ("yanked", False))
        # Weeks later, with the index out of reach: the yank stays.
        CatalogueState.objects.filter(url=OFFICIAL).update(
            accepted_at=timezone.now() - timedelta(days=30)
        )
        self.assertEqual(
            catalogues.status_of("moss", "1.1.0", new["sha256"]).status, "yanked"
        )

    def test_blocks_refuse_and_warn(self):
        entry = self.release("1.0.0")
        self.publish([entry])
        self.install_moss()
        game, other = make_game(), make_game()
        services.enable(game, "moss", actor=self.admin)
        self.publish([self.block(entry)])
        catalogues.load(OFFICIAL, fresh=True)
        self.assertEqual(self.locks.pins[game.pk], {"moss": "1.0.0"})
        with self.assertRaises(Refused) as refused:
            services.enable(other, "moss", actor=self.admin)
        self.assertEqual(refused.exception.code, "blocked")
        self.assertIn("It mines coins.", refused.exception.message)
        self.assertEqual(
            [record.plugin_id for record, _status in catalogues.blocked_installs()],
            ["moss"],
        )

    def test_a_signed_index_stored_before_leaves_no_expiry_behind(self):
        CatalogueState.objects.create(
            url=OFFICIAL,
            generated=timezone.now() - timedelta(days=20),
            expires=timezone.now() - timedelta(days=6),
        )
        new = self.release("1.1.0")
        self.publish([{**new, "status": "yanked", "reason": "Old."}])
        catalogues.load(OFFICIAL, fresh=True)
        self.assertIsNone(CatalogueState.objects.get(url=OFFICIAL).expires)
        self.assertEqual(
            catalogues.status_of("moss", "1.1.0", new["sha256"]).status, "yanked"
        )


class KeyTests(RegistryTestCase):
    def test_a_bad_key_setting_says_so(self):
        with override_settings(TABLE_REGISTRY_KEYS=["not a key"]):
            with self.assertRaisesMessage(signing.IndexRefused, "TABLE_REGISTRY_KEYS"):
                catalogues.load(OFFICIAL)
            self.client.force_login(self.admin)
            response = self.client.get(reverse("manage:plugin_catalogue"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "TABLE_REGISTRY_KEYS")

    def test_an_older_index_stored_late_doesnt_lower_the_floor(self):
        now = timezone.now()
        newer = signing.Accepted(
            index={}, generated=now, expires=now + timedelta(days=1), key_id=""
        )
        older = signing.Accepted(
            index={},
            generated=now - timedelta(hours=1),
            expires=now + timedelta(days=1),
            key_id="",
        )
        self.assertTrue(catalogues._store(OFFICIAL, [], newer))
        self.assertFalse(catalogues._store(OFFICIAL, [], older))
        self.assertEqual(CatalogueState.objects.get(url=OFFICIAL).generated, now)


class ReleaseKeyTests(TestCase):
    def test_this_release_ships_no_registry_key(self):
        """The registry doesn't sign its index for now (SPEC §10.12): a release that ships a
        key here requires the signature, and every key must parse."""
        self.assertEqual(signing.REGISTRY_KEYS, ())
