"""The management UI on the standalone host, per role (SPEC §11.1, §11.3): who opens which
screen, the audit log a GM sees, the strict policy on every page and the setup wizard's."""

import os
import re
from datetime import date, timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from taflor_server.manage import plugin_errors, sections
from taflor_server.manage.access import access_of
from taflor_server.manage.forms import DateInput
from taflor_server.models import AuditEntry
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld
from taflor_server.standalone.tests.test_setup import SetupTestCase

DASHBOARD = reverse("manage:dashboard")
AUDIT = reverse("manage:audit")
HEALTH = reverse("manage:health")
INDEX = reverse("manage:index")
STYLEGUIDE = reverse("manage:styleguide")
EVERY_URL = (INDEX, DASHBOARD, HEALTH, AUDIT)


class StrictPolicyMixin:
    def assert_strict(self, response):
        policy = response["Content-Security-Policy"]
        self.assertIn("default-src 'none'", policy)
        self.assertIn("script-src 'self'", policy)
        self.assertIn("frame-src 'none'", policy)
        self.assertNotIn("unsafe-inline", policy)
        self.assertNotIn("unsafe-eval", policy)
        self.assertNotIn("plugin-frames", policy)
        self.assertNotIn("Content-Security-Policy-Report-Only", response)
        # A WSGI server takes only str names.
        for name, _ in response.items():
            self.assertIs(type(name), str, name)


@override_settings(TABLE_HOST=HOST)
class AccessTests(StrictPolicyMixin, StandaloneWorld, TestCase):
    def test_anonymous_visitors_log_in_first(self):
        for url in EVERY_URL:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith("/accounts/login/"))

    def test_players_viewers_and_strangers_are_refused(self):
        for user in (self.player, self.viewer, self.stranger):
            self.log_in(user)
            for url in EVERY_URL:
                with self.subTest(user=user.username, url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 403)
                    self.assert_strict(response)

    def test_a_game_account_is_refused(self):
        self.log_in(self.account.user)
        self.assertNotEqual(self.client.get(AUDIT).status_code, 200)

    def test_an_admin_opens_every_screen(self):
        self.log_in(self.admin)
        # /manage/ opens the first tab, Games, for an admin too.
        self.assertRedirects(self.client.get(INDEX), reverse("manage:games"))
        for url in (DASHBOARD, HEALTH, AUDIT):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assert_strict(response)

    def test_the_tabs_games_first_and_status_last(self):
        self.log_in(self.admin)
        nav = self.client.get(AUDIT).content.decode()
        nav = nav[nav.index('class="ui-nav manage-nav"') : nav.index("</nav>")]
        titles = re.findall(r'<a href="[^"]+"[^>]*>([^<]+)', nav)
        self.assertEqual(titles[0], "Games")
        # Status is last: after the audit log and the screens the standalone host adds.
        self.assertEqual(titles[-2:], ["Audit log", "Status"])
        self.assertIn("Users", titles)
        self.assertIn("Server extensions", titles)
        self.assertNotIn("Dashboard", titles)
        self.assertContains(self.client.get(DASHBOARD), "<h1>Status</h1>", html=True)
        with translation.override("de"):
            self.assertEqual(
                str(sections.visible(access_of(self.admin))[-1].title), "Status"
            )
            self.assertEqual(
                str(sections.visible(access_of(self.admin))[0].title), "Spiele"
            )

    def test_the_tabs_of_a_gm(self):
        self.log_in(self.gm)
        keys = [section.key for section in sections.visible(access_of(self.gm))]
        self.assertEqual(keys, ["games", "plugins", "systems", "users", "audit"])

    def test_the_manage_instance_permission_is_an_admin(self):
        from django.contrib.auth.models import Permission

        self.stranger.user_permissions.add(
            Permission.objects.get(codename="manage_instance")
        )
        self.log_in(self.stranger)
        self.assertEqual(self.client.get(DASHBOARD).status_code, 200)

    def test_a_gm_opens_the_plugins_games_users_and_audit_log_only(self):
        self.log_in(self.gm)
        # The first screen a GM sees is their games, the first tab.
        self.assertRedirects(self.client.get(INDEX), reverse("manage:games"))
        self.assertEqual(self.client.get(reverse("manage:games")).status_code, 200)
        self.assertEqual(self.client.get(AUDIT).status_code, 200)
        for url in (DASHBOARD, HEALTH):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        nav = self.client.get(AUDIT).content.decode()
        self.assertNotIn(DASHBOARD, nav)

    def test_the_screens_only_read(self):
        self.log_in(self.admin)
        for url in EVERY_URL:
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url).status_code, 405)

    def test_no_table_client_and_no_plugin_on_the_pages(self):
        self.log_in(self.admin)
        for url in (DASHBOARD, AUDIT):
            with self.subTest(url=url):
                page = self.client.get(url).content.decode()
                sources = re.findall(r'(?:src|href)="([^"?]+)', page)
                assets = [s for s in sources if s.endswith((".js", ".css"))]
                # The design system's shell (taflor_ui) and the management UI's own files.
                self.assertEqual(
                    sorted(assets),
                    [
                        "/static/taflor_manage/manage.css",
                        "/static/taflor_manage/vendor/htmx-2.0.11.min.js",
                        "/static/taflor_ui/ui.css",
                        "/static/taflor_ui/ui.js",
                    ],
                )
                self.assertNotIn("<style", page)
                self.assertNotIn("style=", page)
                self.assertNotRegex(page, r"<script(?![^>]*\bsrc=)")


