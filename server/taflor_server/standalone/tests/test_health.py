"""The standalone instance's checks (``standalone.checks``), ``/healthz`` and the uploads it
serves itself (``standalone.media``) (M1-2). The entrypoint is in ``test_cli``."""

import os
import shutil
import tempfile
from collections import namedtuple
from pathlib import Path
from unittest import mock

from asgiref.sync import sync_to_async
from django.db import DatabaseError
from django.test import TestCase, override_settings

from taflor_server.responses import StreamingFileResponse
from taflor_server.standalone import checks, media
from taflor_server.tests.asgi import asgi_request

Usage = namedtuple("Usage", "total used free")


class TempDataDirMixin:
    def setUp(self):
        super().setUp()
        self.data = Path(tempfile.mkdtemp(prefix="taflor-checks-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        settings = override_settings(
            TABLE_DATA_DIR=self.data, MEDIA_ROOT=self.data / "media"
        )
        settings.enable()
        self.addCleanup(settings.disable)


class ChecksTests(TempDataDirMixin, TestCase):
    def test_database(self):
        result = checks.database()
        self.assertEqual(result.status, checks.OK)
        self.assertTrue(result.detail.startswith("PostgreSQL "))

    def test_database_down(self):
        with mock.patch.object(
            checks.connection, "cursor", side_effect=DatabaseError("refused")
        ):
            result = checks.database()
        self.assertEqual(result.status, checks.FAIL)
        self.assertIn("refused", result.detail)
        self.assertIn("DATABASE_HOST", result.hint)

    def test_migrations(self):
        self.assertEqual(checks.migrations().status, checks.OK)

    def test_migrations_missing(self):
        with mock.patch.object(
            checks.MigrationExecutor, "migration_plan", return_value=[object()] * 2
        ):
            result = checks.migrations()
        self.assertEqual(result.status, checks.FAIL)
        self.assertEqual(result.detail, "2 migrations are not applied")

    def test_data_dir(self):
        self.assertEqual(checks.data_dir().status, checks.OK)
        # Writing leaves nothing behind.
        self.assertEqual(list(self.data.iterdir()), [])

    def test_data_dir_missing(self):
        with override_settings(TABLE_DATA_DIR=self.data / "gone"):
            result = checks.data_dir()
            self.assertEqual(result.status, checks.FAIL)
            self.assertIn("is not a directory", result.detail)
            # A pip install's hint, and the image's.
            self.assertIn("sudo install -d", result.hint)
            self.assertIn("TABLE_DATA_DIR", result.hint)
            with mock.patch.dict("os.environ", {"TAFLOR_IMAGE": "1"}):
                self.assertIn("/data in the image", checks.data_dir().hint)

    def test_make_data_dir(self):
        target = self.data / "new" / "data"
        with override_settings(TABLE_DATA_DIR=target):
            checks.make_data_dir()
            self.assertTrue(target.is_dir())
            self.assertEqual(target.stat().st_mode & 0o777, 0o750)
            self.assertEqual(checks.data_dir().status, checks.OK)
        # One it can't create is left to the check, which names it.
        blocker = self.data / "file"
        blocker.write_text("")
        with override_settings(TABLE_DATA_DIR=blocker / "data"):
            checks.make_data_dir()
            self.assertEqual(checks.data_dir().status, checks.FAIL)

    def test_media_root_holds_the_data_dir(self):
        for media_root in (self.data, self.data.parent):
            with (
                self.subTest(media_root=media_root),
                override_settings(MEDIA_ROOT=media_root),
            ):
                self.assertTrue(checks.media_exposes_data())
                result = checks.data_dir()
                self.assertEqual(result.status, checks.FAIL)
                self.assertIn("setup token", result.detail)
                self.assertIn("MEDIA_ROOT", result.hint)
        # Beside the data directory is fine (a web server's folder, say).
        with override_settings(MEDIA_ROOT=self.data.parent / "elsewhere"):
            self.assertFalse(checks.media_exposes_data())

    @mock.patch(
        "tempfile.NamedTemporaryFile", side_effect=PermissionError(13, "denied")
    )
    def test_data_dir_read_only(self, _):
        result = checks.data_dir()
        self.assertEqual(result.status, checks.FAIL)
        self.assertIn("is not writable: denied", result.detail)

    def test_media_dir_read_only(self):
        (self.data / "media").mkdir()
        real = tempfile.NamedTemporaryFile

        def refuse_media(*args, dir, **kwargs):
            if Path(dir).name == "media":
                raise PermissionError(13, "denied")
            return real(*args, dir=dir, **kwargs)

        with mock.patch("tempfile.NamedTemporaryFile", side_effect=refuse_media):
            result = checks.data_dir()
        self.assertEqual(result.status, checks.FAIL)
        self.assertIn("media is not writable", result.detail)

    def test_disk(self):
        gb = 1024**3
        for free, status in (
            (10 * gb, checks.OK),
            (gb, checks.WARN),
            (100 * 1024**2, checks.FAIL),
        ):
            with (
                self.subTest(free=free),
                mock.patch("shutil.disk_usage", return_value=Usage(20 * gb, 0, free)),
            ):
                result = checks.disk()
                self.assertEqual(result.status, status)
                self.assertIn("GB free", result.detail)

    def test_disk_before_the_data_dir_exists(self):
        # The volume it will be on: no failure before the first start.
        with override_settings(TABLE_DATA_DIR=self.data / "not" / "yet"):
            result = checks.disk()
        self.assertNotEqual(result.status, checks.FAIL, result.detail)
        self.assertIn("GB free", result.detail)

    @override_settings(REDIS_URL="")
    def test_redis_unused(self):
        result = checks.redis()
        self.assertEqual(result.status, checks.OK)
        self.assertIn("not used", result.detail)

    @override_settings(REDIS_URL="redis://redis:6379/0")
    def test_redis(self):
        # The local cache stands in for Redis: what counts is that the round trip is checked.
        self.assertEqual(checks.redis().status, checks.OK)
        with mock.patch.object(checks.cache, "get", return_value=None):
            self.assertEqual(checks.redis().status, checks.FAIL)
        with mock.patch.object(
            checks.cache, "set", side_effect=ConnectionError("down")
        ):
            self.assertEqual(checks.redis().status, checks.FAIL)

    def test_run_and_healthy(self):
        def broken():
            raise RuntimeError("boom")

        results = checks.run((checks.data_dir, broken))
        self.assertEqual([r.name for r in results], ["data_dir", "broken"])
        self.assertEqual(results[1].status, checks.FAIL)
        self.assertFalse(checks.healthy(results))
        self.assertTrue(checks.healthy(checks.run()))
        self.assertTrue(checks.healthy([checks.Check("disk", checks.WARN, "")]))


class HealthzTests(TempDataDirMixin, TestCase):
    def test_healthy(self):
        response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "status": "ok",
                "checks": {
                    "database": "ok",
                    "data_dir": "ok",
                    "disk": "ok",
                    "redis": "ok",
                },
            },
        )
        self.assertIn("no-cache", response["Cache-Control"])

    def test_unhealthy_names_no_paths(self):
        with (
            override_settings(TABLE_DATA_DIR=self.data / "gone"),
            self.assertLogs("taflor_server.standalone.health", "WARNING") as logs,
        ):
            response = self.client.get("/healthz")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "fail")
        self.assertEqual(response.json()["checks"]["data_dir"], "fail")
        self.assertNotIn(str(self.data), response.content.decode())
        self.assertIn(str(self.data / "gone"), "\n".join(logs.output))

    def test_head_and_post(self):
        self.assertEqual(self.client.head("/healthz").status_code, 200)
        self.assertEqual(self.client.post("/healthz").status_code, 405)

    def test_anonymous_without_session(self):
        response = self.client.get("/healthz")
        self.assertNotIn("sessionid", response.cookies)


