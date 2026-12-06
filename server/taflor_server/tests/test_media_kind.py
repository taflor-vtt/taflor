"""The bundled plugin media declares the kinds its server rules enforce (D17).

The server keeps its Python rules for audio and video: they come from uploads
alone (``operations.create_file_object``, which checks the file's type, its
bytes and its size), start at ``operations.DEFAULT_SIZES`` with
``protocol.default_playback``, and ``protocol.clean_playback`` checks and
stamps their playback. The plugin's manifest declares the same kinds (SPEC
§7.7). These tests hold the two together: box, layer, defaults and player
fields, and payloads the cleaner and the ``dataSchema`` must judge alike.
"""

from django.test import SimpleTestCase

from taflor_server import bundled, data_policies, operations, permissions, protocol
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.uploads import MEDIA_EXTENSIONS

KINDS = (TableObject.KIND_AUDIO, TableObject.KIND_VIDEO)


def spec(kind):
    return bundled.kinds()[kind]


class MediaManifestTests(SimpleTestCase):
    def test_the_bundled_plugin_media_brings_both_under_its_prefix(self):
        self.assertEqual(KINDS, ("media:audio", "media:video"))
        for kind in KINDS:
            self.assertEqual(spec(kind)["plugin"], "media")

    def test_every_media_upload_makes_one_of_them(self):
        made = {
            f"media:{content_type.split('/')[0]}" for content_type in MEDIA_EXTENSIONS
        }
        self.assertEqual(made, set(KINDS))

    def test_their_box_and_layer_are_the_uploads(self):
        default_layer = TableObject._meta.get_field("layer").default
        playback = protocol.default_playback()
        del playback["updated_at"]
        for kind in KINDS:
            with self.subTest(kind=kind):
                declared = spec(kind)
                self.assertEqual(declared["layer"], default_layer)
                self.assertEqual(declared["unit"], "px")
                self.assertEqual(
                    (declared["defaults"]["width"], declared["defaults"]["height"]),
                    operations.DEFAULT_SIZES[kind],
                )
                # The server stamps updated_at with its own clock.
                self.assertEqual(declared["defaults"]["data"], {"playback": playback})
        self.assertEqual(spec(TableObject.KIND_AUDIO)["minSize"], 64)

    def test_they_snap_but_no_battlemap_carries_them(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                self.assertEqual(spec(kind)["snap"], "cell")
                self.assertIs(spec(kind)["carriedByMaps"], False)
                self.assertNotIn(kind, protocol.METRIC_KINDS)

    def test_players_only_move_what_they_control(self):
        # Nobody creates them with object.create; players move and turn what
        # they control, the playback stays the GM's.
        for kind in KINDS:
            with self.subTest(kind=kind):
                self.assertFalse(protocol.kind_creatable(kind))
                self.assertNotIn(kind, permissions.KINDS)
                fields = spec(kind)["playerFields"]
                self.assertEqual(fields["create"], False)
                self.assertEqual(tuple(fields["update"]), protocol.PLAYER_FIELDS)

    def test_its_data_schema_names_the_keys_the_server_takes(self):
        schema = bundled.data_validator(TableObject.KIND_AUDIO).schema
        self.assertIs(schema["additionalProperties"], False)
        for kind in KINDS:
            with self.subTest(kind=kind):
                keys = {
                    policy.key
                    for policy in data_policies.CORE_POLICIES
                    if policy.kind == kind
                }
                self.assertEqual(set(schema["properties"]), keys)
                self.assertEqual(
                    bundled.data_validator(kind).schema, schema, "one schema"
                )
        playback = schema["properties"]["playback"]
        self.assertEqual(
            set(playback["properties"]),
            {*protocol.PLAYBACK_FLAGS, "volume", "position", "updated_at"},
        )
        self.assertEqual(
            playback["properties"]["position"]["maximum"], protocol.MAX_MEDIA_SECONDS
        )


class MediaPayloadTests(SimpleTestCase):
    """The cleaner (``protocol.clean_playback``) and the ``dataSchema`` agree."""

    VALID = (
        {},
        {"playing": True},
        {"playing": False, "loop": True, "volume": 0, "position": 0},
        {"volume": 1, "position": protocol.MAX_MEDIA_SECONDS, "updated_at": 5},
        {"volume": 0.5, "position": 12.25},
    )
    INVALID = (
        None,
        [],
        "play",
        {"speed": 2},
        {"playing": 1},
        {"loop": "yes"},
        {"volume": "1"},
        {"volume": True},
        {"volume": 1.5},
        {"volume": -0.1},
        {"position": -1},
        {"position": protocol.MAX_MEDIA_SECONDS + 1},
    )

    def test_both_take_the_valid_playbacks(self):
        validator = bundled.data_validator(TableObject.KIND_AUDIO)
        for playback in self.VALID:
            with self.subTest(playback=playback):
                cleaned = protocol.clean_playback(playback)
                self.assertIsInstance(cleaned["updated_at"], int)
                self.assertEqual(
                    list(validator.iter_errors({"playback": playback})), []
                )

    def test_both_refuse_the_invalid_playbacks(self):
        validator = bundled.data_validator(TableObject.KIND_AUDIO)
        for playback in self.INVALID:
            with self.subTest(playback=playback):
                with self.assertRaises(ProtocolError):
                    protocol.clean_playback(playback)
                self.assertNotEqual(
                    list(validator.iter_errors({"playback": playback})), []
                )

    def test_a_key_without_a_policy_is_refused_by_both(self):
        validator = bundled.data_validator(TableObject.KIND_VIDEO)
        self.assertNotEqual(list(validator.iter_errors({"speed": 2})), [])
        self.assertNotIn(
            "speed",
            {
                policy.key
                for policy in data_policies.CORE_POLICIES
                if policy.kind == "media:video"
            },
        )
