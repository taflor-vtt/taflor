"""``CharactersHost``: what it adds to the standalone host."""

from unittest import mock

from django.core.cache import cache
from django.db import connection, transaction
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from taflor_server import api, bundled, registry
from taflor_server.host import get_host
from taflor_server.models import Combatant, RollRecord, TableObject
from taflor_server.standalone.characters.dice import DICE, CharactersDice
from taflor_server.standalone.characters.host import CharactersHost
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.characters.provider import PROVIDER
from taflor_server.standalone.characters.tests.world import (
    CharactersWorld,
    on_characters_host,
)
from taflor_server.testing.fixtures import make_object
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.test_page_config import page_config
from taflor_server.tests.test_registry_providers import Dice, system_plugin
from taflor_server.tests.utils import add_extension, has_message


def app_queries(queries):
    """The queries on the app's own tables."""
    return [q["sql"] for q in queries if "taflor_characters_" in q["sql"]]


@on_characters_host
class HostTests(CharactersWorld, TestCase):
    def setUp(self):
        super().setUp()
        self.host = get_host()

    def token(self, character, **fields):
        return make_object(self.table, kind="token", source=character.ref, **fields)

    def test_it_is_the_standalone_host_with_its_parts(self):
        self.assertIsInstance(self.host, CharactersHost)
        self.assertEqual(self.host.id, "standalone")
        self.assertEqual(self.host.token_providers(self.table), [PROVIDER])
        self.assertIs(self.host.dice_system(self.table), DICE)
        self.assertIn("rolls", self.host.table_capabilities(self.table))

    def test_the_standard_system_rolls_by_its_spec_with_the_characters_rules(self):
        self.table.game.system = "standard"
        system = self.host.dice_system(self.table)
        self.assertIsInstance(system, CharactersDice)
        self.assertEqual(system.id, "standard")
        self.assertEqual(system.spec, {})

    def test_a_system_plugins_python_dice_roll_in_its_games(self):
        # SPEC §9.2: the pbta extension brings its dice. The characters' rules stay
        # for the standard system, a game of pbta rolls the extension's system.
        add_extension(self, "pbta", plugin="pbta")
        system = registry.dice_systems.register(Dice(), extension="pbta")
        plugins = [system_plugin("standard"), system_plugin("pbta")]
        with mock.patch.object(bundled, "plugins", return_value=plugins):
            self.table.game.system = "standard"
            self.assertIsInstance(self.host.dice_system(self.table), CharactersDice)
            self.table.game.system = "pbta"
            self.assertIs(self.host.dice_system(self.table), system)

    def test_a_system_without_dice_rolls_the_standard_ones(self):
        self.table.game.system = "gone"
        self.assertIs(self.host.dice_system(self.table), DICE)

    def test_the_gm_sees_npcs_marked_and_players_nothing(self):
        goblin = self.token(self.goblin)
        anna = self.token(self.anna)
        plain = make_object(self.table, kind="token")
        with self.assertNumQueries(0):
            for obj in (goblin, anna, plain):
                self.assertEqual(self.host.extend_object(obj, False), {})
        self.assertEqual(self.host.extend_object(goblin, True), {"npc": True})
        self.assertEqual(self.host.extend_object(anna, True), {})
        self.assertEqual(self.host.extend_object(plain, True), {})

    def test_a_cold_table_costs_one_query_per_character(self):
        """50 tokens of 10 characters: a player's state costs 10 queries on
        the app's tables (one ``resolve`` per character), the GM's 11 (and
        one for the table's NPCs)."""
        characters = [self.anna, self.bert, self.goblin] + [
            Character.objects.create(
                game=self.game, name=f"Extra {n}", owner=self.player if n % 2 else None
            )
            for n in range(7)
        ]
        for character in characters:
            for _n in range(5):
                self.token(character)
        self.assertEqual(TableObject.objects.filter(table=self.table).count(), 50)
        for role, expected in (("player", 10), ("gm", 11)):
            with self.subTest(role=role):
                cache.clear()
                with CaptureQueriesContext(connection) as queries:
                    state = api.snapshot(self.table, role)
                self.assertEqual(len(state["objects"]), 50)
                self.assertEqual(len(app_queries(queries.captured_queries)), expected)

    def test_the_npc_marks_follow_the_characters(self):
        goblin = self.token(self.goblin)
        anna = self.token(self.anna)
        self.assertEqual(self.host.extend_object(goblin, True), {"npc": True})
        # The GM lets the player play the goblin, and takes Anna.
        from taflor_server.standalone.characters import rules

        with self.captureOnCommitCallbacks(execute=True):
            rules.give(self.goblin, self.gm, self.player)
            rules.give(self.anna, self.gm, None)
        self.assertEqual(self.host.extend_object(goblin, True), {})
        self.assertEqual(self.host.extend_object(anna, True), {"npc": True})

    def page_config(self, user):
        request = RequestFactory().get("/")
        request.user = user
        return self.host.page_config(request, self.table)

    def test_my_actors_are_my_characters(self):
        player = self.page_config(self.player)["identity"]
        self.assertEqual(
            player["myActors"],
            [
                {
                    "id": str(self.anna.pk),
                    "name": "Anna",
                    "image_url": None,
                    "full_image_url": None,
                }
            ],
        )
        self.assertEqual(player["backUrl"], "/g/nordlicht/")
        self.assertEqual(
            [
                a["name"]
                for a in self.page_config(self.account.user)["identity"]["myActors"]
            ],
            ["Bert"],
        )
        # The GM plays no character of their own here, the NPCs aren't theirs.
        self.assertEqual(self.page_config(self.gm)["identity"]["myActors"], [])
        self.assertNotIn("myActors", self.page_config(self.viewer).get("identity", {}))

    def test_a_game_with_the_characters_drawer_has_no_characters_link(self):
        drawer = {"host": {"dice": {"roller": True}, "docs": {"characters": True}}}
        with mock.patch(
            "taflor_server.standalone.host.StandaloneHost.page_config",
            return_value=drawer,
        ):
            config = self.page_config(self.player)
        self.assertNotIn("links", config["identity"])
        self.assertEqual(config["host"]["docs"], {"characters": True})
        # The player's own characters and sheets stay.
        self.assertEqual(
            [actor["name"] for actor in config["identity"]["myActors"]], ["Anna"]
        )
        self.assertIn("sheets", config["host"])

    def test_the_table_page_takes_the_config(self):
        characters = reverse("characters:list", args=[self.game.key])
        link = {"url": characters, "label": "Characters"}
        sheets = {"character": characters + "{id}/sheet/", "origins": []}
        for user, own in (
            (self.player, self.anna),
            (self.account.user, self.bert),
            (self.gm, self.goblin),
        ):
            with self.subTest(user=user):
                self.log_in(user)
                response = self.client.get(
                    reverse("table:detail", args=[self.table.pk])
                )
                self.assertEqual(response.status_code, 200)
                # Checked against page-config/v1.json.
                config = page_config(response)
                self.assertEqual(config["identity"]["links"], [link])
                self.assertEqual(config["host"]["sheets"], sheets)
                # The sheet's URL opens it, and the table may frame it.
                self.assertRegex(
                    response["Content-Security-Policy"],
                    r"frame-src [^;]*'self'",
                )
                url = sheets["character"].replace("{id}", str(own.pk))
                self.assertEqual(self.client.get(url).status_code, 200)
        # The viewer's page has no characters, no sheets, no link to them.
        self.log_in(self.viewer)
        config = page_config(
            self.client.get(reverse("table:detail", args=[self.table.pk]))
        )
        self.assertEqual(config["identity"]["myActors"], [])
        self.assertNotIn("links", config["identity"])
        self.assertNotIn("sheets", config.get("host", {}))

    def test_a_new_table_starts_with_the_players_characters(self):
        table = api.create_table(self.game, "Cellar", self.gm)
        tokens = TableObject.objects.filter(table=table, kind="token").order_by("x")
        self.assertEqual(
            [(t.kind, t.source["id"], t.name) for t in tokens],
            [
                ("token", str(self.anna.pk), "Anna"),
                ("token", str(self.bert.pk), "Bert"),
            ],
        )
        self.assertEqual(tokens[1].data["health"], {"value": 4, "max": 12})
        self.assertNotEqual(tokens[0].x, tokens[1].x)

    def test_a_new_table_of_a_game_without_player_characters_has_no_tokens(self):
        table = api.create_table(self.other_game, "Deck", self.other_gm)
        self.assertEqual(
            set(TableObject.objects.filter(table=table).values_list("kind", flat=True)),
            {"note"},
        )


