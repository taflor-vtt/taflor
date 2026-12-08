"""Long objects in fog of war (M3-15): a path, measure, image or note is in the
fog when any part of its box is, so one drawn from explored ground into the fog
never shows players the hidden part. Tokens and dice go by their centre."""

import importlib
from unittest import mock

from django.apps import apps
from django.test import SimpleTestCase, TestCase
from django.utils import translation

from taflor_server import fog, operations, protocol
from taflor_server.models import TableObject
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.test_fog import GRID, allow, battlemap
from taflor_server.tests.test_fog_players import (
    deleted_ids,
    fog_world,
    upserted_ids,
)


def thing(test, kind, x, y, width, height, **fields):
    """An object of ``kind`` with its box at x/y, saved without fog bookkeeping."""
    layer = fields.pop("layer", TableObject.LAYER_OBJECTS)
    return TableObject.objects.create(
        table=test.table,
        kind=kind,
        layer=layer,
        x=x,
        y=y,
        width=width,
        height=height,
        **fields,
    )


class UnexploredUnderTests(SimpleTestCase):
    """``Mask.unexplored_under``: the samples a polygon overlaps, not only
    those whose centre it covers."""

    def setUp(self):
        # A 256 × 256 px map: one sample per px. The left half is explored.
        self.map = battlemap(width=256, height=256)
        self.mask = fog.Mask.for_box(256, 256)
        for row in range(256):
            self.mask.bits |= ((1 << 128) - 1) << (row * 256)

    def samples(self, quad):
        return list(self.mask.unexplored_under(quad, 256, 256))

    def test_a_thin_line_finds_the_samples_it_crosses(self):
        # 0.2 px tall, between two sample centres: it crosses row 10.
        line = [(100, 10.4), (140, 10.4), (140, 10.6), (100, 10.6)]
        self.assertEqual(self.samples(line), [(col, 10) for col in range(128, 140)])

    def test_touching_is_no_overlap(self):
        self.assertEqual(self.samples([(0, 0), (128, 0), (128, 50), (0, 50)]), [])
        self.assertEqual(
            self.samples([(0, 0), (128.5, 0), (128.5, 1), (0, 1)]), [(128, 0)]
        )

    def test_a_turned_box_and_one_off_the_map(self):
        # A diamond around (120, 120) with a radius of 10: it reaches x 130.
        diamond = [(120, 110), (130, 120), (120, 130), (110, 120)]
        found = self.samples(diamond)
        self.assertTrue(found)
        self.assertEqual({col for col, _row in found}, {128, 129})
        self.assertEqual(self.samples([(-50, -50), (-10, -50), (-10, -10)]), [])
        self.assertEqual(self.samples([(300, 0), (400, 0), (400, 10), (300, 10)]), [])

    def test_the_corners_of_a_turned_box_are_its_outline(self):
        # Everything is explored but rows 85 to 120 right of x 150. A square
        # turned by 30° crosses them between its top and right corner, which
        # both lie on explored samples.
        mask = fog.Mask.for_box(256, 256)
        mask.bits = (1 << 256 * 256) - 1
        for row in range(85, 121):
            mask.bits &= ~(((1 << 106) - 1) << (row * 256 + 150))
        square = fog.Box(100, 100, 100, 100, 30)
        quad = [protocol._to_local(self.map, *p) for p in protocol._corners(square)]
        found = set(mask.unexplored_under(quad, 256, 256))
        self.assertIn((160, 100), found)
        self.assertNotIn((210, 100), found)


