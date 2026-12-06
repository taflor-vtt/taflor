"""The bundled plugin markers declares the kind its server cleaners enforce (D17).

The server keeps its Python rules for a marker (``protocol.marker_data``,
``protocol.marker_box``, ``operations.marker_patch``, ``may_edit_marker``);
the plugin's manifest declares the same kind (SPEC §7.7). These tests hold the
two together: layer, carry, defaults and player fields, and valid and invalid
payloads that the cleaner and the ``dataSchema`` must judge alike.
"""

from django.test import SimpleTestCase

from taflor_server import bundled, permissions, protocol
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError

KIND = TableObject.KIND_MARKER


def spec():
    return bundled.kinds()[KIND]


def validator():
    return bundled.data_validator(KIND)


class MarkerManifestTests(SimpleTestCase):
    def test_the_bundled_plugin_markers_brings_it_under_its_prefix(self):
        self.assertEqual(KIND, "markers:marker")
        self.assertEqual(spec()["plugin"], "markers")

    def test_its_box_and_layer_are_the_cleaners(self):
        kind = spec()
        defaults = protocol.CREATE_DEFAULTS[KIND]
        self.assertEqual(kind["layer"], defaults["layer"])
        self.assertEqual(kind["unit"], "px")
        self.assertEqual(
            (kind["defaults"]["width"], kind["defaults"]["height"]),
            (defaults["width"], defaults["height"]),
        )
        self.assertEqual(defaults["width"], protocol.MARKER_SIZE)
        # A position marker is MARKER_SIZE square and an effect MARKER_EFFECT_MIN to
        # MARKER_EFFECT_MAX (``marker_box``): sizes and snap that depend on the group,
        # which a manifest can't say. The client's def says them (markerSize.js).
        for field in ("minSize", "maxSize", "fixedSize", "snap"):
            with self.subTest(field=field):
                self.assertNotIn(field, kind)

    def test_its_default_data_is_a_new_markers(self):
        data = spec()["defaults"]["data"]
        made = protocol.marker_data({}, data)
        self.assertEqual(made, {"group": "position", "style": "markers:pin"})
        self.assertEqual(list(validator().iter_errors(made)), [])

    def test_a_battlemap_carries_it_keeping_its_size(self):
        # Like a measure: scaled with the grid, never rounded to cells
        # (``carry_tokens_on``: a marker is measured, a position marker kept upright).
        self.assertEqual(spec()["carriedByMaps"], {"keepsSize": True})
        self.assertNotIn(KIND, protocol.METRIC_KINDS)

    def test_everyone_places_markers_and_changes_their_own(self):
        fields = spec()["playerFields"]
        # Everyone at the table places markers, whatever the permissions say.
        self.assertIs(fields["create"], True)
        self.assertNotIn(KIND, permissions.KINDS)
        self.assertTrue(permissions.may_create({}, KIND))
        # Their creator moves, names and restyles them (``may_edit_marker``).
        self.assertEqual(tuple(fields["update"]), protocol.PLAYER_MARKER_FIELDS)

    def test_its_data_schema_names_the_cleaners_choices(self):
        schema = validator().schema
        self.assertEqual(set(schema["properties"]), {"group", "style", "navigation"})
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(
            set(schema["properties"]["group"]["enum"]), set(protocol.marker_styles())
        )


class MarkerPayloadTests(SimpleTestCase):
    """The cleaner (``protocol.marker_data`` of a new marker) and the ``dataSchema`` agree."""

    VALID = (
        {},
        {"group": "position"},
        {"group": "position", "style": "markers:pin"},
        {"group": "effect", "style": "markers:fire"},
        {"group": "effect"},
        {"style": "markers:banner"},
        {"navigation": True},
        {"group": "effect", "style": "markers:portal", "navigation": False},
    )
    INVALID = (
        {"group": "sea"},
        {"group": ""},
        {"group": 1},
        {"group": None},
        {"style": 7},
        {"style": None},
        {"style": ""},
        {"navigation": "yes"},
        {"navigation": 1},
        {"navigation": None},
        {"color": "#ff0000"},
        {"color_user_id": 2},
        {"group": "position", "html": "<b>pin</b>"},
    )

    def test_both_take_the_valid_payloads(self):
        schema = validator()
        for data in self.VALID:
            with self.subTest(data=data):
                protocol.marker_data({}, data)
                self.assertEqual(list(schema.iter_errors(data)), [])

    def test_both_refuse_the_invalid_payloads(self):
        schema = validator()
        for data in self.INVALID:
            with self.subTest(data=data):
                with self.assertRaises(ProtocolError):
                    protocol.marker_data({}, data)
                self.assertNotEqual(list(schema.iter_errors(data)), [])

    def test_the_server_alone_knows_the_styles(self):
        # The styles come from plugins (markers, and the core's sea styles), so the
        # schema takes any well-formed name; the cleaner takes only a style of the
        # marker's group.
        for data in (
            {"style": "no-such-style"},
            {"group": "effect", "style": "markers:pin"},
        ):
            with self.subTest(data=data):
                self.assertEqual(list(validator().iter_errors(data)), [])
                with self.assertRaises(ProtocolError):
                    protocol.marker_data({}, data)
        for group, styles in protocol.marker_styles().items():
            for style in styles:
                with self.subTest(group=group, style=style):
                    data = {"group": group, "style": style}
                    self.assertEqual(list(validator().iter_errors(data)), [])
                    self.assertEqual(protocol.marker_data({}, data), data)
