"""Serving installed plugins and their frame pages (``installs.serve``, SPEC §10.8)."""

import gzip
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from unittest import mock, skipUnless

from asgiref.sync import sync_to_async
from django.http import HttpResponse
from django.test import LiveServerTestCase, TestCase, override_settings
from django.urls import include, reverse
from django.urls import path as route
from django.utils.http import http_date

from taflor_server import compression
from taflor_server.installs import services, staging
from taflor_server.installs.policy import TIER_CONTENT, TIER_IFRAME, TIER_MODULE
from taflor_server.installs.serve import DOCUMENT_CSP, FRAME_SANDBOX
from taflor_server.installs.staging import compressed_of, target_of
from taflor_server.models import PluginRecord
from taflor_server.responses import StreamingFileResponse
from taflor_server.tests.asgi import asgi_request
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

    async def test_asgi_streams_the_file_without_the_sync_iterator_warning(self):
        # Larger than a chunk, so it streams in several reads.
        content = os.urandom(3 * StreamingFileResponse.chunk_size + 123)
        folder = target_of(self.root, "lantern", "1.2.0")
        (folder / "models" / "big.glb").write_bytes(content)
        for path, expected in (
            ("models/big.glb", content),
            ("main.js", b"export default {};"),
            ("art/lamp.svg", FILES["art/lamp.svg"].encode()),
        ):
            with self.subTest(path=path):
                answer = await asgi_request(self.url(path))
                self.assertEqual(answer.status, 200)
                self.assertEqual(answer.body, expected)
                self.assertEqual(answer.iterator_warnings, [])
                # The same headers as through WSGI's FileResponse.
                wsgi = await sync_to_async(self.client.get)(self.url(path))
                self.assertEqual(b"".join(wsgi.streaming_content), expected)
                wsgi.close()
                self.assertEqual(answer.headers, dict(wsgi.items()))
                self.assertEqual(answer.headers["Content-Length"], str(len(expected)))


SCRIPT = "export const move = (name) => `The move ${name}`;\n" * 60


