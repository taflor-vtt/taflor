"""The limits of a game import (SPEC §11.4) and the setting ``TABLE_IMPORT``.

Games with maps outgrow the plugin limits, so the import has its own:

- ``max_archive_mb``: the largest archive, also while its upload streams in;
- ``max_uncompressed_mb``: what its entries unpack to together;
- ``max_entries``: how many entries it has.

``TABLE_IMPORT`` is a dict with some of these keys, or the dotted path of a callable without
arguments that returns one (the standalone host reads ``[import]`` of ``taflor.toml``). The keys
it leaves out keep ``DEFAULTS``. Every entry also keeps the plugin archives' ratio rule (at most
100 times its packed size), and a JSON file is at most ``JSON_BYTES``.
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import import_string

from taflor_server.installs import validate

SETTING = "TABLE_IMPORT"
MB = 1024 * 1024
DEFAULTS = {"max_archive_mb": 2000, "max_uncompressed_mb": 4000, "max_entries": 20_000}
#: The largest JSON file of an archive (§11.4).
JSON_BYTES = 32 * MB


def import_limits():
    """``DEFAULTS`` with what ``TABLE_IMPORT`` changes. ``ImproperlyConfigured`` for an unknown
    key or a value that is no whole number of 1 or more."""
    value = getattr(settings, SETTING, None) or {}
    if isinstance(value, str):
        try:
            value = import_string(value)() or {}
        except ImportError as error:
            raise ImproperlyConfigured(f"{SETTING} doesn't import: {error}") from error
    if not isinstance(value, dict):
        raise ImproperlyConfigured(f"{SETTING} must be a dict.")
    unknown = set(value) - set(DEFAULTS)
    if unknown:
        raise ImproperlyConfigured(
            f"{SETTING} has unknown keys: {', '.join(sorted(unknown))}."
        )
    for key, number in value.items():
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ImproperlyConfigured(
                f"{SETTING}[{key!r}] must be a whole number of 1 or more."
            )
    return {**DEFAULTS, **value}


def archive_limits():
    """The import limits as the archive rules take them (``validate.Limits``)."""
    found = import_limits()
    return validate.Limits(
        max_archive_bytes=found["max_archive_mb"] * MB,
        max_unpacked_bytes=found["max_uncompressed_mb"] * MB,
        max_entries=found["max_entries"],
    )
