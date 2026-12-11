"""Server extensions from the official registry (``ext_install.registry``, SPEC §9.5, §10.12):
``registry:<id>[@<version>]`` sources, the version an install takes, yanked and blocked
versions, the wheel pinned by the index's sha256, the malware block at the next start, the
"From the catalogue" list and ``taflor extension``. The registry's index is a stand-in for
``installs.catalogues``, and uv a ``FakeRunner``, so nothing here reaches the network."""

import fcntl
import hashlib
import io
import threading
from dataclasses import dataclass
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from taflor_server.models import AuditEntry, ExtensionRecord
from taflor_server.standalone import operator, restart
from taflor_server.standalone.ext_install import actions, lockfile, pipeline, registry
from taflor_server.standalone.ext_install.pipeline import PipelineError
from taflor_server.standalone.manage_extensions import views
from taflor_server.standalone.management.commands import extension as extension_command
from taflor_server.standalone.tests.test_extension_install import PipelineMixin
from taflor_server.standalone.tests.test_manage_extensions import (
    INSTALL,
    LIST,
    ScreenMixin,
)

WHEEL = b"the wheel of demo-ext 1.2.0"
WHEEL_SHA = hashlib.sha256(WHEEL).hexdigest()
MIRROR = "https://taflor.org/registry/files/demo-ext/"


@dataclass(frozen=True)
class Status:
    """``installs.catalogues.Status`` as far as this module reads it."""

    kind: str
    id: str
    version: str
    sha256: str
    status: str
    reason: str = ""
    reason_type: str = ""
    catalog: str = "https://taflor.org/registry/index.json"
    signed: bool = True

    @property
    def blocked(self):
        return self.status == "blocked"

    @property
    def malware(self):
        return self.blocked and self.reason_type == "malware" and self.signed


def version(number, sha256=None, **fields):
    return {
        "version": number,
        "sha256": sha256 or hashlib.sha256(number.encode()).hexdigest(),
        "size": len(WHEEL),
        "download": f"{MIRROR}demo_ext-{number}-py3-none-any.whl",
        "api": ">=1.0,<2",
        "status": "stable",
        "reason": "",
        "reasonType": "",
        **fields,
    }


def listings():
    return {
        "demo-ext": {
            "listing": {
                "id": "demo-ext",
                "package": "demo-ext",
                "plugin": "demo",
                "title": {"en": "Demo extension"},
                "description": {"en": "Adds a demo page."},
                "license": "MIT",
            },
            "versions": [
                version("1.0.0"),
                version("1.2.0", WHEEL_SHA, dependencies=["six>=1.16"]),
                version("1.3.0", status="yanked", reason="breaks saving"),
                version(
                    "1.4.0",
                    status="blocked",
                    reason="steals tokens",
                    reasonType="malware",
                ),
                version("2.0.0", api=">=2"),
            ],
        }
    }


class FakeCatalogues:
    """The part of ``installs.catalogues`` the registry source uses."""

    OFFICIAL_INDEX = "https://taflor.org/registry/index.json"

    def __init__(self):
        self.listings = listings()
        self.found = []
        self.error = None
        self.fresh = []

    def official_listings(self, kind="extension", *, fresh=False):
        self.fresh.append(fresh)
        if self.error:
            raise self.error
        return self.listings

    def statuses(self, kind="plugin"):
        return [status for status in self.found if status.kind == kind]

    def refusal(self, item_id, number, sha256, *, kind="plugin"):
        for status in self.statuses(kind):
            if (status.id, status.version, status.sha256) == (item_id, number, sha256):
                if status.blocked:
                    return (
                        f"{status.catalog} blocks {item_id} {number}: {status.reason}"
                    )
        return None


