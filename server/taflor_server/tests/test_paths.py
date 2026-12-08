"""Path objects: data validation, the style whitelist, GM creation, controller
edits, previews."""

import json
import re
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.utils import translation

from taflor_server import bundled, consumers, operations, path_styles, protocol
from taflor_server.labels import table_labels
from taflor_server.models import TableObject
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.test_bundled import FIXTURES
from taflor_server.tests.utils import create_table_world

OBJECTS_JS = Path(__file__).resolve().parents[1] / "static/table/js/objects"
NODES = [
    {"x": 0, "y": 50, "in": None, "out": [40, -50], "type": "smooth"},
    {"x": 200, "y": 50, "in": [-40, 50], "out": None, "type": "corner"},
]


PLUGIN = Path(__file__).resolve().parents[1] / "plugins/paths"
SEA_PACK = Path(__file__).resolve().parents[1] / "plugins/sea-pack"


def sea(*names):
    """sea-pack's persisted ids of ``names``."""
    return tuple(f"sea-pack:{name}" for name in names)


def paths(*names):
    """The paths plugin's persisted ids of ``names``."""
    return tuple(f"paths:{name}" for name in names)


def entry_ids(source, constant):
    """The top-level keys of ``const <constant> = {...}`` in a client module."""
    match = re.search(
        rf"(?:export )?const {constant} = \{{\n(.*?)\n\}};", source, flags=re.DOTALL
    )
    return re.findall(r'^  "?([\w-]+)"?: [{]', match.group(1), flags=re.MULTILINE)


