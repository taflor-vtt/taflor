"""The combat tracker: permissions, order, turns, hidden tokens and initiative rolls."""

import uuid
from unittest.mock import patch

from django.test import TestCase

from taflor_server import api, combat, dice, fog
from taflor_server.host import InitiativeSpec, get_host
from taflor_server.models import Combat, Combatant, TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.testing.fixtures import make_object
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import add_source, create_table_world

# The player's character rolls 2d6; equal totals go to the higher tiebreak values.
CHARACTER_INITIATIVE = InitiativeSpec("2d6", (3, 2))
WOLF_INITIATIVE = InitiativeSpec("1d20", (3, 3))


def fixed_dice(*values):
    """The core's standard rolls (``dice.roll_expression``) throw ``values``."""
    return patch("taflor_server.dice.roll_die", side_effect=list(values))


def create_combat_world(test):
    """The table world plus tokens: two PCs, an NPC, a foe, a hidden foe, a plain one.

    The player's character, the NPC and the wolf have an initiative
    (``SourceRecord.initiative``); the other player's character has none, so
    its player enters it by hand.
    """
    create_table_world(test)
    test.host.provider.change(test.character, initiative=CHARACTER_INITIATIVE)
    test.npc = add_source(
        test,
        "character",
        "Ferryman",
        tags={"role": "npc"},
        initiative=InitiativeSpec("1d6"),
    )
    test.wolf = add_source(test, "foe", "Wolf", initiative=WOLF_INITIATIVE)

    def token(name, source=None, **fields):
        return make_object(
            test.table, kind=TableObject.KIND_TOKEN, name=name, source=source, **fields
        )

    test.pc = token("Player character", test.character)
    test.other_pc = token("Other character", test.other_character)
    test.npc_token = token("Ferryman", test.npc)
    test.wolf_token = token("Wolf", test.wolf)
    test.hidden_wolf = token("Hidden wolf", test.wolf, hidden=True)
    test.plain = token("Statue")
    test.note = TableObject.objects.create(
        table=test.table, kind=TableObject.KIND_NOTE, name="Note"
    )


def ids(*tokens):
    return [str(token.pk) for token in tokens]


