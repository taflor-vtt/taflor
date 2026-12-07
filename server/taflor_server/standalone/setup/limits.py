"""Wrong setup tokens (SPEC §2.4), counted in the cache as ``accounts.limits`` counts wrong
passwords.

After ``FAILURES`` wrong tokens within ``WINDOW_SECONDS`` from one client address, the wizard
answers further wrong tokens with 429 until the window ends. Behind a proxy that doesn't pass
the browser's address on (``accounts.limits.address_tells_client_apart``), all requests share
one count. The right token passes even then: a token has 256 random bits, so the limit only
keeps the log readable, and a full count mustn't lock the operator out.
"""

from django.core.cache import cache

from taflor_server.client_ip import client_ip
from taflor_server.standalone.accounts.limits import address_tells_client_apart

FAILURES = 10
WINDOW_SECONDS = 15 * 60


def _key(request):
    if address_tells_client_apart(request):
        return f"taflor-setup-token:ip:{client_ip(request)}"
    return "taflor-setup-token:shared"


def blocked(request):
    return (cache.get(_key(request)) or 0) >= FAILURES


def failed(request):
    key = _key(request)
    cache.add(key, 0, timeout=WINDOW_SECONDS)
    try:
        cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, timeout=WINDOW_SECONDS)


def succeeded(request):
    cache.delete(_key(request))
