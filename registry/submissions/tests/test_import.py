"""import_listings with the listings of taflor/registry main 124bb7f, and write_index --check
against the live index of 2026-12-15 (both saved as fixtures)."""

import hashlib
import io
import json
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from submissions import index
from submissions.models import AuditEntry, Listing, Submission, Version
from submissions.tests.helpers import FakeNet, plugin_zip, public_dir
from submissions.tests.test_service import ReviewBase

FIXTURES = Path(__file__).parent / "fixtures"
REGISTRY = FIXTURES / "registry-124bb7f"
LIVE = FIXTURES / "live-index-2026-12-15.json"
COMMIT = "124bb7fa1f24c158e5fb41c51e5007c824413d55"


def run(*args):
    out = io.StringIO()
    call_command(*args, stdout=out)
    return out.getvalue()


def folder(test, files):
    """A temporary DIR with ``plugins/<name>`` for each of ``files``."""
    root = Path(tempfile.mkdtemp(prefix="registry-import-"))
    test.addCleanup(shutil.rmtree, root, ignore_errors=True)
    (root / "plugins").mkdir()
    for name, text in files.items():
        (root / "plugins" / name).write_text(text)
    return root


MOSS = """owner = "author"
source = "https://code.example/moss"
path = "plugins/moss"
manifest = "https://code.example/moss/raw/branch/manifests/moss.json"
category = "maps"
tags = ["moss"]

[[versions]]
version = "1.0.0"
download = "https://code.example/moss/releases/download/1.0.0/moss-1.0.0.zip"
sha256 = "{sha256}"
size = {size}
tier = "content"
reviewed = {{ by = "sven", at = 2026-12-01T10:00:00Z }}
"""


def moss(data=None, **values):
    data = plugin_zip({"notes.md": "# Moss\n"}) if data is None else data
    return MOSS.format(sha256=values.get("sha256", hashlib.sha256(data).hexdigest()), size=len(data))


