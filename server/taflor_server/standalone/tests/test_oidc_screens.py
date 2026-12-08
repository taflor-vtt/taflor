"""The screens of the OIDC login (SPEC §4.2, §11.1): the account page with connect and
disconnect, the providers and the linked logins on the Users screen, and the redirect URI to
register. Against the fake provider of ``fake_idp``."""

import os
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from taflor_server.models import AuditEntry
from taflor_server.standalone.accounts import logins, oidc, oidc_views, providers
from taflor_server.standalone.manage_users.forms import extension_field
from taflor_server.standalone.models import ExternalIdentity, InstanceSetting
from taflor_server.standalone.tests.fake_idp import ISSUER, FakeIdP
from taflor_server.standalone.tests.test_oidc import (
    CALLBACK,
    PROVIDER,
    START,
    store_provider,
)
from taflor_server.standalone.tests.test_operator import OperatorFileMixin
from taflor_server.testing.fixtures import make_game

User = get_user_model()
LOGINS = reverse("account_logins")
CONNECT = "/auth/oidc:example/connect/"
USERS = reverse("standalone_users:list")
NEW_PROVIDER = reverse("standalone_users:provider_new")


def provider_url(name="example"):
    return reverse("standalone_users:provider", args=[name])


class OidcTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        store_provider()
        self.idp = FakeIdP(self)

    def link(self, user, subject="user-1", issuer=ISSUER, provider="example"):
        return ExternalIdentity.objects.create(
            user=user, issuer=issuer, subject=subject, provider=provider
        )

    def connect(self, **authorize):
        answer = self.client.post(CONNECT)
        self.assertEqual(answer.status_code, 302, answer.content)
        return self.client.get(
            CALLBACK, self.idp.authorize(answer["Location"], **authorize)
        )