@override_settings(TABLE_HOST=HOST)
class AuditTests(StandaloneWorld, TestCase):
    def log_in(self, user):
        # Without the login's own audit row: these tests count the rows they made.
        super().log_in(user)
        AuditEntry.objects.filter(action="login").exclude(pk=self.login.pk).delete()

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        now = timezone.now()
        cls.own = AuditEntry.objects.create(
            action="plugin.enable",
            target="lantern@1.2.0",
            game=cls.game,
            actor=cls.gm,
            actor_name="gm",
            at=now - timedelta(days=1),
        )
        cls.other = AuditEntry.objects.create(
            action="plugin.install",
            target="secret-plugin@0.1.0",
            game=cls.other_game,
            actor=cls.other_gm,
            actor_name="other-gm",
            sha256="a" * 64,
            at=now - timedelta(days=10),
        )
        cls.login = AuditEntry.objects.create(
            action="login", target="admin", actor_name="admin", at=now
        )

    def rows(self, **query):
        response = self.client.get(AUDIT, query)
        self.assertEqual(response.status_code, 200)
        return list(response.context["page"].object_list)

    def test_an_admin_sees_every_row(self):
        self.log_in(self.admin)
        self.assertEqual(self.rows(), [self.login, self.own, self.other])
        self.assertContains(self.client.get(AUDIT), "a" * 64)

    def test_a_gm_sees_the_rows_of_their_own_games_only(self):
        self.log_in(self.gm)
        self.assertEqual(self.rows(), [self.own])
        page = self.client.get(AUDIT).content.decode()
        self.assertNotIn("secret-plugin", page)
        self.assertNotIn("Südwind", page)
        self.assertNotIn("plugin.install", page)
        # Asking for another game's rows finds nothing: the game isn't a choice.
        self.assertEqual(self.rows(game=self.other_game.pk), [])
        self.assertEqual(self.rows(action="plugin.install"), [])
        self.assertEqual(self.rows(actor="other"), [])

    def test_the_other_gm_sees_their_game(self):
        self.log_in(self.other_gm)
        self.assertEqual(self.rows(), [self.other])

    def test_filters(self):
        self.log_in(self.admin)
        today = timezone.localdate()
        self.assertEqual(self.rows(action="login"), [self.login])
        self.assertEqual(self.rows(actor="OTHER"), [self.other])
        self.assertEqual(self.rows(game=self.game.pk), [self.own])
        self.assertEqual(
            self.rows(since=(today - timedelta(days=2)).isoformat()),
            [self.login, self.own],
        )
        self.assertEqual(
            self.rows(until=(today - timedelta(days=5)).isoformat()), [self.other]
        )
        self.assertEqual(
            self.rows(since=today.isoformat(), until=today.isoformat()), [self.login]
        )

    def test_the_calendars_ends_leave_the_filter_open(self):
        self.log_in(self.admin)
        everything = [self.login, self.own, self.other]
        self.assertEqual(self.rows(until="9999-12-31"), everything)
        self.assertEqual(self.rows(until="9999-12-30"), everything)
        self.assertEqual(self.rows(since="0001-01-01"), everything)
        self.assertEqual(self.rows(since="0001-01-02", until="9999-12-31"), everything)

    def test_the_date_fields_take_the_languages_format(self):
        self.log_in(self.admin)
        today = timezone.localdate()
        self.assertEqual(self.rows(since=today.strftime("%d/%m/%Y")), [self.login])
        german = self.client.get(
            AUDIT, {"since": today.strftime("%d.%m.%Y")}, HTTP_ACCEPT_LANGUAGE="de"
        )
        self.assertEqual(list(german.context["page"].object_list), [self.login])
        # The field shows its date as typed in that language, not as the browser's date field.
        self.assertContains(german, f'value="{today:%d.%m.%Y}"')
        self.assertContains(german, 'placeholder="TT.MM.JJJJ"')
        self.assertNotContains(german, 'type="date"')

    def test_the_date_fields_keep_taflors_formats_on_any_host(self):
        # A host without Taflor's formats (Django's own: month first in English) still reads
        # 09/12/2026 as the 9th of December, as the field's placeholder says.
        self.log_in(self.admin)
        with override_settings(FORMAT_MODULE_PATH=None):
            for lang, typed in (
                ("en", "09/12/2026"),
                ("de", "09.12.2026"),
                ("en", "2026-12-09"),
            ):
                with self.subTest(lang=lang, typed=typed):
                    response = self.client.get(
                        AUDIT, {"since": typed}, HTTP_ACCEPT_LANGUAGE=lang
                    )
                    form = response.context["form"]
                    self.assertEqual(form.cleaned_data["since"], date(2026, 12, 9))
            # A date the field shows itself comes in the same format.
            for lang, shown in (("en", "09/12/2026"), ("de", "09.12.2026")):
                with translation.override(lang):
                    self.assertEqual(DateInput().format_value(date(2026, 12, 9)), shown)

    def test_codes_in_words(self):
        from taflor_server.models import TableProp

        self.log_in(self.admin)
        TableProp.objects.create(
            identifier="wine-barrel-01", names={"en": "Wine barrel"}, procedural="x"
        )
        now = timezone.now()
        for method in ("game-account", "oidc:phasesix"):
            AuditEntry.objects.create(
                action="login", detail={"method": method}, actor_name="mira", at=now
            )
        for target in ("wine-barrel-01", "gone-barrel"):
            AuditEntry.objects.create(
                action="prop.import", target=target, actor_name="admin", at=now
            )
        response = self.client.get(AUDIT)
        self.assertContains(response, "<dd>Game account</dd>", html=True)
        self.assertContains(response, "<dd>Login with phasesix</dd>", html=True)
        self.assertContains(
            response,
            '<strong class="manage-log-target" title="wine-barrel-01">Wine barrel</strong>',
            html=True,
        )
        # A deleted object keeps its identifier.
        self.assertContains(
            response,
            '<strong class="manage-log-target">gone-barrel</strong>',
            html=True,
        )
        # The action's code is the badge's tooltip, not a line of its own.
        self.assertContains(response, 'title="prop.import"')
        self.assertNotContains(response, '<code title="Action">')

    def test_a_bad_filter_shows_its_error_and_no_rows(self):
        self.log_in(self.admin)
        response = self.client.get(
            AUDIT, {"since": "2026-12-07", "until": "2026-12-01"}
        )
        self.assertEqual(list(response.context["page"].object_list), [])
        self.assertContains(response, "The end lies before the start.")

    def test_pages(self):
        self.log_in(self.admin)
        AuditEntry.objects.bulk_create(
            AuditEntry(action="login", actor_name=f"user{i}") for i in range(60)
        )
        first = self.client.get(AUDIT, {"action": "login"})
        self.assertEqual(len(first.context["page"].object_list), 50)
        self.assertContains(first, "?action=login&amp;page=2")
        second = self.client.get(AUDIT, {"action": "login", "page": 2})
        self.assertEqual(len(second.context["page"].object_list), 11)