@patch("taflor_server.protocol.group_send")
class CombatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_combat_world(cls)

    def setUp(self):
        # The host itself, not the copy TestCase makes of class attributes.
        self.host = get_host()

    def run_on_commit(self, function, *args):
        with self.captureOnCommitCallbacks(execute=True):
            return function(*args)

    def add(self, *tokens, user=None, is_gm=True):
        self.run_on_commit(combat.add, self.table, ids(*tokens), user or self.gm, is_gm)

    def initiative(self, token, value, user=None, is_gm=True):
        self.run_on_commit(
            combat.set_initiative,
            self.table,
            {"token_id": str(token.pk), "value": value},
            user or self.gm,
            is_gm,
        )

    def combatant(self, token):
        return Combatant.objects.get(token=token)

    def snapshot(self, for_gm=True):
        return combat.snapshot(combat.get_combat(self.table), for_gm)

    def order(self, for_gm=True):
        return [c["token_id"] for c in self.snapshot(for_gm)["combatants"]]

    def last_sent(self, group_send, group):
        sent = [
            call.args[1]
            for call in group_send.call_args_list
            if call.args[0] == group and call.args[1]["type"] == "combat"
        ]
        return sent[-1]["combat"] if sent else "nothing"

    def token_with(self, initiative):
        """A token of a new NPC that rolls ``initiative`` (or None)."""
        source = add_source(self, "character", "Scout", initiative=initiative)
        return make_object(self.table, kind=TableObject.KIND_TOKEN, source=source)

    # Permissions

    def test_players_add_and_remove_only_the_tokens_they_control(self, *_):
        self.add(self.pc, user=self.player, is_gm=False)
        self.assertEqual(self.order(), ids(self.pc))

        for token in (self.other_pc, self.wolf_token, self.hidden_wolf, self.note):
            with self.subTest(token=token.name), self.assertRaises(ProtocolError):
                self.add(token, user=self.player, is_gm=False)
        with self.assertRaises(ProtocolError):
            self.run_on_commit(
                combat.remove, self.table, ids(self.pc), self.other_player, False
            )
        self.run_on_commit(combat.remove, self.table, ids(self.pc), self.player, False)
        self.assertEqual(self.order(), [])

    def test_bad_input_and_non_gms_are_refused(self, *_):
        for token_ids in (None, [], "x", ["no-uuid"], [{"id": 1}]):
            with self.subTest(token_ids=token_ids), self.assertRaises(ProtocolError):
                combat.add(self.table, token_ids, self.gm, True)
        self.add(self.pc)
        for value in (1000, -100, "5", 2.5, True, None):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                self.initiative(self.pc, value)
        with self.assertRaises(ProtocolError):
            self.initiative(self.wolf_token, 5)
        with self.assertRaises(ProtocolError):
            combat.step(self.table, 1, self.gm, True)

        # Strangers and players may not run the combat.
        self.add(self.wolf_token)
        for function, args in (
            (combat.begin, (self.table, False)),
            (combat.end, (self.table, False)),
            (combat.activate, (self.table, str(self.pc.pk), False)),
            (combat.step, (self.table, -1, self.player, False)),
        ):
            with self.subTest(function=function.__name__):
                with self.assertRaises(ProtocolError):
                    function(*args)
        with self.assertRaises(ProtocolError):
            combat.combatants_to_roll(self.table, {"who": "npcs"}, self.player, False)
        with self.assertRaises(ProtocolError):
            self.initiative(self.pc, 9, user=self.stranger, is_gm=False)
        self.initiative(self.pc, 9, user=self.player, is_gm=False)
        self.assertEqual(self.combatant(self.pc).initiative, 9)

    # Order

    def test_a_tie_goes_to_the_tiebreak_values_in_order_then_chance(self, *_):
        slow_token = self.token_with(InitiativeSpec("1d6", (2, 9)))
        quick_token = self.token_with(InitiativeSpec("1d6", (3, 1)))
        clumsy_token = self.token_with(InitiativeSpec("1d6", (3, 0)))
        level_token = self.token_with(InitiativeSpec("1d6", (3, 3)))
        # The random part is the largest possible for the slower one and the
        # smallest for the faster one: the tiebreak values still decide.
        with patch("taflor_server.combat.random.randrange", return_value=999):
            slow = combat.tiebreak(slow_token)
            quick = combat.tiebreak(quick_token)
            clumsy = combat.tiebreak(clumsy_token)
            # The wolf's tiebreak is (3, 3).
            wolf = combat.tiebreak(self.wolf_token)
        with patch("taflor_server.combat.random.randrange", return_value=0):
            level_with_the_wolf = combat.tiebreak(level_token)
        self.assertGreater(quick, slow)
        self.assertGreater(quick, clumsy)
        self.assertGreater(wolf, quick)
        self.assertLess(level_with_the_wolf, wolf)
        # Equal values: chance decides.
        with patch("taflor_server.combat.random.randrange", side_effect=[5, 7]):
            first, second = (
                combat.tiebreak(level_token),
                combat.tiebreak(level_token),
            )
        self.assertEqual(second - first, 2)

    def test_the_tiebreak_takes_the_first_two_values_within_bounds(self, *_):
        spread = combat.TIEBREAK_SPREAD
        limit = combat.TIEBREAK_LIMIT
        with patch("taflor_server.combat.random.randrange", return_value=0):
            # A third value plays no part.
            self.assertEqual(
                combat.tiebreak(self.token_with(InitiativeSpec("1d6", (4, 5, 99)))),
                (4 * spread + 5) * spread,
            )
            # The second part never outweighs the first.
            self.assertEqual(
                combat.tiebreak(self.token_with(InitiativeSpec("1d6", (1, 5000)))),
                (1 * spread + spread - 1) * spread,
            )
            self.assertEqual(
                combat.tiebreak(self.token_with(InitiativeSpec("1d6", (-99999, -3)))),
                -limit * spread * spread,
            )
            # Without values (or without a spec) chance alone decides.
            self.assertEqual(combat.tiebreak(self.token_with(InitiativeSpec("1d6"))), 0)
            self.assertEqual(combat.tiebreak(self.token_with(None)), 0)

    def test_the_order_is_initiative_then_tiebreak_unrolled_last(self, *_):
        # The tiebreak follows the values of the source's initiative, then chance.
        spread = combat.TIEBREAK_SPREAD
        self.assertGreaterEqual(combat.tiebreak(self.pc), (3 * spread + 2) * spread)
        self.assertLess(combat.tiebreak(self.pc), (3 * spread + 3) * spread)
        self.assertGreaterEqual(
            combat.tiebreak(self.wolf_token), (3 * spread + 3) * spread
        )
        self.assertLess(combat.tiebreak(self.wolf_token), (3 * spread + 4) * spread)
        self.assertLess(combat.tiebreak(self.plain), spread)

        self.add(self.pc, self.other_pc, self.wolf_token, self.plain)
        Combatant.objects.filter(token=self.pc).update(tiebreak=1000)
        Combatant.objects.filter(token=self.other_pc).update(tiebreak=3000)
        self.initiative(self.pc, 8)
        self.initiative(self.other_pc, 8)
        self.initiative(self.wolf_token, 12)
        # Join order until it starts.
        self.assertEqual(
            self.order(), ids(self.pc, self.other_pc, self.wolf_token, self.plain)
        )

        self.run_on_commit(combat.begin, self.table, True)

        snapshot = self.snapshot()
        self.assertTrue(snapshot["started"])
        self.assertEqual(snapshot["round"], 1)
        self.assertEqual(snapshot["active"], str(self.wolf_token.pk))
        self.assertEqual(
            self.order(), ids(self.wolf_token, self.other_pc, self.pc, self.plain)
        )

    def test_late_joiners_go_last_until_they_roll(self, *_):
        self.add(self.pc, self.wolf_token)
        self.initiative(self.pc, 4)
        self.initiative(self.wolf_token, 9)
        self.run_on_commit(combat.step, self.table, 1, self.gm, True)
        self.run_on_commit(combat.step, self.table, 1, self.gm, True)

        self.add(self.other_pc, self.npc_token)

        self.assertEqual(self.combatant(self.other_pc).joined_round, 2)
        self.assertEqual(
            self.order(), ids(self.wolf_token, self.pc, self.other_pc, self.npc_token)
        )
        self.initiative(self.npc_token, 6)
        self.assertEqual(
            self.order(), ids(self.wolf_token, self.npc_token, self.pc, self.other_pc)
        )
        self.assertEqual(self.snapshot()["active"], str(self.wolf_token.pk))

    # Turns

    def started(self, *tokens):
        self.add(*tokens)
        for value, token in enumerate(reversed(tokens), start=1):
            self.initiative(token, value)

    def test_next_and_prev_wrap_and_count_rounds(self, *_):
        self.started(self.pc, self.wolf_token, self.npc_token)

        def step(direction):
            self.run_on_commit(combat.step, self.table, direction, self.gm, True)
            snapshot = self.snapshot()
            return snapshot["active"], snapshot["round"]

        pc, wolf, npc = ids(self.pc, self.wolf_token, self.npc_token)
        self.assertEqual(step(-1), (npc, 1))
        self.assertEqual(step(1), (pc, 2))
        self.assertEqual(step(1), (wolf, 2))
        self.assertEqual(step(1), (npc, 2))
        self.assertEqual(step(1), (pc, 3))
        self.assertEqual(step(-1), (npc, 2))
        self.assertEqual(step(-1), (wolf, 2))

    def test_the_active_player_may_end_their_turn(self, *_):
        self.started(self.pc, self.other_pc)

        with self.assertRaises(ProtocolError):
            combat.step(self.table, 1, self.other_player, False)
        with self.assertRaises(ProtocolError):
            combat.step(self.table, -1, self.player, False)
        self.run_on_commit(combat.step, self.table, 1, self.player, False)

        self.assertEqual(self.snapshot()["active"], str(self.other_pc.pk))
        with self.assertRaises(ProtocolError):
            combat.step(self.table, 1, self.player, False)

    def test_the_gm_hands_the_turn_to_anyone(self, *_):
        self.started(self.pc, self.wolf_token, self.npc_token)
        self.run_on_commit(combat.activate, self.table, str(self.npc_token.pk), True)
        self.assertEqual(self.snapshot()["active"], str(self.npc_token.pk))
        with self.assertRaises(ProtocolError):
            combat.activate(self.table, str(self.plain.pk), True)

    def test_removing_the_active_combatant_hands_the_turn_on(self, *_):
        self.started(self.pc, self.wolf_token, self.npc_token)
        self.run_on_commit(combat.remove, self.table, ids(self.pc), self.gm, True)
        self.assertEqual(self.snapshot()["active"], str(self.wolf_token.pk))

        self.run_on_commit(combat.activate, self.table, str(self.npc_token.pk), True)
        self.run_on_commit(
            combat.remove, self.table, ids(self.npc_token), self.gm, True
        )
        snapshot = self.snapshot()
        self.assertEqual(
            (snapshot["active"], snapshot["round"]), (ids(self.wolf_token)[0], 2)
        )

        self.run_on_commit(
            combat.remove, self.table, ids(self.wolf_token), self.gm, True
        )
        snapshot = self.snapshot()
        self.assertEqual((snapshot["active"], snapshot["combatants"]), (None, []))
        self.assertTrue(Combat.objects.filter(table=self.table).exists())

    def test_the_gm_creates_and_ends_the_combat(self, group_send):
        # The GM adds any token and creates the combat; players never see hidden ones.
        self.add(self.pc, self.wolf_token, self.hidden_wolf)
        self.assertEqual(
            self.snapshot(),
            {
                "round": 1,
                "started": False,
                "active": None,
                "combatants": [
                    {"token_id": token_id, "initiative": None, "rolled": False}
                    for token_id in ids(self.pc, self.wolf_token, self.hidden_wolf)
                ],
            },
        )
        self.assertEqual(
            self.last_sent(group_send, self.table.gm_group), self.snapshot()
        )
        self.assertEqual(
            [
                c["token_id"]
                for c in self.last_sent(group_send, self.table.players_group)[
                    "combatants"
                ]
            ],
            ids(self.pc, self.wolf_token),
        )
        # Adding a present token again is ignored.
        self.add(self.pc, self.wolf_token)
        self.assertEqual(self.order(), ids(self.pc, self.wolf_token, self.hidden_wolf))

        # The combat begins once the last initiative is in.
        self.initiative(self.pc, 3)
        self.initiative(self.hidden_wolf, 2)
        self.assertFalse(self.snapshot()["started"])
        self.initiative(self.wolf_token, 1)
        self.assertTrue(self.snapshot()["started"])
        self.assertEqual(self.order(for_gm=False), ids(self.pc, self.wolf_token))
        self.assertEqual(self.snapshot(for_gm=False)["active"], str(self.pc.pk))
        self.run_on_commit(combat.step, self.table, 1, self.gm, True)
        self.assertEqual(self.snapshot(for_gm=False)["active"], "hidden")
        self.assertEqual(self.snapshot()["active"], str(self.hidden_wolf.pk))

        self.run_on_commit(combat.end, self.table, True)
        self.assertFalse(Combat.objects.exists())
        self.assertIsNone(self.last_sent(group_send, self.table.gm_group))
        self.assertIsNone(self.last_sent(group_send, self.table.players_group))

    def test_rolling_for_npcs_skips_owned_and_rolled_tokens(self, *_):
        # The player's pet rolls too, but its player rolls for it.
        pet = add_source(
            self,
            "pet",
            "Hound",
            owner_user_ids=(self.player.pk,),
            initiative=InitiativeSpec("1d6"),
        )
        pet_token = make_object(self.table, kind=TableObject.KIND_TOKEN, source=pet)
        guard = self.token_with(None)
        self.add(
            self.pc,
            pet_token,
            self.npc_token,
            guard,
            self.wolf_token,
            self.hidden_wolf,
            self.plain,
        )
        self.initiative(self.wolf_token, 3)

        combatants = combat.combatants_to_roll(
            self.table, {"who": "npcs"}, self.gm, True
        )

        # Those without a way to roll too: they ask for a manual entry.
        self.assertEqual(
            [c.token for c in combatants],
            [self.npc_token, guard, self.hidden_wolf, self.plain],
        )
        with self.assertRaises(ProtocolError):
            combat.combatants_to_roll(self.table, {"who": "pcs"}, self.gm, True)

    def test_rolling_for_npcs_leaves_every_players_token_to_its_player(self, *_):
        # The same rule as Access.controls and playersToken on the client: a
        # token a player controls, as one of controlled_by or as an owner of
        # its source, is no NPC.
        led = self.token_with(None)
        led.controlled_by.set([self.other_player])
        self.add(self.pc, self.other_pc, led, self.plain)
        self.assertEqual(self.pc.controller_ids(), [])

        combatants = combat.combatants_to_roll(
            self.table, {"who": "npcs"}, self.gm, True
        )

        self.assertEqual([c.token for c in combatants], [self.plain])
        for token, user in ((self.pc, self.player), (led, self.other_player)):
            with self.subTest(token=token.name):
                self.assertTrue(combat.is_pc_token(token))
                self.assertTrue(combat.may_act_for(token, user, False))
                self.assertFalse(combat.may_act_for(token, self.stranger, False))


class CombatSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_combat_world(cls)

    def setUp(self):
        super().setUp()
        self.host = get_host()
        self.host.rolls.records.clear()

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        return socket, state

    def drain(self, socket, until):
        """The messages the socket gets until ``until(messages)`` holds, then
        the rest it got (see ``receive_until``)."""
        return receive_until(socket, until)

    def count(self, message_type, number):
        return lambda messages: len(self.of_type(messages, message_type)) >= number

    def of_type(self, messages, message_type):
        return [m for m in messages if m["type"] == message_type]

    def test_state_carries_the_combat(self):
        gm, state = self.join(self.gm)
        self.assertIsNone(state["combat"])
        gm.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.pc, self.hidden_wolf)}
        )
        self.drain(gm, self.count("combat", 1))

        _player, state = self.join(self.player)

        self.assertEqual(
            state["combat"],
            {
                "round": 1,
                "started": False,
                "active": None,
                "combatants": [
                    {"token_id": str(self.pc.pk), "initiative": None, "rolled": False}
                ],
            },
        )

    def test_a_stranger_cannot_join_and_a_player_is_refused(self):
        socket = self.sockets.open(self.table, self.stranger, language=None)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        self.assertEqual(
            socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )
        socket.disconnect()

        player, _state = self.join(self.player)
        player.send_json_to({"type": "combat.add", "token_ids": ids(self.wolf_token)})
        player.send_json_to({"type": "combat.end"})
        errors = self.of_type(self.drain(player, self.count("error", 2)), "error")
        self.assertEqual(
            [e["message"] for e in errors],
            ["not allowed to act for this token", "only the game master may do this"],
        )

    def test_rolls_go_through_the_dice_and_are_stored(self):
        """Every roll is public, a hidden token's too; players just get no
        anchor for it."""
        gm, _state = self.join(self.gm)
        player, _state = self.join(self.player)
        gm.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.pc, self.hidden_wolf)}
        )
        self.drain(gm, self.count("combat", 1))
        self.drain(player, self.count("combat", 1))

        # The character rolls its 2d6.
        with fixed_dice(5, 3):
            player.send_json_to({"type": "combat.roll", "token_ids": ids(self.pc)})
            player_messages = self.drain(player, self.count("combat", 1))
        self.drain(gm, self.count("combat", 1))
        # The wolf its 1d20; the GM's "all NPCs" leaves the player's character out.
        with fixed_dice(17):
            gm.send_json_to({"type": "combat.roll", "who": "npcs"})
            gm_messages = self.drain(gm, self.count("combat", 1))
        player_messages += self.drain(player, self.count("combat", 1))

        rolls = self.of_type(player_messages, "dice.rolled")
        self.assertEqual(
            [(r["initiative"], r["token_id"], r["total"]) for r in rolls],
            [(True, str(self.pc.pk), 8), (True, None, 17)],
        )
        self.assertEqual(rolls[0]["header"], "Initiative")
        self.assertEqual(rolls[0]["roll_string"], "2d6")
        self.assertEqual(
            [(d["sides"], d["value"]) for d in rolls[0]["dice"]], [(6, 5), (6, 3)]
        )
        self.assertEqual(rolls[0]["by_user_id"], self.player.pk)
        self.assertNotIn("batch", rolls[0])
        self.assertEqual(rolls[0]["actor"], self.character.as_dict())
        # Players don't learn the name or source of a hidden token either.
        self.assertEqual((rolls[1]["roller"], rolls[1]["actor"]), (None, None))
        gm_rolls = self.of_type(gm_messages, "dice.rolled")
        self.assertEqual(
            [(r["token_id"], r["roller"], r["actor"], r["total"]) for r in gm_rolls],
            [(str(self.hidden_wolf.pk), "Hidden wolf", self.wolf.as_dict(), 17)],
        )
        last = self.of_type(player_messages, "combat")[-1]["combat"]
        self.assertTrue(last["started"])
        self.assertEqual(last["active"], "hidden")
        self.assertEqual(
            last["combatants"],
            [{"token_id": str(self.pc.pk), "initiative": 8, "rolled": True}],
        )
        wolf = Combatant.objects.get(token=self.hidden_wolf)
        self.assertEqual(wolf.initiative, 17)
        # Both rolls are in the host's roll log, with their sources as actors.
        self.assertEqual(
            [
                (r["user_id"], r["actor"], r["result"].expression, r["result"].total)
                for r in self.host.rolls.records
            ],
            [
                (self.player.pk, self.character.as_dict(), "2d6", 8),
                (self.gm.pk, self.wolf.as_dict(), "1d20", 17),
            ],
        )

    def test_a_second_roll_for_a_rolled_combatant_stores_nothing(self):
        """Two quick rolls both pass the "already rolled" check before either
        stores: the second is shown but the first stays. The GM's entry still
        replaces it."""
        gm, _state = self.join(self.gm)
        player, _state = self.join(self.player)
        gm.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.pc, self.wolf_token)}
        )
        self.drain(gm, self.count("combat", 1))
        self.drain(player, self.count("combat", 1))
        # The second roll's check saw the combatant unrolled.
        stale = combat.combatants_to_roll(
            self.table, {"token_ids": ids(self.pc)}, self.player, False
        )
        with fixed_dice(5, 3):
            player.send_json_to({"type": "combat.roll", "token_ids": ids(self.pc)})
            self.drain(player, self.count("combat", 1))
        self.drain(gm, self.count("combat", 1))
        with (
            patch.object(combat, "combatants_to_roll", return_value=stale),
            fixed_dice(6, 6),
        ):
            player.send_json_to({"type": "combat.roll", "token_ids": ids(self.pc)})
            messages = self.drain(player, self.count("dice.rolled", 1))
        self.assertEqual(self.of_type(messages, "combat"), [])
        self.assertEqual(Combatant.objects.get(token=self.pc).initiative, 8)
        # Both rolls are in the roll log, once each, though only the first counts.
        self.assertEqual([r["result"].total for r in self.host.rolls.records], [8, 12])
        gm.send_json_to(
            {"type": "combat.set_initiative", "token_id": str(self.pc.pk), "value": 15}
        )
        self.drain(gm, self.count("combat", 1))
        self.assertEqual(Combatant.objects.get(token=self.pc).initiative, 15)

    def test_the_rolls_of_one_request_share_a_batch(self):
        gm, _state = self.join(self.gm)
        player, _state = self.join(self.player)
        gm.send_json_to(
            {
                "type": "combat.add",
                "token_ids": ids(self.npc_token, self.wolf_token, self.hidden_wolf),
            }
        )
        self.drain(gm, self.count("combat", 1))
        self.drain(player, self.count("combat", 1))

        with fixed_dice(4, 4, 4):
            gm.send_json_to({"type": "combat.roll", "who": "npcs"})
            gm_messages = self.drain(gm, self.count("combat", 3))
        player_messages = self.drain(player, self.count("combat", 3))
        gm_rolls = self.of_type(gm_messages, "dice.rolled")
        player_rolls = self.of_type(player_messages, "dice.rolled")

        batches = {r["batch"] for r in gm_rolls}
        self.assertEqual(len(gm_rolls), 3)
        self.assertEqual(len(batches), 1)
        self.assertEqual(
            [(r["token_id"], r["batch"]) for r in player_rolls],
            [
                (str(self.npc_token.pk), *batches),
                (str(self.wolf_token.pk), *batches),
                (None, *batches),
            ],
        )
        self.assertEqual(len(self.host.rolls.records), 3)

    def test_a_source_without_initiative_asks_for_a_manual_entry(self):
        player, _state = self.join(self.other_player)
        player.send_json_to({"type": "combat.add", "token_ids": ids(self.other_pc)})
        self.drain(player, self.count("combat", 1))

        player.send_json_to({"type": "combat.roll", "token_ids": ids(self.other_pc)})
        messages = self.drain(player, self.count("error", 1))

        self.assertEqual(
            self.of_type(messages, "error"),
            [
                {
                    "type": "error",
                    "message": "Roll your dice and enter the result",
                    "code": "combat.manual",
                    "id": str(self.other_pc.pk),
                }
            ],
        )
        self.assertEqual(self.of_type(messages, "dice.rolled"), [])
        self.assertEqual(self.host.rolls.records, [])
        player.send_json_to(
            {
                "type": "combat.set_initiative",
                "token_id": str(self.other_pc.pk),
                "value": 7,
            }
        )
        messages = self.drain(player, self.count("combat", 1))
        combat_message = self.of_type(messages, "combat")[-1]
        self.assertEqual(combat_message["combat"]["combatants"][0]["initiative"], 7)
        self.assertTrue(combat_message["combat"]["started"])

    def test_an_initiative_the_core_cannot_roll_asks_for_a_manual_entry(self):
        player, _state = self.join(self.player)
        player.send_json_to({"type": "combat.add", "token_ids": ids(self.pc)})
        self.drain(player, self.count("combat", 1))
        # Fate dice need the host's dice system; the core rolls NdS±M only.
        self.host.provider.change(self.character, initiative=InitiativeSpec("4dF"))
        self.addCleanup(
            self.host.provider.change, self.character, initiative=CHARACTER_INITIATIVE
        )

        player.send_json_to({"type": "combat.roll", "token_ids": ids(self.pc)})
        errors = self.of_type(self.drain(player, self.count("error", 1)), "error")

        self.assertEqual([e.get("code") for e in errors], ["combat.manual"])
        self.assertEqual(self.host.rolls.records, [])
        self.assertIsNone(Combatant.objects.get(token=self.pc).initiative)

    def errors(self, messages):
        return [(e["code"], e.get("id")) for e in self.of_type(messages, "error")]

    def test_a_game_that_rolls_initiative_by_hand_rolls_nothing(self):
        # Game.settings["manual_rolls"]: "initiative" and "all" alike.
        for setting in ("initiative", "all"):
            with self.subTest(setting=setting):
                self.game.settings = {"manual_rolls": setting}
                self.game.save()
                gm, _state = self.join(self.gm)
                gm.send_json_to(
                    {"type": "combat.add", "token_ids": ids(self.npc_token, self.pc)}
                )
                self.drain(gm, self.count("combat", 1))
                for request in (
                    {"who": "npcs"},
                    {"token_ids": ids(self.npc_token, self.pc)},
                ):
                    gm.send_json_to({"type": "combat.roll", **request})
                    messages = self.drain(gm, self.count("error", 1))
                    # One refusal without a token: the client enters them all.
                    self.assertEqual(self.errors(messages), [("combat.manual", None)])
                    self.assertEqual(self.of_type(messages, "dice.rolled"), [])
                self.assertEqual(self.host.rolls.records, [])
                gm.send_json_to({"type": "combat.end"})
                self.drain(gm, self.count("combat", 1))
                gm.disconnect()

    def test_the_host_decides_over_the_games_setting(self):
        self.game.settings = {"manual_rolls": "initiative"}
        self.game.save()
        gm, _state = self.join(self.gm)
        gm.send_json_to({"type": "combat.add", "token_ids": ids(self.npc_token)})
        self.drain(gm, self.count("combat", 1))
        # A host that keeps the setting itself (PhaseSix: "roll on site").
        with (
            patch.object(self.host, "manual_rolls", return_value="none"),
            fixed_dice(4),
        ):
            gm.send_json_to({"type": "combat.roll", "who": "npcs"})
            messages = self.drain(gm, self.count("combat", 1))
        self.assertEqual(self.errors(messages), [])
        self.assertEqual(
            [r["total"] for r in self.of_type(messages, "dice.rolled")], [4]
        )

    def test_a_manual_spec_asks_for_its_token_and_the_others_roll(self):
        self.host.provider.change(self.npc, initiative=InitiativeSpec(manual=True))
        self.host.provider.change(
            self.wolf,
            initiative=InitiativeSpec("1d20", label="Initiative (*Dexterity*d20)"),
        )
        self.addCleanup(
            self.host.provider.change, self.npc, initiative=InitiativeSpec("1d6")
        )
        self.addCleanup(
            self.host.provider.change, self.wolf, initiative=WOLF_INITIATIVE
        )
        gm, _state = self.join(self.gm)
        gm.send_json_to(
            {
                "type": "combat.add",
                "token_ids": ids(self.npc_token, self.wolf_token, self.plain),
            }
        )
        self.drain(gm, self.count("combat", 1))
        with fixed_dice(11):
            gm.send_json_to({"type": "combat.roll", "who": "npcs"})
            messages = self.drain(gm, self.count("error", 2))

        (rolled,) = self.of_type(messages, "dice.rolled")
        self.assertEqual(
            (rolled["token_id"], rolled["total"], rolled["initiative"]),
            (str(self.wolf_token.pk), 11, True),
        )
        self.assertEqual(rolled["header"], "Initiative")
        self.assertEqual(rolled["description"], "Initiative (*Dexterity*d20)")
        # The NPC with a manual spec and the plain token, each with a refusal
        # of its own: the client enters only those by hand.
        self.assertEqual(
            self.errors(messages),
            [
                ("combat.manual", str(self.npc_token.pk)),
                ("combat.manual", str(self.plain.pk)),
            ],
        )
        # The roll log can tell an initiative roll and gets its label.
        (record,) = self.host.rolls.records
        self.assertTrue(record["entry"]["initiative"])
        self.assertEqual(record["entry"]["description"], "Initiative (*Dexterity*d20)")
        self.assertEqual(Combatant.objects.get(token=self.wolf_token).initiative, 11)
        self.assertIsNone(Combatant.objects.get(token=self.npc_token).initiative)

    def test_the_log_row_has_the_colour_of_the_tokens_player(self):
        gm, _state = self.join(self.gm)
        player, _state = self.join(self.player)
        hidden_pc = make_object(
            self.table,
            kind=TableObject.KIND_TOKEN,
            name="Scouting",
            source=self.character,
            hidden=True,
        )
        gm.send_json_to(
            {
                "type": "combat.add",
                "token_ids": ids(self.pc, self.wolf_token, hidden_pc),
            }
        )
        self.drain(gm, self.count("combat", 1))
        self.drain(player, self.count("combat", 1))
        # The GM rolls for all three: the player's character in the player's
        # colour, the wolf in nobody's.
        with fixed_dice(1, 2, 3, 4, 5):
            gm.send_json_to(
                {
                    "type": "combat.roll",
                    "token_ids": ids(self.pc, self.wolf_token, hidden_pc),
                }
            )
            gm_messages = self.drain(gm, self.count("combat", 3))
        player_messages = self.drain(player, self.count("combat", 3))
        colours = [
            (r["total"], r["color_user_id"], r["by_user_id"])
            for r in self.of_type(gm_messages, "dice.rolled")
        ]
        self.assertEqual(
            colours,
            [
                (3, self.player.pk, self.gm.pk),
                (3, None, self.gm.pk),
                (9, self.player.pk, self.gm.pk),
            ],
        )
        self.assertEqual(
            [record["entry"]["color_user_id"] for record in self.host.rolls.records],
            [self.player.pk, None, self.player.pk],
        )
        # Players get no colour for the hidden token: it would tell whose it is.
        self.assertEqual(
            [r["color_user_id"] for r in self.of_type(player_messages, "dice.rolled")],
            [self.player.pk, None, None],
        )
        (_pc, _wolf, hidden) = dice.roll_history(self.table, self.player)["records"][
            ::-1
        ]
        self.assertIsNone(hidden["color_user_id"])

    def test_deleting_the_active_token_hands_the_turn_on(self):
        gm, _state = self.join(self.gm)
        player, _state = self.join(self.player)
        gm.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.wolf_token, self.pc)}
        )
        for token, value in ((self.wolf_token, 9), (self.pc, 2)):
            gm.send_json_to(
                {
                    "type": "combat.set_initiative",
                    "token_id": str(token.pk),
                    "value": value,
                }
            )
        self.drain(gm, self.count("combat", 3))
        self.drain(player, self.count("combat", 3))

        gm.send_json_to({"type": "object.delete", "id": str(self.wolf_token.pk)})

        messages = self.drain(player, self.count("combat", 1))
        last = self.of_type(messages, "combat")[-1]["combat"]
        self.assertEqual(last["active"], str(self.pc.pk))
        self.assertEqual([c["token_id"] for c in last["combatants"]], [str(self.pc.pk)])

    def test_hiding_a_combatant_resends_the_players_snapshot(self):
        gm, _state = self.join(self.gm)
        player, _state = self.join(self.player)
        gm.send_json_to(
            {"type": "combat.add", "token_ids": ids(self.pc, self.wolf_token)}
        )
        self.drain(gm, self.count("combat", 1))
        self.drain(player, self.count("combat", 1))

        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.wolf_token.pk),
                "patch": {"hidden": True},
            }
        )
        hidden = self.of_type(self.drain(player, self.count("combat", 1)), "combat")
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.wolf_token.pk),
                "patch": {"hidden": False},
            }
        )
        shown = self.of_type(self.drain(player, self.count("combat", 1)), "combat")

        self.assertEqual(
            [c["token_id"] for c in hidden[-1]["combat"]["combatants"]],
            ids(self.pc),
        )
        self.assertEqual(
            [c["token_id"] for c in shown[-1]["combat"]["combatants"]],
            ids(self.pc, self.wolf_token),
        )

    def test_a_table_without_combat_refuses_it(self):
        self.host.capabilities[self.table.pk] = {"core", "rolls"}
        self.addCleanup(self.host.capabilities.pop, self.table.pk, None)
        gm, _state = self.join(self.gm)

        gm.send_json_to({"type": "combat.add", "token_ids": ids(self.pc)})
        errors = self.of_type(self.drain(gm, self.count("error", 1)), "error")

        self.assertEqual(
            [e["message"] for e in errors], ["this table does not offer this"]
        )
        self.assertFalse(Combat.objects.exists())


