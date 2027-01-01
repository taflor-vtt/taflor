"""A plugin's ``dataPolicies`` (SPEC §5.3, §7.3): what a game's players get of ``data.ext``.

``PathTests`` walks every way an object's data reaches a player. Each object carries a text only
the game master may see, and the tests look for it in everything the players' sockets got, so a
way that leaks it fails whichever message it takes.
"""

import json
from pathlib import Path
from unittest import mock

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext

from taflor_server import api, convert, data_policies, locks, operations, protocol
from taflor_server.data_policies import ExtRules, manifest_policies, visible_ext
from taflor_server.host import (
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    DataKeyPolicy,
    get_host,
)
from taflor_server.installs import services
from taflor_server.installs.services import OPERATOR
from taflor_server.installs.tests.archives import plugin
from taflor_server.models import Game, PluginRecord, TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.table_settings import clean_settings_patch
from taflor_server.testing.fixtures import make_object, make_user
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.test_locks import InstallMixin, code_plugin
from taflor_server.tests.utils import (
    add_extension,
    create_table_world,
    image_bytes,
)
from taflor_server.transfer import cleaning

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


class WriteTests(SecretsWorld):
    """What a write changes of a part (``protocol.write_ext``)."""

    policies = [
        {"kind": "note", "key": "secret", "visible_to": "gm"},
        {"kind": "note", "key": "gms", "writable_by": "gm"},
        {"kind": "note", "key": "servers", "writable_by": "server"},
        {"kind": "note", "key": "free", "writable_by": "player-permission:edit_all"},
        {"kind": "note", "key": "odd", "writable_by": "player-permission:nothing"},
        {"kind": "note", "key": "veiled", "hidden_by": "veil"},
    ]
    ALL = {
        "secret": 1,
        "gms": 1,
        "servers": 1,
        "free": 1,
        "odd": 1,
        "veiled": 1,
        "veil": True,
        "open": 1,
    }

    def setUp(self):
        super().setUp()
        requires = [{"id": "pbta", "version": "*", "type": "server-extension"}]
        add_extension(self, "pbta")
        self.install(
            code_plugin("rules", "1.0.0", dataPolicies=self.policies, requires=requires)
        )
        locks.enable(Game.objects.get(pk=self.game.pk), "rules", "1.0.0")
        self.note = make_object(
            self.table,
            kind="note",
            data={"text": "a", "ext": {"rules": self.ALL, "dice": {"n": 1}}},
        )

    def write(self, part, **options):
        operations.update_object(
            self.table, self.note.pk, {"data": {"ext": {"rules": part}}}, **options
        )
        self.note.refresh_from_db()
        # The other plugin's part is never touched.
        self.assertEqual(self.note.data["ext"]["dice"], {"n": 1})
        return self.note.data["ext"].get("rules")

    def let_players_edit(self):
        self.table.settings = {"player_permissions": {"edit_all": True}}
        self.table.save()

    def test_a_player_changes_only_what_they_may_write_and_see(self):
        new = dict.fromkeys(self.ALL, 2)
        self.assertEqual(self.write(new, as_gm=False), {**self.ALL, "open": 2})
        self.let_players_edit()
        self.assertEqual(
            self.write(new, as_gm=False), {**self.ALL, "open": 2, "free": 2}
        )

    def test_what_a_player_leaves_out_goes_if_they_may_write_it(self):
        kept = {key: value for key, value in self.ALL.items() if key != "open"}
        for part in ({}, None):
            with self.subTest(part=part):
                self.write(self.ALL, as_server=True)
                self.assertEqual(self.write(part, as_gm=False), kept)
        self.assertEqual(self.write({"more": 1}, as_gm=False), {**kept, "more": 1})

    def test_the_gm_writes_all_but_the_servers_keys(self):
        new = {**dict.fromkeys(self.ALL, 2), "veil": False}
        self.assertEqual(self.write(new), {**new, "servers": 1})
        self.assertEqual(self.write({"open": 3}), {"servers": 1, "open": 3})
        self.assertEqual(self.write(None), {"servers": 1})

    def test_the_server_writes_everything(self):
        self.assertEqual(self.write({"servers": 5}, as_server=True), {"servers": 5})
        self.assertIsNone(self.write(None, as_server=True))

    def test_none_removes_a_part_with_nothing_kept(self):
        self.write({"open": 1, "free": 1}, as_server=True)
        self.assertEqual(self.write(None, as_gm=False), {"free": 1})
        self.write({"open": 1}, as_server=True)
        self.assertIsNone(self.write(None, as_gm=False))

    def test_a_switch_is_true_or_false(self):
        for value in ("yes", 1, None):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                self.write({"veil": value})
        # A player's is dropped: the switch is the GM's.
        self.write({"veil": "yes"}, as_gm=False)
        self.assertIs(self.note.data["ext"]["rules"]["veil"], True)

    def test_a_stored_switch_that_is_no_boolean_may_be_sent_back(self):
        odd = {"veil": "yes", "veiled": 1}
        self.write(odd, as_server=True)
        self.assertEqual(self.write({**odd, "open": 2}), {**odd, "open": 2})
        for value in ("no", 1):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                self.write({"veil": value})
        self.assertEqual(self.write({"veil": False}), {"veil": False})

    def test_true_is_not_one(self):
        self.write({"open": 1}, as_server=True)
        self.assertIs(self.write({"open": True})["open"], True)

    def test_a_create_drops_what_its_writer_may_not_write(self):
        def created(part, as_gm):
            patch = {"data": {"ext": {"rules": part, "unknown": {"a": 1}}}}
            protocol.apply_data_policies(self.table, "note", None, patch, as_gm)
            return patch["data"].get("ext")

        part = {**self.ALL, "veil": True}
        self.assertEqual(
            created(part, False), {"rules": {"veiled": 1, "open": 1}}, "a player's"
        )
        self.assertIsNone(created({"secret": 1}, False))
        gms = {key: value for key, value in part.items() if key != "servers"}
        self.assertEqual(created(part, True), {"rules": gms, "unknown": {"a": 1}})

    def test_a_player_writes_no_part_of_a_plugin_that_is_not_loaded(self):
        locks.disable(Game.objects.get(pk=self.game.pk), "rules")
        self.assertEqual(self.write({"open": 2}, as_gm=False), self.ALL)
        self.assertEqual(self.write(None, as_gm=False), self.ALL)
        self.assertEqual(self.write({"open": 2}), {"open": 2})

    def test_a_players_write_at_the_table(self):
        """The checks of the kind and the permissions see no change of a key the player
        never got."""
        self.let_players_edit()
        socket = self.join(self.player)
        socket.receive_all()
        patch = {"data": {"ext": {"rules": {"open": 2, "free": 1}}}}
        socket.send_json_to(
            {"type": "object.update", "id": str(self.note.pk), "patch": patch}
        )
        (message,) = socket.receive_all()
        self.assertEqual(
            message["object"]["data"]["ext"]["rules"],
            {"gms": 1, "servers": 1, "free": 1, "odd": 1, "open": 2},
        )
        self.note.refresh_from_db()
        self.assertEqual(self.note.data["ext"]["rules"], {**self.ALL, "open": 2})

    def test_a_dropped_write_is_no_error(self):
        # A player's own note: its text is theirs to change, ``ext`` is not.
        self.table.settings = {"player_permissions": {"note": {"text": True}}}
        self.table.save()
        self.note.controlled_by.set([self.player])
        socket = self.join(self.player)
        socket.receive_all()
        for part, kind in (({"open": 1}, "upserted"), ({"open": 2}, "error")):
            # The first sends back what the player has.
            shown = {"gms": 1, "servers": 1, "free": 1, "odd": 1, **part}
            patch = {"data": {"text": "b", "ext": {"rules": shown}}}
            socket.send_json_to(
                {"type": "object.update", "id": str(self.note.pk), "patch": patch}
            )
            self.assertIn(kind, socket.receive_all()[-1]["type"])
        self.note.refresh_from_db()
        self.assertEqual(self.note.data["ext"]["rules"], self.ALL)


