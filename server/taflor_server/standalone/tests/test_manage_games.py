"""The Games screen on the standalone host (SPEC §11.1): who sees which game, a game's plugin
lock, skin and real dice, archive and restore, "New game" and "update all games"."""

import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from django.urls import reverse

from taflor_server import dice, locks
from taflor_server.consumers import CLOSE_DENIED
from taflor_server.installs import staging, validate
from taflor_server.installs.storage import plugins_root
from taflor_server.installs.tests.archives import plugin
from taflor_server.manage import plugin_errors
from taflor_server.models import AuditEntry, Game, PluginRecord, Table, TableObject
from taflor_server.standalone.host import StandaloneHost
from taflor_server.standalone.models import Membership
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld
from taflor_server.testing.sockets import TableSocketTestMixin

GAMES = reverse("manage:games")
INSTALLS = {
    "plugins": {
        "sources": ["bundled", "zip"],
        "allow_tiers": ["content", "skin", "iframe"],
        "gm_may_install": ["content", "skin"],
    }
}


def page(game):
    return reverse("manage_game:index", args=[game.key])


def plugin_url(game):
    return reverse("manage_game:plugin", args=[game.key])


def dice_url(game):
    return reverse("manage_game:dice", args=[game.key])


class KeepsDiceHost(StandaloneHost):
    """A host that keeps the real dice itself, as PhaseSix does."""

    def manual_rolls(self, table):
        return "all"


def skin_plugin(version="1.0.0"):
    return plugin(
        {"skins.json": {"harbour": {"label": "Harbour"}}},
        id="harbour-skin",
        version=version,
        contributes={"skins": {"names": ["harbour"], "data": "skins.json"}},
    )


@override_settings(TABLE_HOST=HOST, TABLE_PLUGINS=INSTALLS)
class GamesTestCase(StandaloneWorld, TestCase):
    def setUp(self):
        super().setUp()
        self.data_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data_dir, True)
        data = override_settings(TABLE_DATA_DIR=str(self.data_dir))
        data.enable()
        self.addCleanup(data.disable)
        locks.forget_installed_assets()
        self.addCleanup(locks.forget_installed_assets)
        cache.clear()
        self.addCleanup(cache.clear)

    def install(self, files, game=None):
        checked = validate.check(files)
        root = plugins_root()
        staged = staging.stage(root, checked, source={"type": "zip"})
        staging.commit(root, staged, game=game.key if game else None)
        return PluginRecord.objects.create(
            plugin_id=checked.id,
            version=checked.version,
            kind=checked.kind,
            tier=checked.tier,
            sha256=checked.sha256,
            manifest=checked.manifest,
            game=game,
            source={"type": "zip"},
        )

    def change(self, game, action, plugin_id, version="", **extra):
        return self.client.post(
            plugin_url(game),
            {"action": action, "plugin": plugin_id, "version": version, **extra},
        )

    def pins(self, game):
        return locks.stored(Game.objects.get(pk=game.pk))["pins"]


