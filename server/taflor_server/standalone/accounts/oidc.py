"""The OpenID Connect relying party of the ``oidc:<name>`` methods (SPEC §4.2, OD-26).

The authorization code flow with PKCE (``S256``), ``state`` and ``nonce``:

1. ``begin`` reads the provider's discovery document, keeps a flow in the session (``state``,
   ``nonce``, the PKCE verifier, where to go afterwards, the invite) and returns the URL of the
   provider's authorization endpoint.
2. The provider sends the browser back to the callback with ``code`` and ``state``. ``finish``
   takes the flow out of the session (a flow works once), trades the code for tokens at the
   token endpoint and checks the ID token: its signature against the provider's keys (JWKS), and
   ``iss``, ``aud``, ``azp``, ``exp``, ``iat`` and ``nonce``. It returns the token's claims.

authlib makes the PKCE challenge and the random values, joserfc (authlib's JOSE library) checks
the signature, so Taflor has no crypto of its own. Every request to the provider goes through
``installs.fetch``: https, public addresses only, a pinned connection, capped bodies. A
provider on a private network is not reachable. The discovery document and the keys stay in the
cache for an hour, and an unknown key id fetches the keys again once, for a provider that
rotated them.

What goes wrong is an ``OidcError`` with a text for the person logging in. ``counts`` says
whether it counts as a failed login for the rate limit (``limits``): a wrong code or token does,
a provider that can't be reached doesn't.
"""

import base64
import hashlib
import json
import time
from urllib.parse import quote, urlencode

from authlib.common.security import generate_token
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from django.core.cache import cache
from django.utils.translation import gettext as _
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from taflor_server.installs import fetch

#: The session key of the flows in progress.
SESSION_KEY = "taflor_oidc"
#: At most this many flows wait in one session, each at most FLOW_SECONDS.
MAX_FLOWS = 5
FLOW_SECONDS = 10 * 60
CACHE_SECONDS = 60 * 60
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
    def __init__(self, message, *, counts=True):
        super().__init__(message)
        self.message = message
        self.counts = counts


def _unreachable(provider):
    return OidcError(
        _("%(provider)s can't be reached at the moment. Try again later.")
        % {"provider": provider.label},
        counts=False,
    )


def _cache_key(kind, issuer):
    return f"taflor:oidc:{kind}:{hashlib.sha256(issuer.encode()).hexdigest()}"


def discovery(provider):
    """The provider's discovery document (OpenID Connect Discovery 1.0), cached. Its ``issuer``
    must be exactly the configured one, and it must name the endpoints the flow needs."""
    key = _cache_key("discovery", provider.issuer)
    document = cache.get(key)
    if document is not None:
        return document
    try:
        document = fetch.fetch_json(
            provider.discovery_url, max_bytes=MAX_DOCUMENT_BYTES
        )
    except fetch.FetchError:
        raise _unreachable(provider) from None
    if not isinstance(document, dict) or document.get("issuer") != provider.issuer:
        raise OidcError(
            _("%(provider)s isn't set up correctly: its issuer doesn't match.")
            % {"provider": provider.label},
            counts=False,
        )
    for field in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        value = document.get(field)
        if not isinstance(value, str) or not value.startswith("https://"):
            raise OidcError(
                _("%(provider)s isn't set up correctly: it names no %(field)s.")
                % {"provider": provider.label, "field": field},
                counts=False,
            )
    cache.set(key, document, CACHE_SECONDS)
    return document


def _keys(provider, document, *, refresh=False):
    key = _cache_key("jwks", provider.issuer)
    keys = None if refresh else cache.get(key)
    if keys is None:
        try:
            keys = fetch.fetch_json(document["jwks_uri"], max_bytes=MAX_DOCUMENT_BYTES)
        except fetch.FetchError:
            raise _unreachable(provider) from None
        cache.set(key, keys, CACHE_SECONDS)
    try:
        return KeySet.import_key_set(keys)
    except (JoseError, TypeError, ValueError, KeyError):
        raise OidcError(
            _("%(provider)s sent keys Taflor can't read.")
            % {"provider": provider.label},
            counts=False,
        ) from None


