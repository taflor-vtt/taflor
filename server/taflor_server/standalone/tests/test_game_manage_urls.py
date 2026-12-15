"""A game's management screens under the game (SPEC §11.1): ``g/<game>/manage/`` with a
layout of its own, the redirects from where they were before 1.3.0
(``manage/games/g/<game>/``), who opens them, and the pages that link them."""

import uuid
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import include, path, reverse

from taflor_server.manage import status
from taflor_server.manage.games.links import screen_url
from taflor_server.manage.games.views import SETTING_CHANGE
from taflor_server.models import AuditEntry
from taflor_server.standalone.models import Membership
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld

#: A host's URLs without ``manage.games.urls``: the screens stay at ``manage.urls``'s.
urlpatterns = [path("manage/", include("taflor_server.manage.urls"))]


@override_settings(TABLE_HOST=HOST)
class GameManageUrlTests(StandaloneWorld, TestCase):
    def test_the_screens_are_under_the_game(self):
        document = uuid.uuid4()
        self.assertEqual(screen_url(self.game), "/g/nordlicht/manage/")
        self.assertEqual(screen_url("nordlicht", "skin"), "/g/nordlicht/manage/skin/")
        self.assertEqual(
            screen_url(self.game, "document_access", document),
            f"/g/nordlicht/manage/documents/{document}/access/",
        )

    @override_settings(ROOT_URLCONF=__name__)
    def test_a_host_without_them_keeps_the_screens_in_the_management_ui(self):
        self.assertEqual(screen_url(self.game), "/manage/games/g/nordlicht/")
        self.assertEqual(
            screen_url(self.game, "documents"), "/manage/games/g/nordlicht/documents/"
        )

    def test_the_bar_marks_management_only_in_the_management_ui(self):
        # A game's own screens belong to the game: Management in the bar isn't current there.
        # It leads to the first tab, or with a count to Status (the status is pinned: a test
        # elsewhere in the process must not decide which).
        self.log_in(self.admin)
        index, dashboard = reverse("manage:index"), reverse("manage:dashboard")
        for items, target in (([], index), ([status.Item("warn", "Disk")], dashboard)):
            pinned = status.Status(items=items, url=dashboard)
            with (
                self.subTest(target=target),
                mock.patch.object(status, "for_request", return_value=pinned),
            ):
                current = f'href="{target}" aria-current="page"'
                self.assertContains(self.client.get(reverse("manage:audit")), current)
                response = self.client.get(screen_url(self.game))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, f'href="{target}"')
                self.assertNotContains(response, current)

    def test_the_old_addresses_redirect_permanently(self):
        document = uuid.uuid4()
        for old, new in (
            ("/manage/games/g/nordlicht/", "/g/nordlicht/manage/"),
            (
                "/manage/games/g/nordlicht/?saved=skin",
                "/g/nordlicht/manage/?saved=skin",
            ),
            ("/manage/games/g/nordlicht/plugins/", "/g/nordlicht/manage/plugins/"),
            (
                "/manage/games/g/nordlicht/documents/?page=2",
                "/g/nordlicht/manage/documents/?page=2",
            ),
            (
                f"/manage/games/g/nordlicht/documents/{document}/access/",
                f"/g/nordlicht/manage/documents/{document}/access/",
            ),
        ):
            with self.subTest(old=old):
                response = self.client.get(old)
                self.assertEqual(response.status_code, 301)
                self.assertEqual(response["Location"], new)

    def test_a_form_sent_to_an_old_address_keeps_its_method(self):
        self.log_in(self.gm)
        response = self.client.post("/manage/games/g/nordlicht/skin/", {"skin": ""})
        self.assertEqual(response.status_code, 308)
        self.assertEqual(response["Location"], "/g/nordlicht/manage/skin/")
        # The redirect itself changes nothing.
        self.assertFalse(AuditEntry.objects.filter(action=SETTING_CHANGE).exists())

    def test_the_redirect_says_nothing_of_the_game(self):
        # The same answer for a game that doesn't exist; the new address decides.
        response = self.client.get("/manage/games/g/no-such-game/")
        self.assertEqual(response["Location"], "/g/no-such-game/manage/")
        self.log_in(self.gm)
        self.assertEqual(self.client.get(response["Location"]).status_code, 404)

    def test_a_gm_opens_the_screens_of_their_own_games_only(self):
        for user, own, other in (
            (self.gm, self.game, self.other_game),
            (self.other_gm, self.other_game, self.game),
        ):
            self.log_in(user)
            for name in ("index", "documents"):
                with self.subTest(user=user.username, screen=name):
                    self.assertEqual(
                        self.client.get(screen_url(own, name)).status_code, 200
                    )
                    self.assertEqual(
                        self.client.get(screen_url(other, name)).status_code, 404
                    )
        self.log_in(self.admin)
        for game in (self.game, self.other_game):
            self.assertEqual(self.client.get(screen_url(game)).status_code, 200)

    def test_a_visitor_logs_in_first(self):
        response = self.client.get(screen_url(self.game))
        self.assertEqual(response.status_code, 302)
        self.assertIn("next=/g/nordlicht/manage/", response["Location"])

    def test_a_game_account_stays_out_even_when_it_leads(self):
        Membership.objects.filter(user=self.account.user).update(role="gm")
        self.log_in(self.account.user)
        self.assertEqual(
            self.client.get(reverse("games:game", args=["nordlicht"])).status_code, 200
        )
        for name in ("index", "documents"):
            with self.subTest(screen=name):
                self.assertEqual(
                    self.client.get(screen_url(self.game, name)).status_code, 403
                )
        response = self.client.post(screen_url(self.game, "skin"), {"skin": ""})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(AuditEntry.objects.filter(action=SETTING_CHANGE).exists())

    def test_the_screens_have_the_games_layout(self):
        self.log_in(self.gm)
        game_page = reverse("games:game", args=["nordlicht"])
        for name, current in (("index", "Settings"), ("documents", "Documents")):
            with self.subTest(screen=name):
                response = self.client.get(screen_url(self.game, name))
                self.assertContains(response, "<h1>Nordlicht</h1>", html=True)
                self.assertContains(response, f'href="{game_page}"')
                self.assertContains(
                    response,
                    f'<a class="ui-tab" href="{screen_url(self.game, name)}"'
                    f' aria-current="page">{current}</a>',
                    html=True,
                )
                # Not the management UI's tabs.
                self.assertNotContains(response, "manage-nav")

    def test_the_games_list_and_the_start_page_link_the_screens(self):
        self.log_in(self.admin)
        listing = self.client.get(reverse("manage:games"))
        for game in (self.game, self.other_game):
            self.assertContains(listing, f'href="{screen_url(game)}"')
        self.log_in(self.gm)
        self.assertContains(
            self.client.get(reverse("games:home")), f'href="{screen_url(self.game)}"'
        )
        self.log_in(self.player)
        self.assertNotContains(
            self.client.get(reverse("games:home")), screen_url(self.game)
        )
