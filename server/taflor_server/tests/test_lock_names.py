"""The names a game's plugins contribute (``locks.ids``, ``locks.using``,
SPEC §7.6, §7.11): a table takes those of its game's lock, a user's
preferences those of the instance (``locks.instance_has``)."""

import asyncio
import os
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from asgiref.sync import sync_to_async
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from django.core.exceptions import ValidationError
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from taflor_server import (
    api,
    bundled,
    dice,
    docs,
    locks,
    path_styles,
    preferences,
    protocol,
    table_settings,
)
from taflor_server.host import ROLE_GM
from taflor_server.installs import staging
from taflor_server.installs.storage import plugins_root
from taflor_server.installs.tests.archives import plugin
from taflor_server.models import Table
from taflor_server.preferences import PreferencesError
from taflor_server.protocol import ProtocolError
from taflor_server.routing import websocket_urlpatterns
from taflor_server.testing.fixtures import make_game, make_table
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.test_locks import (
    MAIN,
    InstallMixin,
    LockTestCase,
)
from taflor_server.tests.utils import (
    IN_MEMORY_LAYERS,
    WebsocketCommunicator,
    create_table_world,
)

#: What the ``named`` plugin contributes, by registry.
NAMES = {
    "tableEffects": ["haze"],
    "clothPatterns": ["tweed"],
    "diceSkins": ["brass"],
    "diceEffects": ["sparkle"],
    "imageFrames": ["gilt"],
    "fogStyles": ["mist"],
    "tokenFrames": ["laurel"],
    "pingStyles": ["chime"],
    "cursorStyles": ["nib"],
    "trails": ["ink"],
    "pathStyles": ["dotted"],
    "notePapers": ["vellum"],
}
#: One position style in the data file; "flare" is declared without data, so
#: it has no group the server knows.
MARKERS = {
    "beacon": {
        "group": "marker-position",
        "motion": "bob",
        "parts": [["pin", "M0 0 L10 10"]],
    }
}


def named(plugin_id="named", version="1.0.0"):
    """A module plugin that contributes one name to many registries, and
    two marker styles from a data file (one without a group)."""
    return plugin(
        {"main.js": MAIN, "lib.js": b"export {};\n", "markers.json": MARKERS},
        id=plugin_id,
        version=version,
        kind="client",
        api="^1.0",
        entry="main.js",
        contributes={
            **NAMES,
            "markerStyles": {"names": ["beacon", "flare"], "data": "markers.json"},
        },
    )


def effect(kind):
    return {"settings": {"effect": {"kind": kind, "layer": "below", "intensity": 0.5}}}


