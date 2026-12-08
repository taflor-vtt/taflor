"""The OpenID Connect relying party of the ``oidc:<name>`` methods (SPEC §4.2, OD-26).

The authorization code flow with PKCE (``S256``), ``state`` and ``nonce``:

1. ``begin`` reads the provider's discovery document, keeps a flow (``state``, ``nonce``, the
   PKCE verifier, where to go afterwards, the invite, the user who connects a login) and returns
   the URL of the provider's authorization endpoint.
2. The provider sends the browser back to the callback with ``code`` and ``state``. ``finish``
   takes the flow out (a flow works once), trades the code for tokens at the token endpoint and
   checks the ID token: its signature against the provider's keys (JWKS), and ``iss``, ``aud``,
   ``azp``, ``exp``, ``iat`` and ``nonce``. It returns the token's claims.

A flow waits in the cache for at most ``FLOW_SECONDS``, under the browser's cookie
``taflor_oidc`` (a random value, bound to ``auth/``) and its ``state``, not in the session: a
visitor who opens the start page without cookies leaves no session row behind. With
``REDIS_URL`` the cache is shared by every process, without it the instance has one.

authlib makes the PKCE challenge and the random values, joserfc (authlib's JOSE library) checks
the signature, so Taflor has no crypto of its own. Every request to the provider goes through
``installs.fetch``: https, public addresses only, a pinned connection, capped bodies. A
provider on a private network is not reachable. The discovery document and the keys stay in the
cache for an hour, and an unknown key id fetches the keys again once, for a provider that
rotated them. A discovery that failed is not tried again for ``FAILED_SECONDS``, so the start
page doesn't hold a worker for every visitor while a provider is down.

What goes wrong is an ``OidcError`` with a text for the person logging in and a ``reason`` for
the log, which names no token or code. ``counts`` says whether it counts as a failed login for
the rate limit (``limits``): a wrong code or token does, a provider that can't be reached
doesn't.
"""

import base64
import hashlib
import json
import time
from urllib.parse import quote, urlencode

from authlib.common.security import generate_token
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from django.conf import settings
from django.core.cache import cache
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_variables
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from taflor_server.installs import fetch

#: The cookie that binds the flows to the browser, and the path it is sent to.
COOKIE = "taflor_oidc"
COOKIE_PATH = "/auth/"
#: A flow waits this long for its callback.
FLOW_SECONDS = 10 * 60
CACHE_SECONDS = 60 * 60
#: A discovery that failed waits this long before the next try.
FAILED_SECONDS = 30
MAX_DOCUMENT_BYTES = 256 * 1024
#: The ID token's signature algorithms Taflor accepts: asymmetric ones only, never ``none``.
ALGORITHMS = (
    "RS256",
    "RS384",
    "RS512",
    "PS256",
    "PS384",
    "PS512",
    "ES256",
    "ES384",
    "ES512",
    "EdDSA",
)
#: How far the clocks of Taflor and the provider may differ.
LEEWAY_SECONDS = 60
MAX_SUBJECT = 255


class OidcError(Exception):
    """``message`` for the person, ``reason`` for the log."""

    def __init__(self, message, *, reason, counts=True):
        super().__init__(reason)
        self.message = message
        self.reason = reason
        self.counts = counts


def _unreachable(provider, reason):
    error = OidcError(
        _("%(provider)s can't be reached at the moment. Try again later.")
        % {"provider": provider.label},
        reason=reason,
        counts=False,
    )
    error.unreachable = True
    return error


def _misconfigured(provider, reason):
    return OidcError(
        _("%(provider)s isn't set up correctly. Please tell the instance's admin.")
        % {"provider": provider.label},
        reason=reason,
        counts=False,
    )


def _cache_key(kind, issuer):
    return f"taflor:oidc:{kind}:{hashlib.sha256(issuer.encode()).hexdigest()}"


def discovery(provider):
    """The provider's discovery document (OpenID Connect Discovery 1.0), cached. Its ``issuer``
    must be exactly the configured one, and it must name the endpoints the flow needs. A failure
    is kept for ``FAILED_SECONDS`` and raised again meanwhile without a request."""
    key = _cache_key("discovery", provider.issuer)
    document = cache.get(key)
    if document is not None:
        return document
    failed_key = _cache_key("discovery-failed", provider.issuer)
    failed = cache.get(failed_key)
    if failed is not None:
        unreachable, reason = failed
        maker = _unreachable if unreachable else _misconfigured
        raise maker(
            provider, f"{reason} (kept from a try in the last {FAILED_SECONDS} s)"
        )
    try:
        document = _discover(provider)
    except OidcError as error:
        cache.set(
            failed_key,
            (getattr(error, "unreachable", False), error.reason),
            FAILED_SECONDS,
        )
        raise
    cache.set(key, document, CACHE_SECONDS)
    return document