class OddPartTests(SecretsWorld):
    """Parts that are no object: refused since 1.12.0, stored ones stay usable."""

    def setUp(self):
        super().setUp()
        self.note = make_object(
            self.table,
            kind="note",
            data={"text": "a", "ext": {"secrets": [SECRET], "dice": "x"}},
        )

    def stored(self, **patch):
        operations.update_object(self.table, self.note.pk, **patch)
        self.note.refresh_from_db()
        return self.note.data["ext"]

    def test_a_new_one_is_refused(self):
        for part in ([1], "a", 1, True):
            for as_server in (False, True):
                with self.subTest(part=part, as_server=as_server):
                    with self.assertRaises(ProtocolError) as refused:
                        operations.update_object(
                            self.table,
                            self.note.pk,
                            {"data": {"ext": {"secrets": part}}},
                            as_server=as_server,
                        )
                    self.assertEqual(refused.exception.code, protocol.PAYLOAD_INVALID)
            with self.assertRaises(ProtocolError):
                api.create_object(
                    self.table, self.gm, "note", {"data": {"ext": {"secrets": part}}}
                )
            with self.assertRaises(ProtocolError):
                api.create_file_object(
                    self.table,
                    self.gm,
                    image_bytes(),
                    "image/png",
                    0,
                    0,
                    fields={"data": {"ext": {"secrets": part}}},
                )

    def test_a_stored_one_does_not_block_other_changes(self):
        ext = {"secrets": [SECRET], "dice": "x"}
        for data in ({"text": "b"}, {"ext": ext}, {"ext": {"moss": {}}}):
            with self.subTest(data=data):
                found = self.stored(patch={"data": data})
                self.assertEqual({**found, "moss": {}}, {**ext, "moss": {}})
        found = self.stored(patch={"data": {"ext": {"secrets": {"a": 1}}}})
        self.assertEqual(found["secrets"], {"a": 1})
        self.assertNotIn("dice", self.stored(patch={"data": {"ext": {"dice": None}}}))

    def test_a_player_neither_gets_nor_replaces_one_that_may_hold_a_secret(self):
        for part in ({"open": 1}, None):
            found = self.stored(patch={"data": {"ext": {"secrets": part}}}, as_gm=False)
            self.assertEqual(found["secrets"], [SECRET])
        # Not even a guess at it gets another answer.
        for guess in ([SECRET], [1]):
            with self.assertRaises(ProtocolError):
                self.stored(patch={"data": {"ext": {"secrets": guess}}}, as_gm=False)
        # One nothing is hidden in is anyone's who may write.
        found = self.stored(patch={"data": {"ext": {"dice": {"a": 1}}}}, as_gm=False)
        self.assertEqual(found["dice"], {"a": 1})

    def test_copies_and_an_import_keep_it(self):
        clone = api.clone_table(self.table, self.game)
        ext = {"secrets": [SECRET], "dice": "x"}
        self.assertEqual(clone.tableobject_set.get().data["ext"], ext)
        # The protocol's schema wants an object there.
        self.sockets.check_schemas = False
        socket = self.join(self.gm)
        socket.receive_all()
        socket.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.note.pk)],
                "x": 0,
                "y": 0,
                "request": "copy",
            }
        )
        self.assertEqual(
            [note.data["ext"] for note in self.table.tableobject_set.all()], [ext, ext]
        )
        item = {
            "kind": "note",
            "source": None,
            **{name: getattr(self.note, name) for name in cleaning.FIELDS},
        }
        with locks.using_game(self.game):
            self.assertEqual(
                cleaning.clean_object(self.table, item)["data"]["ext"], ext
            )


