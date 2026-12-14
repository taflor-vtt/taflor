"""The form, the confirmation, the checks and the queue, Accept and Reject, yank, block and
lift, the index the decisions write, and the maintainers' login."""

import hashlib
import io
import json
import os
import stat
from datetime import UTC, datetime, timedelta
from importlib import import_module
from unittest import mock

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation
from taflor_server.installs import sources

from submissions import decisions, index, limits
from submissions.models import AuditEntry, Listing, LoginFailure, Submission, Version
from submissions.tests.helpers import FakeNet, content_zip, module_zip, plugin_zip, public_dir

ZIP_URL = "https://code.example/moss/releases/download/1.0.0/moss-1.0.0.zip"
ZIP_URL_2 = "https://code.example/moss/releases/download/1.1.0/moss-1.1.0.zip"
MANIFEST_URL = "https://code.example/moss/raw/branch/manifests/moss.json"
FORM = {"url": ZIP_URL, "kind": "plugin", "email": "author@example.org", "note": "My first plugin."}
NEW_LISTING = {"owner": "author", "source": "https://code.example/moss"}


@override_settings(MAINTAINER_EMAILS=["review@example.org"], SUBMISSIONS_PER_HOUR=5, MAILS_PER_ADDRESS=3)
class FormTests(TestCase):
    def setUp(self):
        # A request in German leaves German active in this thread for the tests after it.
        self.addCleanup(translation.deactivate)

    def test_the_form_in_both_languages(self):
        response = self.client.get(reverse("submit"))
        self.assertContains(response, "Submit a plugin")
        response = self.client.get(reverse("submit"), headers={"accept-language": "de"})
        self.assertContains(response, "Plugin einreichen")

    def test_a_submission_waits_for_its_confirmation(self):
        response = self.client.post(reverse("submit"), FORM)
        self.assertRedirects(response, reverse("submit-sent"))
        submission = Submission.objects.get()
        self.assertEqual(submission.state, Submission.State.UNCONFIRMED)
        self.assertEqual(submission.sender, limits.sender_of("author@example.org"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["author@example.org"])
        self.assertIn(f"/registry/submit/confirm/{submission.token}/", mail.outbox[0].body)

    def test_the_mail_is_in_the_form_language(self):
        self.client.post(reverse("submit"), FORM, headers={"accept-language": "de"})
        self.assertEqual(Submission.objects.get().language, "de")
        self.assertIn("Bestätige", mail.outbox[0].subject)

    def test_the_honeypot_stores_and_sends_nothing(self):
        response = self.client.post(reverse("submit"), {**FORM, "website": "https://spam.example"})
        self.assertRedirects(response, reverse("submit-sent"))
        self.assertFalse(Submission.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_only_https(self):
        response = self.client.post(reverse("submit"), {**FORM, "url": "http://code.example/moss.zip"})
        self.assertContains(response, "https://")
        self.assertFalse(Submission.objects.exists())

    def test_only_a_zip(self):
        for url in (MANIFEST_URL, "https://code.example/a-1.0-py3-none-any.whl"):
            response = self.client.post(reverse("submit"), {**FORM, "url": url})
            self.assertContains(response, ".zip")
        self.assertFalse(Submission.objects.exists())

    def test_a_cap_on_all_submissions_an_hour(self):
        # Every client comes from one ingress address, so the cap counts everyone together.
        for number in range(5):
            self.client.post(reverse("submit"), {**FORM, "email": f"a{number}@example.org"})
        response = self.client.post(reverse("submit"), {**FORM, "email": "late@example.org"})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(Submission.objects.count(), 5)
        Submission.objects.update(created=datetime.now(UTC) - timedelta(minutes=61))
        response = self.client.post(reverse("submit"), {**FORM, "email": "late@example.org"})
        self.assertEqual(response.status_code, 302)
        # The update polling's submissions from before the database don't count.
        Submission.objects.all().delete()
        for _number in range(5):
            Submission.objects.create(url=ZIP_URL, origin=Submission.Origin.POLL)
        response = self.client.post(reverse("submit"), FORM)
        self.assertEqual(response.status_code, 302)

    def test_a_few_mails_per_mailbox_a_day(self):
        # Case and a +tag name the same mailbox.
        for email in ("author@example.org", "Author@Example.org", "author+moss@example.org", "author+x@example.org"):
            self.client.post(reverse("submit"), {**FORM, "email": email})
        self.assertEqual(Submission.objects.count(), 3)
        self.assertEqual(len(mail.outbox), 3)
        # Another mailbox isn't limited.
        self.client.post(reverse("submit"), {**FORM, "email": "other@example.org"})
        self.assertEqual(len(mail.outbox), 4)

    def test_the_mailbox_is_kept_as_a_hash(self):
        self.assertEqual(limits.normal_email(" Author+Moss@Example.ORG "), "author@example.org")
        self.assertEqual(len(limits.sender_of("author@example.org")), 64)
        self.assertNotEqual(limits.sender_of("author@example.org"), limits.sender_of("other@example.org"))


class ConfirmationTests(TestCase):
    def setUp(self):
        self.submission = Submission.objects.create(url=ZIP_URL, kind="plugin", email="author@example.org")
        self.url = reverse("submit-confirm", args=[self.submission.token])

    def test_opening_the_link_confirms_nothing(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Confirm and send for review")
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.state, Submission.State.UNCONFIRMED)

    def test_the_button_puts_it_into_the_queue(self):
        response = self.client.post(self.url)
        self.assertRedirects(response, reverse("submit-status", args=[self.submission.token]))
        self.submission.refresh_from_db()
        self.assertEqual(self.submission.state, Submission.State.QUEUED)
        self.assertIsNotNone(self.submission.confirmed_at)
        response = self.client.get(reverse("submit-status", args=[self.submission.token]))
        self.assertContains(response, "Waiting for the checks")

    def test_an_old_link_expired(self):
        Submission.objects.filter(pk=self.submission.pk).update(created=datetime.now(UTC) - timedelta(hours=49))
        self.assertEqual(self.client.post(self.url).status_code, 410)

    def test_unconfirmed_ones_are_forgotten(self):
        Submission.objects.filter(pk=self.submission.pk).update(created=datetime.now(UTC) - timedelta(hours=49))
        call_command("check_submissions", stdout=io.StringIO())
        self.assertFalse(Submission.objects.exists())

    def test_a_wrong_token(self):
        self.assertEqual(self.client.get(reverse("submit-status", args=["nope"])).status_code, 404)


class ReviewBase(TestCase):
    def setUp(self):
        self.public = public_dir(self)
        self.net = FakeNet()
        self.net.patch(self)
        self.maintainer = get_user_model().objects.create_user(
            "sven", "sven@example.org", "a long pass phrase", is_staff=True
        )

    def queued(self, url=ZIP_URL, **fields):
        fields.setdefault("state", Submission.State.QUEUED)
        return Submission.objects.create(url=url, email="author@example.org", **fields)

    def check(self):
        call_command("check_submissions", stdout=io.StringIO())

    def checked(self, url=ZIP_URL, data=None):
        """A submission of ``url`` (``data`` or a content zip) after the checks."""
        self.net.urls[url] = data if data is not None else content_zip()
        submission = self.queued(url=url)
        self.check()
        submission.refresh_from_db()
        return submission

    def accept(self, submission, fields=NEW_LISTING):
        self.client.force_login(self.maintainer)
        return self.client.post(reverse("review-accept", args=[submission.pk]), fields)

    def listed(self):
        """moss 1.0.0, accepted through the form."""
        submission = self.checked()
        self.accept(submission)
        return Version.objects.get(listing__plugin_id="moss", version="1.0.0")

    def index(self):
        return json.loads((self.public / "index.json").read_text())

    def set_status(self, version, **fields):
        self.client.force_login(self.maintainer)
        return self.client.post(
            reverse("review-version-status", args=[version.listing.plugin_id, version.version]), fields, follow=True
        )


@override_settings(MAINTAINER_EMAILS=["review@example.org"])
class QueueTests(ReviewBase):
    def test_a_valid_plugin_waits_for_review(self):
        submission = self.checked()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertEqual(submission.errors, [])
        self.assertEqual((submission.plugin_id, submission.version), ("moss", "1.0.0"))
        self.assertEqual(submission.kind, Submission.Kind.PLUGIN)
        self.assertEqual(submission.result["tier"], "content")
        self.assertEqual(submission.result["license"], "CC0-1.0")
        self.assertEqual(submission.result["sha256"], hashlib.sha256(content_zip()).hexdigest())
        self.assertEqual(
            submission.result["listing"], {"kind": "content", "title": {"en": "Moss"}, "license": "CC0-1.0"}
        )
        self.assertFalse(submission.result["listed"])
        self.assertEqual([f["path"] for f in submission.result["files"]], ["notes.md", "table-plugin.json"])
        self.assertEqual(mail.outbox[-1].to, ["review@example.org"])

    def test_a_system_is_a_system(self):
        submission = self.checked(data=plugin_zip(kind="system", id="saga"))
        self.assertEqual(submission.kind, Submission.Kind.SYSTEM)

    def test_the_validator_refuses(self):
        submission = self.checked(data=plugin_zip({"evil.py": "import os\n"}))
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertTrue(any("Python" in error for error in submission.errors))
        self.assertFalse(submission.acceptable)

    def test_a_download_that_fails(self):
        submission = self.queued()
        self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertIn("404", submission.errors[0])

    def test_the_queue_is_for_maintainers(self):
        for name in ("review-queue", "review-listings"):
            response = self.client.get(reverse(name))
            self.assertRedirects(response, reverse("review-login") + "?next=" + reverse(name))
        get_user_model().objects.create_user("someone", password="a long pass phrase")
        self.client.login(username="someone", password="a long pass phrase")
        self.assertEqual(self.client.get(reverse("review-queue")).status_code, 302)

    def test_the_queue_and_the_detail(self):
        submission = self.checked(data=module_zip("1.0.0"))
        self.client.force_login(self.maintainer)
        response = self.client.get(reverse("review-queue"))
        self.assertContains(response, "moss 1.0.0")
        self.assertContains(response, "T3")
        response = self.client.get(reverse("review-detail", args=[submission.pk]))
        self.assertContains(response, "main.js")
        self.assertContains(response, "module")
        self.assertContains(response, "new listing")


class AcceptRejectTests(ReviewBase):
    def test_accept_a_new_listing(self):
        submission = self.checked()
        response = self.accept(submission)
        self.assertRedirects(response, reverse("review-queue"), fetch_redirect_response=False)
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.ACCEPTED)
        self.assertEqual(submission.decided_by, "sven")
        listing = Listing.objects.get(plugin_id="moss")
        self.assertEqual(
            (listing.owner, listing.source, listing.kind), ("author", "https://code.example/moss", "content")
        )
        self.assertEqual(listing.title, {"en": "Moss"})
        version = listing.versions.get()
        self.assertEqual(version.download, ZIP_URL)
        self.assertEqual(version.sha256, hashlib.sha256(content_zip()).hexdigest())
        self.assertEqual((version.size, version.api, version.tier), (len(content_zip()), "^1.0", "content"))
        self.assertEqual((version.status, version.accepted_by, version.submission), ("stable", "sven", submission))
        audit = AuditEntry.objects.get()
        self.assertEqual((audit.by, audit.action, audit.plugin_id, audit.version), ("sven", "accept", "moss", "1.0.0"))
        self.assertIn("accepted", mail.outbox[-1].subject)
        self.assertIn("listed in the registry's index", mail.outbox[-1].body)
        response = self.client.get(reverse("submit-status", args=[submission.token]))
        self.assertContains(response, "It is listed in the registry's index.")

    def test_a_new_listing_needs_owner_and_source(self):
        submission = self.checked()
        self.client.force_login(self.maintainer)
        response = self.client.post(reverse("review-accept", args=[submission.pk]), {}, follow=True)
        self.assertContains(response, "owner")
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertFalse(Listing.objects.exists())
        self.assertFalse((self.public / "index.json").exists())

    def test_accept_a_new_version_with_its_diff(self):
        self.listed()
        submission = self.checked(url=ZIP_URL_2, data=module_zip("1.1.0"))
        self.assertTrue(submission.result["listed"])
        self.assertEqual(submission.result["owner"], "author")
        self.assertEqual(submission.diff["previous"], "1.0.0")
        self.assertEqual(submission.diff["added"], ["main.js"])
        self.assertEqual(submission.diff["changed"], ["notes.md", "table-plugin.json"])
        self.client.force_login(self.maintainer)
        response = self.client.get(reverse("review-detail", args=[submission.pk]))
        self.assertContains(response, "Changes since 1.0.0")
        self.assertContains(response, "was content")
        # A listed plugin needs no owner or source.
        self.accept(submission, {})
        listing = Listing.objects.get(plugin_id="moss")
        self.assertEqual(listing.kind, "client")
        self.assertEqual(listing.owner, "author")
        self.assertEqual([v["version"] for v in self.index()["plugins"][0]["versions"]], ["1.1.0", "1.0.0"])
        self.assertEqual(self.index()["plugins"][0]["versions"][0]["tier"], "module")

    def test_an_older_version_leaves_the_listing_fields(self):
        self.listed()
        Listing.objects.filter(plugin_id="moss").update(title={"en": "Moss, newest"})
        url = "https://code.example/moss/releases/download/0.9.0/moss-0.9.0.zip"
        submission = self.checked(url=url, data=plugin_zip({"notes.md": "old"}, version="0.9.0", title={"en": "Old"}))
        self.accept(submission, {})
        self.assertEqual(Listing.objects.get().title, {"en": "Moss, newest"})
        self.assertEqual([v["version"] for v in self.index()["plugins"][0]["versions"]], ["1.0.0", "0.9.0"])

    def test_the_diff_without_the_previous_bytes(self):
        self.listed()
        # The author replaced the file at 1.0.0's URL.
        self.net.urls[ZIP_URL] = content_zip(note="changed")
        submission = self.checked(url=ZIP_URL_2, data=module_zip("1.1.0"))
        self.assertTrue(submission.diff["missing"])
        self.assertEqual(submission.errors, [])
        self.client.force_login(self.maintainer)
        response = self.client.get(reverse("review-detail", args=[submission.pk]))
        self.assertContains(response, "could not be fetched with its sha256")

    def test_a_listed_version_again(self):
        self.listed()
        submission = self.checked()
        self.assertTrue(any("listed already" in error for error in submission.errors))
        self.assertFalse(submission.acceptable)

    def test_reject_mails_the_reason(self):
        submission = self.checked()
        self.client.force_login(self.maintainer)
        response = self.client.post(reverse("review-reject", args=[submission.pk]), {"reason": "No licence text."})
        self.assertRedirects(response, reverse("review-queue"))
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REJECTED)
        self.assertIn("rejected", mail.outbox[-1].subject)
        self.assertIn("No licence text.", mail.outbox[-1].body)
        response = self.client.get(reverse("submit-status", args=[submission.token]))
        self.assertContains(response, "No licence text.")
        audit = AuditEntry.objects.get()
        self.assertEqual((audit.action, audit.reason, audit.submission), ("reject", "No licence text.", submission))

    def test_a_decided_submission_stays_decided(self):
        submission = self.checked()
        self.accept(submission)
        with self.assertRaises(decisions.DecisionError):
            decisions.accept(submission, by="sven")
        with self.assertRaises(decisions.DecisionError):
            decisions.reject(submission, by="sven", reason="Late.")
        self.assertEqual(Version.objects.count(), 1)

    def test_check_again(self):
        submission = self.checked()
        # Checked by the registry before the database: no listing fields.
        Submission.objects.filter(pk=submission.pk).update(result={**submission.result, "listing": None})
        self.client.force_login(self.maintainer)
        response = self.client.get(reverse("review-detail", args=[submission.pk]))
        self.assertContains(response, "Check it again before you accept it.")
        response = self.client.post(reverse("review-accept", args=[submission.pk]), NEW_LISTING, follow=True)
        self.assertContains(response, "Check it again first.")
        self.client.post(reverse("review-recheck", args=[submission.pk]))
        submission.refresh_from_db()
        self.assertEqual((submission.state, submission.attempts), (Submission.State.QUEUED, 0))
        self.check()
        submission.refresh_from_db()
        self.assertIsNotNone(submission.result["listing"])

    def test_an_old_check_joins_an_imported_listing(self):
        """A submission checked by the registry before the database (no listing fields)
        becomes a version of the listing import_listings brought, which keeps its texts."""
        listing = Listing.objects.create(
            plugin_id="moss", owner="taflor", source="https://code.example/moss", title={"en": "Moss, imported"}
        )
        submission = self.checked(data=module_zip("1.0.0"))
        old = {key: value for key, value in submission.result.items() if key != "listing"}
        Submission.objects.filter(pk=submission.pk).update(result=old)
        self.client.force_login(self.maintainer)
        response = self.client.get(reverse("review-detail", args=[submission.pk]))
        self.assertNotContains(response, "Check it again")
        self.accept(submission, {})
        listing.refresh_from_db()
        self.assertEqual((listing.title, listing.owner), ({"en": "Moss, imported"}, "taflor"))
        self.assertEqual(self.index()["plugins"][0]["versions"][0]["tier"], "module")
        # Without the fields a version needs, it is checked again first.
        broken = self.checked(url=ZIP_URL_2, data=module_zip("1.1.0"))
        Submission.objects.filter(pk=broken.pk).update(result={**broken.result, "tier": ""})
        with self.assertRaises(decisions.DecisionError):
            decisions.accept(broken, by="sven")

    def test_the_index_write_fails_after_the_decision(self):
        submission = self.checked()
        with mock.patch.object(index, "write", side_effect=OSError("disk full")):
            self.accept(submission)
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.ACCEPTED)
        self.assertFalse((self.public / "index.json").exists())
        call_command("write_index", stdout=io.StringIO())
        self.assertEqual(self.index()["plugins"][0]["id"], "moss")