def _discover(provider):
    try:
        document = fetch.fetch_json(
            provider.discovery_url, max_bytes=MAX_DOCUMENT_BYTES
        )
    except fetch.FetchError as error:
        raise _unreachable(provider, f"discovery failed: {error}") from None
    if not isinstance(document, dict):
        raise _misconfigured(provider, "the discovery document is no JSON object")
    if document.get("issuer") != provider.issuer:
        raise _misconfigured(
            provider,
            f"the discovery document names the issuer {str(document.get('issuer'))[:200]!r}, "
            f"not {provider.issuer!r}",
        )
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        value = document.get(field)
        if not isinstance(value, str) or not value.startswith("https://"):
            raise _misconfigured(
                provider, f"the discovery document names no https {field}"
            )
    return document


def _keys(provider, document, *, refresh=False):
    """The provider's keys (JWKS). Only a set that imports goes into the cache."""
    key = _cache_key("jwks", provider.issuer)
    data = None if refresh else cache.get(key)
    if data is not None:
        return KeySet.import_key_set(data)
    try:
        data = fetch.fetch_json(document["jwks_uri"], max_bytes=MAX_DOCUMENT_BYTES)
    except fetch.FetchError as error:
        raise _unreachable(provider, f"the keys can't be fetched: {error}") from None
    try:
        keys = KeySet.import_key_set(data)
    except (JoseError, TypeError, ValueError, KeyError, AttributeError) as error:
        raise _misconfigured(
            provider, f"the keys can't be read: {type(error).__name__}"
        ) from None
    cache.set(key, data, CACHE_SECONDS)
    return keys


def browser_id(request):
    """The value of the browser's flow cookie, or a new one for ``set_cookie``."""
    value = request.COOKIES.get(COOKIE)
    if isinstance(value, str) and 32 <= len(value) <= 64 and value.isalnum():
        return value
    return generate_token(48)


def set_cookie(response, value):
    response.set_cookie(
        COOKIE,
        value,
        max_age=FLOW_SECONDS,
        path=COOKIE_PATH,
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        # Lax: the browser sends it when the provider redirects back with a top-level GET.
        samesite="Lax",
    )


def _flow_key(browser, state):
    digest = hashlib.sha256(f"{browser}\0{state}".encode()).hexdigest()
    return f"taflor:oidc:flow:{digest}"


def begin(request, provider, *, redirect_uri, next="", invite=None, connect=None):
    """Keep a new flow and return ``(url, browser)``: the provider's authorization URL and the
    value the view sets as the flow cookie (``set_cookie``). ``invite`` is the id of the invite
    the login follows, ``connect`` the id of the logged-in user who connects this login."""
    document = discovery(provider)
    state = generate_token(32)
    nonce = generate_token(32)
    verifier = generate_token(64)
    browser = browser_id(request)
    cache.set(
        _flow_key(browser, state),
        {
            "provider": provider.name,
            "nonce": nonce,
            "verifier": verifier,
            "redirect_uri": redirect_uri,
            "next": next,
            "invite": invite,
            "connect": connect,
        },
        FLOW_SECONDS,
    )
    query = {
        "response_type": "code",
        "client_id": provider.client_id,
        "redirect_uri": redirect_uri,
        "scope": " ".join(provider.scopes),
        "state": state,
        "nonce": nonce,
        "code_challenge": create_s256_code_challenge(verifier),
        "code_challenge_method": "S256",
    }
    if connect is not None:
        # The person logs in at the provider again, so a session someone else planted there
        # (a login CSRF at the provider) can't end up linked to this account.
        query["prompt"] = "login"
    endpoint = document["authorization_endpoint"]
    return f"{endpoint}{'&' if '?' in endpoint else '?'}{urlencode(query)}", browser


def _expired(reason):
    return OidcError(
        _("This login expired or was already used. Please start again."),
        reason=reason,
    )


def take_flow(request, provider, state):
    """The flow ``state`` names in this browser, taken out so it works once: of two requests
    with it, only the one whose delete removed it goes on. ``OidcError`` when there is none for
    this provider (expired, used, or started in another browser)."""
    browser = request.COOKIES.get(COOKIE)
    if not isinstance(state, str) or not state or not browser:
        raise _expired("no state or no flow cookie")
    key = _flow_key(browser, state)
    flow = cache.get(key)
    if flow is None or not cache.delete(key):
        raise _expired("no flow for this state in this browser")
    if flow["provider"] != provider.name:
        raise _expired(f"the flow belongs to the provider {flow['provider']}")
    return flow


