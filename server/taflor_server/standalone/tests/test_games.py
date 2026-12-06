"""The games' pages of the standalone host: home, game page, new game, new
table and removing members."""

import os
from unittest import mock
from urllib.parse import quote

from django.shortcuts import resolve_url
from django.test import TestCase, override_settings
from django.urls import reverse

from taflor_server.models import Game, Table
from taflor_server.standalone.games import views
from taflor_server.standalone.models import Membership
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld
from taflor_server.testing.fixtures import make_user


@override_settings(TABLE_HOST=HOST)
class HomeTests(StandaloneWorld, TestCase):
    def test_anonymous_visitors_log_in_first(self):
        for url in (reverse("games:home"), reverse("games:new_game")):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith("/accounts/login/"))
        # A game's pages send them to that game's login page, which takes
        # game accounts too (``LOGIN_URL`` until that page exists).
        login = resolve_url(views.game_login_url("nordlicht"))
        for url in (
            reverse("games:game", args=["nordlicht"]),
            reverse("games:new_table", args=["nordlicht"]),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response["Location"], f"{login}?next={quote(url)}")

    def test_the_games_login_page_where_there_is_one(self):
        real = reverse

        def with_game_login(name, *args, **kwargs):
            if name == "accounts:login":
                return f"/g/{kwargs['kwargs']['game']}/login/"
            return real(name, *args, **kwargs)

        with mock.patch.object(views, "reverse", with_game_login):
            response = self.client.get(reverse("games:game", args=["nordlicht"]))
        self.assertEqual(response["Location"], "/g/nordlicht/login/?next=/g/nordlicht/")

    def test_the_users_own_games(self):
        Membership.objects.create(game=self.other_game, user=self.player)
        self.client.force_login(self.player)
        response = self.client.get(reverse("games:home"))
        self.assertContains(response, 'href="/g/nordlicht/"')
        self.assertContains(response, 'href="/g/suedwind/"')
        self.assertContains(response, reverse("games:new_game"))

        self.client.force_login(self.stranger)
        response = self.client.get(reverse("games:home"))
        self.assertNotContains(response, "/g/")
        self.assertContains(response, "in a game yet.")

    def test_a_game_account_goes_to_its_game(self):
        self.client.force_login(self.account.user)
        self.assertRedirects(
            self.client.get(reverse("games:home")),
            reverse("games:game", args=["nordlicht"]),
        )

    def test_in_german(self):
        self.client.force_login(self.stranger)
        response = self.client.get(reverse("games:home"), HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(response, "Deine Spiele")
        self.assertContains(response, "Neues Spiel")


@override_settings(TABLE_HOST=HOST)
class GamePageTests(StandaloneWorld, TestCase):
    def test_members_see_tables_and_members(self):
        url = reverse("games:game", args=["nordlicht"])
        self.client.force_login(self.player)
        response = self.client.get(url)
        self.assertContains(
            response, '<h1 class="taflor-page-title">Nordlicht</h1>', html=False
        )
        self.assertContains(response, reverse("table:detail", args=[self.table.pk]))
        for name in ("gm", "player", "viewer", "Anna"):
            self.assertContains(response, f"<td>{name}")
        self.assertNotContains(response, "ga+")
        # Only GMs add tables and remove members.
        self.assertNotContains(response, reverse("games:new_table", args=["nordlicht"]))
        self.assertNotContains(response, "/remove/")

        self.client.force_login(self.gm)
        response = self.client.get(url)
        self.assertContains(response, reverse("games:new_table", args=["nordlicht"]))
        for user in (self.player, self.viewer, self.account.user):
            self.assertContains(
                response, reverse("games:remove_member", args=["nordlicht", user.pk])
            )
        # The only GM can't be removed.
        self.assertNotContains(
            response, reverse("games:remove_member", args=["nordlicht", self.gm.pk])
        )

    def test_strangers_get_404(self):
        for user in (self.stranger, self.other_gm, self.admin):
            with self.subTest(user=user):
                self.client.force_login(user)
                for url in (
                    reverse("games:game", args=["nordlicht"]),
                    reverse("games:new_table", args=["nordlicht"]),
                ):
                    self.assertEqual(self.client.get(url).status_code, 404)
                remove = reverse(
                    "games:remove_member", args=["nordlicht", self.player.pk]
                )
                self.assertEqual(self.client.post(remove).status_code, 404)
        # As for a game that doesn't exist.
        self.client.force_login(self.gm)
        self.assertEqual(
            self.client.get(reverse("games:game", args=["nowhere"])).status_code, 404
        )
        # A public game's page is for its members too.
        self.game.public_view = True
        self.game.save()
        self.client.force_login(self.stranger)
        self.assertEqual(
            self.client.get(reverse("games:game", args=["nordlicht"])).status_code, 404
        )


@override_settings(TABLE_HOST=HOST)
class NewGameTests(StandaloneWorld, TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("TAFLOR_GAMES_CREATORS", None)

    def test_the_creator_leads_the_new_game(self):
        self.client.force_login(self.stranger)
        response = self.client.post(
            reverse("games:new_game"), {"name": "  Die Hexe von Ödland "}
        )
        game = Game.objects.get(name="Die Hexe von Ödland")
        self.assertEqual(game.key, "die-hexe-von-odland")
        self.assertRedirects(response, reverse("games:game", args=[game.key]))
        self.assertEqual(
            list(Membership.objects.filter(game=game).values_list("user", "role")),
            [(self.stranger.pk, "gm")],
        )
        # The same name again gets a key of its own; a name without letters too.
        self.client.post(reverse("games:new_game"), {"name": "Die Hexe von Ödland"})
        self.client.post(reverse("games:new_game"), {"name": "!!!"})
        self.assertTrue(Game.objects.filter(key="die-hexe-von-odland-2").exists())
        self.assertTrue(Game.objects.filter(key="game").exists())

    def test_a_key_taken_meanwhile_is_looked_for_again(self):
        Game.objects.create(key="harbour", name="Harbour")
        taken = mock.Mock(side_effect=["harbour", "harbour-2"])
        self.client.force_login(self.stranger)
        with mock.patch.object(views, "new_key", taken):
            response = self.client.post(reverse("games:new_game"), {"name": "Harbour"})
        self.assertRedirects(response, reverse("games:game", args=["harbour-2"]))
        # Never a free one: the form says so, and nothing is created.
        with mock.patch.object(views, "new_key", return_value="harbour"):
            response = self.client.post(reverse("games:new_game"), {"name": "Harbour"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form"].non_field_errors(),
            ["No free key for this game. Try again."],
        )
        self.assertEqual(Game.objects.filter(name="Harbour").count(), 2)

    def test_a_name_is_needed(self):
        self.client.force_login(self.stranger)
        for name in ("", "   ", "x" * 129):
            with self.subTest(name=name):
                response = self.client.post(reverse("games:new_game"), {"name": name})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertFalse(Membership.objects.filter(user=self.stranger).exists())

    def test_who_may_create_games(self):
        # Game accounts never.
        self.client.force_login(self.account.user)
        self.assertEqual(self.client.get(reverse("games:new_game")).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("games:new_game"), {"name": "Mine"}).status_code,
            403,
        )
        # Instance users by default; only admins once the setting says so.
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(reverse("games:new_game")).status_code, 200)
        os.environ["TAFLOR_GAMES_CREATORS"] = "admins"
        self.assertEqual(self.client.get(reverse("games:new_game")).status_code, 403)
        self.assertNotContains(
            self.client.get(reverse("games:home")), reverse("games:new_game")
        )
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("games:new_game")).status_code, 200)
        self.assertFalse(Game.objects.filter(name="Mine").exists())