class AccessTests(GamesTestCase):
    def test_strangers_and_players_are_refused(self):
        self.assertEqual(self.client.get(GAMES).status_code, 302)
        for user in (self.player, self.stranger, self.account.user):
            self.log_in(user)
            with self.subTest(user=user.username):
                self.assertEqual(self.client.get(page(self.game)).status_code, 403)
        # Who may create games opens the list, for "New game" and the import (§11.4),
        # with none of the games they don't lead.
        for user in (self.player, self.stranger):
            self.log_in(user)
            with self.subTest(user=user.username):
                response = self.client.get(GAMES)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(list(response.context["games"]), [])
        self.log_in(self.account.user)
        self.assertEqual(self.client.get(GAMES).status_code, 403)
        self.log_in(self.player)
        with mock.patch(
            "taflor_server.standalone.games.views.may_create_games", return_value=False
        ):
            self.assertEqual(self.client.get(GAMES).status_code, 403)

    def test_a_gm_sees_their_own_games_only(self):
        self.log_in(self.gm)
        response = self.client.get(GAMES)
        self.assertEqual([g.pk for g in response.context["games"]], [self.game.pk])
        self.assertNotContains(response, "Südwind")
        self.assertNotIn("update_form", response.context)
        self.assertEqual(self.client.get(page(self.game)).status_code, 200)

    def test_another_games_page_and_changes_answer_404(self):
        self.log_in(self.gm)
        other = self.other_game
        self.assertEqual(self.client.get(page(other)).status_code, 404)
        self.assertEqual(self.change(other, "disable", "pings").status_code, 404)
        for name in ("manage_game:skin", "manage_game:archive", "manage_game:remove"):
            url = reverse(name, args=[other.key])
            self.assertEqual(self.client.post(url, {}).status_code, 404)
        # The same answer as for a game that doesn't exist.
        missing = reverse("manage_game:index", args=["no-such-game"])
        self.assertEqual(self.client.get(missing).status_code, 404)
        self.assertEqual(
            locks.stored(Game.objects.get(pk=other.pk)), locks.stored(other)
        )
        self.assertFalse(AuditEntry.objects.filter(game=other).exists())

    def test_an_admin_sees_every_game(self):
        self.log_in(self.admin)
        response = self.client.get(GAMES)
        self.assertEqual(
            {g.pk for g in response.context["games"]},
            {self.game.pk, self.other_game.pk},
        )
        self.assertEqual(self.client.get(page(self.other_game)).status_code, 200)

    def test_the_screen_is_in_the_navigation_and_reads_only_by_get(self):
        self.log_in(self.gm)
        self.assertContains(self.client.get(reverse("manage:audit")), GAMES)
        self.assertEqual(self.client.post(GAMES).status_code, 405)
        self.assertEqual(self.client.get(plugin_url(self.game)).status_code, 405)


class PluginTests(GamesTestCase):
    def test_a_gm_switches_an_installed_plugin_on_and_off(self):
        self.install(plugin(version="1.0.0"))
        self.install(plugin(version="1.1.0"))
        self.log_in(self.gm)
        page_before = self.client.get(page(self.game))
        self.assertContains(page_before, "moss")
        response = self.change(self.game, "enable", "moss", "1.0.0")
        self.assertRedirects(response, f"{page(self.game)}?saved=enable")
        self.assertEqual(self.pins(self.game), {"moss": "1.0.0"})
        self.change(self.game, "pin", "moss", "1.1.0")
        self.assertEqual(self.pins(self.game), {"moss": "1.1.0"})
        self.change(self.game, "disable", "moss")
        self.assertEqual(self.pins(self.game), {})
        actions = list(
            AuditEntry.objects.filter(game=self.game)
            .order_by("pk")
            .values_list("action", flat=True)
        )
        self.assertEqual(actions, ["plugin.enable", "plugin.update", "plugin.disable"])

    def test_a_bundled_plugin_goes_off_and_on(self):
        self.log_in(self.gm)
        bundled_id = "pings"
        self.change(self.game, "disable", bundled_id)
        self.assertIn(
            bundled_id, locks.stored(Game.objects.get(pk=self.game.pk))["off"]
        )
        self.change(self.game, "enable", bundled_id)
        self.assertNotIn("plugins", Game.objects.get(pk=self.game.pk).settings)

    def test_a_refusal_shows_its_reason(self):
        self.install(plugin(id="glow", requires=[{"id": "spark", "version": "^1.0"}]))
        self.log_in(self.gm)
        response = self.change(self.game, "enable", "glow")
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "spark", status_code=409)
        self.assertEqual(self.pins(self.game), {})

    def test_a_locked_plugin_is_read_only_here(self):
        self.install(plugin(version="1.0.0"))
        self.install(plugin(version="1.1.0"))
        self.log_in(self.gm)
        self.change(self.game, "enable", "moss", "1.0.0")
        locked = {"plugins": {**INSTALLS["plugins"], "locked": ["moss", "pings"]}}
        with override_settings(TABLE_PLUGINS=locked):
            response = self.client.get(page(self.game))
            self.assertContains(response, "Set by the operator", count=2)
            for form in ('id="pin-moss"', 'value="moss"', 'value="pings"'):
                self.assertNotContains(response, form)
            # No POST gets past it either (review M2-11a): another version, the newest,
            # off and on again, and a bundled plugin.
            for change in (
                ("pin", "moss", "1.1.0"),
                ("enable", "moss", "1.1.0"),
                ("enable", "moss", ""),
                ("disable", "moss", ""),
                ("disable", "pings", ""),
            ):
                with self.subTest(change=change):
                    response = self.change(self.game, *change)
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.context["refused"]["code"], "locked")
        self.assertEqual(self.pins(self.game), {"moss": "1.0.0"})
        self.assertNotIn("pings", locks.stored(self.game)["off"])

    def test_the_gm_sees_how_many_objects_dont_fit(self):
        from taflor_server.tests.test_kind_recheck import strict_lamp
        from taflor_server.tests.test_plugin_kinds import LAMP, lamp

        self.install(lamp())
        self.install(strict_lamp())
        tiers = {"plugins": {**INSTALLS["plugins"], "allow_tiers": ["module"]}}
        with override_settings(TABLE_PLUGINS=tiers):
            self.log_in(self.gm)
            self.change(self.game, "enable", "glow", "1.0.0")
            for glow in (2, 3, 1):
                TableObject.objects.create(
                    table=self.table, kind=LAMP, x=0, y=0, data={"glow": glow}
                )
            self.assertNotContains(self.client.get(page(self.game)), "placeholder")
            response = self.change(self.game, "pin", "glow", "2.0.0")
            self.assertRedirects(response, f"{page(self.game)}?saved=pin")
            self.assertContains(
                self.client.get(page(self.game)),
                "2 objects of the game don't fit this version and show as "
                "placeholders.",
            )

    def test_a_crafted_change_is_refused(self):
        self.log_in(self.gm)
        response = self.change(self.game, "delete", "pings")
        self.assertEqual(response.status_code, 400)


