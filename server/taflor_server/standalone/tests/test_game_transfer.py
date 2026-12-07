"""Game export on the standalone host (SPEC §11.4): the game screen's download for the game's
GMs and the admins, ``taflor game export``, and neither while the host doesn't offer it."""

import io
import json
import shutil
import tempfile
import zipfile
from pathlib import Path
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from taflor_server.host import TRANSFER_NONE, DefaultHost
from taflor_server.models import AuditEntry, Game
from taflor_server.standalone.host import StandaloneHost
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld
from taflor_server.transfer import export


def export_url(game):
    return reverse("manage:game_export", args=[game.key])


def no_transfer():
    return mock.patch.object(
        StandaloneHost, "game_transfer", lambda host: TRANSFER_NONE
    )


class HostTest(TestCase):
    def test_the_standalone_host_offers_both_and_the_default_neither(self):
        self.assertEqual(StandaloneHost().game_transfer(), "both")
        self.assertTrue(StandaloneHost().offers_export())
        self.assertTrue(StandaloneHost().offers_import())
        self.assertEqual(DefaultHost().game_transfer(), "none")
        self.assertFalse(DefaultHost().offers_export())
        self.assertFalse(DefaultHost().offers_import())


@override_settings(TABLE_HOST=HOST)
class ExportViewTest(StandaloneWorld, TestCase):
    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        self.data_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data_dir, True)
        self.enterContext(
            override_settings(MEDIA_ROOT=media, TABLE_DATA_DIR=str(self.data_dir))
        )

    def download(self, user):
        self.log_in(user)
        return self.client.post(export_url(self.game))

    def test_the_gm_and_an_admin_download_the_game(self):
        for user in (self.gm, self.admin):
            with self.subTest(user.username):
                response = self.download(user)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response["Content-Disposition"],
                    'attachment; filename="nordlicht.taflor.zip"',
                )
                data = b"".join(response.streaming_content)
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    meta = json.loads(archive.read("export.json"))
                self.assertEqual(meta["game"]["key"], "nordlicht")
                self.assertEqual(meta["tables"], ["tables/1.json"])
        self.assertEqual(
            AuditEntry.objects.filter(action="game.export", game=self.game).count(), 2
        )

    def test_the_archive_is_written_in_the_data_directory(self):
        made = []
        real = tempfile.TemporaryFile

        def temporary(*args, **kwargs):
            made.append(kwargs.get("dir"))
            return real(*args, **kwargs)

        with mock.patch.object(tempfile, "TemporaryFile", temporary):
            response = self.download(self.gm)
            b"".join(response.streaming_content)
        self.assertEqual(made, [self.data_dir / "transfer"])
        self.assertEqual(
            oct((self.data_dir / "transfer").stat().st_mode & 0o777), "0o700"
        )
        # Nameless: nothing is left in the folder.
        self.assertEqual(list((self.data_dir / "transfer").iterdir()), [])

    def test_a_large_game_is_the_clis(self):
        with mock.patch.object(export, "estimate", return_value=export.PAGE_LIMIT + 1):
            response = self.download(self.gm)
        self.assertContains(response, "taflor game export nordlicht", status_code=413)
        self.assertFalse(AuditEntry.objects.filter(action="game.export").exists())

    def test_a_second_export_of_the_game_waits(self):
        busy = export.ExportBusy("This game is being exported already.")
        with mock.patch.object(export, "_take_lock", side_effect=busy):
            response = self.download(self.gm)
        self.assertContains(response, "being exported already", status_code=409)
        self.assertFalse(AuditEntry.objects.filter(action="game.export").exists())

    def test_others_get_nothing(self):
        for user in (self.player, self.viewer, self.stranger, self.other_gm):
            with self.subTest(user.username):
                self.assertIn(self.download(user).status_code, (403, 404))
        self.client.force_login(self.gm)
        self.assertEqual(self.client.get(export_url(self.game)).status_code, 405)
        self.assertFalse(AuditEntry.objects.filter(action="game.export").exists())

    def test_the_game_page_offers_it(self):
        self.log_in(self.gm)
        page = self.client.get(reverse("manage:game", args=[self.game.key]))
        self.assertContains(page, export_url(self.game))

    def test_nothing_while_the_host_doesnt_offer_it(self):
        with no_transfer():
            self.assertEqual(self.download(self.admin).status_code, 404)
            page = self.client.get(reverse("manage:game", args=[self.game.key]))
        self.assertNotContains(page, export_url(self.game))


