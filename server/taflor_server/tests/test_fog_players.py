"""Objects in unexplored fog of war never reach players, like hidden ones."""

import threading
from unittest import mock

from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import translation

from taflor_server import api, combat, fog, operations, protocol
from taflor_server.host import SourceRef
from taflor_server.models import Combat, Combatant, TableObject
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.test_fog import GRID, allow
from taflor_server.tests.test_operations import sent
from taflor_server.tests.utils import (
    add_source,
    assert_fog_lock_first,
    create_table_world,
    image_bytes,
)


def fog_world(test):
    """A 1000 px fog map at 0, 0 (50 px cells, 325 px reveal radius for a
    50 px token), the player's PC at (100, 100) with its surroundings explored,
    and a wolf at (800, 800) in the fog."""
    create_table_world(test)
    test.wolf = add_source(test, "foe", "Wolf")
    # The player's pet, and an NPC with a pet nobody owns.
    test.pet = add_source(test, "pet", "Rex", owner_user_ids=(test.player.pk,))
    test.npc = add_source(test, "character", "Innkeeper", tags={"role": "npc"})
    test.npc_pet = add_source(test, "pet", "Innkeeper's dog")
    test.map = TableObject.objects.create(
        table=test.table,
        kind=TableObject.KIND_MAP,
        layer=TableObject.LAYER_MAP,
        width=1000,
        height=1000,
        data={"grid": GRID, "fog": {"enabled": True}},
    )
    test.pc = token(test, 100, 100, source=test.character)
    test.wolf_token = token(test, 800, 800, source=test.wolf)
    operations.reset_fog(test.table, test.map)


def token(test, x, y, **fields):
    """A 50 px token centred on x/y, saved without any fog bookkeeping."""
    if isinstance(fields.get("source"), SourceRef):
        fields["source"] = fields["source"].as_dict()
    return TableObject.objects.create(
        table=test.table,
        kind=TableObject.KIND_TOKEN,
        layer=TableObject.LAYER_TOKENS,
        x=x - 25,
        y=y - 25,
        width=50,
        height=50,
        **fields,
    )


def upserted_ids(group_send, group):
    return [
        message["object"]["id"]
        for message in sent(group_send, group)
        if message["type"] == "object.upserted"
    ]


def deleted_ids(group_send, group):
    return [
        message["id"]
        for message in sent(group_send, group)
        if message["type"] == "object.deleted"
    ]