@mock.patch("taflor_server.protocol.group_send")
class LongObjectTests(TestCase):
    """The fog world of ``test_fog_players``: a 1000 px fog map, explored 325 px
    around the PC at (100, 100), so x 425 at its height."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    def setUp(self):
        self.enterContext(translation.override("en"))
        self.players = self.table.players_group

    def fogged(self, obj):
        obj.refresh_from_db()
        return obj.fogged

    def test_each_kind_is_fogged_by_its_box_tokens_and_dice_by_their_centre(
        self, group_send
    ):
        # From x 50 to 750 at y 100: the centre (400) is explored, the end isn't.
        reaching = {
            kind: thing(self, kind, 50, 90, 700, 20)
            for kind in (
                TableObject.KIND_PATH,
                TableObject.KIND_MEASURE,
                TableObject.KIND_IMAGE,
                TableObject.KIND_NOTE,
                TableObject.KIND_PROP,
                TableObject.KIND_MARKER,
            )
        }
        inside = thing(self, TableObject.KIND_PATH, 20, 80, 300, 40)
        # Turned 90°, a 700 px measure at y 100 stands upright at x 400: explored
        # from y 0 down to about 140, but it reaches y 450.
        upright = thing(self, TableObject.KIND_MEASURE, 50, 96, 700, 8, rotation=90)
        # Tokens and dice reaching into the fog with an explored centre.
        big_token = thing(
            self,
            TableObject.KIND_TOKEN,
            340,
            50,
            100,
            100,
            layer=TableObject.LAYER_TOKENS,
        )
        die = thing(self, TableObject.KIND_DIE, 360, 80, 80, 40)
        fog.refresh_fogged(self.table)
        for kind, obj in reaching.items():
            self.assertTrue(self.fogged(obj), kind)
        self.assertFalse(self.fogged(inside))
        self.assertTrue(self.fogged(upright))
        self.assertFalse(self.fogged(big_token))
        self.assertFalse(self.fogged(die))
        # is_fogged agrees with the refresh.
        for obj in (*reaching.values(), inside, upright, big_token, die):
            self.assertEqual(fog.is_fogged(self.table, obj), obj.fogged, obj.kind)
        # Players know what they control, however far it reaches.
        reaching[TableObject.KIND_PATH].controlled_by.set([self.player])
        fog.refresh_fogged(self.table)
        self.assertFalse(self.fogged(reaching[TableObject.KIND_PATH]))

    def test_a_path_drawn_into_the_fog_leaves_the_players_and_comes_back(
        self, group_send
    ):
        with self.captureOnCommitCallbacks(execute=True):
            road = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_PATH,
                {
                    "x": 50,
                    "y": 90,
                    "width": 700,
                    "height": 20,
                    "data": {"nodes": [{"x": 0, "y": 10}, {"x": 700, "y": 10}]},
                },
            )
        self.assertTrue(road.fogged)
        self.assertNotIn(str(road.pk), upserted_ids(group_send, self.players))

        # Shortened to the explored part: players get it.
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            road, _carried = operations.update_object(
                self.table,
                road.pk,
                {
                    "width": 300,
                    "data": {"nodes": [{"x": 0, "y": 10}, {"x": 300, "y": 10}]},
                },
            )
        self.assertFalse(road.fogged)
        self.assertIn(str(road.pk), upserted_ids(group_send, self.players))

        # Moved so that its end reaches into the fog: players lose it.
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            road, _carried = operations.update_object(self.table, road.pk, {"x": 200})
        self.assertTrue(road.fogged)
        self.assertEqual(deleted_ids(group_send, self.players), [str(road.pk)])

    def test_a_reveal_finds_long_objects_whose_centre_lies_outside_it(self, group_send):
        # Upright at x 100 from y -300 (off the map, no fog there) to 760: its
        # centre (y 230) is explored, its lower end isn't.
        long_path = thing(self, TableObject.KIND_PATH, 90, -300, 20, 1060)
        fog.refresh_fogged(self.table)
        self.assertTrue(self.fogged(long_path))
        # A PC placed at (100, 740) explores y 415 to 1065, an area the path's
        # centre lies outside of; the path is explored all along now.
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_TOKEN,
                {
                    "x": 75,
                    "y": 715,
                    "width": 50,
                    "height": 50,
                    "source": self.character.as_dict(),
                },
            )
        self.assertFalse(self.fogged(long_path))
        self.assertIn(str(long_path.pk), upserted_ids(group_send, self.players))

    def test_a_map_without_fog_above_covers_the_unexplored_part(self, group_send):
        road = thing(self, TableObject.KIND_PATH, 50, 90, 700, 20)
        fog.refresh_fogged(self.table)
        self.assertTrue(self.fogged(road))
        # A gridded map without fog on top of the unexplored part.
        cover = thing(
            self,
            TableObject.KIND_MAP,
            400,
            0,
            600,
            1000,
            layer=TableObject.LAYER_MAP,
            z=5,
            data={"grid": GRID},
        )
        fog.refresh_fogged(self.table)
        self.assertFalse(self.fogged(road))
        # Without a grid it is no battlemap and covers nothing.
        cover.data = {}
        cover.save()
        fog.refresh_fogged(self.table)
        self.assertTrue(self.fogged(road))


def box_fogged_by_every_sample(fog_maps, box):
    """``FogMaps.box_fogged`` the long way: every unexplored sample under the
    box, looked up at its point, without leaving out covered ones."""
    corners = protocol._corners(box)
    for fog_map in fog_maps.maps:
        if fog_map.pk not in fog_maps.fog_ids or not protocol._grid_size(fog_map):
            continue
        mask = fog_maps._mask(fog_map)
        quad = [protocol._to_local(fog_map, *corner) for corner in corners]
        for col, row in mask.unexplored_under(quad, fog_map.width, fog_map.height):
            point = fog._point_of(box, fog_map, mask, col, row)
            if protocol.battlemap_at(fog_maps.maps, *point) is fog_map:
                return True
    return False


class StackedMapsTests(TestCase):
    """Gridded maps over a fog map: the samples they cover are left out of
    ``box_fogged`` at once, with the same answers as looking up each one."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)
        map_layer = {"layer": TableObject.LAYER_MAP, "data": {"grid": GRID}}
        # An upright map over the right half, a turned one over the lower
        # middle and a small one on top of both.
        cls.right = thing(
            cls, TableObject.KIND_MAP, 600, 0, 400, 1000, z=5, **map_layer
        )
        thing(
            cls, TableObject.KIND_MAP, 200, 500, 500, 300, z=6, rotation=25, **map_layer
        )
        thing(cls, TableObject.KIND_MAP, 550, 450, 150, 150, z=7, **map_layer)

    def test_the_answers_match_looking_up_every_sample(self):
        fog_maps = fog.FogMaps(self.table)
        answers = []
        for rotation in (0, 30, 135):
            for x in range(-100, 1000, 160):
                for y in range(-100, 1000, 160):
                    for width, height in ((40, 40), (300, 30), (150, 250)):
                        box = fog.Box(x, y, width, height, rotation)
                        expected = box_fogged_by_every_sample(fog_maps, box)
                        answers.append(expected)
                        self.assertEqual(
                            fog_maps.box_fogged(box), expected, (x, y, width, height)
                        )
        self.assertIn(True, answers)
        self.assertIn(False, answers)

    def test_a_large_box_under_a_map_above_looks_up_few_samples(self):
        fog_maps = fog.FogMaps(self.table)
        # About 23,000 unexplored samples, all under the right map.
        box = fog.Box(650, 50, 300, 900, 0)
        with mock.patch.object(
            protocol, "battlemap_at", wraps=protocol.battlemap_at
        ) as lookup:
            self.assertFalse(fog_maps.box_fogged(box))
        self.assertEqual(lookup.call_count, 0)
        self.assertFalse(box_fogged_by_every_sample(fog_maps, box))
        # Reaching past the map above it is in the fog again.
        self.assertTrue(fog_maps.box_fogged(fog.Box(550, 50, 400, 100, 0)))