class SkinTests(GamesTestCase):
    def test_the_skin_of_a_switched_on_plugin(self):
        self.install(skin_plugin())
        self.log_in(self.gm)
        url = reverse("manage_game:skin", args=[self.game.key])
        # Not on yet: no such choice.
        self.assertEqual(
            self.client.post(url, {"skin": "harbour-skin:harbour"}).status_code, 400
        )
        self.change(self.game, "enable", "harbour-skin")
        response = self.client.post(url, {"skin": "harbour-skin:harbour"})
        self.assertRedirects(response, f"{page(self.game)}?saved=skin")
        self.assertEqual(Game.objects.get(pk=self.game.pk).skin, "harbour-skin:harbour")
        row = AuditEntry.objects.get(action="setting.change")
        self.assertEqual(
            (row.target, row.game, row.detail["to"]),
            ("skin", self.game, "harbour-skin:harbour"),
        )
        # The table page wears it.
        config = self.client.get(reverse("table:detail", args=[self.table.pk])).context[
            "config"
        ]
        self.assertEqual(config["host"]["theme"]["skin"], "harbour-skin:harbour")
        # And the lock change kept it.
        self.assertEqual(self.pins(self.game), {"harbour-skin": "1.0.0"})
        self.client.post(url, {"skin": ""})
        self.assertEqual(Game.objects.get(pk=self.game.pk).skin, "")


