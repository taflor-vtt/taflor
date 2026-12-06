"""The standalone host's CSRF failure view (SPEC §6.9): a JSON refusal with a code.

A session-authenticated write without a valid CSRF token never reaches the endpoint: Django's
``CsrfViewMiddleware`` refuses it with ``settings.CSRF_FAILURE_VIEW``. Django's own view answers
an HTML page and no code, which a client cannot tell from ``role.denied``. This view answers a
JSON request with ``{"error": <localised text>, "code": "csrf.failed"}`` (403), which means
"reload the page for a new token", and every other request with Django's page as before.

The standalone settings set it (``CSRF_FAILURE_VIEW = "taflor_server.csrf.csrf_failure"``).
Other hosts keep their own view; theirs MAY stay an HTML 403 without a code (§6.9).
"""

from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.csrf import csrf_failure as html_csrf_failure

JSON_TYPE = "application/json"


def wants_json(request):
    """Whether the refused request is one of the JSON API's, and so wants a JSON refusal.

    The rule, in order:

    - a path with an ``/api/`` segment (the HTTP API, §6.9, wherever the host mounts it);
    - a ``Content-Type`` of ``application/json`` (the body the client sent is JSON);
    - an ``Accept`` that names ``application/json`` itself, not with ``q=0``. A wildcard
      (``*/*``) doesn't count: browsers send it with every form, and a form gets the HTML
      page. The table client's ``fetchJson`` sends ``Accept: application/json`` with every
      request, multipart uploads included.
    """
    if "/api/" in request.path:
        return True
    if request.content_type == JSON_TYPE:
        return True
    accept = request.headers.get("Accept", "")
    return any(_accepts_json(part) for part in accept.split(","))


def _accepts_json(part):
    """Whether one entry of an ``Accept`` header asks for JSON: ``application/json``
    with no ``q`` or a ``q`` above 0 (``q=0`` refuses the type, RFC 9110 §12.4.2)."""
    media_type, *params = part.split(";")
    if media_type.strip().lower() != JSON_TYPE:
        return False
    for param in params:
        name, _, value = param.partition("=")
        if name.strip().lower() == "q":
            try:
                return float(value.strip()) > 0
            except ValueError:
                return False
    return True


def csrf_failure(request, reason=""):
    """``CSRF_FAILURE_VIEW``: JSON with ``csrf.failed`` for a JSON request, else Django's page."""
    if wants_json(request):
        # Imported here: Django's system check imports this view, also where the core's models
        # (which ``protocol`` needs) are not installed.
        from taflor_server.protocol import CSRF_FAILED

        return JsonResponse(
            {
                "error": _(
                    "This page is out of date: its security token is no longer valid. "
                    "Reload the page and try again."
                ),
                "code": CSRF_FAILED,
            },
            status=403,
        )
    return html_csrf_failure(request, reason=reason)