class LongObjectSocketTests(TableSocketTestMixin, TestCase):
    """The player's socket: no state entry and no broadcast for a path that
    reaches into the fog."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)
        cls.road = thing(cls, TableObject.KIND_PATH, 50, 90, 700, 20)
        cls.lane = thing(cls, TableObject.KIND_PATH, 50, 140, 300, 20)
        fog.refresh_fogged(cls.table)

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        return socket, {obj["id"]: obj for obj in state["objects"]}

    def test_players_get_neither_the_path_nor_its_changes(self):
        gm, gm_objects = self.join(self.gm)
        player, player_objects = self.join(self.player)
        road, lane = str(self.road.pk), str(self.lane.pk)
        self.assertNotIn(road, player_objects)
        self.assertIn(lane, player_objects)
        self.assertIs(gm_objects[road]["fogged"], True)

        # The GM drags the lane into the fog: the player is told it's gone.
        gm.send_json_to({"type": "object.update", "id": lane, "patch": {"x": 300}})
        received = receive_until(
            player, lambda got: any(m["type"] == "object.deleted" for m in got)
        )
        self.assertEqual(
            [m["id"] for m in received if m["type"] == "object.deleted"], [lane]
        )
        # Changes of the road never reach the player.
        gm.send_json_to({"type": "object.update", "id": road, "patch": {"y": 100}})
        receive_until(gm, lambda got: any(m["type"] == "object.upserted" for m in got))
        self.assertTrue(player.receive_nothing())


class PlayersDrawingsTests(TableSocketTestMixin, TestCase):
    """What a player draws into the fog stays in sight: they control it, and
    players know what they control."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)
        allow(cls.table, {TableObject.KIND_PATH: {"create": True}})

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        socket.receive_json_from()
        return socket

    def test_a_players_path_into_the_fog_reaches_every_player(self):
        player = self.join(self.player)
        other = self.join(self.other_player)
        player.send_json_to(
            {
                "type": "object.create",
                "request": "r",
                "kind": TableObject.KIND_PATH,
                "x": 50,
                "y": 90,
                "width": 700,
                "height": 20,
                "data": {"nodes": [{"x": 0, "y": 10}, {"x": 700, "y": 10}]},
            }
        )
        received = receive_until(
            other, lambda got: any(m["type"] == "object.upserted" for m in got)
        )
        [path] = [m["object"] for m in received if m["type"] == "object.upserted"]
        self.assertEqual(path["controlled_by"], [self.player.pk])
        self.assertFalse(TableObject.objects.get(pk=path["id"]).fogged)


