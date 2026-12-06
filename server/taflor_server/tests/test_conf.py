"""Taflor's own settings and their defaults (``taflor_server.conf``): a host
that sets none of them gets the defaults host.md lists, never an
``AttributeError``."""

import io
from unittest import mock

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from taflor_server import api, conf, operations, shaping, uploads
from taflor_server.prop_import import sources
from taflor_server.tests.utils import create_table_world, image_bytes

DEFAULTS = {
    "TABLE_MAX_UPLOAD_MB": 50,
    "TABLE_MAX_IMAGE_PX": 4096,
    "TABLE_MAX_IMAGE_PIXELS": 64_000_000,
    "TABLE_PROP_MAX_MB": 30,
    "TABLE_PROP_IMPORT_EXTRA_HOSTS": (),
    "TABLE_SOURCE_CACHE_SECONDS": 300,
    "POLY_PIZZA_API_KEY": "",
    "SKETCHFAB_API_TOKEN": "",
}


class WithoutSettings:
    """Runs each test as for a host that sets none of ``conf.DEFAULTS``."""

    def setUp(self):
        super().setUp()
        self.enterContext(override_settings())
        for name in conf.DEFAULTS:
            if hasattr(settings, name):
                delattr(settings, name)


class DefaultsTests(WithoutSettings, TestCase):
    def test_the_defaults_are_the_documented_ones(self):
        self.assertEqual(conf.DEFAULTS, DEFAULTS)
        for name, value in DEFAULTS.items():
            with self.subTest(name=name):
                self.assertFalse(hasattr(settings, name))
                self.assertEqual(conf.setting(name), value)

    def test_a_hosts_own_value_wins_and_zero_is_a_value(self):
        with override_settings(TABLE_MAX_UPLOAD_MB=0, TABLE_MAX_IMAGE_PX=10):
            self.assertEqual(conf.setting("TABLE_MAX_UPLOAD_MB"), 0)
            self.assertEqual(operations.max_upload_bytes(), 0)
            self.assertEqual(conf.setting("TABLE_MAX_IMAGE_PX"), 10)

    def test_the_source_cache_seconds_are_a_whole_number_of_0_or_more(self):
        for value in (0, 45, 86_400):
            with (
                self.subTest(value=value),
                override_settings(TABLE_SOURCE_CACHE_SECONDS=value),
            ):
                self.assertEqual(shaping.cache_seconds(), value)
        # "300" breaks every cache.set, None caches forever, True means 1 s.
        for value in ("300", None, True, False, -1, 2.5):
            with (
                self.subTest(value=value),
                override_settings(TABLE_SOURCE_CACHE_SECONDS=value),
            ):
                with self.assertRaises(ImproperlyConfigured):
                    shaping.cache_seconds()

    def test_the_extra_import_hosts_are_a_list_of_texts(self):
        for value in (["a.example"], ("a.example", ".b.example"), []):
            with (
                self.subTest(value=value),
                override_settings(TABLE_PROP_IMPORT_EXTRA_HOSTS=value),
            ):
                self.assertEqual(
                    sources.Sketchfab.all_hosts(), (*sources.Sketchfab.hosts, *value)
                )
        # A single text would become one host per character.
        for value in ("a.example", ["a.example", 5], {"a.example"}, None):
            with (
                self.subTest(value=value),
                override_settings(TABLE_PROP_IMPORT_EXTRA_HOSTS=value),
            ):
                with self.assertRaises(ImproperlyConfigured):
                    sources.Sketchfab.all_hosts()

    def test_the_readers_take_the_defaults(self):
        self.assertEqual(api.max_upload_bytes(), 50 * 1024 * 1024)
        self.assertEqual(api.offline_config()["max_upload_mb"], 50)
        self.assertEqual(sources.max_model_bytes(), 30 * 1024 * 1024)
        self.assertEqual(sources.Sketchfab.all_hosts(), sources.Sketchfab.hosts)
        self.assertFalse(sources.PolyPizza.available())
        self.assertFalse(sources.Sketchfab.available())

    def test_an_image_is_scaled_to_the_default_side(self):
        upload = SimpleUploadedFile("wide.png", image_bytes((4200, 10)), "image/png")
        _extension, width, height, _content = uploads.prepare_image(upload)
        self.assertEqual((width, height), (4096, 10))

    def test_the_pixel_limit_comes_from_the_defaults(self):
        upload = io.BytesIO(image_bytes((20, 20)))
        with mock.patch.dict(conf.DEFAULTS, {"TABLE_MAX_IMAGE_PIXELS": 399}):
            with self.assertRaises(uploads.UploadError):
                uploads.prepare_image(upload)


class PageDefaultsTests(WithoutSettings, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.client.force_login(self.gm)

    def test_the_table_page_and_its_upload_take_the_defaults(self):
        page = self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        self.assertEqual(page.status_code, 200)
        self.assertIn('"maxUploadMb": 50', page.content.decode())
        upload = SimpleUploadedFile("map.png", image_bytes((40, 20)), "image/png")
        response = self.client.post(
            reverse("table:upload", kwargs={"pk": self.table.pk}), {"file": upload}
        )
        self.assertEqual(response.status_code, 201, response.content)