class AccountPageTests(OidcTestCase):
    def setUp(self):
        super().setUp()
        self.bert = User.objects.create_user("bert", password="a-long-password-1")
        self.client.force_login(self.bert)

    def test_the_page_offers_the_providers_not_yet_connected(self):
        page = self.client.get(LOGINS)
        self.assertContains(page, "Connect Example ID")
        self.assertContains(page, 'action="/auth/oidc:example/connect/"')
        self.assertContains(page, reverse("password_change"))
        self.link(self.bert)
        page = self.client.get(LOGINS)
        self.assertNotContains(page, "Connect Example ID")
        self.assertContains(page, "Disconnect")
        self.assertContains(self.client.get("/"), LOGINS)

    def test_a_connect_asks_the_provider_for_a_new_login(self):
        connect = self.client.post(CONNECT)["Location"]
        self.assertEqual(parse_qs(urlsplit(connect).query)["prompt"], ["login"])
        self.client.logout()
        login = self.client.get(START)["Location"]
        self.assertNotIn("prompt", parse_qs(urlsplit(login).query))

    def test_disconnect_locks_the_account_row(self):
        identity = self.link(self.bert)
        with CaptureQueriesContext(connection) as queries:
            self.client.post(reverse("account_disconnect", args=[identity.pk]))
        self.assertTrue(
            any(
                "FOR UPDATE" in query["sql"] and "auth_user" in query["sql"]
                for query in queries
            )
        )
        self.assertFalse(ExternalIdentity.objects.exists())

    def test_a_disconnect_that_lost_the_race_audits_nothing(self):
        identity = self.link(self.bert)
        may_go = logins.may_go

        def first_one_won(*args):
            # The other disconnect of the same login held the lock and deleted it.
            ExternalIdentity.objects.filter(pk=identity.pk).delete()
            return may_go(*args)

        with mock.patch.object(logins, "may_go", first_one_won):
            answer = self.client.post(reverse("account_disconnect", args=[identity.pk]))
        self.assertRedirects(answer, LOGINS, fetch_redirect_response=False)
        self.assertFalse(AuditEntry.objects.filter(action="identity.unlink").exists())

    def test_connecting_links_the_login_to_the_account(self):
        answer = self.connect(subject="bert-at-idp")
        self.assertRedirects(answer, LOGINS, fetch_redirect_response=False)
        identity = ExternalIdentity.objects.get()
        self.assertEqual((identity.user, identity.subject), (self.bert, "bert-at-idp"))
        entry = AuditEntry.objects.get(action="identity.link")
        self.assertEqual(
            (entry.actor, entry.detail), (self.bert, {"method": "oidc:example"})
        )
        # Still the same session: a connect logs nobody in.
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.bert.pk)
        # Now the login works on its own.
        self.client.logout()
        login = self.client.get(START)
        self.client.get(
            CALLBACK, self.idp.authorize(login["Location"], subject="bert-at-idp")
        )
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.bert.pk)

    def test_a_login_of_another_account_is_not_taken_over(self):
        other = User.objects.create_user("other")
        self.link(other, subject="shared")
        answer = self.connect(subject="shared")
        self.assertContains(answer, "belongs to another account", status_code=409)
        self.assertEqual(ExternalIdentity.objects.get().user, other)

    def test_a_connect_ends_in_the_session_that_started_it(self):
        answer = self.client.post(CONNECT)
        browser = self.client.cookies[oidc.COOKIE].value
        # The test client's logout drops every cookie, a browser's only the session's.
        self.client.logout()
        self.client.cookies[oidc.COOKIE] = browser
        mira = User.objects.create_user("mira")
        self.client.force_login(mira)
        answer = self.client.get(CALLBACK, self.idp.authorize(answer["Location"]))
        self.assertContains(answer, "no longer logged in", status_code=400)
        self.assertFalse(ExternalIdentity.objects.exists())

    def test_connect_is_a_post_of_a_logged_in_account(self):
        self.assertEqual(self.client.get(CONNECT).status_code, 405)
        self.client.logout()
        answer = self.client.post(CONNECT)
        self.assertRedirects(
            answer, f"/accounts/login/?next={LOGINS}", fetch_redirect_response=False
        )

    def test_disconnecting_keeps_a_way_in(self):
        identity = self.link(self.bert)
        answer = self.client.post(reverse("account_disconnect", args=[identity.pk]))
        self.assertRedirects(answer, LOGINS, fetch_redirect_response=False)
        self.assertFalse(ExternalIdentity.objects.exists())
        entry = AuditEntry.objects.get(action="identity.unlink")
        self.assertEqual(entry.detail, {"method": "oidc:example"})

        # Without a password, the only login that works stays.
        self.bert.set_unusable_password()
        self.bert.save()
        self.client.force_login(self.bert)
        identity = self.link(self.bert)
        self.assertContains(self.client.get(LOGINS), "only way to log in")
        self.client.post(reverse("account_disconnect", args=[identity.pk]))
        self.assertTrue(ExternalIdentity.objects.exists())
        # A login at a provider that is off doesn't count, and can go.
        gone = self.link(
            self.bert, subject="x", issuer="https://gone.example.org", provider="gone"
        )
        self.client.post(reverse("account_disconnect", args=[gone.pk]))
        self.assertEqual(list(ExternalIdentity.objects.all()), [identity])

    def test_nobody_disconnects_another_accounts_login(self):
        identity = self.link(User.objects.create_user("other"))
        answer = self.client.post(reverse("account_disconnect", args=[identity.pk]))
        self.assertEqual(answer.status_code, 404)
        self.assertTrue(ExternalIdentity.objects.exists())

    def test_an_account_without_password_has_no_password_link(self):
        self.bert.set_unusable_password()
        self.bert.save()
        self.client.force_login(self.bert)
        self.assertNotContains(self.client.get(LOGINS), reverse("password_change"))
        self.assertNotContains(self.client.get("/"), "Change password")

    def test_game_accounts_have_no_account_page(self):
        game = make_game(key="nordlicht")
        from taflor_server.standalone.models import GameAccount

        account = GameAccount.create_account(game, "anna", "a-long-password-1")
        self.client.force_login(
            account.user,
            backend="taflor_server.standalone.accounts.backends.GameAccountBackend",
        )
        self.assertEqual(self.client.get(LOGINS).status_code, 403)
        self.assertEqual(self.client.post(CONNECT).status_code, 403)


