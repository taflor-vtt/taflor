"""A plugin's ``dataPolicies`` (SPEC §5.3, §7.3): what a game's players get of ``data.ext``.

``PathTests`` walks every way an object's data reaches a player. Each object carries a text only
the game master may see, and the tests look for it in everything the players' sockets got, so a
way that leaks it fails whichever message it takes.
"""

import json

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from taflor_server import api, convert, locks, operations
from taflor_server.data_policies import ExtRules, manifest_policies, visible_ext
from taflor_server.host import ROLE_GM, ROLE_PLAYER, ROLE_VIEWER, DataKeyPolicy
from taflor_server.models import Game, PluginRecord, TableObject
from taflor_server.table_settings import clean_settings_patch
from taflor_server.testing.fixtures import make_object, make_user
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.test_locks import InstallMixin, code_plugin
from taflor_server.tests.utils import create_table_world

SECRET = "only-for-the-game-master"
SHOWN = "for-everyone"
PART = {"secret": {"deep": [SECRET]}, "open": SHOWN}
KINDS = ("image", "map", "token", "note", "gminfo:gminfo", "markers:marker", "dice:die")
POLICIES = [{"kind": kind, "key": "secret", "visible_to": "gm"} for kind in KINDS]


class SecretsWorld(InstallMixin, TableSocketTestMixin, TestCase):
    """A game with the plugin ``secrets``: 1.0.0 declares no policy, 1.1.0 keeps ``secret``
    for the game master."""

    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.viewer = make_user("viewer")
        self.host.seat(self.table, self.viewer, ROLE_VIEWER)
        self.install(code_plugin("secrets", "1.0.0"))
        self.install(code_plugin("secrets", "1.1.0", dataPolicies=POLICIES))
        locks.enable(self.game, "secrets", "1.1.0")

    def make(self, kind="token", **fields):
        data = {**fields.pop("data", {}), "ext": {"secrets": PART}}
        return make_object(self.table, **{"kind": kind, "data": data, **fields})

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        self.assertTrue(socket.connect()[0])
        return socket

    def seats(self):
        return [
            self.join(user)
            for user in (self.gm, self.player, self.other_player, self.viewer)
        ]

    def text(self, socket):
        return json.dumps(socket.receive_all())

    def check(self, seats, count=None):
        """The players and the viewer got the objects without the secret, the GM with it."""
        gm, *others = seats
        self.assertIn(SECRET, self.text(gm))
        for socket in others:
            text = self.text(socket)
            self.assertIn(SHOWN, text)
            self.assertNotIn(SECRET, text)
            self.assertNotIn('"secret"', text)
            if count is not None:
                self.assertEqual(text.count(SHOWN), count)


