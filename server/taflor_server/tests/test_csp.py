"""The table page's Content Security Policy (SPEC §10.9) in the modes of
``TABLE_CSP``, and the endpoint browsers report violations to."""

import json
import os
import re
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from taflor_server import csp, locks
from taflor_server.host import ROLE_GM
from taflor_server.installs.tests.archives import plugin
from taflor_server.models import Game
from taflor_server.testing.fixtures import make_table
from taflor_server.tests.test_locks import EVERY_TIER, LockTestCase, code_plugin
from taflor_server.tests.utils import create_table_world, make_public

HEADER = "Content-Security-Policy"
REPORT_ONLY = "Content-Security-Policy-Report-Only"


def directives(response, header=HEADER):
    """The policy as ``{directive: [values]}``."""
    return {
        name: values
        for name, *values in (
            part.split() for part in response.headers[header].split(";")
        )
    }


def page_nonces(response):
    return re.findall(r'nonce="([^"]+)"', response.content.decode())


class TablePagePolicyTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})

    def get(self, user=None, **extra):
        self.client.logout()
        if user is not None:
            self.client.force_login(user)
        return self.client.get(self.url, **extra)

    def test_the_page_enforces_the_baseline_with_its_nonce(self):
        response = self.get(self.gm)
        self.assertNotIn(REPORT_ONLY, response.headers)
        policy = directives(response)
        nonce = re.fullmatch(r"'nonce-(.+)'", policy["script-src"][-1]).group(1)
        # The import map, the entry's guard and the entry script carry the same nonce.
        content = response.content.decode()
        self.assertIn(f'<script type="importmap" nonce="{nonce}">', content)
        self.assertRegex(
            content,
            rf'<script nonce="{nonce}" src="[^"]*entryGuard\.js[^"]*"></script>\s*'
            rf'<script type="module" id="table-entry" nonce="{nonce}" src="[^"]*main\.js',
        )
        self.assertEqual(set(page_nonces(response)), {nonce})
        self.assertEqual(
            policy,
            {
                "default-src": ["'self'"],
                "script-src": ["'self'", f"'nonce-{nonce}'"],
                "style-src": ["'self'", "'unsafe-inline'"],
                "img-src": ["'self'", "data:", "blob:"],
                "media-src": ["'self'", "blob:"],
                "font-src": ["'self'"],
                "connect-src": ["'self'", "ws://testserver", "blob:"],
                "frame-src": ["http://testserver/plugin-frames/"],
                "worker-src": ["'self'", "blob:"],
                "object-src": ["'none'"],
                "base-uri": ["'none'"],
                "form-action": ["'self'"],
                "frame-ancestors": ["'self'"],
                "report-uri": [reverse("table:csp_report")],
            },
        )

    def test_the_page_is_never_cached(self):
        # It holds the CSRF token, the user's page config and the nonce.
        for user in (self.gm, None):
            cache_control = self.get(user).headers["Cache-Control"]
            for part in ("private", "no-store", "no-cache", "max-age=0"):
                self.assertIn(part, cache_control)

    def test_a_hosts_frame_source_that_is_no_source_fails_loudly(self):
        self.host.pages[self.table.pk] = {
            "host": {"sheets": {"origins": ["https://a.example.org; script-src *"]}}
        }
        self.client.force_login(self.player)
        with (
            self.assertRaises(ImproperlyConfigured),
            self.assertLogs("django.request", "ERROR"),
        ):
            self.client.get(self.url)

    def test_every_request_gets_its_own_nonce(self):
        first = directives(self.get(self.gm))["script-src"][-1]
        second = directives(self.get(self.gm))["script-src"][-1]
        self.assertNotEqual(first, second)

    def test_viewers_and_denied_users_get_the_policy_too(self):
        make_public(self)
        self.assertIn(HEADER, self.get(self.stranger).headers)
        make_public(self, False)
        response = self.get()
        self.assertEqual(response.status_code, 403)
        self.assertIn("'nonce-", response.headers[HEADER])

    @override_settings(
        STATIC_URL="https://static.example.org/static/",
        TABLE_MEDIA_ORIGIN="https://media.example.org",
        TABLE_FRAMES_ORIGIN="https://frames.example.net",
    )
    def test_separate_origins_are_named(self):
        policy = directives(self.get(self.gm, secure=True))
        static, media = "https://static.example.org", "https://media.example.org"
        self.assertEqual(policy["script-src"][:2], ["'self'", static])
        self.assertEqual(policy["style-src"], ["'self'", static, "'unsafe-inline'"])
        self.assertEqual(policy["img-src"], ["'self'", static, media, "data:", "blob:"])
        self.assertEqual(policy["media-src"], ["'self'", media, "blob:"])
        self.assertEqual(policy["font-src"], ["'self'", static])
        self.assertEqual(
            policy["connect-src"],
            ["'self'", "wss://testserver", static, media, "blob:"],
        )
        self.assertEqual(policy["frame-src"], ["https://frames.example.net"])

    def test_the_sheets_the_page_frames_are_allowed(self):
        self.host.pages[self.table.pk] = {
            "host": {
                "sheets": {
                    "character": "/sheets/character/{id}/",
                    "foe": "https://sheets.example.org/foe/{id}/",
                    "origins": ["https://sheets.example.org", "https://x.example.org"],
                }
            }
        }
        self.assertEqual(
            directives(self.get(self.player))["frame-src"],
            [
                "http://testserver/plugin-frames/",
                "https://sheets.example.org",
                "https://x.example.org",
                "'self'",
            ],
        )
        # A viewer's page frames no sheets.
        make_public(self)
        self.assertEqual(
            directives(self.get(self.stranger))["frame-src"],
            ["http://testserver/plugin-frames/"],
        )

    def test_without_the_setting_the_policy_is_enforced(self):
        with self.settings():
            del settings.TABLE_CSP
            response = self.get(self.gm)
        self.assertIn(HEADER, response.headers)
        self.assertNotIn(REPORT_ONLY, response.headers)

    @override_settings(TABLE_CSP="report-only")
    def test_report_only_sends_the_same_policy_and_blocks_nothing(self):
        response = self.get(self.gm)
        self.assertNotIn(HEADER, response.headers)
        policy = directives(response, REPORT_ONLY)
        nonce = re.fullmatch(r"'nonce-(.+)'", policy["script-src"][-1]).group(1)
        self.assertEqual(set(page_nonces(response)), {nonce})
        self.assertEqual(policy["report-uri"], [reverse("table:csp_report")])
        with self.settings(TABLE_CSP="enforce"):
            enforced = directives(self.get(self.gm))
        # Only the nonce differs from the enforced policy.
        enforced["script-src"][-1] = policy["script-src"][-1]
        self.assertEqual(policy, enforced)

    @override_settings(TABLE_CSP="report-only")
    def test_report_only_denied_users_get_the_policy_too(self):
        response = self.get()
        self.assertEqual(response.status_code, 403)
        self.assertIn("'nonce-", response.headers[REPORT_ONLY])

    @override_settings(TABLE_CSP=True)
    def test_true_the_value_of_earlier_versions_is_report_only(self):
        response = self.get(self.gm)
        self.assertIn(REPORT_ONLY, response.headers)
        self.assertNotIn(HEADER, response.headers)

    @override_settings(TABLE_CSP=False)
    def test_the_policy_can_be_switched_off(self):
        response = self.get(self.gm)
        self.assertNotIn(HEADER, response.headers)
        self.assertNotIn(REPORT_ONLY, response.headers)

    def test_any_other_value_fails_loudly(self):
        for value in ("enforced", "Enforce", "", "true", None, 1, ["enforce"]):
            with self.subTest(value=value), self.settings(TABLE_CSP=value):
                with self.assertRaises(ImproperlyConfigured):
                    csp.header()
                with (
                    self.assertRaises(ImproperlyConfigured),
                    self.assertLogs("django.request", "ERROR"),
                ):
                    self.get(self.gm)

    def test_a_bad_value_stops_the_start(self):
        from django.apps import apps

        with (
            self.settings(TABLE_CSP="enforced"),
            self.assertRaises(ImproperlyConfigured),
        ):
            apps.get_app_config("table").ready()

    def test_with_djangos_middleware_the_page_keeps_its_policy_and_shares_the_nonce(
        self,
    ):
        from django.utils.csp import CSP

        middleware = [
            *settings.MIDDLEWARE,
            "django.middleware.csp.ContentSecurityPolicyMiddleware",
        ]
        site_policy = {"default-src": [CSP.NONE], "script-src": [CSP.NONCE]}
        with self.settings(
            MIDDLEWARE=middleware,
            SECURE_CSP_REPORT_ONLY=site_policy,
            TABLE_CSP="report-only",
        ):
            response = self.get(self.gm)
            policy = directives(response, REPORT_ONLY)
            self.assertEqual(policy["default-src"], ["'self'"])
            nonce = policy["script-src"][-1][len("'nonce-") : -1]
            self.assertIn(nonce, page_nonces(response))
            # Other pages keep the site's policy.
            other = self.client.get(reverse("table:prefs"))
            self.assertEqual(
                other.headers[REPORT_ONLY].split(";")[0], "default-src 'none'"
            )

    def test_the_sites_policy_of_the_other_kind_stays_off_the_page(self):
        from django.utils.csp import CSP

        middleware = [
            *settings.MIDDLEWARE,
            "django.middleware.csp.ContentSecurityPolicyMiddleware",
        ]
        site_policy = {"default-src": [CSP.NONE]}
        for mode, ours, theirs in (
            ("enforce", HEADER, REPORT_ONLY),
            ("report-only", REPORT_ONLY, HEADER),
        ):
            setting = "SECURE_CSP" if theirs == HEADER else "SECURE_CSP_REPORT_ONLY"
            with (
                self.subTest(mode=mode),
                self.settings(
                    MIDDLEWARE=middleware, TABLE_CSP=mode, **{setting: site_policy}
                ),
            ):
                response = self.get(self.gm)
                self.assertEqual(directives(response, ours)["default-src"], ["'self'"])
                self.assertNotIn(theirs, response.headers)
                # Other pages still get the site's policy.
                other = self.client.get(reverse("table:prefs"))
                self.assertEqual(other.headers[theirs], "default-src 'none'")

    def test_enforced_with_djangos_middleware_the_page_keeps_its_policy(self):
        from django.utils.csp import CSP

        middleware = [
            *settings.MIDDLEWARE,
            "django.middleware.csp.ContentSecurityPolicyMiddleware",
        ]
        site_policy = {"default-src": [CSP.NONE], "script-src": [CSP.NONCE]}
        with self.settings(
            MIDDLEWARE=middleware, SECURE_CSP=site_policy, TABLE_CSP="enforce"
        ):
            response = self.get(self.gm)
            policy = directives(response)
            self.assertEqual(policy["default-src"], ["'self'"])
            nonce = policy["script-src"][-1][len("'nonce-") : -1]
            self.assertEqual(set(page_nonces(response)), {nonce})
            other = self.client.get(reverse("table:prefs"))
            self.assertEqual(other.headers[HEADER].split(";")[0], "default-src 'none'")


