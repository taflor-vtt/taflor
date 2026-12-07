"""Fetching from the free 3D sites without opening the server to SSRF.

The checks are those of the install pipeline's fetcher (``installs.fetch``):
https only, a host on the site's allowlist, public addresses only, resolved
once and connected to exactly the address that was checked, every redirect
hop checked the same way, a size cap and an overall deadline. API keys travel
in headers with the first request only, and a redirect drops them. Error
messages name the URL, never a header.
"""

from taflor_server.installs import fetch as net
from taflor_server.installs.fetch import FetchError, host_allowed

__all__ = ["FetchError", "fetch", "fetch_json", "host_allowed"]


def fetch(url, hosts, max_bytes, headers=None):
    """The body of ``url`` as bytes, after all checks. ``hosts`` is the site's
    allowlist (None: any public host, a direct link the admin typed),
    ``headers`` its API key."""
    return net.fetch(url, max_bytes=max_bytes, secret_headers=headers, hosts=hosts)


def fetch_json(url, hosts, headers=None):
    return net.fetch_json(url, secret_headers=headers, hosts=hosts)
