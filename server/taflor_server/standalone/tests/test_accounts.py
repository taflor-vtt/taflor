"""Game accounts and login (SPEC §4.1, §4.2): the backends, the per-game
login, the password change, the allow-list middleware, the socket check and
the login rate limits."""

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth import authenticate, get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext

from taflor_server.host import get_host
from taflor_server.models import Table
from taflor_server.standalone.accounts import limits
from taflor_server.standalone.accounts.middleware import (
    GameAccountSocketMiddleware,
    path_allowed,
)
from taflor_server.standalone.models import GameAccount, InstanceSetting
from taflor_server.testing.fixtures import make_game

User = get_user_model()
PASSWORD = "a-long-password-1"
GAME_BACKEND = "taflor_server.standalone.accounts.backends.GameAccountBackend"


def make_world(target):
    """Two games with a table each, the game account anna of the first and
    the instance account bert."""
    target.game = make_game(key="nordlicht", name="Nordlicht")
    target.other_game = make_game(key="suedwind", name="Südwind")
    target.table = Table.objects.create(game=target.game, name="Hafen")
    target.other_table = Table.objects.create(game=target.other_game, name="Wüste")
    target.account = GameAccount.create_account(target.game, "anna", PASSWORD)
    target.member = User.objects.create_user("bert", password=PASSWORD)


class AccountTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        make_world(cls)

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def login_page(self, game=None):
        return f"/g/{(game or self.game).key}/login/"

    def log_in(self, username="anna", password=PASSWORD, game=None, **extra):
        return self.client.post(
            self.login_page(game), {"username": username, "password": password}, **extra
        )