class IndexTests(ReviewBase):
    def test_submit_to_index(self):
        """The plan's acceptance: through the form, the confirmation, the checks and Accept
        into an index that validates and that Taflor's own parser reads."""
        self.net.urls[ZIP_URL] = content_zip()
        self.client.post(reverse("submit"), FORM)
        submission = Submission.objects.get()
        self.client.post(reverse("submit-confirm", args=[submission.token]))
        self.check()
        submission.refresh_from_db()
        self.accept(submission)
        path = self.public / "index.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
        written = self.index()
        self.assertEqual(index.problems(written), [])
        self.assertEqual(set(written), {"catalogueVersion", "generated", "plugins"})
        plugin = written["plugins"][0]
        self.assertEqual(
            plugin,
            {
                "id": "moss",
                "kind": "content",
                "title": {"en": "Moss"},
                "license": "CC0-1.0",
                "source": "https://code.example/moss",
                "owner": "author",
                "versions": [
                    {
                        "version": "1.0.0",
                        "download": ZIP_URL,
                        "sha256": hashlib.sha256(content_zip()).hexdigest(),
                        "size": len(content_zip()),
                        "api": "^1.0",
                        "tier": "content",
                        "status": "stable",
                        "published": plugin["versions"][0]["published"],
                    }
                ],
            },
        )
        parsed = sources.parse_catalogue(written)
        self.assertEqual([entry["version"] for entry in parsed["moss"]], ["1.0.0"])
        self.assertEqual(parsed["moss"][0]["download"], ZIP_URL)
        # Nothing but the temporary files' lock next to it.
        self.assertEqual(sorted(p.name for p in self.public.iterdir()), [".index.lock", "index.json"])

    def test_yank_block_and_lift_show_in_the_next_index(self):
        version = self.listed()
        response = self.set_status(version, status="yanked", reason="A broken tile. Use 1.1.0.")
        self.assertContains(response, "The index shows it now.")
        entry = self.index()["plugins"][0]["versions"][0]
        self.assertEqual(
            (entry["status"], entry["reason"], entry["download"]), ("yanked", "A broken tile. Use 1.1.0.", ZIP_URL)
        )
        self.assertEqual(sources.parse_catalogue(self.index())["moss"][0]["status"], "yanked")

        self.set_status(version, status="blocked", reason="Steals tokens.", reason_type="malware")
        entry = self.index()["plugins"][0]["versions"][0]
        self.assertEqual(
            entry,
            {
                "version": "1.0.0",
                "sha256": version.sha256,
                "size": version.size,
                "api": "^1.0",
                "tier": "content",
                "status": "blocked",
                "reason": "Steals tokens.",
                "reasonType": "malware",
                "published": entry["published"],
            },
        )
        self.assertEqual(index.problems(self.index()), [])
        self.assertEqual(sources.catalogue_versions(self.index())["moss"][0]["status"], "blocked")
        self.assertNotIn("moss", sources.parse_catalogue(self.index()))

        self.set_status(version, status="stable")
        entry = self.index()["plugins"][0]["versions"][0]
        self.assertEqual((entry["status"], entry["download"]), ("stable", ZIP_URL))
        self.assertNotIn("reason", entry)
        version.refresh_from_db()
        self.assertEqual((version.reason, version.reason_type), ("", ""))
        actions = list(AuditEntry.objects.order_by("pk").values_list("action", "reason"))
        self.assertEqual(
            actions,
            [("accept", ""), ("yank", "A broken tile. Use 1.1.0."), ("block", "malware: Steals tokens."), ("lift", "")],
        )
        response = self.client.get(reverse("review-listing", args=["moss"]))
        self.assertContains(response, "malware: Steals tokens.")
        self.assertContains(response, "Made stable again")

    def test_a_yank_or_block_needs_its_reason(self):
        version = self.listed()
        response = self.set_status(version, status="yanked")
        self.assertContains(response, "needs a reason")
        response = self.set_status(version, status="blocked", reason="Bad.")
        self.assertContains(response, "needs its reason type")
        response = self.set_status(version, status="stable")
        self.assertContains(response, "stable already")
        version.refresh_from_db()
        self.assertEqual(version.status, "stable")
        self.assertEqual(AuditEntry.objects.count(), 1)

    def test_status_changes_are_for_maintainers(self):
        version = self.listed()
        self.client.logout()
        url = reverse("review-version-status", args=["moss", "1.0.0"])
        response = self.client.post(url, {"status": "yanked", "reason": "x"})
        self.assertEqual(response.status_code, 302)
        version.refresh_from_db()
        self.assertEqual(version.status, "stable")

    def test_write_index_without_listings_keeps_the_file(self):
        out = io.StringIO()
        call_command("write_index", stdout=out)
        self.assertIn("no listing yet", out.getvalue())
        self.assertFalse((self.public / "index.json").exists())
        (self.public / "index.json").write_text("the old index\n")
        call_command("write_index", stdout=io.StringIO())
        self.assertEqual((self.public / "index.json").read_text(), "the old index\n")

    def test_write_index_writes_the_database(self):
        self.listed()
        (self.public / "index.json").unlink()
        out = io.StringIO()
        call_command("write_index", stdout=out)
        self.assertIn("wrote", out.getvalue())
        self.assertEqual(self.index()["plugins"][0]["versions"][0]["download"], ZIP_URL)

    def test_an_invalid_index_is_not_written(self):
        version = self.listed()
        before = (self.public / "index.json").read_text()
        Version.objects.filter(pk=version.pk).update(sha256="not a hash")
        with self.assertRaises(CommandError):
            call_command("write_index", stdout=io.StringIO())
        self.assertEqual((self.public / "index.json").read_text(), before)
        self.assertEqual(sorted(p.name for p in self.public.iterdir()), [".index.lock", "index.json"])
        # A decision that would publish it is undone.
        response = self.set_status(version, status="yanked", reason="Broken.")
        self.assertContains(response, "The index would be invalid")
        version.refresh_from_db()
        self.assertEqual(version.status, "stable")
        self.assertEqual(AuditEntry.objects.count(), 1)

    def test_a_listing_without_versions_stays_out(self):
        Listing.objects.create(plugin_id="empty", owner="a", source="https://code.example/empty")
        self.listed()
        self.assertEqual([p["id"] for p in self.index()["plugins"]], ["moss"])

    def test_versions_newest_first_as_semver_orders_them(self):
        listing = Listing.objects.create(plugin_id="moss", owner="a", source="https://code.example/moss")
        for number in ("1.0.0-rc.2", "1.0.0", "1.0.0-rc.10", "0.10.0", "0.9.0"):
            Version.objects.create(
                listing=listing,
                version=number,
                download=f"https://code.example/moss-{number}.zip",
                sha256="a" * 64,
                size=1,
                tier="content",
                published=datetime.now(UTC),
                accepted_by="sven",
            )
        built = index.check(index.build())
        self.assertEqual(
            [v["version"] for v in built["plugins"][0]["versions"]],
            ["1.0.0", "1.0.0-rc.10", "1.0.0-rc.2", "0.10.0", "0.9.0"],
        )