class PathStyleSyncTests(SimpleTestCase):
    def test_the_lists_in_their_menu_order(self):
        # Pinned literally: stored paths and the client's menus depend on them.
        self.assertEqual(
            path_styles.PATH_STYLES,
            (
                *paths("solid", "dashed", "dotted", "double", "footprints", "boots"),
                *paths("barefoot", "paws", "hooves", "claws", "leaves", "petals"),
                *paths("pebbles", "river", "vines", "blood", "embers", "sparkles"),
                *paths("runes", "chevrons", "string", "rope", "chain", "route"),
                *paths("stitches", "barbed", "wagon", "lava", "ice", "lightning"),
                *paths("constellation", "tentacles", "railway", "torches"),
                *sea("wake", "pegleg", "rhumbline", "current", "kelp", "net"),
                *sea("shipsroute"),
            ),
        )
        self.assertEqual(
            path_styles.PATH_MOTIONS,
            (
                "none",
                "own",
                *paths("trail", "draw", "glint", "float", "wave", "sway", "pulse"),
                *paths("flicker", "spin", "turbulence", "march", "heartbeat"),
                *paths("sparkle", "ripple", "rise"),
                *sea("bob", "tide", "gust"),
            ),
        )
        self.assertEqual(
            path_styles.PATH_MARKERS,
            ("none", *paths("arrow", "dot", "cross", "flag"), *sea("anchor")),
        )

    def test_the_lists_are_derived_once_per_bundle(self):
        # Computed once from the manifests (review-S4-E5 minor 2), not per call.
        self.assertIs(path_styles.path_styles(), path_styles.path_styles())
        self.assertIs(path_styles.path_markers(), path_styles.path_markers())
        bundled_styles = path_styles.path_styles()
        # Another bundle (here without the paths plugin and sea-pack) derives
        # its own lists: the core's fallbacks only.
        with bundled.using(bundled.discover(FIXTURES)):
            self.assertEqual(path_styles.path_styles(), ())
            self.assertEqual(path_styles.path_motions(), ("none", "own"))
            self.assertEqual(path_styles.path_markers(), ("none",))
            self.assertNotIn("paths:solid", path_styles.PATH_STYLES)
        self.assertIs(path_styles.path_styles(), bundled_styles)
        self.assertIn("paths:solid", path_styles.PATH_STYLES)

    def test_server_whitelists_match_the_client_registries(self):
        # The paths plugin and sea-pack declare what their modules register;
        # the core registers the fallbacks.
        manifest = json.loads((PLUGIN / "table-plugin.json").read_text())
        contributes = manifest["contributes"]
        plugin = (PLUGIN / "styles.js").read_text()
        self.assertEqual(entry_ids(plugin, "STYLES"), contributes["pathStyles"])
        motions = (PLUGIN / "motions.js").read_text()
        self.assertEqual(entry_ids(motions, "MOTIONS"), contributes["pathMotions"])
        markers = (PLUGIN / "markers.js").read_text()
        self.assertEqual(entry_ids(markers, "MARKERS"), contributes["pathMarkers"])
        sea_manifest = json.loads((SEA_PACK / "table-plugin.json").read_text())
        sea_source = (SEA_PACK / "paths.js").read_text()
        self.assertEqual(
            entry_ids(sea_source, "STYLES"), sea_manifest["contributes"]["pathStyles"]
        )
        self.assertEqual(
            entry_ids(sea_source, "MOTIONS"),
            sea_manifest["contributes"]["pathMotions"],
        )
        self.assertEqual(sea_manifest["contributes"]["pathMarkers"], ["anchor"])
        self.assertIn("export const ANCHOR = {", sea_source)
        self.assertIn(
            'registry.pathMarkers.register("anchor", ANCHOR)',
            (SEA_PACK / "main.js").read_text(),
        )
        core_styles = [*sea(*sea_manifest["contributes"]["pathStyles"])]
        core_motions = [
            *entry_ids((OBJECTS_JS / "pathMotions.js").read_text(), "CORE_MOTIONS"),
            *sea(*sea_manifest["contributes"]["pathMotions"]),
        ]
        extras = (OBJECTS_JS / "pathExtras.js").read_text()
        core_markers = [
            *re.findall(r'registry\("pathMarkers"\)\.register\(\s*"(\w+)"', extras),
            *sea(*sea_manifest["contributes"]["pathMarkers"]),
        ]
        self.assertEqual(
            (core_motions[:2], core_markers[:1]), (["none", "own"], ["none"])
        )
        for kind, plugin_ids, core, server in (
            (
                "styles",
                paths(*contributes["pathStyles"]),
                core_styles,
                path_styles.PATH_STYLES,
            ),
            (
                "motions",
                paths(*contributes["pathMotions"]),
                core_motions,
                path_styles.PATH_MOTIONS,
            ),
            (
                "markers",
                paths(*contributes["pathMarkers"]),
                core_markers,
                path_styles.PATH_MARKERS,
            ),
        ):
            with self.subTest(kind=kind):
                self.assertEqual(sorted([*plugin_ids, *core]), sorted(server))

        # Every style has a label and a picker group, every motion and motion
        # group a label.
        labels = table_labels()
        groups = {"lines", "tracks", "nature", "magic", "directional", "map"}
        source = (OBJECTS_JS / "pathStyles.js").read_text()
        self.assertIn(
            '["lines", "tracks", "nature", "magic", "directional", "map"]', source
        )
        # sea-pack's group of its own, with the core's label.
        self.assertIn(
            'registry.groups.register("path-sea", { label: "path.group.sea"',
            (SEA_PACK / "main.js").read_text(),
        )
        self.assertIn("path.group.sea", labels)
        block = re.search(
            r"export const STYLES = \{\n(.*?)\n\};", plugin, flags=re.DOTALL
        ).group(1)
        # Each entry runs from its id to the next one.
        entries = re.split(r"^  (\w+): \{", block, flags=re.MULTILINE)[1:]
        for style, body in zip(entries[::2], entries[1::2], strict=True):
            with self.subTest(style=style):
                self.assertIn(f'label: "path.style.{style}"', body)
                self.assertIn(re.search(r'group: "(\w+)"', body).group(1), groups)
        for style in path_styles.PATH_STYLES:
            with self.subTest(style=style):
                short = style.rpartition(":")[2]
                self.assertIn(f"path.style.{short}", labels)
        for group in groups:
            with self.subTest(group=group):
                self.assertIn(f"path.group.{group}", labels)
        for motion in path_styles.PATH_MOTIONS:
            with self.subTest(motion=motion):
                short = motion.rpartition(":")[2]
                self.assertIn(f"path.motion.{short}", labels)
        for marker in path_styles.PATH_MARKERS:
            with self.subTest(marker=marker):
                short = marker.rpartition(":")[2]
                self.assertIn(f"path.marker.{short}", labels)
        for group in ("move", "light", "along"):
            with self.subTest(group=group):
                self.assertIn(f"path.motionGroup.{group}", labels)

    def test_the_built_in_line_styles_are_registered(self):
        for style in paths("solid", "dashed", "dotted", "double"):
            self.assertIn(style, path_styles.PATH_STYLES)
        # Every whitelisted style and motion is stored.
        for style in path_styles.PATH_STYLES:
            with self.subTest(style=style):
                data = protocol.path_data({}, {"nodes": NODES, "style": style})
                self.assertEqual(data["style"], style)
        for motion in path_styles.PATH_MOTIONS:
            with self.subTest(motion=motion):
                data = protocol.path_data(
                    {}, {"nodes": NODES, "motion": motion, "motion_speed": 2}
                )
                self.assertEqual((data["motion"], data["motion_speed"]), (motion, 2))


