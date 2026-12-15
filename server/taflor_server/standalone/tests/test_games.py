"""The games' pages of the standalone host: home, game page, new game, new
table and removing members."""

import os
from unittest import mock
from urllib.parse import quote

from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from taflor_server import api, locks
from taflor_server.manage import status
from taflor_server.models import AuditEntry, Game, Table
from taflor_server.standalone.games import views
from taflor_server.standalone.models import GameAccount, Membership
from taflor_server.standalone.tests.test_cockpit import picture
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
        # game accounts too.
        login = reverse("accounts:login", args=["nordlicht"])
        for url in (
            reverse("games:game", args=["nordlicht"]),
            reverse("games:new_table", args=["nordlicht"]),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response["Location"], f"{login}?next={quote(url)}")

    def test_the_users_own_games(self):
        Membership.objects.create(game=self.other_game, user=self.player)
        self.log_in(self.player)
        response = self.client.get(reverse("games:home"))
        self.assertContains(response, 'href="/g/nordlicht/"')
        self.assertContains(response, 'href="/g/suedwind/"')
        self.assertContains(response, reverse("games:new_game"))

        self.log_in(self.stranger)
        response = self.client.get(reverse("games:home"))
        self.assertNotContains(response, "/g/")
        self.assertContains(response, "in a game yet")

    def test_a_game_account_goes_to_its_game(self):
        self.log_in(self.account.user)
        self.assertRedirects(
            self.client.get(reverse("games:home")),
            reverse("games:game", args=["nordlicht"]),
        )

    def test_in_german(self):
        self.log_in(self.stranger)
        response = self.client.get(reverse("games:home"), HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(response, "Deine Spiele")
        self.assertContains(response, "Neues Spiel")


@override_settings(TABLE_HOST=HOST)
class GamePageTests(StandaloneWorld, TestCase):
    def test_members_see_tables_and_members(self):
        url = reverse("games:game", args=["nordlicht"])
        self.log_in(self.player)
        response = self.client.get(url)
        self.assertContains(response, "<h1>Nordlicht</h1>", html=False)
        self.assertContains(response, reverse("table:detail", args=[self.table.pk]))
        for name in ("gm", "player", "viewer", "Anna"):
            self.assertContains(response, f'<span class="game-member-name">{name}')
        self.assertNotContains(response, "ga+")
        # Only GMs add tables and remove members.
        self.assertNotContains(response, reverse("games:new_table", args=["nordlicht"]))
        self.assertNotContains(response, "/remove/")

        self.log_in(self.gm)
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

    def test_names_not_ids(self):
        Game.objects.filter(pk=self.game.pk).update(system="standard")
        self.log_in(self.gm)
        response = self.client.get(reverse("games:game", args=["nordlicht"]))
        # The role as the cockpit names it, the system by its title, the id as a tooltip.
        self.assertContains(response, "</span>Game master</span>")
        self.assertContains(response, '<span class="ui-badge" title="standard">')
        self.assertContains(response, "</span>Standard dice</span>")
        self.assertContains(response, "Standard dice, 0 documents")
        # Delete is a quiet button with the table's name for screen readers.
        self.assertContains(response, 'class="ui-iconbtn game-table-delete"')
        self.assertContains(response, f"Delete the table {self.table.name}")
        response = self.client.get(
            reverse("games:game", args=["nordlicht"]), HTTP_ACCEPT_LANGUAGE="de"
        )
        self.assertContains(response, "</span>Standardwürfel</span>")
        self.assertContains(response, "</span>Spielleitung</span>")

    def test_an_empty_game_says_who_sets_up_the_first_table(self):
        Table.objects.filter(game=self.game).delete()
        url = reverse("games:game", args=["nordlicht"])
        self.log_in(self.gm)
        response = self.client.get(url)
        self.assertContains(response, "No tables yet")
        self.assertContains(response, reverse("games:new_table", args=["nordlicht"]))
        self.log_in(self.player)
        self.assertContains(
            self.client.get(url), "The game master hasn't set up a table yet."
        )

    def test_the_gm_sets_a_password_in_a_dialog(self):
        url = reverse("games:game", args=["nordlicht"])
        action = reverse(
            "games:account_password", args=["nordlicht", self.account.user_id]
        )
        self.log_in(self.gm)
        response = self.client.get(url)
        self.assertContains(response, f'data-ui-open="password-{self.account.user_id}"')
        self.assertContains(response, f'<form method="post" action="{action}">')
        self.assertContains(response, 'name="new_password1"')
        self.assertContains(response, 'name="new_password2"')
        self.log_in(self.player)
        self.assertNotContains(self.client.get(url), "new_password1")

    def test_strangers_get_404(self):
        for user in (self.stranger, self.other_gm, self.admin):
            with self.subTest(user=user):
                self.log_in(user)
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
        self.log_in(self.gm)
        self.assertEqual(
            self.client.get(reverse("games:game", args=["nowhere"])).status_code, 404
        )
        # A public game's page is for its members too.
        self.game.public_view = True
        self.game.save()
        self.log_in(self.stranger)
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

    def test_the_systems_by_their_titles(self):
        self.log_in(self.stranger)
        response = self.client.get(reverse("games:new_game"))
        self.assertContains(
            response,
            '<option value="standard" selected>Standard dice</option>',
            html=True,
        )
        self.assertNotContains(response, "Standard dice (standard)")

    def test_the_creator_leads_the_new_game(self):
        self.log_in(self.stranger)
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

    def test_a_new_game_gets_the_same_plugin_lock_as_an_old_one(self):
        self.log_in(self.stranger)
        self.client.post(reverse("games:new_game"), {"name": "Harbour"})
        game = Game.objects.get(name="Harbour")
        self.assertNotIn("plugins", game.settings)
        self.assertEqual(
            locks.resolve(game).entries(), locks.resolve(self.game).entries()
        )

    def test_a_key_taken_meanwhile_is_looked_for_again(self):
        Game.objects.create(key="harbour", name="Harbour")
        taken = mock.Mock(side_effect=["harbour", "harbour-2"])
        self.log_in(self.stranger)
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
        self.log_in(self.stranger)
        for name in ("", "   ", "x" * 129):
            with self.subTest(name=name):
                response = self.client.post(reverse("games:new_game"), {"name": name})
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertFalse(Membership.objects.filter(user=self.stranger).exists())

    def test_who_may_create_games(self):
        # Game accounts never.
        self.log_in(self.account.user)
        self.assertEqual(self.client.get(reverse("games:new_game")).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("games:new_game"), {"name": "Mine"}).status_code,
            403,
        )
        # Instance users by default; only admins once the setting says so.
        self.log_in(self.stranger)
        self.assertEqual(self.client.get(reverse("games:new_game")).status_code, 200)
        os.environ["TAFLOR_GAMES_CREATORS"] = "admins"
        self.assertEqual(self.client.get(reverse("games:new_game")).status_code, 403)
        self.assertNotContains(
            self.client.get(reverse("games:home")), reverse("games:new_game")
        )
        self.log_in(self.admin)
        self.assertEqual(self.client.get(reverse("games:new_game")).status_code, 200)
        self.assertFalse(Game.objects.filter(name="Mine").exists())


