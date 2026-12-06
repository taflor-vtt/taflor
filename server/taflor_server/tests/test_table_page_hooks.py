"""The table page's host hooks (SPEC §3.5, §5.8): the page at a host's own address, the
host's redirect of the core's address, its head links, its links beside the way back, and the
stylesheets every table page links (``masterlock.css`` among them)."""

import json
import re
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from django.urls import reverse
from taflor_protocol import validator

from taflor_server.host import ROLE_DENIED, ROLE_GM, ROLE_PLAYER, ROLE_VIEWER
from taflor_server.tests.utils import create_table_world

PAGE_CONFIG = validator("page-config/v1.json")
HOST_ADDRESS = "taflor_server.tests.host_address_urls"


def head(response):
    return response.content.decode().split("</head>")[0]


def body(response):
    return response.content.decode().split("<body>")[1]


def config(response):
    config = json.loads(
        response.content.decode()
        .split('<script id="table-config" type="application/json">')[1]
        .split("</script>")[0]
    )
    PAGE_CONFIG.validate(config)
    return config


class TablePageHookTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)

    def test_every_table_page_links_the_lock_stylesheet(self):
        for user in (self.gm, self.player, self.stranger):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                links = re.findall(
                    r'<link rel="stylesheet" href="([^"]+)"',
                    head(self.client.get(self.url)),
                )
                self.assertTrue(
                    any("table/css/masterlock" in href for href in links), links
                )
                # After the core's own stylesheets, before the brand's.
                names = [href.rsplit("/", 1)[-1].split(".")[0] for href in links]
                self.assertLess(names.index("table"), names.index("masterlock"))
                self.assertLess(names.index("masterlock"), names.index("brand"))

    def test_the_hosts_head_links_follow_the_cores_for_every_role(self):
        self.host.heads[self.table.pk] = [
            {"rel": "stylesheet", "href": "/static/vendor/icons/all.min.css"},
            {
                "rel": "icon",
                "href": "/static/favicon-32.png",
                "type": "image/png",
                "sizes": "32x32",
            },
        ]
        self.host.seats[self.table.pk][self.stranger.pk] = "viewer"
        for user in (self.gm, self.player, self.stranger):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                page = head(self.client.get(self.url))
                self.assertIn(
                    '<link rel="stylesheet" href="/static/vendor/icons/all.min.css">',
                    page,
                )
                self.assertIn(
                    '<link rel="icon" href="/static/favicon-32.png" type="image/png" sizes="32x32">',
                    page,
                )
                self.assertLess(page.index("brand"), page.index("vendor/icons"))
        # Escaped like any value of the page.
        self.host.heads[self.table.pk] = [
            {"rel": "stylesheet", "href": '/x.css"><script>alert(1)</script>'}
        ]
        self.assertNotIn("<script>alert(1)", head(self.client.get(self.url)))

    def test_a_denied_visitor_gets_no_head_links_and_page_head_isnt_asked(self):
        self.host.heads[self.table.pk] = [
            {"rel": "stylesheet", "href": "/static/campaigns/zorblax/look.css"},
            {"rel": "icon", "href": "/static/campaigns/zorblax/icon.png"},
        ]
        page_head = mock.Mock(wraps=self.host.page_head)
        self.enterContext(mock.patch.object(self.host, "page_head", page_head))
        for user in (self.stranger, None):
            with self.subTest(user=user and user.username):
                self.client.logout()
                if user is not None:
                    self.client.force_login(user)
                response = self.client.get(self.url)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("zorblax", response.content.decode())
                # The core's own stylesheets are still there.
                self.assertIn("table/css/table", head(response))
        page_head.assert_not_called()

    def test_a_malformed_head_link_is_a_host_bug(self):
        for links in (
            [{"rel": "preload", "href": "/x.js"}],
            [{"rel": "stylesheet"}],
            [{"rel": "stylesheet", "href": ""}],
            [{"rel": "icon", "href": "/x.png", "media": "print"}],
            [{"rel": "icon", "href": "/x.png", "sizes": 32}],
            [{"rel": "stylesheet", "href": "javascript:alert(1)"}],
            [{"rel": "icon", "href": "data:image/png;base64,AAAA"}],
            ["/x.css"],
            {"rel": "icon", "href": "/x.png"},
        ):
            with self.subTest(links=links):
                self.host.heads[self.table.pk] = links
                with self.assertRaises(ImproperlyConfigured):
                    self.client.get(self.url)

    def deny_with_secrets(self):
        """A host that fills ``page_config`` with what only the table's
        people may see, and gives a denied visitor a plain way back."""
        self.game.name = "Zorblax campaign"
        self.game.save()
        self.table.name = "Hidden vault"
        self.table.save()
        self.host.pages[self.table.pk] = {
            "identity": {
                "backUrl": "/campaigns/zorblax-campaign/",
                "backLabel": "Zorblax campaign",
                "links": [
                    {"url": "/plots/zorblax/preview/", "label": "Zorblax preview"}
                ],
                "myActors": [{"id": 7, "name": "Zorblax actor"}],
                "me": {"locked": True},
            },
            "host": {"theme": {"skin": "zorblax:skin"}},
        }
        self.host.denied[self.table.pk] = {
            "backUrl": "/campaigns/",
            "backLabel": "Back to the campaigns",
        }

    def test_a_denied_visitor_gets_the_hosts_way_back(self):
        self.deny_with_secrets()
        for user in (self.stranger, None):
            with self.subTest(user=user and user.username):
                self.client.logout()
                if user is not None:
                    self.client.force_login(user)
                response = self.client.get(self.url)
                self.assertEqual(response.status_code, 403)
                self.assertIn(
                    '<a class="table-back-link" href="/campaigns/">&larr; Back to the campaigns</a>',
                    body(response),
                )
                identity = config(response)["identity"]
                self.assertEqual(identity["backUrl"], "/campaigns/")
                self.assertEqual(identity["backLabel"], "Back to the campaigns")

    def test_a_denied_config_has_nothing_else_of_the_host_or_the_table(self):
        self.deny_with_secrets()
        page_config = mock.Mock(wraps=self.host.page_config)
        self.enterContext(mock.patch.object(self.host, "page_config", page_config))
        for user in (self.stranger, None):
            with self.subTest(user=user and user.username):
                self.client.logout()
                if user is not None:
                    self.client.force_login(user)
                response = self.client.get(self.url)
                page = config(response)
                self.assertEqual(set(page), {"table_id", "identity", "labels", "debug"})
                self.assertLessEqual(
                    set(page["identity"]), {"me", "loginUrl", "backUrl", "backLabel"}
                )
                self.assertEqual(
                    set(page["identity"]["me"]), {"userId", "role", "name"}
                )
                self.assertNotIn("zorblax", response.content.decode().lower())
                self.assertNotIn("Hidden vault", response.content.decode())
        # page_config is meant for the table's people: never asked for a denied page.
        page_config.assert_not_called()
        self.client.force_login(self.player)
        self.client.get(self.url)
        page_config.assert_called_once()

    def test_without_denied_links_a_denied_visitor_gets_no_way_back(self):
        self.deny_with_secrets()
        del self.host.denied[self.table.pk]
        self.client.force_login(self.stranger)
        response = self.client.get(self.url)
        self.assertNotIn("table-back-link", body(response))
        self.assertNotIn("backUrl", config(response)["identity"])

    def test_a_way_back_without_a_label_reads_back(self):
        back = '<a class="table-back-link" href="/campaigns/">&larr; Back</a>'
        self.host.denied[self.table.pk] = {"backUrl": "/campaigns/"}
        self.client.force_login(self.stranger)
        self.assertIn(back, body(self.client.get(self.url)))
        for label in (None, ""):
            with self.subTest(label=label):
                identity = {"backUrl": "/campaigns/"}
                if label is not None:
                    identity["backLabel"] = label
                self.host.pages[self.table.pk] = {"identity": identity}
                self.client.force_login(self.gm)
                self.assertIn(back, body(self.client.get(self.url)))
        self.host.pages[self.table.pk]["identity"]["links"] = [
            {"url": "/p/", "label": "Preview"}
        ]
        self.assertIn(back, body(self.client.get(self.url)))
        self.assertNotIn("None", body(self.client.get(self.url)).split("<script")[0])

    def test_malformed_denied_links_are_a_host_bug(self):
        self.client.force_login(self.stranger)
        for links in (
            {"backUrl": "javascript:alert(1)"},
            {"backUrl": " /campaigns/"},
            {"backUrl": "/campaigns/", "links": []},
            {"backUrl": "/campaigns/", "myActors": []},
            {"backUrl": "/campaigns/", "backLabel": 5},
            ["/campaigns/"],
        ):
            with self.subTest(links=links):
                self.host.denied[self.table.pk] = links
                with self.assertRaises(ImproperlyConfigured):
                    self.client.get(self.url)

    def test_links_beside_the_way_back(self):
        self.host.pages[self.table.pk] = {
            "identity": {
                "backUrl": "/plots/5/",
                "backLabel": "The heist",
                "links": [{"url": "/plots/5/preview/", "label": "Preview"}],
            }
        }
        response = self.client.get(self.url)
        page = body(response)
        self.assertIn('<nav class="table-back-links" aria-label="Back">', page)
        self.assertIn(
            '<a class="table-back-link" href="/plots/5/">&larr; The heist</a>', page
        )
        self.assertIn(
            '<a class="table-back-link table-back-link--more" href="/plots/5/preview/">Preview</a>',
            page,
        )
        self.assertEqual(
            config(response)["identity"]["links"],
            [{"url": "/plots/5/preview/", "label": "Preview"}],
        )
        # One way back alone stays a single link, as before.
        self.host.pages[self.table.pk]["identity"].pop("links")
        page = body(self.client.get(self.url))
        self.assertNotIn("table-back-links", page)
        self.assertIn('<a class="table-back-link" href="/plots/5/">', page)
        # A denied user gets no links of the host.
        self.host.pages[self.table.pk]["identity"]["links"] = [
            {"url": "/p/", "label": "Preview"}
        ]
        self.client.force_login(self.stranger)
        self.assertNotIn("table-back-link", body(self.client.get(self.url)))

    def test_malformed_links_are_a_host_bug(self):
        for links in (
            {"url": "/p/", "label": "Preview"},
            [{"url": "/p/"}],
            [{"url": "/p/", "label": ""}],
            [{"url": "/p/", "label": "Preview", "rel": "x"}],
            [{"url": "", "label": "Preview"}],
            [{"url": 5, "label": "Preview"}],
        ):
            with self.subTest(links=links):
                self.host.pages[self.table.pk] = {"identity": {"links": links}}
                with self.assertRaises(ImproperlyConfigured):
                    self.client.get(self.url)

    def test_the_hosts_links_are_paths_or_http_urls(self):
        good = (
            "/plots/5/",
            "plots/5/",
            "?tab=2",
            "#map",
            "https://example.org/plots/5/",
            "HTTP://example.org/",
            "//example.org/plots/5/",
        )
        bad = (
            "javascript:alert(1)",
            "JavaScript:alert(1)",
            "java\tscript:alert(1)",
            " javascript:alert(1)",
            "\x01javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "vbscript:msgbox(1)",
            "mailto:gm@example.org",
            "http://[::1",
            "",
            None,
        )
        for url in good:
            with self.subTest(url=url):
                self.host.pages[self.table.pk] = {
                    "identity": {
                        "backUrl": url,
                        "backLabel": "Back",
                        "links": [{"url": url, "label": "Preview"}],
                    }
                }
                self.host.heads[self.table.pk] = [{"rel": "icon", "href": url}]
                self.assertEqual(self.client.get(self.url).status_code, 200)
        self.host.heads.clear()
        for url in bad:
            for identity in (
                {"backUrl": url, "backLabel": "Back"},
                {"links": [{"url": url, "label": "Preview"}]},
            ):
                with self.subTest(url=url, identity=list(identity)):
                    self.host.pages[self.table.pk] = {"identity": identity}
                    with self.assertRaises(ImproperlyConfigured):
                        self.client.get(self.url)

    def test_a_label_with_markup_is_text(self):
        self.host.pages[self.table.pk] = {
            "identity": {
                "backUrl": "/plots/5/",
                "backLabel": "<b>The heist</b>",
                "links": [{"url": "/p/", "label": '"><img src=x onerror=alert(1)>'}],
            }
        }
        page = body(self.client.get(self.url))
        self.assertNotIn("<b>The heist", page)
        self.assertNotIn("<img src=x", page)
        self.assertIn("&lt;b&gt;The heist&lt;/b&gt;", page)

    def test_the_host_sends_the_cores_address_elsewhere_by_role(self):
        self.host.seats[self.table.pk][self.stranger.pk] = ROLE_VIEWER
        self.host.redirects[self.table.pk] = {
            ROLE_GM: f"/desk/plots/5/table/{self.table.pk}/",
            ROLE_VIEWER: "/plots/5/preview/",
        }
        response = self.client.get(self.url)
        self.assertRedirects(
            response,
            f"/desk/plots/5/table/{self.table.pk}/",
            fetch_redirect_response=False,
        )
        self.client.force_login(self.stranger)
        self.assertRedirects(
            self.client.get(self.url),
            "/plots/5/preview/",
            fetch_redirect_response=False,
        )
        # A player is shown the page here, as is anyone the host sends nowhere.
        self.client.force_login(self.player)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_the_redirect_is_asked_with_the_request_and_the_role(self):
        calls = []
        # Patched on the instance for this test only: the host is one per process.
        self.enterContext(
            mock.patch.object(
                self.host,
                "table_page_redirect",
                lambda request, table, role: calls.append(
                    (request.path, table.pk, role)
                ),
            )
        )
        self.client.get(self.url)
        self.client.logout()
        self.client.get(self.url)
        self.assertEqual(
            calls,
            [
                (self.url, self.table.pk, ROLE_GM),
                (self.url, self.table.pk, ROLE_DENIED),
            ],
        )