@override_settings(TABLE_HOST=HOST)
class ExportCommandTest(StandaloneWorld, TestCase):
    def setUp(self):
        super().setUp()
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        self.enterContext(override_settings(MEDIA_ROOT=media))

    def run_export(self, *args):
        out = io.StringIO()
        call_command("game", "export", *args, stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def test_export_to_a_folder_and_a_file(self):
        said = self.run_export("nordlicht", "--output", str(self.folder))
        target = self.folder / "nordlicht.taflor.zip"
        self.assertIn(str(target), said)
        with zipfile.ZipFile(target) as archive:
            self.assertIn("export.json", archive.namelist())
        # No partial file is left next to it.
        self.assertEqual([path.name for path in self.folder.iterdir()], [target.name])
        self.assertTrue(
            AuditEntry.objects.filter(action="game.export", game=self.game).exists()
        )

    def test_an_existing_file_needs_force(self):
        target = self.folder / "copy.zip"
        target.write_bytes(b"keep")
        with self.assertRaisesMessage(CommandError, "--force"):
            self.run_export("nordlicht", "--output", str(target))
        self.assertEqual(target.read_bytes(), b"keep")
        self.run_export("nordlicht", "--output", str(target), "--force")
        self.assertTrue(zipfile.is_zipfile(target))

    def test_refusals(self):
        with self.assertRaisesMessage(CommandError, "There is no game 'nope'"):
            self.run_export("nope", "--output", str(self.folder))
        with no_transfer(), self.assertRaisesMessage(CommandError, "doesn't offer"):
            self.run_export("nordlicht", "--output", str(self.folder))
        self.assertEqual(list(self.folder.iterdir()), [])


def archive_of(game):
    out = io.BytesIO()
    export.export_game(game, out)
    return out.getvalue()


def upload(data, name="nordlicht.taflor.zip"):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile(name, data, content_type="application/zip")


IMPORT = reverse("manage:game_import")


@override_settings(TABLE_HOST=HOST, TABLE_IMPORT_JOBS_INLINE=True)
class ImportViewTest(StandaloneWorld, TestCase):
    def setUp(self):
        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        self.data_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data_dir, True)
        self.enterContext(
            override_settings(MEDIA_ROOT=media, TABLE_DATA_DIR=str(self.data_dir))
        )

    def left_behind(self):
        folder = self.data_dir / "transfer"
        return sorted(path.name for path in folder.iterdir()) if folder.exists() else []

    def test_the_gm_imports_a_game_and_leads_it(self):
        from taflor_server.models import GameImportJob
        from taflor_server.standalone.models import Membership

        data = archive_of(self.game)
        self.log_in(self.gm)
        listing = self.client.get(reverse("manage:games"))
        self.assertContains(listing, IMPORT)
        response = self.client.post(IMPORT, {"archive": upload(data)})
        job = GameImportJob.objects.get(actor=self.gm)
        self.assertRedirects(response, reverse("manage:game_import_job", args=[job.pk]))
        self.assertEqual(job.status, GameImportJob.DONE, job.message)
        game = job.game
        self.assertEqual((game.key, game.name), ("nordlicht-2", "Nordlicht"))
        self.assertEqual(
            list(Membership.objects.filter(game=game).values_list("user", "role")),
            [(self.gm.pk, "gm")],
        )
        self.assertEqual(list(game.tables.values_list("name", flat=True)), ["Harbour"])
        page = self.client.get(reverse("manage:game_import_job", args=[job.pk]))
        self.assertContains(page, reverse("manage:game", args=[game.key]))
        self.assertEqual(self.left_behind(), [])
        self.assertTrue(
            AuditEntry.objects.filter(action="game.import", game=game).exists()
        )
        # Someone else's job is nobody's business.
        self.log_in(self.admin)
        url = reverse("manage:game_import_job", args=[job.pk])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_a_refused_archive_fails_the_job(self):
        from taflor_server.models import GameImportJob

        self.log_in(self.gm)
        self.client.post(IMPORT, {"archive": upload(b"no zip")})
        job = GameImportJob.objects.get(actor=self.gm)
        self.assertEqual(job.status, GameImportJob.FAILED)
        page = self.client.get(reverse("manage:game_import_job", args=[job.pk]))
        self.assertContains(page, "no zip archive")
        self.assertEqual(self.left_behind(), [])
        self.assertEqual(Game.objects.count(), 2)

    def test_an_upload_stops_at_the_limit(self):
        self.log_in(self.gm)
        with override_settings(TABLE_IMPORT={"max_archive_mb": 1}):
            response = self.client.post(
                IMPORT, {"archive": upload(b"x" * (2 * 1024 * 1024))}
            )
        self.assertContains(response, "larger than the 1 MB", status_code=413)
        self.assertEqual(self.left_behind(), [])

    def test_one_import_per_user_at_a_time(self):
        from taflor_server.models import GameImportJob

        GameImportJob.objects.create(actor=self.gm, status=GameImportJob.RUNNING)
        self.log_in(self.gm)
        response = self.client.post(IMPORT, {"archive": upload(archive_of(self.game))})
        self.assertContains(response, "An import of yours is running", status_code=409)
        self.assertEqual(self.left_behind(), [])

    def test_no_csrf_token_no_file(self):
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.gm)
        response = client.post(IMPORT, {"archive": upload(archive_of(self.game))})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.left_behind(), [])

    def test_nothing_while_the_host_doesnt_offer_it(self):
        self.log_in(self.gm)
        with no_transfer():
            listing = self.client.get(reverse("manage:games"))
            response = self.client.post(IMPORT, {"archive": upload(b"x")})
        self.assertNotContains(listing, IMPORT)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.left_behind(), [])

    def test_only_who_may_create_games(self):
        self.log_in(self.gm)
        with mock.patch(
            "taflor_server.standalone.games.views.may_create_games", return_value=False
        ):
            response = self.client.post(IMPORT, {"archive": upload(b"x")})
        self.assertEqual(response.status_code, 404)
        self.log_in(self.player)
        self.assertEqual(
            self.client.post(IMPORT, {"archive": upload(b"x")}).status_code, 403
        )
        self.assertEqual(self.left_behind(), [])