@override_settings(TABLE_HOST=HOST)
class CoverTests(StandaloneWorld, TestCase):
    """The cover in New game and on the game page: the cockpit's form and upload path
    (``cockpit_forms``, ``covers``)."""

    def setUp(self):
        import shutil
        import tempfile

        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("TAFLOR_GAMES_CREATORS", None)

    def test_a_new_game_with_one_of_the_covers(self):
        self.log_in(self.stranger)
        page = self.client.get(reverse("games:new_game"))
        self.assertContains(page, 'enctype="multipart/form-data"')
        self.assertContains(page, 'name="art" value="sea"')
        self.client.post(reverse("games:new_game"), {"name": "Ostwind", "art": "sea"})
        game = Game.objects.get(name="Ostwind")
        self.assertEqual((game.cover_art, bool(game.cover)), ("sea", False))

    def test_a_new_game_with_a_picture_of_its_own(self):
        self.log_in(self.stranger)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("games:new_game"), {"name": "Ostwind", "picture": picture()}
            )
        game = Game.objects.get(name="Ostwind")
        self.assertRedirects(response, reverse("games:game", args=[game.key]))
        self.assertTrue(game.cover.name.endswith(".webp"))
        self.assertContains(self.client.get(response.url), game.cover.url)

    def test_a_new_game_without_a_cover_shows_a_default_one(self):
        self.log_in(self.stranger)
        self.client.post(reverse("games:new_game"), {"name": "Ostwind"})
        from taflor_server import covers

        game = Game.objects.get(name="Ostwind")
        self.assertIn(game.cover_art, covers.DEFAULT_COVERS)
        self.assertFalse(game.cover)
        self.assertContains(
            self.client.get(reverse("games:game", args=[game.key])),
            "taflor_ui/img/covers/",
        )

    def test_a_picture_that_isnt_one_leaves_no_game(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.log_in(self.stranger)
        for data in (
            {"picture": SimpleUploadedFile("x.png", b"no picture", "image/png")},
            {"picture": SimpleUploadedFile("x.txt", b"text", "text/plain")},
            {"art": "unknown"},
        ):
            with self.subTest(data=data):
                response = self.client.post(
                    reverse("games:new_game"), {"name": "Ostwind", **data}
                )
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["cover_form"].errors)
        self.assertFalse(Game.objects.filter(name="Ostwind").exists())
        self.assertFalse(AuditEntry.objects.filter(action="game.create").exists())

    def test_the_game_page_offers_its_gms_the_cover_dialog(self):
        page = reverse("games:game", args=["nordlicht"])
        self.log_in(self.gm)
        response = self.client.get(page)
        self.assertContains(response, 'data-ui-open="cover-nordlicht"')
        self.assertContains(
            response, f'action="{reverse("games:cover", args=["nordlicht"])}"'
        )
        self.assertContains(response, '<input type="hidden" name="back" value="game">')
        self.log_in(self.player)
        response = self.client.get(page)
        self.assertNotContains(response, "cover-nordlicht")
        # Everyone sees the cover itself.
        self.assertContains(response, "taflor_ui/img/covers/")


