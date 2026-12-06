"""A deleted table or object takes its stored file along, however it goes
(``file_cleanup``, parity C9)."""

import shutil
import tempfile
from unittest import mock

from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.db import transaction
from django.test import TestCase, override_settings

from taflor_server import api
from taflor_server.host import ROLE_GM
from taflor_server.models import Game, Table, TableObject
from taflor_server.testing.fixtures import make_game, make_table
from taflor_server.tests.utils import image_bytes, stored_table_files
from taflor_server.uploads import save_file


class FileCleanupTests(TestCase):
    def setUp(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=media))
        self.enterContext(mock.patch("taflor_server.protocol.group_send"))
        fixture = make_table(seats={"gm": ROLE_GM})
        self.table, self.game, self.gm = fixture.table, fixture.game, fixture["gm"]

    def add_files(self, table):
        """A cloth image and an image object on ``table``; their stored names."""
        save_file(table.cloth_image, "cloth.png", ContentFile(image_bytes()))
        with self.captureOnCommitCallbacks(execute=True):
            obj = api.create_file_object(
                table, self.gm, image_bytes(), "image/png", 0, 0, name="Map"
            )
        return {
            table.cloth_image.name.removeprefix("table/"),
            obj.file.name.removeprefix("table/"),
        }

    def test_a_cascade_from_the_game_removes_the_files_after_the_commit(self):
        names = self.add_files(self.table)
        self.assertEqual(stored_table_files(), names)
        with self.captureOnCommitCallbacks() as callbacks:
            Game.objects.filter(pk=self.game.pk).delete()
        # Until the commit the rows may come back, and their files with them.
        self.assertEqual(stored_table_files(), names)
        for callback in callbacks:
            callback()
        self.assertEqual(stored_table_files(), set())

    def test_deleting_a_table_or_an_object_directly_removes_its_file(self):
        names = self.add_files(self.table)
        obj = TableObject.objects.get(table=self.table)
        with self.captureOnCommitCallbacks(execute=True):
            obj.delete()
        self.assertEqual(len(stored_table_files()), 1)
        with self.captureOnCommitCallbacks(execute=True):
            Table.objects.get(pk=self.table.pk).delete()
        self.assertEqual(stored_table_files(), set())
        self.assertTrue(names)

    def test_the_operation_removes_the_file_once(self):
        self.add_files(self.table)
        obj = TableObject.objects.get(table=self.table)
        with (
            mock.patch.object(FileSystemStorage, "delete", autospec=True) as delete,
            self.captureOnCommitCallbacks(execute=True),
        ):
            api.delete_object(self.table, obj)
        self.assertEqual(delete.call_count, 1)
        self.assertEqual(delete.call_args.args[1], obj.file.name)

    def test_a_rollback_keeps_the_files(self):
        names = self.add_files(self.table)
        with self.captureOnCommitCallbacks(execute=True):
            try:
                with transaction.atomic():
                    Game.objects.filter(pk=self.game.pk).delete()
                    raise RuntimeError("roll back")
            except RuntimeError:
                pass
        self.assertEqual(stored_table_files(), names)
        self.assertTrue(Table.objects.filter(pk=self.table.pk).exists())

    def test_a_copy_keeps_its_own_files(self):
        self.add_files(self.table)
        with self.captureOnCommitCallbacks(execute=True):
            clone = api.clone_table(self.table, make_game())
        copied = {
            clone.cloth_image.name.removeprefix("table/"),
            TableObject.objects.get(table=clone).file.name.removeprefix("table/"),
        }
        with self.captureOnCommitCallbacks(execute=True):
            Game.objects.filter(pk=self.game.pk).delete()
        self.assertEqual(stored_table_files(), copied)