@override_settings(TABLE_HOST=HOST)
class DashboardTests(StandaloneWorld, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.log_in(self.admin)

    def test_versions_checks_and_plugin_errors(self):
        plugin_errors.record(
            self.table.pk,
            {
                "plugin": "fog-tools",
                "version": "1.2.0",
                "where": "render",
                "message": "TypeError: <x> is undefined",
                "count": 3,
            },
        )
        response = self.client.get(DASHBOARD)
        self.assertContains(response, "Plugin API")
        self.assertContains(response, "Data directory")
        self.assertContains(response, "fog-tools 1.2.0")
        self.assertContains(response, "TypeError: &lt;x&gt; is undefined")
        self.assertContains(response, "3 times")
        self.assertNotContains(response, "Safe mode is on")

    def test_the_server_extensions_with_their_status(self):
        from taflor_server import extensions

        broken = extensions.Extension(
            id="pbta",
            version="1.2.0",
            app_label="pbta_table",
            app_name="pbta_table",
            descriptor={"plugin": "pbta"},
        )
        broken.fail(
            extensions.INCOMPATIBLE, "needs the server API >=2, this server has 1.1.0"
        )
        loaded = [*extensions.all_extensions(), broken]
        with mock.patch.object(extensions, "all_extensions", return_value=loaded):
            response = self.client.get(DASHBOARD)
        self.assertContains(response, "Server API")
        self.assertContains(response, "test-extension 1.0.0")
        self.assertContains(response, "every game")
        self.assertContains(response, "pbta 1.2.0")
        self.assertContains(response, "incompatible")
        self.assertContains(
            response, "needs the server API &gt;=2, this server has 1.1.0"
        )

    def test_safe_mode(self):
        with mock.patch.dict(os.environ, {"TABLE_SAFE_MODE": "1"}):
            response = self.client.get(DASHBOARD)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "Safe mode is on")
            self.assertEqual(self.client.get(AUDIT).status_code, 200)

    def test_a_failing_check_shows_its_hint(self):
        from taflor_server.standalone import checks

        failing = checks.Check("disk", checks.FAIL, "0.1 GB free", "Free space.")
        with mock.patch.object(checks, "disk", return_value=failing):
            with mock.patch.object(checks, "ALL", (checks.disk,)):
                response = self.client.get(HEALTH)
        self.assertContains(response, "At least one check fails")
        self.assertContains(response, "Free space.")


