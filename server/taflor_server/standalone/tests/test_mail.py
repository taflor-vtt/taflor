"""EMAIL_URL (``standalone.mail``), the password reset of instance accounts
(``standalone.accounts.reset``) and ``taflor doctor --send-test-mail`` (M2-4)."""

import io
import re
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from taflor_server.models import Game
from taflor_server.standalone import operator
from taflor_server.standalone.accounts import reset
from taflor_server.standalone.mail import describe, email_settings
from taflor_server.standalone.models import GameAccount, InstanceSetting

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"
MAIL_ON = {
    "EMAIL_URL": "smtps://taflor:secret@mail.example.org?from=taflor@example.org",
    "EMAIL_BACKEND": LOCMEM,
    "DEFAULT_FROM_EMAIL": "taflor@example.org",
}


class EmailUrlTests(SimpleTestCase):
    def test_no_url_sends_nothing(self):
        self.assertEqual(
            email_settings(""),
            {"EMAIL_BACKEND": "django.core.mail.backends.dummy.EmailBackend"},
        )

    def test_smtps(self):
        found = email_settings(
            "smtps://taflor%40example.org:p%40ss%3Aword@mail.example.org"
        )
        self.assertEqual(
            found["EMAIL_BACKEND"], "django.core.mail.backends.smtp.EmailBackend"
        )
        self.assertEqual(
            (found["EMAIL_HOST"], found["EMAIL_PORT"]), ("mail.example.org", 465)
        )
        self.assertEqual(found["EMAIL_HOST_USER"], "taflor@example.org")
        self.assertEqual(found["EMAIL_HOST_PASSWORD"], "p@ss:word")
        self.assertEqual(
            (found["EMAIL_USE_SSL"], found["EMAIL_USE_TLS"]), (True, False)
        )
        # The user is an address, so it is the sender.
        self.assertEqual(found["DEFAULT_FROM_EMAIL"], "taflor@example.org")

    def test_smtp_with_starttls_by_default(self):
        found = email_settings("smtp://user:pw@mail.example.org?from=table@example.org")
        self.assertEqual(found["EMAIL_PORT"], 587)
        self.assertEqual(
            (found["EMAIL_USE_TLS"], found["EMAIL_USE_SSL"]), (True, False)
        )
        self.assertEqual(found["DEFAULT_FROM_EMAIL"], "table@example.org")
        relay = email_settings("smtp://localhost?starttls=false&from=table@example.org")
        self.assertEqual(relay["EMAIL_PORT"], 25)
        self.assertEqual(
            (relay["EMAIL_USE_TLS"], relay["EMAIL_USE_SSL"]), (False, False)
        )
        self.assertEqual(relay["EMAIL_HOST_USER"], "")
        self.assertEqual(
            email_settings("smtp://mail.example.org:2525?from=a@b.org")["EMAIL_PORT"],
            2525,
        )

    def test_console(self):
        self.assertEqual(
            email_settings("console://")["EMAIL_BACKEND"],
            "django.core.mail.backends.console.EmailBackend",
        )

    def test_refusals_never_repeat_the_password(self):
        for url, part in (
            ("http://user:hunter2@mail.example.org?from=a@b.org", "must start with"),
            ("smtps://user:hunter2@?from=a@b.org", "no mail server"),
            ("smtps://user:hunter2@mail.example.org", "needs a sender"),
            (
                "smtps://user:hunter2@mail.example.org?from=a@b.org&tls=1",
                "unknown parameters",
            ),
            (
                "smtp://user:hunter2@mail.example.org?from=a@b.org&starttls=maybe",
                "starttls",
            ),
            (
                "smtps://user:hunter2@mail.example.org?from=a@b.org&starttls=true",
                "starttls",
            ),
            ("smtps://user:hunter2@mail.example.org:port?from=a@b.org", "isn't a URL"),
        ):
            with self.subTest(url=url):
                with self.assertRaises(ImproperlyConfigured) as caught:
                    email_settings(url)
                self.assertIn(part, str(caught.exception))
                self.assertNotIn("hunter2", str(caught.exception))

    def test_describe_leaves_out_user_and_password(self):
        self.assertEqual(
            describe("smtps://user:hunter2@mail.example.org?from=a@b.org"),
            "smtps://mail.example.org:465",
        )
        self.assertEqual(describe(""), "off (no EMAIL_URL)")