class RealDiceTests(GamesTestCase):
    def stored(self, game):
        return Game.objects.get(pk=game.pk).settings.get("manual_rolls")

    def shown(self, game):
        return self.client.get(page(game)).context["dice_form"]["manual_rolls"].value()

    def table_reads(self):
        config = self.client.get(reverse("table:detail", args=[self.table.pk])).context[
            "config"
        ]
        return config["host"]["dice"]["manualRolls"]

    def test_the_gm_sets_and_changes_the_real_dice(self):
        Game.objects.filter(pk=self.game.pk).update(
            settings={"skin": "harbour-skin:harbour"}
        )
        self.log_in(self.gm)
        self.assertEqual(self.shown(self.game), "none")
        self.assertContains(self.client.get(page(self.game)), "Real dice")
        response = self.client.post(dice_url(self.game), {"manual_rolls": "all"})
        self.assertRedirects(response, f"{page(self.game)}?saved=dice")
        self.assertEqual(self.stored(self.game), "all")
        self.assertEqual(self.shown(self.game), "all")
        # The tables follow at once: the socket and the page read the setting afresh.
        self.assertEqual(dice.manual_rolls(Table.objects.get(pk=self.table.pk)), "all")
        self.assertEqual(self.table_reads(), "all")
        row = AuditEntry.objects.get(action="setting.change")
        self.assertEqual(
            (row.target, row.game, row.actor, row.detail),
            ("manual_rolls", self.game, self.gm, {"from": "none", "to": "all"}),
        )
        self.client.post(dice_url(self.game), {"manual_rolls": "initiative"})
        self.assertEqual(self.stored(self.game), "initiative")
        self.assertEqual(self.table_reads(), "initiative")
        # Off leaves no key behind, and the other settings stay.
        self.client.post(dice_url(self.game), {"manual_rolls": "none"})
        self.assertEqual(
            Game.objects.get(pk=self.game.pk).settings, {"skin": "harbour-skin:harbour"}
        )
        self.assertEqual(self.table_reads(), "none")
        # Saving the same value again writes nothing.
        self.client.post(dice_url(self.game), {"manual_rolls": "none"})
        self.assertEqual(AuditEntry.objects.filter(action="setting.change").count(), 3)

    def test_a_value_the_form_doesnt_offer_is_refused(self):
        self.log_in(self.gm)
        for data in ({"manual_rolls": "sometimes"}, {}):
            with self.subTest(data=data):
                response = self.client.post(dice_url(self.game), data)
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.context["dice_form"].errors)
        self.assertIsNone(self.stored(self.game))
        self.assertFalse(AuditEntry.objects.filter(action="setting.change").exists())

    def test_only_the_games_gm_or_an_admin_sets_them(self):
        url = dice_url(self.game)
        response = self.client.post(url, {"manual_rolls": "all"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response["Location"])
        for user in (self.player, self.stranger, self.account.user):
            self.log_in(user)
            with self.subTest(user=user.username):
                self.assertEqual(
                    self.client.post(url, {"manual_rolls": "all"}).status_code, 403
                )
        # A GM of another game learns nothing of this one.
        self.log_in(self.gm)
        other = dice_url(self.other_game)
        self.assertEqual(
            self.client.post(other, {"manual_rolls": "all"}).status_code, 404
        )
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertIsNone(self.stored(self.game))
        self.assertIsNone(self.stored(self.other_game))
        # The instance admin sets them for any game.
        self.log_in(self.admin)
        self.assertEqual(
            self.client.post(other, {"manual_rolls": "initiative"}).status_code, 302
        )
        self.assertEqual(self.stored(self.other_game), "initiative")

    def test_the_page_says_when_the_system_asks_for_more(self):
        self.log_in(self.gm)
        self.assertIsNone(self.client.get(page(self.game)).context["dice_forced"])
        with mock.patch.object(dice, "manual_rolls", return_value="all"):
            response = self.client.get(page(self.game))
        self.assertEqual(response.context["dice_forced"], "for every roll")
        self.assertContains(response, "asks for real dice for every roll")

    @override_settings(TABLE_HOST=f"{__name__}.KeepsDiceHost")
    def test_a_host_that_keeps_the_real_dice_itself_gets_no_setting(self):
        self.log_in(self.gm)
        response = self.client.get(page(self.game))
        self.assertIsNone(response.context["dice_form"])
        self.assertNotContains(response, 'id="dice"')
        self.assertEqual(
            self.client.post(dice_url(self.game), {"manual_rolls": "all"}).status_code,
            404,
        )
        self.assertIsNone(self.stored(self.game))


class ArchiveTests(TableSocketTestMixin, GamesTestCase):
    def test_archive_and_restore(self):
        self.log_in(self.gm)
        url = reverse("manage_game:archive", args=[self.game.key])
        self.assertRedirects(
            self.client.post(url, {"action": "archive"}),
            f"{page(self.game)}?saved=archive",
        )
        self.assertIsNotNone(Game.objects.get(pk=self.game.pk).archived_at)
        listing = self.client.get(GAMES)
        self.assertEqual(listing.context["games"], [])
        self.assertEqual([g.pk for g in listing.context["archived"]], [self.game.pk])
        # Its tables don't open, and the page names neither the table nor the game.
        table_page = self.client.get(reverse("table:detail", args=[self.table.pk]))
        self.assertEqual(table_page.status_code, 410)
        self.assertNotContains(table_page, "Harbour", status_code=410)
        self.assertNotContains(table_page, "Nordlicht", status_code=410)
        socket = self.sockets.open(Table.objects.get(pk=self.table.pk), self.gm)
        socket.connect()
        self.assertEqual(
            socket.receive_output(), {"type": "websocket.close", "code": CLOSE_DENIED}
        )
        # The home page leaves it out.
        self.assertNotContains(self.client.get(reverse("games:home")), "Nordlicht")
        self.client.post(url, {"action": "restore"})
        self.assertIsNone(Game.objects.get(pk=self.game.pk).archived_at)
        self.assertEqual(
            self.client.get(reverse("table:detail", args=[self.table.pk])).status_code,
            200,
        )
        self.assertEqual(
            list(
                AuditEntry.objects.order_by("pk")
                .values_list("action", flat=True)
                .exclude(action="login")
            ),
            ["game.archive", "game.restore"],
        )


class NewGameTests(GamesTestCase):
    """One way to start a game: the standalone host names its own page (``new_game_url``),
    and the screen's form is for hosts without one."""

    def test_the_list_leads_to_the_games_own_page(self):
        new_game = reverse("games:new_game")
        for user in (self.admin, self.gm):
            with self.subTest(user=user):
                self.log_in(user)
                response = self.client.get(GAMES)
                self.assertContains(response, f'href="{new_game}"')
                self.assertNotIn("new_form", response.context)
                self.assertEqual(
                    self.client.post(
                        reverse("manage:new_game"), {"name": "Ostwind"}
                    ).status_code,
                    404,
                )
        self.assertFalse(Game.objects.filter(name="Ostwind").exists())

    def test_the_games_own_page_writes_the_audit_row(self):
        self.log_in(self.admin)
        response = self.client.post(reverse("games:new_game"), {"name": "Ostwind"})
        game = Game.objects.get(name="Ostwind")
        self.assertRedirects(response, reverse("games:game", args=[game.key]))
        self.assertTrue(
            Membership.objects.filter(game=game, user=self.admin, role="gm").exists()
        )
        row = AuditEntry.objects.get(action="game.create")
        self.assertEqual(
            (row.target, row.game, row.actor), (game.key, game, self.admin)
        )

    def test_a_host_without_a_page_of_its_own_offers_the_form(self):
        self.log_in(self.admin)
        with mock.patch.object(
            StandaloneHost, "new_game_url", lambda host, request: None
        ):
            response = self.client.get(GAMES)
            self.assertIn("new_form", response.context)
            self.assertContains(response, 'href="#new-game"')
            response = self.client.post(reverse("manage:new_game"), {"name": "Ostwind"})
        game = Game.objects.get(name="Ostwind")
        self.assertRedirects(response, page(game))
        self.assertTrue(
            Membership.objects.filter(game=game, user=self.admin, role="gm").exists()
        )
        row = AuditEntry.objects.get(action="game.create")
        self.assertEqual((row.target, row.game), (game.key, game))

    def test_not_where_only_admins_may(self):
        from taflor_server.standalone.models import InstanceSetting

        InstanceSetting.objects.create(key="games.creators", value="admins")
        self.log_in(self.gm)
        self.assertNotContains(
            self.client.get(GAMES), f'href="{reverse("games:new_game")}"'
        )
        response = self.client.post(reverse("manage:new_game"), {"name": "Ostwind"})
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "may not create games", status_code=403)
        self.assertFalse(Game.objects.filter(name="Ostwind").exists())

    def test_a_host_without_the_hooks_offers_none(self):
        self.log_in(self.admin)
        with (
            mock.patch.object(StandaloneHost, "manage_create_game", None),
            mock.patch.object(
                StandaloneHost, "new_game_url", lambda host, request: None
            ),
        ):
            response = self.client.get(GAMES)
            self.assertNotIn("new_form", response.context)
            self.assertNotContains(response, "#new-game")
            self.assertEqual(
                self.client.post(reverse("manage:new_game"), {"name": "X"}).status_code,
                404,
            )

    def test_a_link_that_is_no_url_is_a_configuration_error(self):
        self.log_in(self.admin)
        for url in ("javascript:alert(1)", " /games/new/", ""):
            with (
                self.subTest(url=url),
                mock.patch.object(StandaloneHost, "new_game_url", return_value=url),
                self.assertRaises(ImproperlyConfigured),
            ):
                self.client.get(GAMES)


