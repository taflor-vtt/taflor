"""P-7 (SPEC §5.8): the host is never asked per frame or per preview.

Role and capabilities are asked once per connection; what the host adds to
object shapes (records, meta, policies) comes from the cache. So once the
sockets have their state, previews, moves (with fog and carried tokens),
cursors, rulers and pings must not call ``FakeHost`` at all.
"""

from django.test import TestCase

from taflor_server.host import ROLE_GM, ROLE_PLAYER
from taflor_server.models import TableObject
from taflor_server.testing.fixtures import make_object, make_table, make_user
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import fresh_host

GRID = {"enabled": True, "size": 64, "snap": True}


class HotPathTest(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.host = fresh_host()
        fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        self.table, self.game = fixture.table, fixture.game
        self.gm, self.ann = fixture["gm"], fixture["ann"]
        self.game.public_view = True
        self.game.save()
        self.viewer = make_user("watcher")
        provider = self.host.provider
        hero = provider.add(
            self.game,
            "character",
            "Mira",
            owner_user_ids=(self.ann.pk,),
            frame_user_id=self.ann.pk,
            data={"health": {"value": 5, "max": 5}},
            mirrored_keys=("health",),
        )
        wolf = provider.add(self.game, "foe", "Wolf")
        self.map = make_object(
            self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            width=1280,
            height=896,
            data={"grid": GRID, "fog": {"enabled": True, "range": 6}},
        )
        self.hero = make_object(
            self.table,
            kind=TableObject.KIND_TOKEN,
            source=hero,
            x=64,
            y=64,
            width=64,
            height=64,
            data={"health": {"value": 5, "max": 5}},
        )
        self.wolf = make_object(
            self.table,
            kind=TableObject.KIND_TOKEN,
            source=wolf,
            x=320,
            y=320,
            width=64,
            height=64,
        )
        self.host.set_meta(self.wolf, everyone={"tier": 2}, gm={"notes": "hungry"})

    def connect_everyone(self):
        gm = self.join(self.gm)
        ann = self.join(self.ann)
        viewer = self.join(self.viewer)
        for socket in (gm, ann, viewer):
            socket.receive_all()
        return gm, ann, viewer

    def assert_no_host_calls(self):
        self.assertEqual(dict(self.host.calls), {})

    def test_a_connection_asks_role_and_capabilities_once(self):
        self.host.calls.clear()
        self.join(self.ann)
        self.assertEqual(self.host.calls["role_for"], 1)
        self.assertEqual(self.host.calls["table_capabilities"], 1)

    def test_previews_moves_cursors_rulers_and_pings_never_ask_the_host(self):
        gm, ann, viewer = self.connect_everyone()
        self.host.calls.clear()

        # A player drags their own token (owned through its source) ...
        for step in range(5):
            ann.send_json_to(
                {
                    "type": "object.preview",
                    "id": str(self.hero.pk),
                    "patch": {"x": 64 + step * 10, "y": 64},
                }
            )
        # ... and drops it: a move that reveals fog on the battlemap.
        ann.send_json_to(
            {
                "type": "object.update",
                "id": str(self.hero.pk),
                "patch": {"x": 256, "y": 128},
            }
        )
        # The GM drags and drops a foe token, and moves the map with the tokens on it.
        gm.send_json_to(
            {
                "type": "object.preview",
                "id": str(self.wolf.pk),
                "patch": {"x": 400, "y": 320},
            }
        )
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.wolf.pk),
                "patch": {"x": 448, "y": 320},
            }
        )
        gm.send_json_to(
            {"type": "object.update", "id": str(self.map.pk), "patch": {"x": 64}}
        )
        # Cursors, rulers and pings.
        for socket in (gm, ann):
            socket.send_json_to({"type": "cursor", "x": 10, "y": 20})
            socket.send_json_to(
                {"type": "ruler", "from": {"x": 0, "y": 0}, "to": {"x": 64, "y": 0}}
            )
            socket.send_json_to({"type": "ping", "x": 5, "y": 5})
            socket.send_json_to({"type": "cursor.leave"})

        for socket in (gm, ann, viewer):
            messages = socket.receive_all()
            self.assertNotIn("error", [message["type"] for message in messages])
        self.hero.refresh_from_db()
        self.assertEqual((self.hero.x, self.hero.y), (320, 128))
        self.map.refresh_from_db()
        self.assertTrue(self.map.fog_explored)
        self.assert_no_host_calls()

    def test_the_shapes_still_carry_owner_and_meta(self):
        gm, ann, viewer = self.connect_everyone()
        self.host.calls.clear()

        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.wolf.pk),
                "patch": {"x": 448, "y": 320},
            }
        )
        ann.send_json_to(
            {
                "type": "object.update",
                "id": str(self.hero.pk),
                "patch": {"x": 128, "y": 64},
            }
        )

        def upserted(socket):
            return {
                message["object"]["id"]: message["object"]
                for message in socket.receive_all()
                if message["type"] == "object.upserted"
            }

        gm_objects, player_objects = upserted(gm), upserted(ann)
        self.assertEqual(
            gm_objects[str(self.wolf.pk)]["meta"],
            {"fake": {"tier": 2, "notes": "hungry"}},
        )
        self.assertEqual(
            player_objects[str(self.wolf.pk)]["meta"], {"fake": {"tier": 2}}
        )
        for objects in (gm_objects, player_objects):
            self.assertEqual(
                objects[str(self.hero.pk)]["owner"],
                {"user_ids": [self.ann.pk], "frame_user_id": self.ann.pk},
            )
        self.assert_no_host_calls()
