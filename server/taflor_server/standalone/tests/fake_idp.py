"""A small OpenID Connect provider for the OIDC login's tests: no test touches the network.

``FakeIdP`` replaces the fetcher's network seams (``installs.fetch.resolve`` and ``_open``)
while it runs, so the relying party fetches through the real fetcher: discovery, keys and the
token endpoint, which checks the code, the PKCE verifier, the redirect URI and the client. Its
ID tokens are RS256, signed with a key of its own. ``authorize`` stands in for the browser at the
provider: it reads the authorization URL and returns the callback's query.

Tests change what it does through its attributes: ``claims`` adds to or replaces an ID token's
claims, ``token_status`` makes the token endpoint fail, ``sign_with`` signs with another key.
"""

import base64
import hashlib
import json
import secrets
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from joserfc import jwt
from joserfc.jwk import RSAKey

from taflor_server.tests.fakeweb import DEFAULT_ADDRESS, FakeResponse

ISSUER = "https://id.example.org"


def rsa_key(kid):
    return RSAKey.generate_key(2048, parameters={"kid": kid})


class FakeIdP:
    def __init__(self, test, *, issuer=ISSUER, client_id="taflor", client_secret=""):
        self.issuer = issuer
        self.client_id = client_id
        self.client_secret = client_secret
        self.key = rsa_key("key-1")
        self.sign_with = None
        self.subject = "user-1"
        self.claims = {}
        self.token_status = 200
        #: Every request: (method, url, headers, form).
        self.requests = []
        self._codes = {}
        test.addCleanup(patch.stopall)
        patch("taflor_server.installs.fetch.resolve", self.resolve).start()
        patch("taflor_server.installs.fetch._open", self.open).start()

    # --- the network -----------------------------------------------------------------------

    def resolve(self, host, port):
        import ipaddress

        return [ipaddress.ip_address(DEFAULT_ADDRESS)]

    def open(self, target, headers, deadline, method="GET", body=None):
        form = {k: v[0] for k, v in parse_qs((body or b"").decode()).items()}
        self.requests.append((method, target.url, dict(headers), form))
        base = self.issuer.rstrip("/")
        if method == "GET" and target.url == f"{base}/.well-known/openid-configuration":
            return FakeResponse(self.discovery())
        if method == "GET" and target.url == f"{base}/jwks":
            return FakeResponse({"keys": [self.key.as_dict(private=False)]})
        if method == "POST" and target.url == f"{base}/token":
            return self.token(headers, form)
        return FakeResponse(b"not found", status=404)

    def discovery(self):
        base = self.issuer.rstrip("/")
        return {
            "issuer": self.issuer,
            "authorization_endpoint": f"{base}/authorize",
            "token_endpoint": f"{base}/token",
            "jwks_uri": f"{base}/jwks",
            "response_types_supported": ["code"],
            "subject_types_supported": ["public"],
            "id_token_signing_alg_values_supported": ["RS256"],
            "code_challenge_methods_supported": ["S256"],
        }

    # --- the browser at the provider ---------------------------------------------------------

    def authorize(self, url):
        """The callback's query for the authorization ``url``: a code for this request."""
        parts = urlsplit(url)
        assert f"{parts.scheme}://{parts.netloc}{parts.path}" == (
            f"{self.issuer.rstrip('/')}/authorize"
        ), url
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        code = secrets.token_urlsafe(16)
        self._codes[code] = query
        return {"code": code, "state": query["state"]}

    # --- the token endpoint ------------------------------------------------------------------

    def token(self, headers, form):
        if self.token_status != 200:
            return FakeResponse({"error": "invalid_grant"}, status=self.token_status)
        asked = self._codes.pop(form.get("code"), None)
        challenge = (
            base64.urlsafe_b64encode(
                hashlib.sha256(form.get("code_verifier", "").encode()).digest()
            )
            .rstrip(b"=")
            .decode()
        )
        if (
            asked is None
            or form.get("grant_type") != "authorization_code"
            or form.get("client_id") != self.client_id
            or form.get("redirect_uri") != asked["redirect_uri"]
            or asked.get("code_challenge_method") != "S256"
            or asked.get("code_challenge") != challenge
            or not self._client_ok(headers)
        ):
            return FakeResponse({"error": "invalid_grant"}, status=400)
        return FakeResponse(
            {
                "access_token": "access",
                "token_type": "Bearer",
                "id_token": self.id_token(nonce=asked.get("nonce")),
            }
        )

    def _client_ok(self, headers):
        sent = headers.get("Authorization")
        if not self.client_secret:
            return sent is None
        pair = f"{self.client_id}:{self.client_secret}".encode()
        return sent == "Basic " + base64.b64encode(pair).decode()

    def id_token(self, nonce=None, **claims):
        now = int(time.time())
        body = {
            "iss": self.issuer,
            "sub": self.subject,
            "aud": self.client_id,
            "exp": now + 300,
            "iat": now,
            "nonce": nonce,
            **self.claims,
            **claims,
        }
        body = {key: value for key, value in body.items() if value is not None}
        key = self.sign_with or self.key
        return jwt.encode({"alg": "RS256", "kid": key.kid}, body, key)


def unsigned_token(claims):
    """An ID token with ``alg: none``, which no relying party may accept."""

    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'none'})}.{part(claims)}."
