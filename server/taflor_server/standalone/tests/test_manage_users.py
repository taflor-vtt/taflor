"""The Users and Security screens on the standalone host (SPEC §11.1): who
sees which accounts and invites, ending sessions, the auth methods, the
install policy, and the keys the operator locked, which no POST changes. And
the login's audit row and session index (``accounts.sessions``)."""

import os
from importlib import import_module
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from taflor_server.installs.policy import policy
from taflor_server.manage.security import store as security_store
from taflor_server.models import AuditEntry
from taflor_server.standalone.manage_users.store import InstanceSettingsStore
from taflor_server.standalone.models import (
    GameAccount,
    InstanceSetting,
    Invite,
    UserSession,
    instance_setting,
)
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld
from taflor_server.testing.sockets import TableSocketTestMixin

USERS = reverse("standalone_users:list")
AUTH = reverse("standalone_users:auth")
SECURITY = reverse("manage:security")
PASSWORD = "a-long-password-1"


def end_url(user):
    return reverse("standalone_users:end_sessions", args=[user.pk])


class UsersWorld(StandaloneWorld):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.other_account = GameAccount.create_account(
            cls.other_game, "Sekret-Seefahrer", PASSWORD
        )
        cls.invite, _token = Invite.create(cls.game, role="viewer", max_uses=3)
        cls.other_invite, _token = Invite.create(cls.other_game, max_uses=7)

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)


@override_settings(TABLE_HOST=HOST)
class UsersScreenTests(UsersWorld, TestCase):
    def test_a_gm_sees_their_games_accounts_and_invites_only(self):
        self.log_in(self.gm)
        response = self.client.get(USERS)
        self.assertEqual(response.status_code, 200)
        page = response.content.decode()
        self.assertIn("Anna", page)
        self.assertIn("0 of 3", page)
        self.assertEqual(
            [game.pk for game in response.context["games"]], [self.game.pk]
        )
        # Nothing of the other game: its name, its account, its invite.
        self.assertNotIn("Südwind", page)
        self.assertNotIn("Sekret-Seefahrer", page)
        self.assertNotIn("0 of 7", page)
        # No list of every account, no sessions, no auth methods.
        self.assertNotIn("page", response.context)
        self.assertNotIn("auth_form", response.context)
        self.assertNotIn(end_url(self.player), page)
        self.assertContains(response, reverse("games:game", args=[self.game.key]))

    def test_the_other_gm_sees_their_game(self):
        self.log_in(self.other_gm)
        page = self.client.get(USERS).content.decode()
        self.assertIn("Sekret-Seefahrer", page)
        self.assertNotIn("Anna", page)
        self.assertNotIn("Nordlicht", page)

    def test_players_and_strangers_are_refused(self):
        for user in (self.player, self.stranger, self.account.user):
            self.log_in(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get(USERS).status_code, 403)

    def test_a_gm_neither_ends_sessions_nor_changes_the_auth_methods(self):
        self.log_in(self.gm)
        self.assertEqual(self.client.post(end_url(self.player)).status_code, 403)
        self.assertEqual(self.client.post(AUTH, {}).status_code, 403)
        self.assertIsNone(InstanceSetting.objects.filter(key="auth.methods").first())

    def test_an_admin_sees_every_account_with_its_roles(self):
        self.log_in(self.admin)
        response = self.client.get(USERS)
        self.assertEqual(response.status_code, 200)
        people = {user.get_username(): user for user in response.context["page"]}
        self.assertTrue(people["admin"].manage_admin)
        self.assertFalse(people["gm"].manage_admin)
        self.assertEqual([m.role for m in people["gm"].game_memberships.all()], ["gm"])
        self.assertContains(response, "instance admin")
        self.assertContains(response, "game account of Nordlicht")
        self.assertContains(response, "Sekret-Seefahrer")
        self.assertEqual(
            [game.pk for game in response.context["games"]],
            [self.game.pk, self.other_game.pk],
        )

    def test_the_screen_is_in_the_navigation(self):
        self.log_in(self.gm)
        self.assertContains(self.client.get(reverse("manage:audit")), USERS)


