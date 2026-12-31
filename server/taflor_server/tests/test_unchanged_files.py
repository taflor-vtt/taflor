"""The promise of docs/extending/reference/host.md (Settings): an image within the limits is
stored byte for byte, with the RIFF chunks other programs put into a WebP. The game export and
import are in ``transfer/tests/test_import.py``."""

import io
import tracemalloc
from unittest import mock

from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from taflor_server import api, operations, uploads
from taflor_server.models import TableObject
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import (
    create_table_world,
    has_message,
    image_bytes,
    webp_with_own_chunk,
)

FORMS = {"simple": False, "VP8X": True}


def oriented(value):
    exif = Image.Exif()
    exif[0x0112] = value
    return image_bytes((40, 20), "JPEG", exif=exif.tobytes())


def stored(obj):
    with obj.file.open("rb") as file:
        return file.read()


class UnchangedFilesTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def upload(self, content, name="map.webp", content_type="image/webp"):
        self.client.force_login(self.gm)
        response = self.client.post(
            reverse("table:upload", kwargs={"pk": self.table.pk}),
            {"file": SimpleUploadedFile(name, content, content_type)},
        )
        self.assertEqual(response.status_code, 201, response.content)
        return TableObject.objects.get(pk=response.json()["id"])

    def test_the_test_files_are_what_they_say(self):
        for form, extended in FORMS.items():
            with self.subTest(form):
                content = webp_with_own_chunk(extended)
                self.assertEqual(content[12:16], b"VP8X" if extended else b"VP8 ")
                self.assertIn(b"KNBA", content)
                with Image.open(io.BytesIO(content)) as image:
                    self.assertEqual((image.format, image.size), ("WEBP", (40, 30)))

    def test_the_upload_view(self):
        for form, extended in FORMS.items():
            content = webp_with_own_chunk(extended)
            with self.subTest(form):
                self.assertEqual(stored(self.upload(content)), content)

    def test_an_upload_django_keeps_on_disk(self):
        with override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=100):
            content = webp_with_own_chunk(True)
            self.assertEqual(stored(self.upload(content)), content)

    def test_create_file_object(self):
        for form, extended in FORMS.items():
            content = webp_with_own_chunk(extended)
            for kind in (None, "map"):
                with self.subTest(form, kind=kind):
                    obj = api.create_file_object(
                        self.table, self.gm, content, "image/webp", 0, 0, kind=kind
                    )
                    self.assertEqual(stored(obj), content)

    def test_a_library_add(self):
        for form, extended in FORMS.items():
            content = webp_with_own_chunk(extended)
            for kind in ("image", "map"):
                spec = {"kind": kind, "file": content, "content_type": "image/webp"}
                provider = mock.Mock(**{"add.return_value": [spec]})
                with self.subTest(form, kind=kind):
                    (obj,) = operations.add_from_library(
                        self.table, self.gm, provider, "entry", 0, 0
                    )
                    self.assertEqual((obj.kind, stored(obj)), (kind, content))

    def test_duplicate(self):
        gm = self.join(self.gm)
        for form, extended in FORMS.items():
            content = webp_with_own_chunk(extended)
            with self.subTest(form):
                image = self.upload(content)
                gm.send_json_to(
                    {
                        "type": "object.duplicate",
                        "ids": [str(image.pk)],
                        "x": 0,
                        "y": 0,
                        "request": form,
                    }
                )
                messages = receive_until(gm, has_message("object.duplicated"))
                copy = TableObject.objects.get(pk=messages[-1]["ids"][0])
                self.assertNotEqual(copy.file.name, image.file.name)
                self.assertEqual(stored(copy), content)

    def test_a_copy_is_not_read_into_memory(self):
        size = 8 * 1024 * 1024
        source = TableObject(table=self.table, kind="image")
        source.file.save("large.webp", ContentFile(bytes(size)), save=False)
        target = TableObject(table=self.table, kind="image")
        tracemalloc.start()
        try:
            uploads.copy_file(source.file, target.file)
            _now, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertEqual(target.file.size, size)
        self.assertLess(peak, size // 4)

    def test_only_an_orientation_that_turns_the_image_re_encodes_it(self):
        for value, unchanged in ((0, True), (1, True), (9, True), (3, False)):
            content = oriented(value)
            with self.subTest(orientation=value):
                obj = self.upload(content, "photo.jpg", "image/jpeg")
                self.assertEqual(stored(obj) == content, unchanged)

    def test_an_xmp_orientation_counts_when_exif_has_none(self):
        for value, unchanged in ((1, True), (6, False)):
            xmp = f'<rdf:Description tiff:Orientation="{value}"/>'.encode()
            content = image_bytes((40, 20), "WEBP", xmp=xmp)
            with self.subTest(orientation=value):
                self.assertEqual(stored(self.upload(content)) == content, unchanged)

    def test_a_scaled_image_is_re_encoded_and_loses_the_chunk(self):
        content = webp_with_own_chunk(True)
        with override_settings(TABLE_MAX_IMAGE_PX=40):
            self.assertEqual(stored(self.upload(content)), content)
        with override_settings(TABLE_MAX_IMAGE_PX=39):
            self.assertNotIn(b"KNBA", stored(self.upload(content)))