class ProviderScreenTests(OperatorFileMixin, OidcTestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_user("admin", is_superuser=True, is_staff=True)
        self.client.force_login(self.admin)

    def test_the_users_screen_lists_providers_and_logins(self):
        bert = User.objects.create_user("bert")
        identity = self.link(bert)
        page = self.client.get(USERS)
        self.assertContains(page, "Example ID")
        self.assertContains(page, ISSUER)
        self.assertContains(page, provider_url())
        self.assertContains(
            page, reverse("standalone_users:identity_unlink", args=[identity.pk])
        )

    def test_an_admin_removes_a_login(self):
        bert = User.objects.create_user("bert")
        identity = self.link(bert)
        answer = self.client.post(
            reverse("standalone_users:identity_unlink", args=[identity.pk])
        )
        self.assertRedirects(
            answer, f"{USERS}?unlinked=1", fetch_redirect_response=False
        )
        self.assertFalse(ExternalIdentity.objects.exists())
        entry = AuditEntry.objects.get(action="identity.unlink")
        self.assertEqual((entry.actor, entry.target), (self.admin, "bert"))

    def test_the_provider_page_shows_the_redirect_uri(self):
        InstanceSetting.objects.create(
            key="instance.public_url", value="https://table.example.org"
        )
        page = self.client.get(provider_url())
        self.assertContains(page, f'value="https://table.example.org{CALLBACK}"')
        self.assertContains(page, providers.secret_env("example"))

    def test_an_admin_adds_a_provider_and_offers_it(self):
        answer = self.client.post(
            NEW_PROVIDER,
            {
                "name": "phasesix",
                "label": "PhaseSix",
                "issuer": "https://phasesix.example.org",
                "client_id": "taflor-nordlicht",
                "scopes": "openid profile",
                "offered": "on",
            },
        )
        self.assertRedirects(
            answer, f"{provider_url('phasesix')}?saved=1", fetch_redirect_response=False
        )
        stored = InstanceSetting.objects.get(key="auth.oidc").value
        self.assertEqual(
            stored["phasesix"],
            {
                "label": "PhaseSix",
                "issuer": "https://phasesix.example.org",
                "client_id": "taflor-nordlicht",
                "scopes": ["openid", "profile"],
                "create_accounts": False,
            },
        )
        self.assertIn(
            "oidc:phasesix", InstanceSetting.objects.get(key="auth.methods").value
        )
        self.assertContains(self.client.get("/accounts/login/"), "PhaseSix")
        changes = AuditEntry.objects.filter(action="setting.change")
        self.assertEqual(
            sorted(entry.target for entry in changes), ["auth.methods", "auth.oidc"]
        )

    def test_wrong_fields_are_refused(self):
        for fields, problem in (
            ({"name": "Phase Six"}, "Lower-case"),
            ({"name": "example"}, "exists already"),
            ({"issuer": "http://id.example.org"}, "https URL"),
            ({"scopes": "profile"}, "openid is needed"),
        ):
            with self.subTest(fields=fields):
                data = {
                    "name": "other",
                    "label": "Other",
                    "issuer": "https://other.example.org",
                    "client_id": "c",
                    "scopes": "openid",
                    **fields,
                }
                self.assertContains(
                    self.client.post(NEW_PROVIDER, data), problem, status_code=400
                )
        self.assertEqual(
            list(InstanceSetting.objects.get(key="auth.oidc").value), ["example"]
        )

    def test_an_admin_changes_and_removes_a_provider(self):
        self.client.post(
            provider_url(),
            {
                **PROVIDER,
                "label": "Renamed",
                "scopes": "openid",
                "create_accounts": "on",
            },
        )
        found = providers.providers()["example"]
        self.assertEqual((found.label, found.create_accounts), ("Renamed", True))
        # Not offered any more: the box was left out.
        self.assertNotIn(
            "oidc:example", InstanceSetting.objects.get(key="auth.methods").value
        )
        answer = self.client.post(
            reverse("standalone_users:provider_delete", args=["example"])
        )
        self.assertRedirects(answer, f"{USERS}?saved=1", fetch_redirect_response=False)
        self.assertEqual(providers.providers(), {})

    def test_a_provider_of_the_file_keeps_its_fields(self):
        self.write(f"""
            [auth.oidc.locked]
            label = "From the file"
            issuer = "{ISSUER}"
            client_id = "taflor"
            client_secret = "s3cret"
        """)
        page = self.client.get(provider_url("locked"))
        self.assertContains(page, "set in taflor.toml")
        self.assertNotContains(page, "s3cret")
        self.client.post(
            provider_url("locked"),
            {
                "label": "Changed",
                "issuer": "https://x.example.org",
                "client_id": "x",
                "scopes": "openid",
                "offered": "on",
            },
        )
        found = providers.providers()["locked"]
        self.assertEqual(found.label, "From the file")
        self.assertIn(
            "oidc:locked", InstanceSetting.objects.get(key="auth.methods").value
        )
        delete = reverse("standalone_users:provider_delete", args=["locked"])
        self.assertEqual(self.client.post(delete).status_code, 404)

    def test_the_screens_are_for_admins(self):
        self.client.force_login(User.objects.create_user("bert"))
        self.assertEqual(self.client.get(provider_url()).status_code, 403)
        self.assertEqual(self.client.post(NEW_PROVIDER, {}).status_code, 403)


class ReviewMinorTests(OidcTestCase):
    def test_the_secret_is_not_in_the_providers_repr(self):
        with mock.patch.dict(
            os.environ, {providers.secret_env("example"): "s3cret-value"}
        ):
            found = providers.providers()["example"]
        self.assertEqual(found.client_secret, "s3cret-value")
        self.assertNotIn("s3cret-value", repr(found))

    def test_made_up_usernames_are_ascii(self):
        provider = providers.providers()["example"]
        for claims, name in (
            ({"preferred_username": "Jörg"}, "Jorg"),
            ({"preferred_username": "аdmin"}, "dmin"),
            ({"name": "Иван"}, "example"),
            ({"name": "Mira Kühn"}, "Mira-Kuhn"),
        ):
            with self.subTest(claims=claims):
                self.assertEqual(oidc_views.username_for(claims, provider), name)

    def test_failures_are_logged_without_the_code(self):
        login = self.client.get(START)
        query = self.idp.authorize(login["Location"])
        self.idp.fail("token", 400)
        with self.assertLogs(oidc_views.logger, "INFO") as logged:
            self.client.get(CALLBACK, query)
        self.assertIn("oidc:example: the token endpoint answered 400", logged.output[0])
        self.assertNotIn(query["code"], logged.output[0])


class ForumMethod:
    """A login method of a server extension, as ``api.registry.auth_methods`` takes it."""

    id = "pbta:forum"
    label = "the PbtA forum"

    def login_url(self, request, next="", game=None):
        return f"/x/pbta/login/?next={next}"

    def urls(self):
        from django.http import HttpResponse
        from django.urls import path

        return [
            path("login/", lambda request: HttpResponse("forum login"), name="forum")
        ]


class ExtensionMethodTests(TestCase):
    def setUp(self):
        from taflor_server import registry
        from taflor_server.tests.utils import add_extension

        cache.clear()
        self.addCleanup(cache.clear)
        add_extension(self, "pbta")
        registry.auth_methods.register(ForumMethod(), extension="pbta")
        self.admin = User.objects.create_user("admin", is_superuser=True, is_staff=True)

    def test_an_extensions_method_is_offered_once_switched_on(self):
        from taflor_server.standalone.models import Invite

        self.assertNotContains(self.client.get("/accounts/login/"), "PbtA forum")
        self.client.force_login(self.admin)
        page = self.client.get(USERS)
        self.assertContains(
            page, "the PbtA forum: a login of a server extension (pbta:forum)"
        )
        self.client.post(
            reverse("standalone_users:auth"),
            {"game_accounts": "on", extension_field("pbta:forum"): "on"},
        )
        self.assertEqual(
            InstanceSetting.objects.get(key="auth.methods").value,
            ["password", "game-account", "pbta:forum"],
        )
        self.client.logout()
        login = self.client.get("/accounts/login/?next=/g/nordlicht/")
        self.assertContains(login, "the PbtA forum")
        self.assertContains(login, "/x/pbta/login/?next=/g/nordlicht/")
        _invite, token = Invite.create(make_game(key="nordlicht"))
        self.assertContains(
            self.client.get(f"/i/{token}/"), f"/x/pbta/login/?next=/i/{token}/"
        )

    def test_saving_unchanged_methods_changes_nothing(self):
        InstanceSetting.objects.create(
            key="auth.methods", value=["password", "game-account", "pbta:forum"]
        )
        self.client.force_login(self.admin)
        self.client.post(
            reverse("standalone_users:auth"),
            {"game_accounts": "on", extension_field("pbta:forum"): "on"},
        )
        self.assertFalse(AuditEntry.objects.filter(action="setting.change").exists())

    def test_a_failed_extensions_method_is_off(self):
        from taflor_server import registry
        from taflor_server.standalone.accounts import methods

        InstanceSetting.objects.create(
            key="auth.methods", value=["password", "pbta:forum"]
        )
        self.assertEqual(
            [method.id for method in methods.enabled_methods()],
            ["password", "pbta:forum"],
        )
        registry.drop("pbta")
        self.assertEqual(
            [method.id for method in methods.enabled_methods()], ["password"]
        )

    def test_its_pages_answer_only_while_it_is_on(self):
        import sys
        import types

        from django.test import override_settings
        from django.urls import include, path

        from taflor_server.standalone.accounts import methods

        # The URLconf as the start builds it, with the method registered.
        urlconf = types.ModuleType("taflor_test_auth_urls")
        urlconf.urlpatterns = [path("auth/", include(methods._extension_patterns()))]
        sys.modules[urlconf.__name__] = urlconf
        self.addCleanup(sys.modules.pop, urlconf.__name__)
        with override_settings(ROOT_URLCONF=urlconf.__name__):
            self.assertEqual(reverse("forum"), "/auth/pbta:forum/login/")
            self.assertEqual(
                self.client.get("/auth/pbta:forum/login/").status_code, 404
            )
            InstanceSetting.objects.create(
                key="auth.methods", value=["password", "pbta:forum"]
            )
            answer = self.client.get("/auth/pbta:forum/login/")
            self.assertContains(answer, "forum login")