def stored_session(user):
    session = import_module(settings.SESSION_ENGINE).SessionStore()
    session["_auth_user_id"] = str(user.pk)
    session.create()
    UserSession.objects.create(user=user, session_key=session.session_key)
    return session


@override_settings(TABLE_HOST=HOST)
class EndSessionsTests(UsersWorld, TestCase):
    def test_an_admin_ends_every_session_of_an_account(self):
        first, second = stored_session(self.player), stored_session(self.player)
        mine = stored_session(self.gm)
        self.log_in(self.admin)
        AuditEntry.objects.all().delete()
        response = self.client.post(end_url(self.player))
        self.assertRedirects(response, f"{USERS}?ended={self.player.pk}")
        store = import_module(settings.SESSION_ENGINE).SessionStore()
        self.assertFalse(store.exists(first.session_key))
        self.assertFalse(store.exists(second.session_key))
        self.assertTrue(store.exists(mine.session_key), "another user's stays")
        self.assertFalse(UserSession.objects.filter(user=self.player).exists())
        (row,) = AuditEntry.objects.all()
        self.assertEqual(
            (row.action, row.target, row.actor, row.detail),
            ("sessions.end", "player", self.admin, {"sessions": 2}),
        )

    def test_a_game_accounts_row_belongs_to_its_game(self):
        stored_session(self.account.user)
        self.log_in(self.admin)
        self.client.post(end_url(self.account.user))
        row = AuditEntry.objects.get(action="sessions.end")
        self.assertEqual((row.target, row.game), ("Anna", self.game))

    def test_only_by_post(self):
        self.log_in(self.admin)
        self.assertEqual(self.client.get(end_url(self.player)).status_code, 405)

    @override_settings(SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies")
    def test_signed_cookie_sessions_cant_be_ended(self):
        self.log_in(self.admin)
        page = self.client.get(USERS)
        self.assertContains(page, "can't be ended here")
        self.assertEqual(self.client.post(end_url(self.player)).status_code, 404)


CACHE_SESSIONS = "django.contrib.sessions.backends.cache"
GAME_PASSWORD = "a-new-long-password-2"


@override_settings(TABLE_HOST=HOST)
class EndEverySessionTests(UsersWorld, TableSocketTestMixin, TestCase):
    """Sessions the index doesn't list: a password change gives the session a new key, and
    sessions from before the index have no row."""

    def setUp(self):
        super().setUp()
        self.gm.set_password(PASSWORD)
        self.gm.save()

    def admin_client(self):
        # Logged in inside the test, under the test's own session backend.
        client = Client()
        client.force_login(self.admin)
        return client

    def end(self, user):
        response = self.admin_client().post(end_url(user))
        self.assertRedirects(response, f"{USERS}?ended={user.pk}")

    def assert_logged_out(self, client, url):
        response = client.get(url)
        self.assertEqual(response.status_code, 302, url)
        self.assertIn("login", response["Location"])

    def change_the_gms_password(self):
        self.client.post(reverse("login"), {"username": "gm", "password": PASSWORD})
        old = self.client.session.session_key
        response = self.client.post(
            reverse("password_change"),
            {
                "old_password": PASSWORD,
                "new_password1": GAME_PASSWORD,
                "new_password2": GAME_PASSWORD,
            },
        )
        self.assertRedirects(response, reverse("password_change_done"))
        self.assertNotEqual(self.client.session.session_key, old)
        self.assertEqual(self.client.get(reverse("password_change")).status_code, 200)

    def test_a_session_without_an_index_row_is_ended(self):
        # As from before the index: logged in, but no UserSession row.
        self.log_in(self.gm)
        UserSession.objects.all().delete()
        self.end(self.gm)
        self.assert_logged_out(self.client, reverse("password_change"))
        self.assertEqual(
            AuditEntry.objects.get(action="sessions.end").detail, {"sessions": 1}
        )

    def test_a_password_change_then_end_all_sessions(self):
        self.change_the_gms_password()
        self.end(self.gm)
        self.assert_logged_out(self.client, reverse("password_change"))

    @override_settings(SESSION_ENGINE=CACHE_SESSIONS)
    def test_the_new_key_is_indexed_for_a_backend_without_a_list(self):
        self.change_the_gms_password()
        self.assertTrue(
            UserSession.objects.filter(
                user=self.gm, session_key=self.client.session.session_key
            ).exists()
        )
        self.end(self.gm)
        self.assert_logged_out(self.client, reverse("password_change"))

    @override_settings(SESSION_ENGINE=CACHE_SESSIONS)
    def test_a_game_accounts_password_change_is_indexed_too(self):
        game = self.game.key
        self.client.post(
            f"/g/{game}/login/", {"username": "anna", "password": PASSWORD}
        )
        response = self.client.post(
            f"/g/{game}/password/",
            {
                "old_password": PASSWORD,
                "new_password1": GAME_PASSWORD,
                "new_password2": GAME_PASSWORD,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            UserSession.objects.filter(
                session_key=self.client.session.session_key
            ).exists()
        )
        self.end(self.account.user)
        self.assert_logged_out(self.client, f"/g/{game}/password/")

    @override_settings(SESSION_ENGINE=CACHE_SESSIONS)
    def test_the_screen_says_what_a_backend_without_a_list_ends(self):
        self.assertContains(
            self.admin_client().get(USERS), "keeps its sessions outside the database"
        )

    def test_the_screen_says_nothing_for_the_database_backend(self):
        self.assertNotContains(
            self.admin_client().get(USERS), "keeps its sessions outside the database"
        )

    def test_the_socket_of_a_session_without_an_index_row_closes(self):
        self.log_in(self.gm)
        UserSession.objects.all().delete()
        session = import_module(settings.SESSION_ENGINE).SessionStore(
            session_key=self.client.session.session_key
        )
        socket = self.sockets.open(self.table, self.gm, b"en")
        socket.scope["session"] = session
        self.assertTrue(socket.connect()[0])
        self.assertEqual(socket.receive_json_from()["type"], "state")
        self.end(self.gm)
        with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0):
            socket.send_json_to({"type": "ping", "x": 0, "y": 0})
            self.assertEqual(socket.receive_json_from()["code"], "role.denied")
            self.assertEqual(
                socket.receive_output(), {"type": "websocket.close", "code": 4403}
            )


@override_settings(TABLE_HOST=HOST)
class AuthMethodsTests(UsersWorld, TestCase):
    def test_an_admin_switches_game_accounts_off_and_on(self):
        self.log_in(self.admin)
        response = self.client.post(AUTH, {})
        self.assertRedirects(response, f"{USERS}?saved=1")
        self.assertEqual(instance_setting("auth.methods"), ["password"])
        self.client.post(AUTH, {"game_accounts": "on"})
        self.assertEqual(instance_setting("auth.methods"), ["password", "game-account"])
        changes = AuditEntry.objects.filter(action="setting.change")
        self.assertEqual(
            [(row.target, row.detail["to"]) for row in changes.order_by("pk")],
            [
                ("auth.methods", ["password"]),
                ("auth.methods", ["password", "game-account"]),
            ],
        )

    def test_a_locked_key_stays_whatever_the_post_says(self):
        self.log_in(self.admin)
        with mock.patch.dict(os.environ, {"TAFLOR_AUTH_METHODS": "password"}):
            page = self.client.get(USERS)
            self.assertContains(page, "Set by the operator: TAFLOR_AUTH_METHODS")
            self.assertTrue(page.context["auth_form"].fields["game_accounts"].disabled)
            # A crafted POST: the field is disabled, the view writes nothing.
            response = self.client.post(AUTH, {"game_accounts": "on"})
            self.assertEqual(response.status_code, 302)
        self.assertFalse(InstanceSetting.objects.filter(key="auth.methods").exists())
        self.assertFalse(AuditEntry.objects.filter(action="setting.change").exists())


@override_settings(TABLE_HOST=HOST)
class SecurityScreenTests(UsersWorld, TestCase):
    def setUp(self):
        super().setUp()
        # The standalone host's store, as its AppConfig registers it.
        self.assertIsInstance(security_store.current(), InstanceSettingsStore)

    def post(self, **changes):
        data = {
            "sources": ["bundled", "zip"],
            "allow_tiers": ["content", "skin"],
            "gm_may_install": ["content"],
            "catalogs": "",
            "plugin_csp": "allow",
            "frames_origin": "",
        }
        data.update(changes)
        return self.client.post(
            SECURITY, {k: v for k, v in data.items() if v is not None}
        )

    def test_only_admins(self):
        for user in (self.gm, self.player):
            self.log_in(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get(SECURITY).status_code, 403)
                self.assertEqual(self.post().status_code, 403)
        self.assertFalse(InstanceSetting.objects.exists())

    def test_an_admin_changes_the_policy(self):
        self.log_in(self.admin)
        page = self.client.get(SECURITY)
        self.assertEqual(page.status_code, 200)
        self.assertIn("default-src 'none'", page["Content-Security-Policy"])
        response = self.post(
            catalogs="https://plugins.example.net/index.json\n",
            safe_mode="on",
        )
        self.assertRedirects(response, f"{SECURITY}?saved=1")
        current = policy()
        self.assertEqual(current.sources, ("bundled", "zip"))
        self.assertEqual(current.allow_tiers, ("content", "skin"))
        self.assertEqual(current.catalogs, ("https://plugins.example.net/index.json",))
        self.assertTrue(current.safe_mode)
        targets = set(
            AuditEntry.objects.filter(action="setting.change").values_list(
                "target", flat=True
            )
        )
        self.assertEqual(
            targets,
            {
                "plugins.sources",
                "plugins.allow_tiers",
                "plugins.catalogs",
                "security.safe_mode",
            },
        )
        self.assertContains(self.client.get(f"{SECURITY}?saved=1"), "Safe mode is on")

    def test_a_bad_value_is_refused(self):
        self.log_in(self.admin)
        response = self.post(frames_origin="http://frames.example.net")
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "plugins.frames_origin must be", status_code=400)
        response = self.post(catalogs="ftp://example.net/index.json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(InstanceSetting.objects.exists())

    def test_a_locked_key_stays_whatever_the_post_says(self):
        self.log_in(self.admin)
        with mock.patch.dict(
            os.environ,
            {"TAFLOR_PLUGINS_ALLOW_TIERS": "content", "TABLE_SAFE_MODE": "0"},
        ):
            page = self.client.get(SECURITY)
            self.assertContains(page, "Set by the operator: TAFLOR_PLUGINS_ALLOW_TIERS")
            self.assertContains(page, "Set by the operator: TABLE_SAFE_MODE")
            response = self.post(allow_tiers=["content", "module"], safe_mode="on")
            self.assertRedirects(response, f"{SECURITY}?saved=1")
            self.assertEqual(policy().allow_tiers, ("content",))
            self.assertFalse(policy().safe_mode)
        self.assertFalse(
            InstanceSetting.objects.filter(
                key__in=["plugins.allow_tiers", "security.safe_mode"]
            ).exists()
        )
        # The keys the operator left alone were saved.
        self.assertEqual(
            InstanceSetting.objects.get(key="plugins.sources").value, ["bundled", "zip"]
        )

    def test_a_host_without_a_store_of_its_own_locks_every_key(self):
        # A preconfigured host: TABLE_PLUGINS in its settings, which no screen changes.
        security_store.reset()
        self.addCleanup(security_store.register, InstanceSettingsStore())
        self.log_in(self.admin)
        page = self.client.get(SECURITY)
        self.assertContains(page, "the host&#x27;s settings (TABLE_PLUGINS)", count=7)
        self.assertNotContains(page, ">Save</button>")
        before = policy()
        response = self.post(safe_mode="on")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(policy(), before)
        self.assertFalse(InstanceSetting.objects.exists())
        self.assertFalse(AuditEntry.objects.filter(action="setting.change").exists())

    def test_the_store_refuses_a_locked_key_too(self):
        with mock.patch.dict(os.environ, {"TAFLOR_PLUGINS_SOURCES": "bundled"}):
            with self.assertRaises(PermissionError):
                InstanceSettingsStore().save("plugins.sources", ["zip"])


@override_settings(TABLE_HOST=HOST)
class LoginTests(UsersWorld, TestCase):
    def test_a_password_login_writes_its_audit_row_and_its_session(self):
        self.gm.set_password(PASSWORD)
        self.gm.save()
        response = self.client.post(
            reverse("login"), {"username": "gm", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 302)
        row = AuditEntry.objects.get(action="login")
        self.assertEqual(
            (row.actor, row.target, row.game, row.detail),
            (self.gm, "gm", None, {"method": "password"}),
        )
        (indexed,) = UserSession.objects.filter(user=self.gm)
        self.assertEqual(indexed.session_key, self.client.session.session_key)

    def test_a_game_account_login_belongs_to_its_game(self):
        response = self.client.post(
            f"/g/{self.game.key}/login/", {"username": "anna", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 302)
        row = AuditEntry.objects.get(action="login")
        self.assertEqual(
            (row.target, row.game, row.detail),
            ("Anna", self.game, {"method": "game-account"}),
        )
        # The GM sees it in their audit log.
        self.log_in(self.gm)
        self.assertContains(self.client.get(reverse("manage:audit")), "Anna")

    def test_a_failed_login_writes_nothing(self):
        self.client.post(reverse("login"), {"username": "gm", "password": "wrong"})
        self.assertFalse(AuditEntry.objects.exists())
        self.assertFalse(UserSession.objects.exists())

    @override_settings(SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies")
    def test_signed_cookie_sessions_are_not_indexed(self):
        self.log_in(self.gm)
        self.assertTrue(AuditEntry.objects.filter(action="login").exists())
        self.assertFalse(UserSession.objects.exists())


ACCOUNT_NEW = reverse("standalone_users:account_new")
NEW_PASSWORD = "Harbour-Lantern-58"


@override_settings(TABLE_HOST=HOST)
class AddAccountTests(UsersWorld, TestCase):
    def post(self, **values):
        data = {
            "username": "rune",
            "email": "",
            "password1": NEW_PASSWORD,
            "password2": NEW_PASSWORD,
            **values,
        }
        return self.client.post(ACCOUNT_NEW, data)

    def test_only_an_admin_adds_accounts(self):
        for user in (self.gm, self.player):
            self.log_in(user)
            self.assertEqual(self.client.get(ACCOUNT_NEW).status_code, 403)
            self.assertEqual(self.post().status_code, 403)
        self.assertFalse(get_user_model().objects.filter(username="rune").exists())

    def test_the_users_screen_offers_it(self):
        self.log_in(self.admin)
        self.assertContains(self.client.get(USERS), f'href="{ACCOUNT_NEW}"')
        self.log_in(self.gm)
        self.assertNotContains(self.client.get(USERS), f'href="{ACCOUNT_NEW}"')

    def test_a_new_account_logs_in_and_is_audited(self):
        self.log_in(self.admin)
        response = self.post()
        self.assertRedirects(response, USERS, fetch_redirect_response=False)
        user = get_user_model().objects.get(username="rune")
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertTrue(user.check_password(NEW_PASSWORD))
        row = AuditEntry.objects.get(action="account.create")
        self.assertEqual(
            (row.actor, row.target, row.detail),
            (self.admin, "rune", {"method": "password"}),
        )
        self.assertContains(self.client.get(USERS), "The account rune is ready.")
        self.client.logout()
        self.assertTrue(self.client.login(username="rune", password=NEW_PASSWORD))

    def test_the_password_rules_of_the_wizard(self):
        self.log_in(self.admin)
        response = self.post(password1="rune", password2="rune")
        self.assertEqual(response.status_code, 400)
        response = self.post(password2="something-else-42")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(get_user_model().objects.filter(username="rune").exists())
        self.assertFalse(AuditEntry.objects.filter(action="account.create").exists())

    def test_names_taken_or_kept_for_game_accounts(self):
        self.log_in(self.admin)
        self.assertEqual(self.post(username="gm").status_code, 400)
        response = self.post(username="GA+999+zed")
        self.assertContains(
            response, "Taflor keeps that for game accounts", status_code=400
        )