@mock.patch("taflor_server.protocol.group_send")
class FoggedObjectTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    def setUp(self):
        self.enterContext(translation.override("en"))
        self.players = self.table.players_group
        self.gm_group = self.table.gm_group

    def update(self, obj, **patch):
        with self.captureOnCommitCallbacks(execute=True):
            obj, _carried = operations.update_object(self.table, obj.pk, patch)
        return obj

    def move(self, obj, x, y):
        return self.update(obj, x=x - obj.width / 2, y=y - obj.height / 2)

    def note(self, x, y, **fields):
        obj = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_NOTE,
            x=x - 50,
            y=y - 50,
            width=100,
            height=100,
            **fields,
        )
        fog.refresh_fogged(self.table)
        obj.refresh_from_db()
        return obj

    def fogged(self, obj):
        obj.refresh_from_db()
        return obj.fogged

    def test_controllers_take_an_object_out_of_the_fog_and_back(self, group_send):
        # Only objects in unexplored fog are fogged.
        self.assertTrue(self.fogged(self.wolf_token))
        self.assertTrue(self.wolf_token.hidden_from_players)
        self.assertIs(self.wolf_token.as_dict()["fogged"], True)
        self.assertFalse(self.fogged(self.pc))
        self.assertFalse(self.fogged(self.map))
        clue = self.note(150, 150)
        self.assertFalse(self.fogged(clue))
        self.assertEqual(
            list(
                TableObject.objects.visible_to_players().filter(pk=self.wolf_token.pk)
            ),
            [],
        )

        # What players know is never fogged.
        hidden_pc = token(self, 900, 100, source=self.character, hidden=True)
        pet = token(self, 900, 200, source=self.pet)
        npc = token(self, 900, 300, source=self.npc)
        npc_pet = token(self, 900, 400, source=self.npc_pet)
        ruler = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_MEASURE, x=850, y=550
        )
        ruler.controlled_by.set([self.player])
        led_wolf = token(self, 900, 700, source=self.wolf)
        led_wolf.controlled_by.set([self.other_player])
        gm_note = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_NOTE, x=850, y=650
        )
        other_map = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=850,
            y=850,
            width=100,
            height=100,
            z=-1,
        )
        fog.refresh_fogged(self.table)
        for known in (hidden_pc, other_map, pet, ruler, led_wolf):
            with self.subTest(known=known.kind):
                self.assertFalse(self.fogged(known))
        for unknown in (npc, npc_pet, gm_note, self.wolf_token):
            with self.subTest(unknown=unknown.kind):
                self.assertTrue(self.fogged(unknown))

        self.update(self.wolf_token, controlled_by=[self.player.pk])

        self.assertFalse(self.fogged(self.wolf_token))
        self.assertEqual(
            upserted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

        group_send.reset_mock()
        self.update(self.wolf_token, controlled_by=[])

        self.assertTrue(self.fogged(self.wolf_token))
        self.assertEqual(
            deleted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

        # Objects players made stay in sight in the fog.
        def mark(patch):
            patch["controlled_by"] = [self.player.pk]

        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            mark_obj = operations.create_object(
                self.table,
                self.player,
                TableObject.KIND_MEASURE,
                {"x": 850, "y": 500},
                check=mark,
            )
        self.assertFalse(self.fogged(mark_obj))
        self.assertIn(str(mark_obj.pk), upserted_ids(group_send, self.players))

        # Moving into unexplored fog deletes an object for players.
        group_send.reset_mock()
        self.move(clue, 900, 100)
        self.assertTrue(self.fogged(clue))
        self.assertEqual(deleted_ids(group_send, self.players), [str(clue.pk)])
        self.assertEqual(upserted_ids(group_send, self.players), [])
        gm_upsert = sent(group_send, self.gm_group)[0]["object"]
        self.assertIs(gm_upsert["fogged"], True)

        # Moving within the fog tells players nothing.
        group_send.reset_mock()
        self.move(self.wolf_token, 850, 800)
        self.assertEqual(sent(group_send, self.players), [])
        self.assertEqual(
            upserted_ids(group_send, self.gm_group), [str(self.wolf_token.pk)]
        )

        # Moving out of the fog sends it to players.
        group_send.reset_mock()
        self.move(self.wolf_token, 150, 150)
        self.assertFalse(self.fogged(self.wolf_token))
        self.assertEqual(
            upserted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

        # A PC placed in the fog is seen and reveals.
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            hero = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_TOKEN,
                {"source": self.character.as_dict(), "x": 900, "y": 900},
            )
        self.assertFalse(self.fogged(hero))
        self.assertFalse(self.fogged(gm_note))
        players = upserted_ids(group_send, self.players)
        self.assertIn(str(hero.pk), players)
        self.assertIn(str(gm_note.pk), players)

    def test_objects_made_in_the_fog_are_fogged(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            clue = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_NOTE,
                {"x": 800, "y": 500, "data": {"text": "Secret"}},
            )

        self.assertTrue(clue.fogged)
        self.assertTrue(self.fogged(clue))
        self.assertNotIn(str(clue.pk), upserted_ids(group_send, self.players))
        self.assertIn(str(clue.pk), upserted_ids(group_send, self.gm_group))

        # Also when a caller's transaction settles them (settle_new_objects).
        with self.captureOnCommitCallbacks(execute=True), transaction.atomic():
            settled = TableObject.objects.create(
                table=self.table, kind=TableObject.KIND_NOTE, x=750, y=750
            )
            operations.settle_new_objects(self.table, [settled])
        self.assertTrue(settled.fogged)
        self.assertTrue(self.fogged(settled))

        # A new fog map reveals around PCs and fogs the rest.
        group_send.reset_mock()
        hero = token(self, 2100, 2100, source=self.character)
        far_clue = self.note(2800, 2800)
        self.assertFalse(far_clue.fogged)
        with self.captureOnCommitCallbacks(execute=True):
            new_map = operations.create_file_object(
                self.table,
                self.gm,
                image_bytes(),
                "image/png",
                2500,
                2500,
                kind=TableObject.KIND_MAP,
                fields={
                    "width": 1000,
                    "height": 1000,
                    "data": {"grid": GRID, "fog": {"enabled": True}},
                },
            )
        self.assertTrue(fog.Mask.of(new_map).explored_at(new_map, 2100, 2100))
        self.assertFalse(self.fogged(hero))
        self.assertTrue(self.fogged(far_clue))
        self.assertEqual(deleted_ids(group_send, self.players), [str(far_clue.pk)])

    def test_reset_puts_explored_objects_back_into_the_fog(self, group_send):
        hidden_wolf = token(self, 750, 750, source=self.wolf, hidden=True)
        fog.refresh_fogged(self.table)
        # Dice do not point at fogged tokens (``dice.broadcast_roll``).
        self.wolf_token.refresh_from_db()
        self.assertTrue(self.wolf_token.hidden_from_players)

        # Exploring its spot sends it to players; a hidden one stays hidden.
        self.move(self.pc, 700, 700)
        self.assertFalse(self.fogged(self.wolf_token))
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))
        upsert = next(
            m["object"]
            for m in sent(group_send, self.players)
            if m["type"] == "object.upserted"
            and m["object"]["id"] == str(self.wolf_token.pk)
        )
        self.assertIs(upsert["fogged"], False)
        self.assertFalse(self.fogged(hidden_wolf))
        self.assertNotIn(
            str(hidden_wolf.pk),
            upserted_ids(group_send, self.players)
            + deleted_ids(group_send, self.players),
        )
        self.assertIn(str(hidden_wolf.pk), upserted_ids(group_send, self.gm_group))
        self.assertFalse(self.wolf_token.hidden_from_players)

        # A cloned table fogs what lies on its unexplored maps.
        clone = api.clone_table(self.table, self.game)
        self.assertTrue(
            clone.tableobject_set.with_source(self.wolf).get(hidden=False).fogged
        )

        self.move(self.pc, 100, 100)
        self.assertFalse(self.fogged(self.wolf_token))
        group_send.reset_mock()

        with self.captureOnCommitCallbacks(execute=True):
            operations.reset_fog(self.table, self.map)

        self.assertTrue(self.fogged(self.wolf_token))
        self.assertEqual(
            deleted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

        # Switching fog off and on sends and takes back.
        group_send.reset_mock()
        self.update(self.map, data={"fog": {"enabled": False}})
        self.assertFalse(self.fogged(self.wolf_token))
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))
        group_send.reset_mock()
        self.update(self.map, data={"fog": {"enabled": True}})
        self.assertTrue(self.fogged(self.wolf_token))
        self.assertEqual(
            deleted_ids(group_send, self.players), [str(self.wolf_token.pk)]
        )

        # A map raised over the fog map releases what it covers.
        clue = self.note(900, 900)
        cover = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=850,
            y=850,
            width=150,
            height=150,
            z=-5,
            data={"grid": GRID},
        )
        self.assertTrue(clue.fogged)
        group_send.reset_mock()
        self.update(cover, z=10)
        self.assertFalse(self.fogged(clue))
        self.assertIn(str(clue.pk), upserted_ids(group_send, self.players))

        # Moving the fog map away releases what it left: notes stay where they
        # are when a map moves; tokens ride along.
        left = self.note(900, 100)
        self.assertTrue(left.fogged)
        group_send.reset_mock()
        self.update(self.map, x=5000)
        self.assertFalse(self.fogged(left))
        self.assertTrue(self.fogged(self.wolf_token))
        self.assertEqual(upserted_ids(group_send, self.players).count(str(left.pk)), 1)

        # Deleting the fog map releases what lay under it, deciding from the
        # state under the lock: loaded before the GM put it on the objects
        # layer, deleting it still releases.
        stale = TableObject.objects.get(pk=self.map.pk)
        stale.layer, stale.x = TableObject.LAYER_OBJECTS, 9000
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            operations.delete_object(self.table, stale)
        self.assertFalse(self.fogged(self.wolf_token))
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))

    def test_fogged_combatants_are_hidden_from_players(self, group_send):
        fight = Combat.objects.create(
            table=self.table, started=True, active=None, round=1
        )
        Combatant.objects.create(combat=fight, token=self.pc, initiative=5)
        wolf = Combatant.objects.create(
            combat=fight, token=self.wolf_token, initiative=9
        )
        fight.active = wolf
        fight.save()

        snapshot = combat.snapshot(combat.get_combat(self.table), False)
        self.assertEqual(
            [c["token_id"] for c in snapshot["combatants"]], [str(self.pc.pk)]
        )
        self.assertEqual(snapshot["active"], "hidden")
        gm = combat.snapshot(combat.get_combat(self.table), True)
        self.assertEqual(len(gm["combatants"]), 2)
        self.assertFalse(combat.may_act_for(self.wolf_token, self.player, False))

        self.move(self.pc, 700, 700)

        combats = [m for m in sent(group_send, self.players) if m["type"] == "combat"]
        self.assertEqual(len(combats[-1]["combat"]["combatants"]), 2)

    def test_a_reveal_follows_a_map_moved_before_it_took_the_lock(self, group_send):
        # The player's move committed with the map at 0, 0; the GM's move of
        # the map to x 2000 committed before the reveal locked it. The reveal
        # lands where the token now stands on the moved map.
        seen = TableObject.objects.get(pk=self.map.pk)
        TableObject.objects.filter(pk=self.map.pk).update(x=2000)
        moved = TableObject.objects.get(pk=self.pc.pk)
        moved.x, moved.y = 875, 475

        with (
            mock.patch("taflor_server.protocol._battlemaps", return_value=[seen]),
            self.captureOnCommitCallbacks(execute=True),
        ):
            operations.reveal_for_token(moved, (600, 500))

        self.map.refresh_from_db()
        mask = fog.Mask.of(self.map)
        self.assertTrue(mask.explored_at(self.map, 2900, 500))
        self.assertTrue(mask.explored_at(self.map, 2600, 500))
        self.assertFalse(mask.explored_at(self.map, 2000 + 900 - 400, 900))