class RegistryMixin:
    def setUp(self):
        super().setUp()
        self.catalogues = FakeCatalogues()
        self.downloads = []
        for name, value in (
            ("_catalogues", lambda: self.catalogues),
            ("_off", lambda catalogues: ""),
            ("download", self.fake_download),
            ("logger", mock.Mock()),
        ):
            patched = mock.patch.object(registry, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def fake_download(self, release, path):
        self.downloads.append(release.url)
        data = WHEEL if release.sha256 == WHEEL_SHA else release.version.encode()
        if hashlib.sha256(data).hexdigest() != release.sha256:
            raise PipelineError("its sha256 differs")
        path.write_bytes(data)

    def malware(self, sha256=WHEEL_SHA, number="1.2.0"):
        return Status(
            "extension",
            "demo-ext",
            number,
            sha256,
            "blocked",
            "steals tokens",
            "malware",
        )


class SourceTests(SimpleTestCase):
    def test_registry_sources(self):
        source = pipeline.parse_source("registry:demo-ext@1.2.0")
        self.assertEqual(
            (source.kind, source.requirement, source.ref),
            ("registry", "demo-ext", "1.2.0"),
        )
        self.assertEqual(pipeline.parse_source("registry:demo-ext").ref, "")
        self.assertEqual(
            pipeline.parse_source("registry:demo-ext@1.0.0-beta.1").ref, "1.0.0-beta.1"
        )
        for bad in (
            "registry:",
            "registry:Demo",
            "registry:demo-ext@1.2",
            "registry:demo-ext@latest",
            "registry:../x",
            "registry:demo-ext@1.2.0 --index-url x",
        ):
            with self.subTest(bad), self.assertRaises(PipelineError):
                pipeline.parse_source(bad)

    def test_compatible(self):
        self.assertTrue(registry.compatible(">=1.0,<2"))
        self.assertTrue(registry.compatible(""))
        self.assertFalse(registry.compatible(">=2"))
        self.assertFalse(registry.compatible("not a range"))


@override_settings(TABLE_DATA_DIR="/nonexistent")
class ResolveTests(RegistryMixin, SimpleTestCase):
    def test_the_newest_stable_compatible_version(self):
        # 1.3.0 is yanked, 1.4.0 blocked and 2.0.0 needs another API: 1.2.0.
        release = registry.resolve("demo-ext")
        self.assertEqual(
            (release.version, release.sha256, release.package, release.warnings),
            ("1.2.0", WHEEL_SHA, "demo-ext", ()),
        )
        self.assertEqual(self.catalogues.fresh, [True])

    def test_a_yanked_version_only_when_named(self):
        release = registry.resolve("demo-ext", "1.3.0")
        self.assertEqual(release.version, "1.3.0")
        self.assertIn("yanked demo-ext 1.3.0: breaks saving", release.warnings[0])

    def test_refusals(self):
        for item_id, number, message in (
            ("demo-ext", "1.4.0", "blocks demo-ext 1.4.0: steals tokens"),
            ("demo-ext", "2.0.0", "needs the extension API >=2"),
            ("demo-ext", "9.9.9", "no version 9.9.9"),
            ("other", None, "lists no server extension other"),
        ):
            with self.subTest(number), self.assertRaisesMessage(PipelineError, message):
                registry.resolve(item_id, number)

    def test_a_block_of_another_catalogue(self):
        self.catalogues.found = [
            Status("extension", "demo-ext", "1.2.0", WHEEL_SHA, "blocked", "licence")
        ]
        with self.assertRaisesMessage(PipelineError, "blocks demo-ext 1.2.0: licence"):
            registry.resolve("demo-ext", "1.2.0")

    def test_no_index(self):
        from taflor_server.installs.fetch import FetchError

        self.catalogues.error = FetchError("the signature doesn't match")
        with self.assertRaisesMessage(PipelineError, "the signature doesn't match"):
            registry.resolve("demo-ext")
        rows, problem = registry.catalogue()
        self.assertEqual(rows, [])
        self.assertIn("the signature doesn't match", problem)

    def test_no_wheel(self):
        self.catalogues.listings["demo-ext"]["versions"][1]["download"] = (
            "https://taflor.org/registry/files/demo-ext/x.zip"
        )
        with self.assertRaisesMessage(PipelineError, "no wheel to download"):
            registry.resolve("demo-ext", "1.2.0")

    def test_the_catalogue_list(self):
        rows, problem = registry.catalogue()
        self.assertEqual(problem, "")
        (row,) = rows
        self.assertEqual(
            (row["title"], row["license"], row["plugin"], row["offer"]["version"]),
            ("Demo extension", "MIT", "demo", "1.2.0"),
        )
        self.assertEqual(row["offer"]["dependencies"], ["six>=1.16"])
        self.assertEqual(
            [(v["version"], v["status"], v["compatible"]) for v in row["versions"]],
            [
                ("2.0.0", "stable", False),
                ("1.4.0", "blocked", True),
                ("1.3.0", "yanked", True),
                ("1.2.0", "stable", True),
                ("1.0.0", "stable", True),
            ],
        )
        self.assertEqual(self.catalogues.fresh, [False])


class DownloadTests(SimpleTestCase):
    def release(self, **fields):
        return registry.Release(
            **{
                "id": "demo-ext",
                "version": "1.2.0",
                "package": "demo-ext",
                "url": f"{MIRROR}demo_ext-1.2.0-py3-none-any.whl",
                "sha256": WHEEL_SHA,
                "size": len(WHEEL),
                **fields,
            }
        )

    def test_the_wheel_must_match_the_index(self):
        import tempfile
        from pathlib import Path

        folder = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, folder, ignore_errors=True)
        path = folder / "demo_ext-1.2.0-py3-none-any.whl"
        with mock.patch.object(registry.fetch, "fetch", return_value=WHEEL) as fetched:
            registry.download(self.release(), path)
        self.assertEqual(path.read_bytes(), WHEEL)
        self.assertEqual(fetched.call_args.kwargs["max_bytes"], len(WHEEL))
        path.unlink()
        with (
            mock.patch.object(registry.fetch, "fetch", return_value=b"x" * len(WHEEL)),
            self.assertRaisesMessage(PipelineError, "sha256 differs"),
        ):
            registry.download(self.release(), path)
        with (
            mock.patch.object(registry.fetch, "fetch", return_value=WHEEL + b"!"),
            self.assertRaisesMessage(PipelineError, "the registry says"),
        ):
            registry.download(self.release(), path)
        self.assertEqual(list(folder.iterdir()), [])