class GameNamesTests(LockTestCase):
    def setUp(self):
        super().setUp()
        self.install(named())
        locks.enable(self.game, "named")
        self.other = make_game()

    def lock(self, game):
        return locks.resolve(game.__class__.objects.get(pk=game.pk))

    def test_a_game_takes_the_names_of_its_lock(self):
        with locks.using(self.lock(self.game)):
            self.assertEqual(
                table_settings.clean_effect_kind("named:haze"), "named:haze"
            )
            self.assertIn("named:tweed", table_settings.pattern_keys())
            self.assertEqual(protocol.clean_image_frame("named:gilt"), "named:gilt")
            self.assertIn("named:mist", protocol.fog_styles())
            self.assertIn("named:vellum", protocol.note_styles())
            self.assertEqual(protocol.clean_token_frame("named:laurel"), "named:laurel")
            self.assertIn("named:dotted", path_styles.path_styles())
            self.assertEqual(
                protocol.die_data(None, {"skin": "named:brass"})["skin"], "named:brass"
            )
            markers = protocol.marker_styles()
            self.assertEqual(markers["position"][-1], "named:beacon")
            # A style without a known group is left out, the bundled ones stay.
            self.assertNotIn("named:flare", sum(markers.values(), ()))
        self.assertEqual(
            {group: names for group, names in markers.items() if group != "position"},
            {
                group: names
                for group, names in protocol.marker_styles().items()
                if group != "position"
            },
        )

    def test_another_game_and_no_game_refuse_them(self):
        for lock in (self.lock(self.other), None):
            with self.subTest(lock=lock), locks.using(lock):
                with self.assertRaises(ProtocolError):
                    table_settings.clean_effect_kind("named:haze")
                with self.assertRaises(ProtocolError):
                    protocol.clean_image_frame("named:gilt")
                self.assertIsNone(protocol.clean_token_frame("named:laurel"))
                self.assertNotIn("named:dotted", path_styles.path_styles())
                self.assertEqual(locks.ids("tableEffects"), bundled.ids("tableEffects"))

    def test_a_default_lock_gives_the_bundled_names_without_a_query(self):
        lock = self.lock(self.other)
        with self.assertNumQueries(0), locks.using(lock):
            for registry in NAMES:
                self.assertEqual(locks.ids(registry), bundled.ids(registry))
            self.assertEqual(locks.data("markerStyles"), bundled.data("markerStyles"))
            self.assertEqual(path_styles.path_styles(), path_styles.PATH_STYLES)

    def test_names_are_read_once_per_lock(self):
        lock = self.lock(self.game)
        with self.assertNumQueries(0), locks.using(lock):
            first = locks.ids("tableEffects")
            self.assertIs(locks.ids("tableEffects"), first)
            locks.data("markerStyles")

    def test_a_bundled_name_switched_off_stays_valid(self):
        bundled_id = bundled.ids("tableEffects")[0].partition(":")[0]
        locks.disable(self.game, bundled_id)
        with locks.using(self.lock(self.game)):
            self.assertIn(bundled.ids("tableEffects")[0], table_settings.effect_kinds())

    def test_using_resets_after_an_error_and_nests(self):
        outer, inner = self.lock(self.game), self.lock(self.other)
        self.assertIsNone(locks.current())
        with locks.using(outer):
            with self.assertRaises(RuntimeError), locks.using(inner):
                self.assertIs(locks.current(), inner)
                raise RuntimeError
            self.assertIs(locks.current(), outer)
        self.assertIsNone(locks.current())

    def test_the_context_reaches_sync_to_async_and_does_not_leak(self):
        lock = self.lock(self.game)

        def read():
            return locks.current()

        async def run():
            with locks.using(lock):
                inside = await sync_to_async(read, thread_sensitive=True)()
            after = await sync_to_async(read, thread_sensitive=True)()
            return inside, after

        inside, after = asyncio.run(run())
        self.assertIs(inside, lock)
        self.assertIsNone(after)
        self.assertIsNone(locks.current())


class InstanceNamesTests(LockTestCase):
    def test_preferences_take_an_instance_plugins_names(self):
        self.install(named())
        cleaned = preferences.clean_preferences(
            {
                "token_frame": "named:laurel",
                "ping_style": "named:chime",
                "cursor_style": "named:nib",
                "trail_style": "named:ink",
            }
        )
        self.assertEqual(cleaned["token_frame"], "named:laurel")
        self.assertEqual(
            dice.clean_preferences(
                {"skin": "named:brass", "effects": {"six": "named:sparkle"}}
            ),
            {"skin": "named:brass", "effects": {"six": "named:sparkle"}},
        )

    def test_not_those_of_a_game_or_a_tier_the_instance_doesnt_allow(self):
        # A game's own install is a content or skin plugin (§10.5).
        self.install(
            plugin({}, id="ingame", contributes={"tokenFrames": ["laurel"]}),
            game=self.game,
        )
        with self.assertRaises(PreferencesError):
            preferences.clean_preferences({"token_frame": "ingame:laurel"})
        self.install(named())
        locks.forget_installed_assets()
        with (
            override_settings(TABLE_PLUGINS={"plugins": {"allow_tiers": ["content"]}}),
            self.assertRaises(PreferencesError),
        ):
            preferences.clean_preferences({"token_frame": "named:laurel"})

    def test_bundled_and_bare_names_cost_no_query(self):
        with self.assertNumQueries(0):
            self.assertTrue(
                locks.instance_has("tokenFrames", bundled.ids("tokenFrames")[0])
            )
            self.assertFalse(locks.instance_has("tokenFrames", "laurel"))
            self.assertFalse(
                locks.instance_has("tokenFrames", f"{bundled.plugin_ids()[0]}:x")
            )

    def test_an_install_in_this_process_counts_at_once(self):
        now = 1000.0
        with mock.patch.object(locks.time, "monotonic", lambda: now):
            self.assertFalse(locks.instance_has("tokenFrames", "named:laurel"))
            locks.warm(self.install(named()))
            self.assertTrue(locks.instance_has("tokenFrames", "named:laurel"))

    def test_an_unknown_name_reads_the_instance_at_most_every_30_seconds(self):
        now = 1000.0
        with mock.patch.object(locks.time, "monotonic", lambda: now):
            with self.assertNumQueries(1):
                self.assertFalse(locks.instance_has("tokenFrames", "named:laurel"))
            self.install(named())
            with self.assertNumQueries(0):
                self.assertFalse(locks.instance_has("tokenFrames", "named:laurel"))
            now += locks.INSTANCE_NAMES_SECONDS + 1
            with self.assertNumQueries(1):
                self.assertTrue(locks.instance_has("tokenFrames", "named:laurel"))
            with self.assertNumQueries(0):
                self.assertTrue(locks.instance_has("tokenFrames", "named:laurel"))