@mock.patch("taflor_server.protocol.group_send")
class RemoveBattlemapTests(TestCase):
    """The GM makes a battlemap a plain image again
    (``operations.remove_battlemap``)."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    def setUp(self):
        self.enterContext(translation.override("en"))
        self.players = self.table.players_group
        # fog_world explored the map and fogged the wolf in the database.
        self.map.refresh_from_db()
        self.wolf_token.refresh_from_db()

    def remove(self, obj):
        with self.captureOnCommitCallbacks(execute=True):
            return operations.remove_battlemap(self.table, obj)

    def note(self, x, y, **fields):
        return TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_NOTE, x=x, y=y, **fields
        )

    def test_only_battlemaps_can_be_removed(self, group_send):
        image = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_IMAGE, x=2000
        )
        for obj, message in (
            (self.note(2000, 0), "only images can be battlemaps"),
            (self.pc, "only images can be battlemaps"),
            (image, "this image is no battlemap"),
        ):
            with self.subTest(kind=obj.kind):
                with self.assertRaisesMessage(protocol.ProtocolError, message):
                    self.remove(obj)
        group_send.assert_not_called()

    def test_using_it_again_starts_without_fog(self, group_send):
        # An image left in another map's fog is fogged.
        cover = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_IMAGE,
            layer=TableObject.LAYER_MAP,
            x=850,
            y=850,
            width=150,
            height=150,
            z=5,
            data={"grid": GRID},
        )
        self.remove(cover)
        cover.refresh_from_db()
        self.assertTrue(cover.fogged)
        # Nothing else lies on the objects layer, so its place in the stack stays.
        self.assertEqual(cover.z, 5)
        self.assertEqual(deleted_ids(group_send, self.players), [str(cover.pk)])
        self.assertNotIn(str(cover.pk), upserted_ids(group_send, self.players))

        # The battlemap becomes a plain image without grid and fog, below
        # everything on the objects layer; what its fog hid comes out.
        group_send.reset_mock()
        self.map.data = {**self.map.data, "imageFrame": "image-frames:gilded"}
        self.map.save()
        self.assertNotEqual(bytes(self.map.fog_explored), b"")
        self.assertTrue(self.wolf_token.fogged)
        boxes = {obj.pk: protocol._box(obj) for obj in (self.pc, self.wolf_token)}
        self.note(2400, 0, z=-2)

        self.remove(self.map)

        self.map.refresh_from_db()
        self.assertEqual(self.map.layer, TableObject.LAYER_OBJECTS)
        self.assertEqual(self.map.data, {"imageFrame": "image-frames:gilded"})
        self.assertEqual(bytes(self.map.fog_explored), b"")
        self.assertFalse(self.map.fogged)
        self.assertEqual(self.map.z, -3)
        upserted = [
            message["object"]
            for message in sent(group_send, self.players)
            if message["type"] == "object.upserted"
            and message["object"]["id"] == str(self.map.pk)
        ]
        self.assertEqual(upserted, [self.map.as_dict()])
        self.assertNotIn("fog", upserted[0])
        self.wolf_token.refresh_from_db()
        self.assertFalse(self.wolf_token.fogged)
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))
        self.assertEqual(deleted_ids(group_send, self.players), [])

        # The tokens on it stay and are no longer carried.
        with self.captureOnCommitCallbacks(execute=True):
            _obj, carried = operations.update_object(
                self.table, self.map.pk, {"x": 300}
            )
        self.assertEqual(carried, [])
        for token in (self.pc, self.wolf_token):
            token.refresh_from_db()
            self.assertEqual(protocol._box(token), boxes[token.pk])

        with self.captureOnCommitCallbacks(execute=True):
            obj, _carried = operations.update_object(
                self.table,
                self.map.pk,
                {"layer": TableObject.LAYER_MAP, "data": {"grid": GRID}},
            )

        self.assertNotIn("fog", obj.data)
        self.assertEqual(bytes(obj.fog_explored), b"")
        self.assertIsNone(obj.as_dict()["fog"])
        self.wolf_token.refresh_from_db()
        self.assertFalse(self.wolf_token.fogged)


class FoggedSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        fog_world(cls)
        cls.pet_token = token(cls, 800, 200, source=cls.pet)
        # A note and a path in sight of the players, near their PC.
        cls.note = TableObject.objects.create(
            table=cls.table,
            kind=TableObject.KIND_NOTE,
            x=130,
            y=130,
            width=40,
            height=40,
        )
        cls.path = TableObject.objects.create(
            table=cls.table,
            kind=TableObject.KIND_PATH,
            x=130,
            y=130,
            width=40,
            height=40,
            data=protocol.path_data(
                {}, {"nodes": [{"x": 0, "y": 0}, {"x": 40, "y": 40}]}
            ),
        )
        fog.refresh_fogged(cls.table)

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        return socket, {obj["id"]: obj for obj in state["objects"]}

    # Previews as fast as the test sends them: none thinned out.
    @mock.patch("taflor_server.consumers.PREVIEW_MIN_INTERVAL", 0)
    def test_a_preview_into_the_fog_reaches_no_player(self):
        """M3-21: a GM drags a note players see into the fog. Its previews
        there go to the GM's other tabs only, and the players lose the note
        as when it moves there; a preview out of the fog gives it back."""
        gm, _objects = self.join(self.gm)
        other_tab, _objects = self.join(self.gm)
        player, player_objects = self.join(self.player)
        note = str(self.note.pk)
        self.assertIn(note, player_objects)

        gm.send_json_to({"type": "object.preview", "id": note, "patch": {"x": 300}})
        self.assertEqual(player.receive_json_from()["patch"], {"x": 300})
        self.assertEqual(other_tab.receive_json_from()["patch"], {"x": 300})

        for x in (780, 790):
            gm.send_json_to(
                {"type": "object.preview", "id": note, "patch": {"x": x, "y": 780}}
            )
            self.assertEqual(other_tab.receive_json_from()["patch"], {"x": x, "y": 780})
        self.assertEqual(
            player.receive_json_from(), {"type": "object.deleted", "id": note}
        )
        self.assertTrue(player.receive_nothing())

        # Out of the fog: the note as it is stored, then where the preview is.
        gm.send_json_to(
            {"type": "object.preview", "id": note, "patch": {"x": 200, "y": 200}}
        )
        back = player.receive_json_from()
        self.assertEqual(back["type"], "object.upserted")
        self.assertEqual((back["object"]["id"], back["object"]["x"]), (note, 130))
        self.assertEqual(player.receive_json_from()["patch"], {"x": 200, "y": 200})
        other_tab.receive_json_from()

        # The move into the fog commits: the players hear it once more, as before.
        gm.send_json_to(
            {"type": "object.update", "id": note, "patch": {"x": 780, "y": 780}}
        )
        self.assertEqual(
            player.receive_json_from(), {"type": "object.deleted", "id": note}
        )
        self.assertTrue(player.receive_nothing())

    def test_a_drag_into_the_fog_that_ends_with_the_socket_gives_the_object_back(self):
        gm, _objects = self.join(self.gm)
        player, _objects = self.join(self.player)
        note = str(self.note.pk)
        gm.send_json_to(
            {"type": "object.preview", "id": note, "patch": {"x": 780, "y": 780}}
        )
        self.assertEqual(player.receive_json_from()["type"], "object.deleted")
        gm.disconnect()
        upserted = receive_until(
            player,
            lambda received: (
                bool(received) and received[-1]["type"] == "object.upserted"
            ),
        )[-1]
        self.assertEqual(
            (upserted["object"]["id"], upserted["object"]["x"]), (note, 130)
        )

    # An interval no test run outlasts: under load the previews may be handled more than the
    # real 40 ms apart, and would then pass for that reason alone.
    @mock.patch("taflor_server.consumers.PREVIEW_MIN_INTERVAL", 3600)
    def test_a_preview_out_of_the_fog_is_never_thinned_out(self):
        gm, _objects = self.join(self.gm)
        player, _objects = self.join(self.player)
        note = str(self.note.pk)
        gm.send_json_to(
            {"type": "object.preview", "id": note, "patch": {"x": 780, "y": 780}}
        )
        self.assertEqual(player.receive_json_from()["type"], "object.deleted")
        # Within PREVIEW_MIN_INTERVAL.
        gm.send_json_to(
            {"type": "object.preview", "id": note, "patch": {"x": 200, "y": 200}}
        )
        self.assertEqual(player.receive_json_from()["type"], "object.upserted")
        self.assertEqual(player.receive_json_from()["type"], "object.preview")

    @mock.patch("taflor_server.consumers.PREVIEW_MIN_INTERVAL", 3600)
    def test_previews_in_the_fog_are_thinned_out_like_any(self):
        gm, _objects = self.join(self.gm)
        other_tab, _objects = self.join(self.gm)
        player, _objects = self.join(self.player)
        note = str(self.note.pk)
        for x in (780, 785, 790):
            gm.send_json_to(
                {"type": "object.preview", "id": note, "patch": {"x": x, "y": 780}}
            )
        # Only the first: the others came within PREVIEW_MIN_INTERVAL.
        self.assertEqual(other_tab.receive_json_from()["patch"]["x"], 780)
        self.assertTrue(other_tab.receive_nothing())
        self.assertEqual(player.receive_json_from()["type"], "object.deleted")
        self.assertTrue(player.receive_nothing())

    def test_a_map_change_makes_the_previews_read_the_fog_anew(self):
        gm, _objects = self.join(self.gm)
        note = str(self.note.pk)
        gm.send_json_to(
            {"type": "object.preview", "id": note, "patch": {"x": 780, "y": 780}}
        )
        gm.receive_nothing()
        self.assertIsNotNone(gm.consumer.preview_fog)
        # A note's upsert leaves it.
        gm.send_json_to({"type": "object.update", "id": note, "patch": {"x": 140}})
        self.assertEqual(gm.receive_json_from()["type"], "object.upserted")
        self.assertIsNotNone(gm.consumer.preview_fog)
        # The map's upsert drops it.
        gm.send_json_to(
            {"type": "object.update", "id": str(self.map.pk), "patch": {"x": 1}}
        )
        receive_until(
            gm,
            lambda received: any(
                m["type"] == "object.upserted" and m["object"]["id"] == str(self.map.pk)
                for m in received
            ),
        )
        self.assertIsNone(gm.consumer.preview_fog)

    def test_a_vertex_drag_into_the_fog_reaches_no_player(self):
        gm, _objects = self.join(self.gm)
        player, _objects = self.join(self.player)
        path = str(self.path.pk)
        # The box stays near the PC, the dragged node reaches into the fog.
        nodes = [{"x": 0, "y": 0}, {"x": 650, "y": 650}]
        gm.send_json_to(
            {"type": "object.preview", "id": path, "patch": {"data": {"nodes": nodes}}}
        )
        self.assertEqual(
            player.receive_json_from(), {"type": "object.deleted", "id": path}
        )
        self.assertTrue(player.receive_nothing())

    def test_previews_of_what_players_know_still_reach_them_in_the_fog(self):
        player, _objects = self.join(self.player)
        gm, _objects = self.join(self.gm)
        pet = str(self.pet_token.pk)
        gm.send_json_to(
            {"type": "object.preview", "id": pet, "patch": {"x": 775, "y": 775}}
        )
        self.assertEqual(player.receive_json_from()["type"], "object.preview")

    def test_players_neither_get_nor_change_fogged_objects(self):
        gm, gm_objects = self.join(self.gm)
        player, player_objects = self.join(self.player)
        wolf, pet = str(self.wolf_token.pk), str(self.pet_token.pk)

        self.assertNotIn(wolf, player_objects)
        # Their pet in the fog stays in sight: players know it.
        self.assertIn(pet, player_objects)
        self.assertIn(str(self.pc.pk), player_objects)
        self.assertIs(gm_objects[wolf]["fogged"], True)

        gm.send_json_to({"type": "object.preview", "id": wolf, "patch": {"x": 790}})
        gm.send_json_to({"type": "object.update", "id": wolf, "patch": {"x": 780}})
        upserts = receive_until(
            gm, lambda received: any(m["type"] == "object.upserted" for m in received)
        )
        self.assertEqual(upserts[0]["object"]["id"], wolf)
        self.assertTrue(player.receive_nothing())

        # Even while players may edit everything, a fogged object is unknown.
        allow(self.table, {"edit_all": True})
        player.send_json_to({"type": "object.update", "id": wolf, "patch": {"x": 100}})
        self.assertEqual(
            player.receive_json_from(),
            {
                "type": "error",
                "code": "object.unknown",
                "message": "unknown object",
                "id": wolf,
            },
        )

    def test_duplicating_takes_the_fog_lock(self):
        gm, _objects = self.join(self.gm)
        with mock.patch("taflor_server.fog.lock", wraps=fog.lock) as lock:
            gm.send_json_to(
                {
                    "type": "object.duplicate",
                    "ids": [str(self.wolf_token.pk)],
                    "x": 900,
                    "y": 900,
                    "request": "copy",
                }
            )
            receive_until(
                gm,
                lambda received: any(
                    m["type"] == "object.duplicated" for m in received
                ),
            )
        self.assertTrue(lock.called)
        self.assertEqual(lock.call_args_list[0].args[0].pk, self.table.pk)

    def test_duplicated_maps_reveal_and_duplicates_in_fog_are_fogged(self):
        def place():
            hero = token(self, 3000, 500, source=self.character)
            clue = TableObject.objects.create(
                table=self.table, kind=TableObject.KIND_NOTE, x=3350, y=450
            )
            return str(hero.pk), str(clue.pk)

        hero, clue = place()
        gm, _objects = self.join(self.gm)
        player, player_objects = self.join(self.player)
        self.assertIn(clue, player_objects)

        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.map.pk), str(self.wolf_token.pk)],
                "x": 3000,
                "y": 500,
                "request": "copy",
            }
        )
        messages = receive_until(
            gm, lambda received: any(m["type"] == "object.duplicated" for m in received)
        )
        copies = next(m["ids"] for m in messages if m["type"] == "object.duplicated")
        upserts = {
            m["object"]["id"]: m["object"]
            for m in messages
            if m["type"] == "object.upserted"
        }
        self.assertIsNotNone(upserts[copies[0]]["fog"])
        self.assertIs(upserts[copies[1]]["fogged"], True)
        self.assertIs(upserts[clue]["fogged"], True)

        def until(received):
            return any(m["type"] == "object.deleted" for m in received) and any(
                m["type"] == "object.upserted" and m["object"]["id"] == copies[0]
                for m in received
            )

        player_messages = receive_until(player, until)
        self.assertEqual(
            [m["id"] for m in player_messages if m["type"] == "object.deleted"], [clue]
        )
        received = {
            m["object"]["id"] for m in player_messages if m["type"] == "object.upserted"
        }
        self.assertIn(copies[0], received)
        self.assertNotIn(copies[1], received)
        # The PC token under the copy stays in sight.
        self.assertNotIn(hero, [m.get("id") for m in player_messages])


@mock.patch("taflor_server.protocol.group_send")
class FogLockTests(TestCase):
    """Every transaction that changes or works out ``fogged`` takes the
    table's fog lock before it locks or writes a row."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    def assert_locks_first(self, action):
        with (
            CaptureQueriesContext(connection) as queries,
            self.captureOnCommitCallbacks(execute=True),
        ):
            action()
        assert_fog_lock_first(self, queries)

    def test_deleting_locks_no_object_row(self, group_send):
        """delete_object reads the object again without a row lock, so it keeps
        combat.add's order: the combat first, then the token (its key share)."""
        Combat.objects.create(table=self.table)
        with (
            CaptureQueriesContext(connection) as queries,
            self.captureOnCommitCallbacks(execute=True),
        ):
            operations.delete_object(self.table, self.wolf_token)
        locks = [query["sql"] for query in queries if "FOR UPDATE" in query["sql"]]
        self.assertTrue(any('FROM "table_combat"' in sql for sql in locks))
        self.assertFalse(any('FROM "table_tableobject"' in sql for sql in locks))

        # Creations, updates, resets, reveals, removing and deleting a battlemap
        # take the fog lock first.
        moved = TableObject.objects.select_related("table").get(pk=self.pc.pk)
        moved.x = 600
        spare = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            x=3000,
            width=100,
            height=100,
            data={"grid": GRID},
        )
        actions = {
            "note": lambda: operations.create_object(
                self.table, self.gm, TableObject.KIND_NOTE, {"x": 800, "y": 500}
            ),
            "file": lambda: operations.create_file_object(
                self.table, self.gm, image_bytes(), "image/png", 800, 800
            ),
            "reset": lambda: operations.reset_fog(self.table, self.map),
            "reveal": lambda: operations.reveal_for_token(moved, (100, 100)),
            "token move": lambda: operations.update_object(
                self.table, self.pc.pk, {"x": 500}
            ),
            "fog off": lambda: operations.update_object(
                self.table, self.map.pk, {"data": {"fog": {"enabled": False}}}
            ),
            "map move": lambda: operations.update_object(
                self.table, self.map.pk, {"x": 10}
            ),
            "remove battlemap": lambda: operations.remove_battlemap(self.table, spare),
            "delete map": lambda: operations.delete_object(self.table, self.map),
        }
        for name, action in actions.items():
            with self.subTest(action=name):
                self.assert_locks_first(
                    lambda action=action: transaction.atomic()(action)()
                )


