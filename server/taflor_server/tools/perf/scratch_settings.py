# Settings of the T24 perf runs: the standalone settings with a scratch database and
# scratch files, on the stand-in host (``taflor_server.testing.standin``).
import os

os.environ.setdefault("DEBUG", "true")

from taflor_server.standalone.settings import *  # noqa: F403

DEBUG = True
ALLOWED_HOSTS = ["*"]
STATIC_URL = "/static/"
MEDIA_URL = "/media/"
STATIC_ROOT = "/tmp/taflor-perf/static"
MEDIA_ROOT = "/tmp/taflor-perf/media"
DATABASES["default"]["NAME"] = os.environ.get("DATABASE_NAME", "taflor_perf")  # noqa: F405
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
# The stand-in host: the seeded campaign's GM and player get their roles from it.
INSTALLED_APPS = [*INSTALLED_APPS, "taflor_server.testing.standin"]  # noqa: F405
TABLE_HOST = "taflor_server.testing.standin.host.StandInHost"