class RequestNamesTests(InstallMixin, TestCase):
    """The host API and the table's HTTP views take the game's names too:
    the lock resolved once per call (``locks.using_game``)."""

    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.install(named())
        locks.enable(self.game, "named")
        self.table.refresh_from_db()
        self.elsewhere = make_table(seats={"gm-elsewhere": ROLE_GM}, host=self.host)

    def note(self, table):
        return api.create_object(
            table,
            None,
            api.KIND_NOTE,
            {"x": 0, "y": 0, "data": {"style": "named:vellum"}},
        )

    def test_the_host_api_takes_the_games_names(self):
        self.assertEqual(self.note(self.table).data["style"], "named:vellum")
        with self.assertRaises(ProtocolError):
            self.note(self.elsewhere.table)
        self.assertIsNone(locks.current())

    def test_using_game_reuses_the_lock_of_the_same_game_only(self):
        lock = locks.resolve(self.game)
        with mock.patch.object(locks, "resolve", wraps=locks.resolve) as resolve:
            with locks.using(lock):
                with locks.using_game(self.game) as inner:
                    self.assertIs(inner, lock)
                resolve.assert_not_called()
                with locks.using_game(self.elsewhere.game) as inner:
                    self.assertIsNot(inner, lock)
                    self.assertEqual(inner.game_pk, self.elsewhere.game.pk)
                resolve.assert_called_once()
            self.assertIs(locks.current(), None)

    def test_the_upload_and_library_views_set_the_lock(self):
        self.client.force_login(self.gm)
        seen = []
        real = locks.using_game

        def spy(game):
            seen.append(game.pk)
            return real(game)

        with mock.patch.object(locks, "using_game", spy):
            self.client.post(
                reverse("table:upload", kwargs={"pk": self.table.pk}), {"x": 0, "y": 0}
            )
        self.assertEqual(seen, [self.game.pk])


