"""The table page's Content Security Policy (SPEC §10.9).

The page sends the §10.9 baseline with a nonce per request, which the inline
import map and the entry module script carry (``csp_nonce`` in the template
context). ``TABLE_CSP`` decides how: as ``Content-Security-Policy-Report-Only``
(the default), as the enforcing ``Content-Security-Policy``, or not at all.
Either way, browsers report what the policy blocks, or would block, to
``report_view`` (``table:csp_report``), which logs it, rate-limited. Taflor
ships the policy as Report-Only (§14.2) until the dev harness, the conformance
browsers and the perf scenes run without reports.

It builds on Django's CSP helpers (``django.utils.csp``) and works with or
without Django's ``ContentSecurityPolicyMiddleware``: with it, the page uses
the middleware's nonce, and the middleware leaves the page's header alone.

Settings (all optional):

- ``TABLE_CSP``: ``"report-only"`` (the default) reports violations and
  blocks nothing, ``"enforce"`` blocks them and still reports them, False
  sends no policy. True, the value of earlier versions, is ``"report-only"``.
  Any other value stops the start (``ImproperlyConfigured``).
- ``TABLE_STATIC_ORIGIN``: a separate origin for static files; default the
  origin of ``STATIC_URL`` when that is absolute.
- ``TABLE_MEDIA_ORIGIN``: the same for uploads; default the origin of
  ``MEDIA_URL`` when that is absolute.
- ``TABLE_FRAMES_ORIGIN``: the plugin frames' origin (``frames_origin``,
  §10.10); default ``<scheme>://<host>/plugin-frames/`` of the request,
  below the host's table URLs.
- ``TABLE_TRUSTED_PROXIES``: the reverse proxies whose ``X-Forwarded-For``
  names the client (``client_ip``); the per-client report limit counts per
  client address, so behind a proxy it needs them.
"""

import json
import logging
import re
from functools import wraps
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponse
from django.urls import reverse
from django.utils.csp import CSP, LazyNonce, build_policy
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from taflor_server.client_ip import client_ip
from taflor_server.markup import websocket_url

logger = logging.getLogger(__name__)

#: The values of ``TABLE_CSP`` that send a policy, and the header each sends.
HEADERS = {
    "report-only": CSP.HEADER_REPORT_ONLY,
    "enforce": CSP.HEADER_ENFORCE,
}
#: Report lines the log takes a minute from one client, and from all clients
#: together; a batch costs one line per violation it logs.
REPORTS_PER_CLIENT = 20
REPORTS_PER_MINUTE = 300
#: The most violations one report body adds to the log.
MAX_PER_BODY = 10
#: The largest report body taken, in bytes; a batch of the Reporting API fits.
MAX_REPORT_BYTES = 16 * 1024
#: How much of each reported text the log keeps.
MAX_FIELD = 200


def header():
    """The header the table page sends its policy in, after ``TABLE_CSP``;
    None when it sends none."""
    mode = getattr(settings, "TABLE_CSP", "report-only")
    if mode is True:
        mode = "report-only"
    if mode is False:
        return None
    if not isinstance(mode, str) or mode not in HEADERS:
        raise ImproperlyConfigured(
            f"TABLE_CSP must be one of {', '.join(map(repr, HEADERS))} or False, "
            f"not {mode!r}."
        )
    return HEADERS[mode]


def request_nonce(request):
    """The request's CSP nonce: the one Django's CSP middleware made, else a
    new one, kept on the request so the header and the page share it."""
    nonce = getattr(request, "_csp_nonce", None)
    if nonce is None:
        nonce = request._csp_nonce = LazyNonce()
    return nonce


def _host_port(parts):
    """``host[:port]`` of a split URL, without user info; None without a
    host or with a bad port."""
    host = parts.hostname
    if not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    try:
        port = parts.port
    except ValueError:
        return None
    return f"{host}:{port}" if port is not None else host


