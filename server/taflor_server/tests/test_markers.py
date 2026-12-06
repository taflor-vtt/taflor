"""Persistent table markers: validated looks, owner rights and copied colour
snapshots."""

import json
import re
import tempfile
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase

from taflor_server import bundled, operations, protocol
from taflor_server.api import clone_table
from taflor_server.labels import table_labels
from taflor_server.models import TableObject
from taflor_server.testing.fixtures import make_game
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import create_table_world, has_message, set_prefs

# The marker kind is the bundled plugin markers' (S4-E8c).
PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "markers"


class MarkerStyleSourceTests(SimpleTestCase):
    """The styles come from the bundled ``markers`` plugin's data and the core
    (``protocol.marker_styles``); the client reads the same file."""

    def bundle(self, styles):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name) / "pack"
        root.mkdir()
        contribution = {"names": list(styles), "data": "styles.json"}
        (root / "table-plugin.json").write_text(
            json.dumps(
                {
                    "manifestVersion": 2,
                    "id": "pack",
                    "version": "1.0.0",
                    "kind": "content",
                    "title": {"en": "pack"},
                    "contributes": {"markerStyles": contribution},
                }
            )
        )
        (root / "styles.json").write_text(json.dumps(styles))
        return bundled.discover(root.parent)

    def test_the_bundled_markers_and_sea_packs_styles(self):
        styles = protocol.marker_styles()
        # Pinned literally: stored markers and their defaults (the first) depend on it.
        self.assertEqual(
            styles,
            {
                "position": (
                    "markers:pin",
                    "markers:bone",
                    "markers:ground-arrow",
                    "markers:banner",
                    "markers:footprint",
                    "markers:target",
                    "markers:exclamation",
                    "markers:treasure",
                    "markers:waypoint",
                    "markers:warning",
                    "sea-pack:anchor",
                    "sea-pack:jollyroger",
                ),
                "effect": (
                    "markers:fire",
                    "markers:light",
                    "markers:smoke",
                    "markers:sparks",
                    "markers:magic-circle",
                    "markers:mist",
                    "markers:poison",
                    "markers:frost",
                    "markers:lightning",
                    "markers:portal",
                    "markers:clouds",
                    "sea-pack:whirlpool",
                    "sea-pack:seaspray",
                ),
            },
        )
        self.assertEqual(styles, protocol.MARKER_STYLES)
        # sea-pack's: its code registers them, so the server names their groups.
        self.assertEqual(
            styles["position"][-2:], protocol.SEA_MARKER_STYLES["position"]
        )
        self.assertEqual(styles["effect"][-2:], protocol.SEA_MARKER_STYLES["effect"])
        self.assertEqual(
            sorted(sum(protocol.SEA_MARKER_STYLES.values(), ())),
            sorted(
                name
                for name in bundled.ids("markerStyles")
                if name.startswith("sea-pack:")
            ),
        )
        self.assertEqual(
            (styles["position"][0], styles["effect"][0]),
            ("markers:pin", "markers:fire"),
        )
        self.assertEqual(len(styles["position"]) + len(styles["effect"]), 25)

    def test_groups_come_from_the_data(self):
        position = {"group": "marker-position"}
        with bundled.using(
            self.bundle({"flag": position, "smoke": {"group": "marker-effect"}})
        ):
            self.assertEqual(
                protocol.marker_styles(),
                {"position": ("pack:flag",), "effect": ("pack:smoke",)},
            )
        with bundled.using(self.bundle({"odd": {"group": "marker-other"}})):
            with self.assertRaisesMessage(ImproperlyConfigured, "'pack:odd'"):
                protocol.marker_styles()
        # Without the plugins no style is left: a marker can't be made.
        with bundled.using(bundled.Bundle()):
            with self.assertRaisesMessage(protocol.ProtocolError, "style"):
                protocol.marker_data({}, {"group": "position"})

    def test_a_style_named_bare_is_refused(self):
        # N1: migration 0003 renamed the stored ones; no reader keeps them.
        for group, style in (
            ("position", "jollyroger"),
            ("effect", "whirlpool"),
            ("position", "pin"),
            ("effect", "fire"),
        ):
            with self.subTest(style=style):
                with self.assertRaisesMessage(protocol.ProtocolError, "style"):
                    protocol.marker_data({}, {"group": group, "style": style})
        # A stored one, patched in another field.
        self.assertEqual(
            protocol.marker_data(
                {"group": "position", "style": "sea-pack:anchor"}, {"navigation": True}
            ),
            {"group": "position", "style": "sea-pack:anchor", "navigation": True},
        )
        # Only in its group: the anchor is no effect.
        with self.assertRaisesMessage(protocol.ProtocolError, "style"):
            protocol.marker_data({}, {"group": "effect", "style": "sea-pack:anchor"})


