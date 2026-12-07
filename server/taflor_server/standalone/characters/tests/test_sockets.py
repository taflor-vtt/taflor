"""The characters at the table, over its socket (design-ex §9)."""

from django.test import TestCase

from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.characters.tests.world import (
    CharactersWorld,
    on_characters_host,
)
from taflor_server.testing.fixtures import make_object
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import has_message


@on_characters_host
class SocketTests(CharactersWorld, TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        from taflor_server.models import Table

        self.cellar = Table.objects.create(game=self.game, name="Cellar")
        self.anna_token = make_object(
            self.table,
            kind="token",
            source=self.anna.ref,
            data={"health": {"value": 10, "max": 10}},
        )
        self.anna_there = make_object(
            self.cellar,
            kind="token",
            source=self.anna.ref,
            data={"health": {"value": 10, "max": 10}},
        )
        self.goblin_token = make_object(
            self.table,
            kind="token",
            source=self.goblin.ref,
            data={"condition": "Poisoned", "hide_condition": True},
        )

    def update(self, socket, token, data):
        socket.send_json_to(
            {"type": "object.update", "id": str(token.pk), "patch": {"data": data}}
        )

    def players_edit_everything(self):
        """The table's switch that lets players change tokens' data
        (``edit_all``): without it only the GM does, on the table."""
        self.table.settings = {"player_permissions": {"edit_all": True}}
        self.table.save(update_fields=["settings"])

    def test_without_the_tables_switch_only_the_gm_changes_data(self):
        player = self.join(self.player)
        self.update(player, self.anna_token, {"health": {"value": 6, "max": 10}})
        receive_until(player, has_message("error"))
        self.assertEqual(Character.objects.get(pk=self.anna.pk).health, 10)
        gm = self.join(self.gm)
        self.update(gm, self.anna_token, {"health": {"value": 7, "max": 10}})
        receive_until(gm, has_message("object.upserted"))
        self.assertEqual(Character.objects.get(pk=self.anna.pk).health, 7)
        self.anna_there.refresh_from_db()
        self.assertEqual(self.anna_there.data["health"], {"value": 7, "max": 10})

    def test_a_player_changes_their_characters_health(self):
        self.players_edit_everything()
        player = self.join(self.player)
        gm = self.join(self.gm)
        self.update(player, self.anna_token, {"health": {"value": 6, "max": 10}})
        receive_until(gm, has_message("object.upserted"))
        self.anna.refresh_from_db()
        self.assertEqual(self.anna.health, 6)
        self.anna_there.refresh_from_db()
        self.assertEqual(self.anna_there.data["health"], {"value": 6, "max": 10})

    def test_the_gms_switch_hides_the_condition_from_players(self):
        player = self.join(self.player)
        gm = self.join(self.gm)
        self.goblin.refresh_from_db()
        state = self.sockets.open(self.table, self.player)
        state.connect()
        objects = {o["id"]: o for o in state.receive_json_from()["objects"]}
        self.assertNotIn("condition", objects[str(self.goblin_token.pk)]["data"])
        self.assertNotIn("hide_condition", objects[str(self.goblin_token.pk)]["data"])
        state.disconnect()
        gm_state = self.sockets.open(self.table, self.gm)
        gm_state.connect()
        gm_objects = {o["id"]: o for o in gm_state.receive_json_from()["objects"]}
        goblin = gm_objects[str(self.goblin_token.pk)]
        self.assertEqual(goblin["data"]["condition"], "Poisoned")
        self.assertEqual(goblin["meta"], {"standalone": {"npc": True}})
        gm_state.disconnect()
        player.disconnect()
        gm.disconnect()
