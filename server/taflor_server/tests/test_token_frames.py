from django.test import TestCase

from taflor_server import protocol
from taflor_server.models import TableObject
from taflor_server.preferences import TOKEN_FRAMES
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world


class TokenFrameUpdateTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.token = TableObject.objects.create(
            table=cls.table,
            kind="token",
            name="Hero",
            source=cls.character.as_dict(),
            data={"border": {"color": "#c9a227", "width": 3}, "shape": "round"},
        )
        cls.token.controlled_by.add(cls.player)

    def update(self, socket, data):
        socket.send_json_to(
            {"type": "object.update", "id": str(self.token.pk), "patch": {"data": data}}
        )
        return socket.receive_json_from()

    def stored(self):
        token = TableObject.objects.get(pk=self.token.pk)
        return token.data

    def test_the_gm_sets_and_clears_a_tokens_frame_for_everyone(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        message = self.update(gm, {"frame": "token-frames:thorns"})
        self.assertEqual(message["object"]["data"]["frame"], "token-frames:thorns")
        self.assertEqual(
            player.receive_json_from()["object"]["data"]["frame"], "token-frames:thorns"
        )
        self.assertEqual(self.stored()["frame"], "token-frames:thorns")

        # null: the token follows its player's frame again.
        message = self.update(gm, {"frame": None})
        self.assertIsNone(message["object"]["data"]["frame"])
        self.assertEqual(self.stored()["border"]["width"], 3)

    def test_an_unknown_frame_is_stored_as_default(self):
        for frame in TOKEN_FRAMES:
            with self.subTest(frame=frame):
                self.assertEqual(protocol.clean_token_frame(frame), frame)
        for value in (
            None,
            "lava",
            "vine",
            "",
            3,
            ["vine"],
            {"frame": "token-frames:vine"},
        ):
            with self.subTest(value=value):
                self.assertIsNone(protocol.clean_token_frame(value))
        gm = self.join(self.gm)

        message = self.update(gm, {"frame": "lava"})

        self.assertIsNone(message["object"]["data"]["frame"])
        self.assertIsNone(self.stored()["frame"])

    def test_a_player_may_not_change_the_frame_of_their_token(self):
        player = self.join(self.player)

        error = self.update(player, {"frame": "token-frames:neon"})

        self.assertEqual(error["type"], "error")
        self.assertIn("not allowed to change", error["message"])
        self.assertNotIn("frame", self.stored())