class StaticOriginTests(TestCase):
    """The static files' origin from ``STATIC_URL`` (§10.9 ``<static-origin>``): PhaseSix
    serves them from another origin with CORS, and its stylesheets, fonts and modules must
    load under enforce."""

    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)

    def policy(self, **extra):
        return directives(self.client.get(self.url, **extra))

    @override_settings(
        STATIC_URL="https://public.phasesix.org/static/",
        MEDIA_URL="/media/",
        TABLE_STATIC_ORIGIN="",
        TABLE_MEDIA_ORIGIN="",
    )
    def test_a_cross_origin_static_url_names_its_origin(self):
        policy = self.policy(secure=True)
        static = "https://public.phasesix.org"
        for directive in (
            "script-src",
            "style-src",
            "img-src",
            "font-src",
            "connect-src",
        ):
            with self.subTest(directive=directive):
                self.assertIn(static, policy[directive])
        # Only the origin: CSP source paths would also match the whole host's files below.
        self.assertNotIn(f"{static}/static/", " ".join(sum(policy.values(), [])))
        self.assertEqual(policy["media-src"], ["'self'", "blob:"])
        self.assertEqual(policy["font-src"], ["'self'", static])

    @override_settings(
        STATIC_URL="//public.phasesix.org:8443/static/",
        TABLE_STATIC_ORIGIN="",
    )
    def test_a_scheme_relative_static_url_takes_the_pages_scheme(self):
        self.assertEqual(
            self.policy(secure=True)["font-src"],
            ["'self'", "https://public.phasesix.org:8443"],
        )
        self.assertEqual(
            self.policy()["font-src"], ["'self'", "http://public.phasesix.org:8443"]
        )

    @override_settings(STATIC_URL="/static/", TABLE_STATIC_ORIGIN="")
    def test_a_static_path_adds_no_origin(self):
        self.assertEqual(self.policy()["font-src"], ["'self'"])

    @override_settings(
        STATIC_URL="https://public.phasesix.org/static/",
        TABLE_STATIC_ORIGIN="https://cdn.example.org",
    )
    def test_the_setting_wins_over_static_url(self):
        self.assertEqual(
            self.policy()["style-src"],
            ["'self'", "https://cdn.example.org", "'unsafe-inline'"],
        )


