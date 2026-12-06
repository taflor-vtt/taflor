"""Taflor's own settings and their defaults (docs/reference/host.md, Settings).

A host sets only what it changes. Every reader of these settings goes through
``setting()``, so a host without them gets the defaults below and never an
``AttributeError``. The API keys are read here and sent only to their API host:
no log or message names their values.
"""

from django.conf import settings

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
    # The prop import's keys. Empty: that site is switched off.
    "POLY_PIZZA_API_KEY": "",
    "SKETCHFAB_API_TOKEN": "",
}


def setting(name):
    """The setting ``name``, or its default when the host doesn't set it."""
    return getattr(settings, name, DEFAULTS[name])
