"""Downloads through taflor-server's own fetcher (``taflor_server.installs.fetch``): https only,
no private addresses, pinned DNS, checked redirects, a deadline and a size cap."""

from . import MAX_SIZE, _django


class FetchError(Exception):
    """A download failed: the URL, the network, the status or the size."""


def download(url, *, max_size=MAX_SIZE):
    """The body of ``url`` as bytes, at most ``max_size`` of them, or ``FetchError``."""
    _django.setup()
    from taflor_server.installs import fetch

    try:
        return fetch.fetch(url, max_bytes=max_size)
    except fetch.FetchError as error:
        raise FetchError(f"{url}: {error}") from error
