"""Table settings: name, table cloth, battlemap defaults, start view and grid
measurement."""

from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from taflor_protocol import validator

from taflor_server import protocol, table_settings
from taflor_server.models import Table, TableObject
from taflor_server.permissions import DEFAULTS as PERMISSION_DEFAULTS
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import (
    IN_MEMORY_LAYERS,
    create_table_world,
    image_bytes,
    stored_table_files,
)

# The keys of a table.update patch, and one it doesn't know.
TOP_LEVEL = {"name", "settings", "campaign"}
DEFAULTS = {"size": 64, "color": "#000000", "opacity": 0.4, "unit": "m", "amount": 1}
PATTERN = {
    "enabled": False,
    "key": "cloth-patterns:linen",
    "color": None,
    "opacity": 0.3,
    "scale": 1.0,
}

CLIENT_MESSAGE = validator("protocol/v3/client-message.json")
SERVER_MESSAGE = validator("protocol/v3/server-message.json")


class TableDictTests(TestCase):
    def setUp(self):
        create_table_world(self)

    def test_broken_stored_start_view_reads_as_none(self):
        for stored in ({"x": 1, "y": 2}, {"x": 1, "y": 2, "scale": 99}, [1, 2, 3]):
            with self.subTest(stored=stored):
                self.table.start_view = stored
                self.assertIsNone(self.table.as_dict()["settings"]["start_view"])

    def test_broken_stored_defaults_fall_back(self):
        # New tables have complete defaults.
        self.assertEqual(
            self.table.as_dict(),
            {
                "id": self.table.pk,
                "name": self.table.name,
                "settings": {
                    "background_color": "#1b1d22",
                    "cloth_image_url": None,
                    "pattern": PATTERN,
                    "grid_defaults": DEFAULTS,
                    "start_view": None,
                    "effect": {"kind": "none", "layer": "below", "intensity": 0.6},
                    "player_permissions": PERMISSION_DEFAULTS,
                    "cursors": True,
                    # A new table set none of its pattern.
                    "unset": [f"pattern.{key}" for key in PATTERN],
                },
                "ext": {},
            },
        )

        self.table.settings = {
            "grid_defaults": {"size": 2, "color": "red", "unit": "ft", "amount": 5}
        }
        self.assertEqual(
            table_settings.grid_defaults(self.table),
            {**DEFAULTS, "unit": "ft", "amount": 5},
        )


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TableClothViewTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:cloth", kwargs={"pk": self.table.pk})
        self.client.force_login(self.gm)

    def image(self, name="cloth.png"):
        return SimpleUploadedFile(name, image_bytes((64, 32)), "image/png")

    def test_gm_sets_replaces_and_clears_the_cloth(self):
        before = stored_table_files()
        response = self.client.post(self.url, {"file": self.image()})
        self.assertEqual(response.status_code, 200)
        self.table.refresh_from_db()
        first = self.table.cloth_image.name
        self.assertTrue(first.startswith(f"table/{self.table.pk}/cloth-"))
        self.assertEqual(response.json(), self.table.as_dict())
        self.assertTrue(response.json()["settings"]["cloth_image_url"].endswith(".png"))

        self.client.post(self.url, {"file": self.image("other.png")})
        self.table.refresh_from_db()
        self.assertNotEqual(self.table.cloth_image.name, first)
        # The old file is gone.
        self.assertEqual(len(stored_table_files() - before), 1)

        response = self.client.post(self.url, {"clear": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["settings"]["cloth_image_url"])
        self.table.refresh_from_db()
        self.assertFalse(self.table.cloth_image)
        self.assertEqual(stored_table_files(), before)

        # The table page names the cloth endpoint.
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )
        self.assertEqual(
            response.context["config"]["host"]["files"]["clothUrl"], self.url
        )

    def test_bad_files_are_refused(self):
        for data in (
            {},
            {"file": SimpleUploadedFile("a.mp3", b"ID3" + bytes(64), "audio/mpeg")},
            {"file": SimpleUploadedFile("broken.png", b"not a png", "image/png")},
        ):
            with self.subTest(data=data):
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        # Only the GM sets the cloth.
        for user in (self.player, self.stranger):
            with self.subTest(user=user):
                self.client.force_login(user)
                response = self.client.post(self.url, {"file": self.image()})
                self.assertEqual(response.status_code, 403)
        self.table.refresh_from_db()
        self.assertFalse(self.table.cloth_image)

    @override_settings(TABLE_MAX_UPLOAD_MB=0)
    def test_size_limit(self):
        response = self.client.post(self.url, {"file": self.image()})
        self.assertEqual(response.status_code, 413)


class TableSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        return socket, state

    def refreshed(self):
        return Table.objects.get(pk=self.table.pk)


class TableUpdateTests(TableSocketTests):
    def test_state_carries_the_table_settings(self):
        _socket, state = self.join(self.player)
        self.assertEqual(state["table"]["settings"]["grid_defaults"], DEFAULTS)
        self.assertEqual(state["table"]["settings"]["pattern"], PATTERN)
        self.assertIsNone(state["table"]["settings"]["cloth_image_url"])

    def test_gm_saves_and_clears_the_start_view(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        gm.send_json_to(
            {
                "type": "table.update",
                "patch": {
                    "name": "  Crypt  ",
                    "settings": {
                        "background_color": "#AABBCC",
                        "pattern": {
                            "enabled": True,
                            "key": "cloth-patterns:hex",
                            "opacity": 0.456,
                        },
                        "grid_defaults": {"size": 50, "unit": "ft", "amount": 5.5551},
                    },
                },
            }
        )
        expected = {
            "id": self.table.pk,
            "name": "Crypt",
            "settings": {
                "background_color": "#aabbcc",
                "cloth_image_url": None,
                "pattern": {
                    **PATTERN,
                    "enabled": True,
                    "key": "cloth-patterns:hex",
                    "opacity": 0.46,
                },
                "grid_defaults": {**DEFAULTS, "size": 50, "unit": "ft", "amount": 5.56},
                "start_view": None,
                "effect": {"kind": "none", "layer": "below", "intensity": 0.6},
                "player_permissions": PERMISSION_DEFAULTS,
                "cursors": True,
                # Only the keys the GM sent are set.
                "unset": ["pattern.color", "pattern.scale"],
            },
            "ext": {},
        }
        for socket in (gm, player):
            self.assertEqual(
                socket.receive_json_from(),
                {"type": "table.updated", "table": expected},
            )
        table = self.refreshed()
        self.assertEqual(table.as_dict(), expected)

        # Partial grid defaults are merged over the stored ones.
        gm.send_json_to(
            {
                "type": "table.update",
                "patch": {"settings": {"grid_defaults": {"opacity": 0.8}}},
            }
        )
        message = gm.receive_json_from()
        self.assertEqual(
            message["table"]["settings"]["grid_defaults"],
            {**DEFAULTS, "size": 50, "unit": "ft", "amount": 5.56, "opacity": 0.8},
        )
        player.receive_json_from()

        # The start view.
        view = {"x": -120.456, "y": 300.004, "scale": 1.234567}
        gm.send_json_to(
            {"type": "table.update", "patch": {"settings": {"start_view": view}}}
        )
        saved = {"x": -120.46, "y": 300.0, "scale": 1.2346}
        for socket in (gm, player):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "table.updated")
            self.assertEqual(message["table"]["settings"]["start_view"], saved)
        self.assertEqual((self.refreshed()).start_view, saved)

        # Players who join later start there.
        late, state = self.join(self.player)
        self.assertEqual(state["table"]["settings"]["start_view"], saved)

        gm.send_json_to(
            {"type": "table.update", "patch": {"settings": {"start_view": None}}}
        )
        for socket in (gm, player, late):
            message = socket.receive_json_from()
            self.assertIsNone(message["table"]["settings"]["start_view"])
        self.assertIsNone((self.refreshed()).start_view)

    def test_players_may_not_save_a_start_view(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        player.send_json_to(
            {
                "type": "table.update",
                "patch": {"settings": {"start_view": {"x": 0, "y": 0, "scale": 1}}},
            }
        )
        self.assertEqual(
            player.receive_json_from(),
            {
                "type": "error",
                "code": "role.denied",
                "message": "only the game master may do this",
            },
        )
        self.assertTrue(gm.receive_nothing())
        self.assertIsNone((self.refreshed()).start_view)

    def test_players_may_not_update_the_table(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        player.send_json_to({"type": "table.update", "patch": {"name": "Mine"}})
        self.assertEqual(
            player.receive_json_from(),
            {
                "type": "error",
                "code": "role.denied",
                "message": "only the game master may do this",
            },
        )
        self.assertTrue(gm.receive_nothing())
        self.assertEqual((self.refreshed()).name, self.table.name)

        # The GM's invalid patches are refused.
        for patch, error in (
            (None, "patch must be a non-empty object"),
            ({}, "patch must be a non-empty object"),
            ({"campaign": 3}, "unknown field campaign"),
            ({"name": "   "}, "name must not be empty"),
            ({"name": 5}, "name must not be empty"),
            # The settings sit in ``settings``; the cloth image is uploaded.
            (
                {"name": "Crypt", "background_color": "#000000"},
                "unknown field background_color",
            ),
            ({"name": "Crypt", "settings": {}}, "settings must be a non-empty object"),
            ({"settings": None}, "settings must be a non-empty object"),
            (
                {"settings": {"cloth_image_url": "/x.png"}},
                "cloth_image_url is read-only",
            ),
            (
                {"background_color": "red"},
                "background_color must be a colour like #1a2b3c",
            ),
            ({"cloth_mode": "tile"}, "unknown field cloth_mode"),
            ({"pattern": "hex"}, "pattern must be an object"),
            ({"pattern": {"key": "plaid"}}, "unknown pattern"),
            ({"pattern": {"enabled": 1}}, "enabled must be a boolean"),
            ({"pattern": {"color": "red"}}, "color must be a colour like #1a2b3c"),
            ({"pattern": {"opacity": 1.2}}, "opacity is out of range"),
            ({"pattern": {"scale": 0.1}}, "scale is out of range"),
            ({"pattern": {"scale": "2"}}, "scale must be a number"),
            ({"pattern": {"tint": 1}}, "unknown field tint"),
            ({"grid_defaults": []}, "grid_defaults must be an object"),
            ({"grid_defaults": {"size": 4}}, "size is out of range"),
            ({"grid_defaults": {"size": "64"}}, "size must be a number"),
            ({"grid_defaults": {"opacity": 1.5}}, "opacity is out of range"),
            (
                {"grid_defaults": {"color": "#12345"}},
                "color must be a colour like #1a2b3c",
            ),
            ({"grid_defaults": {"unit": "yd"}}, "unit must be m, km, ft or mi"),
            ({"grid_defaults": {"unit": ["m"]}}, "unit must be m, km, ft or mi"),
            ({"grid_defaults": {"amount": 0}}, "amount is out of range"),
            ({"grid_defaults": {"amount": 0.001}}, "amount is out of range"),
            ({"grid_defaults": {"amount": 1001}}, "amount is out of range"),
            ({"grid_defaults": {"offsetX": 3}}, "unknown field offsetX"),
            (
                {"start_view": {"x": 0, "y": 0}},
                "start_view must be an object with x, y and scale",
            ),
            (
                {"start_view": {"x": 0, "y": 0, "scale": 1, "rotation": 0}},
                "start_view must be an object with x, y and scale",
            ),
            (
                {"start_view": [0, 0, 1]},
                "start_view must be an object with x, y and scale",
            ),
            ({"start_view": {"x": "0", "y": 0, "scale": 1}}, "x must be a number"),
            ({"start_view": {"x": 0, "y": True, "scale": 1}}, "y must be a number"),
            ({"start_view": {"x": 2e6, "y": 0, "scale": 1}}, "x is out of range"),
            ({"start_view": {"x": 0, "y": 0, "scale": 0.05}}, "scale is out of range"),
            ({"start_view": {"x": 0, "y": 0, "scale": 7}}, "scale is out of range"),
        ):
            with self.subTest(patch=patch):
                # The rest are settings.
                if isinstance(patch, dict) and patch and not patch.keys() & TOP_LEVEL:
                    patch = {"settings": patch}
                gm.send_json_to({"type": "table.update", "patch": patch})
                self.assertEqual(
                    gm.receive_json_from(),
                    {"type": "error", "code": "payload.invalid", "message": error},
                )
        table = self.refreshed()
        self.assertEqual(table.as_dict()["settings"]["grid_defaults"], DEFAULTS)
        self.assertIsNone(table.start_view)

    def test_the_default_pattern_chosen_on_purpose_is_sent(self):
        # Set to the values it read already, the pattern changes nobody's
        # cloth, yet its keys leave ``unset``: a skin's pattern no longer
        # applies, and everyone is told.
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        default = {"enabled": False, "key": "cloth-patterns:linen"}
        gm.send_json_to(
            {"type": "table.update", "patch": {"settings": {"pattern": default}}}
        )
        for socket in (gm, player):
            with self.subTest(socket=socket):
                settings = socket.receive_json_from()["table"]["settings"]
                self.assertEqual(settings["pattern"], PATTERN)
                self.assertEqual(
                    settings["unset"],
                    ["pattern.color", "pattern.opacity", "pattern.scale"],
                )
        self.assertEqual(self.refreshed().settings["pattern"], default)

    def test_grid_measurement_is_validated(self):
        def create_map():
            return TableObject.objects.create(
                table=self.table,
                kind="map",
                layer="map",
                width=500,
                height=500,
                data={"grid": {"enabled": True, "size": 50}},
            )

        battlemap = create_map()
        gm, _ = self.join(self.gm)

        def update(grid):
            gm.send_json_to(
                {
                    "type": "object.update",
                    "id": str(battlemap.pk),
                    "patch": {"data": {"grid": {"enabled": True, "size": 50, **grid}}},
                }
            )
            return gm.receive_json_from()

        for unit in protocol.GRID_UNITS:
            grid = update({"unit": unit, "amount": 1000})["object"]["data"]["grid"]
            self.assertEqual((grid["unit"], grid["amount"]), (unit, 1000))
        message = update({"unit": "ft", "amount": 2.505})
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(
            (
                message["object"]["data"]["grid"]["unit"],
                message["object"]["data"]["grid"]["amount"],
            ),
            ("ft", 2.5),
        )
        for grid, error in (
            ({"unit": "yd"}, "unit must be m, km, ft or mi"),
            ({"amount": -1}, "amount is out of range"),
            ({"amount": "5"}, "amount must be a number"),
            ({"amount": True}, "amount must be a number"),
            ({"snap": "no"}, "snap must be a boolean"),
            ({"snap": 0}, "snap must be a boolean"),
            ({"snap": None}, "snap must be a boolean"),
        ):
            with self.subTest(grid=grid):
                message = update(grid)
                self.assertEqual(
                    (message["type"], message["message"]), ("error", error)
                )

    def test_grid_snapping_is_a_boolean(self):
        def create_map():
            return TableObject.objects.create(
                table=self.table,
                kind="map",
                layer="map",
                width=500,
                height=500,
                data={"grid": {"enabled": True, "size": 50}},
            )

        battlemap = create_map()
        gm, _ = self.join(self.gm)
        for snap in (False, True):
            with self.subTest(snap=snap):
                gm.send_json_to(
                    {
                        "type": "object.update",
                        "id": str(battlemap.pk),
                        "patch": {
                            "data": {
                                "grid": {"enabled": True, "size": 50, "snap": snap}
                            }
                        },
                    }
                )
                message = gm.receive_json_from()
                self.assertEqual(message["type"], "object.upserted")
                self.assertIs(message["object"]["data"]["grid"]["snap"], snap)
                battlemap.refresh_from_db()
                self.assertIs(battlemap.data["grid"]["snap"], snap)


class TableSettingsScenarioTests(TableSocketTests):
    """The steps of the conformance scenario ``core/table-settings.yaml``,
    every message checked against the schemas. The conformance runner
    (``test_conformance``) plays the scenario itself; this test also checks
    what the table saved."""

    def test_gm_changes_the_settings_a_player_may_not(self):
        gm, _ = self.join(self.gm)
        alice, _ = self.join(self.player)
        send = {
            "type": "table.update",
            "patch": {
                "name": "Crypt",
                "settings": {
                    "background_color": "#102030",
                    "pattern": {"enabled": True},
                },
            },
        }
        CLIENT_MESSAGE.validate(send)
        gm.send_json_to(send)
        for socket in (gm, alice):
            message = socket.receive_json_from()
            SERVER_MESSAGE.validate(message)
            self.assertEqual(message["type"], "table.updated")
            table = message["table"]
            self.assertEqual(table["name"], "Crypt")
            self.assertEqual(table["settings"]["background_color"], "#102030")
            self.assertIs(table["settings"]["pattern"]["enabled"], True)
            self.assertIn("key", table["settings"]["pattern"])
            self.assertIn("cursors", table["settings"])

        send = {"type": "table.update", "patch": {"settings": {"cursors": False}}}
        CLIENT_MESSAGE.validate(send)
        alice.send_json_to(send)
        error = alice.receive_json_from()
        SERVER_MESSAGE.validate(error)
        self.assertEqual(error["code"], "role.denied")
        self.assertTrue(gm.receive_nothing())
        self.assertTrue(alice.receive_nothing())
        self.assertIs(table_settings.cursors_enabled(self.refreshed()), True)


class TableExtTests(TableSocketTests):
    """``table.ext``: what a plugin keeps on the table (SPEC §7.11)."""

    def send(self, socket, plugin="fog-tools", value=None, **extra):
        message = {"type": "table.ext", "plugin": plugin, "value": value, **extra}
        socket.send_json_to(message)
        return socket.receive_json_from()

    def test_players_are_refused(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        error = self.send(player, value={"a": 1})
        self.assertEqual(error["code"], "role.denied")
        self.assertTrue(gm.receive_nothing())

    def test_a_plugin_the_game_has_not_enabled_is_refused(self):
        # Until the plugin loader (M2) no game enables a plugin.
        gm, state = self.join(self.gm)
        self.assertEqual(state["table"]["ext"], {})
        error = self.send(gm, value={"a": 1}, request="r1")
        SERVER_MESSAGE.validate(error)
        self.assertEqual(error["code"], "plugin.disabled")
        self.assertEqual(error["request"], "r1")
        self.assertNotIn("ext", self.refreshed().settings)

    def test_invalid_values_are_refused(self):
        gm, _ = self.join(self.gm)
        for plugin, value, code in (
            ("Fog Tools", {}, "payload.invalid"),
            ("fog-tools", [1], "payload.invalid"),
            ("fog-tools", {"x": "y" * 70_000}, "payload.too_large"),
            # What PostgreSQL can't store: a NUL character, half a surrogate pair.
            ("fog-tools", {"x": ["a\x00b"]}, "payload.invalid"),
            ("fog-tools", {"x": {"\x00": 1}}, "payload.invalid"),
            ("fog-tools", {"x": "\ud83d"}, "payload.invalid"),
        ):
            with self.subTest(plugin=plugin, value=str(value)[:20]):
                self.assertEqual(self.send(gm, plugin, value)["code"], code)

    def test_an_enabled_plugin_keeps_its_value(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        with mock.patch.object(
            table_settings, "enabled_plugins", return_value={"fog-tools"}
        ):
            message = self.send(gm, value={"zones": [1, 2]})
            SERVER_MESSAGE.validate(message)
            self.assertEqual(message["type"], "table.updated")
            self.assertEqual(message["table"]["ext"], {"fog-tools": {"zones": [1, 2]}})
            self.assertEqual(player.receive_json_from(), message)

            # The table's other settings stay as they were, and a table.update
            # keeps the plugin's value.
            gm.send_json_to(
                {"type": "table.update", "patch": {"settings": {"cursors": False}}}
            )
            updated = gm.receive_json_from()
            self.assertEqual(updated["table"]["ext"], {"fog-tools": {"zones": [1, 2]}})
            player.receive_json_from()

            # The sender's copy alone answers the request.
            message = self.send(gm, value={"zones": []}, request="r1")
            SERVER_MESSAGE.validate(message)
            self.assertEqual(message.pop("request"), "r1")
            self.assertEqual(player.receive_json_from(), message)

            # null removes it.
            message = self.send(gm, value=None)
            self.assertEqual(message["table"]["ext"], {})
            self.assertEqual(player.receive_json_from(), message)
        self.assertEqual(self.refreshed().settings["ext"], {})
        self.assertIs(self.refreshed().settings["cursors"], False)