class PathTests(SecretsWorld):
    def test_the_state(self):
        for kind in KINDS:
            if kind != "gminfo:gminfo":
                self.make(kind, layer="map" if kind == "map" else "objects")
        self.check(self.seats(), count=len(KINDS) - 1)

    def test_a_change_by_anyone_and_its_echo(self):
        obj = self.make(controlled_by=[self.player])
        seats = self.seats()
        for socket in seats:
            socket.receive_all()
        for sender in seats[:2]:
            sender.send_json_to(
                {
                    "type": "object.update",
                    "id": str(obj.pk),
                    "patch": {"x": obj.x + 5},
                    "request": "r1",
                }
            )
            self.check(seats, count=1)

    def test_a_socket_from_before_an_update_sends_by_the_new_version(self):
        locks.pin(self.game, "secrets", "1.0.0")
        obj = self.make(controlled_by=[self.player])
        seats = self.seats()
        for socket in seats:
            # The old version declares nothing: everyone got it.
            self.assertIn(SECRET, self.text(socket))
        locks.pin(Game.objects.get(pk=self.game.pk), "secrets", "1.1.0")
        for sender in seats[:2]:
            sender.send_json_to(
                {"type": "object.update", "id": str(obj.pk), "patch": {"x": 9}}
            )
            self.check(seats, count=1)

    def test_showing_an_object(self):
        obj = self.make(hidden=True)
        seats = self.seats()
        for socket in seats[1:]:
            self.assertNotIn(SHOWN, self.text(socket))
        seats[0].send_json_to(
            {"type": "object.update", "id": str(obj.pk), "patch": {"hidden": False}}
        )
        self.check(seats, count=1)

    def test_creating_and_duplicating(self):
        seats = self.seats()
        seats[0].send_json_to(
            {
                "type": "object.create",
                "kind": "note",
                "x": 0,
                "y": 0,
                "data": {"text": "a", "ext": {"secrets": PART}},
            }
        )
        self.check(seats, count=1)
        obj = TableObject.objects.get(kind="note")
        seats[0].send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(obj.pk)],
                "x": 50,
                "y": 50,
                "request": "copy",
            }
        )
        self.check(seats, count=1)

    def test_a_players_copy_keeps_the_key_and_hides_it(self):
        self.allow_everything()
        obj = self.make("note", data={"text": "a"})
        seats = self.seats()
        for socket in seats:
            socket.receive_all()
        seats[1].send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(obj.pk)],
                "x": 50,
                "y": 50,
                "request": "copy",
            }
        )
        self.check(seats, count=1)
        for note in TableObject.objects.filter(kind="note"):
            self.assertEqual(note.data["ext"], {"secrets": PART})

    def allow_everything(self):
        settings = clean_settings_patch(
            self.table, {"player_permissions": {"edit_all": True}}
        )
        self.table.settings = {**self.table.settings, **settings}
        self.table.save()

    def test_a_map_that_carries_its_tokens(self):
        battlemap = self.battlemap()
        self.make(x=100, y=100, width=50, height=50)
        seats = self.seats()
        for socket in seats:
            socket.receive_all()
        seats[0].send_json_to(
            {"type": "object.update", "id": str(battlemap.pk), "patch": {"x": 100}}
        )
        # The map and the token on it.
        self.check(seats, count=2)

    def battlemap(self, **data):
        return self.make(
            "map",
            layer="map",
            width=500,
            height=500,
            data={"grid": {"enabled": True, "size": 50}, **data},
        )

    def test_coming_out_of_the_fog_and_back_from_a_preview(self):
        battlemap = self.battlemap(fog={"enabled": True})
        token = self.make(x=1000, y=1000, width=50, height=50)
        seats = self.seats()
        for socket in seats:
            socket.receive_all()
        for x in (100, 1000):
            seats[0].consumer.preview_times.clear()
            seats[0].send_json_to(
                {
                    "type": "object.preview",
                    "id": str(token.pk),
                    "patch": {"x": x, "y": x},
                }
            )
        for socket in seats[1:]:
            messages = socket.receive_all()
            self.assertIn("object.upserted", [m["type"] for m in messages])
            self.assertIn(SHOWN, json.dumps(messages))
            self.assertNotIn(SECRET, json.dumps(messages))
        seats[0].receive_all()
        operations.update_object(self.table, token.pk, {"x": 100, "y": 100})
        with self.sockets.broadcasts():
            operations.update_object(
                self.table, battlemap.pk, {"data": {"fog": {"enabled": False}}}
            )
        self.check(seats, count=2)

    def test_a_conversion(self):
        gminfo = self.make("gminfo:gminfo", hidden=True, data={"text": "a"})
        seats = self.seats()
        for socket in seats:
            socket.receive_all()
        with self.sockets.broadcasts():
            convert.convert_objects(self.table, [gminfo.pk], "note")
        with self.sockets.broadcasts():
            operations.update_object(self.table, gminfo.pk, {"hidden": False})
        self.check(seats, count=1)

    def test_what_a_host_sends_and_shows(self):
        token = self.make(source=self.character)
        seats = self.seats()
        for socket in seats:
            socket.receive_all()
        for change in (
            lambda: api.sync_source(self.character, {"health": 2}),
            lambda: api.object_changed(token),
            lambda: api.update_object(self.table, token.pk, {"x": 77}),
        ):
            with self.sockets.broadcasts():
                change()
            self.check(seats, count=1)
        for role, secret in ((ROLE_GM, True), (ROLE_PLAYER, False)):
            shown = json.dumps(api.snapshot(self.table, as_role=role))
            self.assertIn(SHOWN, shown)
            self.assertEqual(SECRET in shown, secret)
        for for_gm in (True, False):
            shown = json.dumps(api.shape_objects(self.table, [token], for_gm))
            self.assertEqual(SECRET in shown, for_gm)

    def test_the_bare_shape_keeps_everything_back(self):
        # ``as_dict`` without rules: nobody said what players may see.
        shape = self.make().as_dict()
        self.assertEqual(shape["data"], {})


