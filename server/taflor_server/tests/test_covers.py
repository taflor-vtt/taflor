"""A game's cover (``covers``) and its "last played" (``Game.mark_played``)."""

import importlib
import io
import shutil
import tempfile
from datetime import timedelta

from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from taflor_server import api, covers
from taflor_server.models import Game
from taflor_server.testing.fixtures import make_game
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world
from taflor_server.uploads import UploadError


def picture(size=(1200, 400), image_format="PNG", name="picture.png"):
    buffer = io.BytesIO()
    Image.new("RGB", size, (40, 90, 120)).save(buffer, format=image_format)
    return SimpleUploadedFile(name, buffer.getvalue())


class CoverTests(TestCase):
    def setUp(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)

    def test_new_games_take_turns_with_the_default_covers(self):
        first = api.create_game("eins", "Eins")
        second = api.create_game("zwei", "Zwei")
        self.assertIn(first.cover_art, covers.DEFAULT_COVERS)
        self.assertNotEqual(first.cover_art, second.cover_art)
        self.assertEqual(
            covers.url(first), f"/static/taflor_ui/img/covers/{first.cover_art}.webp"
        )

    def test_a_game_without_one_still_shows_a_default(self):
        game = make_game()
        self.assertEqual(game.cover_art, "")
        self.assertRegex(covers.url(game), r"^/static/taflor_ui/img/covers/\w+\.webp$")

    def test_an_upload_is_cut_to_the_cover_size_as_webp(self):
        game = make_game()
        with self.captureOnCommitCallbacks(execute=True):
            covers.set_cover(game, picture())
        game.refresh_from_db()
        self.assertTrue(game.cover.name.startswith("covers/"))
        self.assertTrue(game.cover.name.endswith(".webp"))
        self.assertEqual(covers.url(game), game.cover.url)
        with Image.open(game.cover.path) as stored:
            self.assertEqual(stored.format, "WEBP")
            self.assertEqual(stored.size, (covers.WIDTH, covers.HEIGHT))

    def test_a_new_cover_or_a_default_removes_the_old_file(self):
        game = make_game()
        with self.captureOnCommitCallbacks(execute=True):
            covers.set_cover(game, picture())
        first = game.cover.name
        with self.captureOnCommitCallbacks(execute=True):
            covers.set_cover(game, picture(image_format="JPEG", name="p.jpg"))
        self.assertFalse(game.cover.storage.exists(first))
        second = game.cover.name
        with self.captureOnCommitCallbacks(execute=True):
            covers.set_art(game, "sea")
        game.refresh_from_db()
        self.assertFalse(game.cover)
        self.assertEqual(game.cover_art, "sea")
        self.assertFalse(game.cover.storage.exists(second))

    def test_a_deleted_game_takes_its_cover_along(self):
        game = make_game()
        with self.captureOnCommitCallbacks(execute=True):
            covers.set_cover(game, picture())
        name, storage = game.cover.name, game.cover.storage
        with self.captureOnCommitCallbacks(execute=True):
            game.delete()
        self.assertFalse(storage.exists(name))

    def test_what_is_not_an_image_is_refused(self):
        game = make_game()
        with self.assertRaises(UploadError):
            covers.set_cover(game, SimpleUploadedFile("x.png", b"not a picture"))
        game.refresh_from_db()
        self.assertFalse(game.cover)
        with self.assertRaises(ValueError):
            covers.set_art(game, "unknown")

    def test_the_migration_gives_every_game_a_cover(self):
        games = [make_game() for _ in range(10)]
        migration = importlib.import_module(
            "taflor_server.migrations.0015_game_cover_played"
        )
        migration.give_covers(apps, None)
        arts = [Game.objects.get(pk=game.pk).cover_art for game in games]
        self.assertEqual(arts[:8], list(migration.DEFAULT_COVERS))
        self.assertEqual(arts[8:], list(migration.DEFAULT_COVERS[:2]))


class PlayedTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_coming_to_a_table_stamps_the_game(self):
        self.assertIsNone(Game.objects.get(pk=self.game.pk).played_at)
        before = self.game.modified_at
        self.join(self.player)
        game = Game.objects.get(pk=self.game.pk)
        self.assertIsNotNone(game.played_at)
        self.assertEqual(game.modified_at, before)

    def test_at_most_every_few_minutes(self):
        now = timezone.now()
        Game.mark_played(self.game.pk, now)
        Game.mark_played(self.game.pk, now + timedelta(minutes=1))
        self.assertEqual(Game.objects.get(pk=self.game.pk).played_at, now)
        later = now + Game.PLAYED_RESOLUTION + timedelta(seconds=1)
        Game.mark_played(self.game.pk, later)
        self.assertEqual(Game.objects.get(pk=self.game.pk).played_at, later)
