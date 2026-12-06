"""The GM's atomic, grid-free placement of existing PC and pet tokens."""

import math
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase

from taflor_server import operations, protocol
from taflor_server.models import Table, TableObject
from taflor_server.testing.fixtures import make_object
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import add_source, create_table_world, has_message


def radius(obj):
    return math.hypot(obj.width, obj.height) / 2


def centre(obj, position):
    return position["x"] + obj.width / 2, position["y"] + obj.height / 2


class GatherLayoutTests(SimpleTestCase):
    def test_sizes_and_multiple_rings_never_overlap_and_centre_on_point(self):
        tokens = [
            SimpleNamespace(
                pk=i, x=0, y=0, width=32 + i % 4 * 20, height=40 + i % 3 * 15
            )
            for i in range(40)
        ]
        point = {"x": 2000, "y": -1500}
        positions = protocol.gather_token_positions(tokens, point)
        self.assertEqual(len(positions), len(tokens))
        for index, first in enumerate(tokens):
            a = centre(first, positions[first.pk])
            for second in tokens[index + 1 :]:
                b = centre(second, positions[second.pk])
                self.assertGreaterEqual(
                    math.dist(a, b) + 1e-7, radius(first) + radius(second) + 24
                )
        left = min(positions[token.pk]["x"] for token in tokens)
        right = max(positions[token.pk]["x"] + token.width for token in tokens)
        top = min(positions[token.pk]["y"] for token in tokens)
        bottom = max(positions[token.pk]["y"] + token.height for token in tokens)
        self.assertAlmostEqual((left + right) / 2, point["x"], delta=40)
        self.assertAlmostEqual((top + bottom) / 2, point["y"], delta=40)
        distances = [
            math.dist(centre(token, positions[token.pk]), (point["x"], point["y"]))
            for token in tokens
        ]
        self.assertGreater(max(distances), min(distances) * 2)

    def test_locked_token_at_target_remains_an_obstacle(self):
        tokens = [
            SimpleNamespace(pk=i, x=0, y=0, width=55, height=90) for i in range(3)
        ]
        locked = SimpleNamespace(pk=10, x=-80, y=-80, width=160, height=160)
        positions = protocol.gather_token_positions(tokens, {"x": 0, "y": 0}, [locked])
        for token in tokens:
            self.assertGreaterEqual(
                math.dist(centre(token, positions[token.pk]), (0, 0)),
                radius(token) + radius(locked) + 24,
            )

    def test_world_edge_keeps_whole_tokens_inside_bounds(self):
        tokens = [SimpleNamespace(pk=i, width=100, height=80) for i in range(8)]
        limit = protocol.MAX_COORDINATE
        positions = protocol.gather_token_positions(tokens, {"x": limit, "y": -limit})
        for token in tokens:
            self.assertGreaterEqual(positions[token.pk]["x"], -limit)
            self.assertGreaterEqual(positions[token.pk]["y"], -limit)
            self.assertLessEqual(positions[token.pk]["x"] + token.width, limit)
            self.assertLessEqual(positions[token.pk]["y"] + token.height, limit)


class GatherSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def make_tokens(self):
        foe = add_source(self, "foe", "Wolf")
        pet = add_source(self, "pet", "Hound", owner_user_ids=(self.player.pk,))
        npc = add_source(self, "character", "NPC", tags={"role": "npc"})
        foreign_table = Table.objects.create(game=self.game, name="Other table")
        return {
            "pc": make_object(
                self.table, kind="token", source=self.character, width=60, height=80
            ),
            "other_pc": make_object(
                self.table,
                kind="token",
                source=self.other_character,
                width=140,
                height=60,
            ),
            "pet": make_object(
                self.table, kind="token", source=pet, width=50, height=50
            ),
            "hidden": make_object(
                self.table,
                kind="token",
                source=self.character,
                hidden=True,
                width=70,
                height=40,
            ),
            "locked": make_object(
                self.table,
                kind="token",
                source=self.character,
                locked=True,
                x=950,
                y=450,
                width=100,
                height=100,
            ),
            "foe": make_object(self.table, kind="token", source=foe, x=20, y=30),
            "npc": make_object(self.table, kind="token", source=npc, x=40, y=50),
            "other_table": make_object(
                foreign_table, kind="token", source=self.character, x=60, y=70
            ),
        }

    def positions(self, objects):
        return {
            key: TableObject.objects.filter(pk=obj.pk)
            .values("x", "y", "hidden", "source")
            .get()
            for key, obj in objects.items()
        }

    def test_gm_gathers_only_existing_pc_and_pet_tokens_atomically(self):
        objects = self.make_tokens()
        before = self.positions(objects)
        player = self.join(self.player)
        gm = self.join(self.gm)
        gm.send_json_to({"type": "tokens.gather", "x": 1000, "y": 500})
        messages = receive_until(gm, has_message("tokens.gathered"))
        reply = next(
            message for message in messages if message["type"] == "tokens.gathered"
        )
        self.assertEqual(reply, {"type": "tokens.gathered", "moved": 4, "locked": 1})
        upserts = {
            message["object"]["id"]
            for message in messages
            if message["type"] == "object.upserted"
        }
        self.assertEqual(
            upserts,
            {str(objects[key].pk) for key in ("pc", "other_pc", "pet", "hidden")},
        )
        # The GM moved them, not the players who control them: their trail is the GM's.
        self.assertEqual(
            {
                message.get("by")
                for message in messages
                if message["type"] == "object.upserted"
            },
            {self.gm.pk},
        )
        after = self.positions(objects)
        for key in ("locked", "foe", "npc", "other_table"):
            self.assertEqual(after[key], before[key])
        for key in ("pc", "other_pc", "pet", "hidden"):
            self.assertNotEqual(
                (after[key]["x"], after[key]["y"]), (before[key]["x"], before[key]["y"])
            )
            self.assertEqual(
                {field: after[key][field] for field in ("hidden", "source")},
                {field: before[key][field] for field in ("hidden", "source")},
            )
        moving_keys = ("pc", "other_pc", "pet", "hidden")
        for index, first_key in enumerate(moving_keys):
            first = objects[first_key]
            a = centre(first, after[first_key])
            for key in (*moving_keys[index + 1 :], "locked"):
                second = objects[key]
                self.assertGreaterEqual(
                    math.dist(a, centre(second, after[key])) + 1e-7,
                    radius(first) + radius(second) + 24,
                )
        player_messages = receive_until(player, has_message("object.upserted", 3))
        self.assertEqual(
            {
                (message["object"]["id"], message.get("by"))
                for message in player_messages
                if message["type"] == "object.upserted"
            },
            {(str(objects[key].pk), self.gm.pk) for key in ("pc", "other_pc", "pet")},
        )

    def test_on_a_battlemap_the_tokens_take_its_grid_and_cells(self):
        objects = self.make_tokens()

        def make_map():
            return TableObject.objects.create(
                table=self.table,
                kind="image",
                layer="map",
                # Clear of the tokens, which all start off any map.
                x=500,
                y=0,
                width=2000,
                height=1000,
                data={"grid": {"enabled": True, "size": 50}},
            )

        make_map()
        gm = self.join(self.gm)
        gm.send_json_to({"type": "tokens.gather", "x": 1500, "y": 500})
        receive_until(gm, has_message("tokens.gathered"))

        def boxes():
            return {
                key: TableObject.objects.filter(pk=objects[key].pk)
                .values("x", "y", "width", "height")
                .get()
                for key in ("pc", "other_pc", "pet", "hidden")
            }

        for key, box in boxes().items():
            with self.subTest(token=key):
                # From no grid each becomes one cell wide, keeping its aspect,
                # with its edges on the map's grid lines like a dropped token.
                self.assertEqual(box["width"], 50)
                self.assertEqual(box["x"] % 50, 0)
                self.assertTrue(500 <= box["x"] and box["x"] + box["width"] <= 2500)

    def test_players_are_denied_and_invalid_points_do_not_move_tokens(self):
        objects = self.make_tokens()
        before = self.positions(objects)
        player = self.join(self.player)
        player.send_json_to({"type": "tokens.gather", "x": 1000, "y": 500})
        self.assertEqual(player.receive_json_from()["type"], "error")
        gm = self.join(self.gm)
        gm.send_json_to({"type": "tokens.gather", "x": "bad", "y": 500})
        self.assertEqual(gm.receive_json_from()["type"], "error")
        self.assertEqual(self.positions(objects), before)

    def test_failure_during_second_move_rolls_back_first_move(self):
        objects = self.make_tokens()
        before = self.positions(objects)
        gm = self.join(self.gm)
        original = operations.update_object
        calls = 0

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError("simulated failure")
            return original(*args, **kwargs)

        with (
            patch(
                "taflor_server.consumers.operations.update_object",
                side_effect=fail_second,
            ),
            patch("taflor_server.consumers.logger.exception"),
        ):
            gm.send_json_to({"type": "tokens.gather", "x": 1000, "y": 500})
            self.assertEqual(gm.receive_json_from()["type"], "error")
        self.assertEqual(self.positions(objects), before)
        self.assertTrue(gm.receive_nothing())