class MarkerStyleTests(SimpleTestCase):
    def test_styles_of_their_group_are_accepted_named_and_others_refused(self):
        # The style list itself is pinned against the client (test_js_clients).
        labels = table_labels()
        for group, styles in protocol.MARKER_STYLES.items():
            for style in styles:
                with self.subTest(group=group, style=style):
                    self.assertEqual(
                        protocol.marker_data({}, {"group": group, "style": style}),
                        {"group": group, "style": style},
                    )
                    # sea-pack's keep the core's labels by their short names.
                    short = style.rpartition(":")[2]
                    self.assertTrue(labels[f"marker.style.{short}"].strip())
        self.assertEqual(
            protocol.marker_data({"color": "#123456"}, {"group": "effect"}),
            {"group": "effect", "style": "markers:fire"},
            "the colour is never the client's to send back",
        )
        for patch in (
            {"group": "other"},
            {"group": "effect", "style": "markers:pin"},
            {"group": "position", "style": "markers:fire"},
            {"style": "unknown"},
            {"color": "#ffffff"},
            {"extra": True},
        ):
            with self.subTest(patch=patch), self.assertRaises(protocol.ProtocolError):
                protocol.marker_data({}, patch)

    def test_show_in_navigation_is_an_optional_boolean(self):
        current = {"group": "position", "style": "markers:pin"}
        # Missing means off, and a restyle keeps a stored value (data merges).
        self.assertNotIn(
            "navigation", protocol.marker_data(current, {"style": "markers:bone"})
        )
        for value in (True, False):
            with self.subTest(value=value):
                self.assertIs(
                    protocol.marker_data(current, {"navigation": value})["navigation"],
                    value,
                )
        for value in (1, "yes", None):
            with (
                self.subTest(value=value),
                self.assertRaises(protocol.ProtocolError),
            ):
                protocol.marker_data(current, {"navigation": value})

    def test_the_client_uses_the_servers_marker_sizes(self):
        source = (PLUGIN / "markerSize.js").read_text(encoding="utf-8")
        for name in (
            "MARKER_SIZE",
            "MARKER_EFFECT_MIN",
            "MARKER_EFFECT_MAX",
            "MAX_COORDINATE",
        ):
            with self.subTest(name=name):
                value = re.search(rf"export const {name} = (\d+);", source).group(1)
                self.assertEqual(int(value), getattr(protocol, name))

    def test_position_markers_keep_their_size_and_effects_stay_in_bounds(self):
        box = {"x": 100, "y": 100, "width": 64, "height": 64, "rotation": 0}
        # A position marker can't be resized or turned: it stays 64 px, upright,
        # centred where the patch would have put it.
        self.assertEqual(
            protocol.marker_box(
                box, {"width": 200, "height": 100, "rotation": 30}, "position"
            ),
            {"x": 168.0, "y": 118.0, "width": 64, "height": 64, "rotation": 0},
        )
        self.assertEqual(protocol.marker_box(box, {"x": 5}, "position"), {"x": 5})
        for size, stored in ((10, 32), (300, 300), (9000, 4000)):
            with self.subTest(size=size):
                self.assertEqual(
                    protocol.marker_box(box, {"width": size, "rotation": 45}, "effect"),
                    {"width": stored, "rotation": 45},
                )
        # A new effect keeps the size it is placed with, a new pin gets its own.
        effect = operations.marker_patch(
            {"x": 0, "y": 0, "width": 250, "height": 250, "data": {"group": "effect"}}
        )
        self.assertEqual((effect["width"], effect["height"]), (250, 250))
        pin = operations.marker_patch(
            {"x": 0, "y": 0, "width": 250, "height": 250, "data": {"group": "position"}}
        )
        self.assertEqual(
            (pin["x"], pin["y"], pin["width"], pin["height"]), (93.0, 93.0, 64, 64)
        )


class MarkerSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def create(self, socket, **fields):
        socket.send_json_to(
            {"type": "object.create", "kind": "markers:marker", **fields}
        )
        return socket.receive_json_from()

    def update(self, socket, marker_id, patch):
        socket.send_json_to({"type": "object.update", "id": marker_id, "patch": patch})
        return socket.receive_json_from()

    def stored(self, marker_id):
        return TableObject.objects.get(pk=marker_id)

    def test_player_creates_marker_with_saved_colour_and_reload_keeps_it(self):
        set_prefs(self.player, color="#4fb3ff")
        player, _state = self.join(self.player)
        message = self.create(
            player, x=142.5, y=-38, data={"group": "effect", "style": "markers:portal"}
        )
        self.assertEqual(message["type"], "object.upserted")
        marker = message["object"]
        self.assertEqual(
            (marker["x"], marker["y"], marker["layer"]), (142.5, -38.0, "objects")
        )
        self.assertEqual(
            marker["data"],
            {"group": "effect", "style": "markers:portal", "color": "#4fb3ff"},
        )
        self.assertEqual(marker["created_by_id"], self.player.pk)
        self.assertEqual((marker["width"], marker["height"]), (64, 64))
        self.assertEqual(self.stored(marker["id"]).created_by_id, self.player.pk)

        set_prefs(self.player, color="#ff6b6b")
        _another, state = self.join(self.player)
        reloaded = next(obj for obj in state["objects"] if obj["id"] == marker["id"])
        self.assertEqual(reloaded["data"]["color"], "#4fb3ff")

    def test_invalid_group_style_and_client_colour_are_refused(self):
        gm, _state = self.join(self.gm)
        for data in (
            {"group": "other"},
            {"group": "effect", "style": "markers:pin"},
            {"style": "unknown"},
            {"group": "position", "extra": 1},
        ):
            with self.subTest(data=data):
                self.assertEqual(self.create(gm, data=data)["type"], "error")
        # The colour is the server's (a data-key policy): a new marker gets
        # its creator's, whatever the client sent.
        coloured = self.create(gm, data={"style": "markers:pin", "color": "#ffffff"})
        self.assertEqual(
            coloured["object"]["data"]["color"], protocol.marker_color(self.gm)
        )
        marker = self.create(gm, data={"style": "markers:pin"})["object"]
        for data in ({"style": "markers:portal"}, {"color": "#000000"}, {"extra": 1}):
            with self.subTest(data=data):
                self.assertEqual(
                    self.update(gm, marker["id"], {"data": data})["type"],
                    "error",
                )
        self.assertEqual(self.stored(marker["id"]).data, marker["data"])

    def test_owner_may_move_restyle_and_delete_but_other_player_cannot(self):
        owner, _state = self.join(self.player)
        marker = self.create(owner, data={"style": "markers:bone"})["object"]
        marker_id = marker["id"]
        changed = self.update(
            owner, marker_id, {"x": 90, "data": {"style": "markers:warning"}}
        )
        self.assertEqual(changed["object"]["x"], 90)
        self.assertEqual(changed["object"]["data"]["style"], "markers:warning")
        self.table.__class__.objects.filter(pk=self.table.pk).update(
            settings={"player_permissions": {"edit_all": True}}
        )
        foreign, _state = self.join(self.other_player)
        self.assertEqual(self.update(foreign, marker_id, {"x": 200})["type"], "error")
        foreign.send_json_to({"type": "object.delete", "id": marker_id})
        self.assertEqual(foreign.receive_json_from()["type"], "error")
        foreign.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [marker_id],
                "x": 20,
                "y": 20,
                "request": "foreign",
            }
        )
        self.assertEqual(foreign.receive_json_from()["type"], "error")
        gm, _state = self.join(self.gm)
        self.assertEqual(
            self.update(gm, marker_id, {"x": 120})["type"], "object.upserted"
        )
        gm.send_json_to(
            {"type": "object.update", "id": marker_id, "patch": {"locked": True}}
        )
        gm.receive_json_from()
        owner.send_json_to(
            {"type": "object.update", "id": marker_id, "patch": {"x": 130}}
        )
        self.assertTrue(receive_until(owner, has_message("error")))
        gm.send_json_to({"type": "object.delete", "id": marker_id})
        self.assertEqual(gm.receive_json_from()["type"], "object.deleted")
        receive_until(owner, has_message("object.deleted"))
        self.assertFalse(TableObject.objects.filter(pk=marker_id).exists())
        own = self.create(owner, data={"style": "markers:pin"})["object"]
        owner.send_json_to({"type": "object.delete", "id": own["id"]})
        self.assertTrue(receive_until(owner, has_message("object.deleted")))
        self.assertFalse(TableObject.objects.filter(pk=own["id"]).exists())

    def test_duplicate_snapshots_copiers_colour_and_author(self):
        set_prefs(self.player, color="#4fb3ff")
        owner, _state = self.join(self.player)
        original = self.create(owner, x=50, y=30, data={"style": "markers:pin"})[
            "object"
        ]
        set_prefs(self.player, color="#ff6b6b")
        owner.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [original["id"]],
                "x": 220,
                "y": 180,
                "request": "copy",
            }
        )
        messages = receive_until(owner, has_message("object.duplicated"))
        copied_id = next(
            message["ids"][0]
            for message in messages
            if message["type"] == "object.duplicated"
        )
        copied = self.stored(copied_id)
        self.assertEqual(copied.kind, TableObject.KIND_MARKER)
        self.assertEqual(
            copied.data,
            {"group": "position", "style": "markers:pin", "color": "#ff6b6b"},
        )
        self.assertEqual(copied.created_by_id, self.player.pk)
        # Its creator owns it; markers have no controllers.
        self.assertFalse(copied.controlled_by.exists())
        self.assertEqual((copied.x, copied.y), (188, 148))
        self.assertEqual(self.stored(original["id"]).data["color"], "#4fb3ff")

    def test_automatic_colour_is_null_through_restyle_reload_and_copies(self):
        # Without a colour of their own, every client shows the creator's
        # automatic colour (userColors.js), like the dice tint.
        owner, _state = self.join(self.player)
        marker = self.create(owner, data={"style": "markers:pin"})["object"]
        self.assertEqual(
            marker["data"], {"group": "position", "style": "markers:pin", "color": None}
        )
        changed = self.update(
            owner,
            marker["id"],
            {"data": {"group": "effect", "style": "markers:portal"}},
        )
        self.assertEqual(
            changed["object"]["data"],
            {"group": "effect", "style": "markers:portal", "color": None},
        )
        _other_socket, state = self.join(self.player)
        reloaded = next(obj for obj in state["objects"] if obj["id"] == marker["id"])
        self.assertEqual(reloaded["data"], changed["object"]["data"])

        # A table copy (``api.clone_table``) is the copier's, but its markers
        # keep showing their creator's colour, through further copies too.
        def copied_twice():
            other_game = make_game()
            first = clone_table(self.table, other_game, created_by=self.gm)
            second = clone_table(first, self.game, created_by=self.gm)
            return [
                table.tableobject_set.get(kind="markers:marker")
                for table in (first, second)
            ]

        for copied in copied_twice():
            self.assertEqual(copied.created_by_id, self.gm.pk)
            self.assertEqual(
                copied.data,
                {
                    "group": "effect",
                    "style": "markers:portal",
                    "color": None,
                    "color_user_id": self.player.pk,
                },
            )