class ResetTests(TestCase):
    def setUp(self):
        cache.clear()
        operator.reset()
        self.addCleanup(operator.reset)
        User = get_user_model()
        self.user = User.objects.create_user(
            "mira", "mira@example.org", "an-old-password-1"
        )
        self.game = Game.objects.create(name="Nordlicht")
        self.account = GameAccount.create_account(
            self.game, "Anna", "a-long-password-1"
        )
        # A game account with an address (an admin typed one) still gets no mail.
        self.account.user.email = "anna@example.org"
        self.account.user.save()

    def test_without_email_url_there_is_no_reset(self):
        with override_settings(EMAIL_URL=""):
            login = self.client.get("/accounts/login/")
            self.assertNotContains(login, "/accounts/password_reset/")
            for url in (
                "/accounts/password_reset/",
                "/accounts/password_reset/done/",
                "/accounts/reset/MQ/set-password/",
                "/accounts/reset/done/",
            ):
                with self.subTest(url=url):
                    self.assertEqual(self.client.get(url).status_code, 404)
            response = self.client.post(
                "/accounts/password_reset/", {"email": "mira@example.org"}
            )
            self.assertEqual(response.status_code, 404)
        self.assertEqual(mail.outbox, [])

    @override_settings(**MAIL_ON)
    def test_a_round_trip(self):
        InstanceSetting.objects.create(
            key="instance.public_url", value="https://table.example.org"
        )
        InstanceSetting.objects.create(key="instance.name", value="Nordlicht")
        self.assertContains(
            self.client.get("/accounts/login/"), "/accounts/password_reset/"
        )
        response = self.client.post(
            "/accounts/password_reset/",
            {"email": "mira@example.org"},
            HTTP_HOST="localhost",
        )
        self.assertRedirects(response, "/accounts/password_reset/done/")
        (message,) = mail.outbox
        self.assertEqual(message.to, ["mira@example.org"])
        self.assertEqual(message.from_email, "taflor@example.org")
        self.assertIn("Nordlicht", message.subject)
        # The link points to the instance's public address, not the request's host.
        link = re.search(
            r"https://table\.example\.org(/accounts/reset/\S+/)", message.body
        )
        self.assertIsNotNone(link, message.body)
        form = self.client.get(link.group(1), follow=True)
        self.assertTrue(form.context["validlink"])
        done = self.client.post(
            form.redirect_chain[-1][0],
            {"new_password1": "a-new-password-2", "new_password2": "a-new-password-2"},
        )
        self.assertRedirects(done, "/accounts/reset/done/")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("a-new-password-2"))
        # The link works once.
        again = self.client.get(link.group(1), follow=True)
        self.assertFalse(again.context["validlink"])

    @override_settings(**MAIL_ON)
    def test_the_answer_never_says_whether_an_address_exists(self):
        known = self.client.post(
            "/accounts/password_reset/", {"email": "mira@example.org"}
        )
        unknown = self.client.post(
            "/accounts/password_reset/", {"email": "nobody@example.org"}
        )
        game = self.client.post(
            "/accounts/password_reset/", {"email": "anna@example.org"}
        )
        for response in (known, unknown, game):
            self.assertRedirects(response, "/accounts/password_reset/done/")
        self.assertEqual([m.to for m in mail.outbox], [["mira@example.org"]])

    @override_settings(**MAIL_ON)
    def test_game_accounts_get_no_mail_and_no_working_link(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode

        self.client.post("/accounts/password_reset/", {"email": "anna@example.org"})
        self.assertEqual(mail.outbox, [])
        user = self.account.user
        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        response = self.client.get(f"/accounts/reset/{uid}/{token}/", follow=True)
        self.assertFalse(response.context["validlink"])

    @override_settings(**MAIL_ON)
    def test_requests_are_limited_per_address(self):
        for _ in range(reset.PER_EMAIL):
            self.client.post("/accounts/password_reset/", {"email": "mira@example.org"})
        refused = self.client.post(
            "/accounts/password_reset/", {"email": "mira@example.org"}
        )
        self.assertEqual(refused.status_code, 200)
        self.assertContains(refused, "Too many reset requests")
        self.assertEqual(len(mail.outbox), reset.PER_EMAIL)
        # The same answer for an address without an account: it tells nothing either.
        for _ in range(reset.PER_EMAIL):
            self.client.post(
                "/accounts/password_reset/", {"email": "nobody@example.org"}
            )
        self.assertContains(
            self.client.post(
                "/accounts/password_reset/", {"email": "nobody@example.org"}
            ),
            "Too many reset requests",
        )


class DoctorMailTests(TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="taflor-doctor-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        overridden = override_settings(
            TABLE_DATA_DIR=self.data, MEDIA_ROOT=self.data / "media", TAFLOR_CONFIG=""
        )
        overridden.enable()
        self.addCleanup(overridden.disable)
        operator.reset()
        self.addCleanup(operator.reset)

    def doctor(self, *args):
        out = io.StringIO()
        # The other checks may fail in a test (no Redis, say): only the mail lines count here.
        with mock.patch("taflor_server.standalone.checks.healthy", return_value=True):
            try:
                call_command("doctor", *args, stdout=out)
            except CommandError:
                pass
        return out.getvalue()

    @override_settings(**MAIL_ON)
    def test_a_test_mail(self):
        out = self.doctor("--send-test-mail", "admin@example.org")
        self.assertIn("mail: smtps://mail.example.org:465", out)
        self.assertNotIn("secret", out)
        self.assertIn("ok    test mail: sent to admin@example.org", out)
        (message,) = mail.outbox
        self.assertEqual(message.to, ["admin@example.org"])

    @override_settings(EMAIL_URL="")
    def test_without_email_url(self):
        out = self.doctor("--send-test-mail", "admin@example.org")
        self.assertIn("mail: off (no EMAIL_URL)", out)
        self.assertIn("fail  test mail: EMAIL_URL isn't set", out)
        with mock.patch("taflor_server.standalone.checks.healthy", return_value=True):
            with self.assertRaises(CommandError):
                call_command(
                    "doctor", "--send-test-mail", "a@b.org", stdout=io.StringIO()
                )

    @override_settings(**MAIL_ON)
    def test_a_server_that_refuses(self):
        with mock.patch(
            "taflor_server.standalone.management.commands.doctor.send_mail",
            side_effect=OSError("Connection refused"),
        ):
            out = self.doctor("--send-test-mail", "admin@example.org")
        self.assertIn("fail  test mail: OSError: Connection refused", out)

    def test_the_operator_file_line(self):
        self.assertIn("operator file: none", self.doctor())
        (self.data / "taflor.toml").write_text(
            '[instance]\nname = "N"\n', encoding="utf-8"
        )
        operator.reset()
        self.assertIn("taflor.toml sets instance.name", self.doctor())
