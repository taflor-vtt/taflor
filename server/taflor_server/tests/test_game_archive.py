"""Archived games (``api.archive_game``, ``api.restore_game``): their table pages show only
that the game is archived, and their sockets are refused at connect."""

from django.test import TestCase
from django.urls import reverse

from taflor_server import api
from taflor_server.consumers import CLOSE_DENIED
from taflor_server.models import Game
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world


class ArchiveTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.url = reverse("table:detail", args=[self.table.pk])

    def test_archive_and_restore(self):
        game = api.archive_game(self.game)
        archived_at = Game.objects.get(pk=game.pk).archived_at
        self.assertIsNotNone(archived_at)
        # Again: nothing changes.
        api.archive_game(game)
        self.assertEqual(Game.objects.get(pk=game.pk).archived_at, archived_at)
        api.restore_game(game)
        self.assertIsNone(Game.objects.get(pk=game.pk).archived_at)

    def test_the_table_page_of_an_archived_game(self):
        api.archive_game(self.game)
        self.client.force_login(self.gm)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 410)
        self.assertContains(response, "This game is archived", status_code=410)
        self.assertNotContains(response, "Ruins", status_code=410)
        self.assertNotContains(response, "table-config", status_code=410)

    def test_its_sockets_are_refused(self):
        api.archive_game(self.game)
        self.table.refresh_from_db()
        socket = self.sockets.open(self.table, self.gm)
        socket.connect()
        self.assertEqual(
            socket.receive_output(), {"type": "websocket.close", "code": CLOSE_DENIED}
        )
        api.restore_game(self.game)
        socket = self.sockets.open(self.table, self.gm)
        self.assertTrue(socket.connect()[0])
        self.assertEqual(socket.receive_json_from()["type"], "state")
