"""The form, the confirmation, the checks and the queue, Accept and Reject with a throwaway
registry repository, and the update polling."""

import hashlib
import io
import os
import subprocess
import zipfile
from datetime import UTC, datetime, timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from registry_tools import entries
from submissions import limits, listings
from submissions.models import LoginFailure, Submission
from submissions.tests import helpers
from submissions.tests.helpers import (
    FakeNet,
    RegistryRepo,
    content_zip,
    manifest,
    module_zip,
    plugin_zip,
    wheel,
)

ZIP_URL = "https://code.example/moss/releases/download/1.0.0/moss-1.0.0.zip"
MANIFEST_URL = "https://code.example/moss/raw/branch/manifests/moss.json"
FORM = {"url": ZIP_URL, "kind": "plugin", "email": "author@example.org", "note": "My first plugin."}


def listing_toml(version="1.0.0", data=None, manifest_url=MANIFEST_URL, tier="content"):
    data = data or content_zip(version)
    return entries.dump(
        {
            "owner": "author",
            "source": "https://code.example/moss",
            "manifest": manifest_url,
            "versions": [
                {
                    "version": version,
                    "download": f"https://code.example/moss/releases/download/{version}/moss-{version}.zip",
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "size": len(data),
                    "api": "^1.0",
                    "tier": tier,
                    "reviewed": {"by": "sven", "at": datetime(2026, 12, 1, tzinfo=UTC)},
                }
            ],
        }
    )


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

    def test_an_extension_is_a_wheel(self):
        response = self.client.post(reverse("submit"), {**FORM, "kind": "extension"})
        self.assertContains(response, ".whl")
        response = self.client.post(reverse("submit"), {**FORM, "url": "https://code.example/a-1.0-py3-none-any.whl"})
        self.assertContains(response, "server extension")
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
        # A poll's submissions don't count.
        Submission.objects.all().delete()
        for _number in range(5):
            Submission.objects.create(url=ZIP_URL, kind="plugin", origin=Submission.Origin.POLL)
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
        self.repo = RegistryRepo(self)
        self.net = FakeNet()
        self.net.patch(self)
        self.maintainer = get_user_model().objects.create_user(
            "sven",
            "sven@example.org",
            "a long pass phrase",
            first_name="Sven",
            last_name="Maintainer",
            is_staff=True,
        )

    def queued(self, url=ZIP_URL, kind="plugin", **fields):
        fields.setdefault("state", Submission.State.QUEUED)
        return Submission.objects.create(url=url, kind=kind, email="author@example.org", **fields)

    def check(self):
        call_command("check_submissions", stdout=io.StringIO())


@override_settings(MAINTAINER_EMAILS=["review@example.org"])
class QueueTests(ReviewBase):
    def test_a_valid_plugin_waits_for_review(self):
        self.net.urls[ZIP_URL] = content_zip()
        submission = self.queued()
        self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertEqual(submission.errors, [])
        self.assertEqual((submission.plugin_id, submission.version), ("moss", "1.0.0"))
        self.assertEqual(submission.result["tier"], "content")
        self.assertEqual(submission.result["license"], "CC0-1.0")
        self.assertFalse(submission.result["listed"])
        self.assertEqual([f["path"] for f in submission.result["files"]], ["notes.md", "table-plugin.json"])
        self.assertEqual(mail.outbox[-1].to, ["review@example.org"])

    def test_the_validator_refuses(self):
        self.net.urls[ZIP_URL] = plugin_zip({"evil.py": "import os\n"})
        submission = self.queued()
        self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertTrue(any("Python" in error for error in submission.errors))
        self.assertFalse(submission.acceptable)

    def test_a_manifest_url_and_its_hash(self):
        data = content_zip()
        self.net.urls[MANIFEST_URL] = {**manifest(), "download": ZIP_URL, "sha256": "0" * 64}
        self.net.urls[ZIP_URL] = data
        submission = self.queued(url=MANIFEST_URL)
        self.check()
        submission.refresh_from_db()
        self.assertTrue(any("sha256" in error for error in submission.errors))
        self.net.urls[MANIFEST_URL]["sha256"] = hashlib.sha256(data).hexdigest()
        submission = self.queued(url=MANIFEST_URL)
        self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.errors, [])
        self.assertEqual(submission.result["manifest_url"], MANIFEST_URL)

    def test_a_download_that_fails(self):
        submission = self.queued()
        self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertIn("404", submission.errors[0])

    def test_the_queue_is_for_maintainers(self):
        response = self.client.get(reverse("review-queue"))
        self.assertRedirects(response, reverse("review-login") + "?next=" + reverse("review-queue"))
        get_user_model().objects.create_user("someone", password="a long pass phrase")
        self.client.login(username="someone", password="a long pass phrase")
        self.assertEqual(self.client.get(reverse("review-queue")).status_code, 302)

    def test_the_queue_and_the_detail(self):
        self.net.urls[ZIP_URL] = module_zip("1.0.0")
        submission = self.queued()
        self.check()
        self.client.force_login(self.maintainer)
        response = self.client.get(reverse("review-queue"))
        self.assertContains(response, "moss 1.0.0")
        self.assertContains(response, "T3")
        response = self.client.get(reverse("review-detail", args=[submission.pk]))
        self.assertContains(response, "main.js")
        self.assertContains(response, "module")
        self.assertContains(response, "My first plugin." if submission.note else "new listing")


