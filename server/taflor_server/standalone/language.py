"""The instance's language (``instance.language``, set in the setup wizard, by env or in
``taflor.toml``) as the fallback: a page follows the language cookie, then the browser's
Accept-Language, and only when neither names a language Taflor has does it take the
instance's. Without the setting, ``LANGUAGE_CODE``.

The setting is read at most every ``CACHE_SECONDS`` per process, like the time zone
(``time_zone``), and the wizard calls ``forget`` after storing another one.
"""

import logging
import time

from django.conf import settings
from django.middleware.locale import LocaleMiddleware
from django.utils import translation
from django.utils.translation import trans_real

from taflor_server.standalone.models import instance_setting

logger = logging.getLogger(__name__)

KEY = "instance.language"
CACHE_SECONDS = 60

_cached = None
_cached_until = 0.0


def instance_language():
    """The instance's language, one of ``LANGUAGES``: ``instance.language``, else
    ``LANGUAGE_CODE``."""
    global _cached, _cached_until
    if _cached is not None and time.monotonic() < _cached_until:
        return _cached
    code = instance_setting(KEY) or settings.LANGUAGE_CODE
    try:
        language = translation.get_supported_language_variant(str(code))
    except LookupError:
        logger.warning(
            "the instance's language %r is not offered: %s is used",
            code,
            settings.LANGUAGE_CODE,
        )
        language = settings.LANGUAGE_CODE
    _cached, _cached_until = language, time.monotonic() + CACHE_SECONDS
    return language


def forget():
    """Drop the cached language, after the wizard stored another one."""
    global _cached, _cached_until
    _cached, _cached_until = None, 0.0


def browser_language(request):
    """The language the request asks for and Taflor has: the language cookie, then the
    Accept-Language header. None when neither names one."""
    code = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME)
    candidates = [code] if code else []
    accept = request.META.get("HTTP_ACCEPT_LANGUAGE", "")
    candidates += [
        lang for lang, _q in trans_real.parse_accept_lang_header(accept) if lang != "*"
    ]
    for candidate in candidates:
        try:
            return translation.get_supported_language_variant(candidate)
        except LookupError:
            continue
    return None


class InstanceLocaleMiddleware(LocaleMiddleware):
    """``LocaleMiddleware`` with the instance's language as the fallback instead of
    ``LANGUAGE_CODE``. The standalone host's URLs have no language prefix, so the path
    plays no part."""

    def process_request(self, request):
        translation.activate(browser_language(request) or instance_language())
        request.LANGUAGE_CODE = translation.get_language()