class MigrationTests(TestCase):
    def test_a_pending_acceptance_counts_as_accepted(self):
        migration = import_module("submissions.migrations.0005_registry_database")
        pending = Submission.objects.create(url=ZIP_URL, state="pending")
        rejected = Submission.objects.create(url=ZIP_URL, state=Submission.State.REJECTED)
        migration.pending_is_accepted(django_apps, None)
        pending.refresh_from_db()
        rejected.refresh_from_db()
        self.assertEqual((pending.state, rejected.state), ("accepted", "rejected"))


class ReworkTests(ReviewBase):
    """review-RG-4: the check attempts, passwords, the login throttle and the end of the
    submitter's data."""

    def test_a_check_that_keeps_crashing_ends_in_the_queue(self):
        self.net.urls[ZIP_URL] = content_zip()
        submission = self.queued(attempts=3)
        self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertEqual(submission.attempts, 4)
        self.assertIn("3 times", submission.errors[0])
        self.assertNotIn(ZIP_URL, self.net.calls)

    def test_a_weak_maintainer_password_is_refused(self):
        for password in ("short", "password1234", "123456789012"):
            with (
                self.subTest(password),
                mock.patch.dict(os.environ, {"REGISTRY_MAINTAINER_PASSWORD": password}),
                self.assertRaises(CommandError),
            ):
                call_command("add_maintainer", "someone", stdout=io.StringIO())
        with mock.patch.dict(os.environ, {"REGISTRY_MAINTAINER_PASSWORD": "moss on the north side"}):
            call_command(
                "add_maintainer",
                "someone",
                "--name",
                "Some One",
                "--email",
                "s@example.org",
                stdout=io.StringIO(),
            )
        self.assertTrue(get_user_model().objects.get(username="someone").is_staff)

    def login(self, name, password, client=None):
        return (client or self.client).post(reverse("review-login"), {"username": name, "password": password})

    @override_settings(LOGIN_FAILURES=2)
    def test_the_login_is_throttled_per_name(self):
        for _attempt in range(2):
            self.assertEqual(self.login("sven", "wrong").status_code, 200)
        self.assertEqual(self.login("sven", "a long pass phrase").status_code, 429)
        # The same name in another spelling is the same bucket.
        self.assertEqual(self.login(" SVEN", "wrong").status_code, 429)
        # Other names, known or not, have their own buckets.
        get_user_model().objects.create_user("someone", password="moss on the north side", is_staff=True)
        self.assertEqual(self.login("someone", "moss on the north side").status_code, 302)
        self.client.logout()
        for _attempt in range(2):
            self.assertEqual(self.login("nobody", "wrong").status_code, 200)
        self.assertEqual(self.login("nobody", "wrong").status_code, 429)
        LoginFailure.objects.update(at=datetime.now(UTC) - timedelta(minutes=16))
        self.assertEqual(self.login("sven", "a long pass phrase").status_code, 302)
        # No addresses: only the keyed hash of a name.
        self.assertNotIn("nobody", "".join(LoginFailure.objects.values_list("key", flat=True)))

    @override_settings(LOGIN_FAILURES=2, LOGIN_GLOBAL_FAILURES=4)
    def test_a_known_browser_isnt_locked_out(self):
        maintainer = self.client_class()
        self.assertEqual(self.login("sven", "a long pass phrase", maintainer).status_code, 302)
        self.assertIn(limits.DEVICE_COOKIE, maintainer.cookies)
        cookie = maintainer.cookies[limits.DEVICE_COOKIE]
        self.assertEqual(cookie["path"], "/registry/review/")
        self.assertTrue(cookie["httponly"])
        maintainer.logout()
        maintainer.cookies[limits.DEVICE_COOKIE] = cookie.value
        # Someone locks the name and then floods the global cap with other names.
        for name in ("sven", "sven", "a", "b"):
            self.login(name, "wrong")
        self.assertEqual(self.login("sven", "a long pass phrase").status_code, 429)
        self.assertEqual(self.login("c", "wrong").status_code, 429)
        # The maintainer's browser still logs in, and its own failures count for it alone.
        self.assertEqual(self.login("sven", "a long pass phrase", maintainer).status_code, 302)
        maintainer.logout()
        maintainer.cookies[limits.DEVICE_COOKIE] = cookie.value
        for _attempt in range(2):
            self.assertEqual(self.login("sven", "wrong", maintainer).status_code, 200)
        self.assertEqual(self.login("sven", "a long pass phrase", maintainer).status_code, 429)

    @override_settings(LOGIN_FAILURES=2)
    def test_a_device_cookie_counts_only_for_its_name(self):
        get_user_model().objects.create_user("someone", password="moss on the north side", is_staff=True)
        browser = self.client_class()
        self.login("someone", "moss on the north side", browser)
        browser.logout()
        for _attempt in range(2):
            self.login("sven", "wrong")
        # Someone's cookie doesn't open sven's locked bucket, nor does a forged one.
        self.assertEqual(self.login("sven", "a long pass phrase", browser).status_code, 429)
        browser.cookies[limits.DEVICE_COOKIE] = "forged"
        self.assertEqual(self.login("sven", "a long pass phrase", browser).status_code, 429)

    def test_the_submitters_data_is_forgotten(self):
        now = datetime.now(UTC)
        old = self.queued(state=Submission.State.REJECTED, note="Hi", sender="abc", decided_at=now - timedelta(days=31))
        recent = self.queued(
            state=Submission.State.ACCEPTED, note="Hi", sender="abc", decided_at=now - timedelta(days=5)
        )
        self.check()
        old.refresh_from_db()
        recent.refresh_from_db()
        self.assertEqual((old.email, old.note, old.sender), ("", "", ""))
        self.assertEqual((recent.email, recent.note), ("author@example.org", "Hi"))