class AcceptRejectTests(ReviewBase):
    def test_accept_a_new_listing(self):
        self.net.urls[ZIP_URL] = content_zip()
        submission = self.queued()
        self.check()
        self.client.force_login(self.maintainer)
        response = self.client.post(
            reverse("review-accept", args=[submission.pk]),
            {"owner": "author", "source": "https://code.example/moss"},
        )
        self.assertRedirects(response, reverse("review-queue"), fetch_redirect_response=False)
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.PENDING)
        self.assertEqual(submission.held, ["plugins/moss.toml: a new listing"])
        self.assertEqual(submission.decided_by, "sven")
        response = self.client.get(reverse("review-queue"))
        self.assertContains(response, "In the branch pending")
        self.assertContains(response, "waiting for the maintainer's merge")
        self.assertContains(response, "plugins/moss.toml: a new listing")
        # Not in main until the maintainer merges it.
        with self.assertRaises(subprocess.CalledProcessError):
            self.repo.show("plugins/moss.toml", ref="main")
        listing = entries.loads(self.repo.show("plugins/moss.toml"))
        self.assertEqual(listing["owner"], "author")
        self.assertEqual(listing["versions"][0]["sha256"], submission.result["sha256"])
        self.assertEqual(listing["versions"][0]["reviewed"]["by"], "sven")
        self.assertEqual(entries.problems(listing, section="plugins", id="moss"), [])
        log = self.repo.log()
        self.assertTrue(log.startswith("Sven Maintainer <sven@example.org>"), log)
        self.assertIn("Signed-off-by: Sven Maintainer <sven@example.org>", log)
        self.assertIn("accepted", mail.outbox[-1].subject)
        self.repo.promote()
        self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.ACCEPTED)
        self.assertEqual(submission.held, [])

    def test_a_new_listing_needs_owner_and_source(self):
        self.net.urls[ZIP_URL] = content_zip()
        submission = self.queued()
        self.check()
        self.client.force_login(self.maintainer)
        response = self.client.post(reverse("review-accept", args=[submission.pk]), {}, follow=True)
        self.assertContains(response, "owner")
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REVIEW)

    def test_accept_a_new_version_with_its_diff(self):
        old = content_zip("1.0.0")
        self.repo.add_listing("plugins", "moss", listing_toml("1.0.0", old))
        self.net.urls["https://mirror.test/files/moss/1.0.0.zip"] = old
        self.net.urls[ZIP_URL] = module_zip("1.1.0")
        submission = self.queued()
        self.check()
        submission.refresh_from_db()
        self.assertTrue(submission.result["listed"])
        self.assertEqual(submission.diff["previous"], "1.0.0")
        self.assertEqual(submission.diff["added"], ["main.js"])
        self.assertEqual(submission.diff["changed"], ["notes.md", "table-plugin.json"])
        self.client.force_login(self.maintainer)
        response = self.client.get(reverse("review-detail", args=[submission.pk]))
        self.assertContains(response, "Changes since 1.0.0")
        self.assertContains(response, "was content")
        self.client.post(reverse("review-accept", args=[submission.pk]), {})
        listing = entries.loads(self.repo.show("plugins/moss.toml"))
        self.assertEqual([v["version"] for v in listing["versions"]], ["1.1.0", "1.0.0"])
        self.assertEqual(listing["versions"][0]["tier"], "module")

    def test_a_listed_version_again(self):
        data = content_zip("1.0.0")
        self.repo.add_listing("plugins", "moss", listing_toml("1.0.0", data))
        self.net.urls[ZIP_URL] = data
        submission = self.queued()
        self.check()
        submission.refresh_from_db()
        self.assertTrue(any("listed already" in error for error in submission.errors))

    def test_reject_mails_the_reason(self):
        self.net.urls[ZIP_URL] = content_zip()
        submission = self.queued()
        self.check()
        self.client.force_login(self.maintainer)
        response = self.client.post(reverse("review-reject", args=[submission.pk]), {"reason": "No licence text."})
        self.assertRedirects(response, reverse("review-queue"))
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REJECTED)
        self.assertIn("rejected", mail.outbox[-1].subject)
        self.assertIn("No licence text.", mail.outbox[-1].body)
        response = self.client.get(reverse("submit-status", args=[submission.token]))
        self.assertContains(response, "No licence text.")

    def test_a_failed_push_leaves_the_clone_clean(self):
        self.net.urls[ZIP_URL] = content_zip()
        submission = self.queued()
        self.check()
        with override_settings(GIT_REMOTE="nowhere"):
            self.client.force_login(self.maintainer)
            response = self.client.post(
                reverse("review-accept", args=[submission.pk]),
                {"owner": "author", "source": "https://code.example/moss"},
                follow=True,
            )
        self.assertContains(response, "Not accepted")
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REVIEW)

    def test_an_extension_with_its_api(self):
        url = "https://code.example/clocks/releases/download/1.0.0/taflor_clocks-1.0.0-py3-none-any.whl"
        self.net.urls[url] = wheel()
        submission = self.queued(url=url, kind="extension")
        self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.errors, [])
        self.assertEqual(submission.plugin_id, "clocks")
        self.assertEqual(submission.result["requires_dist"], ["python-dateutil>=2"])
        self.client.force_login(self.maintainer)
        self.client.post(
            reverse("review-accept", args=[submission.pk]),
            {
                "plugin_id": "clocks",
                "owner": "taflor",
                "source": "https://code.example/clocks",
                "api": ">=1.1,<2",
                "title": "Clocks",
            },
        )
        listing = entries.loads(self.repo.show("extensions/clocks.toml"))
        self.assertEqual(listing["package"], "taflor-clocks")
        self.assertEqual(listing["title"], {"en": "Clocks"})
        self.assertEqual(listing["versions"][0]["api"], ">=1.1,<2")
        self.assertEqual(listing["versions"][0]["dependencies"], ["python-dateutil>=2"])