class StoredNamesTests(InstallMixin, TableSocketTestMixin, TestCase):
    """What a table stores of an installed plugin reaches the page wherever the
    table is read, not only in the answer to the message that set it."""

    HERE = ("named:haze", "named:tweed")
    DEFAULT = (
        table_settings.EFFECT_DEFAULTS["kind"],
        table_settings.PATTERN_DEFAULTS["key"],
    )

    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.install(named())
        locks.enable(self.game, "named")
        self.store(self.table)
        # The same names at a table whose game doesn't have the plugin on.
        self.elsewhere = make_table(seats={"gm-elsewhere": ROLE_GM}, host=self.host)
        self.store(self.elsewhere.table)

    def store(self, table, names=HERE):
        table.settings = {
            "effect": {"kind": names[0], "layer": "above", "intensity": 0.5},
            "pattern": {"enabled": True, "key": names[1]},
        }
        table.save()

    def fresh(self, table):
        """The table as a request reads it, without its game."""
        return Table.objects.get(pk=table.pk)

    def names(self, table_dict):
        settings = table_dict["settings"]
        return settings["effect"]["kind"], settings["pattern"]["key"]

    def state(self, user, table):
        socket = self.sockets.open(table, user)
        self.assertTrue(socket.connect()[0])
        while (message := socket.receive_json_from())["type"] != "state":
            pass
        return message["table"]

    def test_the_state_after_a_reconnect(self):
        for user in (self.gm, self.player):
            self.assertEqual(self.names(self.state(user, self.table)), self.HERE)
        there = self.state(self.elsewhere["gm-elsewhere"], self.elsewhere.table)
        self.assertEqual(self.names(there), self.DEFAULT)
        self.assertIsNone(locks.current())

    def test_the_state_resolves_the_lock_once(self):
        with mock.patch.object(locks, "resolve", wraps=locks.resolve) as resolve:
            self.state(self.gm, self.table)
        resolve.assert_called_once()

    def test_the_host_api_and_the_table_dict(self):
        for table, expected in (
            (self.table, self.HERE),
            (self.elsewhere.table, self.DEFAULT),
        ):
            with self.subTest(expected=expected):
                shown = api.snapshot(self.fresh(table))["table"]
                self.assertEqual(self.names(shown), expected)
                # Another game's lock around it doesn't count.
                with locks.using(locks.resolve(make_game())):
                    self.assertEqual(self.names(self.fresh(table).as_dict()), expected)

    def test_the_cloth_view(self):
        for user, table, expected in (
            (self.gm, self.table, self.HERE),
            (self.elsewhere["gm-elsewhere"], self.elsewhere.table, self.DEFAULT),
        ):
            with self.subTest(expected=expected):
                self.client.force_login(user)
                url = reverse("table:cloth", kwargs={"pk": table.pk})
                answer = self.client.post(url, {"clear": "1"})
                self.assertEqual(answer.status_code, 200)
                self.assertEqual(self.names(answer.json()), expected)

    def test_a_broadcast_after_a_hosts_own_transaction(self):
        # The commit comes after ``api.update_table``'s lock is gone.
        sent = []
        with (
            mock.patch.object(
                table_settings,
                "group_send",
                lambda group, message, reply_to=None: sent.append(message),
            ),
            self.captureOnCommitCallbacks(execute=True),
        ):
            api.update_table(self.table, {"name": "Renamed"})
            self.assertEqual(sent, [])
        self.assertEqual(
            [self.names(message["table"]) for message in sent], [self.HERE] * 2
        )

    def test_the_table_document(self):
        document = docs.TableDoc(SimpleNamespace(user=self.gm), table=self.table.pk)
        text = document.read()
        self.assertIn("Animated effect: named:haze", text)
        self.assertIn("Cloth pattern: named:tweed", text)
        self.store(self.table, self.DEFAULT)
        document.write({"effect": {"kind": "named:haze"}})
        self.table.refresh_from_db()
        self.assertEqual(self.table.settings["effect"]["kind"], "named:haze")
        there = docs.TableDoc(
            SimpleNamespace(user=self.elsewhere["gm-elsewhere"]),
            table=self.elsewhere.table.pk,
        )
        self.assertIn("Animated effect: none", there.read())
        with self.assertRaises(ValidationError):
            there.write({"effect": {"kind": "named:haze"}})

    def test_bundled_names_cost_no_query(self):
        names = (bundled.ids("tableEffects")[0], bundled.ids("clothPatterns")[-1])
        self.store(self.elsewhere.table, names)
        table = self.fresh(self.elsewhere.table)
        with self.assertNumQueries(0):
            self.assertEqual(self.names(table.as_dict()), names)

    def test_broken_names_fall_back(self):
        for broken in (["named:haze"], {"a": 1}, 3, None, "gone:name"):
            with self.subTest(broken=broken):
                self.store(self.table, (broken, broken))
                self.assertEqual(
                    self.names(self.fresh(self.table).as_dict()), self.DEFAULT
                )


class SocketNamesTests(InstallMixin, TableSocketTestMixin, TestCase):
    """The socket checks a message against the lock it sent with the state:
    two games with different locks, their messages interleaved on one
    thread (``TableSockets`` runs the consumers in the test's)."""

    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.install(named())
        locks.enable(self.game, "named")
        self.elsewhere = make_table(seats={"gm-elsewhere": ROLE_GM}, host=self.host)
        self.other_gm = self.elsewhere["gm-elsewhere"]

    def update(self, socket, kind):
        socket.send_json_to({"type": "table.update", "patch": effect(kind)})
        return socket.receive_json_from()

    def test_each_socket_takes_its_own_games_names(self):
        here = self.join(self.gm)
        there = self.join(self.other_gm, self.elsewhere.table)
        with mock.patch.object(locks, "resolve", wraps=locks.resolve) as resolve:
            for _round in range(2):
                reply = self.update(here, "named:haze")
                self.assertEqual(reply["type"], "table.updated", reply)
                self.assertIsNone(locks.current())
                reply = self.update(there, "named:haze")
                self.assertEqual(
                    (reply["type"], reply["code"]), ("error", "payload.invalid")
                )
                self.assertIsNone(locks.current())
            # The lock of the connect, never resolved again per message.
            resolve.assert_not_called()


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class CommunicatorNamesTests(InstallMixin, TransactionTestCase):
    """Through the routing and ``database_sync_to_async``, as in production."""

    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.install(named())
        locks.enable(self.game, "named")
        self.elsewhere = make_table(seats={"gm-elsewhere": ROLE_GM}, host=self.host)

    async def connect(self, user, table):
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{table.pk}/",
            headers=[(b"origin", b"http://testserver"), (b"accept-language", b"en")],
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        self.assertTrue(connected)
        self.assertEqual((await socket.receive_json_from())["type"], "state")
        return socket

    async def test_interleaved_sockets_of_two_games(self):
        here = await self.connect(self.gm, self.table)
        there = await self.connect(self.elsewhere["gm-elsewhere"], self.elsewhere.table)
        try:
            for socket, kind, expected in (
                (here, "named:haze", "table.updated"),
                (there, "named:haze", "error"),
                (here, "none", "table.updated"),
                (there, "named:haze", "error"),
            ):
                await socket.send_json_to(
                    {"type": "table.update", "patch": effect(kind)}
                )
                self.assertEqual((await socket.receive_json_from())["type"], expected)
            current = await database_sync_to_async(locks.current)()
            self.assertIsNone(current)
        finally:
            await here.disconnect()
            await there.disconnect()