@override_settings(TABLE_HOST=HOST)
class CharactersCardTests(StandaloneWorld, TestCase):
    """The dashboard's characters card is the characters app's (CH-1b). A plain link card stands
    in while the app has none."""

    def test_the_link_card_while_the_app_has_no_card(self):
        page = reverse("games:game", args=["nordlicht"])
        characters = reverse("characters:list", args=["nordlicht"])
        with mock.patch.object(
            views, "characters_card", return_value={"characters_link": True}
        ):
            for user, shown in (
                (self.gm, True),
                (self.player, True),
                (self.viewer, False),
            ):
                with self.subTest(user=user):
                    self.log_in(user)
                    (self.assertContains if shown else self.assertNotContains)(
                        self.client.get(page), f'href="{characters}"'
                    )

    def test_no_card_where_the_app_gives_none(self):
        self.log_in(self.viewer)
        with mock.patch.object(views, "characters_card", return_value={}):
            response = self.client.get(reverse("games:game", args=["nordlicht"]))
        self.assertNotContains(response, 'id="characters"')

    def test_the_apps_card_once_it_has_one(self):
        from taflor_server.standalone.characters import views as characters

        membership = Membership.objects.get(game=self.game, user=self.gm)
        with mock.patch.object(
            characters, "dashboard_context", create=True, return_value={"characters": 1}
        ):
            self.assertEqual(views.characters_card(membership), {"characters": 1})
        with mock.patch.object(
            characters, "dashboard_context", create=True, return_value=None
        ):
            self.assertEqual(views.characters_card(membership), {})


@override_settings(TABLE_HOST=HOST)
class NewTableTests(StandaloneWorld, TestCase):
    def test_the_gm_adds_a_table(self):
        url = reverse("games:new_table", args=["nordlicht"])
        self.log_in(self.gm)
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
                self.log_in(user)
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
        self.log_in(self.gm)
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
                self.log_in(user)
                self.assertEqual(
                    self.client.post(self.url(self.viewer)).status_code, 403
                )
        self.assertEqual(Membership.objects.filter(game=self.game).count(), 4)

    def test_a_gm_removed_meanwhile_removes_nobody(self):
        # The page saw a GM, but under the lock the requester plays.
        gm_membership = Membership.objects.get(user=self.gm)
        self.log_in(self.player)
        with mock.patch.object(views, "gm_membership", return_value=gm_membership):
            response = self.client.post(self.url(self.viewer))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Membership.objects.filter(user=self.viewer).exists())

    def test_a_game_keeps_a_gm(self):
        self.log_in(self.gm)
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