def overlap(a, b):
    return (
        a.x < b.x + b.width
        and b.x < a.x + a.width
        and a.y < b.y + b.height
        and b.y < a.y + a.height
    )


@on_characters_host
class TableCreatedTests(CharactersWorld, TestCase):
    """A new table starts with the players' characters."""

    def tokens(self, table):
        return list(TableObject.objects.filter(table=table, kind="token").order_by("x"))

    def test_a_new_table_gets_each_player_character_in_the_middle(self):
        # A character whose owner left the game isn't one of its players'.
        Character.objects.create(game=self.game, owner=self.stranger, name="Gone")
        table = api.create_table(self.game, "Cellar", self.gm)
        tokens = self.tokens(table)
        self.assertEqual(
            [token.source["id"] for token in tokens],
            [str(self.anna.pk), str(self.bert.pk)],
        )
        self.assertTrue(all(token.layer == "tokens" for token in tokens))
        self.assertFalse(overlap(*tokens))
        centre = sum(token.x + token.width / 2 for token in tokens) / len(tokens)
        self.assertAlmostEqual(centre, 0, delta=1)
        self.assertEqual(self.tokens(api.create_table(self.other_game, "Deck")), [])

    def test_the_welcome_notes_go_beside_the_tokens(self):
        table = api.create_table(self.game, "Cellar", self.gm)
        notes = TableObject.objects.filter(table=table, kind="note")
        self.assertEqual(notes.count(), 2)
        for note in notes:
            for token in self.tokens(table):
                self.assertFalse(overlap(note, token))

    def test_the_tokens_keep_clear_of_what_is_there(self):
        table = api.create_table(self.other_game, "Empty")
        blocker = make_object(
            table, kind="token", x=-100, y=-60, width=200, height=120, name="Wall"
        )
        table.game = self.game
        with transaction.atomic():
            get_host().table_created(table, self.gm)
        placed = [t for t in self.tokens(table) if t.pk != blocker.pk]
        self.assertEqual(len(placed), 2)
        for token in placed:
            self.assertFalse(overlap(token, blocker), token.name)
        self.assertFalse(overlap(*placed))


