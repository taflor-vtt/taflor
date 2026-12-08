"""Taflor's own settings and their defaults (docs/extending/reference/host.md, Settings).

A host sets only what it changes. Every reader of these settings goes through
``setting()``, so a host without them gets the defaults below and never an
``AttributeError``. The API keys are read here and sent only to their API host:
no log or message names their values.
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

#: The settings with a default, by name.
DEFAULTS = {
    # The largest file a table takes, in MiB (``TABLE_MAX_UPLOAD_MB * 1024 * 1024`` bytes).
    "TABLE_MAX_UPLOAD_MB": 50,
    # Uploaded images are scaled down to this many pixels on their longest side.
    "TABLE_MAX_IMAGE_PX": 4096,
    # Images with more pixels are refused before they are decoded.
    "TABLE_MAX_IMAGE_PIXELS": 64_000_000,
    # The largest 3D model the prop import downloads, in MiB.
    "TABLE_PROP_MAX_MB": 30,
    # More hosts Sketchfab's signed downloads may come from.
    "TABLE_PROP_IMPORT_EXTRA_HOSTS": (),
    # How long the core keeps a source's record, a token's meta and a table's
    # data-key policies without a change from the host, in seconds.
    "TABLE_SOURCE_CACHE_SECONDS": 300,
    # The prop import's keys. Empty: that site is switched off.
    "POLY_PIZZA_API_KEY": "",
    "SKETCHFAB_API_TOKEN": "",
}


#: The settings that are a list or tuple of texts. A single text would be
#: read as its characters, so it is refused.
TEXT_LISTS = {"TABLE_PROP_IMPORT_EXTRA_HOSTS"}


#: The settings that are a whole number of seconds, 0 or more. A text, None
#: (Django's "forever") or a bool would break or bend every cache entry.
SECONDS = {"TABLE_SOURCE_CACHE_SECONDS"}


def setting(name):
    """The setting ``name``, or its default when the host doesn't set it.
    ``ImproperlyConfigured`` for a ``TEXT_LISTS`` setting that is no list
    or tuple of texts, and for a ``SECONDS`` setting that is no whole number
    of 0 or more."""
    value = getattr(settings, name, DEFAULTS[name])
    if name in SECONDS and (
        isinstance(value, bool) or not isinstance(value, int) or value < 0
    ):
        raise ImproperlyConfigured(f"{name} must be a whole number of 0 or more.")
    if name in TEXT_LISTS and not (
        isinstance(value, (list, tuple))
        and all(isinstance(item, str) for item in value)
    ):
        raise ImproperlyConfigured(f"{name} must be a list or tuple of texts.")
    return value