class ListTests(GamesTestCase):
    def test_cards_and_a_search_by_name_or_key(self):
        self.log_in(self.admin)
        response = self.client.get(GAMES)
        self.assertContains(response, f'href="{page(self.game)}"')
        self.assertContains(response, f'href="{page(self.other_game)}"')
        for query in ("nord", "NORDLICHT", "licht"):
            with self.subTest(query=query):
                response = self.client.get(GAMES, {"q": query})
                self.assertEqual(response.context["games"], [self.game])
                self.assertContains(response, f'value="{query}"')
        response = self.client.get(GAMES, {"q": "ostwind"})
        self.assertEqual(response.context["games"], [])
        self.assertContains(response, "No game matches")

    def test_a_gm_searches_only_their_games(self):
        self.log_in(self.gm)
        self.assertEqual(self.client.get(GAMES, {"q": "wind"}).context["games"], [])


class WayBackTests(GamesTestCase):
    def test_the_screen_links_the_games_page_for_its_members(self):
        dashboard = reverse("games:game", args=[self.game.key])
        self.log_in(self.gm)
        self.assertContains(self.client.get(page(self.game)), f'href="{dashboard}"')
        # An admin who doesn't play in the game: that page would answer 404.
        self.log_in(self.admin)
        response = self.client.get(page(self.game))
        self.assertIsNone(response.context["game_url"])
        self.assertNotContains(response, f'href="{dashboard}"')


