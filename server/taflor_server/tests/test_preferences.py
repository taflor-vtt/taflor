import json
import re
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from taflor_server import api, preferences, presence
from taflor_server.labels import table_labels
from taflor_server.models import TableObject, UserPrefs
from taflor_server.testing.fixtures import make_table, make_user
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import (
    create_table_world,
    plugin_ids,
    seat,
    set_prefs,
    stored_prefs,
)


class PreferencesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_model_defaults_are_the_registry_defaults(self):
        defaults = {
            "token_frame": "classic",
            "ping_style": "ripple",
            "color": "",
            "cursor_style": "arrow",
            "trail_style": "trails:steps",
        }
        for user in (self.player, AnonymousUser(), None):
            with self.subTest(user=user):
                self.assertEqual(preferences.preferences(user), defaults)
        self.assertFalse(UserPrefs.objects.exists())

        # An empty row reads as the defaults.
        set_prefs(self.player)
        self.assertEqual(preferences.preferences(self.player), defaults)
        self.assertEqual(preferences.DEFAULT_CURSOR_STYLE, "arrow")
        # A retired stored frame or trail reads as the default.
        set_prefs(self.player, token_frame="retired", trail_style="retired")
        self.assertEqual(preferences.preferences(self.player)["token_frame"], "classic")
        self.assertEqual(
            preferences.preferences(self.player)["trail_style"], "trails:steps"
        )

    def test_unknown_values_and_fields_are_rejected(self):
        for data in (
            {"token_frame": "lava"},
            {"token_frame": "vine"},
            {"token_frame": None},
            {"ping_style": "fireworks"},
            {"ping_style": None},
            {"trail_style": "confetti"},
            {"trail_style": None},
            {"trail_style": ["steps"]},
            {"skin": "dice-skins:dark"},
            ["vine"],
        ):
            with (
                self.subTest(data=data),
                self.assertRaises(preferences.PreferencesError),
            ):
                preferences.save_preferences(self.player, data)
        self.assertFalse(UserPrefs.objects.exists())

        # Every known frame and ping style is stored.
        for frame in preferences.TOKEN_FRAMES:
            with self.subTest(frame=frame):
                result = preferences.save_preferences(
                    self.player, {"token_frame": frame}
                )
                self.assertEqual(result["token_frame"], frame)
                self.assertEqual(result["ping_style"], "ripple")
                self.assertEqual(stored_prefs(self.player)["token_frame"], frame)
        for style in preferences.PING_STYLES:
            with self.subTest(style=style):
                result = preferences.save_preferences(
                    self.player, {"ping_style": style}
                )
                self.assertEqual(result["ping_style"], style)
                self.assertEqual(preferences.ping_style(self.player), style)
        for style in preferences.TRAIL_STYLES:
            with self.subTest(trail=style):
                result = preferences.save_preferences(
                    self.player, {"trail_style": style}
                )
                self.assertEqual(result["trail_style"], style)
                self.assertEqual(stored_prefs(self.player)["trail_style"], style)

    def test_looks_give_every_member_a_frame_and_the_gm_the_rest(self):
        set_prefs(self.gm, token_frame="token-frames:arcane")
        set_prefs(self.player, token_frame="token-frames:vine")

        looks = preferences.table_looks(self.table)

        # Tokens without an owner's frame (NPCs, foes) wear the GM's.
        self.assertEqual(
            (looks["gm"], looks["gm_id"]), ("token-frames:arcane", self.gm.pk)
        )
        # A token wears the frame of its source's ``frame_user_id``: every
        # member's frame is known, nobody else's.
        self.assertEqual(
            looks["frames"],
            {
                str(self.gm.pk): "token-frames:arcane",
                str(self.player.pk): "token-frames:vine",
                str(self.other_player.pk): "classic",
            },
        )
        self.assertNotIn("characters", looks)

        # Looks carry the chosen colours of the members only; a broken stored
        # colour reads as automatic.
        set_prefs(self.gm, color="#112233")
        set_prefs(self.player, color="blue")
        set_prefs(self.other_player)
        set_prefs(self.stranger, color="#778899")
        self.assertEqual(
            preferences.table_looks(self.table)["colors"], {str(self.gm.pk): "#112233"}
        )
        self.assertEqual(preferences.preferences(self.player)["color"], "")

    def test_looks_name_the_members_who_chose_no_frame(self):
        # Nobody chose: everyone's frame is the default, which a skin may replace.
        looks = preferences.table_looks(self.table)
        members = sorted((self.gm.pk, self.player.pk, self.other_player.pk))
        self.assertEqual(looks["frames_unset"], members)
        # "classic" chosen on purpose counts as chosen; a retired frame doesn't.
        set_prefs(self.gm, token_frame="classic")
        set_prefs(self.player, token_frame="token-frames:vine")
        UserPrefs.objects.filter(user=self.other_player).delete()
        UserPrefs.objects.create(
            user=self.other_player, values={"token-frames.frame": "retired:frame"}
        )
        looks = preferences.table_looks(self.table)
        self.assertEqual(looks["frames_unset"], [self.other_player.pk])
        self.assertEqual(looks["frames"][str(self.other_player.pk)], "classic")

    def test_looks_carry_the_trail_each_member_chose(self):
        # Nobody chose: everyone has the default, which is not sent.
        self.assertEqual(preferences.table_looks(self.table)["trails"], {})

        set_prefs(self.gm, trail_style="sea-pack:wake")
        set_prefs(self.player, trail_style="none")
        # The default, a retired name and a user who is not at this table.
        set_prefs(self.other_player, trail_style="trails:steps")
        set_prefs(self.stranger, trail_style="trails:sparks")

        # Players and the GM alike, by user id; one query for all of them.
        with self.assertNumQueries(2):
            looks = preferences.table_looks(self.table)
        self.assertEqual(
            looks["trails"],
            {str(self.gm.pk): "sea-pack:wake", str(self.player.pk): "none"},
        )

        set_prefs(self.gm, trail_style="retired")
        self.assertEqual(
            preferences.table_looks(self.table)["trails"],
            {str(self.player.pk): "none"},
        )


class ColorPreferencesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        # Only open tables are told (``broadcast_looks``): the GM is at this one.
        presence.join(self.table, "socket", presence.entry_for(self.gm, "gm"))
        self.addCleanup(presence.leave, self.table, "socket")

    def test_invalid_colours_and_cursor_styles_are_rejected(self):
        for data in (
            {"color": "red"},
            {"color": "#abc"},
            {"color": "#gggggg"},
            {"color": None},
            {"color": 123},
            {"color": "#ab12ef "},
            {"color": "#aabbcc\n"},
            {"cursor_style": "laser"},
        ):
            with (
                self.subTest(data=data),
                self.assertRaises(preferences.PreferencesError),
            ):
                preferences.save_preferences(self.player, data)
        self.assertFalse(UserPrefs.objects.exists())

        # A colour is stored in lower case, blank is automatic.
        result = preferences.save_preferences(self.player, {"color": "#AB12Ef"})
        self.assertEqual(result["color"], "#ab12ef")
        self.assertEqual(stored_prefs(self.player)["color"], "#ab12ef")
        result = preferences.save_preferences(self.player, {"color": ""})
        self.assertEqual(result["color"], "")
        for style in preferences.CURSOR_STYLES:
            with self.subTest(style=style):
                self.assertEqual(
                    preferences.save_preferences(self.player, {"cursor_style": style})[
                        "cursor_style"
                    ],
                    style,
                )

    @patch("taflor_server.protocol.group_send")
    def test_a_new_colour_is_sent_to_the_users_tables(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            preferences.save_preferences(self.player, {"color": "#ff6b6b"})

        sent = {call.args[0]: call.args[1] for call in group_send.call_args_list}
        self.assertEqual(set(sent), {self.table.gm_group, self.table.players_group})
        self.assertEqual(
            sent[self.table.players_group]["looks"]["colors"],
            {str(self.player.pk): "#ff6b6b"},
        )

        # The player chose the default frame on purpose (``frames_unset``).
        with self.captureOnCommitCallbacks(execute=True):
            preferences.save_preferences(self.player, {"token_frame": "classic"})
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            preferences.save_preferences(self.player, {"color": "#ff6b6b"})
            preferences.save_preferences(self.player, {"cursor_style": "arrow"})
            preferences.save_preferences(self.player, {"token_frame": "classic"})
            preferences.save_preferences(self.player, {"ping_style": "ripple"})
            preferences.save_preferences(self.player, {"trail_style": "trails:steps"})
            preferences.save_preferences(
                self.stranger, {"token_frame": "token-frames:neon"}
            )
            preferences.save_preferences(
                self.stranger, {"trail_style": "sea-pack:wake"}
            )
        group_send.assert_not_called()

    @patch("taflor_server.protocol.group_send")
    def test_choosing_the_default_frame_on_purpose_is_sent(self, group_send):
        # The default frame chosen on purpose reads as before ("classic"), yet
        # the user leaves ``frames_unset``: a skin's frame no longer applies.
        # Likewise for a frame chosen over one no plugin offers any more.
        UserPrefs.objects.create(
            user=self.player, values={"token-frames.frame": "retired:frame"}
        )
        for user in (self.gm, self.player):
            with self.subTest(user=user):
                group_send.reset_mock()
                with self.captureOnCommitCallbacks(execute=True):
                    preferences.save_preferences(user, {"token_frame": "classic"})

                sent = {
                    call.args[0]: call.args[1] for call in group_send.call_args_list
                }
                self.assertEqual(
                    set(sent), {self.table.gm_group, self.table.players_group}
                )
                looks = sent[self.table.players_group]["looks"]
                self.assertEqual(looks["frames"][str(user.pk)], "classic")
                self.assertNotIn(user.pk, looks["frames_unset"])
                self.assertIn(self.other_player.pk, looks["frames_unset"])

    @patch("taflor_server.protocol.group_send")
    def test_a_new_trail_is_sent_to_the_users_tables(self, group_send):
        for user in (self.player, self.gm):
            with self.subTest(user=user):
                group_send.reset_mock()
                with self.captureOnCommitCallbacks(execute=True):
                    preferences.save_preferences(user, {"trail_style": "trails:sparks"})

                sent = {
                    call.args[0]: call.args[1] for call in group_send.call_args_list
                }
                self.assertEqual(
                    set(sent), {self.table.gm_group, self.table.players_group}
                )
                for message in sent.values():
                    self.assertEqual(message["type"], "looks")
                    self.assertEqual(
                        message["looks"]["trails"][str(user.pk)], "trails:sparks"
                    )

        # Saving the same trail again tells nobody.
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            preferences.save_preferences(self.player, {"trail_style": "trails:sparks"})
        group_send.assert_not_called()


class TablePreferencesViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.url = reverse("table:prefs")

    def post(self, data):
        return self.client.post(
            self.url, json.dumps(data), content_type="application/json"
        )

    def test_get_and_post_the_own_preferences(self):
        set_prefs(self.gm, token_frame="token-frames:gears")
        self.client.force_login(self.player)

        self.assertEqual(
            self.client.get(self.url).json(),
            {
                "token_frame": "classic",
                "ping_style": "ripple",
                "color": "",
                "cursor_style": "arrow",
                "trail_style": "trails:steps",
            },
        )
        response = self.post({"trail_style": "trails:rainbow"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["trail_style"], "trails:rainbow")
        response = self.post({"token_frame": "token-frames:coral"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["token_frame"], "token-frames:coral")
        self.assertEqual(
            self.client.get(self.url).json()["token_frame"], "token-frames:coral"
        )
        # Nobody else's preferences change.
        self.assertEqual(stored_prefs(self.gm)["token_frame"], "token-frames:gears")
        self.assertEqual(UserPrefs.objects.count(), 2)

        # The table page carries the preferences.
        config = self.client.get(self.table.get_absolute_url()).context["config"]
        prefs = config["host"]["prefs"]
        self.assertEqual(prefs["url"], self.url)
        self.assertEqual(prefs["initial"]["token_frame"], "token-frames:coral")
        self.assertEqual(prefs["initial"]["trail_style"], "trails:rainbow")

    def test_invalid_input_is_a_bad_request(self):
        # For logged-in users only.
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(
            self.post({"token_frame": "token-frames:vine"}).status_code, 403
        )

        self.client.force_login(self.player)

        for body in (
            '{"token_frame": "lava"}',
            '{"trail_style": "confetti"}',
            '{"user": 1}',
            "{",
            # A trailing newline once passed the colour check and broke the save (500).
            '{"color": "#aabbcc\\n"}',
        ):
            with self.subTest(body=body):
                response = self.client.post(
                    self.url, body, content_type="application/json"
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.json())
        self.assertFalse(UserPrefs.objects.exists())


class LooksBroadcastTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        set_prefs(
            cls.gm, token_frame="token-frames:runestone", trail_style="sea-pack:wake"
        )

    def join(self, user):
        # No accept-language header, as a browser may send none.
        socket = self.sockets.open(self.table, user, language=None)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def test_state_and_changes_reach_the_other_members(self):
        gm, state = self.join(self.gm)
        self.assertEqual(state["looks"]["gm"], "token-frames:runestone")
        self.assertEqual(state["looks"]["colors"], {})
        # The GM's trail is known to everyone from the start, their own included.
        self.assertEqual(state["looks"]["trails"], {str(self.gm.pk): "sea-pack:wake"})
        self.assertEqual(state["looks"]["frames"][str(self.player.pk)], "classic")
        other, _state = self.join(self.other_player)

        with self.sockets.broadcasts():
            preferences.save_preferences(
                self.player, {"token_frame": "token-frames:celestial"}
            )

        for socket in (gm, other):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "looks")
            self.assertEqual(
                message["looks"]["frames"][str(self.player.pk)],
                "token-frames:celestial",
            )
            self.assertEqual(message["looks"]["gm"], "token-frames:runestone")

        # A player's new trail reaches the GM and the other players live.
        with self.sockets.broadcasts():
            preferences.save_preferences(self.player, {"trail_style": "trails:stars"})

        for socket in (gm, other):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "looks")
            self.assertEqual(
                message["looks"]["trails"],
                {str(self.gm.pk): "sea-pack:wake", str(self.player.pk): "trails:stars"},
            )


@patch("taflor_server.protocol.group_send")
class MemberChangeLooksTests(TestCase):
    """New looks reach a table when its members change (``api.members_changed``)."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def sent_tables(self, group_send):
        return {call.args[0] for call in group_send.call_args_list}

    def test_a_joining_or_leaving_member_resends_the_looks(self, group_send):
        groups = {self.table.gm_group, self.table.players_group}
        set_prefs(self.stranger, token_frame="token-frames:neon")
        seats = self.host.seats[self.table.pk]
        self.addCleanup(seats.update, dict(seats))
        self.addCleanup(seats.clear)
        seat(self, self.stranger, "player")
        with self.captureOnCommitCallbacks(execute=True):
            api.members_changed(self.table)
        self.assertEqual(self.sent_tables(group_send), groups)
        message = group_send.call_args.args[1]
        self.assertEqual(message["type"], "looks")
        self.assertEqual(
            message["looks"]["frames"][str(self.stranger.pk)], "token-frames:neon"
        )

        group_send.reset_mock()
        del self.host.seats[self.table.pk][self.player.pk]
        with self.captureOnCommitCallbacks(execute=True):
            api.members_changed(self.table)
        self.assertEqual(self.sent_tables(group_send), groups)
        message = group_send.call_args.args[1]
        self.assertNotIn(str(self.player.pk), message["looks"]["frames"])

    def test_a_character_changing_hands_resends_its_tokens(self, group_send):
        token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer="tokens",
            name="Hero",
            source=self.character.as_dict(),
        )
        self.addCleanup(
            self.host.provider.change,
            self.character,
            owner_user_ids=(self.player.pk,),
            frame_user_id=self.player.pk,
        )
        self.host.provider.change(
            self.character,
            owner_user_ids=(self.other_player.pk,),
            frame_user_id=self.other_player.pk,
        )
        with self.captureOnCommitCallbacks(execute=True):
            api.object_changed(token)
        upserted = [
            call.args[1]["object"]
            for call in group_send.call_args_list
            if call.args[1]["type"] == "object.upserted"
        ]
        self.assertTrue(upserted)
        for entry in upserted:
            self.assertEqual(entry["id"], str(token.pk))
            self.assertEqual(
                entry["owner"],
                {
                    "user_ids": [self.other_player.pk],
                    "frame_user_id": self.other_player.pk,
                },
            )


class FrameRegistryTest(SimpleTestCase):
    def test_server_and_client_know_the_same_frames(self):
        # The core's classic ring, sea-pack's seafaring frames under its prefix
        # (D18), the token-frames plugin's builders under the ids its manifest
        # declares.
        root = Path(preferences.__file__).parent
        core = (
            root / "static" / "table" / "js" / "objects" / "tokenFrames.js"
        ).read_text(encoding="utf-8")
        sea = (root / "plugins" / "sea-pack" / "tokenFrames.js").read_text(
            encoding="utf-8"
        )
        sea_manifest = json.loads(
            (root / "plugins" / "sea-pack" / "table-plugin.json").read_text(
                encoding="utf-8"
            )
        )
        plugin = (root / "plugins" / "token-frames" / "frames.js").read_text(
            encoding="utf-8"
        )
        manifest = json.loads(
            (root / "plugins" / "token-frames" / "table-plugin.json").read_text(
                encoding="utf-8"
            )
        )
        builders = re.compile(r"^  (\w+)\(o\) \{$", re.MULTILINE)

        self.assertIn('const DEFAULT_FRAME = "classic";', core)
        self.assertEqual(
            builders.findall(sea), sea_manifest["contributes"]["tokenFrames"]
        )
        self.assertEqual(
            tuple(f"sea-pack:{name}" for name in builders.findall(sea)),
            plugin_ids("sea-pack", "tokenFrames"),
        )
        self.assertEqual(
            tuple(builders.findall(plugin)),
            tuple(manifest["contributes"]["tokenFrames"]),
        )
        self.assertEqual(
            preferences.TOKEN_FRAMES,
            (
                "classic",
                *plugin_ids("sea-pack", "tokenFrames"),
                *(
                    f"token-frames:{name}"
                    for name in manifest["contributes"]["tokenFrames"]
                ),
            ),
        )
        self.assertEqual(len(set(preferences.TOKEN_FRAMES)), 31)

    def test_server_and_client_know_the_same_ping_styles(self):
        # The core registers the ripple, the bundled pings plugin the styles its
        # manifest declares, sea-pack its seafaring ones, each under its prefix.
        root = Path(preferences.__file__).parent
        core = (root / "static" / "table" / "js" / "Ping.js").read_text(
            encoding="utf-8"
        )
        sea = (root / "plugins" / "sea-pack" / "pings.js").read_text(encoding="utf-8")
        plugin = (root / "plugins" / "pings" / "styles.js").read_text(encoding="utf-8")
        manifest = json.loads(
            (root / "plugins" / "pings" / "table-plugin.json").read_text(
                encoding="utf-8"
            )
        )
        markups = re.compile(r"^  (\w+): \(\) =>", re.MULTILINE)

        self.assertIn('const DEFAULT_STYLE = "ripple";', core)
        self.assertEqual(
            tuple(f"sea-pack:{name}" for name in markups.findall(sea)),
            plugin_ids("sea-pack", "pingStyles"),
        )
        self.assertEqual(
            tuple(markups.findall(plugin)),
            tuple(manifest["contributes"]["pingStyles"]),
        )
        self.assertEqual(
            preferences.PING_STYLES,
            (
                "ripple",
                *(f"pings:{name}" for name in manifest["contributes"]["pingStyles"]),
                *plugin_ids("sea-pack", "pingStyles"),
            ),
        )
        labels = table_labels()
        for style in preferences.PING_STYLES:
            with self.subTest(style=style):
                self.assertIn(f"ping.style.{style.rpartition(':')[2]}", labels)

    def test_the_style_lists_keep_their_names(self):
        # The lists moved to the plugins' manifests (S4-E4b); the module names
        # stay, and every plugin's entry is stored under its prefix (N1).
        self.assertEqual(
            preferences.PING_STYLES,
            (
                "ripple",
                "pings:beacon",
                "pings:starburst",
                "pings:crosshair",
                "pings:heart",
                "pings:runes",
                "pings:splash",
                "pings:lightning",
                "pings:arrow",
                "pings:flame",
                "pings:compass",
                "pings:portal",
                "pings:bell",
                "pings:eye",
                "pings:feather",
                "sea-pack:anchor",
                "sea-pack:cannonball",
                "sea-pack:spyglass",
            ),
        )
        self.assertEqual(
            preferences.CURSOR_STYLES,
            (
                "arrow",
                "cursors:hand",
                "cursors:crosshair",
                "cursors:orb",
                "cursors:quill",
                "cursors:wand",
                "cursors:comet",
                "cursors:rune",
                "cursors:compass",
                "cursors:pixel",
                "cursors:sword",
                "cursors:magnifier",
                "cursors:lantern",
                "cursors:wisp",
                "cursors:eye",
                "sea-pack:cutlass",
                "sea-pack:spyglass",
                "sea-pack:hook",
            ),
        )
        # The wake (sea-pack's) is listed after the plugin's trails.
        self.assertEqual(
            sorted(preferences.TRAIL_STYLES),
            sorted(
                (
                    "none",
                    "trails:steps",
                    "trails:stars",
                    "trails:sparks",
                    "trails:rainbow",
                    "sea-pack:wake",
                    "trails:paws",
                    "trails:hooves",
                    "trails:hearts",
                    "trails:petals",
                    "trails:blood",
                    "trails:ghosts",
                )
            ),
        )
        self.assertEqual(
            (
                preferences.DEFAULT_PING_STYLE,
                preferences.DEFAULT_CURSOR_STYLE,
                preferences.DEFAULT_TRAIL_STYLE,
            ),
            ("ripple", "arrow", "trails:steps"),
        )

    def test_every_trail_style_has_a_label_and_the_default_is_one(self):
        # token_motion_client.mjs prints the client's TOKEN_TRAIL_STYLES, and
        # test_js_clients compares them with these.
        self.assertIn(preferences.DEFAULT_TRAIL_STYLE, preferences.TRAIL_STYLES)
        labels = table_labels()
        for style in preferences.TRAIL_STYLES:
            with self.subTest(style=style):
                self.assertIn(f"trail.{style.rpartition(':')[2]}", labels)

    def test_every_trail_style_has_a_rule_in_the_stylesheet(self):
        # A style without one would be drawn as invisible marks. The bundled
        # trails plugin registers the trails of its data file (trails.css),
        # sea-pack the wake (main.js, sea-pack.css).
        root = Path(preferences.__file__).parent
        sea_pack = root / "plugins" / "sea-pack"
        sea_manifest = json.loads(
            (sea_pack / "table-plugin.json").read_text(encoding="utf-8")
        )
        plugin = root / "plugins" / "trails"
        manifest = json.loads(
            (plugin / "table-plugin.json").read_text(encoding="utf-8")
        )
        data = json.loads((plugin / "trails.json").read_text(encoding="utf-8"))
        sea = tuple(
            f"sea-pack:{name}" for name in sea_manifest["contributes"]["trails"]
        )
        self.assertIn(
            'registry.trails.register("wake", ', (sea_pack / "main.js").read_text()
        )

        self.assertEqual(sea, plugin_ids("sea-pack", "trails"))
        self.assertEqual(manifest["contributes"]["trails"]["names"], list(data))
        trails = tuple(f"trails:{name}" for name in data)
        # sea-pack (a client plugin) loads before the trails skin, as the
        # core's wake came first before it.
        self.assertEqual(preferences.TRAIL_STYLES, ("none", *sea, *trails))
        sheets = {name: sea_pack / "sea-pack.css" for name in sea} | {
            name: plugin / "trails.css" for name in trails
        }
        for name, sheet in sheets.items():
            with self.subTest(style=name):
                # A class names an id with ``--`` for its colon (cssId, D6).
                selector = re.escape(name.replace(":", "--"))
                self.assertRegex(
                    sheet.read_text(encoding="utf-8"),
                    rf"\n\.table-token-trail--{selector}(::before|::after)?[ ,{{]",
                )

    def test_every_frame_but_classic_has_a_builder_and_colours(self):
        # sea-pack's frames draw in its tokenFrames.js and sea-pack.css, the
        # token-frames plugin's in its frames.js and frames.css.
        root = Path(preferences.__file__).parent
        plugin = root / "plugins" / "token-frames"
        sea_pack = root / "plugins" / "sea-pack"
        places = {
            frame: (sea_pack / "tokenFrames.js", sea_pack / "sea-pack.css")
            for frame in plugin_ids("sea-pack", "tokenFrames")
        }
        for frame in preferences.TOKEN_FRAMES[1:]:
            script, css = places.get(
                frame, (plugin / "frames.js", plugin / "frames.css")
            )
            with self.subTest(frame=frame):
                self.assertRegex(
                    script.read_text(encoding="utf-8"),
                    rf"\n  {frame.rpartition(':')[2]}\(o\) \{{",
                )
                self.assertIn(
                    f'.table-token[data-frame="{frame.replace(":", "--")}"] {{',
                    css.read_text(encoding="utf-8"),
                )
                self.assertIn(f"frame.{frame.rpartition(':')[2]}", table_labels())


class ActingMembersLooksTests(TestCase):
    """Every game master of a table is in its looks, for everyone."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.colleague = make_user("second-gm")
        seat(cls, cls.colleague, "gm")
        cls.former = make_user("former-gm")
        set_prefs(cls.gm, token_frame="token-frames:arcane", color="#aa0000")
        set_prefs(
            cls.colleague,
            token_frame="token-frames:neon",
            color="#112233",
            trail_style="sea-pack:wake",
        )
        set_prefs(cls.former, color="#445566")
        set_prefs(cls.stranger, color="#778899", trail_style="trails:stars")

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_every_game_master_is_in_the_looks(self):
        # One query for the members, one for all their preferences, however
        # many game masters the table has.
        with self.assertNumQueries(2):
            looks = preferences.table_looks(self.table)

        self.assertEqual(
            looks["colors"],
            {str(self.gm.pk): "#aa0000", str(self.colleague.pk): "#112233"},
        )
        self.assertEqual(looks["trails"], {str(self.colleague.pk): "sea-pack:wake"})
        # The GM's tokens wear one frame for everyone: the first GM's.
        self.assertEqual(
            (looks["gm"], looks["gm_id"]), ("token-frames:arcane", self.gm.pk)
        )
        self.assertEqual(looks["frames"][str(self.colleague.pk)], "token-frames:neon")

    @patch("taflor_server.protocol.group_send")
    def test_a_second_gms_change_reaches_the_open_tables(self, group_send):
        groups = {self.table.gm_group, self.table.players_group}

        def save(user, data):
            group_send.reset_mock()
            with self.captureOnCommitCallbacks(execute=True):
                preferences.save_preferences(user, data)
            return {call.args[0]: call.args[1] for call in group_send.call_args_list}

        # Another table is open all along: the colleague is nobody there, so
        # none of their changes may reach it.
        elsewhere = make_table(seats={"elsewhere-gm": "gm"}).table
        presence.join(
            elsewhere,
            "elsewhere",
            presence.entry_for(make_user("elsewhere-gm"), "gm"),
        )
        self.assertEqual(presence.tables_with_people([elsewhere.pk]), [elsewhere.pk])

        # Nobody has the table open: nobody to tell (it gets the looks when
        # opened).
        self.assertEqual(save(self.colleague, {"color": "#00aa00"}), {})

        presence.join(self.table, "socket", presence.entry_for(self.gm, "gm"))
        sent = save(self.colleague, {"color": "#0000aa"})
        self.assertEqual(set(sent), groups)
        for message in sent.values():
            self.assertEqual(message["type"], "looks")
            self.assertEqual(
                message["looks"]["colors"][str(self.colleague.pk)], "#0000aa"
            )
        # Back to the automatic colour: gone from the looks, for everyone at once.
        sent = save(self.colleague, {"color": ""})
        self.assertNotIn(
            str(self.colleague.pk), sent[self.table.gm_group]["looks"]["colors"]
        )
        sent = save(self.colleague, {"trail_style": "none"})
        self.assertEqual(
            sent[self.table.gm_group]["looks"]["trails"],
            {str(self.colleague.pk): "none"},
        )
        # Their frame is theirs to choose, but the GM's tokens keep the first GM's.
        sent = save(self.colleague, {"token_frame": "token-frames:gears"})
        self.assertEqual(
            sent[self.table.gm_group]["looks"]["gm"], "token-frames:arcane"
        )

        # Who is no member has nothing to do with the table.
        self.assertEqual(save(self.stranger, {"color": "#123456"}), {})
        presence.leave(self.table, "socket")
        self.assertEqual(save(self.colleague, {"color": "#00aa00"}), {})


class SecondGameMasterLooksTests(TableSocketTestMixin, TestCase):
    """Two game masters at a table see each other's choices."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.colleague = make_user("second-gm")
        seat(cls, cls.colleague, "gm")
        set_prefs(cls.gm, token_frame="token-frames:arcane")
        set_prefs(
            cls.colleague,
            token_frame="token-frames:neon",
            color="#112233",
            trail_style="sea-pack:wake",
        )

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)

    def join(self, user):
        socket = self.sockets.open(self.table, user, language=None)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def next_looks(self, socket):
        while True:
            message = socket.receive_json_from()
            if message["type"] == "looks":
                return message["looks"]

    def test_looks_on_connect_and_live_changes(self):
        author, state = self.join(self.gm)
        # Known before the colleague ever connects.
        self.assertEqual(state["looks"]["colors"], {str(self.colleague.pk): "#112233"})
        self.assertEqual(
            state["looks"]["trails"], {str(self.colleague.pk): "sea-pack:wake"}
        )
        colleague, state = self.join(self.colleague)
        self.assertEqual(state["me"]["is_gm"], True)
        self.assertEqual(
            state["looks"]["trails"], {str(self.colleague.pk): "sea-pack:wake"}
        )
        self.assertEqual(
            (state["looks"]["gm"], state["looks"]["gm_id"]),
            ("token-frames:arcane", self.gm.pk),
        )

        # The colleague's change reaches the author, and their own client is
        # told by the server like everyone else's.
        with self.sockets.broadcasts():
            preferences.save_preferences(
                self.colleague, {"trail_style": "trails:sparks", "color": ""}
            )
        for socket in (author, colleague):
            looks = self.next_looks(socket)
            self.assertEqual(looks["trails"], {str(self.colleague.pk): "trails:sparks"})
            self.assertEqual(looks["colors"], {})

        # Their frame never goes on the GM's tokens.
        with self.sockets.broadcasts():
            preferences.save_preferences(
                self.colleague, {"token_frame": "token-frames:gears"}
            )
        for socket in (author, colleague):
            looks = self.next_looks(socket)
            self.assertEqual(
                (looks["gm"], looks["gm_id"]), ("token-frames:arcane", self.gm.pk)
            )
