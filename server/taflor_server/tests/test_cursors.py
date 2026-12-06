import json
import re
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase

from taflor_server import consumers, preferences, table_settings
from taflor_server.labels import table_labels
from taflor_server.models import Table
from taflor_server.protocol import ProtocolError
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import (
    create_table_world,
    make_public,
    plugin_ids,
    set_prefs,
)


class GhostCursorSocketTests(TableSocketTestMixin, TestCase):
    """Everyone's mouse pointers, relayed live and never stored."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        # A public game, so the stranger may watch as a viewer.
        make_public(cls)

    def test_a_cursor_reaches_everyone_else_with_its_style(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        other = self.join(self.other_player)
        viewer = self.join(self.stranger)

        player.send_json_to({"type": "cursor", "x": 120.5, "y": -40})
        expected = {
            "type": "cursor",
            "x": 120.5,
            "y": -40.0,
            "by": self.player.pk,
            "name": "table-player",
            "gm": False,
            "style": "arrow",
        }
        self.assertEqual(gm.receive_json_from(), expected)
        self.assertEqual(other.receive_json_from(), expected)
        # Viewers watch along; the sender gets no echo.
        self.assertEqual(viewer.receive_json_from(), expected)
        self.assertTrue(player.receive_nothing())

    def test_a_cursor_carries_the_senders_style(self):
        set_prefs(self.player, cursor_style="cursors:wand")
        set_prefs(self.gm, cursor_style="retired")
        gm = self.join(self.gm)
        player = self.join(self.player)

        player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertEqual((gm.receive_json_from())["style"], "cursors:wand")
        # An unknown stored style shows as the arrow.
        gm.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertEqual((player.receive_json_from())["style"], "arrow")

    def test_a_changed_style_shows_after_a_few_seconds(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        with mock.patch.object(consumers, "time") as clock:
            for now, style in ((100, None), (101, "cursors:comet"), (106, None)):
                if style:
                    preferences.save_preferences(self.player, {"cursor_style": style})
                clock.monotonic.return_value = now
                player.send_json_to({"type": "cursor", "x": now, "y": 0})
                player.handled()
        styles = [(gm.receive_json_from())["style"] for _ in range(3)]
        # Read once on the first cursor, again after CURSOR_STYLE_SECONDS.
        self.assertEqual(styles, ["arrow", "arrow", "cursors:comet"])
        self.assertTrue(gm.receive_nothing())

    def test_the_gms_cursor_reaches_the_players(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        gm.send_json_to({"type": "cursor", "x": 1, "y": 2})
        message = player.receive_json_from()
        self.assertEqual((message["by"], message["gm"]), (self.gm.pk, True))
        self.assertTrue(gm.receive_nothing())

    def test_leave_and_disconnect_drop_the_cursor(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        # Leaving before any cursor was shown sends nothing.
        player.send_json_to({"type": "cursor.leave"})
        self.assertTrue(gm.receive_nothing())

        player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        gm.receive_json_from()
        player.send_json_to({"type": "cursor.leave"})
        leave = {"type": "cursor.leave", "by": self.player.pk}
        self.assertEqual(gm.receive_json_from(), leave)

        player.send_json_to({"type": "cursor", "x": 3, "y": 4})
        gm.receive_json_from()
        player.disconnect()
        self.assertEqual(gm.receive_json_from(), leave)

    def test_viewers_cursors_are_refused(self):
        gm = self.join(self.gm)
        viewer = self.join(self.stranger)
        for message_type in ("cursor", "cursor.leave"):
            with self.subTest(message_type=message_type):
                viewer.send_json_to({"type": message_type, "x": 1, "y": 2})
                self.assertEqual(
                    viewer.receive_json_from(),
                    {
                        "type": "error",
                        "code": "role.viewer",
                        "message": "viewers cannot change the table",
                    },
                )
        self.assertTrue(gm.receive_nothing())

    def test_cursors_are_dropped_while_the_gm_switched_them_off(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        other = self.join(self.other_player)

        # Players may not switch them.
        player.send_json_to(
            {"type": "table.update", "patch": {"settings": {"cursors": False}}}
        )
        self.assertEqual((player.receive_json_from())["type"], "error")

        gm.send_json_to(
            {"type": "table.update", "patch": {"settings": {"cursors": False}}}
        )
        for socket in (gm, player, other):
            updated = socket.receive_json_from()
            self.assertEqual(updated["type"], "table.updated")
            self.assertIs(updated["table"]["settings"]["cursors"], False)

        player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        gm.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertTrue(player.receive_nothing())
        self.assertTrue(gm.receive_nothing())
        self.assertTrue(other.receive_nothing())

        # Switched on again, they are relayed at once.
        gm.send_json_to(
            {"type": "table.update", "patch": {"settings": {"cursors": True}}}
        )
        for socket in (gm, player, other):
            socket.receive_json_from()
        player.send_json_to({"type": "cursor", "x": 5, "y": 6})
        self.assertEqual((other.receive_json_from())["x"], 5)

    def test_a_table_switched_off_before_connecting_relays_nothing(self):
        Table.objects.filter(pk=self.table.pk).update(settings={"cursors": False})
        gm = self.join(self.gm)
        player = self.join(self.player)
        player.send_json_to({"type": "cursor", "x": 1, "y": 2})
        self.assertTrue(gm.receive_nothing())

    def test_cursors_are_throttled_per_socket(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        with mock.patch.object(consumers, "time") as clock:
            for now in (100, 100.02, 100.04, 100.06, 100.09, 100.12):
                clock.monotonic.return_value = now
                player.send_json_to({"type": "cursor", "x": now, "y": 0})
                # Handled while the clock shows ``now``.
                player.handled()
        received = [(gm.receive_json_from())["x"] for _ in range(3)]
        # At most one per CURSOR_MIN_INTERVAL (0.05 s): the rest are dropped silently.
        self.assertEqual(received, [100, 100.06, 100.12])
        self.assertTrue(gm.receive_nothing())

    def test_invalid_cursors_are_refused(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        for cursor, error in (
            ({"x": 1}, "y must be a number"),
            ({"x": "1", "y": 2}, "x must be a number"),
            ({"x": 1e7, "y": 2}, "x is out of range"),
        ):
            with self.subTest(cursor=cursor):
                player.send_json_to({"type": "cursor", **cursor})
                self.assertEqual(
                    player.receive_json_from(),
                    {"type": "error", "code": "payload.invalid", "message": error},
                )
        self.assertTrue(gm.receive_nothing())


class CursorStyleRegistryTest(SimpleTestCase):
    def test_server_and_client_know_the_same_styles(self):
        # The core registers the arrow, the bundled cursors plugin the styles
        # its manifest declares and sea-pack its seafaring ones, each under its
        # plugin's prefix.
        root = Path(consumers.__file__).parent
        core = (root / "static" / "table" / "js" / "cursorStyles.js").read_text(
            encoding="utf-8"
        )
        sea = (root / "plugins" / "sea-pack" / "cursors.js").read_text(encoding="utf-8")
        plugin = (root / "plugins" / "cursors" / "shapes.js").read_text(
            encoding="utf-8"
        )
        manifest = json.loads(
            (root / "plugins" / "cursors" / "table-plugin.json").read_text(
                encoding="utf-8"
            )
        )
        shapes = re.compile(r"^  (\w+): \{$", re.MULTILINE)

        self.assertIn('const DEFAULT_STYLE = "arrow";', core)
        self.assertEqual(
            tuple(f"sea-pack:{name}" for name in shapes.findall(sea)),
            plugin_ids("sea-pack", "cursorStyles"),
        )
        self.assertEqual(
            tuple(shapes.findall(plugin)),
            tuple(manifest["contributes"]["cursorStyles"]),
        )
        self.assertEqual(
            preferences.CURSOR_STYLES,
            (
                "arrow",
                *(
                    f"cursors:{name}"
                    for name in manifest["contributes"]["cursorStyles"]
                ),
                *plugin_ids("sea-pack", "cursorStyles"),
            ),
        )
        self.assertEqual(preferences.DEFAULT_CURSOR_STYLE, "arrow")
        self.assertEqual(len(set(preferences.CURSOR_STYLES)), 18)
        labels = table_labels()
        for style in preferences.CURSOR_STYLES:
            with self.subTest(style=style):
                short = style.rpartition(":")[2]
                self.assertIn(f"cursor.style.{short}", labels)


class CursorSettingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_the_switch_is_cleaned_and_stored(self):
        self.assertTrue(table_settings.cursors_enabled(self.table))
        self.assertIs(self.table.as_dict()["settings"]["cursors"], True)
        for value in (0, 1, "false", None, {}):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                table_settings.clean_settings_patch(self.table, {"cursors": value})

        cleaned = table_settings.clean_settings_patch(self.table, {"cursors": False})
        self.assertEqual(cleaned, {"cursors": False})
        table_settings.apply_table_patch(self.table, cleaned)
        self.table.refresh_from_db()
        self.assertIs(self.table.settings["cursors"], False)
        self.assertIs(self.table.as_dict()["settings"]["cursors"], False)

        # A broken stored value reads as on.
        self.table.settings = {"cursors": "no"}
        self.assertTrue(table_settings.cursors_enabled(self.table))
