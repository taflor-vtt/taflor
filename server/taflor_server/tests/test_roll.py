"""``roll`` (SPEC §6.6): a roll through the game's dice system, e.g. for a sheet."""

from django.test import TestCase
from taflor_protocol import validator

from taflor_server.host import DEFAULT_CAPABILITIES
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import create_table_world, has_message, make_public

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
        self.assertEqual(len(mine["dice"]), 2)
        self.assertEqual(mine["total"], sum(die["value"] for die in mine["dice"]) + 1)
        # The others get the same roll, without the request.
        for socket in (gm, other):
            theirs = self.answer(socket, "dice.rolled")
            self.assertNotIn("request", theirs)
            self.assertEqual(theirs, {k: v for k, v in mine.items() if k != "request"})
        self.assertTrue(player.receive_nothing())
        (record,) = self.host.rolls.records
        self.assertEqual(record["actor"], self.character.as_dict())
        self.assertEqual(record["user_id"], self.player.pk)

    def test_without_an_actor_the_roll_is_the_users_own(self):
        player = self.join(self.player)
        self.roll(player, expression="d20")
        rolled = self.answer(player, "dice.rolled")
        self.assertIsNone(rolled["actor"])
        self.assertIsNone(rolled["roller"])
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

    def test_invalid_rolls_are_refused(self):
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

    def test_viewers_are_refused(self):
        make_public(self)
        viewer = self.join(self.stranger)
        self.roll(viewer)
        self.assertEqual(self.answer(viewer, "error")["code"], "role.viewer")
