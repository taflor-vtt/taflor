"""Status effect icons on linked tokens and the GM's switch that hides them
from players (``hide_status``): the data-key policies of the source's
provider decide who writes and who sees them (§5.3)."""

from unittest import mock

from django.test import TestCase

from taflor_server import operations, protocol
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.shaping import shape
from taflor_server.table_settings import apply_table_patch, clean_settings_patch
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import add_source, create_table_world, has_message

BLEEDING = {
    "name": {"de": "Blutend", "en": "Bleeding"},
    "icon": "fas fa-tint",
    "color": "danger",
    "value": 2,
}


def allow(table, permissions):
    apply_table_patch(
        table, clean_settings_patch(table, {"player_permissions": permissions})
    )


class StatusTestCase(TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        # A character whose status effects the host mirrors onto its tokens.
        self.hero = add_source(
            self,
            "character",
            "Hero",
            owner_user_ids=(self.player.pk,),
            frame_user_id=self.player.pk,
            mirrored_keys=("status_effects",),
        )

    def token(self, source=None, table=None, **data):
        return TableObject.objects.create(
            table=table or self.table,
            kind=TableObject.KIND_TOKEN,
            source=(source or self.hero).as_dict(),
            data={"shape": "round", "health": {"value": 6, "max": 6}, **data},
        )

    def committed(self, change):
        with (
            mock.patch("taflor_server.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            change()
        return [(c.args[0], c.args[1]) for c in group_send.call_args_list]


class TokenStatusEffectTests(StatusTestCase):
    def test_a_token_starts_with_the_characters_status_effects(self):
        self.host.provider.update(self.hero, status_effects=[BLEEDING])
        with mock.patch("taflor_server.protocol.group_send"):
            new = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_TOKEN,
                {"source": self.hero.as_dict()},
            )
        self.assertEqual(new.data["status_effects"], [BLEEDING])

        # Sources that mirror nothing give a token nothing.
        with mock.patch("taflor_server.protocol.group_send"):
            other = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_TOKEN,
                {"source": self.other_character.as_dict()},
            )
        self.assertNotIn("status_effects", other.data)

    def test_status_changes_follow_live_and_a_last_one_removes_the_key(self):
        token = self.token()
        sent = self.committed(
            lambda: self.host.provider.update(
                self.hero, status_effects=[{**BLEEDING, "value": 1}]
            )
        )
        token.refresh_from_db()
        self.assertEqual(token.data["status_effects"], [{**BLEEDING, "value": 1}])
        self.assertEqual(
            [group for group, _message in sent],
            [self.table.gm_group, self.table.players_group],
        )

        self.committed(
            lambda: self.host.provider.update(self.hero, status_effects=[BLEEDING])
        )
        token.refresh_from_db()
        self.assertEqual(token.data["status_effects"], [BLEEDING])

        self.committed(
            lambda: self.host.provider.update(self.hero, status_effects=None)
        )
        token.refresh_from_db()
        self.assertNotIn("status_effects", token.data)
        self.assertEqual(token.data["health"], {"value": 6, "max": 6})

    def test_no_client_patch_writes_the_status_effects(self):
        token = self.token(status_effects=[BLEEDING])
        operations.update_object(
            self.table, str(token.pk), {"data": {"status_effects": []}}
        )
        token.refresh_from_db()
        self.assertEqual(token.data["status_effects"], [BLEEDING])


class HideFromPlayersTests(TableSocketTestMixin, StatusTestCase):
    def setUp(self):
        super().setUp()
        self.host.provider.update(self.hero, status_effects=[BLEEDING])
        self.hidden = self.token(status_effects=[BLEEDING], hide_status=True)

    def test_players_get_neither_the_hidden_data_nor_the_switches(self):
        player = shape(self.hidden, False)["data"]
        self.assertNotIn("status_effects", player)
        self.assertNotIn("hide_status", player)
        self.assertEqual(player["health"], {"value": 6, "max": 6})

        gm = shape(self.hidden, True)["data"]
        self.assertEqual(gm["status_effects"], [BLEEDING])
        self.assertIs(gm["hide_status"], True)

        # Switched off, players see the effects but still not the switch.
        self.hidden.data = {**self.hidden.data, "hide_status": False}
        player = shape(self.hidden, False)["data"]
        self.assertEqual(player["status_effects"], [BLEEDING])
        self.assertNotIn("hide_status", player)

    def test_the_gm_switches_and_players_hear_it_without_the_data(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.hidden.pk),
                "patch": {"data": {"hide_status": False}},
            }
        )
        messages = receive_until(player, has_message("object.upserted"))
        (upserted,) = [m for m in messages if m["type"] == "object.upserted"]
        self.assertEqual(upserted["object"]["data"]["status_effects"], [BLEEDING])
        self.assertNotIn("hide_status", upserted["object"]["data"])
        self.hidden.refresh_from_db()
        self.assertIs(self.hidden.data["hide_status"], False)

    def test_the_gm_switches_the_civic_stars_too(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.hidden.pk),
                "patch": {"data": {"hide_civic": True}},
            }
        )
        messages = receive_until(player, has_message("object.upserted"))
        (upserted,) = [m for m in messages if m["type"] == "object.upserted"]
        self.assertNotIn("hide_civic", upserted["object"]["data"])
        self.hidden.refresh_from_db()
        self.assertIs(self.hidden.data["hide_civic"], True)

    def test_players_never_write_the_switches(self):
        allow(self.table, {"edit_all": True})
        self.hidden.controlled_by.set([self.player])
        player = self.join(self.player)
        player.send_json_to(
            {
                "type": "object.update",
                "id": str(self.hidden.pk),
                "patch": {
                    "data": {
                        "hide_status": False,
                        "hide_civic": True,
                        "shape": "square",
                    }
                },
            }
        )
        receive_until(player, has_message("object.upserted"))
        self.hidden.refresh_from_db()
        self.assertIs(self.hidden.data["hide_status"], True)
        self.assertNotIn("hide_civic", self.hidden.data)
        self.assertEqual(self.hidden.data["shape"], "square")

    def test_a_players_new_object_never_carries_the_switches(self):
        allow(self.table, {"edit_all": True})
        player = self.join(self.player)
        player.send_json_to(
            {
                "type": "object.create",
                "kind": "token",
                "request": "r1",
                "x": 10.0,
                "y": 10.0,
                "data": {"hide_status": True, "shape": "square"},
            }
        )
        messages = receive_until(player, has_message("object.created"))
        (reply,) = [m for m in messages if m["type"] == "object.created"]
        new = TableObject.objects.get(pk=reply["id"])
        self.assertNotIn("hide_status", new.data)
        self.assertEqual(new.data["shape"], "square")

    def test_switches_are_booleans(self):
        with self.assertRaises(ProtocolError):
            protocol.apply_data_policies(
                self.table,
                TableObject.KIND_TOKEN,
                self.hero.as_dict(),
                {"data": {"hide_status": "yes"}},
                True,
            )

    def test_a_copy_keeps_the_switches_and_reads_the_character_again(self):
        self.host.provider.change(self.hero, data={})
        gm = self.join(self.gm)
        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.hidden.pk)],
                "x": 0.0,
                "y": 0.0,
                "request": "r1",
            }
        )
        messages = receive_until(gm, has_message("object.duplicated"))
        (reply,) = [m for m in messages if m["type"] == "object.duplicated"]
        copy = TableObject.objects.get(pk=reply["ids"][0])
        self.assertIs(copy.data["hide_status"], True)
        # The character has no status effect any more.
        self.assertNotIn("status_effects", copy.data)
