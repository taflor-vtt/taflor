"""Login rate limits (SPEC §4.2): wrong passwords per client address and per
username, counted in the cache as ``taflor_server.csp`` counts its reports.

After ``FAILURES`` wrong passwords within ``WINDOW_SECONDS`` from one address,
or for one username from anywhere, the next tries are refused without looking
at the password until the window ends. The window starts at the first wrong
password. Without ``REDIS_URL`` the cache is per process, which is what the
one-worker instance has anyway (SPEC §2.2).

Behind a proxy (``TABLE_BEHIND_PROXY``) a request that doesn't come from an
address ``TABLE_TRUSTED_PROXIES`` names has the proxy's address, the same for
every browser (the setting is unset, or names the wrong gateway). A
per-address limit would then lock everyone out after anyone's wrong
passwords, so only the per-username limit counts for such a request.
"""

import hashlib
import ipaddress

from django.conf import settings
from django.core.cache import cache

from taflor_server.client_ip import client_ip, trusted_networks

#: Wrong passwords per address or username in one window; the next is refused.
FAILURES = 9
WINDOW_SECONDS = 15 * 60


def address_tells_client_apart(request):
    """Whether ``client_ip(request)`` names the browser: not behind a proxy,
    or the request came from a proxy ``TABLE_TRUSTED_PROXIES`` names, which
    passed the browser's address on."""
    if getattr(settings, "SECURE_PROXY_SSL_HEADER", None) is None:
        return True
    try:
        remote = ipaddress.ip_address(request.META.get("REMOTE_ADDR", "").strip())
    except ValueError:
        return False
    remote = getattr(remote, "ipv4_mapped", None) or remote
    return any(remote in network for network in trusted_networks())


def _keys(request, username_key):
    keys = []
    if address_tells_client_apart(request):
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
