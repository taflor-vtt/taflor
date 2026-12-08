"""``roll`` (SPEC §6.6): a roll through the game's dice system, e.g. for a sheet."""

import uuid
from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase
from taflor_protocol import validator

from taflor_server import dice, dice_spec
from taflor_server.host import DEFAULT_CAPABILITIES, get_host
from taflor_server.testing.fixtures import make_object, make_table
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import (
    add_source,
    create_table_world,
    has_message,
    make_public,
)

SERVER_MESSAGE = validator("protocol/v3/server-message.json")
CLIENT_MESSAGE = validator("protocol/v3/client-message.json")


class RollTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        super().setUp()
        # One host per process: the rolls of other tests are not ours.
        self.host.rolls.records.clear()

    def roll(self, socket, **fields):
        message = {"type": "roll", "expression": "2d6+1", **fields}
        socket.send_json_to(message)

    def answer(self, socket, message_type):
        """The first message of ``message_type`` the socket gets, schema-checked;
        presence and the like before it are skipped."""
        messages = receive_until(socket, has_message(message_type))
        found = [m for m in messages if m["type"] == message_type]
        self.assertEqual(len(found), 1, messages)
        SERVER_MESSAGE.validate(found[0])
        return found[0]

    def test_a_players_roll_reaches_everyone_and_answers_the_sender(self):
        gm = self.join(self.gm)
        other = self.join(self.other_player)
        player = self.join(self.player)
        message = {
            "type": "roll",
            "request": "r1",
            "expression": "2d6+1",
            "label": "Attack",
            "actor": self.character.as_dict(),
        }
        CLIENT_MESSAGE.validate(message)
        player.send_json_to(message)

        mine = self.answer(player, "dice.rolled")
        self.assertEqual(mine["request"], "r1")
        self.assertEqual(mine["roll_string"], "2d6+1")
        self.assertEqual(mine["header"], "Attack")
        self.assertEqual(mine["actor"], self.character.as_dict())
        self.assertEqual(mine["roller"], "Player character")
        self.assertEqual(mine["by_user_id"], self.player.pk)
        self.assertEqual(mine["color_user_id"], self.player.pk)
        self.assertEqual(len(mine["dice"]), 2)
        self.assertEqual(mine["total"], sum(die["value"] for die in mine["dice"]) + 1)
        # The others get the same roll, without the request.
        for socket in (gm, other):
            theirs = self.answer(socket, "dice.rolled")
            self.assertNotIn("request", theirs)
            self.assertEqual(theirs, {k: v for k, v in mine.items() if k != "request"})
        self.assertTrue(player.receive_nothing())
        # Recorded once, for everyone: the core has no rolls for the GM alone.
        (record,) = self.host.rolls.records
        self.assertEqual(record["actor"], self.character.as_dict())
        self.assertEqual(record["user_id"], self.player.pk)
        self.assertEqual(record["visibility"], "all")
        self.assertNotIn("hidden", record["entry"])

    def test_without_an_actor_the_roll_is_the_users_own(self):
        player = self.join(self.player)
        self.roll(player, expression="d20")
        rolled = self.answer(player, "dice.rolled")
        self.assertIsNone(rolled["actor"])
        self.assertIsNone(rolled["roller"])
        # In the roller's own colour: the dice log names the player by it (DiceLog._roller).
        self.assertEqual(
            (rolled["color_user_id"], rolled["by_user_id"]),
            (self.player.pk, self.player.pk),
        )
        self.assertEqual(rolled["header"], "")
        self.assertNotIn("request", rolled)

    def test_players_roll_only_for_their_own_sources(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        unknown = {**self.character.as_dict(), "id": "nobody"}
        errors = []
        for actor in (self.other_character.as_dict(), unknown):
            with self.subTest(actor=actor):
                self.roll(player, actor=actor, request="r2")
                error = self.answer(player, "error")
                self.assertEqual(error["code"], "role.denied")
                self.assertEqual(error["request"], "r2")
                errors.append(error)
        # An unknown source reads like someone else's: nothing to probe.
        self.assertEqual(errors[0], errors[1])
        self.assertFalse(any(m["type"] == "dice.rolled" for m in gm.receive_all()))
        self.assertEqual(self.host.rolls.records, [])

    def test_the_gm_rolls_for_any_source(self):
        gm = self.join(self.gm)
        self.roll(gm, actor=self.other_character.as_dict())
        rolled = self.answer(gm, "dice.rolled")
        self.assertEqual(rolled["actor"], self.other_character.as_dict())
        self.assertEqual(rolled["roller"], "Other character")
        # In the colour of the character's player, not the GM's.
        self.assertEqual(rolled["color_user_id"], self.other_player.pk)
        self.assertEqual(rolled["by_user_id"], self.gm.pk)
        # A source of no player has no colour, a roll of the GM's own theirs.
        npc = add_source(self, "character", "Ferryman")
        self.roll(gm, actor=npc.as_dict())
        self.assertIsNone(self.answer(gm, "dice.rolled")["color_user_id"])
        self.roll(gm)
        self.assertEqual(self.answer(gm, "dice.rolled")["color_user_id"], self.gm.pk)
        # A source that doesn't exist is no roll.
        self.roll(gm, actor={**self.character.as_dict(), "id": "nobody"})
        self.assertEqual(self.answer(gm, "error")["code"], "payload.invalid")

    def test_too_many_rolls_are_refused(self):
        player = self.join(self.player)
        for _ in range(5):
            self.roll(player)
            self.answer(player, "dice.rolled")
        self.roll(player, request="r6")
        error = self.answer(player, "error")
        self.assertEqual(error["code"], "rate.limited")
        self.assertEqual(error["request"], "r6")
        self.assertEqual(len(self.host.rolls.records), 5)

    def test_refused_rolls_count_toward_the_limit(self):
        player = self.join(self.player)
        for request in ("bad-token", "bad-context") * 2 + ("bad-token",):
            fields = (
                {"token": str(uuid.uuid4())}
                if request == "bad-token"
                else {"context": {"deep": "x" * 5000}}
            )
            self.roll(player, request=request, **fields)
            self.assertEqual(self.answer(player, "error")["request"], request)
        self.roll(player, request="r6")
        error = self.answer(player, "error")
        self.assertEqual((error["code"], error["request"]), ("rate.limited", "r6"))
        self.assertEqual(self.host.rolls.records, [])

    def test_invalid_rolls_are_refused(self):
        # Refused rolls count toward the limit (above): this test sends more.
        self.enterContext(patch("taflor_server.consumers.DIE_WINDOW", 0))
        player = self.join(self.player)
        for fields in (
            {"expression": "fireball"},
            {"expression": "0d6"},
            {"expression": ""},
            {"expression": 7},
            {"expression": "x" * 201},
            {"label": 5},
            {"actor": "me"},
            {"actor": {"provider": "fake"}},
        ):
            with self.subTest(fields=fields):
                self.roll(player, **fields)
                self.assertEqual(
                    self.answer(player, "error")["code"], "payload.invalid"
                )
        player.send_json_to({"type": "roll"})
        self.assertEqual(self.answer(player, "error")["code"], "payload.invalid")
        self.assertEqual(self.host.rolls.records, [])

    def test_a_table_without_dice_refuses_it(self):
        self.host.capabilities[self.table.pk] = set(DEFAULT_CAPABILITIES) - {"dice"}
        self.addCleanup(self.host.capabilities.pop, self.table.pk, None)
        player = self.join(self.player)
        self.roll(player)
        self.assertEqual(self.answer(player, "error")["code"], "capability.missing")

    def test_a_game_that_rolls_everything_by_hand_refuses_rolls(self):
        player = self.join(self.player)
        # Initiative by hand leaves other rolls to the server.
        self.game.settings = {"manual_rolls": "initiative"}
        self.game.save()
        self.roll(player)
        self.answer(player, "dice.rolled")
        for setting, override in (("all", None), ("none", "all")):
            with self.subTest(setting=setting, override=override):
                self.game.settings = {"manual_rolls": setting}
                self.game.save()
                with patch.object(
                    self.host,
                    "manual_rolls",
                    **(
                        {"return_value": override}
                        if override
                        else {"wraps": self.host.manual_rolls}
                    ),
                ):
                    self.roll(player, request="r7")
                    error = self.answer(player, "error")
                self.assertEqual(error["code"], "roll.manual")
                self.assertEqual(error["request"], "r7")
                self.assertEqual(
                    error["message"],
                    "This game rolls real dice: roll and enter the result",
                )
        self.assertEqual(len(self.host.rolls.records), 1)

    def test_the_dice_land_on_a_token_the_sender_may_roll_for(self):
        own = make_object(self.table, kind="token", controlled_by=[self.player])
        sheet = make_object(self.table, kind="token", source=self.character)
        gm = self.join(self.gm)
        player = self.join(self.player)
        for token, actor in ((own, None), (sheet, self.character.as_dict())):
            with self.subTest(token=token.name):
                fields = {"token": str(token.pk)}
                if actor:
                    fields["actor"] = actor
                self.roll(player, **fields)
                self.assertEqual(
                    self.answer(player, "dice.rolled")["token_id"], str(token.pk)
                )
                self.assertEqual(
                    self.answer(gm, "dice.rolled")["token_id"], str(token.pk)
                )
        self.assertEqual(
            [r["entry"].get("hidden") for r in self.host.rolls.records], [None, None]
        )

    def test_a_token_not_the_senders_reads_as_unknown(self):
        foreign = make_object(self.table, kind="token", source=self.other_character)
        hidden = make_object(
            self.table, kind="token", controlled_by=[self.player], hidden=True
        )
        note = make_object(self.table, kind="note", controlled_by=[self.player])
        elsewhere = make_object(
            make_table(game=self.game, host=self.host).table,
            kind="token",
            controlled_by=[self.player],
        )
        player = self.join(self.player)
        errors = []
        for object_id in (
            foreign.pk,
            hidden.pk,
            note.pk,
            elsewhere.pk,
            uuid.uuid4(),
        ):
            with self.subTest(object_id=object_id):
                self.roll(player, token=str(object_id), request="t")
                error = self.answer(player, "error")
                self.assertEqual(error["code"], "object.unknown")
                errors.append(error["message"])
        self.assertEqual(len(set(errors)), 1)
        self.assertEqual(self.host.rolls.records, [])
        # The GM rolls on any token of the table, a hidden one too: the
        # players then get the roll without its token.
        gm = self.join(self.gm)
        self.roll(gm, token=str(hidden.pk))
        self.assertEqual(self.answer(gm, "dice.rolled")["token_id"], str(hidden.pk))
        self.assertIsNone(self.answer(player, "dice.rolled")["token_id"])
        # Its log entry is marked, so the players' dice log shapes it too.
        (record,) = self.host.rolls.records
        self.assertTrue(record["entry"]["hidden"])

    def test_the_context_reaches_the_dice_system_with_the_servers_part(self):
        seen = []
        plain = dice_spec.SpecSystem("plain", {})
        system = SimpleNamespace(
            parse=plain.parse,
            evaluate=lambda plan, context, rng: (
                seen.append(context) or plain.evaluate(plan, {}, rng)
            ),
            initiative=lambda record, token: None,
        )
        token = make_object(self.table, kind="token", source=self.character)
        player = self.join(self.player)
        with patch.object(self.host, "dice_system", return_value=system):
            self.roll(
                player,
                actor=self.character.as_dict(),
                token=str(token.pk),
                context={"skill": "climb", "taflor": {"actor": "forged"}},
            )
            self.answer(player, "dice.rolled")
            self.roll(player)
            self.answer(player, "dice.rolled")
        self.assertEqual(
            seen,
            [
                {
                    "skill": "climb",
                    "taflor": {
                        "actor": self.character.as_dict(),
                        "token": str(token.pk),
                    },
                },
                {"taflor": {"actor": None, "token": None}},
            ],
        )

    def test_a_context_over_its_limits_is_refused(self):
        player = self.join(self.player)
        deep = {}
        for _ in range(20):
            deep = {"d": deep}
        for context in ({"text": "x" * 5000}, deep, [1]):
            with self.subTest(context=str(context)[:20]):
                self.roll(player, context=context)
                self.assertEqual(
                    self.answer(player, "error")["code"], "payload.invalid"
                )
        self.assertEqual(self.host.rolls.records, [])

    def test_the_description_goes_with_the_roll(self):
        player = self.join(self.player)
        self.roll(player, description="Climbing the wall")
        self.assertEqual(
            self.answer(player, "dice.rolled")["description"], "Climbing the wall"
        )
        self.roll(player, description="x" * 2001)
        self.assertEqual(self.answer(player, "error")["code"], "payload.invalid")

    def test_viewers_are_refused(self):
        make_public(self)
        viewer = self.join(self.stranger)
        self.roll(viewer)
        self.assertEqual(self.answer(viewer, "error")["code"], "role.viewer")


class ManualRollsTests(TestCase):
    """``dice.manual_rolls``: the game's setting, the host's override and
    what the dice system asks for at least."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        # The host itself, not the copy TestCase makes of class attributes.
        self.host = get_host()

    def manual(self, setting=None, system=None):
        self.game.settings = {} if setting is None else {"manual_rolls": setting}
        self.game.save()
        with patch.object(self.host, "dice_system", return_value=system):
            return dice.manual_rolls(self.table)

    def test_the_games_setting_by_default(self):
        self.assertEqual(self.manual(), "none")
        for setting in ("none", "initiative", "all"):
            with self.subTest(setting=setting):
                self.assertEqual(self.manual(setting), setting)
        # A setting the core doesn't know rolls on the server.
        for setting in ("everything", 1, None, ["all"]):
            with self.subTest(setting=setting):
                self.assertEqual(self.manual(setting), "none")

    def test_a_dice_system_asks_for_at_least_its_own(self):
        cards = SimpleNamespace(manual_rolls="all")
        initiative = SimpleNamespace(manual_rolls="initiative")
        self.assertEqual(self.manual("none", cards), "all")
        self.assertEqual(self.manual("initiative", cards), "all")
        self.assertEqual(self.manual("none", initiative), "initiative")
        # It never takes the game's real dice away, and its own odd value counts
        # for nothing.
        self.assertEqual(self.manual("all", initiative), "all")
        self.assertEqual(
            self.manual("all", SimpleNamespace(manual_rolls="none")), "all"
        )
        self.assertEqual(
            self.manual("initiative", SimpleNamespace(manual_rolls="x")), "initiative"
        )
        self.assertEqual(self.manual("initiative", SimpleNamespace()), "initiative")

    def test_a_host_answer_the_core_doesnt_know_rolls_on_the_server(self):
        with (
            patch.object(self.host, "manual_rolls", return_value="sometimes"),
            self.assertLogs("taflor_server.dice", "WARNING") as logs,
        ):
            self.assertEqual(self.manual(), "none")
        self.assertIn("'sometimes'", logs.output[0])
