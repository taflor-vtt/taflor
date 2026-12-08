"""The login methods and the OIDC login (SPEC §4.2): the providers' configuration, the method
list, the login and invite pages, and the relying party against a fake provider (``fake_idp``):
PKCE, ``state``, ``nonce``, the ID token's checks, logins, accounts made on a first login or by
an invite, the audit rows, the session index and the rate limit."""

import base64
import json
import os
import time
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase
from django.utils import timezone

from taflor_server.models import AuditEntry
from taflor_server.standalone import operator
from taflor_server.standalone.accounts import (
    limits,
    methods,
    oidc,
    oidc_views,
    providers,
)
from taflor_server.standalone.manage_users.forms import AuthMethodsForm
from taflor_server.standalone.models import (
    ExternalIdentity,
    GameAccount,
    InstanceSetting,
    Invite,
    Membership,
    UserSession,
)
from taflor_server.standalone.tests.fake_idp import (
    ISSUER,
    FakeIdP,
    rsa_key,
    unsigned_token,
)
from taflor_server.standalone.tests.test_operator import OperatorFileMixin
from taflor_server.testing.fixtures import make_game

User = get_user_model()
PROVIDER = {"label": "Example ID", "issuer": ISSUER, "client_id": "taflor"}
START = "/auth/oidc:example/start/"
CALLBACK = "/auth/oidc:example/callback/"


def store_provider(name="example", methods_on=("password", "oidc:example"), **fields):
    InstanceSetting.objects.update_or_create(
        key="auth.oidc", defaults={"value": {name: {**PROVIDER, **fields}}}
    )
    InstanceSetting.objects.update_or_create(
        key="auth.methods", defaults={"value": list(methods_on)}
    )


class ProviderConfigTests(OperatorFileMixin, TestCase):
    def test_a_stored_provider_is_filled_with_its_defaults(self):
        store_provider()
        [provider] = providers.providers().values()
        self.assertEqual(provider.method_id, "oidc:example")
        self.assertEqual(provider.scopes, ("openid", "profile", "email"))
        self.assertFalse(provider.create_accounts)
        self.assertEqual(provider.client_secret, "")
        self.assertIsNone(provider.locked)
        self.assertEqual(
            provider.discovery_url, f"{ISSUER}/.well-known/openid-configuration"
        )

    def test_wrong_providers_are_refused(self):
        for name, data, problem in (
            ("Example", PROVIDER, "no provider name"),
            ("a" * 41, PROVIDER, "no provider name"),
            ("x", {**PROVIDER, "issuer": "http://id.example.org"}, "https URL"),
            ("x", {**PROVIDER, "issuer": "https://id.example.org/?a=1"}, "https URL"),
            ("x", {**PROVIDER, "scopes": ["profile"]}, '"openid"'),
            ("x", {**PROVIDER, "scopes": ["openid", "a b"]}, "list of scopes"),
            ("x", {**PROVIDER, "create_accounts": "yes"}, "true or false"),
            ("x", {**PROVIDER, "secret": "s"}, "secret is no setting"),
            ("x", {"label": "X", "client_id": "c"}, "issuer must be text"),
        ):
            with self.subTest(name=name, problem=problem):
                with self.assertRaisesRegex(ValueError, problem):
                    providers.clean(name, data, secret_allowed=True)

    def test_a_secret_never_comes_from_the_database(self):
        with self.assertRaisesRegex(
            ValueError, "TAFLOR_AUTH_OIDC_EXAMPLE_CLIENT_SECRET"
        ):
            providers.clean(
                "example", {**PROVIDER, "client_secret": "s"}, secret_allowed=False
            )
        store_provider(client_secret="from the database")
        with self.assertLogs(providers.logger, "WARNING"):
            self.assertEqual(providers.providers(), {})

    def test_the_file_locks_its_providers_and_may_hold_the_secret(self):
        store_provider(label="From the database")
        InstanceSetting.objects.filter(key="auth.oidc").update(
            value={
                "example": {**PROVIDER, "label": "From the database"},
                "other": {**PROVIDER, "issuer": "https://other.example.org"},
            }
        )
        self.write(f"""
            [auth.oidc.example]
            label = "From the file"
            issuer = "{ISSUER}"
            client_id = "taflor"
            client_secret = "file secret"
            create_accounts = true
        """)
        found = providers.providers()
        self.assertEqual(sorted(found), ["example", "other"])
        self.assertEqual(found["example"].label, "From the file")
        self.assertEqual(found["example"].locked, "taflor.toml")
        self.assertEqual(found["example"].client_secret, "file secret")
        self.assertTrue(found["example"].create_accounts)
        self.assertIsNone(found["other"].locked)

        with mock.patch.dict(
            os.environ, {"TAFLOR_AUTH_OIDC_EXAMPLE_CLIENT_SECRET": "env secret"}
        ):
            self.assertEqual(
                providers.providers()["example"].client_secret, "env secret"
            )

    def test_a_wrong_provider_in_the_file_stops_the_start(self):
        self.write("""
            [auth.oidc.example]
            issuer = "http://id.example.org"
            client_id = "taflor"
        """)
        with self.assertRaisesRegex(ImproperlyConfigured, "https URL"):
            operator.check_at_start()