def url_origin(url):
    """The origin of an absolute URL (``https://host[:port]``), else None."""
    parts = urlsplit(url or "")
    host = _host_port(parts) if parts.scheme in ("http", "https") else None
    return f"{parts.scheme}://{host}" if host else None


#: A frame-src source: 'self', or an http(s) origin with an optional path.
_FRAME_SOURCE = re.compile(r"'self'|https?://[A-Za-z0-9.\-\[\]:]+(/[^\s;,']*)?")


def _frame_sources(sources):
    """``sources`` checked: a host's typo (a ``;`` or a space) would add a
    directive or a source to the policy, so it fails loudly instead."""
    for source in sources:
        if not isinstance(source, str) or not _FRAME_SOURCE.fullmatch(source):
            raise ImproperlyConfigured(f"Not a frame-src source: {source!r}")
    return sources


def static_origin():
    return getattr(settings, "TABLE_STATIC_ORIGIN", None) or url_origin(
        settings.STATIC_URL
    )


def media_origin():
    return getattr(settings, "TABLE_MEDIA_ORIGIN", None) or url_origin(
        settings.MEDIA_URL
    )


def frames_origin(request):
    """Where plugin frames come from (§10.10); without a configured origin
    the same host under ``/plugin-frames/`` (OD-15 (b))."""
    configured = getattr(settings, "TABLE_FRAMES_ORIGIN", None)
    if configured:
        return configured
    folder = reverse(
        "table:plugin_frame", kwargs={"plugin_id": "id", "version": "0", "path": ""}
    )
    return f"{request.scheme}://{request.get_host()}{folder.removesuffix('id/0/')}"


def _sources(*values):
    """The non-empty values, each once, in order."""
    return list(dict.fromkeys(value for value in values if value))


def table_policy(request, frame_sources=()):
    """The §10.9 baseline for a table page of ``request``.

    ``frame_sources`` are the sheet origins of the host and the enabled
    plugins (``'self'`` for sheets on the table's own host). ``connect-src``
    also names the media origin: the client fetches 3D props from there.
    """
    static, media = static_origin(), media_origin()
    socket = websocket_url(request, "")
    return {
        "default-src": [CSP.SELF],
        "script-src": _sources(CSP.SELF, static, CSP.NONCE),
        "style-src": _sources(CSP.SELF, static, CSP.UNSAFE_INLINE),
        "img-src": _sources(CSP.SELF, static, media, "data:", "blob:"),
        "media-src": _sources(CSP.SELF, media, "blob:"),
        "font-src": _sources(CSP.SELF, static),
        # blob: three.js fetches the blob: URLs it makes of 3D models (dice, props).
        "connect-src": _sources(CSP.SELF, socket, static, media, "blob:"),
        "frame-src": _sources(
            *_frame_sources([frames_origin(request), *frame_sources])
        ),
        "worker-src": [CSP.SELF, "blob:"],
        "object-src": [CSP.NONE],
        "base-uri": [CSP.NONE],
        "form-action": [CSP.SELF],
        "frame-ancestors": [CSP.SELF],
        # Only report-uri: with report-to next to it, Chromium switches to the
        # Reporting API and ignores report-uri, and that API delivers nothing
        # for pages on plain http (local and dev setups). The endpoint takes
        # both formats, so report-to can follow once tables run on https only.
        "report-uri": [reverse("table:csp_report")],
    }