class ApiCombatTests(TestCase):
    """A host puts tokens into the combat and sets their initiative
    (``api.add_combatant``, ``set_initiative``, ``remove_combatant``), as
    the GM does at the table, with one broadcast per change."""

    @classmethod
    def setUpTestData(cls):
        create_combat_world(cls)

    def setUp(self):
        self.host = get_host()
        self.group_send = self.enterContext(patch("taflor_server.protocol.group_send"))

    def call(self, function, *args, **kwargs):
        """``function``, committed; the combat snapshots sent, per group."""
        self.group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            result = function(self.table, *args, **kwargs)
        sent = {"gm": [], "players": []}
        for call in self.group_send.call_args_list:
            group, message = call.args[0], call.args[1]
            if message["type"] == "combat":
                key = "gm" if group == self.table.gm_group else "players"
                sent[key].append(message["combat"])
        return result, sent

    def entries(self, snapshot):
        return {c["token_id"]: c["initiative"] for c in snapshot["combatants"]}

    def test_a_host_adds_a_token_once_and_everyone_hears_it_once(self):
        added, sent = self.call(api.add_combatant, self.pc.pk)
        self.assertTrue(added)
        self.assertEqual(len(sent["gm"]), 1)
        self.assertEqual(len(sent["players"]), 1)
        self.assertEqual(self.entries(sent["gm"][0]), {str(self.pc.pk): None})
        self.assertEqual(sent["gm"][0]["round"], 1)
        # Adding it again updates it: still one combatant.
        added, sent = self.call(api.add_combatant, str(self.pc.pk), initiative=12)
        self.assertFalse(added)
        self.assertEqual(Combatant.objects.filter(token=self.pc).count(), 1)
        self.assertEqual(self.entries(sent["gm"][0]), {str(self.pc.pk): 12})
        self.assertEqual(len(sent["gm"]), 1)
        # Its only combatant has an initiative: the combat began.
        self.assertTrue(sent["gm"][0]["started"])
        self.assertEqual(sent["gm"][0]["active"], str(self.pc.pk))

    def test_an_initiative_counts_as_rolled_and_the_combat_begins_when_all_have_one(
        self,
    ):
        self.call(api.add_combatant, self.pc.pk)
        _added, sent = self.call(api.add_combatant, self.wolf_token.pk, initiative=7)
        self.assertFalse(sent["gm"][0]["started"])
        self.assertEqual(
            self.entries(sent["gm"][0]),
            {str(self.wolf_token.pk): 7, str(self.pc.pk): None},
        )
        _none, sent = self.call(api.set_initiative, self.pc.pk, 15)
        self.assertTrue(sent["gm"][0]["started"])
        self.assertEqual(
            [c["token_id"] for c in sent["gm"][0]["combatants"]],
            [str(self.pc.pk), str(self.wolf_token.pk)],
        )
        self.assertEqual(len(sent["players"]), 1)

    def test_hidden_tokens_follow_the_gms_rules(self):
        self.call(api.add_combatant, self.pc.pk)
        _added, sent = self.call(api.add_combatant, self.hidden_wolf.pk, initiative=20)
        self.assertEqual(
            self.entries(sent["gm"][0]),
            {str(self.pc.pk): None, str(self.hidden_wolf.pk): 20},
        )
        self.assertEqual(self.entries(sent["players"][0]), {str(self.pc.pk): None})
        # The hidden wolf goes first: the players learn only that someone acts.
        _none, sent = self.call(api.set_initiative, self.pc.pk, 10)
        self.assertEqual(sent["gm"][0]["active"], str(self.hidden_wolf.pk))
        self.assertEqual(sent["players"][0]["active"], "hidden")
        self.assertEqual(self.entries(sent["players"][0]), {str(self.pc.pk): 10})

    def test_only_tokens_of_the_table_are_refused_cleanly(self):
        other_table = api.create_table(self.game, "Other")
        elsewhere = make_object(other_table, kind=TableObject.KIND_TOKEN, name="Far")
        for object_id in (elsewhere.pk, self.note.pk, uuid.uuid4(), "not an id"):
            for function, args in (
                (api.add_combatant, ()),
                (api.set_initiative, (3,)),
                (api.remove_combatant, ()),
            ):
                with self.subTest(object_id=object_id, function=function.__name__):
                    with self.assertRaises(ProtocolError) as refused:
                        self.call(function, object_id, *args)
                    self.assertEqual(refused.exception.code, "object.unknown")
        self.assertFalse(Combat.objects.exists())
        for value in (1000, -100, 2.5, True, "3"):
            with self.subTest(value=value), self.assertRaises(ProtocolError) as bad:
                self.call(api.add_combatant, self.pc.pk, initiative=value)
            self.assertEqual(bad.exception.code, "payload.invalid")
        self.assertFalse(Combat.objects.exists())
        self.group_send.assert_not_called()

    def test_setting_an_initiative_needs_the_token_in_the_combat(self):
        with self.assertRaises(ProtocolError) as refused:
            self.call(api.set_initiative, self.pc.pk, 3)
        self.assertEqual(refused.exception.code, "combat.inactive")
        self.call(api.add_combatant, self.wolf_token.pk)
        with self.assertRaises(ProtocolError) as refused:
            self.call(api.set_initiative, self.pc.pk, 3)
        self.assertEqual(refused.exception.code, "payload.invalid")

    def test_a_host_removes_a_combatant_and_the_turn_moves_on(self):
        self.call(api.add_combatant, self.pc.pk, initiative=15)
        self.call(api.add_combatant, self.wolf_token.pk, initiative=7)
        self.assertEqual(combat.get_combat(self.table).active.token, self.pc)
        removed, sent = self.call(api.remove_combatant, self.pc.pk)
        self.assertTrue(removed)
        self.assertEqual(self.entries(sent["gm"][0]), {str(self.wolf_token.pk): 7})
        self.assertEqual(sent["gm"][0]["active"], str(self.wolf_token.pk))
        self.assertEqual(len(sent["players"]), 1)
        # Not in the combat: nothing changes, nobody hears of it.
        removed, sent = self.call(api.remove_combatant, self.pc.pk)
        self.assertFalse(removed)
        self.assertEqual(sent, {"gm": [], "players": []})

    def test_the_fog_lock_comes_before_the_combat_row(self):
        taken = []
        fog_lock, combat_lock = fog.lock, combat.lock

        def take_fog(table):
            taken.append("fog")
            return fog_lock(table)

        def take_combat(table):
            taken.append("combat")
            return combat_lock(table)

        self.enterContext(patch("taflor_server.fog.lock", take_fog))
        self.enterContext(patch("taflor_server.combat.lock", take_combat))
        self.call(api.add_combatant, self.pc.pk, initiative=4)
        self.call(api.set_initiative, self.pc.pk, 5)
        self.assertEqual(taken, ["fog", "combat", "fog", "combat"])

    def test_keep_existing_sets_only_a_first_initiative(self):
        self.call(api.add_combatant, self.pc.pk)
        self.call(api.add_combatant, self.wolf_token.pk)
        stored, sent = self.call(api.set_initiative, self.pc.pk, 8, keep_existing=True)
        self.assertTrue(stored)
        self.assertEqual(len(sent["gm"]), 1)
        # A re-roll keeps the first value, and nobody hears of it.
        stored, sent = self.call(api.set_initiative, self.pc.pk, 19, keep_existing=True)
        self.assertFalse(stored)
        self.assertEqual(sent, {"gm": [], "players": []})
        self.assertEqual(api.initiative_of(self.table, self.pc.pk), 8)
        # Without it the value is replaced, as the GM's entry does.
        stored, _sent = self.call(api.set_initiative, self.pc.pk, 19)
        self.assertTrue(stored)
        self.assertEqual(api.initiative_of(self.table, str(self.pc.pk)), 19)
        # The refusals stay those of set_initiative.
        with self.assertRaises(ProtocolError) as refused:
            self.call(api.set_initiative, self.npc_token.pk, 3, keep_existing=True)
        self.assertEqual(refused.exception.code, "payload.invalid")

    def test_initiative_of_reads_the_tracker(self):
        # No combat, not a combatant, not rolled: None.
        self.assertIsNone(api.initiative_of(self.table, self.pc.pk))
        self.call(api.add_combatant, self.wolf_token.pk, initiative=-3)
        self.assertIsNone(api.initiative_of(self.table, self.pc.pk))
        self.call(api.add_combatant, self.pc.pk)
        self.assertIsNone(api.initiative_of(self.table, self.pc.pk))
        self.assertEqual(api.initiative_of(self.table, self.wolf_token.pk), -3)
        # Hidden tokens are the host's to read, as the GM's.
        self.call(api.add_combatant, self.hidden_wolf.pk, initiative=11)
        self.assertEqual(api.initiative_of(self.table, self.hidden_wolf.pk), 11)
        other_table = api.create_table(self.game, "Other")
        elsewhere = make_object(other_table, kind=TableObject.KIND_TOKEN, name="Far")
        for object_id in (elsewhere.pk, self.note.pk, "not an id"):
            with self.subTest(object_id=object_id):
                with self.assertRaises(ProtocolError) as refused:
                    api.initiative_of(self.table, object_id)
                self.assertEqual(refused.exception.code, "object.unknown")