class BackendTests(AccountTestCase):
    def test_a_game_account_logs_in_only_with_its_game(self):
        user = self.account.user
        self.assertEqual(
            authenticate(None, game=self.game, username="anna", password=PASSWORD), user
        )
        # The name folds as the account lookup does.
        self.assertEqual(
            authenticate(None, game=self.game, username="ANNA", password=PASSWORD), user
        )
        for game, name, password in [
            (self.other_game, "anna", PASSWORD),
            (self.game, "anna", "wrong"),
            (self.game, "nobody", PASSWORD),
        ]:
            with self.subTest(game=game.key, name=name):
                self.assertIsNone(
                    authenticate(None, game=game, username=name, password=password)
                )

    def test_the_password_login_refuses_game_accounts(self):
        # review-M1-1: ModelBackend took the synthesized name.
        self.assertTrue(self.account.user.username.startswith("ga+"))
        self.assertIsNone(
            authenticate(None, username=self.account.user.username, password=PASSWORD)
        )
        self.assertEqual(
            authenticate(None, username="bert", password=PASSWORD), self.member
        )
        response = self.client.post(
            "/accounts/login/",
            {"username": self.account.user.username, "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_an_instance_account_never_logs_in_on_a_game_page(self):
        User.objects.create_user("anna", password="another-long-password-2")
        self.assertIsNone(
            authenticate(
                None,
                game=self.game,
                username="anna",
                password="another-long-password-2",
            )
        )

    def test_a_game_account_made_staff_is_refused(self):
        User.objects.filter(pk=self.account.user_id).update(is_staff=True)
        self.assertIsNone(
            authenticate(None, game=self.game, username="anna", password=PASSWORD)
        )

    def test_the_password_validators_run(self):
        # review-M1-1: create_account didn't run them.
        for password in ["short", "12345678901", "password123"]:
            with self.subTest(password=password):
                with self.assertRaises(ValidationError) as refused:
                    GameAccount.create_account(self.game, "cara", password)
                self.assertIn("password", refused.exception.message_dict)
        self.assertFalse(GameAccount.objects.filter(username="cara").exists())
        with self.assertRaises(ValidationError):
            self.account.set_password("short")
        self.account.set_password("a-new-long-password-2")
        self.account.user.refresh_from_db()
        self.assertTrue(self.account.user.check_password("a-new-long-password-2"))


class LoginPageTests(AccountTestCase):
    def test_login_lands_on_the_game_page(self):
        self.assertContains(self.client.get(self.login_page()), "Nordlicht")
        response = self.log_in()
        self.assertRedirects(response, "/g/nordlicht/", fetch_redirect_response=False)
        self.assertEqual(
            int(self.client.session["_auth_user_id"]), self.account.user_id
        )
        self.assertEqual(self.client.session["_auth_user_backend"], GAME_BACKEND)

    def test_next_is_kept_when_it_is_on_this_site(self):
        response = self.client.post(
            self.login_page() + f"?next=/{self.table.pk}/",
            {"username": "anna", "password": PASSWORD},
        )
        self.assertRedirects(
            response, f"/{self.table.pk}/", fetch_redirect_response=False
        )
        self.client.logout()
        response = self.client.post(
            self.login_page(),
            {"username": "anna", "password": PASSWORD, "next": "https://evil.example/"},
        )
        self.assertRedirects(response, "/g/nordlicht/", fetch_redirect_response=False)

    def test_a_wrong_password_or_game_is_refused(self):
        response = self.log_in(password="wrong")
        self.assertContains(response, "match an account of this game")
        self.assertContains(self.log_in(game=self.other_game), "match an account")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(self.client.get("/g/nowhere/login/").status_code, 404)

    def test_switched_off_with_the_method(self):
        InstanceSetting.objects.create(key="auth.methods", value=["password"])
        self.assertEqual(self.client.get(self.login_page()).status_code, 404)

    def test_the_full_account_login_page_renders(self):
        response = self.client.get("/accounts/login/")
        self.assertContains(response, 'name="username"')
        response = self.client.post(
            "/accounts/login/", {"username": "bert", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 302)


class PasswordChangeTests(AccountTestCase):
    def test_a_game_account_changes_its_password(self):
        self.client.force_login(self.account.user, backend=GAME_BACKEND)
        page = "/g/nordlicht/password/"
        self.assertEqual(self.client.get(page).status_code, 200)
        response = self.client.post(
            page,
            {
                "old_password": PASSWORD,
                "new_password1": "short",
                "new_password2": "short",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("new_password2", response.context["form"].errors)
        response = self.client.post(
            page,
            {
                "old_password": PASSWORD,
                "new_password1": "a-new-long-password-2",
                "new_password2": "a-new-long-password-2",
            },
        )
        self.assertRedirects(response, "/g/nordlicht/", fetch_redirect_response=False)
        # Still logged in.
        self.assertEqual(
            int(self.client.session["_auth_user_id"]), self.account.user_id
        )
        self.account.user.refresh_from_db()
        self.assertTrue(self.account.user.check_password("a-new-long-password-2"))

    def test_only_on_its_own_game(self):
        self.client.force_login(self.member)
        self.assertEqual(self.client.get("/g/nordlicht/password/").status_code, 404)
        self.client.logout()
        response = self.client.get("/g/nordlicht/password/")
        self.assertEqual(response.status_code, 302)


class AllowListTests(AccountTestCase):
    """SPEC §4.1: every entry of the allow-list, and a refusal for the rest."""

    def test_the_paths_a_game_account_may_request(self):
        account = self.account
        allowed = [
            "/static/table/css/base.css",
            "/media/table/1/map.png",
            "/plugins/dice/1.0.0/index.js",
            "/plugins/g/nordlicht/dice/1.0.0/index.js",
            # A sheet's frame page: the player's sheet opens in it.
            "/plugin-frames/pbta/1.0.0/frames/sheet.html",
            "/accounts/logout/",
            "/favicon.ico",
            "/g/nordlicht/",
            "/g/nordlicht/tables/new/",
            "/g/nordlicht/password/",
            "/g/suedwind/login/",
            "/i/some-token/",
            f"/{self.table.pk}/",
            f"/{self.table.pk}/dice-log/",
            f"/{self.table.pk}/upload/",
            f"/api/v2/tables/{self.table.pk}/library/fake/",
            f"/api/v3/tables/{self.table.pk}/whatever/",
            "/api/v2/games/nordlicht/members/",
            "/dice-preferences/",
            "/preferences/",
            "/csp-report/",
        ]
        refused = [
            "/",
            "/admin/",
            "/admin/auth/user/",
            "/healthz",
            "/accounts/login/",
            "/accounts/password_change/",
            "/plugins/g/suedwind/dice/1.0.0/index.js",
            # Only the frame route itself: no game, no other path under it.
            "/plugin-frames/",
            "/plugin-frames/pbta/",
            "/plugin-frames/g/suedwind/pbta/1.0.0/sheet.html",
            "/g/suedwind/",
            "/g/suedwind/password/",
            "/games/new/",
            "/setup/",
            f"/{self.other_table.pk}/",
            f"/{self.other_table.pk}/dice-log/",
            f"/api/v2/tables/{self.other_table.pk}/library/fake/",
            "/api/v2/games/suedwind/members/",
            "/api/v2/other/",
            "/99999/",
            "/nowhere/",
        ]
        for path in allowed:
            with self.subTest(path=path):
                self.assertTrue(path_allowed(account, path))
        for path in refused:
            with self.subTest(path=path):
                self.assertFalse(path_allowed(account, path))

    def test_the_middleware_refuses_with_403(self):
        self.client.force_login(self.account.user, backend=GAME_BACKEND)
        for path in ["/admin/", f"/{self.other_table.pk}/", "/g/suedwind/"]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 403)
        # The home page sends it to its game.
        self.assertRedirects(
            self.client.get("/"), "/g/nordlicht/", fetch_redirect_response=False
        )
        # A frame page passes the middleware: the frame view answers, with 404 for a plugin
        # that isn't installed, as for everyone.
        response = self.client.get("/plugin-frames/pbta/1.0.0/frames/sheet.html")
        self.assertEqual(response.status_code, 404)
        # Its own table is the host's to decide, and the logout works.
        host = get_host()
        host.seat(self.table, self.account.user, "player")
        self.addCleanup(host.reset)
        self.assertEqual(self.client.get(f"/{self.table.pk}/").status_code, 200)
        self.assertEqual(self.client.post("/accounts/logout/").status_code, 302)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_instance_accounts_and_visitors_pass(self):
        self.assertNotEqual(self.client.get("/admin/").status_code, 403)
        self.client.force_login(self.member)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get("/g/suedwind/login/")
        self.assertEqual(response.status_code, 200)
        # An instance account costs no game account lookup.
        self.assertFalse(
            [q for q in queries if "taflor_standalone_gameaccount" in q["sql"]]
        )


class SocketTests(TransactionTestCase):
    """A ``TransactionTestCase``: the check runs in ``database_sync_to_async``,
    which closes the connection a ``TestCase`` holds its transaction on."""

    def setUp(self):
        make_world(self)

    def connect(self, user, table):
        """The first messages of ``user``'s socket to ``table`` through the
        middleware, with a stand-in consumer."""
        sent = []

        async def consumer(scope, receive, send):
            await receive()
            await send({"type": "websocket.accept"})

        async def run():
            middleware = GameAccountSocketMiddleware(consumer)
            scope = {
                "type": "websocket",
                "path": f"/ws/table/{table.pk}/",
                "user": user,
            }
            messages = [{"type": "websocket.connect"}]

            async def receive():
                return messages.pop(0)

            async def send(message):
                sent.append(message)

            await middleware(scope, receive, send)

        async_to_sync(run)()
        return sent

    def test_a_game_account_reaches_only_its_games_tables(self):
        accept = {"type": "websocket.accept"}
        self.assertEqual(self.connect(self.account.user, self.table), [accept])
        self.assertEqual(
            self.connect(self.account.user, self.other_table),
            [accept, {"type": "websocket.close", "code": 4403}],
        )
        self.assertEqual(self.connect(self.member, self.other_table), [accept])

    @override_settings(ALLOWED_HOSTS=["testserver"])
    def test_the_standalone_application_runs_the_check(self):
        from taflor_server.standalone.asgi import application

        # The host would let it in; only the middleware keeps it out.
        host = get_host()
        host.seat(self.other_table, self.account.user, "player")
        self.addCleanup(host.reset)
        self.client.force_login(self.account.user, backend=GAME_BACKEND)
        cookie = f"sessionid={self.client.cookies['sessionid'].value}".encode()

        async def first_message():
            socket = WebsocketCommunicator(
                application,
                f"/ws/table/{self.other_table.pk}/",
                headers=[(b"cookie", cookie), (b"origin", b"http://testserver")],
            )
            connected, _ = await socket.connect()
            message = await socket.receive_output()
            await socket.disconnect()
            return connected, message

        connected, message = async_to_sync(first_message)()
        self.assertTrue(connected)
        self.assertEqual(message, {"type": "websocket.close", "code": 4403})


class RateLimitTests(AccountTestCase):
    def test_the_tenth_try_from_one_address_is_refused(self):
        for _ in range(limits.FAILURES):
            self.assertContains(self.log_in(password="wrong"), "match an account")
        # Even the right password waits now.
        response = self.log_in()
        self.assertContains(response, "Too many wrong passwords")
        self.assertNotIn("_auth_user_id", self.client.session)
        # Another address isn't held up, for another name (anna's waits).
        GameAccount.create_account(self.game, "cara", PASSWORD)
        response = self.log_in("cara", REMOTE_ADDR="10.0.0.2")
        self.assertEqual(response.status_code, 302)
        self.assertContains(
            self.log_in(REMOTE_ADDR="10.0.0.3"), "Too many wrong passwords"
        )

    def test_the_tenth_try_for_one_name_is_refused_from_anywhere(self):
        for number in range(limits.FAILURES):
            self.log_in(password="wrong", REMOTE_ADDR=f"10.0.1.{number}")
        response = self.log_in(REMOTE_ADDR="10.0.2.1")
        self.assertContains(response, "Too many wrong passwords")
        # The same name in another game is another account.
        GameAccount.create_account(self.other_game, "anna", PASSWORD)
        response = self.log_in(game=self.other_game, REMOTE_ADDR="10.0.2.1")
        self.assertEqual(response.status_code, 302)

    def test_the_password_login_is_limited_too(self):
        for _ in range(limits.FAILURES):
            self.client.post("/accounts/login/", {"username": "bert", "password": "x"})
        response = self.client.post(
            "/accounts/login/", {"username": "bert", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertIsNone(authenticate(None, username="bert", password="x"))


BEHIND_PROXY = {"SECURE_PROXY_SSL_HEADER": ("HTTP_X_FORWARDED_PROTO", "https")}


class ProxyRateLimitTests(AccountTestCase):
    """review-M1-4: behind a proxy, a request from an address
    ``TABLE_TRUSTED_PROXIES`` doesn't name has the proxy's address, the same
    for every browser."""

    def assert_only_per_name(self):
        # Nine wrong tries for made-up names from the proxy's address ...
        for number in range(limits.FAILURES):
            self.log_in(f"nobody{number}", "wrong")
        # ... don't stop anyone else.
        self.assertEqual(self.log_in().status_code, 302)
        self.client.logout()
        response = self.client.post(
            "/accounts/login/", {"username": "bert", "password": PASSWORD}
        )
        self.assertEqual(response.status_code, 302)
        # The tenth try for one name is still refused.
        self.client.logout()
        for _ in range(limits.FAILURES):
            self.log_in(password="wrong")
        self.assertContains(self.log_in(), "Too many wrong passwords")

    @override_settings(**BEHIND_PROXY, TABLE_TRUSTED_PROXIES=[])
    def test_unset_trusted_proxies_count_per_name_only(self):
        self.assert_only_per_name()

    @override_settings(**BEHIND_PROXY, TABLE_TRUSTED_PROXIES=["172.18.0.1"])
    def test_a_wrong_gateway_counts_per_name_only(self):
        # The proxy reaches Taflor from 172.19.0.1, not the named 172.18.0.1.
        self.client.defaults["REMOTE_ADDR"] = "172.19.0.1"
        self.assert_only_per_name()

    @override_settings(**BEHIND_PROXY, TABLE_TRUSTED_PROXIES=["172.19.0.1"])
    def test_a_named_proxy_passes_the_browsers_address_on(self):
        proxy = {"REMOTE_ADDR": "172.19.0.1"}
        for number in range(limits.FAILURES):
            self.log_in(
                f"nobody{number}", "wrong", HTTP_X_FORWARDED_FOR="203.0.113.5", **proxy
            )
        # That browser waits, others don't.
        response = self.log_in(HTTP_X_FORWARDED_FOR="203.0.113.5", **proxy)
        self.assertContains(response, "Too many wrong passwords")
        response = self.log_in(HTTP_X_FORWARDED_FOR="203.0.113.6", **proxy)
        self.assertEqual(response.status_code, 302)

    def test_without_a_proxy_the_address_counts(self):
        request = self.client.get("/").wsgi_request
        self.assertTrue(limits.address_tells_client_apart(request))


class RenameTests(AccountTestCase):
    """review-M1-4: a game account's user keeps its synthesized name, so the
    ``ga+`` checks can't be escaped by a rename in the admin."""

    def test_a_game_accounts_user_keeps_its_name(self):
        user = self.account.user
        synthesized = user.username
        user.username = "free-anna"
        user.save()
        user.refresh_from_db()
        self.assertEqual(user.username, synthesized)
        self.assertIsNone(authenticate(None, username="free-anna", password=PASSWORD))
        # Other users rename as before; a login costs no lookup.
        self.member.username = "berta"
        self.member.save()
        self.member.refresh_from_db()
        self.assertEqual(self.member.username, "berta")
        with self.assertNumQueries(1):
            user.save(update_fields=["last_login"])
