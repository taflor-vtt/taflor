"""The bundled plugin paths declares the kind its server cleaners enforce (D17).

The server keeps its Python rules for a path (``protocol.path_data``, the
table's permissions); the plugin's manifest declares the same kind (SPEC §7.7).
These tests hold the two together: box, layer, defaults and player fields, and
valid and invalid payloads that the cleaner and the ``dataSchema`` must judge
alike.
"""

from django.test import SimpleTestCase

from taflor_server import bundled, path_styles, permissions, protocol
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError

KIND = TableObject.KIND_PATH

NODES = [
    {"x": 0, "y": 0, "in": None, "out": [10, 0], "type": "smooth"},
    {"x": 100, "y": 50},
]


def spec():
    return bundled.kinds()[KIND]


def validator():
    return bundled.data_validator(KIND)


class PathManifestTests(SimpleTestCase):
    def test_the_bundled_plugin_paths_brings_it_under_its_prefix(self):
        self.assertEqual(KIND, "paths:path")
        self.assertEqual(spec()["plugin"], "paths")

    def test_its_box_and_layer_are_the_cleaners(self):
        kind = spec()
        defaults = protocol.CREATE_DEFAULTS[KIND]
        self.assertEqual(kind["layer"], defaults["layer"])
        self.assertEqual(kind["unit"], "px")
        self.assertEqual(
            (kind["defaults"]["width"], kind["defaults"]["height"]),
            (defaults["width"], defaults["height"]),
        )
        # Any size: the box follows the curve (no maximum, never fixed).
        self.assertNotIn("maxSize", kind)
        self.assertNotIn("fixedSize", kind)
        self.assertGreater(kind["minSize"], 0)

    def test_a_battlemap_carries_it_by_the_grid_and_keeps_its_size(self):
        kind = spec()
        self.assertEqual(kind["carriedByMaps"], {"keepsSize": True})
        self.assertIn(KIND, protocol.METRIC_KINDS)
        self.assertEqual(kind["snap"], "cell")

    def test_players_create_paths_and_change_what_the_permissions_guard(self):
        fields = spec()["playerFields"]
        # Players create paths only when the GM allows it (off by default).
        self.assertIs(fields["create"], False)
        self.assertIn(KIND, permissions.KINDS)
        self.assertIs(permissions.DEFAULTS[KIND]["create"], False)
        # They move and turn what they control and change what the switches
        # allow: every data key a switch guards, and the name (the label).
        guarded = {
            key if key == permissions.NAME else f"data.{key}"
            for keys in permissions.PROPERTIES[KIND].values()
            for key in keys
        }
        self.assertEqual(
            {f"data.{key}" for key in protocol.PATH_DATA_KEYS} | {"name"}, guarded
        )
        self.assertEqual(set(fields["update"]), {*protocol.TRANSFORM_FIELDS, *guarded})
        self.assertEqual(
            set(protocol.PLAYER_PATH_FIELDS) - set(protocol.TRANSFORM_FIELDS),
            {"name", "data"},
        )

    def test_its_data_schema_names_the_cleaners_keys_and_limits(self):
        schema = validator().schema
        properties = schema["properties"]
        self.assertEqual(set(properties), set(protocol.PATH_DATA_KEYS))
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(schema["required"], ["nodes"])
        nodes = properties["nodes"]
        self.assertEqual(
            (nodes["minItems"], nodes["maxItems"]),
            (protocol.PATH_MIN_NODES, protocol.PATH_MAX_NODES),
        )
        self.assertEqual(
            set(nodes["items"]["properties"]), set(protocol.PATH_NODE_KEYS)
        )
        self.assertEqual(
            nodes["items"]["properties"]["type"]["enum"],
            list(protocol.PATH_NODE_TYPES),
        )
        self.assertEqual(
            properties["label_side"]["enum"], list(protocol.PATH_LABEL_SIDES)
        )
        for field, (low, high) in protocol.PATH_RANGES.items():
            with self.subTest(field=field):
                self.assertEqual(
                    (properties[field]["minimum"], properties[field]["maximum"]),
                    (low, high),
                )
        coordinate = schema["$defs"]["coordinate"]
        self.assertEqual(coordinate["maximum"], protocol.MAX_COORDINATE)


