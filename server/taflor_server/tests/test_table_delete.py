"""Deleting a table (``api.delete_table``): its objects go with it, the roll log keeps its
entries, and its open sockets close once the transaction commits."""

from django.db import transaction
from django.test import TestCase

from taflor_server import api
from taflor_server.consumers import CLOSE_DENIED
from taflor_server.models import RollRecord, Table, TableObject
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world


class DeleteTableTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)

    def test_the_table_and_its_objects_go(self):
        api.create_object(self.table, None, "note", {"x": 0, "y": 0})
        other = api.create_table(self.game, "Harbour", self.gm)
        api.create_object(other, None, "note", {"x": 0, "y": 0})
        api.delete_table(self.table)
        self.assertFalse(Table.objects.filter(pk=self.table.pk).exists())
        self.assertFalse(TableObject.objects.filter(table_id=self.table.pk).exists())
        # The game's other table keeps everything.
        self.assertEqual(TableObject.objects.filter(table=other).count(), 1)

    def test_the_roll_log_keeps_its_entries(self):
        record = RollRecord.objects.create(
            game=self.game, table=self.table, user=self.player, entry={"total": 7}
        )
        api.delete_table(self.table)
        record.refresh_from_db()
        self.assertIsNone(record.table_id)

    def test_open_sockets_close(self):
        sockets = []
        for user in (self.gm, self.player):
            socket = self.sockets.open(self.table, user)
            self.assertTrue(socket.connect()[0])
            socket.receive_all()
            sockets.append(socket)
        with self.sockets.broadcasts():
            api.delete_table(Table.objects.get(pk=self.table.pk))
        for socket in sockets:
            error = socket.receive_json_from()
            self.assertEqual(
                (error["type"], error["code"], error["message"]),
                ("error", "role.denied", "this table was deleted"),
            )
            self.assertEqual(
                socket.receive_output(),
                {"type": "websocket.close", "code": CLOSE_DENIED},
            )

    def test_a_rollback_closes_nothing(self):
        socket = self.sockets.open(self.table, self.gm)
        self.assertTrue(socket.connect()[0])
        socket.receive_all()
        with self.sockets.broadcasts():
            try:
                with transaction.atomic():
                    api.delete_table(Table.objects.get(pk=self.table.pk))
                    raise RuntimeError("rolled back")
            except RuntimeError:
                pass
        self.assertTrue(Table.objects.filter(pk=self.table.pk).exists())
        self.assertTrue(socket.receive_nothing())
