"""Taflor's date and time formats per language (``FORMAT_MODULE_PATH``): one family per
language, the same in text, tables and date fields. English is British, like the texts:
"9 Dec 2026" and "09/12/2026 16:58". German: "9. Dez. 2026" and "09.12.2026 16:58"."""

import importlib

from django.utils import translation

#: The language whose formats stand in for one Taflor has none of.
FALLBACK = "en"
ISO_DATE = "%Y-%m-%d"


def date_input_formats(language=None):
    """How a date field takes a date in ``language`` (the active one if None): this package's
    ``DATE_INPUT_FORMATS`` for it, ISO always among them. Whatever ``FORMAT_MODULE_PATH`` a host
    sets, so a field's placeholder ("DD/MM/YYYY") and its parsing agree."""
    language = (
        (language or translation.get_language() or FALLBACK).split("-")[0].lower()
    )
    try:
        module = importlib.import_module(f"{__name__}.{language}.formats")
    except ImportError:
        module = importlib.import_module(f"{__name__}.{FALLBACK}.formats")
    found = list(module.DATE_INPUT_FORMATS)
    return found if ISO_DATE in found else [*found, ISO_DATE]
