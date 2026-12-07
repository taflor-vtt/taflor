"""While setup is open, every page leads to the setup wizard (SPEC §2.4).

``SetupMiddleware`` sends each request to ``/setup/`` until the wizard has finished
(``setup.completed_at``). These pass untouched:

- the wizard itself (``/setup/``);
- ``/healthz``, so Docker's health check and a proxy's see the instance as it is;
- the static files and the uploads (``STATIC_URL``, ``MEDIA_URL``), which the wizard's pages
  load.

The core's JSON endpoints (``/api/``) answer 503 with ``{"error", "code": "setup.open"}``
instead of a redirect a script can't follow. Once setup is complete, the middleware asks the
database at most every ``state.COMPLETE_CACHE_SECONDS`` (``state.is_complete_cached``).
"""

from django.conf import settings
from django.http import HttpResponseRedirect, JsonResponse
from django.urls import reverse
from django.utils.cache import add_never_cache_headers
from django.utils.translation import gettext as _

from taflor_server.standalone.setup import state

API_PREFIX = "/api/"


def _exempt_prefixes():
    prefixes = [reverse("setup:start"), reverse("healthz")]
    for url in (settings.STATIC_URL, settings.MEDIA_URL):
        if url and url.startswith("/") and url != "/":
            prefixes.append(url)
    return tuple(prefixes)


class SetupMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.exempt = None

    def __call__(self, request):
        if self.exempt is None:
            self.exempt = _exempt_prefixes()
        if request.path_info.startswith(self.exempt) or state.is_complete_cached():
            return self.get_response(request)
        if request.path_info.startswith(API_PREFIX):
            response = JsonResponse(
                {
                    "error": _("This instance isn't set up yet."),
                    "code": "setup.open",
                },
                status=503,
            )
        else:
            response = HttpResponseRedirect(reverse("setup:start"))
        add_never_cache_headers(response)
        return response
