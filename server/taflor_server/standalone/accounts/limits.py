"""Login rate limits (SPEC §4.2): wrong passwords per client address and per
username, counted in the cache as ``taflor_server.csp`` counts its reports.

After ``FAILURES`` wrong passwords within ``WINDOW_SECONDS`` from one address,
or for one username from anywhere, the next tries are refused without looking
at the password until the window ends. The window starts at the first wrong
password. Without ``REDIS_URL`` the cache is per process, which is what the
one-worker instance has anyway (SPEC §2.2).

Behind a proxy (``TABLE_BEHIND_PROXY``) without ``TABLE_TRUSTED_PROXIES`` every
browser has the proxy's address, so a per-address limit would lock everyone
out after anyone's wrong passwords: then only the per-username limit counts.
"""

import hashlib

from django.conf import settings
from django.core.cache import cache

from taflor_server.client_ip import client_ip, trusted_networks

#: Wrong passwords per address or username in one window; the next is refused.
FAILURES = 9
WINDOW_SECONDS = 15 * 60


def addresses_tell_clients_apart():
    """Whether ``client_ip`` names the browser: not behind a proxy, or behind
    one whose address ``TABLE_TRUSTED_PROXIES`` names."""
    behind_proxy = getattr(settings, "SECURE_PROXY_SSL_HEADER", None) is not None
    return not behind_proxy or bool(trusted_networks())


def _keys(request, username_key):
    keys = []
    if addresses_tell_clients_apart():
        keys.append(f"taflor-login:ip:{client_ip(request)}")
    if username_key:
        # Hashed: a username may hold characters a cache key must not.
        digest = hashlib.sha256(username_key.encode()).hexdigest()
        keys.append(f"taflor-login:name:{digest}")
    return keys


def blocked(request, username_key):
    """Whether a login from ``request`` for ``username_key`` (a name that
    tells the account apart, see the backends) has to wait."""
    counts = cache.get_many(_keys(request, username_key))
    return any(count >= FAILURES for count in counts.values())


def failed(request, username_key):
    """Count a wrong password from ``request`` for ``username_key``."""
    for key in _keys(request, username_key):
        cache.add(key, 0, timeout=WINDOW_SECONDS)
        try:
            cache.incr(key)
        except ValueError:  # expired between add and incr
            cache.set(key, 1, timeout=WINDOW_SECONDS)
