"""The setup wizard (M1-7, SPEC §2.4): the middleware, each step, and the lock."""

import os
import shutil
import tempfile
import zoneinfo
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from taflor_server.models import Game, TableObject
from taflor_server.standalone import checks, language, time_zone
from taflor_server.standalone.models import (
    ROLE_GM,
    InstanceSetting,
    Invite,
    Membership,
    invite_digest,
)
from taflor_server.standalone.setup import limits, state, views
from taflor_server.standalone.setup.middleware import SetupMiddleware

SETUP_MIDDLEWARE = f"{SetupMiddleware.__module__}.{SetupMiddleware.__name__}"
User = get_user_model()
PASSWORD = "Lantern-Harbour-42"


def url(step):
    return reverse(f"setup:{step}")


class SetupTestCase(TestCase):
    """An instance whose setup is open, with a token, its data directory in a temp dir and the
    setup middleware on."""

    def setUp(self):
        super().setUp()
        # The wizard stores a language and a time zone, which each process caches: the
        # next test starts without them, as its database does.
        self.addCleanup(language.forget)
        self.addCleanup(time_zone.forget)
        self.data = Path(tempfile.mkdtemp(prefix="taflor-setup-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        middleware = list(settings.MIDDLEWARE)
        middleware.insert(
            middleware.index("taflor_server.standalone.static.StaticFilesMiddleware")
            + 1,
            SETUP_MIDDLEWARE,
        )
        overrides = override_settings(
            TABLE_DATA_DIR=self.data,
            MEDIA_ROOT=self.data / "media",
            MIDDLEWARE=middleware,
        )
        overrides.enable()
        self.addCleanup(overrides.disable)
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in list(os.environ):
            if key.startswith("TAFLOR_"):
                del os.environ[key]
        cache.clear()
        self.addCleanup(cache.clear)
        state.forget()
        self.addCleanup(state.forget)
        self.token = state.ensure_token()

    def enter_token(self):
        return self.client.post(url("token"), {"token": self.token})

    def through(self, last):
        """Go through the steps before ``last`` the shortest way."""
        self.enter_token()
        steps = views.STEPS[1 : views.STEPS.index(last)]
        for step in steps:
            if step == "admin":
                response = self.client.post(
                    url("admin"),
                    {"username": "ada", "password1": PASSWORD, "password2": PASSWORD},
                )
            elif step == "instance":
                response = self.client.post(
                    url("instance"),
                    {
                        "name": "Nordlicht",
                        "public_url": "http://testserver",
                        # The pages after this step fall back to it (``language``).
                        "language": "en",
                        "time_zone": "Europe/Berlin",
                    },
                )
            elif step == "game":
                response = self.client.post(
                    url("game"), {"game": "Harbour", "table": "Pier"}
                )
            else:
                response = self.client.post(url(step))
            self.assertEqual(response.status_code, 302, step)


class MiddlewareTests(SetupTestCase):
    def test_the_standalone_settings_list_it_after_whitenoise(self):
        from taflor_server.standalone import settings as standalone

        middleware = standalone.MIDDLEWARE
        self.assertEqual(
            middleware[
                middleware.index(
                    "taflor_server.standalone.static.StaticFilesMiddleware"
                )
                + 1
            ],
            SETUP_MIDDLEWARE,
        )

    def test_every_page_leads_to_the_wizard_while_setup_is_open(self):
        for path in ("/", "/admin/", "/accounts/login/", "/g/x/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertRedirects(
                    response, url("start"), fetch_redirect_response=False
                )
                self.assertIn("no-store", response["Cache-Control"])
        response = self.client.post("/accounts/login/", {"username": "x"})
        self.assertRedirects(response, url("start"), fetch_redirect_response=False)

    def test_the_api_answers_503(self):
        with self.assertLogs("django.request", "ERROR"):
            response = self.client.get("/api/v1/tables/1/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "setup.open")

    def test_health_static_media_and_the_wizard_pass(self):
        self.assertEqual(self.client.get("/healthz").status_code, 200)
        self.assertRedirects(
            self.client.get(url("start")), url("token"), fetch_redirect_response=False
        )
        for path in (settings.STATIC_URL + "none.css", settings.MEDIA_URL + "none.png"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_pages_pass_once_setup_is_complete(self):
        state.complete()
        self.assertEqual(self.client.get("/accounts/login/").status_code, 200)
        # The answer is cached: no query for setup.completed_at on the next request.
        with self.assertNumQueries(0):
            self.assertTrue(state.is_complete_cached())

    def test_reset_reopens_setup(self):
        state.complete()
        self.assertTrue(state.is_complete_cached())
        state.reset()
        self.assertRedirects(
            self.client.get("/"), url("start"), fetch_redirect_response=False
        )


class TokenStepTests(SetupTestCase):
    def test_refuses_every_step_without_the_token(self):
        for step in views.STEPS[1:]:
            with self.subTest(step=step):
                self.assertRedirects(
                    self.client.get(url(step)),
                    url("token"),
                    fetch_redirect_response=False,
                )
                self.assertRedirects(
                    self.client.post(url(step)),
                    url("token"),
                    fetch_redirect_response=False,
                )
        self.assertFalse(User.objects.exists())

    def test_the_token_opens_the_wizard(self):
        page = self.client.get(url("token"))
        self.assertContains(page, "/data/setup-token")
        self.assertNotContains(page, self.token)
        self.assertRedirects(
            self.enter_token(), url("checks"), fetch_redirect_response=False
        )
        self.assertEqual(self.client.get(url("checks")).status_code, 200)

    def test_in_german(self):
        page = self.client.get(url("token"), HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(
            page, '<h1 class="taflor-page-title">Setup-Token</h1>', html=False
        )
        self.assertContains(page, "Schritte der Einrichtung")

    def test_a_wrong_token(self):
        with self.assertLogs("taflor_server.standalone.setup.views", "WARNING"):
            response = self.client.post(url("token"), {"token": "x" * 43})
        self.assertContains(response, "This isn&#x27;t the setup token.")
        self.assertRedirects(
            self.client.get(url("checks")), url("token"), fetch_redirect_response=False
        )

    def wrong_tokens(self, count, **extra):
        return [
            self.client.post(url("token"), {"token": "wrong"}, **extra).status_code
            for _attempt in range(count)
        ]

    def test_wrong_tokens_are_rate_limited(self):
        with self.assertLogs("taflor_server.standalone.setup.views", "WARNING"):
            statuses = self.wrong_tokens(limits.FAILURES + 1)
        self.assertEqual(statuses, [200] * (limits.FAILURES - 1) + [429, 429])
        response = self.client.post(url("token"), {"token": "wrong"})
        self.assertContains(response, "Too many wrong tokens", status_code=429)
        # Another address has a count of its own.
        with self.assertLogs("taflor_server.standalone.setup.views", "WARNING"):
            response = self.client.post(
                url("token"), {"token": "wrong"}, REMOTE_ADDR="192.0.2.7"
            )
        self.assertContains(response, "This isn&#x27;t the setup token.")

    def test_the_right_token_passes_a_full_count(self):
        with self.assertLogs("taflor_server.standalone.setup.views", "WARNING"):
            self.wrong_tokens(limits.FAILURES)
        self.assertRedirects(
            self.enter_token(), url("checks"), fetch_redirect_response=False
        )
        # It cleared the count.
        with self.assertLogs("taflor_server.standalone.setup.views", "WARNING"):
            self.assertEqual(self.wrong_tokens(1), [200])

    @override_settings(
        SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
        TABLE_TRUSTED_PROXIES="",
    )
    def test_behind_a_proxy_a_strangers_guesses_dont_lock_the_operator_out(self):
        # Every browser comes from the proxy's address, so all share one count.
        stranger, operator = self.client_class(), self.client_class()
        with self.assertLogs("taflor_server.standalone.setup.views", "WARNING"):
            for _attempt in range(limits.FAILURES):
                stranger.post(
                    url("token"), {"token": "wrong"}, REMOTE_ADDR="172.18.0.1"
                )
        self.assertEqual(
            stranger.post(
                url("token"), {"token": "x"}, REMOTE_ADDR="172.18.0.1"
            ).status_code,
            429,
        )
        self.assertEqual(
            operator.post(
                url("token"), {"token": "y"}, REMOTE_ADDR="172.18.0.1"
            ).status_code,
            429,
        )
        response = operator.post(
            url("token"), {"token": self.token}, REMOTE_ADDR="172.18.0.1"
        )
        self.assertRedirects(response, url("checks"), fetch_redirect_response=False)

    def test_a_new_token_ends_earlier_sessions(self):
        self.enter_token()
        state.reset()
        self.assertRedirects(
            self.client.get(url("checks")), url("token"), fetch_redirect_response=False
        )

    def test_without_a_token(self):
        InstanceSetting.objects.filter(key=state.TOKEN_DIGEST).delete()
        response = self.client.get(url("token"))
        self.assertContains(response, "taflor setup reset")
        self.assertNotContains(response, 'name="token"')

    def test_warns_about_https_only_cookies_on_plain_http(self):
        with override_settings(SESSION_COOKIE_SECURE=True, CSRF_COOKIE_SECURE=True):
            self.assertContains(
                self.client.get(url("token")), "TABLE_SECURE_COOKIES=false"
            )
            secure = self.client.get(url("token"), secure=True)
            self.assertNotContains(secure, "TABLE_SECURE_COOKIES")
        with override_settings(SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False):
            self.assertNotContains(
                self.client.get(url("token")), "TABLE_SECURE_COOKIES"
            )


class ChecksStepTests(SetupTestCase):
    def test_shows_the_checks_and_goes_on(self):
        self.enter_token()
        page = self.client.get(url("checks"))
        # By the names the dashboard's health card uses.
        for title in ("Database", "Migrations", "Data directory", "Disk space"):
            self.assertContains(page, f"<strong>{title}</strong>", html=True)
        self.assertRedirects(
            self.client.post(url("checks")), url("admin"), fetch_redirect_response=False
        )

    def test_the_details_in_the_pages_language(self):
        self.enter_token()
        passing = [checks.Check("migrations", checks.OK, "all applied")]
        with mock.patch.object(checks, "run", return_value=passing):
            page = self.client.get(url("checks"), HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(page, "alle angewendet")

    def test_a_failing_check_holds_the_wizard(self):
        self.enter_token()
        failing = [checks.Check("disk", checks.FAIL, "full", "Free some space.")]
        with mock.patch.object(checks, "run", return_value=failing):
            self.assertContains(self.client.get(url("checks")), "Free some space.")
            self.assertEqual(self.client.post(url("checks")).status_code, 200)
        self.assertRedirects(
            self.client.get(url("admin")), url("checks"), fetch_redirect_response=False
        )


class AdminStepTests(SetupTestCase):
    def test_creates_the_first_administrator(self):
        self.through("admin")
        weak = self.client.post(
            url("admin"), {"username": "ada", "password1": "1234", "password2": "1234"}
        )
        self.assertEqual(weak.status_code, 200)
        self.assertFalse(User.objects.exists())

        response = self.client.post(
            url("admin"),
            {
                "username": "ada",
                "email": "",
                "password1": PASSWORD,
                "password2": PASSWORD,
            },
        )
        self.assertRedirects(response, url("instance"), fetch_redirect_response=False)
        ada = User.objects.get()
        self.assertTrue(ada.is_superuser and ada.is_staff)
        self.assertEqual(int(self.client.session["_auth_user_id"]), ada.pk)
        self.assertContains(self.client.get(url("admin")), "ada")

    def test_the_words_of_the_other_account_forms(self):
        self.through("admin")
        page = self.client.get(url("admin"))
        self.assertContains(page, '<label for="id_username">Name</label>', html=True)
        self.assertContains(page, "at most 150 characters.")
        self.assertContains(page, "Password again")
        self.assertNotContains(page, "Password confirmation")

    def test_an_existing_administrator_signs_in(self):
        User.objects.create_superuser("root", password=PASSWORD)
        User.objects.create_user("bob", password=PASSWORD)
        self.through("admin")
        page = self.client.get(url("admin"))
        self.assertContains(page, "already has an administrator")
        # Someone who isn't an administrator can't take the step.
        refused = self.client.post(
            url("admin"), {"username": "bob", "password": PASSWORD}
        )
        self.assertEqual(refused.status_code, 200)
        response = self.client.post(
            url("admin"), {"username": "root", "password": PASSWORD}
        )
        self.assertRedirects(response, url("instance"), fetch_redirect_response=False)
        self.assertEqual(User.objects.filter(is_superuser=True).count(), 1)


class InstanceLanguageTests(SetupTestCase):
    def setUp(self):
        super().setUp()
        InstanceSetting.objects.update_or_create(
            key="instance.language", defaults={"value": "de"}
        )
        language.forget()

    def test_the_fallback_when_the_browser_names_no_language_taflor_has(self):
        response = self.client.get(url("token"), HTTP_ACCEPT_LANGUAGE="fr, it;q=0.8")
        self.assertContains(response, '<html lang="de">')
        response = self.client.get(url("token"))
        self.assertContains(response, '<html lang="de">')

    def test_the_browser_and_the_cookie_win(self):
        response = self.client.get(url("token"), HTTP_ACCEPT_LANGUAGE="en-GB, de;q=0.5")
        self.assertContains(response, '<html lang="en">')
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"
        response = self.client.get(url("token"), HTTP_ACCEPT_LANGUAGE="fr")
        self.assertContains(response, '<html lang="en">')

    def test_an_unknown_language_falls_back_to_the_default(self):
        InstanceSetting.objects.filter(key="instance.language").update(value="xx")
        language.forget()
        response = self.client.get(url("token"), HTTP_ACCEPT_LANGUAGE="fr")
        self.assertContains(response, '<html lang="en">')


class InstanceStepTests(SetupTestCase):
    def post(self, **values):
        data = {
            "name": "Nordlicht",
            "public_url": "https://testserver/",
            "language": "de",
            "time_zone": "Europe/Berlin",
            **values,
        }
        return self.client.post(url("instance"), data)

    def stored(self):
        return dict(
            InstanceSetting.objects.filter(key__startswith="instance.").values_list(
                "key", "value"
            )
        )

    def test_stores_the_instance_settings(self):
        self.through("instance")
        self.assertContains(
            self.client.get(url("instance")), 'value="http://testserver"'
        )
        self.assertRedirects(self.post(), url("auth"), fetch_redirect_response=False)
        self.assertEqual(
            self.stored(),
            {
                "instance.name": "Nordlicht",
                "instance.public_url": "https://testserver",
                "instance.language": "de",
                "instance.time_zone": "Europe/Berlin",
            },
        )

    def test_the_public_address_needs_an_allowed_host(self):
        self.through("instance")
        response = self.post(public_url="https://table.example.org")
        self.assertContains(
            response, "ALLOWED_HOSTS doesn&#x27;t include table.example.org"
        )
        self.assertContains(
            self.post(public_url="ftp://testserver"), 'aria-invalid="true"'
        )
        self.assertEqual(self.stored(), {})

    def test_env_locks_a_field(self):
        os.environ["TAFLOR_INSTANCE_NAME"] = "2026"
        self.through("instance")
        page = self.client.get(url("instance"))
        self.assertContains(page, "Set by TAFLOR_INSTANCE_NAME.")
        self.assertContains(page, 'value="2026"')
        self.assertRedirects(
            self.post(name="Other"), url("auth"), fetch_redirect_response=False
        )
        self.assertNotIn("instance.name", self.stored())

    def test_env_outside_the_choices_names_the_variable(self):
        os.environ["TAFLOR_INSTANCE_TIME_ZONE"] = "Mars/Olympus"
        self.through("instance")
        response = self.post()
        self.assertContains(
            response, "TAFLOR_INSTANCE_TIME_ZONE isn&#x27;t one of the choices."
        )
        self.assertEqual(self.stored(), {})


class AuthStepTests(SetupTestCase):
    def test_stores_the_sign_in_methods(self):
        self.through("auth")
        self.assertContains(self.client.get(url("auth")), "checked")
        self.assertRedirects(
            self.client.post(url("auth"), {}),
            url("plugins"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            InstanceSetting.objects.get(key="auth.methods").value, ["password"]
        )
        self.client.post(url("auth"), {"game_accounts": "on"})
        self.assertEqual(
            InstanceSetting.objects.get(key="auth.methods").value,
            ["password", "game-account"],
        )

    def test_env_locks_them(self):
        os.environ["TAFLOR_AUTH_METHODS"] = "password"
        self.through("auth")
        self.assertContains(self.client.get(url("auth")), "Set by TAFLOR_AUTH_METHODS.")
        self.client.post(url("auth"), {"game_accounts": "on"})
        self.assertFalse(InstanceSetting.objects.filter(key="auth.methods").exists())


class PluginsStepTests(SetupTestCase):
    def test_lists_the_base_plugins(self):
        self.through("plugins")
        page = self.client.get(url("plugins"))
        self.assertContains(page, "<h3>Dice</h3>")
        with self.settings(LANGUAGE_CODE="de"):
            german = self.client.get(url("plugins"), HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(german, "<h3>Würfel</h3>")
        self.assertRedirects(
            self.client.post(url("plugins")), url("game"), fetch_redirect_response=False
        )


class GameStepTests(SetupTestCase):
    @override_settings(TABLE_HOST="taflor_server.standalone.host.StandaloneHost")
    def test_creates_the_first_game_and_table(self):
        self.through("game")
        response = self.client.post(url("game"), {"game": "Harbour", "table": "Pier"})
        self.assertRedirects(response, url("invite"), fetch_redirect_response=False)
        game = Game.objects.get()
        self.assertEqual((game.name, game.tables.get().name), ("Harbour", "Pier"))
        # The table starts with the welcome notes (games.welcome), by the new admin.
        self.assertEqual(
            list(
                TableObject.objects.filter(
                    table=game.tables.get(), kind="note"
                ).values_list("created_by__username", flat=True)
            ),
            ["ada", "ada"],
        )
        membership = Membership.objects.get(game=game)
        self.assertEqual((membership.user.username, membership.role), ("ada", ROLE_GM))
        # Back on the step, it shows the game and creates no second one.
        self.assertContains(self.client.get(url("game")), "Harbour")
        self.client.post(url("game"), {"game": "Again", "table": "Again"})
        self.assertEqual(Game.objects.count(), 1)

    def test_can_be_skipped(self):
        self.through("game")
        self.assertContains(
            self.client.post(url("game"), {"game": " "}), 'aria-invalid="true"'
        )
        response = self.client.post(url("game"), {"skip": "1"})
        self.assertRedirects(response, url("invite"), fetch_redirect_response=False)
        self.assertFalse(Game.objects.exists())
        self.assertContains(self.client.get(url("invite")), "nobody to invite")


class InviteStepTests(SetupTestCase):
    def test_creates_an_invite_link(self):
        self.through("invite")
        self.assertContains(self.client.get(url("invite")), "Create invite link")
        self.assertRedirects(
            self.client.post(
                url("invite"), {"create": "1", "role": "player", "expires": "7"}
            ),
            url("invite"),
            fetch_redirect_response=False,
        )
        invite = Invite.objects.get()
        prefix = "http://testserver/i/"

        def shown_link():
            response = self.client.get(url("invite"))
            # A copy button (ui.js), hidden until the script finds a clipboard.
            self.assertContains(response, 'data-ui-copy="invite-link"')
            return next(
                word.split('"')[1]
                for word in response.content.decode().split("value=")
                if word.startswith(f'"{prefix}')
            )

        link = shown_link()
        self.assertEqual(
            invite.token_digest, invite_digest(link[len(prefix) :].rstrip("/"))
        )
        self.assertEqual(invite.game.name, "Harbour")
        self.assertIsNotNone(invite.expires_at)
        # Shown once: the session keeps the invite, not its link. A reload says so, and a
        # second "create" makes no second invite.
        self.assertEqual(self.client.session[views.SESSION_INVITE], {"pk": invite.pk})
        response = self.client.get(url("invite"))
        self.assertNotContains(response, prefix)
        self.assertContains(response, "shown once and isn't kept")
        self.client.post(
            url("invite"), {"create": "1", "role": "player", "expires": "7"}
        )
        self.assertEqual(Invite.objects.count(), 1)

    def test_finish_is_reachable_once_a_link_exists(self):
        # e8's run: with a link made, the finish step led back to the invite step.
        self.through("invite")
        self.client.post(
            url("invite"), {"create": "1", "role": "viewer", "expires": ""}
        )
        response = self.client.get(url("finish"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Finish setup")
        # Finishing forgets the link: the session keeps no token afterwards.
        self.client.post(url("finish"))
        self.assertNotIn(views.SESSION_INVITE, self.client.session)

    def test_the_link_shows_its_end_in_the_instance_time_zone(self):
        self.through("invite")
        InstanceSetting.objects.update_or_create(
            key="instance.time_zone", defaults={"value": "Europe/Berlin"}
        )
        time_zone.forget()
        self.addCleanup(time_zone.forget)
        self.client.post(
            url("invite"), {"create": "1", "role": "player", "expires": "1"}
        )
        invite = Invite.objects.get()
        berlin = invite.expires_at.astimezone(zoneinfo.ZoneInfo("Europe/Berlin"))
        response = self.client.get(url("invite"), HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(response, f"Er gilt bis {berlin:%d.%m.%Y %H:%M}.")

    def test_can_be_skipped(self):
        self.through("invite")
        self.assertRedirects(
            self.client.post(url("invite")),
            url("finish"),
            fetch_redirect_response=False,
        )
        self.assertFalse(Invite.objects.exists())


class FinishTests(SetupTestCase):
    def test_locks_the_wizard_until_reset(self):
        self.through("finish")
        page = self.client.get(url("finish"))
        self.assertContains(page, "Nordlicht")
        self.assertContains(page, "run <code>taflor setup reset</code> on the server")
        self.assertTrue(state.token_path().exists())
        response = self.client.post(url("finish"))
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertTrue(state.is_complete())
        self.assertFalse(state.token_path().exists())
        self.assertFalse(
            InstanceSetting.objects.filter(key=state.TOKEN_DIGEST).exists()
        )
        # The wizard is gone, the pages are back, the old token opens nothing.
        for step in ("start", *views.STEPS):
            with self.subTest(step=step):
                self.assertEqual(self.client.get(url(step)).status_code, 404)
        self.assertEqual(self.enter_token().status_code, 404)
        self.assertEqual(self.client.get("/").status_code, 200)

        # taflor setup reset opens it again with a new token.
        token = state.reset()
        self.assertRedirects(
            self.client.get("/"), url("start"), fetch_redirect_response=False
        )
        self.client.post(url("token"), {"token": token})
        self.assertContains(self.client.get(url("admin"), follow=True), "Checks")

    def test_cannot_jump_to_the_end(self):
        self.enter_token()
        self.assertRedirects(
            self.client.post(url("finish")),
            url("checks"),
            fetch_redirect_response=False,
        )
        self.assertFalse(state.is_complete())