class FogLockRaceTests(TransactionTestCase):
    def setUp(self):
        fog_world(self)

    def test_a_move_waits_while_another_fog_change_runs(self):
        """A foe moved while a map change holds the fog lock waits for it, so it
        works its ``fogged`` out from the map's new state."""
        locked, release, moved = threading.Event(), threading.Event(), threading.Event()

        def map_change():
            try:
                with transaction.atomic():
                    fog.lock(self.table)
                    locked.set()
                    release.wait(10)
                    TableObject.objects.filter(pk=self.map.pk).update(fog_explored=b"")
            finally:
                connection.close()

        def move():
            try:
                operations.update_object(
                    self.table, self.wolf_token.pk, {"x": 75, "y": 75}
                )
                moved.set()
            finally:
                connection.close()

        holder = threading.Thread(target=map_change)
        holder.start()
        self.assertTrue(locked.wait(10))
        mover = threading.Thread(target=move)
        mover.start()
        self.assertFalse(moved.wait(0.5))
        release.set()
        self.assertTrue(moved.wait(10))
        holder.join(10)
        mover.join(10)
        # The move saw the cleared mask: the foe stands in unexplored fog.
        self.wolf_token.refresh_from_db()
        self.assertEqual((self.wolf_token.x, self.wolf_token.fogged), (75, True))