class MethodListTests(TestCase):
    def test_password_is_always_on_and_unknown_ids_are_left_out(self):
        InstanceSetting.objects.create(
            key="auth.methods", value=["game-account", "nonsense", "oidc:missing"]
        )
        self.assertEqual(
            [method.id for method in methods.enabled_methods()],
            ["password", "game-account"],
        )

    def test_a_provider_is_a_method_while_auth_methods_lists_it(self):
        store_provider(methods_on=["password"])
        self.assertEqual(methods.oidc_methods(), [])
        self.assertIsNone(methods.oidc_provider("example"))
        store_provider()
        [method] = methods.oidc_methods()
        self.assertEqual((method.id, method.label), ("oidc:example", "Example ID"))
        self.assertEqual(
            method.login_url(None, "/g/x/", invite="t"),
            f"{START}?next=%2Fg%2Fx%2F&invite=t",
        )
        self.assertEqual(
            self.client.get(START.replace("example", "other")).status_code, 404
        )

    def test_switching_game_accounts_keeps_the_providers(self):
        self.assertEqual(
            methods.switch(["password", "oidc:example"], "game-account", True),
            ["password", "oidc:example", "game-account"],
        )
        form = AuthMethodsForm(
            {"game_accounts": ""}, methods=["password", "game-account", "oidc:example"]
        )
        self.assertTrue(form.is_valid())
        self.assertEqual(form.methods(), ["password", "oidc:example"])

    def test_the_login_page_lists_the_providers(self):
        store_provider()
        page = self.client.get("/accounts/login/?next=/g/nordlicht/")
        self.assertContains(page, "Example ID")
        self.assertContains(page, f"{START}?next=%2Fg%2Fnordlicht%2F")


class FlowTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        store_provider()
        self.idp = FakeIdP(self)

    def start(self, query=""):
        answer = self.client.get(START + query)
        self.assertEqual(answer.status_code, 302, answer.content)
        return answer["Location"]

    def log_in(self, query=""):
        """Start, the provider's answer, and the callback's response."""
        return self.client.get(CALLBACK, self.idp.authorize(self.start(query)))

    def link(self, user, subject="user-1"):
        return ExternalIdentity.objects.create(
            user=user, issuer=ISSUER, subject=subject, provider="example"
        )

    def flow(self, url):
        """The flow the authorization URL ``url`` started, as the cache keeps it."""
        state = parse_qs(urlsplit(url).query)["state"][0]
        browser = self.client.cookies[oidc.COOKIE].value
        return cache.get(oidc._flow_key(browser, state))


