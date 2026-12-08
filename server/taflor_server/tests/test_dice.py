import json
import re
from pathlib import Path
from unittest.mock import Mock, patch

from django.contrib.auth.models import AnonymousUser
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from taflor_server import dice
from taflor_server.host import DieFace, RollResult, get_host
from taflor_server.labels import table_labels
from taflor_server.models import UserPrefs
from taflor_server.testing.fixtures import make_object, make_user
from taflor_server.tests.utils import (
    add_source,
    create_table_world,
    set_prefs,
    stored_prefs,
)


def throws(*values):
    """The core's standard rolls throw ``values``."""
    return patch("taflor_server.dice.roll_die", side_effect=list(values))


class StandardRollTests(TestCase):
    """Without a dice system of the host the core rolls ``NdS`` and ``NdS±M``."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_standard_expressions_sum_their_dice_and_modifier(self):
        for expression, values, total, modifier in (
            ("2d6", (5, 3), 8, 0),
            ("d20", (17,), 17, 0),
            ("3d6+2", (6, 6, 1), 15, 2),
            (" 1D8 - 3 ", (2,), -1, -3),
            # The German W for a die.
            ("2W6", (1, 1), 2, 0),
        ):
            with self.subTest(expression=expression), throws(*values) as roll_die:
                result = dice.roll_expression(self.table, expression)
                self.assertEqual(result.expression, expression.strip())
                self.assertEqual(result.total, total)
                self.assertEqual(result.detail, {"modifier": modifier})
                self.assertEqual([face.value for face in result.dice], list(values))
                self.assertEqual(roll_die.call_count, len(values))

    def test_dice_never_explode(self):
        with throws(6, 6):
            result = dice.roll_expression(self.table, "2d6")
        self.assertEqual(
            result.dice, [DieFace(6, 6, exploded=False), DieFace(6, 6, exploded=False)]
        )
        self.assertEqual(result.total, 12)
        for _ in range(200):
            (face,) = dice.roll_expression(self.table, "1d4").dice
            self.assertIn(face.value, range(1, 5))

    def test_other_expressions_cannot_be_rolled(self):
        for expression in (
            "",
            None,
            "4dF",
            "2d6+1d4",
            "d1",
            "0d6",
            "101d6",
            "2d6!",
            "fireball",
        ):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                dice.roll_expression(self.table, expression)

    def test_the_hosts_dice_system_rolls_when_it_has_one(self):
        result = RollResult("4dF", [DieFace(3, 1)], 1)
        system = Mock()
        system.evaluate.return_value = result
        with patch.object(type(get_host()), "dice_system", return_value=system):
            self.assertIs(dice.roll_expression(self.table, "4dF"), result)
        system.parse.assert_called_once_with("4dF")
        self.assertEqual(system.evaluate.call_args.args[0], system.parse.return_value)


@patch("taflor_server.protocol.group_send")
class RollBroadcastTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.wolf = add_source(cls, "foe", "Wolf")

    def setUp(self):
        self.host = get_host()
        self.host.rolls.records.clear()

    def result(self, *values, modifier=0, sides=6):
        return RollResult(
            expression=f"{len(values)}d{sides}" + (f"+{modifier}" if modifier else ""),
            dice=[DieFace(sides, value) for value in values],
            total=sum(values) + modifier,
            detail={"modifier": modifier},
        )

    def token(self, **fields):
        return make_object(self.table, kind="token", source=self.wolf, **fields)

    def sent(self, group_send):
        return {call.args[0]: call.args[1] for call in group_send.call_args_list}

    def broadcast(self, message, **kwargs):
        with self.captureOnCommitCallbacks(execute=True):
            dice.broadcast_roll(self.table, message, **kwargs)

    def player_roll(self, group_send):
        group_send.reset_mock()
        self.broadcast(dice.roll_message(self.result(4), self.player))
        return self.sent(group_send)

    def test_a_roll_reaches_both_groups_of_the_table(self, group_send):
        message = dice.roll_message(
            self.result(6, 5, 3, modifier=2),
            self.gm,
            header="Attack",
            description="Claws",
        )
        self.broadcast(message)

        sent = self.sent(group_send)
        self.assertEqual(set(sent), {self.table.gm_group, self.table.players_group})
        self.assertRegex(message["roll_id"], r"^[0-9a-f]{32}$")
        self.assertIsInstance(message["at"], int)
        self.assertEqual(
            sent[self.table.gm_group],
            {
                "type": "dice.rolled",
                "roll_id": message["roll_id"],
                "at": message["at"],
                "roller": None,
                "actor": None,
                "color_user_id": self.gm.pk,
                "by_user_id": self.gm.pk,
                "header": "Attack",
                "description": "Claws",
                "roll_string": "3d6+2",
                "modifier": 2,
                "total": 16,
                "classes": [],
                "summary": None,
                "dice": [
                    {"value": 6, "sides": 6, "exploded": False},
                    {"value": 5, "sides": 6, "exploded": False},
                    {"value": 3, "sides": 6, "exploded": False},
                ],
                "ext": {},
                "skin": dice.DEFAULT_SKIN,
                "effects": dice.DEFAULT_EFFECTS,
                "effect_tint": "event",
                "player_color": None,
            },
        )
        self.assertEqual(sent[self.table.players_group], sent[self.table.gm_group])

    def test_skin_effects_and_colour_come_from_the_rolling_user(self, group_send):
        # Anonymous or unknown rollers get the defaults.
        for user in (None, AnonymousUser()):
            with self.subTest(user=user):
                message = dice.roll_message(self.result(4), user)
                self.assertIsNone(message["by_user_id"])
                self.assertEqual(message["skin"], dice.DEFAULT_SKIN)

        set_prefs(
            self.player,
            skin="dice-skins:dark",
            effects={"megacrit": "dice-effects:shake"},
        )
        message = self.player_roll(group_send)[self.table.players_group]
        self.assertEqual(message["by_user_id"], self.player.pk)
        self.assertEqual(message["skin"], "dice-skins:dark")
        self.assertEqual(message["effects"]["megacrit"], "dice-effects:shake")
        self.assertEqual(message["effects"]["six"], dice.DEFAULT_EFFECTS["six"])
        self.assertEqual(message["effect_tint"], "event")
        self.assertIsNone(message["player_color"])

        # A chosen colour stays home with event colours ...
        set_prefs(self.player, color="#4fb3ff")
        message = self.player_roll(group_send)[self.table.players_group]
        self.assertEqual(message["effect_tint"], "event")
        self.assertIsNone(message["player_color"])

        # ... and travels with the roll with player colours.
        set_prefs(self.player, effect_tint="player")
        sent = self.player_roll(group_send)
        for group in (self.table.gm_group, self.table.players_group):
            with self.subTest(group=group):
                self.assertEqual(sent[group]["effect_tint"], "player")
                self.assertEqual(sent[group]["player_color"], "#4fb3ff")

        # No colour chosen (or an invalid one): clients derive it from by_user_id.
        set_prefs(self.player, color="red")
        message = self.player_roll(group_send)[self.table.players_group]
        self.assertEqual(message["effect_tint"], "player")
        self.assertIsNone(message["player_color"])
        self.assertEqual(message["by_user_id"], self.player.pk)

        # The table config carries the user's preferences.
        set_prefs(self.gm, skin="dice-skins:dark")
        self.client.force_login(self.gm)
        config = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        ).context["config"]
        dice_prefs = config["host"]["prefs"]["dice"]
        self.assertEqual(dice_prefs["url"], reverse("table:dice_prefs"))
        self.assertEqual(dice_prefs["initial"]["skin"], "dice-skins:dark")

    def test_hidden_tokens_are_not_anchored_for_players(self, group_send):
        hidden = self.token(name="Hidden wolf", hidden=True)
        # Another token of the same source does not reveal the hidden one.
        visible = self.token(name="Wolf")
        message = dice.roll_message(
            self.result(5), self.gm, name="Wolf", actor=self.wolf
        )

        # A visible token anchors the roll for everyone.
        self.broadcast(message, token=visible)
        sent = self.sent(group_send)
        for group in (self.table.gm_group, self.table.players_group):
            self.assertEqual(sent[group]["token_id"], str(visible.pk))
            self.assertEqual(sent[group]["roller"], "Wolf")
            self.assertEqual(sent[group]["actor"], self.wolf.as_dict())

        group_send.reset_mock()
        self.broadcast(
            dice.roll_message(
                self.result(6), self.gm, name="Hidden wolf", actor=self.wolf
            ),
            token=hidden,
        )

        sent = self.sent(group_send)
        gm = sent[self.table.gm_group]
        self.assertEqual(
            (gm["token_id"], gm["roller"], gm["actor"]),
            (str(hidden.pk), "Hidden wolf", self.wolf.as_dict()),
        )
        players = sent[self.table.players_group]
        self.assertEqual(
            (players["token_id"], players["roller"], players["actor"]),
            (None, None, None),
        )
        self.assertEqual(players["dice"], gm["dice"])
        self.assertEqual(players["total"], gm["total"])

    def test_the_systems_ext_goes_with_the_roll_but_not_to_players_of_a_hidden_token(
        self, group_send
    ):
        ext = {"phasesix": {"minimum": 5, "can_crit": True, "tags": ["aimed"]}}
        result = self.result(6, 2)
        result.ext = ext
        message = dice.roll_message(result, self.gm, name="Wolf", actor=self.wolf)
        self.assertEqual(message["ext"], ext)
        self.assertIsNot(message["ext"], ext, "a copy")
        # A result without ext (or a host's older RollResult) sends {}.
        self.assertEqual(dice.roll_message(self.result(3), self.gm)["ext"], {})

        visible = self.token(name="Wolf")
        self.broadcast(message, token=visible)
        sent = self.sent(group_send)
        for group in (self.table.gm_group, self.table.players_group):
            self.assertEqual(sent[group]["ext"], ext)

        group_send.reset_mock()
        hidden = self.token(name="Hidden wolf", hidden=True)
        self.broadcast(message, token=hidden)
        sent = self.sent(group_send)
        self.assertEqual(sent[self.table.gm_group]["ext"], ext)
        self.assertIsNone(sent[self.table.players_group]["ext"])
        self.assertNotIn("phasesix", json.dumps(sent[self.table.players_group]))

        # The log keeps it; the history shapes it like the live roll.
        entry = dice.log_entry(message, hidden)
        self.assertEqual(entry["ext"], ext)
        self.host.rolls.record(
            self.game, self.table, self.gm, self.wolf, result, "all", entry
        )
        (gm_entry,) = dice.roll_history(self.table, self.gm)["records"]
        self.assertEqual(gm_entry["ext"], ext)
        (player_entry,) = dice.roll_history(self.table, self.player)["records"]
        self.assertIsNone(player_entry["ext"])
        self.assertNotIn("phasesix", json.dumps(player_entry))
        self.host.rolls.records.clear()
        self.host.rolls.record(
            self.game,
            self.table,
            self.gm,
            self.wolf,
            result,
            "all",
            dice.log_entry(message, visible),
        )
        (player_entry,) = dice.roll_history(self.table, self.player)["records"]
        self.assertEqual(player_entry["ext"], ext)

    def test_the_summary_goes_with_the_roll_into_its_log_entry(self, group_send):
        result = self.result(1, 2)
        # A host's DiceSystem without one: none.
        self.assertIsNone(dice.roll_message(result, self.gm)["summary"])
        result.summary = {"en": "  Miss\n ", "de": "Fehlschlag"}
        message = dice.roll_message(result, self.gm)
        self.assertEqual(message["summary"], {"en": "Miss", "de": "Fehlschlag"})
        token = self.token(hidden=True)
        self.broadcast(message, token=token)
        sent = self.sent(group_send)
        # Not the roll's identity: players get it for a hidden token too.
        self.assertEqual(sent[self.table.players_group]["summary"]["en"], "Miss")
        entry = dice.log_entry(message, token)
        self.assertEqual(entry["summary"], {"en": "Miss", "de": "Fehlschlag"})
        self.host.rolls.record(
            self.game, self.table, self.gm, self.wolf, result, "all", entry
        )
        (player_entry,) = dice.roll_history(self.table, self.player)["records"]
        self.assertEqual(player_entry["summary"]["de"], "Fehlschlag")
        self.assertIsNone(player_entry["roller"])

    def test_a_summary_is_text_per_language_with_english(self, group_send):
        long = "x" * (dice.SUMMARY_MAX + 10)
        cut = dice.clean_summary({"en": long})["en"]
        self.assertEqual((len(cut), cut[-1]), (dice.SUMMARY_MAX, "…"))
        self.assertEqual(
            dice.clean_summary({"en": "Hit", "pt-BR": "Acerto"}),
            {"en": "Hit", "pt-BR": "Acerto"},
        )
        for summary in (
            "Hit",
            {"de": "Treffer"},
            {"en": ""},
            {"en": "  "},
            {"en": 5},
            {"en": "Hit", "EN": "Hit"},
            {"en": "Hit", 1: "x"},
            {"en": "Hit", **{f"l{index:02d}"[:3]: "x" for index in range(40)}},
        ):
            with self.subTest(summary=summary), self.assertRaises(ValueError):
                dice.clean_summary(summary)

    def test_ext_is_json_keyed_by_dice_system_ids_and_capped(self, group_send):
        self.assertEqual(dice.clean_ext(None), {})
        self.assertEqual(
            dice.clean_ext({"phasesix": {"a": [1, 2.5, None, "x", False]}}),
            {"phasesix": {"a": [1, 2.5, None, "x", False]}},
        )
        self.assertEqual(dice.clean_ext({"acme.d6": 1}), {"acme.d6": 1})
        big = "x" * (dice.EXT_MAX_BYTES - len('{"s":""}'))
        self.assertEqual(dice.clean_ext({"s": big}), {"s": big})
        for ext in (
            [],
            "phasesix",
            {"PhaseSix": {}},
            {"": 1},
            {1: 2},
            {"s": {1: 2}},
            {"s": (1, 2)},
            {"s": {1, 2}},
            {"s": float("nan")},
            {"s": object()},
            {"s": big + "x"},
        ):
            with self.subTest(ext=ext), self.assertRaises(ValueError):
                dice.clean_ext(ext)

    def test_ext_nests_at_most_sixteen_levels(self, group_send):
        def nested(levels):
            # ``levels`` objects and lists, the outer {"s": ...} the first.
            value = 1
            for level in range(levels - 1):
                value = [value] if level % 2 else {"k": value}
            return {"s": value}

        self.assertEqual(dice.clean_ext(nested(16)), nested(16))
        circular = {"s": []}
        circular["s"].append(circular)
        for ext in (nested(17), nested(5000), circular):
            with self.assertRaises(ValueError) as caught:
                dice.clean_ext(ext)
            self.assertIn("16", str(caught.exception))

    def test_initiative_for_a_hidden_token_is_public_without_its_anchor(
        self, group_send
    ):
        hidden = self.token(hidden=True)
        result = self.result(4)
        message = dice.roll_message(
            result, self.gm, name="Wolf", header="Initiative", actor=self.wolf
        )

        with self.captureOnCommitCallbacks(execute=True):
            dice.record_roll(
                self.table, self.gm, hidden.source_ref, result, message, token=hidden
            )
            dice.broadcast_roll(
                self.table, message, token=hidden, batch="b1", initiative=True
            )

        # Logged in the host's roll log like any roll.
        self.assertEqual(
            self.host.rolls.records,
            [
                {
                    "game_id": self.game.pk,
                    "table_id": self.table.pk,
                    "user_id": self.gm.pk,
                    "actor": self.wolf.as_dict(),
                    "result": result,
                    "visibility": "all",
                    "entry": {**dice.log_entry(message), "hidden": True},
                }
            ],
        )
        # The history names the token's roller to the GM only, like the
        # dice.rolled message.
        (gm_entry,) = dice.roll_history(self.table, self.gm)["records"]
        self.assertEqual(
            (gm_entry["roller"], gm_entry["actor"], gm_entry["hidden"]),
            ("Wolf", self.wolf.as_dict(), True),
        )
        (player_entry,) = dice.roll_history(self.table, self.player)["records"]
        self.assertEqual(
            (player_entry["roller"], player_entry["actor"], "hidden" in player_entry),
            (None, None, False),
        )
        self.assertEqual(player_entry["roll_id"], message["roll_id"])
        sent = self.sent(group_send)
        self.assertEqual(sent[self.table.gm_group]["token_id"], str(hidden.pk))
        self.assertTrue(sent[self.table.gm_group]["initiative"])
        players = sent[self.table.players_group]
        self.assertEqual(players["total"], 4)
        self.assertEqual(players["batch"], "b1")
        self.assertTrue(players["initiative"])
        # ... but the dice don't fly to the hidden token for players.
        self.assertIsNone(players["token_id"])

    def test_rolls_go_to_the_hosts_roll_log_when_it_has_one(self, _group_send):
        result = self.result(3)
        message = dice.roll_message(result, self.player, header="Sneak")
        dice.record_roll(
            self.table, self.player, None, result, message, visibility="gm"
        )
        self.assertEqual(
            [
                (r["user_id"], r["actor"], r["visibility"])
                for r in self.host.rolls.records
            ],
            [(self.player.pk, None, "gm")],
        )
        # The host gets the roll's log entry and gives it back: the fields of
        # its dice.rolled without the look, its roll_id and at included.
        entry = {
            key: message[key]
            for key in message
            if key not in ("type", "skin", "effects", "effect_tint", "player_color")
        }
        self.assertEqual(self.host.rolls.records[0]["entry"], entry)
        self.assertEqual(
            dice.roll_history(self.table, self.player),
            {"records": [entry], "cursor": None},
        )

        with patch.object(type(self.host), "roll_log", return_value=None):
            dice.record_roll(self.table, self.player, None, result, message)
            self.assertIsNone(dice.roll_history(self.table, self.player))
        self.assertEqual(len(self.host.rolls.records), 1)

    def test_the_history_keeps_only_the_entry_fields_and_text_cursors(
        self, _group_send
    ):
        log = Mock()
        log.history.return_value = {
            "records": [{"roll_id": "r1", "at": 5, "secret": "x", "hidden": False}],
            "cursor": 20,
        }
        with patch.object(type(self.host), "roll_log", return_value=log):
            page = dice.roll_history(self.table, self.player, "c")
        log.history.assert_called_once_with(
            self.game, self.player, "c", dice.ROLL_HISTORY_PAGE_SIZE
        )
        self.assertEqual(
            page, {"records": [{"roll_id": "r1", "at": 5}], "cursor": "20"}
        )


class DicePreferencesViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user("roller")
        cls.url = reverse("table:dice_prefs")

    def post(self, data, raw=None):
        return self.client.post(
            self.url,
            raw if raw is not None else json.dumps(data),
            content_type="application/json",
        )

    def test_post_stores_skin_and_changed_effects(self):
        self.client.force_login(self.user)
        # Defaults without stored preferences.
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "skin": dice.DEFAULT_SKIN,
                "effects": dice.DEFAULT_EFFECTS,
                "effect_tint": dice.DEFAULT_EFFECT_TINT,
            },
        )
        self.assertFalse(UserPrefs.objects.exists())

        response = self.post(
            {"skin": "dice-skins:dark", "effects": {"one": "dice-effects:shake"}}
        )
        self.assertEqual(response.status_code, 200)
        response = self.post({"effects": {"crit": "dice-effects:burst"}})

        self.assertEqual(
            response.json(),
            {
                "skin": "dice-skins:dark",
                "effects": {
                    **dice.DEFAULT_EFFECTS,
                    "one": "dice-effects:shake",
                    "crit": "dice-effects:burst",
                },
                "effect_tint": "event",
            },
        )
        prefs = stored_prefs(self.user)
        self.assertEqual(prefs["skin"], "dice-skins:dark")
        self.assertEqual(
            prefs["effects"],
            {"one": "dice-effects:shake", "crit": "dice-effects:burst"},
        )
        self.assertEqual(self.client.get(self.url).json(), response.json())

        # Every skin is accepted and stored, every effect for every event.
        for skin in dice.SKINS:
            with self.subTest(skin=skin):
                response = self.post({"skin": skin})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["skin"], skin)
                self.assertEqual(stored_prefs(self.user)["skin"], skin)
                self.assertEqual(dice.dice_preferences(self.user)["skin"], skin)
        for effect in dice.EFFECTS:
            with self.subTest(effect=effect):
                effects = dict.fromkeys(dice.EVENTS, effect)
                response = self.post({"effects": effects})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["effects"], effects)
                self.assertEqual(dice.dice_preferences(self.user)["effects"], effects)

    def test_the_effect_colour_is_stored_and_switched_back(self):
        self.client.force_login(self.user)
        self.assertEqual(dice.DEFAULT_EFFECT_TINT, "event")

        response = self.post({"effect_tint": "player"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["effect_tint"], "player")
        self.assertEqual(stored_prefs(self.user)["effect_tint"], "player")
        # Other preferences are untouched by it, and it by them.
        response = self.post({"skin": "dice-skins:dark"})
        self.assertEqual(response.json()["effect_tint"], "player")
        response = self.post({"effect_tint": "event"})
        self.assertEqual(
            response.json(),
            {**response.json(), "skin": "dice-skins:dark", "effect_tint": "event"},
        )

    def test_invalid_values_are_refused(self):
        # Login is required.
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.post({"skin": "dice-skins:dark"}).status_code, 403)

        self.client.force_login(self.user)
        self.client.handler.enforce_csrf_checks = True
        self.assertEqual(self.post({"skin": "dice-skins:dark"}).status_code, 403)
        self.client.handler.enforce_csrf_checks = False

        for data in (
            {"skin": "plutonium"},
            {"skin": None},
            {"effects": {"one": "explode"}},
            {"effects": {"twelve": "glow"}},
            {"effects": ["glow"]},
            {"effects": {"one": ["glow"]}},
            {"colour": "red"},
            {"effect_tint": "rainbow"},
            {"effect_tint": None},
            {"effect_tint": "#ff0000"},
            ["dark"],
            "dark",
        ):
            with self.subTest(data=data):
                response = self.post(data)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        self.assertEqual(self.post(None, raw="{nope").status_code, 400)
        deep = "[" * 100_000 + "]" * 100_000
        self.assertEqual(self.post(None, raw=deep).status_code, 400)
        self.assertFalse(UserPrefs.objects.exists())

        # Invalid stored values fall back to the defaults.
        set_prefs(
            self.user,
            skin="plutonium",
            effects={"one": "boom", "x": "glow"},
            effect_tint="rainbow",
        )
        self.assertEqual(
            dice.dice_preferences(self.user),
            {
                "skin": dice.DEFAULT_SKIN,
                "effects": dice.DEFAULT_EFFECTS,
                "effect_tint": dice.DEFAULT_EFFECT_TINT,
            },
        )


class SkinRegistryTest(SimpleTestCase):
    def test_server_and_client_know_the_same_skins_and_effects(self):
        plugin = Path(dice.__file__).parent / "plugins" / "dice-skins"
        manifest = json.loads((plugin / "table-plugin.json").read_text("utf-8"))
        skins = (plugin / "skins.js").read_text(encoding="utf-8")
        block = re.search(r"const SKINS = \{(.*?)\n\};", skins, re.DOTALL)[1]
        names = re.findall(r"^  (\w+): \{", block, re.MULTILINE)
        # The seafaring skins: sea-pack's.
        sea_pack = Path(dice.__file__).parent / "plugins" / "sea-pack"
        sea_manifest = json.loads((sea_pack / "table-plugin.json").read_text("utf-8"))
        sea = (sea_pack / "diceSkins.js").read_text(encoding="utf-8")
        sea_block = re.search(
            r"export const SEA_SKINS = \{(.*?)\n\};", sea, re.DOTALL
        ).group(1)
        sea_names = re.findall(r"^  (\w+): \{", sea_block, re.MULTILINE)

        # The plugins register what their manifests declare, the server accepts
        # those, nothing else.
        self.assertEqual(manifest["contributes"]["diceSkins"], names)
        self.assertEqual(sea_manifest["contributes"]["diceSkins"], sea_names)
        ids = tuple(f"dice-skins:{name}" for name in names)
        sea_ids = tuple(f"sea-pack:{name}" for name in sea_names)
        self.assertEqual(dice.SKINS, (*ids, *sea_ids))
        self.assertEqual(len(set(dice.SKINS)), len(dice.SKINS))
        self.assertIn(dice.DEFAULT_SKIN, ids)

        # Every skin has a label and a group of a known family: the plugin's
        # seven, declared in its manifest, and sea-pack's seafaring.
        families = re.search(r"FAMILIES = Object.freeze\(\[(.*?)\]\)", skins).group(1)
        families = re.findall(r'"(\w+)"', families)
        self.assertEqual(
            manifest["contributes"]["groups"], [f"dice-{name}" for name in families]
        )
        self.assertIn("dice-seafaring", sea_manifest["contributes"]["groups"])
        groups = {
            *(f"dice-{name}" for name in families),
            *(f"dice-skins:dice-{name}" for name in families),
            "sea-pack:dice-seafaring",
        }
        # Each entry runs from its name to the next one, on one line or several.
        entries = [
            *re.split(r"^  (\w+): \{", block, flags=re.M)[1:],
            *re.split(r"^  (\w+): \{", sea_block, flags=re.M)[1:],
        ]
        skin_groups = {
            (
                f"dice-skins:{name}" if name in names else f"sea-pack:{name}"
            ): found.group(1)
            for name, body in zip(entries[::2], entries[1::2], strict=True)
            if (found := re.search(r'\bgroup: "([\w:-]+)"', body))
        }
        labels = table_labels()

        # The labels are the core's, under the short names.
        for skin in dice.SKINS:
            with self.subTest(skin=skin):
                self.assertIn(f"dice.skin.{skin.rpartition(':')[2]}", labels)
                self.assertIn(skin, skin_groups, "the skin has no group entry")
                self.assertIn(skin_groups[skin], groups)
        for group in groups:
            with self.subTest(group=group):
                family = group.rpartition(":")[2].removeprefix("dice-")
                self.assertIn(f"dice.family.{family}", labels)

        # The same effects: "none", the dice-effects plugin's as its manifest
        # declares them, then sea-pack's seafaring ones.
        plugin = Path(dice.__file__).parent / "plugins" / "dice-effects"
        manifest = json.loads((plugin / "table-plugin.json").read_text("utf-8"))
        source = (plugin / "effects.js").read_text(encoding="utf-8")
        block = re.search(r"const EFFECTS = \{(.*?)\n\};", source, re.DOTALL)[1]
        names = re.findall(r"^  (\w+): ", block, re.MULTILINE)
        sea = (sea_pack / "diceEffects.js").read_text(encoding="utf-8")
        sea_block = re.search(r"const SEA_EFFECTS = \{(.*?)\n\};", sea, re.DOTALL)[1]
        sea_names = re.findall(r"^  (\w+): ", sea_block, re.MULTILINE)

        self.assertEqual(manifest["contributes"]["diceEffects"], names)
        self.assertEqual(sea_manifest["contributes"]["diceEffects"], sea_names)
        sea_ids = tuple(f"sea-pack:{name}" for name in sea_names)
        self.assertEqual(
            dice.EFFECTS,
            ("none", *(f"dice-effects:{name}" for name in names), *sea_ids),
        )

        # Every plugin effect is in one of its groups, which its manifest declares.
        groups = re.search(r"const GROUPS = \[(.*?)\n\];", source, re.DOTALL)[1]
        grouped = re.findall(r'\["(\w+)", \[(.*?)\]\]', groups)
        members = [
            name for _group, body in grouped for name in re.findall(r'"(\w+)"', body)
        ]
        self.assertCountEqual(members, names)
        self.assertEqual(
            manifest["contributes"]["groups"],
            [f"dice-{group}" for group, _body in grouped],
        )
        for group, _body in grouped:
            with self.subTest(group=group):
                self.assertIn(f"dice.effectGroup.{group}", labels)
        for name in dice.EFFECTS:
            with self.subTest(effect=name):
                self.assertIn(f"dice.effect.{name.rpartition(':')[2]}", labels)