class SharedIdTests(SecretsWorld):
    """A plugin with the id of the host or of a server extension: its part may hold what its
    policies hid, so the id alone shows nothing while the plugin isn't loaded."""

    def setUp(self):
        super().setUp()
        add_extension(self, "pbta")
        for plugin_id in ("fake", "pbta"):
            self.install(code_plugin(plugin_id, "1.0.0", dataPolicies=POLICIES))

    def check_id(self, plugin_id, shown, changed):
        """What a player gets of the part, and what is stored after their write."""
        obj = make_object(self.table, data={"ext": {plugin_id: PART}})
        (player,) = api.shape_objects(self.table, [obj], False)
        (gm,) = api.shape_objects(self.table, [obj], True)
        self.assertEqual(player["data"].get("ext", {}).get(plugin_id), shown)
        self.assertEqual(gm["data"]["ext"][plugin_id], PART)
        operations.update_object(
            self.table,
            obj.pk,
            {"data": {"ext": {plugin_id: {"open": "new"}}}},
            as_gm=False,
        )
        obj.refresh_from_db()
        self.assertEqual(obj.data["ext"][plugin_id], changed)

    def test_on_off_and_dropped(self):
        written = {**PART, "open": "new"}
        for plugin_id in ("fake", "pbta"):
            with self.subTest(plugin_id, plugin="never on"):
                self.check_id(plugin_id, None, PART)
            locks.enable(Game.objects.get(pk=self.game.pk), plugin_id, "1.0.0")
            with self.subTest(plugin_id, plugin="on"):
                self.check_id(plugin_id, {"open": SHOWN}, written)
            for name, policy in (
                ("tier", {"plugins": {"allow_tiers": ["content", "skin"]}}),
                ("safe mode", {"security": {"safe_mode": True}}),
            ):
                with (
                    self.subTest(plugin_id, plugin=name),
                    self.settings(TABLE_PLUGINS=policy),
                ):
                    self.check_id(plugin_id, None, PART)
            locks.disable(Game.objects.get(pk=self.game.pk), plugin_id)
            with self.subTest(plugin_id, plugin="off"):
                self.check_id(plugin_id, None, PART)

    def test_a_bundled_plugins_id(self):
        # A host's own plugins (TABLE_HOST_PLUGIN_DIRS) are in the bundled set too.
        with mock.patch.object(type(get_host()), "id", "dice"):
            self.check_id("dice", PART, {"open": "new"})
            locks.disable(Game.objects.get(pk=self.game.pk), "dice")
            self.check_id("dice", None, PART)

    def uninstall(self, plugin_id, game=None):
        with self.captureOnCommitCallbacks(execute=True):
            services.remove(plugin_id, actor=OPERATOR, game=game)

    def test_an_id_no_plugin_ever_had_is_the_hosts(self):
        PluginRecord.objects.all().delete()
        for plugin_id in ("fake", "pbta"):
            with self.subTest(plugin_id):
                self.check_id(plugin_id, PART, {"open": "new"})

    def test_after_an_uninstall_that_keeps_the_data(self):
        written = {**PART, "open": "new"}
        for plugin_id in ("fake", "pbta"):
            self.uninstall(plugin_id)
            self.assertFalse(PluginRecord.objects.filter(plugin_id=plugin_id).exists())
            with self.subTest(plugin_id, plugin="removed"):
                self.check_id(plugin_id, None, PART)
            self.install(code_plugin(plugin_id, "1.0.0", dataPolicies=POLICIES))
            with self.subTest(plugin_id, plugin="installed again"):
                self.check_id(plugin_id, None, PART)
            locks.enable(Game.objects.get(pk=self.game.pk), plugin_id, "1.0.0")
            with self.subTest(plugin_id, plugin="on again"):
                self.check_id(plugin_id, {"open": SHOWN}, written)

    def test_after_a_game_removed_its_own_install(self):
        PluginRecord.objects.all().delete()
        elsewhere = api.create_game("elsewhere", "Elsewhere")
        for plugin_id in ("fake", "pbta"):
            content = plugin({"a.json": {}}, id=plugin_id, dataPolicies=POLICIES)
            for game, name, expected in (
                (elsewhere, "another game's", (PART, {"open": "new"})),
                (self.game, "the game's own", (None, PART)),
            ):
                self.install(content, game=game)
                self.uninstall(plugin_id, game)
                with self.subTest(plugin_id, removed=name):
                    self.check_id(plugin_id, *expected)

    def test_after_removing_a_dev_link(self):
        record = PluginRecord.objects.get(plugin_id="fake")
        record.source = {"type": "folder", "path": "/srv/fake", "dev": True}
        record.version = "0.0.0-dev+1"
        record.save()
        self.uninstall("fake")
        self.check_id("fake", None, PART)

    def test_another_games_own_install_does_not_count(self):
        PluginRecord.objects.filter(plugin_id="fake").update(
            game=api.create_game("elsewhere", "Elsewhere"),
            # A game's own install is content or a skin.
            kind="content",
            tier="content",
        )
        self.check_id("fake", PART, {"open": "new"})

    def test_plugins_are_asked_for_once_and_only_for_such_an_id(self):
        def asked(*plugin_ids):
            part = dict.fromkeys(plugin_ids, PART)
            objects = [make_object(self.table, data={"ext": part}) for _ in range(3)]
            with CaptureQueriesContext(connection) as queries:
                api.shape_objects(self.table, objects, False)
            return len(queries)

        asked("dice")  # fills the caches
        self.assertEqual(asked("dice"), asked("unknown"))
        self.assertEqual(asked("fake", "pbta"), asked("dice") + 1)