class StartTests(FlowTestCase):
    def test_the_start_asks_for_a_code_with_pkce_state_and_nonce(self):
        InstanceSetting.objects.create(
            key="instance.public_url", value="https://table.example.org"
        )
        url = self.start("?next=/g/nordlicht/")
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.assertEqual(
            f"{parts.scheme}://{parts.netloc}{parts.path}", f"{ISSUER}/authorize"
        )
        self.assertEqual(query["response_type"], "code")
        self.assertEqual(query["client_id"], "taflor")
        self.assertEqual(query["redirect_uri"], f"https://table.example.org{CALLBACK}")
        self.assertEqual(query["scope"], "openid profile email")
        self.assertEqual(query["code_challenge_method"], "S256")
        self.assertGreaterEqual(len(query["state"]), 32)
        self.assertGreaterEqual(len(query["nonce"]), 32)
        flow = self.flow(url)
        self.assertEqual(flow["next"], "/g/nordlicht/")
        self.assertNotIn(flow["verifier"], url)

    def test_the_flow_waits_in_the_cache_without_a_session(self):
        answer = self.client.get(START)
        cookie = answer.cookies[oidc.COOKIE]
        self.assertEqual(cookie["path"], "/auth/")
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(int(cookie["max-age"]), oidc.FLOW_SECONDS)
        self.assertNotIn("sessionid", answer.cookies)
        self.assertIsNotNone(self.flow(answer["Location"]))
        # A second start keeps the browser's value.
        again = self.client.get(START)
        self.assertEqual(again.cookies[oidc.COOKIE].value, cookie.value)

    def test_a_flow_of_another_browser_is_refused(self):
        query = self.idp.authorize(self.start())
        self.client.cookies[oidc.COOKIE] = "x" * 48
        answer = self.client.get(CALLBACK, query)
        self.assertContains(answer, "already used", status_code=400)

    def test_a_foreign_next_is_dropped(self):
        self.assertEqual(
            self.flow(self.start("?next=https://evil.example.com/"))["next"], ""
        )

    def test_a_next_is_a_path_not_a_url_name(self):
        self.client.force_login(User.objects.create_user("bert"))
        # redirect() would read "logout" as a URL name.
        answer = self.client.get(START + "?next=logout")
        self.assertEqual(answer["Location"], "logout")

    def test_a_logged_in_user_goes_straight_on(self):
        self.client.force_login(User.objects.create_user("bert"))
        answer = self.client.get(START + "?next=/g/nordlicht/")
        self.assertRedirects(answer, "/g/nordlicht/", fetch_redirect_response=False)
        self.assertEqual(self.idp.requests, [])

    def test_a_discovery_with_another_issuer_is_refused_and_logged(self):
        self.idp.discovery_extra = {"issuer": "https://x.org"}
        with self.assertLogs(oidc_views.logger, "INFO") as logged:
            answer = self.client.get(START)
        self.assertContains(answer, "set up correctly", status_code=502)
        self.assertIn("names the issuer 'https://x.org'", logged.output[0])

    def test_a_provider_that_is_down_is_asked_again_after_a_while(self):
        self.idp.fail("discovery", 503)
        for _ in range(3):
            self.assertContains(self.client.get(START), "be reached", status_code=502)
        self.assertEqual(self.idp.hits("discovery"), 1)
        self.idp.fail("discovery", None)
        # As if FAILED_SECONDS passed.
        cache.delete(oidc._cache_key("discovery-failed", ISSUER))
        self.assertEqual(self.client.get(START).status_code, 302)
        self.assertEqual(self.idp.hits("discovery"), 2)

    def test_game_accounts_never_reach_the_oidc_pages(self):
        game = make_game(key="nordlicht")
        account = GameAccount.create_account(game, "anna", "a-long-password-1")
        self.client.force_login(
            account.user,
            backend="taflor_server.standalone.accounts.backends.GameAccountBackend",
        )
        self.assertEqual(self.client.get(START).status_code, 403)