class DevLinkTests(LockTestCase):
    """A dev link (``taflor plugin link``) loads from its folder, with DEBUG."""

    def setUp(self):
        super().setUp()
        self.folder = Path(tempfile.mkdtemp(dir=self.data_dir))
        for name, content in named("linked").items():
            (self.folder / name).write_bytes(content)
        self.install_link()

    def install_link(self):
        from taflor_server.installs import validate
        from taflor_server.models import PluginRecord

        checked = validate.check(validate.read_folder(self.folder))
        return PluginRecord.objects.create(
            plugin_id="linked",
            version="0.0.0-dev+1",
            kind=checked.kind,
            tier=checked.tier,
            sha256=checked.sha256,
            manifest=checked.manifest,
            source={"type": "folder", "path": str(self.folder), "dev": True},
        )

    def test_a_dev_link_loads_with_debug_and_follows_its_files(self):
        with override_settings(DEBUG=True):
            lock = locks.enable(self.game, "linked")
            entry = next(entry for entry in lock.entries() if entry["id"] == "linked")
            self.assertEqual(entry["integrity"], bundled.integrity_of_bytes(MAIN))
            changed = b"export default { activate() { return 1; } };\n"
            (self.folder / "main.js").write_bytes(changed)
            stat = (self.folder / "main.js").stat()
            os.utime(self.folder / "main.js", (stat.st_atime, stat.st_mtime + 5))
            lock = locks.resolve(self.reload())
            entry = next(entry for entry in lock.entries() if entry["id"] == "linked")
            self.assertEqual(entry["integrity"], bundled.integrity_of_bytes(changed))
        with self.assertLogs("taflor_server.locks", "WARNING"):
            lock = locks.resolve(self.reload())
        self.assertEqual(
            [(drop.plugin_id, drop.code) for drop in lock.drops],
            [("linked", locks.FILES)],
        )


class WarmTests(LockTestCase):
    def test_warm_installed_reads_each_allowed_version_once(self):
        record = self.install(named())
        locks.forget_installed_assets()
        with mock.patch.object(locks, "_read_files", wraps=locks._read_files) as read:
            locks.warm_installed()
            locks.resolve(self.game)
            locks.enable(self.game, "named")
        self.assertEqual(read.call_count, 1)
        self.assertEqual(
            list(locks._files),
            [str(staging.target_of(plugins_root(), record.plugin_id, record.version))],
        )

    def test_safe_mode_and_disallowed_tiers_warm_nothing(self):
        self.install(named())
        locks.forget_installed_assets()
        with mock.patch.dict(os.environ, {"TABLE_SAFE_MODE": "1"}):
            locks.warm_installed()
        with override_settings(TABLE_PLUGINS={"plugins": {"allow_tiers": ["content"]}}):
            locks.warm_installed()
        self.assertEqual(locks._files, {})

    def test_warm_in_background_closes_its_connection(self):
        with mock.patch.object(locks, "warm_installed") as warm:
            locks.warm_in_background()
            for thread in threading.enumerate():
                if thread.name == "taflor-warm-plugins":
                    thread.join(5)
        warm.assert_called_once()
