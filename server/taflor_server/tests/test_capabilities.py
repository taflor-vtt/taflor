"""The capability catalogue (SPEC §6.4): what each capability gates, and how
a table without it refuses messages and kinds."""

import json
from pathlib import Path

from django.test import SimpleTestCase, TestCase

from taflor_server import capabilities, preferences
from taflor_server.host import DEFAULT_CAPABILITIES
from taflor_server.models import TableObject
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import create_table_world

#: ``@taflor/protocol``'s catalogue, in the repository (not in the wheel).
CATALOGUE_JSON = (
    Path(__file__).resolve().parents[3] / "protocol" / "data" / "capabilities.json"
)


class CatalogueTests(SimpleTestCase):
    def test_the_catalogue_is_the_protocols(self):
        if not CATALOGUE_JSON.exists():
            self.skipTest("no protocol/ next to the server")
        entries = json.loads(CATALOGUE_JSON.read_text())["capabilities"]
        self.assertEqual(
            [
                (
                    entry["name"],
                    tuple(entry["gates"]),
                    tuple(entry.get("kinds", ())),
                    entry["since"],
                )
                for entry in entries
            ],
            [(c.name, c.gates, c.kinds, c.since) for c in capabilities.CATALOGUE],
        )

    def test_the_catalogue_gates_no_transport(self):
        # The keepalive is transport (T8): no capability lists it.
        for capability in capabilities.CATALOGUE:
            for message_type in capabilities.TRANSPORT:
                with self.subTest(capability=capability.name, type=message_type):
                    self.assertFalse(capability.gates_message(message_type))

    def test_messages_and_kinds(self):
        for message_type, needed in (
            ("combat.add", "combat"),
            ("combat", "combat"),
            ("die.roll", "dice"),
            ("fog.reset", "fog"),
            ("cursor", "cursors"),
            ("cursor.leave", "cursors"),
            ("presence.ping", None),
            ("presence.pong", None),
            ("presence", "presence"),
            ("roll", "dice"),
            ("view.pull", "view-pull"),
            ("doc.patch", "docs"),
            ("object.convert", "gminfo"),
            ("object.update", None),
            ("combatant", None),
            ("ping", None),
        ):
            with self.subTest(message_type=message_type):
                self.assertEqual(capabilities.for_message(message_type), needed)
        for kind, needed in (
            ("dice:die", "dice"),
            ("paths:path", "paths"),
            ("gminfo:gminfo", "gminfo"),
        ):
            with self.subTest(kind=kind):
                self.assertEqual(capabilities.for_kind(kind), needed)
        self.assertIsNone(capabilities.for_kind("token"))
        self.assertIsNone(capabilities.missing_for_kind("dice:die", {"dice"}))
        self.assertEqual(capabilities.missing_for_kind("dice:die", {"core"}), "dice")

    def test_extensions_register_namespaced_capabilities(self):
        capability = capabilities.Capability("pbta.moves", gates=("x.pbta.move",))
        self.addCleanup(capabilities._registry.pop, "pbta.moves", None)
        capabilities.register(capability)
        capabilities.register(capability)
        self.assertEqual(capabilities.for_message("x.pbta.move"), "pbta.moves")
        self.assertIn(capability, capabilities.known())
        for bad in (
            capabilities.Capability("moves"),
            capabilities.Capability("dice"),
            capabilities.Capability("pbta.moves", gates=("x.pbta.other",)),
        ):
            with self.subTest(name=bad.name, gates=bad.gates):
                with self.assertRaises(ValueError):
                    capabilities.register(bad)


class GatingTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.die = TableObject.objects.create(
            table=cls.table,
            kind="dice:die",
            data={"sides": 6, "value": 3, "skin": "dice-skins:light"},
        )

    def offer(self, *names):
        self.host.capabilities[self.table.pk] = {"core", "players", *names}
        self.addCleanup(self.host.capabilities.pop, self.table.pk, None)

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        return socket, socket.receive_json_from()

    def refusal(self, socket, message):
        socket.send_json_to(message)
        errors = [
            m
            for m in receive_until(socket, lambda ms: ms and ms[-1]["type"] == "error")
            if m["type"] == "error"
        ]
        return errors[-1]

    def test_a_master_table_is_one_without_players(self):
        # A host's master table (SPEC §6.4, §12.2): the capabilities leave out
        # players (and combat); the v2 table has no "master" of its own.
        self.host.capabilities[self.table.pk] = set(DEFAULT_CAPABILITIES) - {
            "players",
            "combat",
        }
        self.addCleanup(self.host.capabilities.pop, self.table.pk, None)
        gm, state = self.join(self.gm)
        self.assertNotIn("players", state["capabilities"])
        self.assertNotIn("master", state["table"])
        self.assertEqual(set(state["table"]), {"id", "name", "settings", "ext"})
        error = self.refusal(gm, {"type": "combat.add", "token_ids": []})
        self.assertEqual(error["code"], "capability.missing")

    def test_messages_of_missing_capabilities_are_refused(self):
        self.offer()
        gm, state = self.join(self.gm)
        self.assertEqual(state["capabilities"], ["core", "players"])
        self.assertIsNone(state["combat"])
        self.assertEqual(state["presence"], [])
        for message in (
            {"type": "die.roll", "id": str(self.die.pk)},
            {"type": "die.set", "id": str(self.die.pk), "value": 2},
            {"type": "fog.reset", "id": str(self.die.pk)},
            {"type": "cursor", "x": 1, "y": 2},
            {"type": "cursor.leave"},
            {"type": "view.pull", "x": 0, "y": 0, "width": 10, "height": 10},
            {"type": "combat.add", "token_ids": []},
            {"type": "object.convert", "ids": [str(self.die.pk)]},
        ):
            with self.subTest(message=message["type"]):
                error = self.refusal(gm, message)
                self.assertEqual(error["code"], capabilities.MISSING)
        self.die.refresh_from_db()
        self.assertEqual(self.die.data["value"], 3)

    def test_kinds_of_missing_capabilities_are_not_created_or_copied(self):
        self.offer("fog")
        gm, _state = self.join(self.gm)
        for kind, data in (
            ("dice:die", {"sides": 6}),
            ("paths:path", {"nodes": [{"x": 0, "y": 0}, {"x": 9, "y": 9}]}),
            ("gminfo:gminfo", {"text": "secret"}),
        ):
            with self.subTest(kind=kind):
                error = self.refusal(
                    gm,
                    {
                        "type": "object.create",
                        "kind": kind,
                        "x": 0,
                        "y": 0,
                        "data": data,
                    },
                )
                self.assertEqual(error.get("code"), capabilities.MISSING, error)
        error = self.refusal(
            gm,
            {
                "type": "object.duplicate",
                "ids": [str(self.die.pk)],
                "x": 0,
                "y": 0,
                "request": "copy",
            },
        )
        self.assertEqual(error.get("code"), capabilities.MISSING, error)
        self.assertEqual(TableObject.objects.filter(table=self.table).count(), 1)

    def test_the_default_capabilities_offer_them(self):
        gm, state = self.join(self.gm)
        self.assertIn("dice", state["capabilities"])
        gm.send_json_to(
            {
                "type": "object.create",
                "kind": "dice:die",
                "x": 0,
                "y": 0,
                "data": {"sides": 8},
            }
        )
        created = receive_until(
            gm, lambda ms: ms and ms[-1]["type"] == "object.upserted"
        )
        self.assertEqual(created[-1]["object"]["data"]["sides"], 8)

    def test_messages_of_missing_capabilities_are_not_sent(self):
        for offered, sent in ((("presence",), True), ((), False)):
            with self.subTest(offered=offered):
                self.offer(*offered)
                socket = self.sockets.open(self.table, self.gm)
                socket.keep_presence = True
                self.assertTrue(socket.connect()[0])
                received = [socket.receive_json_from()]
                # Another member joins, then pings.
                player, _state = self.join(self.player)
                player.send_json_to({"type": "ping", "x": 1, "y": 1})
                received += receive_until(
                    socket, lambda ms: ms and ms[-1]["type"] == "ping"
                )
                types = [message["type"] for message in received]
                self.assertEqual("presence" in types, sent, types)
                self.assertEqual(bool(received[0]["presence"]), sent)
                player.disconnect()
                socket.disconnect()

    def test_a_table_without_presence_keeps_its_keepalive_and_pushes(self):
        self.offer()
        gm, state = self.join(self.gm)
        self.assertEqual(state["presence"], [])
        # The keepalive is transport: answered, never refused.
        gm.send_json_to({"type": "presence.ping", "t": 7})
        self.assertEqual(gm.receive_json_from(), {"type": "presence.pong", "t": 7})
        # So the table stays open, and a member's new looks reach it.
        with self.sockets.broadcasts():
            preferences.save_preferences(
                self.player, {"token_frame": "token-frames:celestial"}
            )
        message = gm.receive_json_from()
        self.assertEqual(message["type"], "looks")
        self.assertEqual(
            message["looks"]["frames"][str(self.player.pk)], "token-frames:celestial"
        )