GAME_BACKEND = "taflor_server.standalone.accounts.backends.GameAccountBackend"


@override_settings(TABLE_HOST=HOST)
class DeleteTableTests(StandaloneWorld, TestCase):
    def url(self, table=None):
        return reverse(
            "games:delete_table", args=["nordlicht", (table or self.table).pk]
        )

    def test_the_gm_deletes_a_table_after_a_question(self):
        self.log_in(self.gm)
        game_page = self.client.get(reverse("games:game", args=["nordlicht"]))
        self.assertContains(game_page, self.url())
        response = self.client.get(self.url())
        self.assertContains(response, "Delete the table Harbour?")
        self.assertContains(response, "The table is empty.")
        api.create_object(self.table, None, "note", {"x": 0, "y": 0})
        self.assertContains(self.client.get(self.url()), "Its one object goes with it")
        self.assertTrue(Table.objects.filter(pk=self.table.pk).exists())
        with mock.patch("taflor_server.archived.close_deleted") as close:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(self.url(), follow=True)
        self.assertContains(response, "The table Harbour is deleted.")
        self.assertFalse(Table.objects.filter(pk=self.table.pk).exists())
        close.assert_called_once_with(
            (f"table-{self.table.pk}-gm", f"table-{self.table.pk}-players")
        )
        entry = AuditEntry.objects.get(action="table.delete")
        self.assertEqual(
            (entry.actor, entry.target, entry.game, entry.detail),
            (self.gm, "Harbour", self.game, {"table": self.table.pk}),
        )

    def test_only_the_games_gms(self):
        for user in (self.player, self.viewer, self.account.user):
            with self.subTest(user=user):
                self.log_in(user)
                self.assertEqual(self.client.get(self.url()).status_code, 403)
                self.assertEqual(self.client.post(self.url()).status_code, 403)
                game_page = self.client.get(reverse("games:game", args=["nordlicht"]))
                self.assertNotContains(game_page, self.url())
        for user in (self.stranger, self.other_gm):
            with self.subTest(user=user):
                self.log_in(user)
                self.assertEqual(self.client.post(self.url()).status_code, 404)
        self.assertTrue(Table.objects.filter(pk=self.table.pk).exists())
        self.assertFalse(AuditEntry.objects.filter(action="table.delete").exists())

    def test_a_table_of_another_game_is_unknown(self):
        other = Table.objects.create(game=self.other_game, name="Quay")
        self.log_in(self.gm)
        self.assertEqual(self.client.post(self.url(other)).status_code, 404)
        self.assertTrue(Table.objects.filter(pk=other.pk).exists())


@override_settings(TABLE_HOST=HOST)
class LockedMembersTests(StandaloneWorld, TestCase):
    def test_the_members_are_locked_in_one_order(self):
        """Every GM change locks the rows by pk, so two changes can't wait on each
        other (a deadlock that PostgreSQL would end by aborting one)."""
        with transaction.atomic(), CaptureQueriesContext(connection) as queries:
            members = views.locked_members(self.game, self.gm)
        (locking,) = [q["sql"] for q in queries if "FOR UPDATE" in q["sql"]]
        table = connection.ops.quote_name(Membership._meta.db_table)
        column = connection.ops.quote_name(Membership._meta.pk.column)
        self.assertIn(f"ORDER BY {table}.{column} ASC", locking)
        self.assertEqual([m.pk for m in members], sorted(m.pk for m in members))


