"""An OpenID Connect provider in the test process, for the tests of the OIDC login (SPEC §4.2).
No test touches the network.

``FakeIdP(test)`` replaces the fetcher's network seams (``installs.fetch.resolve`` and
``_open``) until the test ends, so the relying party fetches through the real fetcher: the
discovery document, the keys (JWKS) and the token endpoint. It answers like a provider that
follows OpenID Connect Core and RFC 7636:

- ``authorize(url, …)`` stands in for the browser at the provider. It checks the authorization
  request (``response_type``, the client, a registered redirect URI, an S256 challenge) and
  returns the callback's query: ``code`` and ``state``, or ``error`` when the person says no.
  ``subject`` and ``claims`` say who logs in.
- The token endpoint trades a code once, checks the PKCE verifier, the redirect URI and the
  client (``client_secret_basic`` for a confidential client, none for a public one), and
  answers with an RS256 ID token that carries the request's ``nonce``.

A test changes what it does through its attributes and methods:

- ``claims``: added to every ID token, or replacing its claims (``{"aud": "other"}``);
- ``sign_with``: another key signs, which the provider's JWKS doesn't have;
- ``rotate()``: a new signing key, the old one kept in the JWKS or not;
- ``fail(path, status)``: an endpoint (``"discovery"``, ``"jwks"`` or ``"token"``) answers
  ``status``;
- ``discovery_extra``: fields that replace the discovery document's;
- ``hits(path)``: how many requests an endpoint had.

Example::

    idp = FakeIdP(self, client_id="taflor")
    login = self.client.get("/auth/oidc:example/start/")
    answer = self.client.get(
        "/auth/oidc:example/callback/",
        idp.authorize(login["Location"], subject="u-1", claims={"name": "Mira"}),
    )
"""

import base64
import hashlib
import ipaddress
import json
import secrets
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey

from taflor_server.tests.fakeweb import DEFAULT_ADDRESS, FakeResponse

ISSUER = "https://id.example.org"
PATHS = {
    "discovery": "/.well-known/openid-configuration",
    "jwks": "/jwks",
    "token": "/token",
    "authorize": "/authorize",
}


def rsa_key(kid):
    return RSAKey.generate_key(2048, parameters={"kid": kid})