@override_settings(TABLE_HOST=HOST)
class NewTableTests(StandaloneWorld, TestCase):
    def test_the_gm_adds_a_table(self):
        url = reverse("games:new_table", args=["nordlicht"])
        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {"name": "Lighthouse"})
        table = Table.objects.get(name="Lighthouse")
        self.assertEqual(table.game, self.game)
        self.assertRedirects(
            response,
            reverse("table:detail", args=[table.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(self.client.post(url, {"name": " "}).status_code, 200)

    def test_players_may_not(self):
        url = reverse("games:new_table", args=["nordlicht"])
        for user in (self.player, self.viewer, self.account.user):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(
                    self.client.post(url, {"name": "Mine"}).status_code, 403
                )
        self.assertFalse(Table.objects.filter(name="Mine").exists())


@override_settings(TABLE_HOST=HOST)
class RemoveMemberTests(StandaloneWorld, TestCase):
    def url(self, user):
        return reverse("games:remove_member", args=["nordlicht", user.pk])

    def test_the_gm_removes_a_member(self):
        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(self.url(self.player)).status_code, 405)
        response = self.client.post(self.url(self.player), follow=True)
        self.assertContains(response, "player is no longer a member.")
        self.assertFalse(
            Membership.objects.filter(game=self.game, user=self.player).exists()
        )
        # Gone is gone: someone who isn't a member is unknown.
        self.assertEqual(self.client.post(self.url(self.player)).status_code, 404)
        self.assertEqual(self.client.post(self.url(self.stranger)).status_code, 404)

    def test_only_gms_remove(self):
        for user in (self.player, self.viewer, self.account.user):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(
                    self.client.post(self.url(self.viewer)).status_code, 403
                )
        self.assertEqual(Membership.objects.filter(game=self.game).count(), 4)

    def test_a_gm_removed_meanwhile_removes_nobody(self):
        # The page saw a GM, but under the lock the requester plays.
        gm_membership = Membership.objects.get(user=self.gm)
        self.client.force_login(self.player)
        with mock.patch.object(views, "gm_membership", return_value=gm_membership):
            response = self.client.post(self.url(self.viewer))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Membership.objects.filter(user=self.viewer).exists())

    def test_a_game_keeps_a_gm(self):
        self.client.force_login(self.gm)
        response = self.client.post(self.url(self.gm), follow=True)
        self.assertContains(response, "A game needs a game master.")
        self.assertTrue(
            Membership.objects.filter(game=self.game, user=self.gm).exists()
        )
        # With a second GM, a GM may leave.
        second = make_user("second-gm")
        Membership.objects.create(game=self.game, user=second, role="gm")
        self.assertRedirects(self.client.post(self.url(self.gm)), reverse("games:home"))
        self.assertFalse(
            Membership.objects.filter(game=self.game, user=self.gm).exists()
        )
