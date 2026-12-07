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
from taflor_server.models import AuditEntry
from taflor_server.standalone.host import StandaloneHost
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld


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
        self.enterContext(override_settings(MEDIA_ROOT=media))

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
