"""The address of the client that sent a request, also behind reverse proxies.

``REMOTE_ADDR`` is the peer of the server: behind a reverse proxy that is the
proxy, for every browser. ``X-Forwarded-For`` names the hops before it, but
anyone can send that header, so it only counts when it comes from a proxy the
operator trusts.

Setting ``TABLE_TRUSTED_PROXIES``: the addresses (``127.0.0.1``, ``::1``) or
networks (``10.0.0.0/30``) of the reverse proxies in front of the server.
Empty (the default): no proxy is trusted, and the client is ``REMOTE_ADDR``.
Name only the proxies' own addresses, never a network that clients sit in
too: hops from trusted addresses are skipped, so a client inside a trusted
network could choose the address it is counted as. A bad entry stops the
start (``ImproperlyConfigured``, from the app's ``ready``).

IPv4-mapped IPv6 addresses (``::ffff:10.0.0.1``, what dual-stack servers
report as ``REMOTE_ADDR``) count as their IPv4 address.

With trusted proxies, ``client_ip`` walks ``X-Forwarded-For`` from the right
(the hop nearest the server) and returns the first address that is not a
trusted proxy. A proxy appends the address it got the request from, so
everything left of that is the client's own word and is not read.
"""

import ipaddress
from functools import lru_cache

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


@lru_cache(maxsize=8)
def _networks(proxies):
    networks = []
    for proxy in proxies:
        try:
            network = ipaddress.ip_network(str(proxy).strip(), strict=False)
        except ValueError as error:
            raise ImproperlyConfigured(
                f"TABLE_TRUSTED_PROXIES: {proxy!r} is no address or network."
            ) from error
        if isinstance(network, ipaddress.IPv6Network) and network.subnet_of(
            ipaddress.ip_network("::ffff:0:0/96")
        ):
            mapped = network.network_address.ipv4_mapped
            network = ipaddress.ip_network(
                f"{mapped}/{max(0, network.prefixlen - 96)}", strict=False
            )
        networks.append(network)
    return tuple(networks)


def trusted_networks():
    """``TABLE_TRUSTED_PROXIES`` as networks; a bad entry raises
    ``ImproperlyConfigured``."""
    proxies = getattr(settings, "TABLE_TRUSTED_PROXIES", None) or ()
    if isinstance(proxies, str):
        proxies = [proxy for proxy in proxies.split(",") if proxy.strip()]
    return _networks(tuple(proxies))


def _address(value):
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def client_ip(request):
    """The client's address as a string (``"unknown"`` without one)."""
    remote = request.META.get("REMOTE_ADDR") or ""
    networks = trusted_networks()
    current = _address(remote)
    if current is None:
        return remote or "unknown"
    if not networks:
        return str(current)

    def trusted(address):
        return any(address in network for network in networks)

    hops = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")
    while trusted(current) and hops:
        previous = _address(hops.pop())
        if previous is None:
            # A hop that is not an address: stop at the last trusted one.
            break
        current = previous
    return str(current)
