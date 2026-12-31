"""The uploads the standalone instance serves itself (``standalone.media``)."""

import os

from asgiref.sync import sync_to_async
from django.test import TestCase, override_settings
from django.utils.http import http_date

from taflor_server.responses import StreamingFileResponse
from taflor_server.standalone import media
from taflor_server.standalone.tests.test_health import TempDataDirMixin
from taflor_server.tests.asgi import asgi_request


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


class RangeTests(TempDataDirMixin, TestCase):
    URL = "/media/maps/big.webp"

    def setUp(self):
        super().setUp()
        self.content = os.urandom(3 * StreamingFileResponse.chunk_size + 5)
        self.size = len(self.content)
        self.path = self.data / "media" / "maps" / "big.webp"
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(self.content)
        self.whole = self.get()

    def get(self, method="get", **headers):
        """The answer with its ``body``; every answer has the sandbox headers."""
        headers = {name.replace("_", "-"): value for name, value in headers.items()}
        response = getattr(self.client, method)(self.URL, headers=headers)
        response.body = response.getvalue()
        response.close()
        self.assertEqual(response["Content-Security-Policy"], media.MEDIA_CSP)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Accept-Ranges"], "bytes")
        self.assertIn("ETag", response)
        self.assertIn("Last-Modified", response)
        return response

    def assertPart(self, response, start, end):
        """``response`` has the bytes from ``start`` up to and without ``end``."""
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.body, self.content[start:end])
        self.assertEqual(response["Content-Length"], str(end - start))
        self.assertEqual(
            response["Content-Range"], f"bytes {start}-{end - 1}/{self.size}"
        )
        self.assertEqual(response["Content-Type"], "image/webp")

    def assertWhole(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.body, self.content)
        self.assertEqual(response["Content-Length"], str(self.size))
        self.assertNotIn("Content-Range", response)

    def test_a_single_range(self):
        size = self.size
        self.assertPart(self.get(Range="bytes=0-0"), 0, 1)
        self.assertPart(self.get(Range="bytes=100-150000"), 100, 150001)
        self.assertPart(self.get(Range="bytes=1000-"), 1000, size)
        self.assertPart(self.get(Range="bytes=-7"), size - 7, size)
        self.assertPart(self.get(Range=f"bytes=5-{size * 2}"), 5, size)

    def test_no_range_or_one_that_is_not_taken(self):
        self.assertWhole(self.whole)
        for header in ("bytes=0-1,5-6", "bytes=9-1", "nonsense"):
            with self.subTest(header):
                self.assertWhole(self.get(Range=header))

    def test_a_range_past_the_end(self):
        response = self.get(Range=f"bytes={self.size}-")
        self.assertEqual((response.status_code, response.body), (416, b""))
        self.assertEqual(response["Content-Range"], f"bytes */{self.size}")

    def test_if_range(self):
        etag, modified = self.whole["ETag"], self.whole["Last-Modified"]
        for value in (etag, modified):
            with self.subTest(value):
                self.assertPart(self.get(Range="bytes=1-4", If_Range=value), 1, 5)
        stamp = int(self.path.stat().st_mtime)
        for value in ('"other"', f"W/{etag}", http_date(stamp - 9), "nonsense"):
            with self.subTest(value):
                self.assertWhole(self.get(Range="bytes=1-4", If_Range=value))
        # Another state of the file, so the part the browser has is worth nothing.
        self.content = self.content[::-1]
        self.path.write_bytes(self.content)
        os.utime(self.path, (stamp + 60, stamp + 60))
        for value in (etag, modified):
            with self.subTest("changed", value=value):
                self.assertWhole(self.get(Range="bytes=1-4", If_Range=value))

    def test_an_unchanged_file_is_not_sent_again(self):
        etag, modified = self.whole["ETag"], self.whole["Last-Modified"]
        for headers in (
            {"If_None_Match": etag},
            {"If_Modified_Since": modified},
            {"If_None_Match": etag, "Range": "bytes=1-4"},
        ):
            with self.subTest(headers):
                response = self.get(**headers)
                self.assertEqual((response.status_code, response.body), (304, b""))
        # The ETag counts before the date.
        self.assertWhole(self.get(If_None_Match='"other"', If_Modified_Since=modified))

    def test_head(self):
        for headers in ({}, {"Range": "bytes=1-4"}):
            with self.subTest(headers):
                head = self.get("head", **headers)
                self.assertEqual((head.status_code, head.body), (200, b""))
                self.assertEqual(dict(head.items()), dict(self.whole.items()))

    async def test_asgi_streams_a_range(self):
        for start, end in ((10, self.size - 10), (0, 1)):
            with self.subTest(start=start):
                answer = await asgi_request(
                    self.URL, extra=[("Range", f"bytes={start}-{end - 1}")]
                )
                self.assertEqual(answer.status, 206)
                self.assertEqual(answer.body, self.content[start:end])
                self.assertEqual(answer.iterator_warnings, [])
                self.assertEqual(answer.headers["Content-Length"], str(end - start))
                self.assertEqual(
                    answer.headers["Content-Security-Policy"], media.MEDIA_CSP
                )
        answer = await asgi_request(self.URL, method="HEAD")
        self.assertEqual((answer.status, answer.body), (200, b""))
        self.assertEqual(answer.headers["Content-Length"], str(self.size))