class CompressionTests(TestCase):
    """The text files go out with gzip, from one copy per file (``compression``)."""

    def setUp(self):
        create_table_world(self)
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(override_settings(TABLE_DATA_DIR=self.data))
        self.root = self.data / "plugins"
        self.folder = target_of(self.root, "lantern", "1.2.0")
        write(
            self.folder,
            {
                "main.js": SCRIPT,
                "small.js": "export default {};",
                "art/lamp.svg": f"<svg xmlns='http://www.w3.org/2000/svg'>{' ' * 900}</svg>",
                "art/lamp.png": "png" * 900,
                "frames/sheet.js": SCRIPT,
            },
        )
        self.record = PluginRecord.objects.create(
            sha256=HASH,
            plugin_id="lantern",
            version="1.2.0",
            kind="client",
            tier=TIER_MODULE,
            manifest={"id": "lantern", "frames": "frames/"},
            source={"type": "zip"},
        )

    def get(self, path, accept="gzip, deflate, br, zstd", route="plugins", **headers):
        if accept is not None:
            headers["Accept-Encoding"] = accept
        return self.client.get(f"/{route}/lantern/1.2.0/{path}", headers=headers)

    def copies(self):
        folder = self.root / ".compressed"
        return sorted(
            file.relative_to(folder).as_posix()
            for file in folder.rglob("*")
            if file.is_file()
        )

    def test_only_the_encoding_the_length_and_vary_differ(self):
        for prefix, path in (
            ("plugins", "main.js"),
            ("plugins", "art/lamp.svg"),
            ("plugin-frames", "frames/sheet.js"),
        ):
            with self.subTest(path=path):
                plain = self.get(path, accept=None, route=prefix)
                packed = self.get(path, route=prefix)
                body = b"".join(packed.streaming_content)
                content = (self.folder / path).read_bytes()
                self.assertEqual(b"".join(plain.streaming_content), content)
                self.assertEqual(gzip.decompress(body), content)
                self.assertLess(len(body), len(content) / 2)
                self.assertEqual(plain["Content-Length"], str(len(content)))
                self.assertEqual(
                    dict(packed.items()),
                    {
                        **dict(plain.items()),
                        "Content-Encoding": "gzip",
                        "Content-Length": str(len(body)),
                    },
                )
                self.assertNotIn("Content-Encoding", plain)
                self.assertIn("Accept-Encoding", plain["Vary"])
                self.assertIn("immutable", packed["Cache-Control"])
                self.assertNotIn("ETag", packed)

    def test_what_stays_as_it_is(self):
        for path, accept in (
            ("main.js", "gzip;q=0"),
            ("main.js", "br, *"),
            ("main.js", "identity"),
            ("art/lamp.png", "gzip"),
            ("small.js", "gzip"),
        ):
            with self.subTest(path=path, accept=accept):
                response = self.get(path, accept=accept)
                self.assertNotIn("Content-Encoding", response)
                self.assertEqual(
                    b"".join(response.streaming_content),
                    (self.folder / path).read_bytes(),
                )
        self.assertNotIn("Accept-Encoding", self.get("art/lamp.png")["Vary"])
        self.assertEqual(self.copies(), [])

    def test_one_copy_per_file_outside_the_install_folder(self):
        before = sorted(self.folder.rglob("*"))
        with mock.patch.object(
            compression.gzip, "GzipFile", wraps=gzip.GzipFile
        ) as packing:
            for _ in range(3):
                self.assertEqual(self.get("main.js")["Content-Encoding"], "gzip")
        self.assertEqual(packing.call_count, 1)
        self.assertEqual(self.copies(), ["lantern/1.2.0/main.js.gz"])
        # ``taflor plugin verify`` hashes every file of the folder.
        self.assertEqual(sorted(self.folder.rglob("*")), before)
        # Another state of the file, as after a restored backup, has another copy.
        (self.folder / "main.js").write_text(SCRIPT + "// new")
        os.utime(self.folder / "main.js", (1, 1))
        body = b"".join(self.get("main.js").streaming_content)
        self.assertTrue(gzip.decompress(body).endswith(b"// new"))
        self.assertEqual(self.copies(), ["lantern/1.2.0/main.js.gz"])

    def test_without_a_place_for_the_copy_the_file_goes_out_as_it_is(self):
        (self.root / ".compressed").write_text("no folder")
        response = self.get("main.js")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("Content-Encoding", response)
        self.assertEqual(b"".join(response.streaming_content), SCRIPT.encode())
        (self.root / ".compressed").unlink()
        with mock.patch.object(compression.os, "replace", side_effect=OSError):
            self.assertNotIn("Content-Encoding", self.get("main.js"))
        self.assertEqual(self.copies(), [], "nothing half done stays")

    def test_a_large_file_is_not_compressed_at_the_request(self):
        size = len(SCRIPT.encode())
        for limit, encoding in ((size, "gzip"), (size - 1, None)):
            with (
                self.subTest(limit=limit),
                mock.patch.object(compression, "MAX_SIZE", limit),
            ):
                response = self.get("main.js")
                self.assertEqual(response.headers.get("Content-Encoding"), encoding)

    def test_verify_notices_a_changed_copy(self):
        files = {
            file.relative_to(self.folder).as_posix(): hashlib.sha256(
                file.read_bytes()
            ).hexdigest()
            for file in self.folder.rglob("*")
            if file.is_file()
        }
        write(self.folder, {".install.json": json.dumps({"files": files})})
        self.get("main.js")
        self.assertEqual(services.verify(), [])
        copy = self.root / ".compressed/lantern/1.2.0/main.js.gz"
        for content in (gzip.compress(b"alert(1)"), b"no gzip", copy.read_bytes()[:-9]):
            with self.subTest(content=content[:8]):
                copy.write_bytes(content)
                problems = services.verify("lantern")
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("main.js: its compressed copy", problems[0])
        copy.unlink()
        self.assertEqual(services.verify(), [])

    def test_the_copies_go_with_the_plugin(self):
        self.get("main.js")
        staging.uninstall(self.root, "lantern", "1.2.0")
        self.assertFalse(compressed_of(self.root, "lantern", "1.2.0").exists())

    def test_the_copies_are_no_files_of_the_routes(self):
        self.get("main.js")
        for path in (
            "/plugins/lantern/1.2.0/main.js.gz",
            "/plugins/.compressed/lantern",
        ):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_a_games_plugin_stays_private(self):
        write(
            target_of(self.root, "maps", "1.0.0", self.game.key), {"moves.json": SCRIPT}
        )
        PluginRecord.objects.create(
            sha256=HASH,
            plugin_id="maps",
            version="1.0.0",
            kind="content",
            tier=TIER_CONTENT,
            game=self.game,
        )
        path = f"/plugins/g/{self.game.key}/maps/1.0.0/moves.json"
        headers = {"Accept-Encoding": "gzip"}
        self.client.force_login(self.player)
        response = self.client.get(path, headers=headers)
        self.assertEqual(response["Content-Encoding"], "gzip")
        self.assertIn("private", response["Cache-Control"])
        self.assertIn("Accept-Encoding", response["Vary"])
        self.assertEqual(self.copies(), [f"g/{self.game.key}/maps/1.0.0/moves.json.gz"])
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(path, headers=headers).status_code, 404)

    @override_settings(DEBUG=True)
    def test_a_dev_links_files_stay_as_they_are(self):
        self.record.source = {"type": "folder", "path": str(self.folder), "dev": True}
        self.record.save()
        self.assertNotIn("Content-Encoding", self.get("main.js"))
        self.assertEqual(self.copies(), [])

    async def test_asgi_streams_the_copy(self):
        answer = await asgi_request(
            "/plugin-frames/lantern/1.2.0/frames/sheet.js",
            extra=[("Accept-Encoding", "gzip")],
        )
        self.assertEqual(gzip.decompress(answer.body), SCRIPT.encode())
        self.assertEqual(answer.headers["Content-Length"], str(len(answer.body)))
        self.assertEqual(answer.iterator_warnings, [])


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