class PollingTests(ReviewBase):
    def poll(self):
        call_command("poll_listings", stdout=io.StringIO())

    def listed(self):
        old = content_zip("1.0.0")
        self.repo.add_listing("plugins", "moss", listing_toml("1.0.0", old))
        self.net.urls["https://mirror.test/files/moss/1.0.0.zip"] = old

    def offer(self, data, version, url=None):
        url = url or f"https://code.example/moss/releases/download/{version}/moss-{version}.zip"
        self.net.urls[url] = data
        self.net.urls[MANIFEST_URL] = {
            **manifest(version=version),
            "download": url,
            "sha256": hashlib.sha256(data).hexdigest(),
        }

    def test_nothing_new(self):
        self.listed()
        self.offer(content_zip("1.0.0"), "1.0.0")
        self.poll()
        self.assertFalse(Submission.objects.exists())

    def test_a_t0_version_goes_live(self):
        self.listed()
        self.offer(content_zip("1.0.1", note="greener"), "1.0.1")
        self.poll()
        submission = Submission.objects.get()
        self.assertEqual(submission.state, Submission.State.PENDING)
        self.assertEqual(submission.held, [])
        self.assertEqual(submission.decided_by, "ci")
        self.assertNotIn("1.0.1", self.repo.show("plugins/moss.toml", ref="main"))
        listing = entries.loads(self.repo.show("plugins/moss.toml"))
        self.assertEqual([v["version"] for v in listing["versions"]], ["1.0.1", "1.0.0"])
        self.assertEqual(listing["versions"][0]["reviewed"]["by"], "ci")
        self.assertIn("Signed-off-by: Taflor registry <registry@taflor.org>", self.repo.log())
        # Polled again: nothing new.
        self.poll()
        self.assertEqual(Submission.objects.count(), 1)
        self.repo.promote()
        call_command("check_submissions", stdout=io.StringIO())
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.ACCEPTED)

    def test_a_t3_version_waits(self):
        self.listed()
        self.offer(module_zip("1.1.0"), "1.1.0")
        self.poll()
        submission = Submission.objects.get()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertEqual(submission.origin, Submission.Origin.POLL)
        self.assertEqual(submission.result["tier"], "module")
        self.assertNotIn("1.1.0", self.repo.show("plugins/moss.toml", ref="main"))
        self.poll()
        self.assertEqual(Submission.objects.count(), 1)

    def test_a_download_outside_the_releases_waits(self):
        # The queue's rule would hold it, and with it every later acceptance.
        self.listed()
        url = "https://code.example/moss/releases/download/%2e%2e/%2e%2e/mallory/raw/moss.zip"
        self.offer(content_zip("1.0.1", note="greener"), "1.0.1", url=url)
        self.poll()
        submission = Submission.objects.get()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertEqual(submission.errors, [])
        self.assertTrue(any("no release asset" in w for w in submission.result["warnings"]))
        with self.assertRaises(subprocess.CalledProcessError):
            self.repo.show("plugins/moss.toml")

    def test_a_broken_version_waits(self):
        self.listed()
        self.offer(plugin_zip({"evil.py": "x = 1\n"}, version="1.0.2"), "1.0.2")
        self.poll()
        submission = Submission.objects.get()
        self.assertEqual(submission.state, Submission.State.REVIEW)
        self.assertTrue(submission.errors)

    def test_an_unreachable_manifest(self):
        self.listed()
        self.poll()
        self.assertFalse(Submission.objects.exists())

    def test_a_manifest_ahead_of_its_release(self):
        # The version is bumped in the repository before the release names its archive.
        self.listed()
        self.net.urls[MANIFEST_URL] = manifest(version="1.0.1")
        self.poll()
        self.assertFalse(Submission.objects.exists())
        self.offer(content_zip("1.0.1", note="greener"), "1.0.1")
        self.poll()
        self.assertEqual(Submission.objects.get().state, Submission.State.PENDING)

    def test_a_release_not_there_yet(self):
        self.listed()
        data = content_zip("1.0.1", note="greener")
        self.offer(data, "1.0.1")
        url = self.net.urls[MANIFEST_URL]["download"]
        del self.net.urls[url]
        self.poll()
        self.assertFalse(Submission.objects.exists())
        self.net.urls[url] = data
        self.poll()
        self.assertEqual(Submission.objects.get().state, Submission.State.PENDING)

    def test_a_refused_version_is_seen_once(self):
        self.listed()
        self.offer(plugin_zip({"evil.py": "x = 1\n"}, version="1.0.2"), "1.0.2")
        self.poll()
        self.poll()
        submission = Submission.objects.get()
        self.assertEqual((submission.plugin_id, submission.version), ("moss", "1.0.2"))