class RefreshMigrationTests(TestCase):
    """Migration 0010 fogs what the new rule fogs on tables from before it, as
    ``fog.refresh_fogged`` would, without asking the host."""

    migration = importlib.import_module(
        "taflor_server.migrations.0010_fog_long_objects"
    )

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    def test_stale_flags_of_long_objects_are_set_like_the_server_does(self):
        # Every centre is explored: under the old rule none of these was fogged.
        road = thing(self, TableObject.KIND_PATH, 50, 90, 700, 20)
        upright = thing(self, TableObject.KIND_MEASURE, 50, 96, 700, 8, rotation=90)
        hidden_note = thing(self, TableObject.KIND_NOTE, 50, 150, 700, 40, hidden=True)
        inside = thing(self, TableObject.KIND_IMAGE, 20, 20, 200, 200)
        mine = thing(self, TableObject.KIND_PATH, 50, 250, 700, 20)
        mine.controlled_by.set([self.player])
        big_token = thing(
            self,
            TableObject.KIND_TOKEN,
            340,
            50,
            100,
            100,
            layer=TableObject.LAYER_TOKENS,
        )
        # A second fog map, turned and under a gridded map without fog that
        # covers its unexplored east half.
        second = thing(
            self,
            TableObject.KIND_MAP,
            2000,
            0,
            1000,
            1000,
            layer=TableObject.LAYER_MAP,
            rotation=10,
            data={"grid": GRID, "fog": {"enabled": True}},
        )
        thing(
            self,
            TableObject.KIND_MAP,
            2600,
            -200,
            600,
            1400,
            layer=TableObject.LAYER_MAP,
            z=3,
            data={"grid": GRID},
        )
        covered = thing(self, TableObject.KIND_PATH, 2700, 400, 200, 20)
        open_ground = thing(self, TableObject.KIND_PATH, 2100, 400, 200, 20)
        TableObject.objects.filter(table=self.table).exclude(
            pk=self.wolf_token.pk
        ).update(fogged=False)

        self.migration.fog_long_objects(apps, None)

        fogged = {
            obj.pk: obj.fogged for obj in TableObject.objects.filter(table=self.table)
        }
        self.assertEqual(
            [
                fogged[obj.pk]
                for obj in (road, upright, hidden_note, inside, mine, big_token)
            ],
            [True, True, True, False, False, False],
        )
        self.assertEqual([fogged[covered.pk], fogged[open_ground.pk]], [False, True])
        self.assertFalse(fogged[second.pk])
        # The server's own rule finds nothing left to change.
        self.assertEqual(fog.refresh_fogged(self.table), {})

    def test_0013_fogs_turned_objects_whose_fog_the_old_outline_missed(self):
        # The layout of ``test_the_corners_of_a_turned_box_are_its_outline``
        # on the 1000 px fog map, 1000 / 256 px a sample: its corners and
        # centre are explored, part of its right side isn't.
        mask = fog.Mask.for_box(1000, 1000)
        mask.bits = (1 << 256 * 256) - 1
        for row in range(85, 121):
            mask.bits &= ~(((1 << 106) - 1) << (row * 256 + 150))
        self.map.fog_explored = mask.encode()
        self.map.save()
        side = 100 * 1000 / 256
        square = thing(self, TableObject.KIND_NOTE, side, side, side, side, rotation=30)
        self.assertTrue(fog.FogMaps(self.table).box_fogged(square))
        TableObject.objects.filter(table=self.table).update(fogged=False)

        importlib.import_module(
            "taflor_server.migrations.0013_fog_turned_objects"
        ).long_objects.fog_long_objects(apps, None)

        square.refresh_from_db()
        self.assertTrue(square.fogged)
        self.assertNotIn(square.pk, fog.refresh_fogged(self.table))