@override_settings(TABLE_HOST=HOST)
class ChangeRoleTests(StandaloneWorld, TestCase):
    def url(self, user):
        return reverse("games:change_role", args=["nordlicht", user.pk])

    def role(self, user):
        return Membership.objects.get(game=self.game, user=user).role

    def test_the_gm_makes_a_player_a_second_gm(self):
        self.log_in(self.gm)
        self.assertEqual(self.client.get(self.url(self.player)).status_code, 405)
        with mock.patch.object(views.api, "members_changed") as changed:
            response = self.client.post(
                self.url(self.player), {"role": "gm"}, follow=True
            )
        self.assertContains(response, "player is now a game master.")
        self.assertEqual(self.role(self.player), "gm")
        changed.assert_called_once_with(self.table)
        entry = AuditEntry.objects.get(action="member.role")
        self.assertEqual(
            (entry.actor, entry.target, entry.game, entry.detail),
            (
                self.gm,
                "player",
                self.game,
                {"user": self.player.pk, "from": "player", "to": "gm"},
            ),
        )
        # The new GM leads too: they may change roles and delete tables.
        self.log_in(self.player)
        self.client.post(self.url(self.viewer), {"role": "player"})
        self.assertEqual(self.role(self.viewer), "player")

    def test_only_gms_change_roles(self):
        for user in (self.player, self.viewer, self.account.user):
            with self.subTest(user=user):
                self.log_in(user)
                # Not even their own: a player can't make themselves a GM.
                for target in (user, self.viewer):
                    response = self.client.post(self.url(target), {"role": "gm"})
                    self.assertEqual(response.status_code, 403)
        self.log_in(self.other_gm)
        self.assertEqual(
            self.client.post(self.url(self.player), {"role": "gm"}).status_code, 404
        )
        self.assertEqual(
            Membership.objects.filter(game=self.game, role="gm").count(), 1
        )
        self.assertFalse(AuditEntry.objects.filter(action="member.role").exists())

    def test_a_game_keeps_a_gm(self):
        self.log_in(self.gm)
        response = self.client.post(self.url(self.gm), {"role": "player"}, follow=True)
        self.assertContains(response, "A game needs a game master.")
        self.assertEqual(self.role(self.gm), "gm")
        # The last GM's row has no role select.
        page = self.client.get(reverse("games:game", args=["nordlicht"]))
        self.assertNotContains(page, self.url(self.gm))
        self.assertContains(page, self.url(self.player))
        # With a second GM, a GM may step down, and then leads nothing.
        Membership.objects.filter(user=self.player).update(role="gm")
        self.client.post(self.url(self.gm), {"role": "player"})
        self.assertEqual(self.role(self.gm), "player")
        self.assertEqual(
            self.client.post(self.url(self.viewer), {"role": "gm"}).status_code, 403
        )

    def test_a_gm_demoted_meanwhile_changes_nothing(self):
        gm_membership = Membership.objects.get(user=self.gm)
        self.log_in(self.player)
        with mock.patch.object(views, "gm_membership", return_value=gm_membership):
            response = self.client.post(self.url(self.player), {"role": "gm"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.role(self.player), "player")

    def test_unknown_roles_and_members(self):
        self.log_in(self.gm)
        for role in ("admin", "denied", ""):
            with self.subTest(role=role):
                response = self.client.post(
                    self.url(self.player), {"role": role}, follow=True
                )
                self.assertContains(
                    response, "That role isn&#x27;t one a member can have."
                )
        self.assertEqual(self.role(self.player), "player")
        self.assertEqual(
            self.client.post(self.url(self.stranger), {"role": "gm"}).status_code, 404
        )
        self.assertFalse(Membership.objects.filter(user=self.stranger).exists())


@override_settings(TABLE_HOST=HOST)
class AccountPasswordTests(StandaloneWorld, TestCase):
    NEW = "a-new-long-password-2"

    def url(self, user):
        return reverse("games:account_password", args=["nordlicht", user.pk])

    def post(self, user, password=NEW, again=None):
        return self.client.post(
            self.url(user),
            {"new_password1": password, "new_password2": again or password},
        )

    def test_the_gm_sets_a_new_password(self):
        player_client = self.client_class()
        player_client.force_login(self.account.user, backend=GAME_BACKEND)
        self.log_in(self.gm)
        page = self.client.get(reverse("games:game", args=["nordlicht"]))
        self.assertContains(page, self.url(self.account.user))
        self.assertContains(
            self.client.get(self.url(self.account.user)), "A new password for Anna"
        )
        response = self.client.post(
            self.url(self.account.user),
            {"new_password1": self.NEW, "new_password2": self.NEW},
            follow=True,
        )
        self.assertContains(response, "Anna has a new password.")
        self.account.user.refresh_from_db()
        self.assertTrue(self.account.user.check_password(self.NEW))
        # The account's open session ended.
        self.assertEqual(
            player_client.get(reverse("games:game", args=["nordlicht"])).status_code,
            302,
        )
        entry = AuditEntry.objects.get(action="game_account.password")
        self.assertEqual(
            (entry.actor, entry.target, entry.game, entry.detail),
            (self.gm, "Anna", self.game, {"user": self.account.user_id}),
        )
        self.assertNotIn(self.NEW, str(entry.detail))

    def test_the_password_validators_run(self):
        self.log_in(self.gm)
        response = self.post(self.account.user, "anna")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "too short")
        response = self.post(self.account.user, self.NEW, "something-else-entirely")
        self.assertEqual(response.status_code, 200)
        self.account.user.refresh_from_db()
        self.assertTrue(self.account.user.check_password("a-long-password-1"))

    def test_only_the_games_gms(self):
        for user in (self.player, self.viewer):
            with self.subTest(user=user):
                self.log_in(user)
                self.assertEqual(self.post(self.account.user).status_code, 403)
        self.log_in(self.other_gm)
        self.assertEqual(self.post(self.account.user).status_code, 404)
        self.account.user.refresh_from_db()
        self.assertTrue(self.account.user.check_password("a-long-password-1"))
        self.assertFalse(
            AuditEntry.objects.filter(action="game_account.password").exists()
        )

    def test_only_game_accounts_that_dont_lead(self):
        self.log_in(self.gm)
        # An instance account has its own reset, a stranger's isn't the GM's to touch.
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.assertEqual(self.post(user).status_code, 404)
        # Another game's account.
        elsewhere = GameAccount.create_account(
            self.other_game, "Bo", "a-long-password-3"
        )
        Membership.objects.create(game=self.other_game, user=elsewhere.user)
        self.assertEqual(self.post(elsewhere.user).status_code, 404)
        # A fellow GM's account stays theirs, and a GM uses their own password page.
        Membership.objects.filter(user=self.account.user).update(role="gm")
        self.assertEqual(self.post(self.account.user).status_code, 404)
        self.log_in(self.account.user)
        self.assertEqual(self.post(self.account.user).status_code, 404)
        self.account.user.refresh_from_db()
        self.assertTrue(self.account.user.check_password("a-long-password-1"))

    def test_a_game_account_that_leads_sets_one_for_a_player(self):
        second = GameAccount.create_account(self.game, "Bo", "a-long-password-3")
        Membership.objects.create(game=self.game, user=second.user)
        Membership.objects.filter(user=self.account.user).update(role="gm")
        self.log_in(self.account.user)
        self.assertEqual(self.post(second.user).status_code, 302)
        second.user.refresh_from_db()
        self.assertTrue(second.user.check_password(self.NEW))


