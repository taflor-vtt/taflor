"""The standalone instance's static files and their gzip copies (``standalone.static``)."""

import gzip
import os
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from taflor_server.standalone.static import StaticFilesMiddleware

SCRIPT = b"export const move = (name) => `The move ${name}`;\n" * 60


class StaticFilesTests(SimpleTestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.source, self.root = base / "source", base / "static"
        self.source.mkdir()
        (self.source / "table.js").write_bytes(SCRIPT)
        (self.source / "sound.ogg").write_bytes(os.urandom(4000))
        self.enterContext(
            override_settings(
                STATIC_URL="/static/",
                STATIC_ROOT=self.root,
                STATICFILES_DIRS=[self.source],
                STATICFILES_FINDERS=[
                    "django.contrib.staticfiles.finders.FileSystemFinder"
                ],
            )
        )
        self.collect()

    def collect(self):
        call_command("collectstatic", interactive=False, verbosity=0)

    def get(self, name="table.js", accept="gzip, deflate, br", method="GET", **headers):
        middleware = StaticFilesMiddleware(lambda request: HttpResponse(status=404))
        request = RequestFactory().generic(
            method, f"/static/{name}", headers={"Accept-Encoding": accept, **headers}
        )
        response = middleware(request)
        response.body = response.getvalue()
        return response

    def test_the_settings(self):
        self.assertIn(
            "taflor_server.standalone.static.StaticFilesMiddleware", settings.MIDDLEWARE
        )
        self.assertEqual(
            settings.STORAGES["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedStaticFilesStorage",
        )

    def test_collectstatic_makes_the_copy_and_the_server_sends_it(self):
        self.assertTrue((self.root / "table.js.gz").is_file())
        packed, plain = self.get(), self.get(accept="gzip;q=0")
        self.assertEqual(packed["Content-Encoding"], "gzip")
        self.assertEqual(gzip.decompress(packed.body), SCRIPT)
        self.assertEqual(packed["Content-Length"], str(len(packed.body)))
        self.assertNotIn("Content-Encoding", plain)
        self.assertEqual(plain.body, SCRIPT)
        for header in ("Content-Type", "Cache-Control", "Last-Modified", "Vary"):
            self.assertEqual(packed[header], plain[header], header)
        self.assertEqual(packed["Vary"], "Accept-Encoding")
        self.assertEqual(self.get("table.js.gz").status_code, 404)
        self.assertEqual(self.get(method="HEAD")["Content-Encoding"], "gzip")

    def test_each_of_the_two_has_its_own_etag(self):
        packed, plain = self.get(), self.get(accept="")
        self.assertNotEqual(packed["ETag"], plain["ETag"])
        for accept, response in (("gzip", packed), ("", plain)):
            same = self.get(accept=accept, **{"If-None-Match": response["ETag"]})
            self.assertEqual((same.status_code, same["ETag"]), (304, response["ETag"]))
            self.assertEqual(same["Vary"], "Accept-Encoding")
        other = self.get(accept="", **{"If-None-Match": packed["ETag"]})
        self.assertEqual((other.status_code, other.body), (200, SCRIPT))

    def test_a_range_is_one_of_the_chosen_file(self):
        packed, plain = self.get(), self.get(accept="")
        for accept, whole in (("identity", plain), ("gzip", packed)):
            part = self.get(
                accept=accept, **{"Range": "bytes=10-29", "If-Range": whole["ETag"]}
            )
            self.assertEqual(part.status_code, 206)
            self.assertEqual(part.body, whole.body[10:30])
            self.assertEqual(part["Content-Range"], f"bytes 10-29/{len(whole.body)}")
        # The part the client has is of the other one: never joined, it gets the whole.
        for accept, other in (("identity", packed), ("gzip", plain)):
            whole = self.get(
                accept=accept, **{"Range": "bytes=10-29", "If-Range": other["ETag"]}
            )
            self.assertEqual(whole.status_code, 200)
            self.assertNotIn("Content-Range", whole)

    def test_a_file_that_gzip_makes_no_smaller_has_no_copy(self):
        self.assertFalse((self.root / "sound.ogg.gz").exists())
        sound = self.get("sound.ogg", Range="bytes=0-9")
        self.assertEqual((sound.status_code, len(sound.body)), (206, 10))
        self.assertNotIn("Vary", sound)

    def test_a_copy_of_another_state_of_the_file_is_not_sent(self):
        """A copy left by another version's ``collectstatic``."""
        # Larger than the copy, which the smaller file would win against anyway.
        other = b"// another version\n" * 100
        self.assertGreater(len(other), (self.root / "table.js.gz").stat().st_size)
        (self.root / "table.js").write_bytes(other)
        os.utime(self.root / "table.js", (1_000_000, 1_000_000))
        response = self.get()
        self.assertNotIn("Content-Encoding", response)
        self.assertEqual(response.body, other)