@override_settings(TABLE_HOST=HOST)
class ImportCommandTest(StandaloneWorld, TestCase):
    def setUp(self):
        super().setUp()
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        self.enterContext(
            override_settings(MEDIA_ROOT=media, TABLE_DATA_DIR=str(self.folder))
        )
        self.archive = self.folder / "nordlicht.taflor.zip"
        self.archive.write_bytes(archive_of(self.game))

    def run_import(self, *args):
        out = io.StringIO()
        call_command("game", "import", *args, stdout=out, stderr=io.StringIO())
        return out.getvalue()

    def test_import(self):
        from taflor_server.standalone.models import Membership

        said = self.run_import(str(self.archive), "--gm", "gm", "--key", "copy")
        self.assertIn("Imported nordlicht.taflor.zip as copy", said)
        game = Game.objects.get(key="copy")
        self.assertTrue(
            Membership.objects.filter(game=game, user=self.gm, role="gm").exists()
        )
        self.assertTrue(
            AuditEntry.objects.filter(action="game.import", game=game).exists()
        )

    def test_refusals(self):
        with self.assertRaisesMessage(CommandError, "no active account"):
            self.run_import(str(self.archive), "--gm", "nobody")
        with self.assertRaisesMessage(CommandError, "is no file"):
            self.run_import(str(self.folder / "missing.zip"), "--gm", "gm")
        bad = self.folder / "bad.zip"
        bad.write_bytes(b"no zip")
        with self.assertRaisesMessage(CommandError, "no zip archive"):
            self.run_import(str(bad), "--gm", "gm")
        with self.assertRaisesMessage(CommandError, "has the key nordlicht already"):
            self.run_import(str(self.archive), "--gm", "gm", "--key", "nordlicht")
        with no_transfer(), self.assertRaisesMessage(CommandError, "doesn't offer"):
            self.run_import(str(self.archive), "--gm", "gm")
        self.assertEqual(Game.objects.count(), 2)


class ImportLimitsTest(TestCase):
    def test_env_and_the_defaults(self):
        from taflor_server.standalone import operator
        from taflor_server.transfer.limits import import_limits

        with (
            mock.patch.dict("os.environ", {"TAFLOR_IMPORT_MAX_ENTRIES": "500"}),
            override_settings(
                TABLE_IMPORT="taflor_server.standalone.operator.import_limits"
            ),
        ):
            self.assertEqual(operator.import_limits(), {"max_entries": 500})
            self.assertEqual(
                import_limits(),
                {
                    "max_archive_mb": 2000,
                    "max_uncompressed_mb": 4000,
                    "max_entries": 500,
                },
            )
