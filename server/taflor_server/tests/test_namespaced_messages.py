"""Namespaced messages ``x.<id>.<name>`` (SPEC §6.6): the checks, the relay to all, the GM or
the others, an extension's command with its reply, and ``registry.messages``."""

import dataclasses
import json
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import AnonymousUser
from django.test import SimpleTestCase, TestCase

from taflor_server import locks, plugin_messages, registry
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.testing.extension.apps import BUMP, CHEER, COUNTER
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import add_extension, create_table_world, make_public

#: A plugin's manifest ``messages`` with their schema files, as ``from_manifest`` reads them.
MANIFEST = {
    "messages": [
        {
            "name": "nudge",
            "mode": "relay",
            "roles": ["gm", "player"],
            "schema": "nudge.json",
        },
        {
            "name": "whisper",
            "mode": "relay",
            "to": "gm",
            "roles": ["player"],
            "schema": "s.json",
        },
        {
            "name": "wave",
            "mode": "relay",
            "to": "others",
            "roles": ["gm", "player"],
            "schema": "s.json",
            "rate": "2/m",
        },
        {"name": "ask", "mode": "query", "roles": ["gm", "player"], "schema": "s.json"},
    ]
}
FILES = {
    "nudge.json": json.dumps(
        {"type": "object", "required": ["n"], "properties": {"n": {"type": "integer"}}}
    ).encode(),
    "s.json": b'{"type": "string", "maxLength": 100}',
}
#: The plugin: a bundled one, so the game can switch it off.
PLUGIN = "sea-pack"


def declared(plugin=PLUGIN, manifest=MANIFEST, files=FILES):
    return plugin_messages.from_manifest(plugin, manifest, files.get)