@override_settings(TABLE_HOST=HOST)
class StyleguideTests(StrictPolicyMixin, StandaloneWorld, TestCase):
    """The design system's style guide (UI-0): for instance admins only, under the strict
    policy, and in no navigation."""

    def test_an_admin_sees_every_component(self):
        self.log_in(self.admin)
        response = self.client.get(STYLEGUIDE)
        self.assertEqual(response.status_code, 200)
        self.assert_strict(response)
        page = response.content.decode()
        for marker in (
            "ui-breadcrumbs",
            "ui-button--danger",
            "ui-badge--warn",
            "ui-cover",
            "ui-stat",
            "ui-form",
            'role="tablist"',
            '<dialog class="ui-dialog"',
            "ui-notice--fail",
            "ui-toast",
            "ui-empty",
            "ui-table",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, page)
        for cover in (
            "fantasy",
            "sea",
            "horror",
            "scifi",
            "western",
            "steampunk",
            "cyberpunk",
            "wilderness",
        ):
            with self.subTest(cover=cover):
                self.assertIn(f"/static/taflor_ui/img/covers/{cover}.webp", page)
        self.assertNotIn("style=", page)
        self.assertNotRegex(page, r"<script(?![^>]*\bsrc=)")
        self.assertNotRegex(page, r"\son[a-z]+=")

    def test_gms_players_and_strangers_are_refused(self):
        for user in (self.gm, self.player, self.viewer, self.stranger):
            with self.subTest(user=user.username):
                self.log_in(user)
                response = self.client.get(STYLEGUIDE)
                self.assertEqual(response.status_code, 403)
                self.assert_strict(response)

    def test_anonymous_visitors_log_in_first(self):
        response = self.client.get(STYLEGUIDE)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/accounts/login/"))

    def test_it_only_reads_and_is_in_no_navigation(self):
        self.log_in(self.admin)
        self.assertEqual(self.client.post(STYLEGUIDE).status_code, 405)
        self.assertNotContains(self.client.get(DASHBOARD), f'href="{STYLEGUIDE}"')


class SetupWizardPolicyTests(StrictPolicyMixin, SetupTestCase):
    def test_every_step_sends_the_strict_policy(self):
        response = self.client.get(reverse("setup:start"))
        self.assert_strict(response)
        response = self.client.get(reverse("setup:token"))
        self.assertEqual(response.status_code, 200)
        self.assert_strict(response)
        # A later step redirects to the token step, with the policy too.
        self.assert_strict(self.client.get(reverse("setup:instance")))
