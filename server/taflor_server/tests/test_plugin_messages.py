"""What the table tells and asks about plugins (SPEC §6.4, §6.6): the state's
plugin lock and extensions, and ``plugin.error``."""

import re
from pathlib import Path

from django.test import SimpleTestCase, TestCase
from taflor_protocol import validator

from taflor_server import bundled, consumers
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world, make_public

SERVER_MESSAGE = validator("protocol/v3/server-message.json")

REPORT = {
    "type": "plugin.error",
    "plugin": "fog-tools",
    "version": "1.2.0",
    "where": "render",
    "message": "TypeError: x is undefined",
}


class PluginStateTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_the_state_has_the_bundled_lock_and_the_test_extension(self):
        socket = self.sockets.open(self.table, self.player)
        self.assertTrue(socket.connect()[0])
        state = socket.receive_json_from()
        SERVER_MESSAGE.validate(state)
        # The bundled plugins' lock (D2), and the test settings' instance-wide extension
        # (taflor_server.testing.extension, §9.2).
        self.assertEqual(state["plugins"], bundled.lock())
        self.assertEqual(state["extensions"], {"test-extension": "1.0.0"})


class PluginErrorTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_every_role_reports_and_nobody_hears_of_it(self):
        make_public(self)
        gm = self.join(self.gm)
        player = self.join(self.player)
        viewer = self.join(self.stranger)
        gm.receive_all()
        player.receive_all()
        for socket in (viewer, player, gm):
            with self.assertLogs("taflor_server.consumers", "WARNING") as logs:
                socket.send_json_to({**REPORT, "count": 3})
                self.assertTrue(socket.receive_nothing())
            (line,) = logs.output
            self.assertIn("fog-tools 1.2.0 failed in render (3 times)", line)
            self.assertIn("TypeError: x is undefined", line)
        for socket in (gm, player, viewer):
            self.assertTrue(socket.receive_nothing())

    def test_long_messages_are_cut(self):
        player = self.join(self.player)
        with self.assertLogs("taflor_server.consumers", "WARNING") as logs:
            player.send_json_to({**REPORT, "message": "x" * 600 + "END"})
            player.receive_nothing()
        self.assertIn("x" * consumers.PLUGIN_ERROR_MAX_MESSAGE, logs.output[0])
        self.assertNotIn("x" * 501, logs.output[0])
        self.assertNotIn("END", logs.output[0])

    def test_a_message_cannot_forge_log_lines(self):
        player = self.join(self.player)
        forged = "boom\nERROR Table 1: database gone\r\u2028also"
        with self.assertLogs("taflor_server.consumers", "WARNING") as logs:
            player.send_json_to({**REPORT, "message": forged})
            self.assertTrue(player.receive_nothing())
        (record,) = logs.records
        line = record.getMessage()
        self.assertEqual(line.splitlines(), [line])
        self.assertIn(r"boom\nERROR Table 1: database gone\r\u2028also", line)

    def test_more_than_ten_a_minute_are_dropped(self):
        player = self.join(self.player)
        with self.assertLogs("taflor_server.consumers", "WARNING") as logs:
            for _ in range(consumers.PLUGIN_ERROR_LIMIT + 1):
                player.send_json_to(REPORT)
            self.assertTrue(player.receive_nothing())
        self.assertEqual(len(logs.output), consumers.PLUGIN_ERROR_LIMIT)

    def test_invalid_reports_are_refused(self):
        player = self.join(self.player)
        for fields in (
            {"where": "everywhere"},
            {"plugin": "Fog Tools"},
            {"version": "1.2"},
            {"message": None},
            {"count": 0},
            {"count": "3"},
        ):
            with self.subTest(fields=fields):
                player.send_json_to({**REPORT, **fields})
                error = player.receive_json_from()
                SERVER_MESSAGE.validate(error)
                self.assertEqual(error["code"], "payload.invalid")


PLUGINS = Path(__file__).resolve().parents[1] / "static" / "table" / "js" / "plugins"
# A guard's place as the loader names it: guard("menu", ...), teardown(id, "attach", ...),
# this._fail(run, "activate", ...), services.report?.("tool", ...).
GUARD_CALL = re.compile(
    r'(?:guard|teardown|_fail|_report|report\?\.)\((?:[\w.]+, )?"([A-Za-z]+)"'
)


class GuardPlaceTests(SimpleTestCase):
    def test_every_guard_place_of_the_loader_is_a_report_the_server_takes(self):
        # Each guard's fault reaches the GM's health screen only if the server
        # takes its report: every place the loader names (GuardPlace) and every
        # one its guards use.
        sources = {path.name: path.read_text() for path in PLUGINS.glob("*.js")}
        typedef = re.search(
            r"@typedef \{([^}]*)\} GuardPlace", sources["loader.js"]
        ).group(1)
        places = set(re.findall(r'"([A-Za-z]+)"', typedef))
        used = {
            place for source in sources.values() for place in GUARD_CALL.findall(source)
        }
        self.assertTrue({"attach", "offline", "menu", "activate"} <= used, used)
        self.assertLessEqual(used, places, "a guard place GuardPlace does not name")
        for where in sorted(places):
            with self.subTest(where=where):
                consumers.PLUGIN_ERROR_SCHEMA.validate({**REPORT, "where": where})