class MediaTests(TempDataDirMixin, TestCase):
    def test_serves_uploads_with_a_sandbox(self):
        (self.data / "media" / "maps").mkdir(parents=True)
        (self.data / "media" / "maps" / "a.png").write_bytes(b"\x89PNG")
        with override_settings(MEDIA_ROOT=self.data / "media"):
            response = self.client.get("/media/maps/a.png")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"".join(response.streaming_content), b"\x89PNG")
            self.assertEqual(response["Content-Security-Policy"], media.MEDIA_CSP)
            self.assertEqual(response["X-Content-Type-Options"], "nosniff")
            self.assertEqual(self.client.get("/media/maps/b.png").status_code, 404)
            # Django's serve refuses a path out of MEDIA_ROOT as suspicious.
            self.assertEqual(self.client.get("/media/../settings.py").status_code, 400)
            self.assertEqual(self.client.get("/media/maps/").status_code, 404)

    async def test_asgi_streams_uploads_without_the_sync_iterator_warning(self):
        content = os.urandom(3 * StreamingFileResponse.chunk_size + 5)
        (self.data / "media" / "maps").mkdir(parents=True)
        (self.data / "media" / "maps" / "big.webp").write_bytes(content)
        answer = await asgi_request("/media/maps/big.webp")
        self.assertEqual(answer.status, 200)
        self.assertEqual(answer.body, content)
        self.assertEqual(answer.iterator_warnings, [])
        # The same headers as through WSGI: type, length, Last-Modified and the sandbox.
        wsgi = await sync_to_async(self.client.get)("/media/maps/big.webp")
        self.assertEqual(b"".join(wsgi.streaming_content), content)
        wsgi.close()
        self.assertEqual(answer.headers, dict(wsgi.items()))
        self.assertEqual(answer.headers["Content-Security-Policy"], media.MEDIA_CSP)
        self.assertEqual(answer.headers["Content-Length"], str(len(content)))

    def test_nothing_served_while_media_root_holds_the_data_dir(self):
        with (
            override_settings(MEDIA_ROOT=self.data),
            self.assertLogs("taflor_server.standalone.media", "ERROR"),
        ):
            self.assertEqual(media.urlpatterns_for("/media/"), [])

    def test_urlpatterns_for(self):
        self.assertEqual(len(media.urlpatterns_for("/media/")), 1)
        self.assertEqual(len(media.urlpatterns_for("/uploads/files/")), 1)
        self.assertEqual(media.urlpatterns_for("https://cdn.example.org/media/"), [])
        self.assertEqual(media.urlpatterns_for("/"), [])
        pattern = media.urlpatterns_for("/uploads/files/")[0]
        self.assertIsNotNone(pattern.resolve("uploads/files/a/b.png"))
        self.assertIsNone(pattern.resolve("uploads/a.png"))


class FaviconTests(TestCase):
    def test_the_logo_answers_for_favicon_ico(self):
        # Before setup too: the setup wizard's pages ask for it as well.
        response = self.client.get("/favicon.ico")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/svg+xml")
        self.assertIn(b"<svg", response.content)
        self.assertIn("max-age=86400", response["Cache-Control"])
        self.assertEqual(self.client.post("/favicon.ico").status_code, 405)