class LockTests(SecretsWorld):
    """What players get follows the game's lock (§7.4)."""

    def ext(self, obj):
        (shape,) = api.shape_objects(self.table, [obj], False)
        (gm,) = api.shape_objects(self.table, [obj], True)
        self.assertEqual(gm["data"]["ext"], obj.data["ext"])
        return shape["data"].get("ext")

    def game_now(self):
        return Game.objects.get(pk=self.game.pk)

    def test_the_version_in_use_decides(self):
        obj = self.make()
        self.assertEqual(self.ext(obj), {"secrets": {"open": SHOWN}})
        locks.pin(self.game_now(), "secrets", "1.0.0")
        self.assertEqual(self.ext(obj), {"secrets": PART})
        locks.pin(self.game_now(), "secrets", "1.1.0")
        self.assertEqual(self.ext(obj), {"secrets": {"open": SHOWN}})

    def test_a_plugin_the_game_does_not_load_is_the_gms_alone(self):
        obj = self.make()
        locks.disable(self.game_now(), "secrets")
        self.assertIsNone(self.ext(obj))
        locks.enable(self.game_now(), "secrets", "1.1.0")
        self.assertEqual(self.ext(obj), {"secrets": {"open": SHOWN}})
        with self.settings(
            TABLE_PLUGINS={"plugins": {"allow_tiers": ["content", "skin"]}}
        ):
            self.assertIsNone(self.ext(obj))
        PluginRecord.objects.all().delete()
        self.assertIsNone(self.ext(obj))

    def test_another_game_goes_by_its_own_lock(self):
        self.make()
        other = api.create_game("elsewhere", "Elsewhere")
        clone = api.clone_table(self.table, other)
        shown = json.dumps(api.snapshot(clone, as_role=ROLE_PLAYER))
        self.assertNotIn(SHOWN, shown)
        self.assertNotIn(SECRET, shown)
        locks.enable(other, "secrets", "1.1.0")
        shown = json.dumps(api.snapshot(clone, as_role=ROLE_PLAYER))
        self.assertIn(SHOWN, shown)
        self.assertNotIn(SECRET, shown)

    def test_a_hosts_own_part_and_a_bundled_plugins_stay_visible(self):
        host = getattr(self.host, "id", "host")
        obj = make_object(self.table, data={"ext": {host: {"a": 1}, "dice": {"b": 2}}})
        self.assertEqual(self.ext(obj), obj.data["ext"])

    def test_the_lock_is_read_once_and_only_for_objects_with_ext(self):
        plain = [make_object(self.table) for _ in range(3)]

        def games(objects):
            with CaptureQueriesContext(connection) as queries:
                api.shape_objects(self.table, objects, False)
            return sum('FROM "table_game"' in query["sql"] for query in queries)

        self.assertEqual(games(plain), 0)
        self.assertEqual(games([self.make()]), 1)
        self.assertEqual(games([*plain, *(self.make() for _ in range(4))]), 1)


class VisibleExtTests(SimpleTestCase):
    def visible(self, policies, part, kind="token", source=None):
        manifest = {"dataPolicies": policies}
        rules = ExtRules(frozenset({"p"}), {"p": manifest_policies(manifest)})
        return visible_ext(kind, source, {"p": part, "unknown": {"a": 1}}, rules)

    def test_a_kind_without_an_entry_has_the_defaults(self):
        policy = {"kind": "token", "key": "a", "visible_to": "gm"}
        self.assertEqual(self.visible([policy], {"a": 1}, kind="note"), {"p": {"a": 1}})

    def test_a_part_with_nothing_left_looks_like_none(self):
        policy = {"kind": "token", "key": "a", "visible_to": "gm"}
        self.assertEqual(self.visible([policy], {"a": 1}), {})
        self.assertEqual(self.visible([policy], {}), {"p": {}})

    def test_a_switch_hides_its_key_and_is_the_gms(self):
        policy = {"kind": "token", "key": "a", "hidden_by": "off"}
        for value, shown in (
            (True, {}),
            ("yes", {}),
            (0, {}),
            (False, {"p": {"a": 1}}),
            (None, {"p": {"a": 1}}),
        ):
            with self.subTest(value=value):
                self.assertEqual(self.visible([policy], {"a": 1, "off": value}), shown)
        own = {"kind": "token", "key": "off"}
        self.assertEqual(
            self.visible([policy, own], {"a": 1, "off": True}), {"p": {"off": True}}
        )

    def test_when_looks_at_the_source(self):
        policy = {
            "kind": "token",
            "key": "a",
            "visible_to": "gm",
            "when": {"source.kind": "foe"},
        }
        foe = {"provider": "x", "kind": "foe", "id": "1"}
        self.assertEqual(self.visible([policy], {"a": 1}, source=foe), {})
        self.assertEqual(self.visible([policy], {"a": 1}), {"p": {"a": 1}})

    def test_a_when_nobody_can_read_hides_the_key(self):
        open_ = {"kind": "token", "key": "a", "when": {"data.level": 1}}
        server = {"kind": "token", "key": "a", "writable_by": "server"}
        self.assertEqual(self.visible([open_], {"a": 1, "b": 2}), {"p": {"b": 2}})
        self.assertEqual(
            manifest_policies({"dataPolicies": [open_, server]}),
            (DataKeyPolicy("token", "a", "server", "gm"),),
        )

    def test_a_part_that_is_no_object(self):
        policy = {"kind": "token", "key": "a", "visible_to": "gm"}
        self.assertEqual(self.visible([policy], [1]), {})
        self.assertEqual(self.visible([policy], [1], kind="note"), {"p": [1]})