@sensitive_variables("pair", "secret_headers", "form", "code", "answer")
def _token_response(provider, document, flow, code):
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": flow["redirect_uri"],
        "code_verifier": flow["verifier"],
        "client_id": provider.client_id,
    }
    secret_headers = {}
    if provider.client_secret:
        # client_secret_basic (RFC 6749 §2.3.1): both parts form-encoded first.
        pair = f"{quote(provider.client_id, safe='')}:{quote(provider.client_secret, safe='')}"
        secret_headers["Authorization"] = (
            "Basic " + base64.b64encode(pair.encode()).decode()
        )
    try:
        answer = fetch.fetch_json(
            document["token_endpoint"],
            max_bytes=MAX_DOCUMENT_BYTES,
            form=form,
            headers={"Accept": "application/json"},
            secret_headers=secret_headers,
        )
    except fetch.FetchError as error:
        if error.status is not None and 400 <= error.status < 500:
            # The provider refused the code: a used, stolen or made-up one, or a client the
            # provider doesn't know.
            raise OidcError(
                _("%(provider)s didn't accept this login. Please start again.")
                % {"provider": provider.label},
                reason=f"the token endpoint answered {error.status}",
            ) from None
        raise _unreachable(provider, f"the token endpoint failed: {error}") from None
    if not isinstance(answer, dict) or not isinstance(answer.get("id_token"), str):
        raise OidcError(
            _("%(provider)s sent no ID token.") % {"provider": provider.label},
            reason="the token endpoint sent no id_token",
        )
    return answer["id_token"]


def _invalid(provider, reason):
    return OidcError(
        _("The answer of %(provider)s didn't pass Taflor's checks.")
        % {"provider": provider.label},
        reason=f"ID token: {reason}",
    )


def _key_id(token):
    """The ``kid`` of the token's header, read only to pick the key; None without one."""
    try:
        header = token.split(".", 1)[0]
        data = json.loads(base64.urlsafe_b64decode(header + "=" * (-len(header) % 4)))
    except (ValueError, UnicodeDecodeError):
        return None
    kid = data.get("kid") if isinstance(data, dict) else None
    return kid if isinstance(kid, str) else None


def check_id_token(provider, document, token, nonce, *, now=None):
    """The claims of the ID token ``token`` once its signature and claims pass (OpenID Connect
    Core §3.1.3.7), else ``OidcError``."""
    keys = _keys(provider, document)
    kid = _key_id(token)
    if kid is not None and kid not in {key.kid for key in keys.keys}:
        # A key id Taflor doesn't know: the provider may have rotated its keys.
        keys = _keys(provider, document, refresh=True)
    try:
        decoded = jwt.decode(token, keys, algorithms=ALGORITHMS)
    except (JoseError, TypeError, ValueError) as error:
        raise _invalid(
            provider, f"the signature doesn't check out ({type(error).__name__})"
        ) from None
    claims = decoded.claims
    now = time.time() if now is None else now
    audience = claims.get("aud")
    audiences = [audience] if isinstance(audience, str) else audience
    subject = claims.get("sub")
    for wrong, reason in (
        (claims.get("iss") != provider.issuer, "another issuer"),
        (
            not isinstance(audiences, list) or provider.client_id not in audiences,
            "for another audience",
        ),
        (
            (len(audiences) > 1 and claims.get("azp") != provider.client_id)
            or ("azp" in claims and claims["azp"] != provider.client_id),
            "for another authorized party",
        ),
        (
            not _time(claims.get("exp")) or claims["exp"] + LEEWAY_SECONDS < now,
            "expired",
        ),
        (
            not _time(claims.get("iat")) or claims["iat"] - LEEWAY_SECONDS > now,
            "issued in the future",
        ),
        (claims.get("nonce") != nonce, "another nonce"),
        (
            not isinstance(subject, str) or not subject or len(subject) > MAX_SUBJECT,
            "no usable sub",
        ),
    ):
        if wrong:
            raise _invalid(provider, reason)
    return claims


def _time(value):
    """Whether ``value`` is a time in seconds: a number, not a bool."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def finish(request, provider, params):
    """``(claims, flow)`` of a callback with the query ``params``: the flow it belongs to, the
    code traded for an ID token, the token checked. ``OidcError`` otherwise."""
    flow = take_flow(request, provider, params.get("state"))
    if params.get("error"):
        # The person said no at the provider, or the provider refused the request.
        raise OidcError(
            _("%(provider)s didn't log you in.") % {"provider": provider.label},
            reason=f"the provider answered error={str(params.get('error'))[:60]!r}",
            counts=False,
        )
    code = params.get("code")
    if not isinstance(code, str) or not code or len(code) > 2048:
        raise _expired("no usable code")
    document = discovery(provider)
    token = _token_response(provider, document, flow, code)
    return check_id_token(provider, document, token, flow["nonce"]), flow