class LoginTests(FlowTestCase):
    def test_a_linked_user_logs_in(self):
        bert = User.objects.create_user("bert")
        self.link(bert)
        answer = self.log_in("?next=/g/nordlicht/")
        self.assertRedirects(answer, "/g/nordlicht/", fetch_redirect_response=False)
        self.assertEqual(int(self.client.session["_auth_user_id"]), bert.pk)
        identity = ExternalIdentity.objects.get(user=bert)
        self.assertIsNotNone(identity.last_login_at)
        self.assertTrue(
            UserSession.objects.filter(
                user=bert, session_key=self.client.session.session_key
            ).exists()
        )
        entry = AuditEntry.objects.get(action="login")
        self.assertEqual(
            (entry.actor, entry.detail), (bert, {"method": "oidc:example"})
        )
        # The page the session loads its user through afterwards.
        self.assertEqual(self.client.get("/").wsgi_request.user, bert)

    def test_the_code_goes_with_its_verifier_and_without_a_secret(self):
        self.link(User.objects.create_user("bert"))
        self.log_in()
        [(method, url, headers, form)] = [
            r for r in self.idp.requests if r[0] == "POST"
        ]
        self.assertEqual(url, f"{ISSUER}/token")
        self.assertNotIn("Authorization", headers)
        self.assertEqual(form["grant_type"], "authorization_code")
        self.assertIn("code_verifier", form)

    def test_a_confidential_client_sends_its_secret(self):
        with mock.patch.dict(
            os.environ, {"TAFLOR_AUTH_OIDC_EXAMPLE_CLIENT_SECRET": "s3cret:x"}
        ):
            self.idp.client_secret = "s3cret%3Ax"
            bert = User.objects.create_user("bert")
            self.link(bert)
            answer = self.log_in()
        self.assertEqual(answer.status_code, 302, answer.content)
        self.assertEqual(int(self.client.session["_auth_user_id"]), bert.pk)

    def test_an_unknown_login_makes_no_account_by_default(self):
        User.objects.create_user("bert", email="bert@example.org")
        self.idp.claims = {"email": "bert@example.org", "email_verified": True}
        answer = self.log_in()
        self.assertContains(answer, "No account here belongs", status_code=403)
        self.assertEqual(User.objects.count(), 1)
        self.assertFalse(ExternalIdentity.objects.exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_a_first_login_makes_an_account_when_the_provider_allows_it(self):
        store_provider(create_accounts=True)
        User.objects.create_user("Mira", email="mira@example.org")
        self.idp.claims = {
            "preferred_username": "mira",
            "email": "mira@example.org",
            "email_verified": True,
        }
        answer = self.log_in()
        self.assertEqual(answer.status_code, 302)
        identity = ExternalIdentity.objects.select_related("user").get()
        # Never linked to the account with the same address: a new one, its own name.
        self.assertEqual(identity.user.username, "mira-2")
        self.assertEqual(identity.user.email, "mira@example.org")
        self.assertFalse(identity.user.has_usable_password())
        self.assertEqual((identity.issuer, identity.subject), (ISSUER, "user-1"))
        created = AuditEntry.objects.get(action="account.create")
        self.assertEqual(created.detail, {"method": "oidc:example"})
        # The second login finds it.
        self.client.logout()
        self.log_in()
        self.assertEqual(User.objects.count(), 2)

    def test_an_address_the_provider_doesnt_vouch_for_is_not_kept(self):
        store_provider(create_accounts=True)
        self.idp.claims = {"name": "Ga+1+anna", "email": "x@example.org"}
        self.log_in()
        user = ExternalIdentity.objects.get().user
        self.assertEqual(user.email, "")
        # No "+", so it never reads as a game account's synthesized name.
        self.assertEqual(user.username, "Ga-1-anna")

    def test_a_game_account_or_inactive_user_never_logs_in(self):
        game = make_game(key="nordlicht")
        account = GameAccount.create_account(game, "anna", "a-long-password-1")
        self.link(account.user)
        self.assertEqual(self.log_in().status_code, 403)
        ExternalIdentity.objects.all().delete()
        self.link(User.objects.create_user("gone", is_active=False))
        self.assertEqual(self.log_in().status_code, 403)
        self.assertNotIn("_auth_user_id", self.client.session)


class InviteTests(FlowTestCase):
    def setUp(self):
        super().setUp()
        self.game = make_game(key="nordlicht", name="Nordlicht")
        self.invite, self.token = Invite.create(self.game)

    def test_the_invite_page_offers_the_providers(self):
        page = self.client.get(f"/i/{self.token}/")
        self.assertContains(page, "Example ID")
        self.assertContains(page, f"{START}?invite={self.token}")

    def test_an_invite_makes_the_account_and_joins(self):
        self.idp.claims = {"preferred_username": "mira"}
        answer = self.log_in(f"?invite={self.token}")
        self.assertRedirects(answer, "/g/nordlicht/", fetch_redirect_response=False)
        member = Membership.objects.select_related("user").get(game=self.game)
        self.assertEqual(member.user.username, "mira")
        self.invite.refresh_from_db()
        self.assertEqual(self.invite.uses, 1)

    def test_a_linked_user_joins_through_the_invite(self):
        bert = User.objects.create_user("bert")
        self.link(bert)
        self.log_in(f"?invite={self.token}")
        self.assertTrue(Membership.objects.filter(game=self.game, user=bert).exists())

    def test_an_invite_that_stopped_working_makes_nothing(self):
        url = self.start(f"?invite={self.token}")
        Invite.objects.filter(pk=self.invite.pk).update(revoked_at=timezone.now())
        answer = self.client.get(CALLBACK, self.idp.authorize(url))
        self.assertEqual(answer.status_code, 404)
        self.assertFalse(User.objects.exists())
        self.assertEqual(self.client.get(START + "?invite=nonsense").status_code, 404)


class TokenCheckTests(FlowTestCase):
    def setUp(self):
        super().setUp()
        self.bert = User.objects.create_user("bert")
        self.link(self.bert)

    def assertRefused(self, answer, text="didn"):
        self.assertEqual(answer.status_code, 400, answer.content)
        self.assertContains(answer, text, status_code=400)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_a_flow_works_once(self):
        query = self.idp.authorize(self.start())
        self.assertEqual(self.client.get(CALLBACK, query).status_code, 302)
        browser = self.client.cookies[oidc.COOKIE].value
        self.client.logout()
        self.client.cookies[oidc.COOKIE] = browser
        with self.assertLogs(oidc_views.logger, "INFO") as logged:
            self.assertRefused(self.client.get(CALLBACK, query), "already used")
        self.assertIn("no flow for this state", logged.output[0])
        self.assertRefused(
            self.client.get(CALLBACK, {"code": "x", "state": "made-up"}), "already used"
        )

    def test_wrong_claims_are_refused(self):
        now = int(time.time())
        for claims in (
            {"iss": "https://other.example.org"},
            {"aud": "someone-else"},
            {"aud": ["taflor", "other"]},
            {"aud": ["taflor", "other"], "azp": "other"},
            {"azp": "other"},
            {"exp": now - 120},
            {"iat": now + 600},
            {"nonce": "a-replayed-nonce"},
            {"sub": ""},
        ):
            with self.subTest(claims=claims):
                self.idp.claims = claims
                self.assertRefused(self.log_in(), "checks")

    def test_two_audiences_pass_with_the_authorized_party(self):
        self.idp.claims = {"aud": ["taflor", "other"], "azp": "taflor"}
        self.assertEqual(self.log_in().status_code, 302)

    def test_a_token_signed_with_another_key_is_refused(self):
        self.idp.sign_with = rsa_key("key-1")
        self.assertRefused(self.log_in(), "checks")

    def test_an_unsigned_token_is_refused(self):
        url = self.start()
        flow = self.flow(url)
        provider = methods.oidc_provider("example")
        token = unsigned_token(
            {
                "iss": ISSUER,
                "sub": "user-1",
                "aud": "taflor",
                "exp": int(time.time()) + 60,
                "iat": int(time.time()),
                "nonce": flow["nonce"],
            }
        )
        with self.assertRaises(oidc.OidcError):
            oidc.check_id_token(
                provider, oidc.discovery(provider), token, flow["nonce"]
            )
        self.assertTrue(url)

    def test_rotated_keys_are_fetched_again(self):
        self.log_in()
        self.client.logout()
        self.idp.rotate()
        self.assertEqual(self.log_in().status_code, 302)
        self.assertEqual(self.idp.hits("jwks"), 2)

    def test_keys_that_dont_import_are_not_kept(self):
        # A JSON document without keys.
        self.idp.discovery_extra = {"jwks_uri": self.idp.url("discovery")}
        self.assertContains(self.log_in(), "set up correctly", status_code=400)
        self.assertIsNone(cache.get(oidc._cache_key("jwks", ISSUER)))

    def test_a_refused_code_counts_and_too_many_failures_wait(self):
        self.idp.fail("token", 400)
        for _ in range(limits.FAILURES):
            self.assertRefused(self.log_in(), "accept")
        self.idp.fail("token", None)
        answer = self.client.get(CALLBACK, {"code": "x", "state": "y"})
        self.assertEqual(answer.status_code, 429)
        self.assertEqual(self.client.get(START).status_code, 429)

    def test_a_provider_that_says_no_or_is_down_doesnt_count(self):
        query = self.idp.authorize(self.start())
        answer = self.client.get(
            CALLBACK, {"error": "access_denied", "state": query["state"]}
        )
        self.assertRefused(answer, "log you in")
        self.idp.fail("token", 503)
        for _ in range(limits.FAILURES + 1):
            self.assertRefused(self.log_in(), "be reached")
        self.assertFalse(limits.blocked(self.client.get(START).wsgi_request, None))


class IdTokenHeaderTests(TestCase):
    def test_a_header_that_isnt_json_has_no_key_id(self):
        self.assertIsNone(oidc._key_id("not-a-token"))
        header = base64.urlsafe_b64encode(json.dumps({"kid": 5}).encode()).decode()
        self.assertIsNone(oidc._key_id(header + ".x.y"))
