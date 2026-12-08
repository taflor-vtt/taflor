"""The GM's image showcase: a token source's whole picture or an image object,
shown to everyone."""

from unittest import mock

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse

from taflor_server import fog, protocol
from taflor_server.models import Table, TableObject
from taflor_server.shaping import shape
from taflor_server.testing.fixtures import make_game, make_object
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.test_fog import GRID
from taflor_server.tests.utils import (
    add_source,
    create_table_world,
    has_message,
    image_bytes,
    make_public,
)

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
        cache.delete(protocol._showcase_key(self.table.pk))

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
            protocol._showcase_key(self.table.pk),
            {"showcase": showcase, "object": None},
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


def make_image(table, **fields):
    """An image object of ``table`` with an uploaded file."""
    obj = TableObject(table=table, kind="image", **fields)
    obj.file.save("letter.png", ContentFile(image_bytes()), save=False)
    obj.save()
    return obj


class ImageShowcaseTests(TableSocketTestMixin, TestCase):
    """An image object of the table, shown by its id: only one players see."""

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.letter = cls.image(name="Letter")

    @classmethod
    def image(cls, table=None, **fields):
        return make_image(table or cls.table, **fields)

    def setUp(self):
        super().setUp()
        cache.delete(protocol._showcase_key(self.table.pk))

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        self.assertEqual(socket.receive_json_from()["type"], "state")
        return socket

    def show(self, socket, obj_id):
        socket.send_json_to({"type": "showcase.show", "id": str(obj_id)})
        return socket.receive_json_from()

    def assert_refused(self, gm, player, obj_id, code):
        message = self.show(gm, obj_id)
        self.assertEqual((message["type"], message["code"]), ("error", code))
        self.assertTrue(player.receive_nothing())
        self.assertIsNone(protocol.get_showcase(self.table))
        return message

    def test_gm_shows_an_image_to_everyone(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        message = self.show(gm, self.letter.pk)

        showcase = message["showcase"]
        self.assertEqual(
            {**showcase, "key": ""},
            {
                "key": "",
                "kind": "image",
                "name": "Letter",
                "image_url": self.letter.file.url,
            },
        )
        self.assertEqual(player.receive_json_from(), message)
        self.assertEqual(protocol.get_showcase(self.table), showcase)
        # A player who joins later gets it with the state; hide reaches everyone.
        later = self.sockets.open(self.table, self.other_player)
        self.assertTrue(later.connect()[0])
        self.assertEqual(later.receive_json_from()["showcase"], showcase)
        gm.send_json_to({"type": "showcase.hide"})
        self.assertIsNone(gm.receive_json_from()["showcase"])
        self.assertIsNone(player.receive_json_from()["showcase"])

    def test_players_and_viewers_may_not_show_an_image(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        player.send_json_to({"type": "showcase.show", "id": str(self.letter.pk)})
        error = player.receive_json_from()
        self.assertEqual(
            (error["message"], error["code"]),
            ("only the game master may do this", protocol.ROLE_DENIED),
        )
        # At a public game a stranger watches as a viewer, who changes nothing.
        make_public(self)
        viewer = self.join(self.stranger)
        viewer.send_json_to({"type": "showcase.show", "id": str(self.letter.pk)})
        self.assertEqual(viewer.receive_json_from()["code"], protocol.ROLE_VIEWER)
        self.assertTrue(gm.receive_nothing())
        self.assertIsNone(protocol.get_showcase(self.table))

    def test_hidden_images_and_gm_info_stay_with_the_gm(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        hidden = self.image(name="Secret map", hidden=True)
        info = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_GMINFO, name="Plan"
        )
        message = self.assert_refused(gm, player, hidden.pk, protocol.ROLE_DENIED)
        self.assertEqual(
            message["message"],
            "players don't see all of this image: reveal it to them first",
        )
        self.assertEqual(
            self.assert_refused(gm, player, info.pk, protocol.PAYLOAD_INVALID)[
                "message"
            ],
            "only an image can be shown to everyone",
        )
        # Shown again once the GM reveals it.
        TableObject.objects.filter(pk=hidden.pk).update(hidden=False)
        self.assertEqual(self.show(gm, hidden.pk)["showcase"]["name"], "Secret map")

    def test_only_images_of_this_table_with_a_picture(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        note = TableObject.objects.create(table=self.table, kind="note", name="Note")
        token = TableObject.objects.create(
            table=self.table, kind="token", layer="tokens", name="Token"
        )
        blank = TableObject.objects.create(table=self.table, kind="image", name="Blank")
        elsewhere = self.image(Table.objects.create(game=self.game, name="Other"))
        for obj_id, code in (
            (note.pk, protocol.PAYLOAD_INVALID),
            (token.pk, protocol.PAYLOAD_INVALID),
            (blank.pk, protocol.PAYLOAD_INVALID),
            (elsewhere.pk, protocol.OBJECT_UNKNOWN),
            ("not-a-uuid", protocol.OBJECT_UNKNOWN),
        ):
            with self.subTest(obj_id=obj_id):
                self.assert_refused(gm, player, obj_id, code)

    def test_the_fog_keeps_what_players_havent_explored(self):
        """An image in unexplored fog, and a battlemap image whose own fog
        isn't explored everywhere, are refused; a fully explored one shows."""
        gm = self.join(self.gm)
        player = self.join(self.player)
        battlemap = self.image(
            name="Cellar",
            layer=TableObject.LAYER_MAP,
            width=1000,
            height=1000,
            data={"grid": GRID, "fog": {"enabled": True}},
        )
        handout = self.image(name="Note in the dark", x=800, y=800, width=50, height=50)
        fog.refresh_fogged(self.table)
        handout.refresh_from_db()
        self.assertTrue(handout.fogged)

        self.assert_refused(gm, player, handout.pk, protocol.ROLE_DENIED)
        self.assert_refused(gm, player, battlemap.pk, protocol.ROLE_DENIED)
        # A map-layer image is never fogged, but the fog covers it on the
        # table: refused under the fog, shown beside the fog map.
        floor_plan = self.image(
            name="Floor plan",
            layer=TableObject.LAYER_MAP,
            x=800,
            y=800,
            width=50,
            height=50,
        )
        self.assert_refused(gm, player, floor_plan.pk, protocol.ROLE_DENIED)
        TableObject.objects.filter(pk=floor_plan.pk).update(x=1200, y=1200)
        self.assertEqual(self.show(gm, floor_plan.pk)["showcase"]["name"], "Floor plan")
        player.receive_json_from()

        mask = fog.Mask.for_box(battlemap.width, battlemap.height)
        mask.bits = (1 << mask.cols * mask.rows) - 1
        self.assertTrue(mask.fully_explored())
        TableObject.objects.filter(pk=battlemap.pk).update(fog_explored=mask.encode())
        self.assertEqual(self.show(gm, battlemap.pk)["showcase"]["name"], "Cellar")
        # Fog switched off: nothing is left to explore.
        TableObject.objects.filter(pk=battlemap.pk).update(
            fog_explored=b"", data={"grid": GRID, "fog": {"enabled": False}}
        )
        player.receive_json_from()
        self.assertEqual(self.show(gm, battlemap.pk)["showcase"]["name"], "Cellar")


class ImageShowcaseClosesTests(TableSocketTestMixin, TestCase):
    """The showcase of an image closes for everyone once players lose it:
    hidden, in the fog, under a battlemap's fog again, deleted or with
    another file. Who joins later gets no showcase."""

    @classmethod
    def image(cls, **fields):
        return make_image(cls.table, **fields)

    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        # A fog map with nothing explored; the letter lies beside it.
        cls.battlemap = cls.image(
            name="Cellar",
            layer=TableObject.LAYER_MAP,
            width=1000,
            height=1000,
            data={"grid": GRID, "fog": {"enabled": True}},
        )
        cls.letter = cls.image(name="Letter", x=1200, y=1200, width=50, height=50)

    def setUp(self):
        super().setUp()
        protocol.set_showcase(self.table, None)
        self.gm_socket = ImageShowcaseTests.join(self, self.gm)
        self.player_socket = ImageShowcaseTests.join(self, self.player)

    def show(self, obj):
        self.gm_socket.send_json_to({"type": "showcase.show", "id": str(obj.pk)})
        message = self.gm_socket.receive_json_from()
        self.assertEqual(message["type"], "showcase", message)
        self.assertEqual(self.player_socket.receive_json_from(), message)
        self.assertEqual(protocol.showcase_object(self.table.pk)["id"], str(obj.pk))
        return message["showcase"]

    def assert_closed(self):
        """Everyone got ``showcase: null``, and so does a player who joins."""
        closed = has_message("showcase", showcase=None)
        for socket in (self.gm_socket, self.player_socket):
            self.assertTrue(closed(receive_until(socket, closed)))
        self.assertIsNone(protocol.get_showcase(self.table))
        self.assertIsNone(protocol.showcase_object(self.table.pk))
        later = self.sockets.open(self.table, self.other_player)
        self.assertTrue(later.connect()[0])
        self.assertIsNone(later.receive_json_from()["showcase"])

    def update(self, obj, patch):
        self.gm_socket.send_json_to(
            {"type": "object.update", "id": str(obj.pk), "patch": patch}
        )

    def test_hiding_the_image_closes_it(self):
        self.show(self.letter)
        self.update(self.letter, {"hidden": True})
        self.assert_closed()

    def test_moving_it_into_the_fog_closes_it(self):
        self.show(self.letter)
        self.update(self.letter, {"x": 800, "y": 800})
        self.assert_closed()

    def test_a_map_layer_image_moved_under_the_fog_closes_it(self):
        TableObject.objects.filter(pk=self.letter.pk).update(
            layer=TableObject.LAYER_MAP
        )
        self.show(self.letter)
        self.update(self.letter, {"x": 800, "y": 800})
        self.assert_closed()

    def test_a_battlemap_whose_fog_is_reset_closes_it(self):
        mask = fog.Mask.for_box(self.battlemap.width, self.battlemap.height)
        mask.bits = (1 << mask.cols * mask.rows) - 1
        TableObject.objects.filter(pk=self.battlemap.pk).update(
            fog_explored=mask.encode()
        )
        self.show(self.battlemap)
        self.gm_socket.send_json_to({"type": "fog.reset", "id": str(self.battlemap.pk)})
        self.assert_closed()

    def test_deleting_the_image_closes_it(self):
        self.show(self.letter)
        self.gm_socket.send_json_to(
            {"type": "object.delete", "id": str(self.letter.pk)}
        )
        self.assert_closed()

    def test_another_file_closes_it(self):
        self.show(self.letter)
        with self.captureOnCommitCallbacks(execute=True):
            self.letter.file.save("other.png", ContentFile(image_bytes()))
        self.assert_closed()

    def test_the_watch_and_the_showcase_are_one_cache_entry(self):
        """The watched image lives in the showcase's own cache entry: an
        eviction (LocMemCache's cull, Redis' maxmemory) drops both at once,
        so no showcase is ever left without its watch."""
        showcase = self.show(self.letter)
        key = protocol._showcase_key(self.table.pk)
        self.assertEqual(
            cache.get(key),
            {
                "showcase": showcase,
                "object": {"id": str(self.letter.pk), "file": self.letter.file.name},
            },
        )
        self.assertEqual(
            protocol.showcase_object(self.table.pk),
            {
                "key": showcase["key"],
                "id": str(self.letter.pk),
                "file": self.letter.file.name,
            },
        )
        # The state carries the payload only.
        later = self.sockets.open(self.table, self.other_player)
        self.assertTrue(later.connect()[0])
        self.assertEqual(later.receive_json_from()["showcase"], showcase)
        later.disconnect()
        # Evicted: the showcase and its watch are gone together.
        cache.delete(key)
        self.assertIsNone(protocol.get_showcase(self.table))
        self.assertIsNone(protocol.showcase_object(self.table.pk))
        # A value of the old shape (a bare payload) counts as no showcase.
        cache.set(key, showcase)
        self.assertIsNone(protocol.get_showcase(self.table))

    def test_other_changes_keep_it(self):
        """A move beside the fog, a new name, another object's change and a
        source showcase's later save of the image keep or don't watch it."""
        showcase = self.show(self.letter)
        self.update(self.letter, {"x": 1300, "name": "Old letter"})
        note = TableObject.objects.create(table=self.table, kind="note", name="Note")
        self.gm_socket.send_json_to({"type": "object.delete", "id": str(note.pk)})
        for socket in (self.gm_socket, self.player_socket):
            self.assertFalse(
                any(message["type"] == "showcase" for message in socket.receive_all())
            )
        self.assertEqual(protocol.get_showcase(self.table), showcase)
        # Another showcase replaces it: the letter is no longer watched.
        npc = add_source(self, "character", "Innkeeper", image_url=INN)
        self.gm_socket.send_json_to({"type": "showcase.show", "source": npc.as_dict()})
        self.gm_socket.receive_json_from()
        self.player_socket.receive_json_from()
        self.assertIsNone(protocol.showcase_object(self.table.pk))
        self.update(self.letter, {"hidden": True})
        for socket in (self.gm_socket, self.player_socket):
            self.assertFalse(
                any(message["type"] == "showcase" for message in socket.receive_all())
            )
        self.assertEqual(protocol.get_showcase(self.table)["name"], "Innkeeper")
