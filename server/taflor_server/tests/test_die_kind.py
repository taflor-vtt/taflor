"""The bundled plugin dice declares the kind its server cleaners enforce (D17).

The server keeps its Python rules for a placed die (``protocol.die_data``,
``operations.die_patch``, ``die.set``/``die.roll``, the table's permissions);
the plugin's manifest declares the same kind (SPEC §7.7). These tests hold the
two together: box, layer, defaults and player fields, and valid and invalid
payloads that the cleaner and the ``dataSchema`` must judge alike.
"""

from django.test import SimpleTestCase

from taflor_server import bundled, dice, permissions, protocol
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError

KIND = TableObject.KIND_DIE


def spec():
    return bundled.kinds()[KIND]


def validator():
    return bundled.data_validator(KIND)


class DieManifestTests(SimpleTestCase):
    def test_the_bundled_plugin_dice_brings_it_under_its_prefix(self):
        self.assertEqual(KIND, "dice:die")
        self.assertEqual(spec()["plugin"], "dice")

    def test_its_box_and_layer_are_the_cleaners(self):
        kind = spec()
        defaults = protocol.CREATE_DEFAULTS[KIND]
        self.assertEqual(kind["layer"], defaults["layer"])
        self.assertEqual(kind["unit"], "px")
        self.assertEqual(kind["defaults"]["width"], protocol.DIE_SIZE)
        self.assertEqual(kind["defaults"]["height"], protocol.DIE_SIZE)
        self.assertEqual(
            (defaults["width"], defaults["height"]),
            (protocol.DIE_SIZE, protocol.DIE_SIZE),
        )
        # Any size above the client's least (no maximum, never fixed).
        self.assertNotIn("maxSize", kind)
        self.assertNotIn("fixedSize", kind)
        self.assertGreater(kind["minSize"], 0)

    def test_its_default_data_is_a_new_dies(self):
        data = spec()["defaults"]["data"]
        self.assertEqual(data, {"sides": protocol.DIE_DEFAULT_SIDES})
        made = protocol.die_data(None, data)
        self.assertEqual(
            made,
            {
                "sides": protocol.DIE_DEFAULT_SIDES,
                "value": protocol.DIE_DEFAULT_SIDES,
                "skin": dice.DEFAULT_SKIN,
            },
        )
        self.assertEqual(list(validator().iter_errors(made)), [])

    def test_no_battlemap_carries_it_and_it_snaps_like_a_token(self):
        kind = spec()
        self.assertIs(kind["carriedByMaps"], False)
        self.assertEqual(kind["snap"], "cell")
        self.assertNotIn(KIND, protocol.METRIC_KINDS)

    def test_players_create_dice_and_change_what_the_permissions_guard(self):
        fields = spec()["playerFields"]
        # Players create dice as the table allows (on by default).
        self.assertIs(fields["create"], True)
        self.assertIn(KIND, permissions.KINDS)
        self.assertIs(permissions.DEFAULTS[KIND]["create"], True)
        # They move and turn what they control, and set its value and skin as the
        # switches allow (the value through die.set and die.roll too); its type
        # and name stay the GM's.
        guarded = {
            f"data.{key}"
            for keys in permissions.PROPERTIES[KIND].values()
            for key in keys
        }
        self.assertEqual(guarded, {"data.value", "data.skin"})
        self.assertEqual(set(fields["update"]), {*protocol.TRANSFORM_FIELDS, *guarded})
        self.assertEqual(
            set(protocol.PLAYER_DIE_FIELDS) - set(protocol.TRANSFORM_FIELDS),
            {"name", "data"},
        )

    def test_its_data_schema_names_the_cleaners_choices(self):
        schema = validator().schema
        self.assertEqual(set(schema["properties"]), set(protocol.DIE_KEYS))
        self.assertIs(schema["additionalProperties"], False)
        self.assertEqual(
            tuple(schema["properties"]["sides"]["enum"]), protocol.DIE_SIDES
        )
        self.assertEqual(
            schema["properties"]["value"]["maximum"], max(protocol.DIE_SIDES)
        )


class DiePayloadTests(SimpleTestCase):
    """The cleaner (``protocol.die_data`` of a new die) and the ``dataSchema`` agree."""

    VALID = (
        {},
        {"sides": 20},
        {"sides": 20, "value": 17},
        {"sides": 4, "value": 4},
        {"sides": 10, "value": 10},
        {"value": 3},
        {"value": 6},
        {"skin": dice.DEFAULT_SKIN},
        {"sides": 12, "value": 1, "skin": "sea-pack:seaglass"},
    )
    INVALID = (
        {"sides": 7},
        {"sides": "6"},
        {"sides": True},
        {"sides": None},
        {"value": 0},
        {"value": -1},
        # Without sides a new die is a d6.
        {"value": 7},
        {"sides": 4, "value": 5},
        {"sides": 8, "value": 9},
        {"sides": 12, "value": 13},
        {"sides": 20, "value": 21},
        {"value": 2.5},
        {"value": "3"},
        {"value": True},
        {"value": None},
        {"skin": 42},
        {"skin": ""},
        {"skin": "Not a skin!"},
        {"color": "red"},
        {"sides": 6, "html": "<b>6</b>"},
    )

    def test_both_take_the_valid_payloads(self):
        schema = validator()
        for data in self.VALID:
            with self.subTest(data=data):
                protocol.die_data(None, data)
                self.assertEqual(list(schema.iter_errors(data)), [])

    def test_both_refuse_the_invalid_payloads(self):
        schema = validator()
        for data in self.INVALID:
            with self.subTest(data=data):
                with self.assertRaises(ProtocolError):
                    protocol.die_data(None, data)
                self.assertNotEqual(list(schema.iter_errors(data)), [])

    def test_the_server_alone_knows_the_skins(self):
        # The skins come from plugins (dice-skins and others), so the schema takes any
        # well-formed name; the cleaner takes only the skins it knows.
        name = "no-such-skin"
        self.assertNotIn(name, dice.SKINS)
        self.assertEqual(list(validator().iter_errors({"skin": name})), [])
        with self.assertRaises(ProtocolError):
            protocol.die_data(None, {"skin": name})
        for name in dice.SKINS:
            with self.subTest(skin=name):
                self.assertEqual(list(validator().iter_errors({"skin": name})), [])
