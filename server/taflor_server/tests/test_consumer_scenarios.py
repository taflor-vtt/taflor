"""Multi-client scenarios for the table websocket: a GM and two players.

``tests.py`` covers each message type on its own. These tests follow one
change through every connected client, so a hidden object never leaks to a
player and permissions follow GM changes (hide, lock, controlled_by) at once.
"""

import json
import uuid

from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from taflor_protocol import validator

from taflor_server import protocol
from taflor_server.models import TableObject
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world, make_public

ERROR_SCHEMA = validator("protocol/v3/error.json")
CLIENT_MESSAGE = validator("protocol/v3/client-message.json")


class TableScenarioTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.map = TableObject.objects.create(
            table=cls.table, kind="image", name="Map", layer="map", z=1
        )
        cls.secret = TableObject.objects.create(
            table=cls.table, kind="image", name="Secret", hidden=True, z=2
        )
        cls.hero = TableObject.objects.create(
            table=cls.table, kind="token", name="Hero", z=3
        )
        cls.hero.controlled_by.add(cls.player)

    def setUp(self):
        super().setUp()
        # The host itself, not the copy ``setUpTestData`` attributes give a
        # test; the seats a test changes come back afterwards.
        self.host = type(self).host
        seats = {table: dict(users) for table, users in self.host.seats.items()}
        self.addCleanup(setattr, self.host, "seats", seats)

    def connect(self, user):
        socket = self.sockets.open(self.table, user, language=None)
        connected, _code = socket.connect()
        return connected, socket

    def join(self, user):
        connected, socket = self.connect(user)
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def join_all(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        other, _ = self.join(self.other_player)
        return gm, player, other

    def leave(self, socket):
        socket.disconnect()

    def send(self, socket, message):
        """Send a well-formed message: it matches the protocol's schema (the
        sockets check what comes back, ``TableSockets.check_schemas``)."""
        CLIENT_MESSAGE.validate(message)
        socket.send_json_to(message)

    def update(self, socket, obj, **patch):
        self.send(socket, {"type": "object.update", "id": str(obj.pk), "patch": patch})

    def preview(self, socket, obj, **patch):
        self.send(socket, {"type": "object.preview", "id": str(obj.pk), "patch": patch})

    def send_raw_x(self, socket, literal):
        """Move the hero to x given as a raw JSON number literal."""
        message = {"type": "object.update", "id": str(self.hero.pk), "patch": {}}
        socket.send_to(
            text_data=json.dumps(message).replace("{}", f'{{"x": {literal}}}')
        )

    def assert_error(self, socket, object_id=None, code=None):
        """The next message is an error of the protocol (SPEC §6.3): with a
        known code, never ``internal.error`` (a refusal by rule is no bug)."""
        message = socket.receive_json_from()
        self.assertEqual(message["type"], "error", message)
        ERROR_SCHEMA.validate(message)
        self.assertIn(message["code"], protocol.ERROR_CODES)
        self.assertNotEqual(message["code"], protocol.INTERNAL_ERROR, message)
        if code is not None:
            self.assertEqual(message["code"], code, message)
        if object_id is not None:
            self.assertEqual(message["id"], str(object_id))
        return message

    def assert_silent(self, *sockets):
        for socket in sockets:
            self.assertTrue(socket.receive_nothing())

    def assert_alive(self, socket):
        """The socket still answers after a rejected message."""
        self.update(socket, self.hero, x=1)
        message = socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted", message)

    def get(self, obj):
        return TableObject.objects.get(pk=obj.pk)

    @staticmethod
    def names(state):
        return [obj["name"] for obj in state["objects"]]

    # Access

    def members_only(self):
        make_public(self, False)

    def assert_denied(self, user):
        connected, socket = self.connect(user)
        self.assertTrue(connected)
        self.assertEqual(
            socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )

    def test_anonymous_and_strangers_only_watch_while_members_connect(self):
        make_public(self)
        for user in (AnonymousUser(), self.stranger):
            with self.subTest(user=user):
                _socket, state = self.join(user)
                self.assertEqual(state["me"]["role"], "viewer")
        self.members_only()
        for user in (AnonymousUser(), self.stranger):
            with self.subTest(user=user):
                self.assert_denied(user)
        for user in (self.gm, self.player, self.other_player):
            with self.subTest(user=user):
                _socket, state = self.join(user)
                self.assertEqual(state["me"]["user_id"], user.pk)

    def test_player_who_lost_the_seat_reconnects_only_as_viewer(self):
        make_public(self)
        player, _ = self.join(self.player)
        self.leave(player)
        del self.host.seats[self.table.pk][self.player.pk]
        _socket, state = self.join(self.player)
        self.assertEqual(state["me"]["role"], "viewer")
        self.leave(_socket)
        self.members_only()
        self.assert_denied(self.player)

    # Hide / unhide

    def test_hide_and_unhide_reach_every_player(self):
        gm, player, other = self.join_all()

        self.update(gm, self.hero, hidden=True)
        self.assertTrue((gm.receive_json_from())["object"]["hidden"])
        for socket in (player, other):
            self.assertEqual(
                socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.hero.pk)},
            )

        # Hiding an object that is already hidden sends nothing new to players.
        self.update(gm, self.hero, hidden=True, x=40)
        gm.receive_json_from()
        self.assert_silent(player, other)

        self.update(gm, self.hero, hidden=False)
        gm.receive_json_from()
        for socket in (player, other):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "object.upserted")
            self.assertEqual(message["object"]["x"], 40)
            self.assertEqual(message["object"]["controlled_by"], [self.player.pk])

    def test_hidden_object_is_unknown_to_players(self):
        gm, player, other = self.join_all()

        self.update(player, self.secret, x=5)
        hidden_error = self.assert_error(player, self.secret.pk, "object.unknown")
        missing = uuid.uuid4()
        player.send_json_to(
            {"type": "object.update", "id": str(missing), "patch": {"x": 5}}
        )
        missing_error = self.assert_error(player, missing, "object.unknown")
        # Same answer as for an id that doesn't exist: nothing to learn.
        del hidden_error["id"], missing_error["id"]
        self.assertEqual(hidden_error, missing_error)

        self.preview(player, self.secret, x=5)
        self.assert_error(player, self.secret.pk, "object.unknown")
        # Even a player who controls the hidden object (conformance
        # scenario core/hidden-unknown).
        self.secret.controlled_by.add(self.player)
        self.update(player, self.secret, x=5)
        self.assertEqual(
            self.assert_error(player, self.secret.pk, "object.unknown")["message"],
            missing_error["message"],
        )
        self.assert_silent(gm, other)
        self.assertEqual((self.get(self.secret)).x, 0)

    def test_previews_of_hidden_objects_stay_with_the_gm(self):
        gm, player, other = self.join_all()
        second_gm, _ = self.join(self.gm)

        self.preview(gm, self.secret, x=10, y=20)
        message = second_gm.receive_json_from()
        self.assertEqual(message["type"], "object.preview")
        self.assertEqual(message["id"], str(self.secret.pk))
        self.assertEqual(message["by"], self.gm.pk)
        self.assert_silent(gm, player, other)

    def test_hiding_an_object_stops_a_players_drag(self):
        gm, player, other = self.join_all()

        self.preview(player, self.hero, x=10)
        self.assertEqual((other.receive_json_from())["type"], "object.preview")
        gm.receive_json_from()

        self.update(gm, self.hero, hidden=True)
        gm.receive_json_from()
        player.receive_json_from()
        other.receive_json_from()

        self.preview(player, self.hero, x=20)
        self.assert_error(player, self.hero.pk)
        self.update(player, self.hero, x=20)
        self.assert_error(player, self.hero.pk)
        self.assert_silent(gm, other)
        self.assertEqual((self.get(self.hero)).x, 0)

    def test_hidden_object_created_for_a_player_appears_when_unhidden(self):
        gm, player, other = self.join_all()

        gm.send_json_to(
            {"type": "object.create", "kind": "token", "hidden": True,
             "controlled_by": [self.other_player.pk]}
        )  # fmt: skip
        created = (gm.receive_json_from())["object"]
        self.assert_silent(player, other)
        token = TableObject.objects.get(pk=created["id"])

        self.update(other, token, x=3)
        self.assert_error(other, token.pk)

        self.update(gm, token, hidden=False)
        gm.receive_json_from()
        for socket in (player, other):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "object.upserted")
            self.assertEqual(message["object"]["id"], created["id"])

        self.update(other, token, x=3)
        for socket in (gm, player, other):
            self.assertEqual((socket.receive_json_from())["object"]["x"], 3)

    # Delete

    def test_deleting_hidden_and_visible_objects(self):
        gm, player, other = self.join_all()
        second_gm, _ = self.join(self.gm)

        gm.send_json_to({"type": "object.delete", "id": str(self.secret.pk)})
        for socket in (gm, second_gm):
            self.assertEqual(
                socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.secret.pk)},
            )
        self.assert_silent(player, other)

        gm.send_json_to({"type": "object.delete", "id": str(self.secret.pk)})
        self.assert_error(gm, self.secret.pk)

        other.send_json_to({"type": "object.delete", "id": str(self.map.pk)})
        self.assert_error(other, self.map.pk)
        self.assert_silent(gm, player)

        gm.send_json_to({"type": "object.delete", "id": str(self.map.pk)})
        for socket in (gm, second_gm, player, other):
            self.assertEqual(
                socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.map.pk)},
            )

    def test_moving_a_deleted_object_is_rejected(self):
        gm, player, other = self.join_all()
        gm.send_json_to({"type": "object.delete", "id": str(self.hero.pk)})
        for socket in (gm, player, other):
            socket.receive_json_from()

        self.update(player, self.hero, x=1)
        self.assert_error(player, self.hero.pk)
        self.preview(player, self.hero, x=1)
        self.assert_error(player, self.hero.pk)
        self.assert_silent(gm, other)

    # controlled_by

    def test_controlled_by_changes_take_effect_immediately(self):
        gm, player, other = self.join_all()

        self.update(other, self.hero, x=1)
        self.assert_error(other, self.hero.pk)

        self.update(gm, self.hero, controlled_by=[self.other_player.pk])
        for socket in (gm, player, other):
            message = socket.receive_json_from()
            self.assertEqual(message["object"]["controlled_by"], [self.other_player.pk])

        self.update(other, self.hero, x=2)
        for socket in (gm, player, other):
            self.assertEqual((socket.receive_json_from())["object"]["x"], 2)

        self.update(player, self.hero, x=3)
        self.assert_error(player, self.hero.pk)
        self.preview(player, self.hero, x=3)
        self.assert_error(player, self.hero.pk)
        self.assert_silent(gm, other)

    def test_controlled_by_only_names_table_members(self):
        gm, player, _other = self.join_all()

        self.update(gm, self.hero, controlled_by=[self.stranger.pk])
        self.assert_error(gm, self.hero.pk)
        self.update(player, self.hero, controlled_by=[self.player.pk])
        self.assert_error(player, self.hero.pk)
        hero = self.get(self.hero)
        self.assertEqual(hero.controller_ids(), [self.player.pk])

    def test_controlled_by_change_of_hidden_object_stays_with_gm(self):
        gm, player, other = self.join_all()
        self.update(gm, self.secret, controlled_by=[self.player.pk])
        self.assertEqual(
            (gm.receive_json_from())["object"]["controlled_by"],
            [self.player.pk],
        )
        self.assert_silent(player, other)
        self.update(player, self.secret, x=1)
        self.assert_error(player, self.secret.pk)

    # Lock

    def test_lock_blocks_players_but_not_the_gm(self):
        gm, player, other = self.join_all()

        self.update(gm, self.hero, locked=True)
        for socket in (gm, player, other):
            self.assertTrue((socket.receive_json_from())["object"]["locked"])

        self.update(player, self.hero, x=5)
        self.assert_error(player, self.hero.pk)
        self.preview(player, self.hero, x=5)
        self.assert_error(player, self.hero.pk)
        self.assert_silent(gm, other)

        self.update(gm, self.hero, x=6)
        for socket in (gm, player, other):
            self.assertEqual((socket.receive_json_from())["object"]["x"], 6)

        self.update(player, self.hero, locked=False)
        self.assert_error(player, self.hero.pk)

        self.update(gm, self.hero, locked=False)
        for socket in (gm, player, other):
            socket.receive_json_from()
        self.update(player, self.hero, x=7)
        for socket in (gm, player, other):
            self.assertEqual((socket.receive_json_from())["object"]["x"], 7)

    # Reconnect

    def test_reconnect_gets_the_current_state(self):
        gm, player, _other = self.join_all()
        self.leave(player)

        self.update(gm, self.map, hidden=True)
        self.update(gm, self.secret, hidden=False, x=99)
        self.update(gm, self.hero, locked=True, controlled_by=[])
        for _ in range(3):
            gm.receive_json_from()

        _player, state = self.join(self.player)
        self.assertEqual(self.names(state), ["Secret", "Hero"])
        objects = {obj["name"]: obj for obj in state["objects"]}
        self.assertEqual(objects["Secret"]["x"], 99)
        self.assertTrue(objects["Hero"]["locked"])
        self.assertEqual(objects["Hero"]["controlled_by"], [])

        _gm, gm_state = self.join(self.gm)
        self.assertEqual(self.names(gm_state), ["Map", "Secret", "Hero"])

    def test_closed_socket_receives_no_broadcasts(self):
        gm, player, other = self.join_all()
        self.leave(other)
        self.update(gm, self.hero, x=11)
        self.assertEqual((player.receive_json_from())["object"]["x"], 11)
        gm.receive_json_from()
        self.assert_silent(other)

    # Malformed messages

    def test_malformed_messages_get_an_error_and_keep_the_socket(self):
        gm, player, other = self.join_all()
        hero = str(self.hero.pk)
        for raw in (" ", "not json", "{"):
            with self.subTest(raw=raw):
                player.send_to(text_data=raw)
                self.assert_error(player, code="json.invalid")
        # JSON that is no object: the shape is wrong, not the JSON.
        for raw in ("[]", "null", '"text"', "7"):
            with self.subTest(raw=raw):
                player.send_to(text_data=raw)
                self.assert_error(player, code="payload.invalid")
        player.send_to(text_data="{}")
        self.assert_error(player, code="type.unknown")
        player.send_to(bytes_data=b"\x00\x01")
        self.assert_error(player, code="json.invalid")

        for message in (
            {"type": "object.dance"},
            {"type": "object.update"},
            {"type": "object.update", "id": None, "patch": {"x": 1}},
            {"type": "object.update", "id": 5, "patch": {"x": 1}},
            {"type": "object.update", "id": [hero], "patch": {"x": 1}},
            {"type": "object.update", "id": "no-uuid", "patch": {"x": 1}},
            {"type": "object.update", "id": hero},
            {"type": "object.update", "id": hero, "patch": None},
            {"type": "object.update", "id": hero, "patch": [1]},
            {"type": "object.update", "id": hero, "patch": {"x": "1"}},
            {"type": "object.update", "id": hero, "patch": {"x": True}},
            {"type": "object.update", "id": hero, "patch": {"x": None}},
            {"type": "object.update", "id": hero, "patch": {"width": 0}},
            {"type": "object.update", "id": hero, "patch": {"x": 1e7}},
            {"type": "object.update", "id": hero, "patch": {"x": 1, "y": "2"}},
            {"type": "object.update", "id": hero, "patch": {"x": 1, "colour": 1}},
            {"type": "object.preview", "id": hero, "patch": {"x": [1]}},
        ):
            with self.subTest(message=message):
                player.send_json_to(message)
                self.assert_error(player)
        self.assert_silent(gm, other)
        self.assertEqual((self.get(self.hero)).x, 0)
        self.assert_alive(player)

    def test_errors_echo_the_request_they_answer(self):
        player, _ = self.join(self.player)
        missing = str(uuid.uuid4())
        player.send_json_to(
            {"type": "object.update", "id": missing, "patch": {"x": 1}, "request": "q1"}
        )
        error = self.assert_error(player, missing, "object.unknown")
        self.assertEqual(error["request"], "q1")
        player.send_json_to({"type": "object.dance", "request": "q2"})
        error = self.assert_error(player, code="type.unknown")
        self.assertEqual(error["request"], "q2")
        # A tag that is no short text isn't echoed.
        for request in (7, "x" * 65):
            with self.subTest(request=request):
                player.send_json_to(
                    {"type": "object.update", "id": missing, "request": request}
                )
                self.assertNotIn("request", self.assert_error(player, missing))
        self.assert_alive(player)

    def test_the_senders_copy_answers_an_update_and_a_deletion(self):
        gm, player, _other = self.join_all()
        hero = str(self.hero.pk)
        self.send(
            gm,
            {
                "type": "object.update",
                "id": hero,
                "patch": {"name": "Ann"},
                "request": "q1",
            },
        )
        answer = gm.receive_json_from()
        self.assertEqual((answer["type"], answer["request"]), ("object.upserted", "q1"))
        self.assertNotIn("request", player.receive_json_from())
        # Without a request nobody's copy has one.
        self.update(gm, self.hero, name="Bea")
        self.assertNotIn("request", gm.receive_json_from())
        player.receive_json_from()
        self.send(gm, {"type": "object.delete", "id": hero, "request": "q2"})
        self.assertEqual(
            gm.receive_json_from(),
            {"type": "object.deleted", "id": hero, "request": "q2"},
        )
        self.assertEqual(
            player.receive_json_from(), {"type": "object.deleted", "id": hero}
        )

    def test_a_players_own_update_is_answered(self):
        _gm, player, other = self.join_all()
        self.send(
            player,
            {
                "type": "object.update",
                "id": str(self.hero.pk),
                "patch": {"x": 10},
                "request": "q1",
            },
        )
        self.assertEqual(player.receive_json_from()["request"], "q1")
        self.assertNotIn("request", other.receive_json_from())

    def test_a_note_created_hidden_never_reaches_a_player(self):
        # What a GM's plugin does with ctx.objects.create (SPEC §7.5).
        gm, player, other = self.join_all()
        self.send(
            gm,
            {
                "type": "object.create",
                "request": "q1",
                "kind": "note",
                "hidden": True,
                "data": {"text": "The keeper is dead", "ext": {"kanuba": {"n": 1}}},
            },
        )
        upserted, created = gm.receive_json_from(), gm.receive_json_from()
        self.assertTrue(upserted["object"]["hidden"])
        self.assertEqual(
            created,
            {
                "type": "object.created",
                "request": "q1",
                "id": upserted["object"]["id"],
            },
        )
        note = TableObject.objects.get(pk=created["id"])
        self.update(gm, note, name="Lighthouse")
        self.send(gm, {"type": "object.delete", "id": created["id"], "request": "q2"})
        self.assertEqual(
            [message["type"] for message in gm.receive_all()],
            ["object.upserted", "object.deleted"],
        )
        self.assertEqual((player.receive_all(), other.receive_all()), ([], []))
        # Nor does the state of a player who comes in while it is there.
        note.pk = None
        note.save()
        _socket, state = self.join(self.player)
        self.assertNotIn(str(note.pk), json.dumps(state))

    def test_non_finite_numbers_are_rejected(self):
        player, _ = self.join(self.player)
        for literal in ("NaN", "Infinity", "-Infinity", "1e400"):
            with self.subTest(literal=literal):
                self.send_raw_x(player, literal)
                self.assert_error(player, self.hero.pk)
        self.assert_alive(player)

    def test_malformed_gm_messages_get_an_error(self):
        gm, player, _other = self.join_all()
        for message in (
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"hidden": "yes"}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"layer": "sky"}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"z": 1.5}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"data": [1]}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"controlled_by": [str(self.player.pk)]}},
            {"type": "object.update", "id": str(self.hero.pk),
             "patch": {"data": {"text": "x" * 70_000}}},
            {"type": "object.create", "kind": None},
            {"type": "object.create", "kind": "note", "width": -1},
            {"type": "object.create", "kind": "note", "type2": 1},
            {"type": "object.delete", "id": "no-uuid"},
        ):  # fmt: skip
            with self.subTest(message=message):
                gm.send_json_to(message)
                self.assert_error(gm)
        self.assert_silent(player)
        self.assertEqual(TableObject.objects.count(), 3)
        self.assert_alive(gm)

    def test_refused_fields_answer_rights_or_invalid(self):
        gm, player, _other = self.join_all()
        hero = str(self.hero.pk)
        source = {"provider": "fake", "kind": "character", "id": "c1"}
        for socket, patch, code in (
            # A field the GM may change: the player lacks the right.
            (player, {"hidden": True}, "role.denied"),
            # A field only a new object takes: no update changes it.
            (gm, {"source": source}, "payload.invalid"),
            (player, {"source": source}, "payload.invalid"),
            (gm, {"colour": 1}, "payload.invalid"),
        ):
            with self.subTest(patch=patch, gm=socket is gm):
                socket.send_json_to(
                    {"type": "object.update", "id": hero, "patch": patch}
                )
                self.assert_error(socket, self.hero.pk, code)
        # A new object: the GM may link a source, a player may not.
        player.send_json_to(
            {
                "type": "object.create",
                "kind": "measure:measure",
                "x": 0,
                "y": 0,
                "source": source,
            }
        )
        self.assert_error(player, code="role.denied")

    # Regressions: unhashable or unconvertible values once escaped the
    # validation, so the consumer raised and closed the sender's socket.

    # Was: consumers.receive: `content.get("type") not in self.handlers`
    # raises TypeError (unhashable type) for a list or object "type".
    def test_unhashable_message_type_gets_an_error(self):
        player, _ = self.join(self.player)
        player.send_json_to({"type": ["object.update"]})
        self.assert_error(player)
        self.assert_alive(player)

    # Was: protocol._clean_value: `value not in LAYERS` (a set) raises
    # TypeError for a list or object layer.
    def test_unhashable_layer_gets_an_error(self):
        gm, _ = self.join(self.gm)
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.hero.pk),
                "patch": {"layer": ["map"]},
            }
        )
        self.assert_error(gm, self.hero.pk)
        self.assert_alive(gm)

    # Was: protocol._number: float() of a huge JSON integer raises
    # OverflowError instead of "x is out of range".
    def test_huge_integer_coordinate_gets_an_error(self):
        player, _ = self.join(self.player)
        self.send_raw_x(player, "1" + "0" * 400)
        self.assert_error(player, self.hero.pk)
        self.assert_alive(player)

    # Was: protocol._clean_value: character_id / campaign_foe_id went to
    # .filter(pk=value) unchecked. Now the token's source: anything but a
    # reference to a source of the table's game is refused.
    def test_malformed_or_unknown_sources_get_an_error(self):
        gm, _ = self.join(self.gm)
        for source in (
            "abc",
            [1],
            {"provider": "fake", "kind": "character"},
            {"provider": "fake", "kind": "character", "id": ""},
            {"provider": "fake", "kind": "character", "id": "999"},
            {"provider": "nobody", "kind": "character", "id": "1"},
        ):
            message = {"type": "object.create", "kind": "token", "source": source}
            with self.subTest(source=source):
                gm.send_json_to(message)
                self.assert_error(gm)
        self.assertFalse(TableObject.objects.filter(source__isnull=False).exists())
        # A source of the game makes a token.
        gm.send_json_to(
            {
                "type": "object.create",
                "kind": "token",
                "source": self.character.as_dict(),
            }
        )
        message = gm.receive_json_from()
        self.assertEqual(message["type"], "object.upserted", message)
        self.assertEqual(message["object"]["source"], self.character.as_dict())
