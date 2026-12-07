"""A fake web for the fetcher's tests (``installs.fetch``): no test touches the network.

``FakeWeb`` replaces the fetcher's two network seams, ``resolve`` (DNS) and
``_open`` (the connection), with fixture responses per URL and addresses per
host. It records every request: the URL, the headers sent, and the address
the connection went to.
"""

import ipaddress
import json
from unittest.mock import patch

DEFAULT_ADDRESS = "93.184.215.14"


class FakeResponse:
    def __init__(self, body=b"", status=200, headers=None):
        self.body = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.status = status
        self.headers = {"Content-Length": str(len(self.body)), **(headers or {})}
        self.closed = False
        self.timed_out = False
        self.position = 0

    def read1(self, size):
        chunk = self.body[self.position : self.position + size]
        self.position += len(chunk)
        return chunk

    def close(self):
        self.closed = True


def redirect(location, status=302):
    return FakeResponse(status=status, headers={"Location": location})


class FakeWeb:
    """URL to response, host to addresses. ``addresses`` values are one
    address or a list of answers, one per lookup (the last repeats), for
    a resolver that changes its answer."""

    def __init__(self, test, pages=None, addresses=None):
        self.pages = pages or {}
        self.addresses = addresses or {}
        self.calls = []
        self.lookups = []
        self.connections = []
        for target, side_effect in (
            ("taflor_server.installs.fetch.resolve", self.resolve),
            ("taflor_server.installs.fetch._open", self.open),
        ):
            patcher = patch(target, side_effect=side_effect)
            patcher.start()
            test.addCleanup(patcher.stop)

    def resolve(self, host, port):
        self.lookups.append(host)
        answer = self.addresses.get(host, DEFAULT_ADDRESS)
        if isinstance(answer, list):
            count = self.lookups.count(host)
            answer = answer[min(count, len(answer)) - 1]
        return [ipaddress.ip_address(answer)]

    def open(self, target, headers, deadline):
        self.calls.append((target.url, dict(headers)))
        self.connections.append((target.host, str(target.address), target.port))
        page = self.pages.get(target.url)
        if page is None:
            return FakeResponse(b"not found", status=404)
        response = page() if callable(page) else page
        # A page served again starts from the top.
        response.position = 0
        return response

    def headers_to(self, host):
        """The headers of every request to ``host``."""
        return [
            headers
            for (url, headers) in self.calls
            if url.split("/")[2].split(":")[0] == host
        ]
