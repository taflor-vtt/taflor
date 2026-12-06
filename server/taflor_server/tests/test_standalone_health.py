"""The standalone instance's checks (``standalone.checks``), ``/healthz``, the uploads it serves
itself (``standalone.media``) and the image entrypoint's worker guard (M1-2)."""

import os
import shutil
import subprocess
import tempfile
from collections import namedtuple
from pathlib import Path
from unittest import mock

from django.db import DatabaseError
from django.test import SimpleTestCase, TestCase, override_settings

from taflor_server.standalone import checks, media

Usage = namedtuple("Usage", "total used free")
SERVER = Path(__file__).resolve().parents[2]
ENTRYPOINT = SERVER / "docker" / "entrypoint.sh"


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
        self.assertIn("/data", result.hint)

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


@mock.patch.dict(os.environ, {"REDIS_URL": "", "TAFLOR_WORKERS": ""})
class EntrypointTests(SimpleTestCase):
    """The worker guard, with ``django-admin`` and ``hypercorn`` replaced by stubs that print
    their arguments."""

    def run_entrypoint(self, *args, **env):
        bin_dir = Path(tempfile.mkdtemp(prefix="taflor-entry-"))
        self.addCleanup(shutil.rmtree, bin_dir, ignore_errors=True)
        for name in ("django-admin", "hypercorn"):
            stub = bin_dir / name
            stub.write_text(f'#!/bin/sh\necho "{name} $*"\n')
            stub.chmod(0o755)
        environ = {**os.environ, **env, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
        return subprocess.run(
            ["sh", str(ENTRYPOINT), *args],
            env=environ,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_serve_migrates_then_serves_one_worker(self):
        done = self.run_entrypoint()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            done.stdout.splitlines(),
            [
                "django-admin migrate --noinput",
                "hypercorn --bind 0.0.0.0:8000 --workers 1 "
                "taflor_server.standalone.asgi:application",
            ],
        )

    def test_second_worker_needs_redis(self):
        done = self.run_entrypoint("serve", TAFLOR_WORKERS="2")
        self.assertEqual(done.returncode, 64)
        self.assertIn("TAFLOR_WORKERS=2 needs REDIS_URL", done.stderr)
        self.assertEqual(done.stdout, "")

    def test_workers_with_redis(self):
        done = self.run_entrypoint(
            "serve", TAFLOR_WORKERS="3", REDIS_URL="redis://redis:6379/0"
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--workers 3", done.stdout)

    def test_bad_worker_counts(self):
        for value in ("two", "0", "-1"):
            with self.subTest(value=value):
                done = self.run_entrypoint("serve", TAFLOR_WORKERS=value)
                self.assertEqual(done.returncode, 64)
                self.assertIn("TAFLOR_WORKERS must be", done.stderr)

    def test_other_commands(self):
        self.assertEqual(
            self.run_entrypoint("migrate").stdout, "django-admin migrate --noinput\n"
        )
        done = self.run_entrypoint("django-admin", "createsuperuser")
        self.assertEqual(done.stdout, "django-admin createsuperuser\n")