class FakeIdP:
    def __init__(
        self,
        test,
        *,
        issuer=ISSUER,
        client_id="taflor",
        client_secret="",
        redirect_uris=None,
    ):
        self.issuer = issuer
        self.client_id = client_id
        self.client_secret = client_secret
        #: The registered redirect URIs: None takes any.
        self.redirect_uris = redirect_uris
        self.key = rsa_key("key-1")
        self.old_keys = []
        self.sign_with = None
        self.subject = "user-1"
        self.claims = {}
        self.discovery_extra = {}
        self.failing = {}
        #: Every request: (method, url, headers, form).
        self.requests = []
        self._codes = {}
        self._rotations = 1
        test.addCleanup(patch.stopall)
        patch("taflor_server.installs.fetch.resolve", self.resolve).start()
        patch("taflor_server.installs.fetch._open", self.open).start()

    # --- what tests change -------------------------------------------------------------------

    def rotate(self, *, keep_old=False):
        """Sign with a new key from now on. ``keep_old`` keeps the old one in the JWKS."""
        if keep_old:
            self.old_keys.append(self.key)
        self._rotations += 1
        self.key = rsa_key(f"key-{self._rotations}")

    def fail(self, path, status=503):
        """Let the endpoint ``path`` answer ``status`` (None: answer again)."""
        if status is None:
            self.failing.pop(path, None)
        else:
            self.failing[path] = status

    def url(self, path):
        return self.issuer.rstrip("/") + PATHS[path]

    def hits(self, path):
        return sum(1 for request in self.requests if request[1] == self.url(path))

    # --- the network -------------------------------------------------------------------------

    def resolve(self, host, port):
        return [ipaddress.ip_address(DEFAULT_ADDRESS)]

    def open(self, target, headers, deadline, method="GET", body=None):
        form = {k: v[0] for k, v in parse_qs((body or b"").decode()).items()}
        self.requests.append((method, target.url, dict(headers), form))
        for path, status in self.failing.items():
            if target.url == self.url(path):
                return FakeResponse({"error": "temporarily_unavailable"}, status=status)
        if method == "GET" and target.url == self.url("discovery"):
            return FakeResponse(self.discovery())
        if method == "GET" and target.url == self.url("jwks"):
            keys = [self.key, *self.old_keys]
            return FakeResponse(KeySet(keys).as_dict(private=False))
        if method == "POST" and target.url == self.url("token"):
            return self.token(headers, form)
        return FakeResponse(b"not found", status=404)

    def discovery(self):
        return {
            "issuer": self.issuer,
            "authorization_endpoint": self.url("authorize"),
            "token_endpoint": self.url("token"),
            "jwks_uri": self.url("jwks"),
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": (
                ["client_secret_basic"] if self.client_secret else ["none"]
            ),
            **self.discovery_extra,
        }

    # --- the browser at the provider ---------------------------------------------------------

    def authorize(self, url, *, subject=None, claims=None, deny=False):
        """The callback's query for the authorization request ``url``: a code for ``subject``
        (default ``self.subject``) with ``claims`` in its ID token, or ``access_denied``."""
        parts = urlsplit(url)
        assert f"{parts.scheme}://{parts.netloc}{parts.path}" == self.url(
            "authorize"
        ), url
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        assert query.get("response_type") == "code", query
        assert query.get("client_id") == self.client_id, query
        assert query.get("code_challenge_method") == "S256", query
        assert query.get("code_challenge") and query.get("state"), query
        assert "openid" in query.get("scope", "").split(), query
        if self.redirect_uris is not None:
            assert query.get("redirect_uri") in self.redirect_uris, query
        if deny:
            return {"error": "access_denied", "state": query["state"]}
        code = secrets.token_urlsafe(16)
        self._codes[code] = (query, subject or self.subject, claims or {})
        return {"code": code, "state": query["state"]}

    # --- the token endpoint ------------------------------------------------------------------

    def token(self, headers, form):
        asked = self._codes.pop(form.get("code"), None)
        if asked is None:
            return FakeResponse({"error": "invalid_grant"}, status=400)
        query, subject, claims = asked
        challenge = (
            base64.urlsafe_b64encode(
                hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            )
            .rstrip(b"=")
            .decode()
        )
        if (
            form.get("grant_type") != "authorization_code"
            or form.get("client_id") != self.client_id
            or form.get("redirect_uri") != query["redirect_uri"]
            or query.get("code_challenge") != challenge
        ):
            return FakeResponse({"error": "invalid_grant"}, status=400)
        if not self._client_ok(headers):
            return FakeResponse({"error": "invalid_client"}, status=401)
        return FakeResponse(
            {
                "access_token": secrets.token_urlsafe(16),
                "token_type": "Bearer",
                "expires_in": 300,
                "id_token": self.id_token(
                    nonce=query.get("nonce"), sub=subject, **claims
                ),
            }
        )

    def _client_ok(self, headers):
        sent = headers.get("Authorization")
        if not self.client_secret:
            return sent is None
        pair = f"{self.client_id}:{self.client_secret}".encode()
        return sent == "Basic " + base64.b64encode(pair).decode()

    def id_token(self, nonce=None, **claims):
        """A signed ID token: the standard claims, then ``claims`` of the code, then
        ``self.claims``. A claim set to None is left out."""
        now = int(time.time())
        body = {
            "iss": self.issuer,
            "sub": self.subject,
            "aud": self.client_id,
            "exp": now + 300,
            "iat": now,
            "nonce": nonce,
            **claims,
            **self.claims,
        }
        body = {key: value for key, value in body.items() if value is not None}
        key = self.sign_with or self.key
        return jwt.encode({"alg": "RS256", "kid": key.kid}, body, key)


def unsigned_token(claims):
    """An ID token with ``alg: none``, which no relying party may accept."""

    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none'})}.{part(claims)}."