class Sockets(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        super().setUp()
        specs = declared()
        self.enterContext(
            mock.patch.object(
                plugin_messages,
                "declared",
                lambda lock: specs if PLUGIN in (lock.ids() if lock else ()) else {},
            )
        )

    def joined(self, *users):
        sockets = [self.join(user) for user in users]
        for socket in sockets:
            socket.receive_all()
        return sockets

    def got(self, socket, message_type):
        return [m for m in socket.receive_all() if m["type"] == message_type]

    def refused(self, socket, message, code):
        socket.send_json_to({**message, "request": "r1"})
        errors = self.got(socket, "error")
        self.assertEqual([(e["code"], e["request"]) for e in errors], [(code, "r1")])


class RelayTests(Sockets):
    def test_all_gets_it_with_the_sender(self):
        make_public(self)
        gm, player, viewer = self.joined(self.gm, self.player, self.stranger)
        gm.send_json_to(
            {"type": "x.sea-pack.nudge", "payload": {"n": 3}, "request": "m1"}
        )
        relayed = {"type": "x.sea-pack.nudge", "payload": {"n": 3}, "by": self.gm.pk}
        self.assertEqual(
            [m for m in gm.receive_all() if m["type"] != "presence"],
            [{"type": "message.done", "request": "m1"}, relayed],
        )
        self.assertEqual(self.got(player, "x.sea-pack.nudge"), [relayed])
        self.assertEqual(self.got(viewer, "x.sea-pack.nudge"), [relayed])

    def test_gm_only(self):
        gm, player, other = self.joined(self.gm, self.player, self.other_player)
        player.send_json_to({"type": "x.sea-pack.whisper", "payload": "psst"})
        self.assertEqual(len(self.got(gm, "x.sea-pack.whisper")), 1)
        self.assertEqual(self.got(player, "x.sea-pack.whisper"), [])
        self.assertEqual(self.got(other, "x.sea-pack.whisper"), [])

    def test_others_and_the_rate(self):
        gm, player = self.joined(self.gm, self.player)
        for _ in range(2):
            player.send_json_to({"type": "x.sea-pack.wave", "payload": "hi"})
        self.assertEqual(self.got(player, "x.sea-pack.wave"), [])
        self.assertEqual(len(self.got(gm, "x.sea-pack.wave")), 2)
        self.refused(
            player, {"type": "x.sea-pack.wave", "payload": "hi"}, "rate.limited"
        )
        self.assertEqual(self.got(gm, "x.sea-pack.wave"), [])


class RefusalTests(Sockets):
    def test_the_checks_of_section_6_6(self):
        make_public(self)
        player, viewer = self.joined(self.player, self.stranger)
        for socket, message, code in (
            (player, {"type": "x.sea-pack.shout"}, "message.unregistered"),
            (player, {"type": "x.nobody.nudge"}, "message.unregistered"),
            (
                player,
                {"type": "x.sea-pack.ask", "payload": "?"},
                "message.unregistered",
            ),
            (
                player,
                {"type": "x.sea-pack.nudge", "payload": {"n": "3"}},
                "payload.invalid",
            ),
            (
                player,
                {"type": "x.sea-pack.nudge", "payload": {"n": 3}, "to": 1},
                "payload.invalid",
            ),
            (player, {"type": "x.sea-pack.nudge"}, "payload.invalid"),
            (
                player,
                {"type": "x.sea-pack.nudge", "payload": {"n": 3, "pad": "x" * 70_000}},
                "payload.too_large",
            ),
            (viewer, {"type": "x.sea-pack.nudge", "payload": {"n": 3}}, "role.viewer"),
        ):
            with self.subTest(message=message["type"], code=code):
                self.refused(socket, message, code)

    def test_a_role_the_message_doesnt_name(self):
        (gm,) = self.joined(self.gm)
        self.refused(
            gm, {"type": "x.sea-pack.whisper", "payload": "psst"}, "role.denied"
        )

    def test_a_plugin_the_game_has_off(self):
        locks.disable(self.game, PLUGIN)
        (player,) = self.joined(self.player)
        self.refused(
            player, {"type": "x.sea-pack.nudge", "payload": {"n": 3}}, "plugin.disabled"
        )

    def test_an_extension_the_game_hasnt(self):
        add_extension(self, "pbta", plugin="pbta")
        registry.messages.register(
            "x.pbta.move",
            lambda message: None,
            roles=["player"],
            schema={},
            extension="pbta",
        )
        (player,) = self.joined(self.player)
        self.refused(player, {"type": "x.pbta.move"}, "plugin.disabled")

    def test_an_extension_named_apart_from_its_plugin(self):
        # The extension pbta-rules belongs to the plugin sea-pack: on with it, off without it.
        add_extension(self, "pbta-rules", plugin=PLUGIN)
        registry.messages.register(
            "x.pbta-rules.move",
            lambda message: None,
            roles=["player"],
            schema={},
            extension="pbta-rules",
        )
        (player,) = self.joined(self.player)
        self.refused(player, {"type": "x.pbta-rules.nothing"}, "message.unregistered")
        player.send_json_to({"type": "x.pbta-rules.move", "request": "m1"})
        self.assertEqual(
            self.got(player, "message.done"),
            [{"type": "message.done", "request": "m1"}],
        )
        locks.disable(self.game, PLUGIN)
        (player,) = self.joined(self.player)
        self.refused(player, {"type": "x.pbta-rules.move"}, "plugin.disabled")

    def test_an_instance_wide_extension_is_on_everywhere(self):
        (player,) = self.joined(self.player)
        self.refused(
            player, {"type": "x.test-extension.nothing"}, "message.unregistered"
        )


class CommandTests(Sockets):
    def setUp(self):
        super().setUp()
        self.counter = TableObject.objects.create(
            table=self.table,
            kind=COUNTER,
            x=0,
            y=0,
            width=64,
            height=64,
            data={"count": 97, "step": 1},
        )

    def test_the_handler_is_the_authority_and_replies(self):
        player, other = self.joined(self.player, self.other_player)
        player.send_json_to(
            {
                "type": BUMP,
                "payload": {"id": str(self.counter.pk), "by": 1},
                "request": "b1",
            }
        )
        self.assertEqual(
            self.got(player, "message.done"),
            [{"type": "message.done", "request": "b1", "reply": {"count": 98}}],
        )
        self.counter.refresh_from_db()
        self.assertEqual(self.counter.data["count"], 98)
        # Its change reaches the table as any other.
        self.assertEqual(
            [m["object"]["data"]["count"] for m in self.got(other, "object.upserted")],
            [98],
        )

    def test_its_refusal_carries_its_code_and_changes_nothing(self):
        (player,) = self.joined(self.player)
        message = {"type": BUMP, "payload": {"id": str(self.counter.pk), "by": 5}}
        player.send_json_to(message)
        player.receive_all()
        self.refused(player, message, "x.test-extension.full")
        self.counter.refresh_from_db()
        self.assertEqual(self.counter.data["count"], 99)

    def test_a_failing_handler_rolls_back_what_it_changed(self):
        player, other = self.joined(self.player, self.other_player)
        spec = registry.messages.spec(BUMP, None)

        def bump_then_fail(message):
            spec.handler(message)
            raise ProtocolError("changed my mind", code="x.test-extension.full")

        failing = dataclasses.replace(spec, handler=bump_then_fail)
        with mock.patch.dict(
            registry.messages._entries, {BUMP: ("test-extension", failing)}
        ):
            self.refused(
                player,
                {"type": BUMP, "payload": {"id": str(self.counter.pk)}},
                "x.test-extension.full",
            )
        self.counter.refresh_from_db()
        self.assertEqual(self.counter.data["count"], 97)
        # Nothing of the change went out.
        self.assertEqual(self.got(other, "object.upserted"), [])

    def test_a_counter_hidden_from_the_sender_is_unknown_to_them(self):
        TableObject.objects.filter(pk=self.counter.pk).update(hidden=True)
        gm, player = self.joined(self.gm, self.player)
        message = {"type": BUMP, "payload": {"id": str(self.counter.pk)}}
        self.refused(player, message, "object.unknown")
        gm.send_json_to({**message, "request": "g1"})
        self.assertEqual(self.got(gm, "message.done")[0]["reply"], {"count": 98})

    def test_a_relay_of_an_extension(self):
        make_public(self)
        player, viewer = self.joined(self.player, self.stranger)
        viewer.send_json_to({"type": CHEER, "payload": "Hooray"})
        self.assertEqual(
            self.got(player, CHEER),
            [{"type": CHEER, "payload": "Hooray", "by": self.stranger.pk}],
        )
        self.assertEqual(self.got(viewer, CHEER), [])


def nested(depth):
    schema = {"type": "object"}
    for _ in range(depth):
        schema = {"type": "object", "properties": {"a": schema}}
    return schema


#: A schema past the bounds of a plugin kind's ``dataSchema``.
DEEP = nested(20)


class ManifestTests(SimpleTestCase):
    def test_messages_it_cant_use_are_left_out(self):
        manifest = {
            "messages": [
                {"name": "ok", "mode": "relay", "roles": ["gm"], "schema": "s.json"},
                {
                    "name": "lost",
                    "mode": "relay",
                    "roles": ["gm"],
                    "schema": "none.json",
                },
                {
                    "name": "broken",
                    "mode": "relay",
                    "roles": ["gm"],
                    "schema": "bad.json",
                },
                {
                    "name": "deep",
                    "mode": "relay",
                    "roles": ["gm"],
                    "schema": "deep.json",
                },
                {
                    "name": "fast",
                    "mode": "relay",
                    "roles": ["gm"],
                    "schema": "s.json",
                    "rate": "100000/s",
                },
            ]
        }
        files = {**FILES, "bad.json": b"{", "deep.json": json.dumps(DEEP).encode()}
        with self.assertLogs("taflor_server.plugin_messages", "WARNING") as logs:
            found = declared("p", manifest, files)
        self.assertEqual(sorted(found), ["x.p.fast", "x.p.ok"])
        self.assertEqual(len(logs.output), 3)
        self.assertEqual(found["x.p.ok"].to, "all")
        self.assertEqual(found["x.p.ok"].rate, plugin_messages.DEFAULT_RATE)
        self.assertEqual(found["x.p.fast"].rate, (plugin_messages.RATE_CEILING, 1.0))

    def test_a_lock_has_the_messages_of_its_members(self):
        bundled = SimpleNamespace(id=PLUGIN, bundled=True)
        with mock.patch.object(plugin_messages, "bundled_messages", lambda: declared()):
            self.assertEqual(len(locks.Lock(members=[bundled]).messages()), 4)
            self.assertEqual(locks.Lock(members=[]).messages(), {})


class RegistryTests(SimpleTestCase):
    def test_the_test_extension_registers_its_own(self):
        self.assertEqual(registry.messages.spec(BUMP, None).mode, "command")
        cheer = registry.messages.spec(CHEER, None)
        self.assertEqual((cheer.mode, cheer.to), ("relay", "others"))

    def test_what_is_refused(self):
        handler = lambda message: None  # noqa: E731
        for message_type, options, reason in (
            ("x.other.move", {}, "no message of its own"),
            ("pbta.move", {}, "no message of its own"),
            ("x.pbta.move", {"mode": "query"}, "query messages come with 1.x"),
            ("x.pbta.move", {"handler": None}, "a command needs a handler"),
            ("x.pbta.move", {"mode": "relay"}, "a relay message has no handler"),
            (
                "x.pbta.move",
                {"mode": "relay", "handler": None, "to": "gms"},
                "to is all, gm or others",
            ),
            ("x.pbta.move", {"roles": ["dm"]}, "the roles are gm, player or viewer"),
            ("x.pbta.move", {"rate": "5/h"}, "the rate is"),
            ("x.pbta.move", {"schema": "../apps.py"}, "is no file of the extension"),
            ("x.pbta.move", {"schema": DEEP}, "its schema"),
        ):
            with self.subTest(reason=reason):
                ext = add_extension(self, "pbta")
                arguments = {
                    "handler": handler,
                    "roles": ["player"],
                    "schema": {},
                    **options,
                }
                with self.assertLogs("taflor_server.registry", "ERROR"):
                    registry.messages.register(
                        message_type,
                        arguments.pop("handler"),
                        extension="pbta",
                        **arguments,
                    )
                self.assertIn(reason, ext.reasons[0])
                self.doCleanups()

    def test_an_anonymous_sender_is_by_null(self):
        spec = declared()["x.sea-pack.nudge"]
        with mock.patch("taflor_server.protocol.group_send") as send:
            plugin_messages.relay(
                SimpleNamespace(gm_group="g", players_group="p"),
                spec,
                1,
                AnonymousUser(),
            )
        self.assertEqual(send.call_args.args[1]["by"], None)