class ImportTests(TestCase):
    def setUp(self):
        self.public = public_dir(self)
        self.net = FakeNet()
        self.net.patch(self)

    def test_the_registry_matches_the_live_index(self):
        """The plan's acceptance: the 7 listings of 124bb7f give the 8 versions of the live
        index, in id, version, sha256, size and tier, each at its author's URL instead of the
        mirror."""
        output = run("import_listings", str(REGISTRY), "--commit", COMMIT, "--no-fetch")
        self.assertIn("imported 7 listings and 8 versions, 0 versions were there already", output)
        live = json.loads(LIVE.read_text())
        new = index.check(index.build())
        self.assertEqual(index.problems(new), [])
        result = index.compare(live, new)
        self.assertEqual(result.serious, [])
        old_versions = {(p["id"], v["version"]): v for p in live["plugins"] for v in p["versions"]}
        new_versions = {(p["id"], v["version"]): v for p in new["plugins"] for v in p["versions"]}
        self.assertEqual(len(new_versions), 8)
        self.assertEqual(old_versions.keys(), new_versions.keys())
        for key, old in old_versions.items():
            new_entry = new_versions[key]
            for name in ("sha256", "size", "tier", "published"):
                self.assertEqual(new_entry[name], old[name], (key, name))
            self.assertEqual(new_entry.get("api"), old.get("api"), key)
            self.assertEqual(old["download"], f"{index.MIRROR}{key[0]}/{key[1]}.zip")
            self.assertTrue(new_entry["download"].startswith("https://lorebase.eu/taflor/plugins/releases/download/"))
            self.assertTrue(new_entry["download"].endswith(f"/{key[0]}-{key[1]}.zip"))
        # Owner, source, category and tags come from the files, as the live index has them.
        for plugin in live["plugins"]:
            listing = Listing.objects.get(plugin_id=plugin["id"])
            for name in ("owner", "source", "category", "tags"):
                self.assertEqual(getattr(listing, name), plugin[name], (plugin["id"], name))
        audit = AuditEntry.objects.filter(action="import")
        self.assertEqual(audit.count(), 7 + 8)
        self.assertEqual({entry.reason for entry in audit}, {f"imported from taflor/registry {COMMIT}"})
        self.assertEqual({entry.by for entry in audit}, {"import"})
        self.assertEqual(Version.objects.get(listing__plugin_id="clocks").accepted_by, "sven")

    def test_a_second_run_changes_nothing(self):
        run("import_listings", str(REGISTRY), "--no-fetch")
        before = (Listing.objects.count(), Version.objects.count(), AuditEntry.objects.count())
        output = run("import_listings", str(REGISTRY), "--no-fetch")
        self.assertIn("imported 0 listings and 0 versions, 8 versions were there already", output)
        self.assertEqual((Listing.objects.count(), Version.objects.count(), AuditEntry.objects.count()), before)

    def test_another_sha256_stops_the_whole_import(self):
        data = plugin_zip({"notes.md": "# Moss\n"})
        run("import_listings", str(folder(self, {"moss.toml": moss(data)})), "--no-fetch")
        changed = folder(
            self, {"moss.toml": moss(data, sha256="b" * 64), "fern.toml": moss(data).replace("moss", "fern")}
        )
        with self.assertRaisesMessage(CommandError, "moss 1.0.0 is in the database with another sha256"):
            run("import_listings", str(changed), "--no-fetch")
        self.assertFalse(Listing.objects.filter(plugin_id="fern").exists())

    def test_no_extensions(self):
        root = folder(self, {"moss.toml": moss()})
        (root / "extensions").mkdir()
        (root / "extensions" / "clocks.toml").write_text('owner = "taflor"\n')
        with self.assertRaisesMessage(CommandError, "the registry lists no server extensions"):
            run("import_listings", str(root), "--no-fetch")
        self.assertFalse(Listing.objects.exists())

    def test_files_that_cant_be_imported(self):
        cases = {
            # Before [[versions]], so it is the listing's status.
            "a listing status": 'status = "deprecated"\nreason = "Old."\n' + moss(),
            "no review": moss().replace('reviewed = { by = "sven", at = 2026-12-01T10:00:00Z }\n', ""),
            "an http download": moss().replace("https://code.example/moss/releases", "http://x"),
            "a blocked version without its type": moss().replace(
                'tier = "content"', 'tier = "content"\nstatus = "blocked"\nreason = "Bad."'
            ),
        }
        for case, text in cases.items():
            with self.subTest(case), self.assertRaises(CommandError):
                run("import_listings", str(folder(self, {"moss.toml": text})), "--no-fetch")
        with self.assertRaisesMessage(CommandError, "no plugin id"):
            run("import_listings", str(folder(self, {"Moss_X.toml": moss()})), "--no-fetch")
        with self.assertRaisesMessage(CommandError, "is no folder"):
            run("import_listings", "/nonexistent", "--no-fetch")
        self.assertFalse(Listing.objects.exists())

    def test_a_blocked_and_a_yanked_version(self):
        text = moss().replace(
            'tier = "content"', 'tier = "content"\nstatus = "blocked"\nreason = "Bad."\nreasonType = "malware"'
        )
        run("import_listings", str(folder(self, {"moss.toml": text})), "--no-fetch")
        version = Version.objects.get()
        self.assertEqual((version.status, version.reason, version.reason_type), ("blocked", "Bad.", "malware"))
        self.assertNotIn("download", index.build()["plugins"][0]["versions"][0])

    def test_the_texts_come_from_the_newest_archive(self):
        data = plugin_zip(
            {"notes.md": "# Moss\n"}, title={"en": "Moss", "de": "Moos"}, description={"en": "Green cloth."}
        )
        root = folder(self, {"moss.toml": moss(data)})
        url = "https://code.example/moss/releases/download/1.0.0/moss-1.0.0.zip"
        self.net.urls[url] = data
        run("import_listings", str(root))
        listing = Listing.objects.get()
        self.assertEqual(listing.title, {"en": "Moss", "de": "Moos"})
        self.assertEqual((listing.kind, listing.license, listing.category), ("content", "CC0-1.0", "maps"))
        self.assertEqual(listing.description, {"en": "Green cloth."})

    def test_texts_only_with_the_listed_sha256(self):
        data = plugin_zip({"notes.md": "# Moss\n"})
        root = folder(self, {"moss.toml": moss(data)})
        self.net.urls["https://code.example/moss/releases/download/1.0.0/moss-1.0.0.zip"] = plugin_zip({"x.md": "x"})
        output = run("import_listings", str(root))
        self.assertIn("no texts, the download's sha256 is", output)
        self.assertEqual(Listing.objects.get().title, {})
        self.assertEqual(Version.objects.count(), 1)

    def test_a_failed_download_is_a_note(self):
        output = run("import_listings", str(folder(self, {"moss.toml": moss()})))
        self.assertIn("no texts, the download failed", output)
        self.assertEqual(Version.objects.count(), 1)