class PluginOriginTests(LockTestCase):
    """A game's plugins add their manifest ``csp`` origins (§7.3) to its tables' policy, in
    the directives their tier allows (§10.9)."""

    ORIGINS = {
        "connect-src": ["https://api.radio.example"],
        "img-src": ["https://img.radio.example"],
        "media-src": ["https://media.radio.example"],
        "font-src": ["https://fonts.radio.example"],
        "frame-src": ["https://sheets.radio.example"],
    }

    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.install(code_plugin("radio", csp=self.ORIGINS))
        self.install(
            plugin(
                {"frames/sheet.html": "<p>"},
                id="sheetbox",
                kind="client",
                api="^1.0",
                frames="frames/",
                sheets=[{"kind": "character", "url": "frames/sheet.html"}],
                csp={"frame-src": ["https://box.example"]},
            )
        )
        locks.enable(self.game, "radio")
        locks.enable(self.game, "sheetbox")
        self.client.force_login(self.gm)

    def policy(self, table=None):
        url = reverse("table:detail", kwargs={"pk": (table or self.table).pk})
        return directives(self.client.get(url))

    def test_the_games_plugins_add_their_origins(self):
        policy = self.policy()
        for directive, origins in self.ORIGINS.items():
            with self.subTest(directive=directive):
                self.assertIn(origins[0], policy[directive])
        self.assertIn("https://box.example", policy["frame-src"])
        for directive in ("script-src", "style-src", "default-src", "worker-src"):
            with self.subTest(directive=directive):
                self.assertFalse(
                    [source for source in policy[directive] if "example" in source]
                )

    def test_only_the_tables_of_games_that_enable_them(self):
        other = make_table({self.gm: ROLE_GM}, host=self.host).table
        policy = self.policy(other)
        for origin in (*sum(self.ORIGINS.values(), []), "https://box.example"):
            with self.subTest(origin=origin):
                self.assertNotIn(origin, " ".join(sum(policy.values(), [])))
        locks.disable(self.game, "radio")
        policy = self.policy()
        self.assertNotIn("https://api.radio.example", policy["connect-src"])
        self.assertIn("https://box.example", policy["frame-src"])

    def test_deny_skips_them(self):
        with self.settings(
            TABLE_PLUGINS={"plugins": {**EVERY_TIER["plugins"], "plugin_csp": "deny"}}
        ):
            policy = self.policy()
        self.assertEqual(policy["connect-src"], ["'self'", "ws://testserver", "blob:"])
        self.assertEqual(policy["frame-src"], ["http://testserver/plugin-frames/"])

    def test_each_tier_adds_only_its_directives(self):
        def member(tier, **origins):
            return locks.Member(
                f"p-{tier}", "1.0.0", "client", {"csp": origins}, "instance", tier
            )

        frame = {"frame-src": ["https://f.example"]}
        rest = {"connect-src": ["https://c.example"], "img-src": ["https://i.example"]}
        lock = locks.Lock(
            [
                member("content", **frame, **rest),
                member("skin", **frame, **rest),
                member("iframe", **frame, **rest),
            ]
        )
        self.assertEqual(csp.plugin_sources(lock), {"frame-src": ["https://f.example"]})
        lock = locks.Lock([member("module", **frame, **rest)])
        self.assertEqual(csp.plugin_sources(lock), {**frame, **rest})

    def test_what_is_no_origin_stays_out_of_the_header(self):
        bad = [
            "https://a.example; script-src *",
            "https://a.example/path",
            "'unsafe-eval'",
            "*",
            "https://*.example",
            "data:",
            7,
        ]
        lock = locks.Lock(
            [
                locks.Member(
                    "odd",
                    "1.0.0",
                    "client",
                    {"csp": {"connect-src": [*bad, "https://ok.example:8443"]}},
                    "instance",
                    "module",
                )
            ]
        )
        self.assertEqual(
            csp.plugin_sources(lock), {"connect-src": ["https://ok.example:8443"]}
        )

    def test_a_bundled_plugins_tier_comes_from_its_files(self):
        folder = self.data_dir / "bundled-radio"
        (folder / "frames").mkdir(parents=True)
        (folder / "frames" / "sheet.html").write_text("<p>")
        origins = {"frame-src": ["https://f.example"], "img-src": ["https://i.example"]}
        manifest = {"id": "bradio", "frames": "frames/", "csp": origins}
        fake = mock.Mock(id="bradio", manifest=manifest, folder=folder)
        with (
            mock.patch.object(csp.bundled, "plugins", return_value=[fake]),
            mock.patch.object(csp.bundled, "derived", lambda key, compute: compute()),
        ):
            # A frame page only: T2, so only its frame-src.
            self.assertEqual(
                csp.plugin_sources(locks.Lock()), {"frame-src": ["https://f.example"]}
            )
            (folder / "main.js").write_text("export default {};")
            manifest["entry"] = "main.js"
            self.assertEqual(csp.plugin_sources(locks.Lock()), origins)

    def test_a_game_without_origins_reads_no_policy(self):
        Game.objects.filter(pk=self.game.pk).update(settings={})
        self.game.refresh_from_db()
        with (
            mock.patch.object(csp, "install_policy") as read,
            self.assertNumQueries(0),
        ):
            self.assertEqual(csp.plugin_sources(locks.resolve(self.game)), {})
            # An installed plugin without csp neither.
            lock = locks.Lock(
                [locks.Member("glow", "1.0.0", "client", {}, "instance", "module")]
            )
            self.assertEqual(csp.plugin_sources(lock), {})
        read.assert_not_called()

    def test_the_policy_costs_no_query_on_a_game_without_installs(self):
        Game.objects.filter(pk=self.game.pk).update(settings={})
        url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.client.get(url)
        with CaptureQueriesContext(connection) as enforced:
            self.client.get(url)
        with (
            self.settings(TABLE_CSP=False),
            CaptureQueriesContext(connection) as without,
        ):
            self.client.get(url)
        self.assertEqual(len(enforced), len(without))


