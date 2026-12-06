"""The GM's image showcase: a token source's whole picture, shown to everyone."""

from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from taflor_server import protocol
from taflor_server.models import Table
from taflor_server.shaping import shape
from taflor_server.testing.fixtures import make_game, make_object
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import add_source, create_table_world, make_public

INN = "/media/sources/inn.png"
INN_PORTRAIT = "/media/sources/inn-portrait.png"
WOLF = "/media/sources/wolf.png"


class ShowcaseTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        # The portrait is the whole picture; the token shows its own.
        cls.npc = add_source(
            cls, "character", "Innkeeper", image_url=INN, portrait_url=INN_PORTRAIT
        )
        cls.foe = add_source(cls, "foe", "Wolf", image_url=WOLF)
        cls.statue = add_source(cls, "character", "Statue")
        cls.host.provider.change(
            cls.character,
            portrait_url="/media/sources/hero.png",
            private_portrait=True,
        )
        cls.foreign_npc = cls.host.provider.add(
            make_game(), "character", "Stranger", image_url=INN
        )

    def setUp(self):
        super().setUp()
        cache.delete(protocol._showcase_key(self.table))

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def show(self, socket, ref):
        socket.send_json_to({"type": "showcase.show", "source": ref.as_dict()})
        return socket.receive_json_from()

    def test_full_portrait_follows_token_visibility(self):
        """The private viewer's whole portrait is fetched for a linked token
        the user sees: the GM every token, a player only visible ones; tokens
        never carry it."""
        visible = make_object(
            self.table, kind="token", name="Innkeeper", source=self.npc
        )
        hidden = make_object(
            self.table,
            kind="token",
            name="Hidden innkeeper",
            source=self.npc,
            hidden=True,
        )
        foe = make_object(self.table, kind="token", name="Wolf", source=self.foe)
        hidden_foe = make_object(
            self.table, kind="token", name="Hidden wolf", source=self.foe, hidden=True
        )
        hero = make_object(self.table, kind="token", name="Hero", source=self.character)
        plain = make_object(self.table, kind="token", name="Lantern")
        self.assertEqual(shape(visible, True)["url"], INN)
        self.assertNotIn(INN_PORTRAIT, str(shape(visible, True)))

        def portrait(user, token):
            self.client.force_login(user)
            return self.client.get(
                reverse(
                    "table:portrait",
                    kwargs={"pk": self.table.pk, "object_id": token.pk},
                )
            )

        self.assertEqual(
            portrait(self.player, visible).json()["image_url"], INN_PORTRAIT
        )
        self.assertEqual(portrait(self.gm, hidden).json()["image_url"], INN_PORTRAIT)
        # Without a portrait the token's picture is the whole one.
        self.assertEqual(portrait(self.player, foe).json()["image_url"], WOLF)
        self.assertEqual(portrait(self.gm, hidden_foe).json()["image_url"], WOLF)
        # A private portrait: its owner and the GM only (the provider decides).
        for user, url in (
            (self.player, "/media/sources/hero.png"),
            (self.gm, "/media/sources/hero.png"),
            (self.other_player, None),
        ):
            with self.subTest(user=user.username):
                self.assertEqual(portrait(user, hero).json()["image_url"], url)
        # A token of another table is unknown here.
        other = make_object(
            Table.objects.create(game=self.game, name="Other"),
            kind="token",
            name="Innkeeper elsewhere",
            source=self.npc,
        )
        make_public(self)
        # At a public game the stranger is a viewer and sees what players see;
        # at a private one, nothing.
        for user, token, status in (
            (self.gm, other, 404),
            (self.player, hidden, 404),
            (self.player, hidden_foe, 404),
            (self.gm, plain, 404),
            (self.stranger, visible, 200),
            (self.stranger, hidden, 404),
        ):
            with self.subTest(user=user.username, token=token.name):
                self.assertEqual(portrait(user, token).status_code, status)
        make_public(self, False)
        self.assertEqual(portrait(self.stranger, visible).status_code, 403)

    def test_gm_shows_an_image_to_everyone(self):
        gm, state = self.join(self.gm)
        self.assertIsNone(state["showcase"])
        player, _state = self.join(self.player)

        message = self.show(gm, self.npc)

        # The whole picture, not the token's; a new key for every showcase.
        self.assertEqual(message["type"], "showcase")
        key = message["showcase"].pop("key")
        self.assertRegex(key, r"^[0-9a-f]{32}$")
        self.assertEqual(
            message["showcase"],
            {"kind": "character", "name": "Innkeeper", "image_url": INN_PORTRAIT},
        )
        self.assertEqual(
            player.receive_json_from(),
            {**message, "showcase": {**message["showcase"], "key": key}},
        )
        self.assertNotEqual(self.show(gm, self.npc)["showcase"]["key"], key)

    def test_the_picture_is_the_one_the_gm_may_see(self):
        gm, _state = self.join(self.gm)

        def shown(source):
            showcase = self.show(gm, source)["showcase"]
            return showcase["kind"], showcase["name"], showcase["image_url"]

        # A foe without a portrait shows its token picture.
        self.assertEqual(shown(self.foe), ("foe", "Wolf", WOLF))
        # The GM sees a player's private portrait.
        self.assertEqual(
            shown(self.character),
            ("character", "Player character", "/media/sources/hero.png"),
        )
        # A source without any picture shows a card with its name's initial.
        self.assertEqual(shown(self.statue), ("character", "Statue", None))
        self.assertIsNone(protocol.get_showcase(self.table)["image_url"])

    def test_it_asks_the_provider_for_1600_px(self):
        gm, _state = self.join(self.gm)
        provider = type(self.host.provider)
        with mock.patch.object(provider, "image", return_value="/big.png") as image:
            self.assertEqual(
                self.show(gm, self.npc)["showcase"]["image_url"], "/big.png"
            )
        self.assertEqual(image.call_args.args[-1], 1600)

    def test_players_may_not_show_or_hide(self):
        gm, _state = self.join(self.gm)
        player, _state = self.join(self.player)
        for message in (
            {"type": "showcase.show", "source": self.character.as_dict()},
            {"type": "showcase.hide"},
        ):
            with self.subTest(message=message["type"]):
                player.send_json_to(message)
                error = player.receive_json_from()
                self.assertEqual(error["message"], "only the game master may do this")
        self.assertTrue(gm.receive_nothing())

    def test_only_sources_of_this_game(self):
        gm, _state = self.join(self.gm)
        player, _state = self.join(self.player)
        npc = self.npc.as_dict()
        for fields in (
            {"source": self.foreign_npc.as_dict()},
            {"source": {**npc, "id": "999999"}},
            {"source": {**npc, "provider": "other"}},
            {"source": {"provider": "fake", "kind": "character"}},
            {"source": "1"},
            {"source": True},
            {"source": None},
            {},
            {"image_url": "https://evil.example/x.png"},
            {"source": []},
        ):
            with self.subTest(fields=fields):
                gm.send_json_to({"type": "showcase.show", **fields})
                self.assertEqual((gm.receive_json_from())["type"], "error")
        self.assertTrue(player.receive_nothing())
        self.assertIsNone(protocol.get_showcase(self.table))

    def test_hide_reaches_everyone_and_reconnects_restore_the_showcase(self):
        gm, _state = self.join(self.gm)
        showcase = self.show(gm, self.npc)["showcase"]

        # A player who joins (or reconnects) later gets it with the state.
        player, state = self.join(self.player)
        self.assertEqual(state["showcase"], showcase)
        player.disconnect()
        player, state = self.join(self.player)
        self.assertEqual(state["showcase"], showcase)

        gm.send_json_to({"type": "showcase.hide"})
        hidden = {"type": "showcase", "showcase": None}
        self.assertEqual(gm.receive_json_from(), hidden)
        self.assertEqual(player.receive_json_from(), hidden)
        _socket, state = self.join(self.player)
        self.assertIsNone(state["showcase"])

        # A forgotten showcase expires.
        with mock.patch.object(protocol, "cache") as fake_cache:
            protocol.set_showcase(self.table, showcase)
        fake_cache.set.assert_called_once_with(
            protocol._showcase_key(self.table),
            showcase,
            timeout=12 * 60 * 60,
        )

    def test_strangers_never_see_it(self):
        gm, _state = self.join(self.gm)
        self.show(gm, self.npc)
        socket = self.sockets.open(self.table, self.stranger, language=None)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        self.assertEqual(
            socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )
        socket.disconnect()