@override_settings(ROOT_URLCONF=HOST_ADDRESS)
class HostAddressTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("desk_table", kwargs={"plot": 5, "table_pk": self.table.pk})
        self.client.force_login(self.gm)

    def test_the_page_is_served_at_the_hosts_address_without_its_redirect(self):
        self.host.redirects[self.table.pk] = {ROLE_GM: self.url}
        self.host.heads[self.table.pk] = [{"rel": "icon", "href": "/favicon.png"}]
        self.host.pages[self.table.pk] = {
            "identity": {
                "backUrl": "/plots/5/",
                "backLabel": "The heist",
                "links": [{"url": "/plots/5/preview/", "label": "Preview"}],
            }
        }
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        page = config(response)
        # The page is the core's: its socket and endpoints stay the core's.
        self.assertEqual(page["table_id"], self.table.pk)
        self.assertTrue(page["ws_url"].endswith(f"/ws/table/{self.table.pk}/"))
        self.assertEqual(
            page["host"]["files"]["uploadUrl"],
            reverse("table:upload", kwargs={"pk": self.table.pk}),
        )
        self.assertIn('<link rel="icon" href="/favicon.png">', head(response))
        self.assertIn("table-back-link--more", body(response))
        # The core's address still asks the host and goes there.
        core = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.assertRedirects(
            self.client.get(core), self.url, fetch_redirect_response=False
        )

    def test_roles_hold_at_the_hosts_address(self):
        self.client.force_login(self.player)
        self.assertEqual(
            config(self.client.get(self.url))["identity"]["me"]["role"], ROLE_PLAYER
        )
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        missing = reverse(
            "desk_table", kwargs={"plot": 5, "table_pk": self.table.pk + 999}
        )
        self.assertEqual(self.client.get(missing).status_code, 404)
