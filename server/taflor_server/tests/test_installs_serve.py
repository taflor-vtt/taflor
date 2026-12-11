"""Serving installed plugins and their frame pages (``installs.serve``, SPEC §10.8)."""

import asyncio
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import warnings
from pathlib import Path
from unittest import skipUnless

from asgiref.sync import sync_to_async
from django.core.handlers.asgi import ASGIHandler
from django.core.signals import request_finished, request_started
from django.db import close_old_connections
from django.http import HttpResponse
from django.test import LiveServerTestCase, TestCase, override_settings
from django.urls import include, reverse
from django.urls import path as route
from django.utils.http import http_date

from taflor_server.installs.policy import TIER_CONTENT, TIER_IFRAME, TIER_MODULE
from taflor_server.installs.serve import (
    DOCUMENT_CSP,
    FRAME_SANDBOX,
    PluginFileResponse,
)
from taflor_server.installs.staging import target_of
from taflor_server.models import PluginRecord
from taflor_server.tests.utils import create_table_world

HASH = "a" * 64
FILES = {
    "table-plugin.json": "{}",
    "main.js": "export default {};",
    "main.js.map": "{}",
    "skin.css": "body{}",
    "data/moves.json": "[]",
    "art/lamp.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>",
    "art/lamp.png": "png",
    "models/lamp.glb": "glb",
    "README.md": "# Lantern",
    ".install.json": '{"installed_by": 1}',
    "frames/sheet.html": "<!doctype html><script type=module src=sheet.js></script>",
    "frames/sheet.js": "parent.postMessage(self.origin, '*');",
    "frames/icon.svg": "<svg xmlns='http://www.w3.org/2000/svg'/>",
}


def write(folder, files=FILES):
    for name, content in files.items():
        path = Path(folder) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


class ServeTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(override_settings(TABLE_DATA_DIR=self.data))
        self.root = self.data / "plugins"
        write(target_of(self.root, "lantern", "1.2.0"))
        self.record = PluginRecord.objects.create(
            sha256=HASH,
            plugin_id="lantern",
            version="1.2.0",
            kind="client",
            tier=TIER_MODULE,
            manifest={"id": "lantern", "frames": "frames/"},
            source={"type": "zip"},
        )

    def url(self, path, version="1.2.0", plugin_id="lantern", name="plugin_file", **kw):
        return reverse(
            f"table:{name}",
            kwargs={"plugin_id": plugin_id, "version": version, "path": path, **kw},
        )

    def test_the_routes(self):
        self.assertEqual(self.url(""), "/plugins/lantern/1.2.0/")
        self.assertEqual(
            self.url("a.png", game="ruins", name="plugin_game_file"),
            "/plugins/g/ruins/lantern/1.2.0/a.png",
        )
        self.assertEqual(
            self.url("frames/sheet.html", name="plugin_frame"),
            "/plugin-frames/lantern/1.2.0/frames/sheet.html",
        )
        self.assertEqual(
            self.url("", version="2.0.0-rc.1+b7"), "/plugins/lantern/2.0.0-rc.1+b7/"
        )

    def test_types_and_immutable_caching(self):
        for path, content_type in (
            ("main.js", "text/javascript; charset=utf-8"),
            ("main.js.map", "application/json; charset=utf-8"),
            ("skin.css", "text/css; charset=utf-8"),
            ("data/moves.json", "application/json; charset=utf-8"),
            ("art/lamp.png", "image/png"),
            ("models/lamp.glb", "model/gltf-binary"),
            ("README.md", "text/markdown; charset=utf-8"),
            ("table-plugin.json", "application/json; charset=utf-8"),
        ):
            with self.subTest(path=path):
                response = self.client.get(self.url(path))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], content_type)
                self.assertEqual(
                    response["Cache-Control"], "public, max-age=31536000, immutable"
                )
                self.assertEqual(response["X-Content-Type-Options"], "nosniff")
                self.assertEqual(response["Access-Control-Allow-Origin"], "*")
                self.assertNotIn("Content-Security-Policy", response)
        body = b"".join(self.client.get(self.url("main.js")).streaming_content)
        self.assertEqual(body, b"export default {};")

    def test_svg_gets_the_sandbox(self):
        response = self.client.get(self.url("art/lamp.svg"))
        self.assertEqual(response["Content-Type"], "image/svg+xml")
        self.assertEqual(response["Content-Security-Policy"], DOCUMENT_CSP)
        self.assertIn("sandbox", DOCUMENT_CSP)
        self.assertIn("default-src 'none'", DOCUMENT_CSP)

    def test_head_and_no_other_methods(self):
        self.assertEqual(self.client.head(self.url("main.js")).status_code, 200)
        self.assertEqual(self.client.post(self.url("main.js")).status_code, 405)

    def test_what_answers_404(self):
        outside = self.data / "secret.txt"
        outside.write_text("secret")
        folder = target_of(self.root, "lantern", "1.2.0")
        (folder / "escape.txt").symlink_to(outside)
        (folder / "notes.py").write_text("x = 1")
        for path in (
            "",
            "data/",
            "data",
            ".install.json",
            "art/.hidden.png",
            "../../secret.txt",
            "art/../../../secret.txt",
            "art//lamp.png",
            "escape.txt",
            "notes.py",
            "missing.js",
            "art\\lamp.png",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(self.url(path)).status_code, 404)
        # Encoded traversal arrives decoded, and is refused the same way.
        response = self.client.get("/plugins/lantern/1.2.0/..%2F..%2Fsecret.txt")
        self.assertEqual(response.status_code, 404)

    def test_no_record_or_no_folder_is_404(self):
        self.assertEqual(self.client.get(self.url("main.js", "9.9.9")).status_code, 404)
        self.assertEqual(
            self.client.get(self.url("main.js", plugin_id="torch")).status_code, 404
        )
        # A version folder without its record (an uninstall that left files).
        write(target_of(self.root, "lantern", "1.1.0"))
        self.assertEqual(self.client.get(self.url("main.js", "1.1.0")).status_code, 404)
        # A record whose folder is gone.
        PluginRecord.objects.create(
            sha256=HASH,
            plugin_id="lantern",
            version="1.3.0",
            kind="client",
            tier=TIER_MODULE,
        )
        self.assertEqual(self.client.get(self.url("main.js", "1.3.0")).status_code, 404)
        # A bundled record is served as a static file, never here.
        self.record.bundled = True
        self.record.save()
        self.assertEqual(self.client.get(self.url("main.js")).status_code, 404)

    def test_frame_files_only_on_the_frames_route(self):
        for path in ("frames/sheet.html", "frames/sheet.js", "frames/icon.svg"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(self.url(path)).status_code, 404)
        for path in ("main.js", "art/lamp.svg"):
            with self.subTest(path=path):
                response = self.client.get(self.url(path, name="plugin_frame"))
                self.assertEqual(response.status_code, 404)

    @override_settings(
        CSRF_TRUSTED_ORIGINS=["https://table.example", "bad; script-src *"]
    )
    def test_frame_pages_carry_the_sandbox(self):
        for path, content_type in (
            ("frames/sheet.html", "text/html; charset=utf-8"),
            ("frames/sheet.js", "text/javascript; charset=utf-8"),
            ("frames/icon.svg", "image/svg+xml"),
        ):
            with self.subTest(path=path):
                response = self.client.get(self.url(path, name="plugin_frame"))
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response["Content-Type"], content_type)
                self.assertEqual(
                    response["Content-Security-Policy"],
                    f"{FRAME_SANDBOX}; frame-ancestors 'self' https://table.example",
                )
                self.assertEqual(
                    FRAME_SANDBOX, "sandbox allow-scripts allow-forms allow-popups"
                )
                self.assertNotIn("X-Frame-Options", response)
                self.assertEqual(response["Access-Control-Allow-Origin"], "*")
                self.assertIn("immutable", response["Cache-Control"])

    def test_frames_spelled_differently_is_the_same_directory(self):
        """Serving reads ``frames`` as validation does (``frames_prefix``)."""
        for value in ("frames/./", "./frames/.", "frames"):
            self.record.manifest = {"id": "lantern", "frames": value}
            self.record.save()
            with self.subTest(value=value):
                for path in ("frames/sheet.js", "frames/sheet.html"):
                    self.assertEqual(self.client.get(self.url(path)).status_code, 404)
                    response = self.client.get(self.url(path, name="plugin_frame"))
                    self.assertEqual(response.status_code, 200)
                self.assertEqual(self.client.get(self.url("main.js")).status_code, 200)

    def test_frames_that_name_no_directory_serve_nothing(self):
        for value in ("frames ", "../frames", "."):
            self.record.manifest = {"id": "lantern", "frames": value}
            self.record.save()
            with self.subTest(value=value):
                for path in ("frames/sheet.js", "main.js"):
                    self.assertEqual(self.client.get(self.url(path)).status_code, 404)
                    response = self.client.get(self.url(path, name="plugin_frame"))
                    self.assertEqual(response.status_code, 404)

    def test_a_plugin_without_frames_has_no_frame_pages(self):
        self.record.manifest = {"id": "lantern"}
        self.record.save()
        response = self.client.get(self.url("frames/sheet.html", name="plugin_frame"))
        self.assertEqual(response.status_code, 404)
        # Without a frames directory, nothing there is special on /plugins/. The tiers
        # never let html in there (§10.2), and the svg still gets the sandbox.
        response = self.client.get(self.url("frames/icon.svg"))
        self.assertEqual(response["Content-Security-Policy"], DOCUMENT_CSP)

    async def asgi_get(self, path):
        """GET ``path`` through Django's ASGI handler as hypercorn calls it: the status, the
        headers, the body and the warnings raised meanwhile."""
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [(b"host", b"testserver")],
            "client": ("127.0.0.1", 40000),
            "server": ("testserver", 80),
        }
        requested, sent = False, []

        async def receive():
            nonlocal requested
            if not requested:
                requested = True
                return {"type": "http.request", "body": b"", "more_body": False}
            await asyncio.Event().wait()  # the client never disconnects

        async def send(message):
            sent.append(message)

        # As the test client does: the handler's signals would close the test's connection.
        request_started.disconnect(close_old_connections)
        request_finished.disconnect(close_old_connections)
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                await ASGIHandler()(scope, receive, send)
        finally:
            request_started.connect(close_old_connections)
            request_finished.connect(close_old_connections)
        start = sent[0]
        headers = {name.decode(): value.decode() for name, value in start["headers"]}
        body = b"".join(m.get("body", b"") for m in sent[1:])
        # Only Django's warnings about the response's iterator: loading the middleware warns
        # about other things, such as whitenoise about a checkout without static files.
        streaming = [str(w.message) for w in caught if "iterator" in str(w.message)]
        return start["status"], headers, body, streaming

    async def test_asgi_streams_the_file_without_the_sync_iterator_warning(self):
        # Larger than a chunk, so it streams in several reads.
        content = os.urandom(3 * PluginFileResponse.chunk_size + 123)
        folder = target_of(self.root, "lantern", "1.2.0")
        (folder / "models" / "big.glb").write_bytes(content)
        for path, expected in (
            ("models/big.glb", content),
            ("main.js", b"export default {};"),
            ("art/lamp.svg", FILES["art/lamp.svg"].encode()),
        ):
            with self.subTest(path=path):
                status, headers, body, caught = await self.asgi_get(self.url(path))
                self.assertEqual(status, 200)
                self.assertEqual(body, expected)
                self.assertEqual(caught, [])
                # The same headers as through WSGI's FileResponse.
                wsgi = await sync_to_async(self.client.get)(self.url(path))
                self.assertEqual(b"".join(wsgi.streaming_content), expected)
                wsgi.close()
                for name in (
                    "Content-Type",
                    "Content-Length",
                    "Cache-Control",
                    "X-Content-Type-Options",
                    "Access-Control-Allow-Origin",
                    "Content-Security-Policy",
                ):
                    self.assertEqual(headers.get(name), wsgi.headers.get(name), name)
                self.assertEqual(headers["Content-Length"], str(len(expected)))

    async def test_replaced_content_streams_as_django_streams_it(self):
        # A middleware such as GZipMiddleware replaces the content: no file to read then.
        folder = target_of(self.root, "lantern", "1.2.0")
        # The file is closed here: response.close() would send request_finished, which closes
        # the test's database connection.
        with (folder / "main.js").open("rb") as file:
            response = PluginFileResponse(file)
            response.streaming_content = (
                part.upper() for part in response.streaming_content
            )
            self.assertIsNone(response.file_to_stream)
            with warnings.catch_warnings():
                # Django warns about the sync generator here, as it does for any.
                warnings.simplefilter("ignore")
                body = b"".join([part async for part in response])
        self.assertEqual(body, b"EXPORT DEFAULT {};")


class GameScopedTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(override_settings(TABLE_DATA_DIR=self.data))
        write(
            target_of(self.data / "plugins", "maps", "1.0.0", self.game.key),
            {"art/map.webp": "webp", "art/map.svg": "<svg/>"},
        )
        PluginRecord.objects.create(
            sha256=HASH,
            plugin_id="maps",
            version="1.0.0",
            kind="content",
            tier=TIER_CONTENT,
            game=self.game,
        )
        self.path = reverse(
            "table:plugin_game_file",
            kwargs={
                "game": self.game.key,
                "plugin_id": "maps",
                "version": "1.0.0",
                "path": "art/map.webp",
            },
        )

    def test_members_only_and_cached_privately(self):
        self.client.force_login(self.player)
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/webp")
        self.assertEqual(
            response["Cache-Control"], "private, max-age=31536000, immutable"
        )
        self.assertNotIn("Access-Control-Allow-Origin", response)
        self.assertEqual(
            self.client.get(self.path.replace("map.webp", "map.svg"))[
                "Content-Security-Policy"
            ],
            DOCUMENT_CSP,
        )
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(self.path).status_code, 404)

    def test_the_instance_admin_sees_them_without_a_table(self):
        self.table.delete()
        self.client.force_login(self.player)
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.stranger.is_superuser = True
        self.stranger.save()
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(self.path).status_code, 200)

    def test_a_public_game_serves_its_viewers(self):
        self.game.public_view = True
        self.game.save()
        self.assertEqual(self.client.get(self.path).status_code, 200)

    def test_namespaces_dont_mix(self):
        self.client.force_login(self.player)
        instance = reverse(
            "table:plugin_file",
            kwargs={"plugin_id": "maps", "version": "1.0.0", "path": "art/map.webp"},
        )
        self.assertEqual(self.client.get(instance).status_code, 404)
        other = self.path.replace(f"/g/{self.game.key}/", "/g/elsewhere/")
        self.assertEqual(self.client.get(other).status_code, 404)


class DevLinkTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "lantern"
        write(self.folder, {"table-plugin.json": "{}", "main.js": "1"})
        then = time.time() - 3600
        os.utime(self.folder / "main.js", (then, then))
        self.mtime = int(then)
        PluginRecord.objects.create(
            sha256=HASH,
            plugin_id="lantern",
            version=f"0.0.0-dev+{self.mtime}",
            kind="client",
            tier=TIER_IFRAME,
            source={"type": "folder", "path": str(self.folder), "dev": True},
        )
        self.path = f"/plugins/lantern/0.0.0-dev+{self.mtime}/main.js"

    def test_debug_only(self):
        self.assertEqual(self.client.get(self.path).status_code, 404)

    @override_settings(DEBUG=True)
    def test_served_from_the_folder_with_no_cache(self):
        response = self.client.get(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "no-cache")
        self.assertEqual(response["Last-Modified"], http_date(self.mtime))
        again = self.client.get(
            self.path, headers={"If-Modified-Since": http_date(self.mtime)}
        )
        self.assertEqual(again.status_code, 304)
        (self.folder / "main.js").write_text("2")
        changed = self.client.get(
            self.path, headers={"If-Modified-Since": http_date(self.mtime)}
        )
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(b"".join(changed.streaming_content), b"2")
        outside = self.folder.parent / "outside.js"
        outside.write_text("secret")
        response = self.client.get(self.path.replace("main.js", "../outside.js"))
        self.assertEqual(response.status_code, 404)