@override_settings(TABLE_HOST=HOST)
class ManageLinkTests(StandaloneWorld, TestCase):
    def test_the_game_page_links_the_management_for_gms_and_admins(self):
        manage = reverse("manage_game:index", args=["nordlicht"])
        Membership.objects.create(game=self.game, user=self.admin, role="player")
        page = reverse("games:game", args=["nordlicht"])
        for user, shown in (
            (self.gm, True),
            (self.admin, True),
            (self.player, False),
            (self.account.user, False),
        ):
            with self.subTest(user=user):
                self.log_in(user)
                response = self.client.get(page)
                (self.assertContains if shown else self.assertNotContains)(
                    response, f'href="{manage}"'
                )
        # A game account that leads still stays out of the management UI.
        Membership.objects.filter(user=self.account.user).update(role="gm")
        self.log_in(self.account.user)
        self.assertNotContains(self.client.get(page), f'href="{manage}"')

    def test_the_dashboard_links_each_section_of_the_settings(self):
        manage = reverse("manage_game:index", args=["nordlicht"])
        page = reverse("games:game", args=["nordlicht"])
        self.log_in(self.gm)
        response = self.client.get(page)
        for section in ("plugins", "system", "skin", "export", "archive"):
            self.assertContains(response, f'href="{manage}#{section}"')
        self.log_in(self.player)
        response = self.client.get(page)
        self.assertIsNone(response.context["settings"])
        self.assertNotContains(response, f"{manage}#")

    def test_the_hosts_links_for_the_management(self):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory

        from taflor_server.standalone.host import StandaloneHost
        from taflor_server.standalone.models import InstanceSetting

        host = StandaloneHost()

        def request(user):
            request = RequestFactory().get("/")
            request.user = user
            return request

        new_game = reverse("games:new_game")
        dashboard = reverse("games:game", args=["nordlicht"])
        for user, new_url, game_url in (
            (self.admin, new_game, None),
            (self.gm, new_game, dashboard),
            (self.player, new_game, dashboard),
            (self.stranger, new_game, None),
            (self.account.user, None, dashboard),
            (AnonymousUser(), None, None),
        ):
            with self.subTest(user=user):
                self.assertEqual(host.new_game_url(request(user)), new_url)
                self.assertEqual(host.game_url(request(user), self.game), game_url)
        InstanceSetting.objects.create(key="games.creators", value="admins")
        self.assertIsNone(host.new_game_url(request(self.gm)))
        self.assertEqual(host.new_game_url(request(self.admin)), new_game)

    def test_your_games_links_the_management(self):
        index = reverse("manage:index")
        # Nothing needs a look (pinned): with a count the admin's link would lead to Status.
        nothing = status.Status(url=reverse("manage:dashboard"))
        for user, shown in ((self.admin, True), (self.gm, True), (self.player, False)):
            with (
                self.subTest(user=user),
                mock.patch.object(
                    status,
                    "for_request",
                    return_value=nothing if user == self.admin else None,
                ),
            ):
                self.log_in(user)
                response = self.client.get(reverse("games:home"))
                (self.assertContains if shown else self.assertNotContains)(
                    response, f'href="{index}"'
                )