class QueueBranchTests(ReviewBase):
    """The branch pending in the queue repository: main merged in, the reasons it waits, and
    acceptances that reach main or are taken back."""

    poll = PollingTests.poll
    listed = PollingTests.listed
    offer = PollingTests.offer

    def pending_t0(self):
        self.listed()
        self.offer(content_zip("1.0.1", note="greener"), "1.0.1")
        self.poll()
        return Submission.objects.get()

    def refresh(self):
        call_command("check_submissions", stdout=io.StringIO())

    def test_main_moves_on(self):
        submission = self.pending_t0()
        self.repo.add_listing("plugins", "fern", listing_toml("2.0.0"))
        self.refresh()
        # The service merged main into pending and pushed it, so main can fast-forward again.
        self.assertIn("2.0.0", self.repo.show("plugins/fern.toml"))
        log = self.repo.log()
        self.assertIn("Merge main into pending", log)
        self.assertIn("Signed-off-by: Taflor registry <registry@taflor.org>", log)
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.PENDING)
        self.assertEqual(submission.held, [])
        self.repo.promote()
        self.refresh()
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.ACCEPTED)

    def test_a_held_change_holds_the_rest(self):
        submission = self.pending_t0()
        extension = "https://code.example/clocks/releases/download/1.0.0/taflor_clocks-1.0.0-py3-none-any.whl"
        self.net.urls[extension] = wheel()
        other = self.queued(url=extension, kind="extension")
        self.check()
        self.client.force_login(self.maintainer)
        response = self.client.post(
            reverse("review-accept", args=[other.pk]),
            {
                "plugin_id": "clocks",
                "owner": "taflor",
                "source": "https://code.example/clocks",
                "api": ">=1.1,<2",
                "title": "Clocks",
            },
            follow=True,
        )
        self.assertContains(response, "waits for your merge into main")
        other.refresh_from_db()
        self.assertEqual(other.held, ["extensions/clocks.toml: a server extension, which the maintainer merges"])
        self.refresh()
        submission.refresh_from_db()
        self.assertEqual(submission.held, other.held)
        response = self.client.get(reverse("review-detail", args=[submission.pk]))
        self.assertContains(response, "waiting for the maintainer's merge")
        self.assertContains(response, "a server extension")

    def test_a_yank_on_main(self):
        submission = self.pending_t0()
        # A maintainer yanks 1.0.0 on main while 1.0.1 waits in pending: git merges both.
        data = entries.loads(self.repo.show("plugins/moss.toml", ref="main"))
        data["versions"][0].update(status="yanked", reason="Broken.")
        self.repo.add_listing("plugins", "moss", entries.dump(data))
        self.refresh()
        listing = entries.loads(self.repo.show("plugins/moss.toml"))
        self.assertEqual([v.get("status", "stable") for v in listing["versions"]], ["stable", "yanked"])
        submission.refresh_from_db()
        self.assertEqual(submission.held, [])

    def test_a_conflict_with_main(self):
        self.pending_t0()
        # A maintainer lists another 1.0.1 by hand on main while the polled one waits.
        data = entries.loads(self.repo.show("plugins/moss.toml", ref="main"))
        data = entries.add_version(data, {**data["versions"][0], "version": "1.0.1", "sha256": "f" * 64})
        self.repo.add_listing("plugins", "moss", entries.dump(data))
        with self.assertRaisesMessage(listings.AcceptError, "conflicts with main"):
            listings.refresh_pending()
        # Cron goes on and logs it.
        with self.assertLogs("submissions", "WARNING"):
            self.refresh()

    def test_taken_back_before_the_merge(self):
        submission = self.pending_t0()
        work = self.repo.tmp / "maintainer"
        helpers.git(self.repo.tmp, "clone", "--quiet", "--branch", "pending", str(self.repo.queue), str(work))
        helpers.git(work, "revert", "--no-edit", "HEAD")
        helpers.git(work, "push", "--quiet", "origin", "HEAD:pending")
        self.refresh()
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REJECTED)
        self.assertIn("Taken out", submission.reason)

    def test_the_status_page_while_pending(self):
        submission = self.pending_t0()
        submission.origin = Submission.Origin.FORM
        submission.save()
        response = self.client.get(reverse("submit-status", args=[submission.token]))
        self.assertContains(response, "waiting for the merge into main")


