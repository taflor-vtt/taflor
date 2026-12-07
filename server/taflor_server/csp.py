"""The table page's Content Security Policy (SPEC §10.9).

The page sends the §10.9 baseline with a nonce per request, which the inline
import map and the entry module script carry (``csp_nonce`` in the template
context). ``TABLE_CSP`` decides how: as the enforcing
``Content-Security-Policy`` (the default since M2), as
``Content-Security-Policy-Report-Only``, or not at all. Either way, browsers
report what the policy blocks, or would block, to ``report_view``
(``table:csp_report``), which logs it, rate-limited.

The origins a game's plugins declare in their manifest's ``csp`` (§7.3) join
the policy of that game's tables (``plugin_sources``), in the directives their
tier allows, unless the install policy says ``plugin_csp = "deny"``.

It builds on Django's CSP helpers (``django.utils.csp``) and works with or
without Django's ``ContentSecurityPolicyMiddleware``: with it, the page uses
the middleware's nonce, and the middleware leaves the page's header alone.

Settings (all optional):

- ``TABLE_CSP``: ``"enforce"`` (the default) blocks violations and reports
  them, ``"report-only"`` reports them and blocks nothing (the way back when
  a host's page needs an origin it hasn't named yet), False sends no policy.
  True, the value of earlier versions, is ``"report-only"``. Any other value
  stops the start (``ImproperlyConfigured``).
- ``TABLE_STATIC_ORIGIN``: a separate origin for static files; default the
  origin of ``STATIC_URL`` when that is absolute or scheme-relative (a host
  that serves its static files from another origin with CORS, as PhaseSix
  does).
- ``TABLE_MEDIA_ORIGIN``: the same for uploads; default the origin of
  ``MEDIA_URL``.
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

from taflor_server import bundled
from taflor_server.client_ip import client_ip
from taflor_server.installs.policy import policy as install_policy
from taflor_server.installs.validate import TIER_IFRAME, TIER_MODULE, tier_of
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
    mode = getattr(settings, "TABLE_CSP", "enforce")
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


def url_origin(url, scheme=None):
    """The origin of an absolute URL (``https://host[:port]``), else None. A
    scheme-relative URL (``//host/path``) gets ``scheme``, the page's, and
    has no origin without one."""
    parts = urlsplit(url or "")
    if not parts.scheme and parts.netloc and url.startswith("//"):
        parts = parts._replace(scheme=scheme or "")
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


def static_origin(scheme="https"):
    """The static files' origin when it isn't the page's: ``TABLE_STATIC_ORIGIN``,
    else the origin of ``STATIC_URL`` (``scheme`` for a scheme-relative one);
    None for a path."""
    return getattr(settings, "TABLE_STATIC_ORIGIN", None) or url_origin(
        settings.STATIC_URL, scheme
    )


def media_origin(scheme="https"):
    """The same for uploads, from ``TABLE_MEDIA_ORIGIN`` and ``MEDIA_URL``."""
    return getattr(settings, "TABLE_MEDIA_ORIGIN", None) or url_origin(
        settings.MEDIA_URL, scheme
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


# -- plugin origins (§7.3 csp, §10.9) -----------------------------------------------

#: The directives a plugin's manifest ``csp`` may add to, and the tiers (§10.4)
#: that may: frames' sheet origins from T2 up, the rest from module code only.
PLUGIN_DIRECTIVES = {
    "frame-src": (TIER_IFRAME, TIER_MODULE),
    "connect-src": (TIER_MODULE,),
    "img-src": (TIER_MODULE,),
    "media-src": (TIER_MODULE,),
    "font-src": (TIER_MODULE,),
}
#: A plugin origin as it may go into the header: scheme, host, optional port.
#: Installs check origins against the manifest schema already. This keeps a
#: stray ``;``, quote or space out of the header whatever the source.
_PLUGIN_ORIGIN = re.compile(
    r"https?://(?:[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?|\[[0-9A-Fa-f:.]+\])"
    r"(?::\d{1,5})?"
)


def _bundled_tiers():
    """``{id: tier}`` of the bundled plugins that declare ``csp``, from their
    files (§10.4), once per bundle."""

    def compute():
        return {
            plugin.id: tier_of(
                plugin.manifest,
                [path for path, _ in bundled.source_files(plugin.folder)],
            )
            for plugin in bundled.plugins()
            if plugin.manifest.get("csp")
        }

    return bundled.derived("csp-tiers", compute)


def _declaring(lock):
    """``(manifest, tier)`` of the plugins of ``lock`` that declare ``csp``."""
    if lock.members is None:
        members = [(plugin.id, plugin.manifest, None) for plugin in bundled.plugins()]
    else:
        members = [
            (member.id, member.manifest, None if member.bundled else member.tier)
            for member in lock.members
        ]
    for plugin_id, manifest, tier in members:
        if manifest.get("csp"):
            yield manifest, tier or _bundled_tiers().get(plugin_id)


def plugin_sources(lock):
    """The origins the plugins of a game's ``lock`` (``locks.resolve``) add to
    its tables' policy: ``{directive: [origins]}``, only in the directives
    their tier may add to (``PLUGIN_DIRECTIVES``). Empty when the install
    policy says ``plugin_csp = "deny"``. The policy is read only when a plugin
    declares origins, so a game without them costs no query."""
    found = {}
    for manifest, tier in _declaring(lock):
        for directive, origins in manifest["csp"].items():
            if tier not in PLUGIN_DIRECTIVES.get(directive, ()):
                continue
            found.setdefault(directive, []).extend(
                origin
                for origin in origins
                if isinstance(origin, str) and _PLUGIN_ORIGIN.fullmatch(origin)
            )
    if not any(found.values()) or install_policy().plugin_csp == "deny":
        return {}
    return {directive: _sources(*origins) for directive, origins in found.items()}


def table_policy(request, frame_sources=(), plugin_sources=None):
    """The §10.9 baseline for a table page of ``request``.

    ``frame_sources`` are the sheet origins of the host (``'self'`` for sheets
    on the table's own host), ``plugin_sources`` the origins of the game's
    plugins (``plugin_sources``). ``connect-src`` also names the media origin:
    the client fetches 3D props from there.
    """
    static, media = static_origin(request.scheme), media_origin(request.scheme)
    socket = websocket_url(request, "")
    plugins = plugin_sources or {}
    return {
        "default-src": [CSP.SELF],
        "script-src": _sources(CSP.SELF, static, CSP.NONCE),
        "style-src": _sources(CSP.SELF, static, CSP.UNSAFE_INLINE),
        "img-src": _sources(
            CSP.SELF, static, media, "data:", "blob:", *plugins.get("img-src", ())
        ),
        "media-src": _sources(CSP.SELF, media, "blob:", *plugins.get("media-src", ())),
        "font-src": _sources(CSP.SELF, static, *plugins.get("font-src", ())),
        # blob: three.js fetches the blob: URLs it makes of 3D models (dice, props).
        "connect-src": _sources(
            CSP.SELF, socket, static, media, "blob:", *plugins.get("connect-src", ())
        ),
        "frame-src": _sources(
            *_frame_sources(
                [frames_origin(request), *frame_sources, *plugins.get("frame-src", ())]
            )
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
    the response, the sheet origins its page frames, and ``csp_plugin_lock``,
    the game's resolved lock, whose plugins' origins join
    (``plugin_sources``). A header that is already there stays."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        name = header()
        if name is not None and name not in response:
            lock = getattr(response, "csp_plugin_lock", None)
            policy = table_policy(
                request,
                getattr(response, "csp_frame_sources", ()),
                plugin_sources(lock) if lock is not None else None,
            )
            # str(): build_policy drops a lazy nonce that nobody has read yet.
            nonce = str(request_nonce(request))
            response.headers[str(name)] = build_policy(policy, nonce)
            # The page's policy is all of it: Django's CSP middleware adds no
            # site policy next to it, which would block or report the table.
            response._csp_config = response._csp_ro_config = {}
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