class HostLockOrderTests(TransactionTestCase):
    """A host's transaction that calls several ``api`` functions takes the fog
    lock before any row, as the socket does: a socket's change that comes in
    between waits for the host instead of deadlocking with it."""

    def setUp(self):
        fog_world(self)
        self.die = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_DIE, x=500, y=500, data={}
        )

    def assert_no_deadlock(self, host_first, host_then, socket_change):
        """``host_first()`` and then ``host_then()`` in one transaction, with
        ``socket_change()`` arriving in between in a second connection."""
        ready, go = threading.Event(), threading.Event()
        errors = {}

        def host():
            try:
                with transaction.atomic():
                    host_first()
                    ready.set()
                    go.wait(10)
                    host_then()
            except Exception as error:
                errors["host"] = error
            finally:
                ready.set()
                connection.close()

        def socket():
            try:
                with transaction.atomic():
                    socket_change()
            except Exception as error:
                errors["socket"] = error
            finally:
                connection.close()

        first = threading.Thread(target=host)
        first.start()
        self.assertTrue(ready.wait(10))
        second = threading.Thread(target=socket)
        second.start()
        # Long enough for the socket to block on whatever lock it waits for.
        second.join(0.5)
        go.set()
        first.join(15)
        second.join(15)
        self.assertFalse(first.is_alive() or second.is_alive(), "still waiting")
        self.assertEqual(errors, {})

    def move(self, obj):
        return lambda: operations.update_object(self.table, obj.pk, {"x": 120})

    def test_sync_source_then_object_changed(self):
        self.assert_no_deadlock(
            lambda: api.sync_source(self.wolf, {"health": 3}),
            lambda: api.object_changed(self.wolf_token),
            self.move(self.wolf_token),
        )
        self.wolf_token.refresh_from_db()
        self.assertEqual((self.wolf_token.data["health"], self.wolf_token.x), (3, 120))

    def test_sync_source_then_source_removed(self):
        self.assert_no_deadlock(
            lambda: api.sync_source(self.wolf, {"health": 3}),
            lambda: api.source_removed(self.wolf),
            self.move(self.wolf_token),
        )

    def test_change_die_then_a_fog_change(self):
        self.assert_no_deadlock(
            lambda: api.change_die(self.table, self.die.pk, 4),
            lambda: api.table_lock(self.table),
            self.move(self.die),
        )

    def test_update_table_then_a_fog_change(self):
        self.assert_no_deadlock(
            lambda: api.update_table(self.table, {"name": "Harbour"}),
            lambda: api.table_lock(self.table),
            lambda: api.place_free(self.table, 0, 0, 50, 50),
        )


