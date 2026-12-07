"""A document's picture (user decision Q3): stored under ``docs/<game>/`` with a random
name, visible from ``limited`` on, and gone with its document."""

import shutil
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from taflor_server.documents import access, store
from taflor_server.documents.errors import DOC_CONFLICT, DOC_FORBIDDEN
from taflor_server.documents.tests.helpers import GM, PLAYER, DocumentTestCase
from taflor_server.tests.utils import image_bytes


def upload():
    return SimpleUploadedFile("Portrait of Rook.png", image_bytes(), "image/png")


class ImageTest(DocumentTestCase):
    def setUp(self):
        super().setUp()
        self.media = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.media, True)
        self.enterContext(override_settings(MEDIA_ROOT=str(self.media)))
        self.document = self.create(self.alice, PLAYER)

    def files(self):
        return sorted(
            str(path.relative_to(self.media))
            for path in self.media.rglob("*")
            if path.is_file()
        )

    def test_set_replace_and_remove(self):
        with self.captureOnCommitCallbacks(execute=True):
            document = store.set_image(
                self.game, self.alice, PLAYER, self.document.pk, upload(), base=1
            )
        first = document.image.name
        self.assertRegex(first, rf"^docs/{self.game.pk}/[0-9a-f]{{32}}\.png$")
        self.assertEqual(document.revision, 2)
        self.assertEqual(self.files(), [first])
        with self.captureOnCommitCallbacks(execute=True):
            document = store.set_image(
                self.game, self.alice, PLAYER, self.document.pk, upload()
            )
        self.assertNotEqual(document.image.name, first)
        self.assertEqual(self.files(), [document.image.name])
        with self.captureOnCommitCallbacks(execute=True):
            document = store.set_image(self.game, self.alice, PLAYER, document.pk, None)
        self.assertFalse(document.image)
        self.assertEqual(self.files(), [])

    def test_limited_readers_see_it(self):
        document = store.set_image(
            self.game, self.alice, PLAYER, self.document.pk, upload()
        )
        shaped = access.shape(document, access.LIMITED)
        self.assertEqual(shaped["image_url"], document.image.url)
        self.assertEqual(shaped["data"], {})

    def test_only_writers_and_current_revisions(self):
        self.set_access(self.gm, GM, self.document.pk, users={self.bob.pk: 2})
        self.assertRefused(
            DOC_FORBIDDEN,
            store.set_image,
            self.game,
            self.bob,
            PLAYER,
            self.document.pk,
            upload(),
        )
        self.assertRefused(
            DOC_CONFLICT,
            store.set_image,
            self.game,
            self.alice,
            PLAYER,
            self.document.pk,
            upload(),
            base=7,
        )
        self.assertEqual(self.files(), [])

    def test_pictures_go_with_their_documents(self):
        move = self.create(
            self.alice,
            PLAYER,
            type="item",
            subtype="move",
            name="Move",
            data={},
            parent=self.document.pk,
        )
        store.set_image(self.game, self.alice, PLAYER, self.document.pk, upload())
        store.set_image(self.game, self.alice, PLAYER, move.pk, upload())
        self.assertEqual(len(self.files()), 2)
        with self.captureOnCommitCallbacks(execute=True):
            store.delete(self.game, self.alice, PLAYER, self.document.pk)
        self.assertEqual(self.files(), [])

    def test_pictures_go_with_the_game(self):
        store.set_image(self.game, self.alice, PLAYER, self.document.pk, upload())
        with self.captureOnCommitCallbacks(execute=True):
            self.game.delete()
        self.assertEqual(self.files(), [])