def _flows(request):
    """The session's flows that haven't expired."""
    now = time.time()
    flows = request.session.get(SESSION_KEY) or {}
    return {
        state: flow
        for state, flow in flows.items()
        if isinstance(flow, dict) and now - flow.get("at", 0) < FLOW_SECONDS
    }


def begin(request, provider, *, redirect_uri, next="", invite=None):
    """Keep a new flow in the session and return the provider's authorization URL. ``invite``
    is the id of the invite the login follows."""
    document = discovery(provider)
    state = generate_token(32)
    nonce = generate_token(32)
    verifier = generate_token(64)
    flows = _flows(request)
    flows[state] = {
        "provider": provider.name,
        "nonce": nonce,
        "verifier": verifier,
        "redirect_uri": redirect_uri,
        "next": next,
        "invite": invite,
        "at": time.time(),
    }
    # The oldest flows go first when a session starts too many.
    request.session[SESSION_KEY] = dict(
        sorted(flows.items(), key=lambda item: item[1]["at"])[-MAX_FLOWS:]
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
    endpoint = document["authorization_endpoint"]
    return f"{endpoint}{'&' if '?' in endpoint else '?'}{urlencode(query)}"


def take_flow(request, provider, state):
    """The flow ``state`` names, taken out of the session so it works once. ``OidcError`` when
    the session has none for this provider (expired, used or never started here)."""
    flows = _flows(request)
    flow = flows.pop(state, None) if isinstance(state, str) else None
    request.session[SESSION_KEY] = flows
    if flow is None or flow["provider"] != provider.name:
        raise OidcError(
            _("This login expired or was already used. Please start again.")
        )
    return flow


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
            # The provider refused the code: a used, stolen or made-up one.
            raise OidcError(
                _("%(provider)s didn't accept this login. Please start again.")
                % {"provider": provider.label}
            ) from None
        raise _unreachable(provider) from None
    if not isinstance(answer, dict) or not isinstance(answer.get("id_token"), str):
        raise OidcError(
            _("%(provider)s sent no ID token.") % {"provider": provider.label}
        )
    return answer["id_token"]


def _invalid(provider):
    return OidcError(
        _("The answer of %(provider)s didn't pass Taflor's checks.")
        % {"provider": provider.label}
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
    except (JoseError, TypeError, ValueError):
        raise _invalid(provider) from None
    claims = decoded.claims
    now = time.time() if now is None else now
    audience = claims.get("aud")
    audiences = [audience] if isinstance(audience, str) else audience
    subject = claims.get("sub")
    expires = claims.get("exp")
    issued = claims.get("iat")
    if (
        claims.get("iss") != provider.issuer
        or not isinstance(audiences, list)
        or provider.client_id not in audiences
        or (len(audiences) > 1 and claims.get("azp") != provider.client_id)
        or ("azp" in claims and claims["azp"] != provider.client_id)
        or not isinstance(expires, int | float)
        or isinstance(expires, bool)
        or expires + LEEWAY_SECONDS < now
        or not isinstance(issued, int | float)
        or isinstance(issued, bool)
        or issued - LEEWAY_SECONDS > now
        or claims.get("nonce") != nonce
        or not isinstance(subject, str)
        or not subject
        or len(subject) > MAX_SUBJECT
    ):
        raise _invalid(provider)
    return claims


def finish(request, provider, params):
    """``(claims, flow)`` of a callback with the query ``params``: the flow it belongs to, the
    code traded for an ID token, the token checked. ``OidcError`` otherwise."""
    flow = take_flow(request, provider, params.get("state"))
    if params.get("error"):
        # The person said no at the provider, or the provider refused the request.
        raise OidcError(
            _("%(provider)s didn't log you in.") % {"provider": provider.label},
            counts=False,
        )
    code = params.get("code")
    if not isinstance(code, str) or not code or len(code) > 2048:
        raise OidcError(
            _("This login expired or was already used. Please start again.")
        )
    document = discovery(provider)
    token = _token_response(provider, document, flow, code)
    return check_id_token(provider, document, token, flow["nonce"]), flow