class PathDataTests(SimpleTestCase):
    def test_bare_plugin_ids_and_the_old_flag_are_refused(self):
        # N1: migration 0003 renamed stored ids and the ``animate`` flag; no
        # reader keeps them.
        for patch in (
            {"style": "solid"},
            {"style": "wake"},
            {"motion": "bob"},
            {"start": "anchor"},
            {"end": "arrow"},
            {"animate": True},
        ):
            with self.subTest(patch=patch), self.assertRaises(protocol.ProtocolError):
                protocol.path_data({}, {"nodes": NODES, **patch})
        data = protocol.path_data(
            {},
            {
                "nodes": NODES,
                "style": "sea-pack:wake",
                "motion": "sea-pack:bob",
                "start": "sea-pack:anchor",
                "end": "paths:arrow",
            },
        )
        self.assertEqual(
            (data["style"], data["motion"], data["start"], data["end"]),
            (*sea("wake", "bob", "anchor"), "paths:arrow"),
        )
        # Only per field: "sea-pack:anchor" names no style.
        with self.assertRaises(protocol.ProtocolError):
            protocol.path_data({}, {"nodes": NODES, "style": "sea-pack:anchor"})

    def test_paths_are_completed_and_checked(self):
        self.assertEqual(
            protocol.path_data({}, {"nodes": NODES}),
            {
                "nodes": NODES,
                "closed": False,
                "style": "paths:solid",
                "opacity": 1.0,
                "start": "none",
                "end": "none",
                "label": "",
                "label_side": "above",
                "motion": "none",
                "motion_speed": 1.0,
            },
        )

        # Nodes are completed and rounded, long labels cut.
        data = protocol.path_data(
            {},
            {
                "nodes": [{"x": 1.23456, "y": 2}, {"x": 3, "y": 4, "out": [1, 2.005]}],
                "label": "x" * 200,
            },
        )
        self.assertEqual(
            data["nodes"],
            [
                {"x": 1.23, "y": 2.0, "in": None, "out": None, "type": "corner"},
                {"x": 3.0, "y": 4.0, "in": None, "out": [1.0, 2.0], "type": "corner"},
            ],
        )
        self.assertEqual(len(data["label"]), 120)

        # Patches merge over the current data.
        current = protocol.path_data({}, {"nodes": NODES, "style": "paths:dashed"})
        data = protocol.path_data(
            current,
            {
                "color": "#112233",
                "width": 12,
                "end": "paths:arrow",
                "label": "To the crypt",
            },
        )
        self.assertEqual(
            (data["style"], data["color"], data["width"], data["end"], data["label"]),
            ("paths:dashed", "#112233", 12.0, "paths:arrow", "To the crypt"),
        )
        self.assertEqual(data["nodes"], NODES)

    def test_invalid_data_is_refused(self):
        node = {"x": 0, "y": 0}
        for data, error in (
            ([], "data must be an object"),
            ({}, "a path needs nodes"),
            ({"nodes": [node]}, "a path has 2 to 200 nodes"),
            ({"nodes": [node] * 201}, "a path has 2 to 200 nodes"),
            ({"nodes": "M0 0"}, "nodes must be a list"),
            ({"nodes": [node, {"x": 1}]}, "y must be a number"),
            ({"nodes": [node, {"x": 1, "y": 1, "z": 2}]}, "invalid path node"),
            ({"nodes": [node, {"x": 1, "y": 1, "in": [1]}]}, "invalid path node"),
            ({"nodes": [node, {"x": 1, "y": 2e6}]}, "y is out of range"),
            ({"nodes": [node, {"x": 1, "y": 1, "type": "sharp"}]}, "unknown type"),
            ({"nodes": [node, node], "style": "lasers"}, "unknown style"),
            ({"nodes": [node, node], "end": "skull"}, "unknown end"),
            ({"nodes": [node, node], "label_side": "left"}, "unknown label_side"),
            ({"nodes": [node, node], "color": "gold"}, "color must be a colour"),
            ({"nodes": [node, node], "width": 0}, "width is out of range"),
            ({"nodes": [node, node], "width": 81}, "width is out of range"),
            ({"nodes": [node, node], "spacing": 5}, "spacing is out of range"),
            ({"nodes": [node, node], "opacity": 0}, "opacity is out of range"),
            ({"nodes": [node, node], "closed": 1}, "closed must be true or false"),
            ({"nodes": [node, node], "label": 5}, "label must be text"),
            ({"nodes": [node, node], "shape": "line"}, "unknown path data shape"),
            ({"nodes": [node, node], "motion": "dance"}, "unknown motion"),
            ({"nodes": [node, node], "motion": None}, "unknown motion"),
            (
                {"nodes": [node, node], "motion_speed": 0.1},
                "motion_speed is out of range",
            ),
            (
                {"nodes": [node, node], "motion_speed": 5},
                "motion_speed is out of range",
            ),
            ({"nodes": [node, node], "animate": True}, "unknown path data animate"),
        ):
            with self.subTest(data=data), translation.override("en"):
                with self.assertRaisesMessage(protocol.ProtocolError, error):
                    protocol.path_data({}, data)


class PathSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        socket.state = socket.receive_json_from()
        return socket

    def create(self, socket, **fields):
        socket.send_json_to({"type": "object.create", "kind": "paths:path", **fields})
        return socket.receive_json_from()

    def make(self, **fields):
        defaults = {
            "table": self.table,
            "kind": "paths:path",
            "layer": "objects",
            "width": 200,
            "height": 100,
            "data": protocol.path_data({}, {"nodes": NODES}),
        }
        return TableObject.objects.create(**{**defaults, **fields})

    def update(self, socket, obj, patch):
        socket.send_json_to(
            {"type": "object.update", "id": str(obj.pk), "patch": patch}
        )
        return socket.receive_json_from()

    def test_gm_creates_paths(self):
        gm = self.join(self.gm)
        message = self.create(
            gm,
            x=10,
            y=20,
            width=200,
            height=100,
            data={"nodes": NODES, "style": "paths:dotted"},
        )
        path = message["object"]
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(
            (path["kind"], path["layer"], path["x"], path["width"]),
            ("paths:path", "objects", 10, 200),
        )
        self.assertEqual(path["data"]["style"], "paths:dotted")
        self.assertEqual(path["data"]["nodes"], NODES)
        # Any layer, like other objects.
        message = self.create(gm, layer="map", data={"nodes": NODES})
        self.assertEqual(message["object"]["layer"], "map")

    def test_invalid_paths_are_refused(self):
        gm = self.join(self.gm)
        for fields, error in (
            ({}, "a path needs nodes"),
            ({"data": {"nodes": NODES, "style": "lasers"}}, "unknown style"),
            (
                {"data": {"nodes": NODES, "text": "hi"}},
                "no data key text on this kind of object",
            ),
        ):
            with self.subTest(fields=fields):
                message = self.create(gm, **fields)
                message.pop("code", None)
                self.assertEqual(message, {"type": "error", "message": error})
        self.assertFalse(TableObject.objects.exists())

    def test_players_create_no_paths(self):
        player = self.join(self.player)
        message = self.create(player, data={"nodes": NODES})
        self.assertEqual(
            message,
            {
                "type": "error",
                "code": "role.denied",
                "message": "only the game master may do this",
            },
        )

    def test_controllers_edit_their_paths(self):
        def setup():
            mine = self.make(name="Route")
            mine.controlled_by.add(self.player)
            locked = self.make(locked=True)
            locked.controlled_by.add(self.player)
            theirs = self.make()
            return mine, locked, theirs

        mine, locked, theirs = setup()
        player = self.join(self.player)
        moved = [{**NODES[0], "x": 10}, NODES[1], {"x": 300, "y": 0}]
        message = self.update(
            player,
            mine,
            {
                "name": "Shortcut",
                "x": 5,
                "width": 300,
                "data": {"nodes": moved, "style": "paths:dashed", "end": "paths:arrow"},
            },
        )
        self.assertEqual(message["type"], "object.upserted")
        data = message["object"]["data"]
        self.assertEqual(
            (data["style"], data["end"], len(data["nodes"])),
            ("paths:dashed", "paths:arrow", 3),
        )
        self.assertEqual(message["object"]["name"], "Shortcut")
        for obj, patch, error in (
            (mine, {"hidden": True}, "not allowed to change hidden"),
            (mine, {"locked": True}, "not allowed to change locked"),
            (mine, {"data": {"nodes": []}}, "a path has 2 to 200 nodes"),
            (
                locked,
                {"data": {"style": "paths:dotted"}},
                "not allowed to move this object",
            ),
            (theirs, {"x": 1}, "not allowed to move this object"),
        ):
            with self.subTest(patch=patch):
                message = self.update(player, obj, patch)
                self.assertEqual(
                    (message["type"], message["message"]), ("error", error)
                )

    def test_gm_changes_any_path(self):
        path = self.make()
        gm = self.join(self.gm)
        message = self.update(
            gm, path, {"locked": True, "data": {"width": 20, "opacity": 0.5}}
        )
        self.assertEqual(
            (message["object"]["locked"], message["object"]["data"]["width"]),
            (True, 20.0),
        )
        self.assertEqual(message["object"]["data"]["nodes"], NODES)

    def test_hidden_paths_never_reach_players(self):
        hidden = self.make(hidden=True)
        shown = self.make()
        player = self.join(self.player)
        self.assertEqual(
            [obj["id"] for obj in player.state["objects"]], [str(shown.pk)]
        )
        gm = self.join(self.gm)
        self.update(gm, hidden, {"data": {"style": "paths:dotted"}})
        self.assertTrue(player.receive_nothing(timeout=0.2))

    def test_previews_carry_a_paths_nodes(self):
        def setup():
            path = self.make()
            path.controlled_by.add(self.player)
            note = TableObject.objects.create(
                table=self.table, kind="note", width=50, height=50
            )
            note.controlled_by.add(self.player)
            return path, note

        path, note = setup()
        gm = self.join(self.gm)
        player = self.join(self.player)
        moved = [{**NODES[0], "x": 12.345}, NODES[1]]
        player.send_json_to(
            {
                "type": "object.preview",
                "id": str(path.pk),
                "patch": {"x": 3, "data": {"nodes": moved}},
            }
        )
        message = gm.receive_json_from()
        self.assertEqual(message["type"], "object.preview")
        self.assertEqual(message["patch"]["x"], 3)
        self.assertEqual(message["patch"]["data"]["nodes"][0]["x"], 12.35)
        # Previews show, they never store.
        stored = TableObject.objects.get(pk=path.pk)
        self.assertEqual(stored.data["nodes"], NODES)

        # Refusals answer every time (the throttle only thins out allowed previews).
        throttle = mock.patch.object(consumers, "PREVIEW_MIN_INTERVAL", 0)
        throttle.start()
        self.addCleanup(throttle.stop)
        for obj, patch, error in (
            (
                path,
                {"data": {"style": "paths:dotted"}},
                "previews may only change a path's nodes",
            ),
            (path, {"data": {"nodes": [NODES[0]]}}, "a path has 2 to 200 nodes"),
            (note, {"data": {"nodes": NODES}}, "not allowed to change data"),
        ):
            with self.subTest(patch=patch):
                player.send_json_to(
                    {"type": "object.preview", "id": str(obj.pk), "patch": patch}
                )
                message = player.receive_json_from()
                self.assertEqual(
                    (message["type"], message["message"]), ("error", error)
                )
        self.assertTrue(gm.receive_nothing(timeout=0.2))