@on_characters_host
class DiceAtTheTableTests(CharactersWorld, TableSocketTestMixin, TestCase):
    """The dice system and the roll log at a table."""

    def test_a_tray_roll_of_a_d20_is_classed_and_kept(self):
        player = self.join(self.player)
        with mock.patch("random.randint", return_value=20):
            player.send_json_to({"type": "roll", "expression": "1d20+3"})
            messages = receive_until(player, has_message("dice.rolled"))
        (rolled,) = [m for m in messages if m["type"] == "dice.rolled"]
        self.assertEqual(rolled["total"], 23)
        self.assertEqual(rolled["classes"], ["crit"])
        (kept,) = RollRecord.objects.filter(game=self.game)
        self.assertEqual(kept.user, self.player)
        self.assertEqual(kept.entry["roll_id"], rolled["roll_id"])
        history = get_host().roll_log(self.table).history(self.game, self.gm, None, 10)
        self.assertEqual(
            [e["roll_id"] for e in history["records"]], [rolled["roll_id"]]
        )

    def test_a_tray_roll_takes_the_standard_suffixes(self):
        # 4d6kh3 (5.1 of DS-0a): the d20 rules of before refused it.
        player = self.join(self.player)
        with mock.patch("random.randint", side_effect=[2, 6, 1, 5]):
            player.send_json_to({"type": "roll", "expression": "4d6kh3"})
            messages = receive_until(player, has_message("dice.rolled"))
        (rolled,) = [m for m in messages if m["type"] == "dice.rolled"]
        self.assertEqual(rolled["total"], 13)
        self.assertEqual(rolled["classes"], [])

    def test_the_page_config_lets_the_browser_check_the_spec(self):
        self.log_in(self.player)
        config = page_config(
            self.client.get(reverse("table:detail", args=[self.table.pk]))
        )
        self.assertEqual(config["host"]["dice"]["notation"], "spec")

    def test_a_plain_token_rolls_1d20_and_a_character_its_bonus(self):
        plain = make_object(self.table, kind="token", name="Wolf")
        goblin = make_object(self.table, kind="token", source=self.goblin.ref)
        gm = self.join(self.gm)
        gm.send_json_to(
            {"type": "combat.add", "token_ids": [str(plain.pk), str(goblin.pk)]}
        )
        receive_until(gm, has_message("combat"))
        with mock.patch("random.randint", return_value=13):
            gm.send_json_to({"type": "combat.roll", "who": "npcs"})
            messages = receive_until(gm, has_message("dice.rolled", 2))
        rolls = sorted(
            (m["roll_string"], m["total"])
            for m in messages
            if m["type"] == "dice.rolled"
        )
        self.assertEqual(rolls, [("1d20", 13), ("1d20+0", 13)])
        self.assertEqual(
            sorted(Combatant.objects.values_list("initiative", flat=True)), [13, 13]
        )

    def test_real_dice_still_win(self):
        self.game.settings = {"manual_rolls": "initiative"}
        self.game.save(update_fields=["settings"])
        plain = make_object(self.table, kind="token", name="Wolf")
        gm = self.join(self.gm)
        gm.send_json_to({"type": "combat.add", "token_ids": [str(plain.pk)]})
        receive_until(gm, has_message("combat"))
        gm.send_json_to({"type": "combat.roll", "who": "npcs"})
        messages = receive_until(gm, has_message("error", code="combat.manual"))
        self.assertFalse([m for m in messages if m["type"] == "dice.rolled"])
        self.assertFalse(RollRecord.objects.exists())
