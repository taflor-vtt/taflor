"""The limits of the document store (SPEC §5.5) and the setting ``TABLE_DOCUMENTS``.

A host changes them with one dict, for example ``TABLE_DOCUMENTS = {"quota_documents":
20_000}``; the keys it leaves out keep the defaults below.

- ``max_bytes``: the largest document, ``name`` and ``data`` encoded as JSON.
- ``max_depth``: how deep ``data`` may nest.
- ``quota_documents`` and ``quota_bytes``: what one plugin's documents may take in one game.
- ``max_patch_operations``: the operations of one ``doc.update``.
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

SETTING = "TABLE_DOCUMENTS"
KIB = 1024
MIB = 1024 * KIB

DEFAULTS = {
    "max_bytes": 256 * KIB,
    "max_depth": 32,
    "quota_documents": 5_000,
    "quota_bytes": 50 * MIB,
    "max_patch_operations": 1_000,
}


def limits():
    """The current limits: ``DEFAULTS`` with what ``TABLE_DOCUMENTS`` changes.
    ``ImproperlyConfigured`` for an unknown key or a value that is no whole number of 1 or
    more."""
    value = getattr(settings, SETTING, None) or {}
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