class PathCarryTests(TableSocketTestMixin, TestCase):
    """A battlemap carries a path only when the path lies completely on it."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        socket.receive_json_from()
        return socket

    def make_path(self, x, y, **fields):
        return TableObject.objects.create(
            table=self.table,
            kind="paths:path",
            layer="objects",
            x=x,
            y=y,
            width=200,
            height=100,
            data=protocol.path_data({}, {"nodes": NODES}),
            **fields,
        )

    def setup_map(self):
        battlemap = TableObject.objects.create(
            table=self.table,
            kind="map",
            layer="map",
            width=1000,
            height=1000,
            data={"grid": {"enabled": True, "size": 50}},
        )
        return battlemap, {
            "inside": self.make_path(100, 100),
            "edge": self.make_path(800, 900),  # flush with the map's corner
            "partly": self.make_path(900, 100),  # its right half hangs off
            "off": self.make_path(3000, 0),
            "locked": self.make_path(300, 500, locked=True),
        }

    def update(self, gm, battlemap, patch, carried=0):
        """The paths upserted after a change of ``battlemap``, by id.

        The map's own upsert comes first, then one per ``carried`` path.
        """

        def until(messages):
            kinds = [message["object"]["kind"] for message in messages]
            return "map" in kinds and kinds.count("paths:path") >= carried

        gm.send_json_to(
            {"type": "object.update", "id": str(battlemap.pk), "patch": patch}
        )
        return {
            message["object"]["id"]: message["object"]
            for message in receive_until(gm, until)
            if message["object"]["kind"] == "paths:path"
        }

    def test_only_paths_completely_on_the_map_ride_along(self):
        battlemap, paths = self.setup_map()
        gm = self.join(self.gm)
        moved = self.update(gm, battlemap, {"x": 100, "y": 50}, carried=3)
        self.assertEqual(
            {pk: (obj["x"], obj["y"]) for pk, obj in moved.items()},
            {
                str(paths["inside"].pk): (200.0, 150.0),
                str(paths["edge"].pk): (900.0, 950.0),
                str(paths["locked"].pk): (400.0, 550.0),
            },
        )
        stored = TableObject.objects.get(pk=paths["partly"].pk)
        self.assertEqual((stored.x, stored.y), (900.0, 100.0))

    def test_a_turned_path_counts_by_its_rotated_box(self):
        def setup():
            battlemap = TableObject.objects.create(
                table=self.table,
                kind="map",
                layer="map",
                width=1000,
                height=1000,
                data={"grid": {"enabled": True, "size": 50}},
            )
            # Its unrotated box is on the map; turned by 90 degrees it reaches
            # 50 px above the map's top edge.
            turned = self.make_path(400, 0, rotation=90)
            return battlemap, turned

        battlemap, turned = setup()
        gm = self.join(self.gm)
        self.assertEqual(self.update(gm, battlemap, {"x": 10}), {})
        stored = TableObject.objects.get(pk=turned.pk)
        self.assertEqual((stored.x, stored.y, stored.rotation), (400.0, 0.0, 90.0))

    def test_a_map_resize_scales_paths_with_their_nodes(self):
        battlemap, paths = self.setup_map()
        gm = self.join(self.gm)
        resized = self.update(
            gm,
            battlemap,
            {
                "width": 1500,
                "height": 1500,
                "data": {"grid": {"enabled": True, "size": 75}},
            },
            carried=3,
        )
        inside = resized[str(paths["inside"].pk)]
        self.assertEqual((inside["width"], inside["height"]), (300.0, 150.0))
        self.assertEqual(
            inside["data"]["nodes"],
            [
                {
                    "x": 0.0,
                    "y": 75.0,
                    "in": None,
                    "out": [60.0, -75.0],
                    "type": "smooth",
                },
                {
                    "x": 300.0,
                    "y": 75.0,
                    "in": [-60.0, 75.0],
                    "out": None,
                    "type": "corner",
                },
            ],
        )
        stored = TableObject.objects.get(pk=paths["inside"].pk)
        self.assertEqual(stored.data["nodes"], inside["data"]["nodes"])
        self.assertEqual(stored.data["style"], "paths:solid")
        # A locked path rides along but keeps its size and nodes.
        locked = resized[str(paths["locked"].pk)]
        self.assertEqual((locked["width"], locked["height"]), (200.0, 100.0))
        self.assertEqual(locked["data"]["nodes"], NODES)

    def test_a_grid_only_change_leaves_paths_alone(self):
        battlemap, _paths = self.setup_map()
        gm = self.join(self.gm)
        self.assertEqual(
            self.update(
                gm, battlemap, {"data": {"grid": {"enabled": True, "size": 70}}}
            ),
            {},
        )


def world_points(obj):
    """A path's nodes in world px, rounded to 1 decimal."""
    return [
        tuple(
            round(value, 1) for value in protocol._to_world(obj, node["x"], node["y"])
        )
        for node in obj.data["nodes"]
    ]