@mock.patch("taflor_server.protocol.group_send")
class SourceOwnersAndFogTests(TestCase):
    """A token's owners come from its source: when the host repoints, unlinks
    or changes the owners, the token goes into or out of the fog."""

    @classmethod
    def setUpTestData(cls):
        fog_world(cls)

    def setUp(self):
        self.enterContext(translation.override("en"))
        self.players = self.table.players_group
        # The player's pet out in the fog: owned, so not fogged.
        self.pet_token = token(self, 800, 700, source=self.pet)
        self.wolf_token.refresh_from_db()
        self.assertTrue(self.wolf_token.fogged)

    def run_api(self, call):
        with self.captureOnCommitCallbacks(execute=True):
            return call()

    def test_an_unlinked_token_goes_into_the_fog(self, group_send):
        with CaptureQueriesContext(connection) as queries:
            self.run_api(lambda: api.source_removed(self.pet))
        assert_fog_lock_first(self, queries)
        self.pet_token.refresh_from_db()
        self.assertTrue(self.pet_token.fogged)
        self.assertIn(str(self.pet_token.pk), deleted_ids(group_send, self.players))

    def test_a_repointed_token_follows_its_new_owners(self, group_send):
        with CaptureQueriesContext(connection) as queries:
            self.run_api(lambda: api.repoint_sources({self.wolf: self.pet}))
        assert_fog_lock_first(self, queries)
        self.wolf_token.refresh_from_db()
        self.assertFalse(self.wolf_token.fogged)
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))
        group_send.reset_mock()
        self.run_api(lambda: api.repoint_sources({self.pet: self.npc}))
        self.pet_token.refresh_from_db()
        self.assertTrue(self.pet_token.fogged)
        self.assertIn(str(self.pet_token.pk), deleted_ids(group_send, self.players))

    def test_object_changed_reads_where_the_token_stands_now(self, group_send):
        # The host loaded the pet by the player's character, then it moved
        # out into the fog. Losing its owner fogs it where it stands now.
        stale = token(self, 150, 100, source=self.pet)
        TableObject.objects.filter(pk=stale.pk).update(x=775, y=675)
        self.host.provider.change(self.pet, owner_user_ids=())
        self.run_api(lambda: api.object_changed(stale))
        self.assertTrue(stale.fogged)
        stale.refresh_from_db()
        self.assertTrue(stale.fogged)

    def test_an_owner_change_reaches_the_fog_through_object_changed(self, group_send):
        self.host.provider.change(self.wolf, owner_user_ids=(self.player.pk,))
        self.run_api(lambda: api.object_changed(self.wolf_token))
        self.wolf_token.refresh_from_db()
        self.assertFalse(self.wolf_token.fogged)
        self.assertIn(str(self.wolf_token.pk), upserted_ids(group_send, self.players))
        group_send.reset_mock()
        self.host.provider.change(self.wolf, owner_user_ids=())
        self.run_api(lambda: api.object_changed(self.wolf_token))
        self.wolf_token.refresh_from_db()
        self.assertTrue(self.wolf_token.fogged)
        self.assertIn(str(self.wolf_token.pk), deleted_ids(group_send, self.players))