class ImportWithSubmissionsTests(ReviewBase):
    """The database on jaar holds the submissions of the old service: accepted ones become the
    record of the imported version, open ones for a listed version are reported."""

    def test_an_accepted_submission_is_the_versions_record(self):
        accepted = Submission.objects.create(
            url="https://lorebase.eu/x.zip", state=Submission.State.ACCEPTED, plugin_id="clocks", version="1.0.0"
        )
        waiting = Submission.objects.create(
            url="https://lorebase.eu/y.zip", state=Submission.State.REVIEW, plugin_id="lantern", version="0.1.0"
        )
        output = run("import_listings", str(REGISTRY), "--no-fetch")
        version = Version.objects.get(listing__plugin_id="clocks")
        self.assertEqual(version.submission, accepted)
        self.assertEqual(
            AuditEntry.objects.get(action="import", version="1.0.0", plugin_id="clocks").submission, accepted
        )
        self.assertEqual(Version.objects.filter(listing__plugin_id="clocks").count(), 1)
        self.assertIn(f"waiting: submission {waiting.pk} (lantern 0.1.0) is listed now", output)
        # Accept refuses it, so nothing is listed twice.
        waiting.result = {
            "version": "0.1.0",
            "download": "https://lorebase.eu/y.zip",
            "sha256": "c" * 64,
            "size": 1,
            "tier": "module",
            "errors": [],
        }
        waiting.save()
        response = self.accept(waiting, {})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Version.objects.filter(listing__plugin_id="lantern").count(), 1)
        waiting.refresh_from_db()
        self.assertEqual(waiting.state, Submission.State.REVIEW)

    def test_a_draft_takes_its_first_version_by_accept(self):
        root = folder(
            self, {"fern.toml": 'owner = "taflor"\nsource = "https://code.example/fern"\ncategory = "maps"\n'}
        )
        run("import_listings", str(root), "--no-fetch")
        self.assertEqual(Listing.objects.get().versions.count(), 0)
        call_command("write_index", stdout=io.StringIO())
        self.assertEqual(self.index()["plugins"], [])
        submission = self.checked(
            url="https://code.example/fern/releases/download/1.0.0/fern-1.0.0.zip", data=plugin_zip(id="fern")
        )
        self.assertTrue(submission.result["listed"])
        # A listed plugin: no owner or source needed.
        self.accept(submission, {})
        listing = Listing.objects.get()
        self.assertEqual((listing.owner, listing.category, listing.title), ("taflor", "maps", {"en": "Moss"}))
        self.assertEqual([v["version"] for v in self.index()["plugins"][0]["versions"]], ["1.0.0"])


class CheckTests(TestCase):
    def setUp(self):
        public_dir(self)
        run("import_listings", str(REGISTRY), "--no-fetch")

    def test_check_against_the_old_index_file(self):
        output = run("write_index", "--check", str(LIVE))
        self.assertIn("7 listings and 8 versions compared", output)
        self.assertIn("no difference in id, version, download, sha256, size or tier", output)
        self.assertIn(
            "left out on purpose: signatures (1), expires, extensions (1), the listings' tier (7), "
            "the versions' manifest (8), the versions' protocol (2)",
            output,
        )
        self.assertIn(
            'sea-patterns 1.0.0 download: old "https://taflor.org/registry/files/sea-patterns/1.0.0.zip"', output
        )
        # It writes nothing.
        self.assertFalse(index.path().exists())

    def test_a_difference_that_must_not_be(self):
        live = json.loads(LIVE.read_text())
        live["plugins"][0]["versions"][0]["sha256"] = "d" * 64
        live["plugins"].append({"id": "gone", "versions": []})
        path = Path(tempfile.mkdtemp(prefix="old-index-")) / "index.json"
        self.addCleanup(shutil.rmtree, path.parent)
        path.write_text(json.dumps(live))
        with self.assertRaisesMessage(CommandError, "2 differences that must not be"):
            run("write_index", "--check", str(path))

    def test_check_against_a_url(self):
        with mock.patch("registry_tools.fetch.download", return_value=LIVE.read_bytes()) as download:
            output = run("write_index", "--check", "https://taflor.org/registry/index.json")
        download.assert_called_once_with("https://taflor.org/registry/index.json")
        self.assertIn("no difference", output)

    def test_no_old_index(self):
        with self.assertRaisesMessage(CommandError, "no old index from /nonexistent.json"):
            run("write_index", "--check", "/nonexistent.json")


class RecheckAuditTests(ReviewBase):
    def test_check_again_is_audited(self):
        submission = self.checked()
        self.client.force_login(self.maintainer)
        self.client.post(f"/registry/review/{submission.pk}/recheck/")
        entry = AuditEntry.objects.get()
        self.assertEqual(
            (entry.action, entry.by, entry.plugin_id, entry.submission), ("recheck", "sven", "moss", submission)
        )