class InstallTests(RegistryMixin, PipelineMixin, TestCase):
    def setUp(self):
        super().setUp()
        overridden = override_settings(TABLE_DATA_DIR=self.data, TAFLOR_CONFIG="")
        overridden.enable()
        self.addCleanup(overridden.disable)
        operator.reset()
        self.addCleanup(operator.reset)

    def install(self, source="registry:demo-ext"):
        return actions.install(source, runner=self.runner)

    def test_the_wheel_pinned_by_the_index(self):
        app, entry = self.install()
        self.assertEqual(app, "demo_ext")
        self.assertEqual(entry["sha256"], WHEEL_SHA)
        self.assertEqual(entry["wheel"], f"{WHEEL_SHA}/demo_ext-1.2.0-py3-none-any.whl")
        self.assertEqual(
            entry["resolved"],
            {
                "type": "registry",
                "id": "demo-ext",
                "version": "1.2.0",
                "package": "demo-ext",
                "url": f"{MIRROR}demo_ext-1.2.0-py3-none-any.whl",
            },
        )
        self.assertEqual(
            (entry["source"], entry["version"]), ("registry:demo-ext", "1.2.0")
        )
        self.assertEqual(
            (self.data / "extensions/wheels" / entry["wheel"]).read_bytes(), WHEEL
        )
        # Its dependencies resolve as for any wheel.
        self.assertEqual(self.lock()["packages"][0].split(" ")[0], "six==1.17.0")
        audit = AuditEntry.objects.get(action="extension.install")
        self.assertEqual(audit.sha256, WHEEL_SHA)

    def test_an_update_is_audited_as_one(self):
        self.install("registry:demo-ext@1.2.0")
        self.install("registry:demo-ext@1.2.0")
        audit = AuditEntry.objects.get(action="extension.update")
        self.assertEqual(audit.detail["from"], "1.2.0")

    def test_the_wheel_must_be_the_listed_package_and_version(self):
        self.catalogues.listings["demo-ext"]["listing"]["package"] = "other-ext"
        with self.assertRaisesMessage(PipelineError, "the registry lists other-ext"):
            self.install()
        self.catalogues.listings = listings()
        self.runner.packages["demo-ext"]["version"] = "1.2.1"
        with self.assertRaisesMessage(PipelineError, "the registry lists 1.2.0"):
            self.install()
        self.assertEqual(self.lock()["extensions"], {})
        self.assertFalse(AuditEntry.objects.exists())
        # The refused wheel is gone again.
        self.assertEqual(list((self.data / "extensions/wheels").iterdir()), [])

    def test_a_blocked_wheel_from_any_source(self):
        # The pip source's wheel has the hash FakeRunner gives it: the catalogue blocks it.
        sha256 = lockfile.wheel_sha256(
            {"requirement": self.pin_of("pip:demo-ext==1.2.0")}
        )
        self.catalogues.found = [self.malware(sha256)]
        with self.assertRaisesMessage(
            PipelineError, "blocks this wheel (demo-ext 1.2.0)"
        ):
            self.install("pip:demo-ext==1.2.0")
        # blocked.json refuses it too, without any catalogue.
        self.catalogues.found = []
        lockfile.write_blocked(
            self.data,
            {WHEEL_SHA: {"id": "demo-ext", "version": "1.2.0", "reason": "x"}},
        )
        with self.assertRaisesMessage(
            PipelineError, "blocked this wheel (demo-ext 1.2.0)"
        ):
            self.install()

    def two_hashes(self, blocked_sha):
        """A pinned pip line with two wheels, ``blocked_sha`` the second, in the lock."""
        first = "a" * 64
        lock = lockfile.empty_lock()
        lock["extensions"]["demo_ext"] = {
            "source": "pip:demo-ext==1.2.0",
            "origin": lockfile.ORIGIN_UI,
            "version": "1.2.0",
            "status": lockfile.INSTALLED,
            "requirement": (
                f"demo-ext==1.2.0 --hash=sha256:{first} --hash=sha256:{blocked_sha}"
            ),
        }
        lockfile.write_lock(self.data, lock)
        return lock["extensions"]["demo_ext"]

    def test_every_hash_of_a_pinned_line_counts(self):
        # uv writes one hash per wheel of the version, and pip installs any of them: a block
        # of the second is a block of the line.
        blocked_sha = "b" * 64
        entry = self.two_hashes(blocked_sha)
        self.assertEqual(lockfile.wheel_hashes(entry), {"a" * 64, blocked_sha})
        self.catalogues.found = [self.malware(blocked_sha)]
        with self.assertRaisesMessage(
            PipelineError, "blocks this wheel (demo-ext 1.2.0)"
        ):
            registry.vet(entry)
        self.assertEqual(
            registry.block(statuses=[self.malware(blocked_sha)]), ["demo_ext"]
        )
        self.assertIn(blocked_sha, lockfile.read_blocked(self.data))
        self.assertIn("blocked", self.lock()["extensions"]["demo_ext"])
        self.catalogues.found = []
        with self.assertRaisesMessage(
            PipelineError, "blocked this wheel (demo-ext 1.2.0)"
        ):
            registry.vet(entry)
        # Gone from the lock, it leaves blocked.json.
        lockfile.write_lock(self.data, lockfile.empty_lock())
        registry.forget(entry)
        self.assertEqual(lockfile.read_blocked(self.data), {})

    def test_an_entry_without_fields_blocks(self):
        # A hand-edited blocked.json: the key alone blocks.
        self.two_hashes("b" * 64)
        lockfile.write_blocked(self.data, {"b" * 64: {}})
        entry = self.lock()["extensions"]["demo_ext"]
        self.assertTrue(lockfile.left_out(entry))
        apps, _lock, _safe = lockfile.wanted(self.data, "", {})
        self.assertEqual(apps, [])
        with self.assertRaisesMessage(PipelineError, "blocked this wheel (? ?)"):
            registry.vet(entry)

    def test_forget_waits_for_the_blocked_lock(self):
        # block and forget change blocked.json under blocked.lock, so neither loses the
        # other's change. forget touches no database, which a thread here mustn't.
        entry = self.two_hashes("b" * 64)
        lockfile.write_lock(self.data, lockfile.empty_lock())
        lockfile.write_blocked(self.data, {"b" * 64: {"id": "demo-ext"}})
        path = self.data / "extensions" / "blocked.lock"
        with open(path, "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            worker = threading.Thread(target=registry.forget, args=(entry,))
            worker.start()
            worker.join(0.3)
            self.assertTrue(worker.is_alive())
            self.assertIn("b" * 64, lockfile.read_blocked(self.data))
        worker.join(10)
        self.assertEqual(lockfile.read_blocked(self.data), {})

    def pin_of(self, source):
        scratch = self.data / "pin"
        scratch.mkdir()
        try:
            return self.pipeline.pin(pipeline.parse_source(source), scratch)[
                "requirement"
            ]
        finally:
            __import__("shutil").rmtree(scratch)

    def test_malware_switches_it_off_at_the_next_start(self):
        self.install()
        actions.install(self.folder("boom-ext"), runner=self.runner)
        lock = self.lock()
        self.assertTrue(lockfile.venv_fits(self.data, lock))
        ExtensionRecord.objects.filter(app_name="demo_ext").update(status="active")
        # What this process loaded: both.
        loaded = lockfile.Loaded(["demo_ext", "boom_ext"], lock, False)

        self.assertEqual(registry.block(statuses=[self.malware()]), ["demo_ext"])
        # Once is enough: the next index changes nothing.
        self.assertEqual(registry.block(statuses=[self.malware()]), [])
        self.assertIn(WHEEL_SHA, lockfile.read_blocked(self.data))

        lock = self.lock()
        self.assertEqual(
            lock["extensions"]["demo_ext"]["blocked"]["reason"], "steals tokens"
        )
        apps, _lock, _safe = lockfile.wanted(self.data, "", {})
        self.assertEqual(apps, ["boom_ext"])
        self.assertFalse(lockfile.venv_fits(self.data, lock))
        self.assertIn(
            "demo_ext is blocked by the registry as malware and stays out.",
            restart.changes(loaded, apps, lock, False),
        )
        record = ExtensionRecord.objects.get(app_name="demo_ext")
        self.assertEqual(record.status, "failed")
        self.assertIn("blocks it as malware (steals tokens)", record.detail)
        audit = AuditEntry.objects.get(action="extension.block")
        self.assertEqual(
            (audit.target, audit.sha256, audit.detail["name"]),
            ("demo_ext", WHEEL_SHA, "demo-ext"),
        )

        # The next start's sync builds the venv without it. The lock keeps the entry, for the
        # removal, but never writes the block into it.
        said = self.pipeline.sync({})
        self.assertTrue(any("built the extensions' venv" in line for line in said))
        self.assertTrue(lockfile.venv_fits(self.data, self.lock()))
        site = lockfile.site_packages(lockfile.current_venv(self.data))
        self.assertFalse((site / "demo_ext").exists())
        self.assertTrue((site / "boom_ext").exists())
        raw = (self.data / "extensions/extensions.lock").read_text()
        self.assertIn("demo_ext", raw)
        self.assertNotIn("steals tokens", raw)

        # Removing it works without loading it. Its wheel leaves blocked.json, so the
        # catalogues alone decide on another install: refused while the block stands, allowed
        # once the registry has lifted it.
        actions.remove("demo_ext", keep_data=True, runner=self.runner)
        self.assertNotIn("demo_ext", self.lock()["extensions"])
        self.assertEqual(lockfile.read_blocked(self.data), {})
        self.catalogues.found = [self.malware()]
        with self.assertRaisesMessage(PipelineError, "blocks demo-ext 1.2.0"):
            self.install("registry:demo-ext@1.2.0")
        self.catalogues.found = []
        self.install("registry:demo-ext@1.2.0")

    def test_a_block_by_taflor_toml_too(self):
        # An extension taflor.toml enables is left out the same way.
        self.install()
        registry.block(statuses=[self.malware()])
        config = self.data / "taflor.toml"
        config.write_text('[extensions]\nenabled = ["demo_ext", "other_ext"]\n')
        apps, _lock, _safe = lockfile.wanted(self.data, config, {})
        self.assertEqual(apps, ["other_ext"])

    def test_other_statuses_change_nothing(self):
        self.install()
        yanked = Status("extension", "demo-ext", "1.2.0", WHEEL_SHA, "yanked", "old")
        licence = Status(
            "extension", "demo-ext", "1.2.0", WHEEL_SHA, "blocked", "licence", "license"
        )
        unsigned = Status(
            "extension",
            "demo-ext",
            "1.2.0",
            WHEEL_SHA,
            "blocked",
            "x",
            "malware",
            signed=False,
        )
        plugin = Status(
            "plugin", "demo-ext", "1.2.0", WHEEL_SHA, "blocked", "x", "malware"
        )
        self.assertEqual(
            registry.block(statuses=[yanked, licence, unsigned, plugin]), []
        )
        self.assertEqual(lockfile.read_blocked(self.data), {})


class CommandTests(RegistryMixin, PipelineMixin, TestCase):
    def setUp(self):
        super().setUp()
        overridden = override_settings(TABLE_DATA_DIR=self.data, TAFLOR_CONFIG="")
        overridden.enable()
        self.addCleanup(overridden.disable)
        operator.reset()
        self.addCleanup(operator.reset)
        runner = mock.patch.object(extension_command.Command, "runner", self.runner)
        runner.start()
        self.addCleanup(runner.stop)

    def run_command(self, *args):
        out, err = io.StringIO(), io.StringIO()
        call_command("extension", *args, stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_install_a_yanked_version_with_a_warning(self):
        self.catalogues.listings["demo-ext"]["versions"][2]["sha256"] = WHEEL_SHA
        self.catalogues.listings["demo-ext"]["versions"][1]["sha256"] = "0" * 64
        self.runner.packages["demo-ext"]["version"] = "1.3.0"
        out, err = self.run_command("install", "registry:demo-ext@1.3.0")
        self.assertIn("Installed demo-ext 1.3.0 as demo_ext.", out)
        self.assertIn("Warning: The registry has yanked demo-ext 1.3.0", err)

    def test_refused_and_listed_as_blocked(self):
        with self.assertRaisesMessage(CommandError, "blocks demo-ext 1.4.0"):
            self.run_command("install", "registry:demo-ext@1.4.0")
        self.run_command("install", "registry:demo-ext")
        registry.block(statuses=[self.malware()])
        out, _err = self.run_command("list")
        self.assertIn(
            "demo_ext 1.2.0 (ui): blocked, the registry blocks it as malware", out
        )
        self.assertIn("source: registry:demo-ext", out)


class ScreenTests(RegistryMixin, ScreenMixin, TestCase):
    def test_the_catalogue_and_an_install_from_it(self):
        html = self.client.get(LIST).content.decode()
        self.assertIn("From the catalogue", html)
        self.assertIn("Demo extension", html)
        self.assertIn("MIT", html)
        self.assertIn("compatible (api &gt;=1.0,&lt;2)", html)
        self.assertIn("six&gt;=1.16", html)
        self.assertIn("breaks saving", html)
        self.assertIn('value="registry:demo-ext@1.2.0"', html)

        response = self.client.post(INSTALL, {"source": "registry:demo-ext@1.2.0"})
        html = response.content.decode()
        self.assertIn("Demo extension 1.2.0", html)
        self.assertIn("from the registry's copy", html)
        response = self.client.post(
            INSTALL,
            {"source": "registry:demo-ext@1.2.0", "confirm_step": "1", "confirm": "on"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.lock()["extensions"]["demo_ext"]["sha256"], WHEEL_SHA)
        html = self.client.get(LIST).content.decode()
        self.assertIn("1.2.0 installed", html)
        self.assertNotIn('value="registry:demo-ext@1.2.0"', html)

    def test_a_yanked_version_warns_and_a_blocked_one_is_refused(self):
        html = self.client.post(
            INSTALL, {"source": "registry:demo-ext@1.3.0"}
        ).content.decode()
        self.assertIn("yanked demo-ext 1.3.0: breaks saving", html)
        response = self.client.post(INSTALL, {"source": "registry:demo-ext@1.4.0"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("steals tokens", response.content.decode())

    def test_an_older_offer_installs_rather_than_updates(self):
        # 1.3.0 is yanked and installed by name: the offer, 1.2.0, is older.
        self.catalogues.listings["demo-ext"]["versions"][2]["sha256"] = WHEEL_SHA
        self.catalogues.listings["demo-ext"]["versions"][1]["sha256"] = "0" * 64
        self.runner.packages["demo-ext"]["version"] = "1.3.0"
        self.install("registry:demo-ext@1.3.0")
        html = self.client.get(LIST).content.decode()
        self.assertIn("Install 1.2.0", html)
        self.assertNotIn("Update to 1.2.0", html)

    def test_the_statuses_are_read_once_for_the_list(self):
        self.install("registry:demo-ext@1.2.0")
        lock = self.lock()
        lock["extensions"]["other_ext"] = dict(
            lock["extensions"]["demo_ext"], sha256="c" * 64
        )
        lockfile.write_lock(self.data, lock)
        with mock.patch.object(
            self.catalogues, "statuses", wraps=self.catalogues.statuses
        ) as statuses:
            views.rows()
            views.warned_banner(mock.Mock(manage=mock.Mock(is_admin=True)))
        self.assertEqual(statuses.call_count, 2)

    def test_the_index_unavailable(self):
        from taflor_server.installs.fetch import FetchError

        self.catalogues.error = FetchError("the index has expired")
        html = self.client.get(LIST).content.decode()
        self.assertIn("the index has expired", html)

    def test_the_malware_notice(self):
        self.install("registry:demo-ext@1.2.0")
        registry.block(statuses=[self.malware()])
        html = self.client.get(LIST).content.decode()
        self.assertIn("The registry blocks a server extension as malware.", html)
        self.assertIn("demo_ext: steals tokens", html)
        self.assertIn("blocked as malware", html)

    def test_another_block_warns(self):
        self.install("registry:demo-ext@1.2.0")
        self.catalogues.found = [
            Status(
                "extension",
                "demo-ext",
                "1.2.0",
                WHEEL_SHA,
                "blocked",
                "no licence",
                "license",
            )
        ]
        html = self.client.get(LIST).content.decode()
        self.assertIn("A catalogue blocks an installed server extension.", html)
        self.assertIn("demo_ext: no licence", html)
        self.assertIn("The registry blocks this version: no licence", html)
        self.assertNotIn("blocked as malware", html)