class ReworkTests(ReviewBase):
    """review-RG-4: archive limits, the check attempts, passwords, the login throttle and the
    end of the submitter's data."""

    def test_a_wheel_too_large_to_list(self):
        buffer = io.BytesIO()
        url = "https://code.example/clocks/taflor_clocks-1.0.0-py3-none-any.whl"
        data = wheel()
        with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for info in source.infolist():
                archive.writestr(info.filename, source.read(info))
            archive.writestr("taflor_clocks/zeros.bin", bytes(5000))
        self.net.urls[url] = buffer.getvalue()
        submission = self.queued(url=url, kind="extension")
        with override_settings(MAX_UNPACKED_BYTES=4000):
            self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.result["files"], [])
        self.assertTrue(any("too many files or bytes" in w for w in submission.result["warnings"]))
        with override_settings(MAX_ENTRIES=2):
            submission = self.queued(url=url, kind="extension")
            self.check()
        submission.refresh_from_db()
        self.assertEqual(submission.result["files"], [])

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
                call_command(
                    "add_maintainer",
                    "someone",
                    "--name",
                    "Some One",
                    "--email",
                    "s@example.org",
                    stdout=io.StringIO(),
                )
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

    def test_a_listing_id_that_cant_be_one(self):
        url = "https://code.example/clocks/taflor_clocks-1.0.0-py3-none-any.whl"
        self.net.urls[url] = wheel()
        submission = self.queued(url=url, kind="extension")
        self.check()
        submission.refresh_from_db()
        self.client.force_login(self.maintainer)
        fields = {"owner": "a", "source": "https://code.example/c", "title": "Clocks", "api": ">=1.1,<2"}
        response = self.client.post(reverse("review-accept", args=[submission.pk]), {**fields, "plugin_id": "Foo_bar"})
        self.assertRedirects(response, reverse("review-detail", args=[submission.pk]))
        with self.assertRaises(listings.AcceptError):
            listings.accept(submission, by="sven", name="S", email="s@example.org", plugin_id="Foo_bar", **fields)
        submission.refresh_from_db()
        self.assertEqual(submission.state, Submission.State.REVIEW)
