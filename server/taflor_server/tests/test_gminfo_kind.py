"""The bundled plugin gminfo declares the kind its server cleaners enforce (D17).

The server keeps its Python rules for GM info (``protocol.gminfo_data``,
``operations.gminfo_patch``, the consumer's GM-only create, the players'
view); the plugin's manifest declares the same kind (SPEC §7.7). These tests
hold the two together: sizes, layer, defaults and player fields, and a few
valid and invalid payloads that the cleaner and the ``dataSchema`` must judge
alike. GM info is the GM's alone, so the manifest grants players nothing.
"""

from django.test import SimpleTestCase

from taflor_server import bundled, fog, operations, permissions, protocol
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError

KIND = TableObject.KIND_GMINFO


def spec():
    return bundled.kinds()[KIND]


class GmInfoManifestTests(SimpleTestCase):
    def test_the_bundled_plugin_gminfo_brings_it_under_its_prefix(self):
        self.assertEqual(KIND, "gminfo:gminfo")
        self.assertEqual(spec()["plugin"], "gminfo")

    def test_its_box_and_layer_are_the_cleaners(self):
        kind = spec()
        defaults = protocol.CREATE_DEFAULTS[KIND]
        self.assertEqual(kind["layer"], defaults["layer"])
        self.assertEqual(kind["defaults"]["width"], defaults["width"])
        self.assertEqual(kind["defaults"]["height"], defaults["height"])
        # A fixed square of GMINFO_SIZE (operations.gminfo_patch, protocol.fixed_box).
        self.assertEqual(kind["minSize"], protocol.GMINFO_SIZE)
        self.assertEqual(kind["maxSize"], protocol.GMINFO_SIZE)
        self.assertIs(kind["fixedSize"], True)
        self.assertEqual(kind["unit"], "px")
        self.assertEqual(kind["defaults"]["data"], protocol.GMINFO_DEFAULTS)
        created = operations.gminfo_patch({"x": 100, "y": 50})
        self.assertEqual(
            (created["width"], created["height"], created["rotation"]),
            (kind["minSize"], kind["minSize"], 0),
        )
        self.assertEqual(created["data"], kind["defaults"]["data"])

    def test_it_lies_on_its_layer_and_no_battlemap_carries_or_fogs_it(self):
        kind = spec()
        self.assertEqual(kind["snap"], "none")
        self.assertIs(kind["carriedByMaps"], False)
        self.assertNotIn(KIND, protocol.METRIC_KINDS)
        with self.assertRaises(ProtocolError):
            operations.check_gminfo_fields({"layer": TableObject.LAYER_TOKENS})
        info = TableObject(kind=KIND, layer=TableObject.LAYER_OBJECTS, x=0, y=0)
        self.assertFalse(fog.is_fogged(None, info))

    def test_players_get_nothing_of_it(self):
        # The consumer lets only the GM create it, whatever the permissions say,
        # and players never see or change it, not even while editing everything.
        self.assertEqual(spec()["playerFields"], {"create": False, "update": []})
        self.assertNotIn(KIND, permissions.KINDS)
        self.assertNotIn(KIND, permissions.PROPERTIES)
        self.assertTrue(TableObject(kind=KIND, hidden=False).hidden_from_players)
        # The socket test test_gminfo.test_players_never_get_gm_info shows it on the
        # wire; gminfo_client.mjs (test_js_clients) ties the plugin's `gmOnly` to this.

    def test_its_data_schema_names_the_cleaners_choices(self):
        schema = bundled.data_validator(KIND).schema
        self.assertEqual(set(schema["properties"]), set(protocol.GMINFO_DEFAULTS))
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(
            tuple(schema["properties"]["icon"]["enum"]), protocol.GMINFO_ICONS
        )
        self.assertEqual(
            schema["properties"]["text"]["maxLength"], protocol.GMINFO_MAX_TEXT
        )


class GmInfoPayloadTests(SimpleTestCase):
    """The cleaner (``protocol.gminfo_data``) and the ``dataSchema`` agree."""

    VALID = (
        {},
        {"text": "# The vault\n\nThe key lies under the altar."},
        {"text": "ä" * protocol.GMINFO_MAX_TEXT},
        {"icon": "clue", "section": True},
        {"text": "", "icon": "danger", "section": False},
    )
    INVALID = (
        {"icon": "dragon"},
        {"icon": None},
        {"section": "yes"},
        {"section": 1},
        {"text": 42},
        {"text": "x" * (protocol.GMINFO_MAX_TEXT + 1)},
        {"secret": "players never see this"},
        {"text": "", "html": "<b>raw</b>"},
    )

    def test_both_take_the_valid_payloads(self):
        validator = bundled.data_validator(KIND)
        for data in self.VALID:
            with self.subTest(data=str(data)[:60]):
                protocol.gminfo_data(None, data)
                self.assertEqual(list(validator.iter_errors(data)), [])

    def test_both_refuse_the_invalid_payloads(self):
        validator = bundled.data_validator(KIND)
        for data in self.INVALID:
            with self.subTest(data=str(data)[:60]):
                with self.assertRaises(ProtocolError):
                    protocol.gminfo_data(None, data)
                self.assertNotEqual(list(validator.iter_errors(data)), [])