class StandaloneSettingTests(TestCase):
    """``TABLE_CSP`` from the environment of the standalone project."""

    def mode(self, value):
        from taflor_server.standalone.settings import env_csp_mode

        environ = {} if value is None else {"TABLE_CSP": value}
        with mock.patch.dict(os.environ, environ, clear=True):
            return env_csp_mode("TABLE_CSP")

    def test_the_modes(self):
        for value, mode in [
            (None, "enforce"),
            ("", "enforce"),
            ("report-only", "report-only"),
            ("Report-Only", "report-only"),
            ("enforce", "enforce"),
            ("ENFORCE", "enforce"),
            ("true", "report-only"),
            ("1", "report-only"),
            ("false", False),
            ("off", False),
        ]:
            with self.subTest(value=value):
                self.assertEqual(self.mode(value), mode)

    def test_any_other_value_stops_the_start(self):
        for value in ("enforced", "reportonly", "strict"):
            with self.subTest(value=value), self.assertRaises(ImproperlyConfigured):
                self.mode(value)


class ReportTests(TestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("table:csp_report")
        # Browsers send reports without a CSRF token.
        self.client = Client(enforce_csrf_checks=True)

    def post(self, body, content_type="application/csp-report", **extra):
        if not isinstance(body, (str, bytes)):
            body = json.dumps(body)
        return self.client.post(self.url, body, content_type=content_type, **extra)

    def test_a_report_uri_report_is_logged_without_queries_and_not_echoed(self):
        report = {
            "csp-report": {
                "document-uri": "https://t.example.org/12/?token=secret#x",
                "violated-directive": "script-src-elem",
                "effective-directive": "script-src-elem",
                "blocked-uri": "inline",
                "source-file": "https://t.example.org/12/",
                "line-number": 30,
                "column-number": 5,
                "script-sample": "alert(1)\n<b>",
            }
        }
        with self.assertLogs("taflor_server.csp", "WARNING") as logs:
            response = self.post(report)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.content, b"")
        [line] = logs.output
        self.assertIn(
            "script-src-elem blocked inline on https://t.example.org/12/", line
        )
        self.assertNotIn("secret", line)
        self.assertNotIn("\n", line)
        self.assertIn("(https://t.example.org/12/:30:5) alert(1) <b>", line)

    def test_a_reporting_api_batch_is_logged(self):
        batch = [
            {
                "type": "csp-violation",
                "url": "https://t.example.org/12/",
                "body": {
                    "documentURL": "https://t.example.org/12/",
                    "effectiveDirective": "img-src",
                    "blockedURL": "https://cdn.example.com/a.png?sig=1",
                    "sourceFile": None,
                    "lineNumber": 0,
                    "columnNumber": 0,
                    "disposition": "report",
                },
            },
            {"type": "deprecation", "body": {}},
        ]
        with self.assertLogs("taflor_server.csp", "WARNING") as logs:
            response = self.post(batch, content_type="application/reports+json")
        self.assertEqual(response.status_code, 204)
        [line] = logs.output
        self.assertIn("img-src blocked https://cdn.example.com/a.png on", line)
        self.assertNotIn("sig=1", line)

    def test_user_info_c1_controls_and_unicode_line_breaks_are_not_logged(self):
        report = {
            "csp-report": {
                "document-uri": "https://user:pass@t.example.org:8443/12/?q=1",
                "effective-directive": "img-src",
                "blocked-uri": "https://[::1]:8000/a.png",
                "script-sample": "a\x85b\x9b31mc\u2028d\u2029e\x07f",
            }
        }
        with self.assertLogs("taflor_server.csp", "WARNING") as logs:
            self.assertEqual(self.post(report).status_code, 204)
        [line] = logs.output
        self.assertNotIn("user", line)
        self.assertNotIn("pass", line)
        self.assertIn("on https://t.example.org:8443/12/", line)
        self.assertIn("blocked https://[::1]:8000/a.png", line)
        self.assertIn("a b 31mc d e f", line)

    def test_what_is_not_a_report_is_refused(self):
        self.assertEqual(self.post("not json").status_code, 400)
        self.assertEqual(self.post({"x": 1}).status_code, 400)
        self.assertEqual(self.post([1, "a", {"type": "deprecation"}]).status_code, 400)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        big = {"csp-report": {"script-sample": "x" * csp.MAX_REPORT_BYTES}}
        self.assertEqual(self.post(big).status_code, 413)
        # A declared length over the limit is refused before the body is read.
        small = json.dumps({"csp-report": {"effective-directive": "img-src"}})
        response = self.post(small, CONTENT_LENGTH=str(csp.MAX_REPORT_BYTES + 1))
        self.assertEqual(response.status_code, 413)

    def test_reports_are_rate_limited_per_client_and_overall(self):
        report = {"csp-report": {"effective-directive": "img-src"}}
        with self.assertLogs("taflor_server.csp", "WARNING") as logs:
            codes = [
                self.post(report).status_code for _ in range(csp.REPORTS_PER_CLIENT + 2)
            ]
        self.assertEqual(codes.count(204), csp.REPORTS_PER_CLIENT)
        self.assertEqual(codes[-2:], [429, 429])
        self.assertEqual(len(logs.output), csp.REPORTS_PER_CLIENT)
        # Another client still gets through, until all clients together reach the cap.
        self.assertEqual(self.post(report, REMOTE_ADDR="10.0.0.2").status_code, 204)
        cache.set("taflor-csp:all", csp.REPORTS_PER_MINUTE, timeout=60)
        self.assertEqual(self.post(report, REMOTE_ADDR="10.0.0.3").status_code, 429)

    def test_a_batch_costs_the_lines_it_logs(self):
        violation = {
            "type": "csp-violation",
            "body": {"effectiveDirective": "img-src", "documentURL": "https://t/1/"},
        }
        with self.assertLogs("taflor_server.csp", "WARNING") as logs:
            # 15 violations: at most MAX_PER_BODY are taken, and each costs a line.
            self.assertEqual(self.post([violation] * 15).status_code, 204)
            self.assertEqual(len(logs.output), csp.MAX_PER_BODY)
            # 10 more: only what is left of the client's 20 lines is logged.
            self.assertEqual(self.post([violation] * 3).status_code, 204)
            self.assertEqual(self.post([violation] * 10).status_code, 204)
        self.assertEqual(len(logs.output), csp.REPORTS_PER_CLIENT)
        self.assertEqual(self.post([violation]).status_code, 429)

    @override_settings(TABLE_TRUSTED_PROXIES=["10.0.0.1"])
    def test_behind_a_trusted_proxy_each_client_has_its_own_limit(self):
        report = {"csp-report": {"effective-directive": "img-src"}}
        proxy = {"REMOTE_ADDR": "10.0.0.1"}
        with self.assertLogs("taflor_server.csp", "WARNING"):
            for _ in range(csp.REPORTS_PER_CLIENT):
                self.post(report, HTTP_X_FORWARDED_FOR="203.0.113.5", **proxy)
        self.assertEqual(
            self.post(report, HTTP_X_FORWARDED_FOR="203.0.113.5", **proxy).status_code,
            429,
        )
        with self.assertLogs("taflor_server.csp", "WARNING"):
            response = self.post(report, HTTP_X_FORWARDED_FOR="203.0.113.6", **proxy)
        self.assertEqual(response.status_code, 204)
