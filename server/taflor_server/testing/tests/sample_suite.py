"""A small suite that ``test_runner`` runs in a child process, to see the runner at work.

Its name does not match ``test*.py``, so test discovery skips it; it runs only by label.
"""

from django.conf import settings
from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase, TransactionTestCase
from django.utils import translation


class IsolationTests(TestCase):
    def test_media_root_is_temporary(self):
        self.assertIn("taflor-test-media-", str(settings.MEDIA_ROOT))

    def test_cache_is_local(self):
        cache = settings.CACHES["default"]
        if not settings.REDIS_URL:
            self.assertEqual(
                cache["BACKEND"], "django.core.cache.backends.locmem.LocMemCache"
            )
            return
        # The process-model job: Redis, under keys of this process alone.
        self.assertEqual(
            cache["BACKEND"], "taflor_server.testing.cache.ProcessRedisCache"
        )
        self.assertTrue(cache["KEY_PREFIX"].startswith("taflor-test-"))
        self.assertEqual(
            settings.CHANNEL_LAYERS["default"]["CONFIG"]["prefix"], cache["KEY_PREFIX"]
        )

    def test_fast_password_hasher(self):
        self.assertEqual(
            settings.PASSWORD_HASHERS, ["django.contrib.auth.hashers.MD5PasswordHasher"]
        )

    def test_database(self):
        User.objects.create_user("sample")
        self.assertEqual(User.objects.count(), 1)


class LanguageTests(TestCase):
    """The tests run in alphabetical order: the first leaves another language active."""

    def test_1_leaves_another_language_active(self):
        translation.activate("de")
        self.assertEqual(translation.get_language(), "de")

    def test_2_starts_in_the_default_language(self):
        self.assertEqual(translation.get_language(), settings.LANGUAGE_CODE)


class FlushTests(TransactionTestCase):
    """A flush empties the tables but keeps what post_migrate created."""

    def test_1_writes(self):
        User.objects.create_user("sample")
        self.assertEqual(User.objects.count(), 1)

    def test_2_finds_the_tables_empty(self):
        self.assertEqual(User.objects.count(), 0)
        self.assertTrue(ContentType.objects.filter(app_label="auth").exists())