class PathBoxTests(TestCase):
    """A path's box covers its curve (M3-21), so the fog decides by the whole
    stroke: a path from the API or a plugin whose curve leaves its box gets
    the box grown, with the curve where it was."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def create(self, **values):
        return operations.create_object(
            self.table, self.gm, TableObject.KIND_PATH, values
        )

    def test_a_box_that_covers_the_curve_stays(self):
        # NODES' handles reach out of the box, its curve doesn't.
        path = self.create(x=10, y=20, width=200, height=100, data={"nodes": NODES})
        self.assertEqual((path.x, path.y, path.width, path.height), (10, 20, 200, 100))
        self.assertEqual(path.data["nodes"], protocol.path_nodes(NODES))
        # Within the slack of rounding too.
        nodes = [{"x": -0.3, "y": 0}, {"x": 40.4, "y": 10}]
        path = self.create(x=0, y=0, width=40, height=10, data={"nodes": nodes})
        self.assertEqual((path.width, path.height), (40, 10))

    def test_a_box_too_small_grows_and_the_curve_stays_put(self):
        nodes = [{"x": -20, "y": 0}, {"x": 10, "y": 50}]
        path = self.create(x=100, y=100, width=10, height=10, data={"nodes": nodes})
        self.assertEqual((path.x, path.y, path.width, path.height), (80, 100, 30, 50))
        self.assertEqual(
            [(node["x"], node["y"]) for node in path.data["nodes"]], [(0, 0), (30, 50)]
        )
        self.assertEqual(world_points(path), [(80, 100), (110, 150)])

    def test_a_turned_box_grows_around_the_curve(self):
        nodes = [{"x": 0, "y": 0}, {"x": 100, "y": 40}]
        unturned = TableObject(
            x=50, y=60, width=20, height=20, rotation=90, data={"nodes": nodes}
        )
        path = self.create(
            x=50, y=60, width=20, height=20, rotation=90, data={"nodes": nodes}
        )
        self.assertEqual((path.width, path.height, path.rotation), (100, 40, 90))
        self.assertEqual(world_points(path), world_points(unturned))

    def test_a_curve_that_bulges_out_counts_not_its_nodes(self):
        # Both nodes lie in the box, the curve between them bows 37.5 px below it.
        nodes = [
            {"x": 0, "y": 10, "out": [0, 50]},
            {"x": 100, "y": 10, "in": [0, 50]},
        ]
        path = self.create(x=0, y=0, width=100, height=20, data={"nodes": nodes})
        self.assertEqual((path.width, path.height), (100, 47.5))

    def test_an_update_keeps_the_box_around_the_curve(self):
        path = self.create(x=0, y=0, width=200, height=100, data={"nodes": NODES})
        nodes = [*NODES, {"x": 300, "y": 50}]
        path, _carried = operations.update_object(
            self.table, path.pk, {"data": {"nodes": nodes}}
        )
        self.assertEqual((path.width, path.height), (300, 100))
        # A new size alone scales the nodes with the box, as the client's
        # resize does: the box needn't grow.
        path, _carried = operations.update_object(self.table, path.pk, {"width": 150})
        self.assertEqual((path.width, path.height), (150, 100))
        self.assertEqual(
            [node["x"] for node in path.data["nodes"]],
            [node["x"] / 2 for node in protocol.path_nodes(nodes)],
        )
        # With other data but no nodes as well.
        path, _carried = operations.update_object(
            self.table, path.pk, {"height": 50, "data": {"closed": False}}
        )
        self.assertEqual((path.width, path.height), (150, 50))
        self.assertEqual(path.data["nodes"][0]["y"], 25)
        # A move alone checks nothing.
        with mock.patch.object(protocol, "grown_path_box") as grown:
            operations.update_object(self.table, path.pk, {"x": 5, "y": 5})
        grown.assert_not_called()