def table_page_policy(view):
    """Send the table page's policy with the response of ``view`` (a view
    function or ``dispatch``; use ``method_decorator`` on a class), in the
    header ``TABLE_CSP`` chooses. The view MAY put ``csp_frame_sources`` on
    the response: the sheet origins its page frames. A header that is
    already there stays."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        name = header()
        if name is not None and name not in response:
            policy = table_policy(request, getattr(response, "csp_frame_sources", ()))
            # str(): build_policy drops a lazy nonce that nobody has read yet.
            nonce = str(request_nonce(request))
            response.headers[str(name)] = build_policy(policy, nonce)
        return response

    return wrapped


# -- the report endpoint -----------------------------------------------------------


def _charge(key, cost, limit):
    """Add ``cost`` lines to the counter ``key`` (a minute's window); the
    lines of ``cost`` that still fit under ``limit``."""
    if cost <= 0:
        return 0
    cache.add(key, 0, timeout=60)
    try:
        count = cache.incr(key, cost)
    except ValueError:  # expired between add and incr
        cache.set(key, cost, timeout=60)
        count = cost
    return max(0, cost - max(0, count - limit))


def _allowed(request, lines):
    """How many of ``lines`` report lines the rate limits let into the log:
    first per client, then what is left against all clients together."""
    lines = _charge(f"taflor-csp:{client_ip(request)}", lines, REPORTS_PER_CLIENT)
    return _charge("taflor-csp:all", lines, REPORTS_PER_MINUTE)


#: C0 and C1 controls (U+009B is an 8-bit CSI) and the Unicode line breaks.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _text(value, url=False):
    """A reported value as a short single line; URLs without user info, query
    and fragment, which may hold credentials or tokens."""
    if value is None:
        return ""
    text = str(value)
    if url:
        try:
            parts = urlsplit(text)
        except ValueError:  # an invalid IPv6 host
            parts = None
        if parts and parts.scheme and parts.netloc:
            text = f"{parts.scheme}://{_host_port(parts) or ''}{parts.path}"
    return _CONTROL.sub(" ", text)[:MAX_FIELD]


def _violations(data):
    """The violations in a report body: the ``report-uri`` format
    (``{"csp-report": {...}}``) or the Reporting API's (a list of reports of
    type ``csp-violation``), as uniform dicts."""
    if isinstance(data, dict) and isinstance(data.get("csp-report"), dict):
        report = data["csp-report"]
        yield {
            "document": report.get("document-uri"),
            "directive": report.get("effective-directive")
            or report.get("violated-directive"),
            "blocked": report.get("blocked-uri"),
            "source": report.get("source-file"),
            "line": report.get("line-number"),
            "column": report.get("column-number"),
            "sample": report.get("script-sample"),
        }
    elif isinstance(data, list):
        for item in data:
            if not isinstance(item, dict) or item.get("type") != "csp-violation":
                continue
            body = item.get("body")
            if not isinstance(body, dict):
                continue
            yield {
                "document": body.get("documentURL"),
                "directive": body.get("effectiveDirective"),
                "blocked": body.get("blockedURL"),
                "source": body.get("sourceFile"),
                "line": body.get("lineNumber"),
                "column": body.get("columnNumber"),
                "sample": body.get("sample"),
            }


@csrf_exempt
@require_POST
def report_view(request):
    """Log the violations a browser reports (§10.9). Answers 204 and never
    returns what was sent; 413 for a body too large, 400 for one that is not
    a report, 429 over the rate limits (then nothing is logged). A body
    costs the limits one line per violation it logs, at most
    ``MAX_PER_BODY``; over them, only the lines that still fit are logged."""
    try:
        length = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length > MAX_REPORT_BYTES or len(request.body) > MAX_REPORT_BYTES:
        return HttpResponse(status=413)
    try:
        data = json.loads(request.body)
    except (ValueError, RecursionError):
        return HttpResponse(status=400)
    violations = list(_violations(data))[:MAX_PER_BODY]
    if not violations:
        return HttpResponse(status=400)
    allowed = _allowed(request, len(violations))
    if not allowed:
        return HttpResponse(status=429)
    for violation in violations[:allowed]:
        logger.warning(
            "CSP report: %s blocked %s on %s (%s:%s:%s) %s",
            _text(violation["directive"]),
            _text(violation["blocked"], url=True),
            _text(violation["document"], url=True),
            _text(violation["source"], url=True),
            _text(violation["line"]),
            _text(violation["column"]),
            _text(violation["sample"]),
        )
    return HttpResponse(status=204)
