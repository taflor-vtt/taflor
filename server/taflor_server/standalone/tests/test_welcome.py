"""A new table of the standalone server starts with the welcome notes (``games.welcome``)."""

import shutil
import tempfile

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from taflor_server import api
from taflor_server.models import GameImportJob, TableObject
from taflor_server.standalone import language
from taflor_server.standalone.models import InstanceSetting
from taflor_server.standalone.tests.test_game_transfer import IMPORT, archive_of, upload
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld

ENGLISH = ["Welcome to the table", "For the game master"]
GERMAN = ["Willkommen am Tisch", "Für die Spielleitung"]


def notes(table):
    return list(TableObject.objects.filter(table=table, kind="note").order_by("x"))


def overlap(a, b):
    return (
        a.x < b.x + b.width
        and b.x < a.x + a.width
        and a.y < b.y + b.height
        and b.y < a.y + a.height
    )


@override_settings(TABLE_HOST=HOST)
class NewTableTests(StandaloneWorld, TestCase):
    def new_table(self, **headers):
        self.log_in(self.gm)
        response = self.client.post(
            reverse("games:new_table", args=["nordlicht"]),
            {"name": "Cellar"},
            **headers,
        )
        self.assertEqual(response.status_code, 302)
        return self.game.tables.get(name="Cellar")

    def test_a_new_table_starts_with_the_welcome_notes(self):
        table = self.new_table(HTTP_ACCEPT_LANGUAGE="en")
        first, second = notes(table)
        self.assertEqual([first.name, second.name], ENGLISH)
        # The game master's note is hidden from the players, the welcome note isn't.
        self.assertEqual([first.hidden, second.hidden], [False, True])
        for note in (first, second):
            # Ordinary notes of the GM's: the GM edits, shows or deletes them.
            self.assertEqual(note.created_by, self.gm)
            self.assertEqual(note.data["style"], "papers:index")
            self.assertEqual((note.width, note.height), (320, 640))
        self.assertFalse(overlap(first, second))
        self.assertIn("## Welcome to the table", first.data["text"])
        self.assertIn("*Delete*", first.data["text"])
        # The way to the game's invites, a link on this site.
        self.assertIn("(/g/nordlicht/#invites)", second.data["text"])
        self.assertIn("*Hide from players*", second.data["text"])

    def test_in_the_creators_language(self):
        table = self.new_table(HTTP_ACCEPT_LANGUAGE="de")
        self.assertEqual([note.name for note in notes(table)], GERMAN)
        self.assertIn("*Vor Spielern verbergen*", notes(table)[1].data["text"])

    def test_else_in_the_instances_language(self):
        InstanceSetting.objects.create(key="instance.language", value="de")
        language.forget()
        self.addCleanup(language.forget)
        table = self.new_table(HTTP_ACCEPT_LANGUAGE="fr")
        self.assertEqual([note.name for note in notes(table)], GERMAN)

    def test_they_keep_clear_of_what_the_table_holds(self):
        table = api.create_table(self.game, "Cellar", self.gm)
        first, second = notes(table)
        TableObject.objects.filter(pk__in=[first.pk, second.pk]).delete()
        # A host that laid out something in the middle first: the notes go beside it.
        blocker = api.create_object(
            table,
            self.gm,
            api.KIND_NOTE,
            {"x": -200, "y": -200, "width": 400, "height": 400, "data": {"text": "x"}},
        )
        from taflor_server.standalone.games import welcome

        welcome.lay_out(table, self.gm)
        for note in notes(table):
            if note.pk != blocker.pk:
                self.assertFalse(overlap(note, blocker))

    def test_a_copied_table_gets_none(self):
        table = api.create_table(self.game, "Cellar", self.gm)
        copy = api.clone_table(table, self.other_game, created_by=self.other_gm)
        self.assertEqual(len(notes(copy)), 2)


@override_settings(TABLE_HOST=HOST, ALLOWED_HOSTS=["testserver"])
class SocketTests(StandaloneWorld, TransactionTestCase):
    """What each role receives at the table. A ``TransactionTestCase``: the socket reads the
    database in another thread."""

    def setUp(self):
        super().setUp()
        type(self).setUpTestData()

    def received_notes(self, user, table):
        from taflor_server.standalone.asgi import application

        self.log_in(user)
        cookie = f"sessionid={self.client.cookies['sessionid'].value}".encode()

        async def state():
            socket = WebsocketCommunicator(
                application,
                f"/ws/table/{table.pk}/",
                headers=[(b"cookie", cookie), (b"origin", b"http://testserver")],
            )
            connected, _ = await socket.connect()
            self.assertTrue(connected)
            try:
                while True:
                    message = await socket.receive_json_from(timeout=5)
                    if message["type"] == "state":
                        return message
            finally:
                await socket.disconnect()

        objects = async_to_sync(state)()["objects"]
        return [obj["name"] for obj in objects if obj["kind"] == "note"]

    def test_a_player_doesnt_receive_the_game_masters_note(self):
        table = api.create_table(self.game, "Cellar", self.gm)
        self.assertEqual(sorted(self.received_notes(self.gm, table)), sorted(ENGLISH))
        self.assertEqual(self.received_notes(self.player, table), [ENGLISH[0]])


@override_settings(TABLE_HOST=HOST, TABLE_IMPORT_JOBS_INLINE=True)
class ImportTests(StandaloneWorld, TestCase):
    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        data_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, data_dir, True)
        self.enterContext(override_settings(MEDIA_ROOT=media, TABLE_DATA_DIR=data_dir))

    def test_an_imported_table_gets_none(self):
        # The archive's table is empty, and stays empty after the import.
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())
        self.log_in(self.gm)
        self.client.post(IMPORT, {"archive": upload(archive_of(self.game))})
        job = GameImportJob.objects.get(actor=self.gm)
        self.assertEqual(job.status, GameImportJob.DONE, job.message)
        imported = job.game.tables.get()
        self.assertFalse(TableObject.objects.filter(table=imported).exists())