class NewlyShownTests(SimpleTestCase):
    """What the warning before an update or a rollback names."""

    def shown(self, old, new):
        return data_policies.newly_shown(
            {"dataPolicies": old} if old else {}, {"dataPolicies": new} if new else {}
        )

    def test_it_names_what_players_may_see_then(self):
        gm = {"kind": "token", "key": "a", "visible_to": "gm"}
        open_ = {"kind": "token", "key": "a", "writable_by": "gm"}
        switch = {"kind": "token", "key": "a", "hidden_by": "off"}
        foe = {**gm, "when": {"source.kind": "foe"}}
        for name, old, new, shown in (
            ("dropped", [gm], [], ["token: a"]),
            ("opened", [gm], [open_], ["token: a"]),
            ("a switch instead", [gm], [switch], ["token: a"]),
            ("some objects only", [gm], [foe], ["token: a"]),
            ("another kind", [gm], [{**gm, "kind": "note"}], ["token: a"]),
            ("the switch and its key", [switch], [], ["token: a", "token: off"]),
            (
                "the switch itself",
                [switch],
                [switch, {"kind": "token", "key": "off"}],
                ["token: off"],
            ),
            ("first in line", [gm], [{**open_, "when": foe["when"]}, gm], ["token: a"]),
            ("the same", [gm, switch], [gm, switch], []),
            ("kept another way", [switch], [gm, {**gm, "key": "off"}], []),
            ("for more objects", [foe], [gm], []),
            ("one more entry", [foe], [foe, switch], []),
            ("never hidden", [open_], [], []),
            ("new", [], [gm], []),
        ):
            with self.subTest(name):
                self.assertEqual(self.shown(old, new), shown)


class SharedCaseTests(SimpleTestCase):
    def test_the_testkit_cases(self):
        """The testkit's ``playerData`` gives the same (testkit/tests/test_player_data.mjs)."""
        path = Path(__file__).parent / "fixtures" / "player_data.json"
        for case in json.loads(path.read_text(encoding="utf-8")):
            policies = manifest_policies({"dataPolicies": case["dataPolicies"]})
            rules = ExtRules(frozenset({"p"}), {"p": policies})
            obj = case["object"]
            data = {**obj["data"]}
            ext = visible_ext(
                obj["kind"], obj.get("source"), data.pop("ext", {}), rules
            )
            with self.subTest(case["name"]):
                self.assertEqual(
                    {**data, **({"ext": ext} if ext else {})}, case["data"]
                )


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
