"""The registry on the server (SPEC §10.12, RG-1): the signed official index, the statuses of
every catalogue, the malware switch-off and its undo, the banner and the catalogue browser's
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

from taflor_server import locks as real_locks
from taflor_server.installs import catalogues, services, signing, sources
from taflor_server.installs.services import Refused
from taflor_server.installs.tests.archives import plugin, zipped
from taflor_server.models import AuditEntry, CatalogueState, PluginRecord
from taflor_server.testing.fixtures import make_game, make_user
from taflor_server.tests.test_installs_services import (
    CATALOG,
    ServiceTestCase,
    standalone,
)

OFFICIAL = catalogues.OFFICIAL_INDEX
MIRROR = catalogues.MIRROR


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


def signed(index, *, key=CI_KEY, generated=None, expires=None):
    """``index`` with ``generated``, ``expires`` and a signature of ``key``, as bytes."""
    now = timezone.now()
    body = {
        "catalogueVersion": 1,
        "generated": stamp(generated or now - timedelta(minutes=1)),
        "expires": stamp(expires or now + timedelta(days=14)),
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
    return json.dumps(body, ensure_ascii=False, indent=1).encode()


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
        # The shipped keys are placeholders until RG-3.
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
        """An archive of ``moss`` at ``version`` on the mirror: its index entry."""
        data = zipped(plugin({"a.json": {}}, version=version))
        url = f"{MIRROR}moss/{version}.zip"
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
        self.assertEqual(state.problem, "")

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
        found = services.catalogue(actor=self.admin)
        self.assertIn("No signature", found["problems"][0])

    def test_an_unreachable_index_changes_nothing_installed(self):
        entry = self.release("1.0.0")
        self.publish([entry])
        self.install_moss()
        del self.network.answers[OFFICIAL]
        self.assertEqual(catalogues.refresh()[0][0], OFFICIAL)
        self.assertTrue(catalogues.refresh()[0][1])
        self.assertEqual(PluginRecord.objects.get().switched_off, {})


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

    def test_a_block_keeps_it_running_but_out_of_new_games(self):
        entry = self.release("1.0.0")
        self.publish([entry])
        self.install_moss()
        playing, other = make_game(), make_game()
        services.enable(playing, "moss", actor=self.admin)
        self.publish([self.block(entry, "broken", "It breaks maps.")])
        catalogues.load(OFFICIAL, fresh=True)
        record = PluginRecord.objects.get()
        self.assertEqual(record.switched_off, {})
        self.assertEqual(self.locks.pins[playing.pk], {"moss": "1.0.0"})
        with self.assertRaises(Refused) as refused:
            services.enable(other, "moss", actor=self.admin)
        self.assertEqual(refused.exception.code, "blocked")
        listed = services.installed()[0]["versions"][0]
        self.assertEqual(listed["status"].reason, "It breaks maps.")

    def test_an_unsigned_catalogues_malware_block_only_warns(self):
        data = zipped(plugin({"a.json": {}}, version="1.0.0"))
        sha = hashlib.sha256(data).hexdigest()
        self.network.answers["https://plugins.example.org/moss.zip"] = data
        self.network.answers[CATALOG] = json.dumps(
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
        ).encode()
        staged = services.install(
            {"type": "catalog", "catalog": CATALOG, "id": "moss"}, actor=self.admin
        )
        with self.captureOnCommitCallbacks(execute=True):
            services.commit(staged, actor=self.admin)
        self.network.answers[CATALOG] = json.dumps(
            [
                {
                    "id": "moss",
                    "versions": [
                        {
                            "version": "1.0.0",
                            "sha256": sha,
                            "status": "blocked",
                            "reasonType": "malware",
                        }
                    ],
                }
            ]
        ).encode()
        catalogues.load(CATALOG, fresh=True)
        self.assertEqual(PluginRecord.objects.get().switched_off, {})
        self.assertTrue(catalogues.refusal("moss", "1.0.0", sha))


class MalwareTests(RegistryTestCase):
    def setUp(self):
        super().setUp()
        self.entry = self.release("1.0.0")
        self.publish([self.entry])
        self.install_moss()
        self.game, self.other = make_game(), make_game()
        services.enable(self.game, "moss", actor=self.admin)

    def switch_off(self):
        self.publish([self.block(self.entry)])
        catalogues.load(OFFICIAL, fresh=True)
        return PluginRecord.objects.get()

    def test_a_malware_block_switches_it_off_everywhere_with_audit_rows(self):
        record = self.switch_off()
        self.assertEqual(record.switched_off["reason"], "It mines coins.")
        self.assertEqual(record.switched_off["games"], [self.game.pk])
        rows = AuditEntry.objects.filter(action="plugin.switch_off").order_by("pk")
        self.assertEqual([row.game_id for row in rows], [None, self.game.pk])
        self.assertEqual(rows[0].detail["reasonType"], "malware")
        # The data stays: the record and the pin are kept.
        self.assertEqual(self.locks.pins[self.game.pk], {"moss": "1.0.0"})
        # A second check doesn't switch it off twice.
        catalogues.load(OFFICIAL, fresh=True)
        self.assertEqual(
            AuditEntry.objects.filter(action="plugin.switch_off").count(), 2
        )

    def test_nothing_switches_it_on_again(self):
        self.switch_off()
        for call in (
            lambda: services.enable(self.other, "moss", actor=self.admin),
            lambda: services.update(self.other, "moss", "1.0.0", actor=self.admin),
            lambda: services.update_all_games("moss", "1.0.0", actor=self.admin),
        ):
            with self.subTest(call=call), self.assertRaises(Refused) as refused:
                call()
            self.assertEqual(refused.exception.code, "blocked")
        # Even when the index no longer blocks it: only the admin's undo brings it back.
        self.publish([self.entry])
        catalogues.load(OFFICIAL, fresh=True)
        with self.assertRaises(Refused):
            services.enable(self.other, "moss", actor=self.admin)

    def test_the_admin_undoes_a_false_positive_once_the_block_is_lifted(self):
        self.switch_off()
        with self.assertRaises(Refused) as refused:
            services.undo_switch_off("moss", "1.0.0", actor=self.admin)
        self.assertEqual(refused.exception.code, "blocked")
        with self.assertRaises(Refused) as refused:
            services.undo_switch_off("moss", "1.0.0", actor=self.someone)
        self.assertEqual(refused.exception.code, "permission")
        self.publish([self.entry])
        catalogues.load(OFFICIAL, fresh=True)
        services.undo_switch_off("moss", "1.0.0", actor=self.admin)
        self.assertEqual(PluginRecord.objects.get().switched_off, {})
        rows = AuditEntry.objects.filter(action="plugin.switch_off_undo")
        self.assertEqual(sorted(row.game_id or 0 for row in rows), [0, self.game.pk])
        self.assertEqual(rows.get(game=None).actor, self.admin)
        services.enable(self.other, "moss", actor=self.admin)

    def test_an_expired_index_ends_its_statuses_but_not_the_switch_off(self):
        self.switch_off()
        CatalogueState.objects.filter(url=OFFICIAL).update(
            expires=timezone.now() - timedelta(minutes=1)
        )
        self.assertIsNone(catalogues.status_of("moss", "1.0.0", self.entry["sha256"]))
        self.assertTrue(PluginRecord.objects.get().switched_off)


class LockDropTests(TestCase):
    def test_a_switched_off_version_drops_out_of_the_lock_with_its_pin_kept(self):
        game = make_game()
        PluginRecord.objects.create(
            plugin_id="moss",
            version="1.0.0",
            kind="content",
            tier="content",
            sha256="a" * 64,
            manifest={"id": "moss", "version": "1.0.0"},
            switched_off={"reason": "It mines coins."},
        )
        game.settings = {"plugins": {"pins": {"moss": "1.0.0"}}}
        game.save()
        with override_settings(TABLE_PLUGINS=standalone()):
            lock = real_locks.resolve(game)
        self.assertEqual(
            [(d.plugin_id, d.code) for d in lock.drops], [("moss", "blocked")]
        )
        self.assertIn("It mines coins.", lock.drops[0].message)
        game.refresh_from_db()
        self.assertEqual(game.settings["plugins"]["pins"], {"moss": "1.0.0"})


class BrowserTests(RegistryTestCase):
    def test_the_browser_shows_the_registrys_fields(self):
        self.publish(
            [self.release("1.0.0")],
            listing={
                "title": {"en": "Moss"},
                "category": "maps",
                "systems": ["dnd5e"],
                "license": "MIT",
                "icon": f"{MIRROR}moss/1.0.0/icon.svg",
                "media": [
                    {"type": "screenshot", "url": f"{MIRROR}moss/1.0.0/a.png"},
                    {"type": "screenshot", "url": "https://tracker.example/b.png"},
                    {"type": "video", "url": "https://video.example/v"},
                ],
                "status": "deprecated",
                "reason": "Use Fern.",
            },
        )
        entry = services.catalogue(actor=self.admin)["entries"][0]
        self.assertEqual(entry["icon"], f"{MIRROR}moss/1.0.0/icon.svg")
        self.assertEqual(
            [s["url"] for s in entry["screenshots"]], [f"{MIRROR}moss/1.0.0/a.png"]
        )
        self.assertEqual(entry["videos"], ["https://video.example/v"])
        self.assertEqual(
            (entry["category"], entry["systems"], entry["license"]),
            ("maps", ["dnd5e"], "MIT"),
        )
        self.assertTrue(entry["needs_new"])
        self.assertEqual(entry["deprecated"], "Use Fern.")

    def test_another_catalogue_shows_no_pictures(self):
        data = zipped(plugin({"a.json": {}}, version="1.0.0"))
        self.network.answers[CATALOG] = json.dumps(
            [
                {
                    "id": "moss",
                    "icon": f"{MIRROR}moss/icon.svg",
                    "versions": [
                        {
                            "version": "1.0.0",
                            "sha256": hashlib.sha256(data).hexdigest(),
                            "manifest": "https://plugins.example.org/m.json",
                            "tier": "content",
                        }
                    ],
                }
            ]
        ).encode()
        entries = services.catalogue(actor=self.admin)["entries"]
        self.assertEqual(
            [(e["catalog"], e["icon"], e["needs_new"]) for e in entries],
            [(CATALOG, "", False)],
        )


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
    def test_the_admin_and_the_game_master_see_the_switch_off(self):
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
        self.assertEqual(banner.title, "A plugin was switched off as malware")
        self.assertIn("moss 1.0.0", banner.items[0])
        request.manage = access_of(make_user("stranger"))
        self.assertIsNone(notices.banner(request))


class ScreenTests(RegistryTestCase):
    def test_the_plugin_page_offers_the_undo(self):
        entry = self.release("1.0.0")
        self.publish([entry])
        self.install_moss()
        self.publish([self.block(entry)])
        catalogues.load(OFFICIAL, fresh=True)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("manage:plugin", args=["moss"]))
        self.assertContains(page, "switched off: malware")
        self.assertContains(page, reverse("manage:plugin_switch_on", args=["moss"]))
        refused = self.client.post(
            reverse("manage:plugin_switch_on", args=["moss"]), {"version": "1.0.0"}
        )
        self.assertEqual(refused.status_code, 400)
        self.publish([entry])
        catalogues.load(OFFICIAL, fresh=True)
        done = self.client.post(
            reverse("manage:plugin_switch_on", args=["moss"]), {"version": "1.0.0"}
        )
        self.assertEqual(done.status_code, 302)
        self.assertEqual(PluginRecord.objects.get().switched_off, {})

    def test_the_install_screen_allows_pictures_from_the_mirror(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("manage:plugin_install"))
        policy = response.headers["Content-Security-Policy"]
        img = next(part for part in policy.split(";") if "img-src" in part)
        self.assertIn(catalogues.MIRROR_ORIGIN, img)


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


class OfficialIndexHookTests(RegistryTestCase):
    def test_official_index_and_its_signal(self):
        from taflor_server.installs.signals import official_index_accepted

        seen = []

        def receiver(sender, index, statuses, **kwargs):
            seen.append((index["catalogueVersion"], [s.kind for s in statuses]))

        official_index_accepted.connect(receiver)
        self.addCleanup(official_index_accepted.disconnect, receiver)
        entry = self.release("1.0.0")
        self.network.answers[OFFICIAL] = signed(
            {
                "plugins": [{"id": "moss", "versions": [entry]}],
                "extensions": [
                    {
                        "id": "clocks",
                        "versions": [
                            {
                                "version": "1.0.0",
                                "sha256": "e" * 64,
                                "status": "blocked",
                                "reason": "Coins.",
                                "reasonType": "malware",
                            }
                        ],
                    }
                ],
            }
        )
        self.assertEqual(catalogues.official_index()["catalogueVersion"], 1)
        self.assertEqual(seen, [(1, ["extension"])])
        status = catalogues.status_of("clocks", "1.0.0", "e" * 64, kind="extension")
        self.assertTrue(status.malware)
        listed = catalogues.official_listings()["clocks"]["versions"][0]
        self.assertEqual(listed["reasonType"], "malware")
        del self.network.answers[OFFICIAL]
        self.assertIsNone(catalogues.official_index(fresh=True))
        with override_settings(TABLE_PLUGINS=standalone(catalogs=[CATALOG])):
            self.assertIsNone(catalogues.official_index())

    def test_a_version_without_an_api_range_is_compatible(self):
        entry = self.release("1.0.0")
        del entry["api"]
        self.publish([entry])
        self.assertTrue(
            services.catalogue(actor=self.admin)["entries"][0]["compatible"]
        )