class UpdateAllTests(GamesTestCase):
    def test_an_admin_moves_every_game(self):
        self.install(plugin(version="1.0.0"))
        for game in (self.game, self.other_game):
            locks.enable(game, "moss", "1.0.0")
        self.install(plugin(version="2.0.0"))
        self.log_in(self.admin)
        response = self.client.post(
            reverse("manage:update_all"), {"target": "moss@2.0.0"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "2 games now use moss 2.0.0.")
        for game in (self.game, self.other_game):
            self.assertEqual(self.pins(game), {"moss": "2.0.0"})

    def test_only_the_admin(self):
        self.install(plugin(version="1.0.0"))
        self.log_in(self.gm)
        response = self.client.post(
            reverse("manage:update_all"), {"target": "moss@1.0.0"}
        )
        self.assertEqual(response.status_code, 403)


class KeyConflictTests(GamesTestCase):
    def test_the_conflicts_of_the_games_own_tables(self):
        other_table = Table.objects.create(game=self.other_game, name="Pier")
        for table, name in ((self.table, "compass"), (other_table, "secret-tool")):
            plugin_errors.record(
                table.pk,
                {
                    "plugin": name,
                    "version": "1.0.0",
                    "where": "tool",
                    "message": f"the key r of the tool {name}:t is taken by x (y)",
                },
            )
        plugin_errors.record(
            self.table.pk,
            {"plugin": "fog", "version": "1.0.0", "where": "render", "message": "boom"},
        )
        self.log_in(self.gm)
        response = self.client.get(page(self.game))
        self.assertEqual(
            [c["plugin"] for c in response.context["conflicts"]], ["compass"]
        )
        self.assertNotContains(response, "secret-tool")
        self.assertNotContains(response, "boom")


class TablePageLinkTests(GamesTestCase):
    def test_the_gm_gets_the_link_to_the_games_page(self):
        url = reverse("table:detail", args=[self.table.pk])
        self.log_in(self.gm)
        config = self.client.get(url).context["config"]
        self.assertEqual(config["host"]["manage"], {"url": page(self.game)})
        self.log_in(self.player)
        self.assertNotIn("manage", self.client.get(url).context["config"]["host"])


class OwnInstallTests(GamesTestCase):
    """A game's own installs (§10.5) on its page: only its own, with the quota and "Remove"."""

    def setUp(self):
        super().setUp()
        self.install(plugin({"a.json": {}}), game=self.game)
        self.install(plugin({"a.json": {}}, version="1.1.0"), game=self.game)
        self.install(plugin({"b.json": {}}, id="secret-pack"), game=self.other_game)

    def remove(self, game, version, plugin_id="moss"):
        return self.client.post(
            reverse("manage_game:remove", args=[game.key]),
            {"plugin": plugin_id, "version": version},
        )

    def test_the_page_lists_the_games_own_installs_only(self):
        self.log_in(self.gm)
        response = self.client.get(page(self.game))
        self.assertEqual(
            [(r.plugin_id, r.version) for r in response.context["own"]],
            [("moss", "1.1.0"), ("moss", "1.0.0")],
        )
        self.assertGreater(response.context["quota"]["used"], 0)
        self.assertEqual(response.context["quota"]["total"], 100 * 1024 * 1024)
        self.assertNotContains(response, "secret-pack")
        self.assertContains(response, "<td>1.1.0</td>", html=False)

    def test_the_gm_removes_a_version_and_the_screen_says_why_not(self):
        self.log_in(self.gm)
        self.change(self.game, "enable", "moss", "1.1.0")
        response = self.remove(self.game, "1.1.0")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.context["refused"]["code"], "enabled")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.remove(self.game, "1.0.0")
        self.assertRedirects(
            response, f"{page(self.game)}?saved=remove", fetch_redirect_response=False
        )
        self.assertEqual(
            list(
                PluginRecord.objects.filter(game=self.game).values_list(
                    "version", flat=True
                )
            ),
            ["1.1.0"],
        )
        row = AuditEntry.objects.get(action="plugin.remove")
        self.assertEqual((row.game, row.target), (self.game, "moss@1.0.0"))

    def test_another_games_install_is_out_of_reach(self):
        self.log_in(self.gm)
        # Through the GM's own game it is simply missing, and its id names nothing more.
        response = self.remove(self.game, "1.0.0", plugin_id="secret-pack")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.context["refused"]["code"], "missing")
        self.assertNotContains(response, self.other_game.name, status_code=409)
        self.assertEqual(
            self.remove(self.other_game, "1.0.0", "secret-pack").status_code, 404
        )
        self.assertTrue(PluginRecord.objects.filter(plugin_id="secret-pack").exists())

    def test_a_pin_never_reaches_another_games_install(self):
        # The other game has its own moss 2.0.0 next to this game's 1.0.0 and 1.1.0.
        self.install(plugin({"c.json": {}}, version="2.0.0"), game=self.other_game)
        self.log_in(self.gm)
        self.change(self.game, "enable", "moss", "1.1.0")
        self.assertEqual(self.pins(self.game), {"moss": "1.1.0"})
        for action, plugin_id, version, code in (
            ("pin", "moss", "2.0.0", "missing"),
            ("enable", "secret-pack", "1.0.0", "unknown"),
        ):
            with self.subTest(action=action, plugin=plugin_id):
                response = self.change(self.game, action, plugin_id, version)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.context["refused"]["code"], code)
                self.assertContains(response, "is not installed", status_code=409)
                self.assertNotContains(response, self.other_game.name, status_code=409)
        # The real locks refuse it too, without the services' checks in front of them.
        game = Game.objects.get(pk=self.game.pk)
        with self.assertRaises(locks.LockRefused):
            locks.pin(game, "moss", "2.0.0")
        with self.assertRaises(locks.LockRefused):
            locks.enable(game, "secret-pack", "1.0.0")
        self.assertEqual(self.pins(self.game), {"moss": "1.1.0"})
        self.assertNotIn("secret-pack", locks.resolve(game).ids())

    def test_a_bad_form_is_refused(self):
        self.log_in(self.gm)
        self.assertEqual(self.remove(self.game, "", plugin_id="../x").status_code, 400)

    def test_the_install_link_names_the_game_where_the_user_may_install(self):
        expected = f"{reverse('manage:plugin_install')}?game={self.game.key}"
        self.log_in(self.gm)
        response = self.client.get(page(self.game))
        self.assertEqual(response.context["install_url"], expected)
        self.assertContains(response, expected)
        no_gm_installs = {"plugins": {**INSTALLS["plugins"], "gm_may_install": []}}
        with override_settings(TABLE_PLUGINS=no_gm_installs):
            self.assertIsNone(self.client.get(page(self.game)).context["install_url"])
            self.log_in(self.admin)
            response = self.client.get(page(self.game))
            self.assertEqual(response.context["install_url"], expected)