# -- a real browser: the frame runs, in an opaque origin ---------------------

CHROMIUM = shutil.which("chromium") or shutil.which("chromium-browser")

FRAME_FILES = {
    "frames/sheet.html": (
        "<!doctype html><title>sheet</title><script type=module src=sheet.js></script>"
    ),
    "frames/sheet.js": """
let cookie, storage;
try { cookie = document.cookie; } catch (error) { cookie = "blocked: " + error.name; }
try { storage = localStorage.length; } catch (error) { storage = "blocked: " + error.name; }
parent.postMessage({ origin: self.origin, cookie, storage }, "*");
""",
}

PARENT = """<!doctype html><title>table</title>
<script>document.cookie = "sessionid=secret; path=/";</script>
<pre id="out">waiting</pre>
<iframe src="/plugin-frames/lantern/1.2.0/frames/sheet.html"></iframe>
<script>
addEventListener("message", (event) => {
  document.getElementById("out").textContent =
    JSON.stringify({ from: event.origin, ...event.data });
});
</script>"""


def parent_page(request):
    return HttpResponse(PARENT)


urlpatterns = [
    route("parent/", parent_page),
    route("", include("taflor_server.urls")),
]


@skipUnless(CHROMIUM, "needs a headless Chromium")
@override_settings(ROOT_URLCONF=__name__)
class FrameInBrowserTests(LiveServerTestCase):
    """The table page frames a plugin's page from ``/plugin-frames/``, without
    a sandbox attribute of its own: the header's sandbox alone gives the
    frame an opaque origin, and its module script still runs."""

    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(override_settings(TABLE_DATA_DIR=self.data))
        write(target_of(self.data / "plugins", "lantern", "1.2.0"), FRAME_FILES)
        PluginRecord.objects.create(
            sha256=HASH,
            plugin_id="lantern",
            version="1.2.0",
            kind="client",
            tier=TIER_IFRAME,
            manifest={"id": "lantern", "frames": "frames/"},
        )

    def test_the_frame_runs_without_the_tables_origin(self):
        profile = Path(self.enterContext(tempfile.TemporaryDirectory()))
        # Chromium refuses to start as root with its sandbox on, as in a CI container
        # (Playwright's launch turns it off the same way for the browser smoke).
        as_root = ["--no-sandbox"] if os.geteuid() == 0 else []
        result = subprocess.run(
            [
                CHROMIUM,
                "--headless=new",
                "--no-first-run",
                "--disable-gpu",
                *as_root,
                f"--user-data-dir={profile / 'profile'}",
                "--virtual-time-budget=5000",
                "--dump-dom",
                f"{self.live_server_url}/parent/",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            env={"PATH": os.environ.get("PATH", ""), "HOME": str(profile)},
            check=False,
        )
        match = re.search(r'<pre id="out">(.*?)</pre>', result.stdout, re.S)
        self.assertIsNotNone(match, result.stderr[-2000:])
        report = json.loads(html.unescape(match[1]))
        self.assertEqual(report["origin"], "null")
        self.assertEqual(report["from"], "null")
        self.assertEqual(report["cookie"], "blocked: SecurityError")
        self.assertEqual(report["storage"], "blocked: SecurityError")