@override_settings(TABLE_HOST=HOST)
class HeaderTests(StandaloneWorld, TestCase):
    def test_the_header_links_the_password_page(self):
        # An account without a password (an OIDC login made it) has no password page to link.
        self.log_in(self.player)
        response = self.client.get(reverse("games:home"))
        self.assertNotContains(response, 'href="/accounts/password_change/"')
        self.player.set_password("a-long-password-1")
        self.player.save()
        self.log_in(self.player)
        # An instance account's account page links it, the header links the account page.
        response = self.client.get(reverse("games:home"))
        self.assertNotContains(response, 'href="/accounts/password_change/"')
        self.assertContains(response, 'href="/accounts/logins/"')
        self.assertContains(
            self.client.get("/accounts/logins/"), 'href="/accounts/password_change/"'
        )
        # A game account has no account page: the header keeps its password page.
        self.log_in(self.account.user)
        response = self.client.get(reverse("games:game", args=["nordlicht"]))
        self.assertContains(response, 'href="/g/nordlicht/password/"')
        self.assertNotContains(response, 'href="/accounts/password_change/"')
        self.client.logout()
        response = self.client.get(reverse("login"))
        self.assertNotContains(response, "password_change")

    def test_the_sites_password_page_is_the_instances_own(self):
        self.player.set_password("password")
        self.player.save()
        self.log_in(self.player)
        response = self.client.get(reverse("password_change"))
        self.assertContains(response, "taflor_standalone/pages.css")
        self.assertNotContains(response, "admin/css")
        response = self.client.post(
            reverse("password_change"),
            {
                "old_password": "password",
                "new_password1": "a-new-long-password-2",
                "new_password2": "a-new-long-password-2",
            },
            follow=True,
        )
        self.assertContains(response, "Password changed")

    def test_the_login_pages_wear_the_pages_style(self):
        for url in (reverse("login"), reverse("accounts:login", args=["nordlicht"])):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), "taflor_standalone/pages.css")