class PathPayloadTests(SimpleTestCase):
    """The cleaner (``protocol.path_data`` of a new path) and the ``dataSchema`` agree."""

    VALID = (
        {"nodes": NODES},
        {"nodes": NODES, "closed": True},
        {"nodes": [{"x": 1.5, "y": -2}, {"x": 3, "y": 4, "in": [1, 1], "out": None}]},
        {"nodes": [{"x": 0, "y": 0}] * protocol.PATH_MAX_NODES},
        {"nodes": NODES, "style": "paths:solid", "color": "#1A2b3c", "width": 80},
        {"nodes": NODES, "spacing": 0.25, "opacity": 0.1, "motion_speed": 4},
        {"nodes": NODES, "start": "none", "end": "none", "motion": "own"},
        {"nodes": NODES, "label": "Old road", "label_side": "below"},
        # The cleaner cuts a long label; the schema takes it.
        {"nodes": NODES, "label": "x" * 500},
        {"nodes": [{"x": 1_000_000, "y": -1_000_000}, {"x": 0, "y": 0}]},
    )
    INVALID = (
        {},
        {"style": "paths:solid"},
        {"nodes": []},
        {"nodes": [NODES[0]]},
        {"nodes": [{"x": 0, "y": 0}] * (protocol.PATH_MAX_NODES + 1)},
        {"nodes": "a line"},
        {"nodes": [{"x": 0}, {"x": 1, "y": 1}]},
        {"nodes": [{"x": "0", "y": 0}, {"x": 1, "y": 1}]},
        {"nodes": [{"x": True, "y": 0}, {"x": 1, "y": 1}]},
        {"nodes": [{"x": 1_000_001, "y": 0}, {"x": 1, "y": 1}]},
        {"nodes": [{"x": 0, "y": 0, "z": 1}, {"x": 1, "y": 1}]},
        {"nodes": [{"x": 0, "y": 0, "in": [1]}, {"x": 1, "y": 1}]},
        {"nodes": [{"x": 0, "y": 0, "out": [1, "2"]}, {"x": 1, "y": 1}]},
        {"nodes": [{"x": 0, "y": 0, "type": "round"}, {"x": 1, "y": 1}]},
        {"nodes": [{"x": 0, "y": 0, "type": None}, {"x": 1, "y": 1}]},
        {"nodes": NODES, "closed": "yes"},
        {"nodes": NODES, "animate": True},
        {"nodes": NODES, "color": "red"},
        {"nodes": NODES, "color": "#12345"},
        {"nodes": NODES, "width": 0.5},
        {"nodes": NODES, "width": 81},
        {"nodes": NODES, "width": "6"},
        {"nodes": NODES, "spacing": 5},
        {"nodes": NODES, "opacity": 0},
        {"nodes": NODES, "motion_speed": 0.1},
        {"nodes": NODES, "label": 7},
        {"nodes": NODES, "label_side": "left"},
        {"nodes": NODES, "style": 3},
        {"nodes": NODES, "style": ""},
        {"nodes": NODES, "colour": "#123456"},
        {"nodes": NODES, "html": "<b>x</b>"},
    )

    def test_both_take_the_valid_payloads(self):
        schema = validator()
        for data in self.VALID:
            with self.subTest(data=str(data)[:80]):
                protocol.path_data(None, data)
                self.assertEqual(list(schema.iter_errors(data)), [])

    def test_both_refuse_the_invalid_payloads(self):
        schema = validator()
        for data in self.INVALID:
            with self.subTest(data=str(data)[:80]):
                with self.assertRaises(ProtocolError):
                    protocol.path_data(None, data)
                self.assertNotEqual(list(schema.iter_errors(data)), [])

    def test_the_server_alone_knows_the_styles_motions_and_markers(self):
        # They come from plugins (paths, sea-pack, ...), so the schema takes any
        # well-formed id; the cleaner takes only the ids it knows.
        for field, known in (
            ("style", path_styles.path_styles()),
            ("motion", path_styles.path_motions()),
            ("start", path_styles.path_markers()),
            ("end", path_styles.path_markers()),
        ):
            with self.subTest(field=field):
                data = {"nodes": NODES, field: "no-such-id"}
                self.assertNotIn("no-such-id", known)
                self.assertEqual(list(validator().iter_errors(data)), [])
                with self.assertRaises(ProtocolError):
                    protocol.path_data(None, data)
                for name in known:
                    self.assertEqual(
                        list(validator().iter_errors({"nodes": NODES, field: name})),
                        [],
                    )
