"""Fetching from the network without opening the server to SSRF (SPEC §10.1, RK-13).

The plugin sources (``installs.sources``) and the admin's 3D prop import
(``prop_import``) fetch through ``fetch``. Every request:

- is https only, on port 443, unless its host is on the caller's LAN allowlist
  (``private_hosts``, a LAN catalogue), which may use another port,
- goes to a host on the caller's allowlist (``hosts``), when it gives one,
- resolves the host once and is refused when any address it resolves to is not
  a public one (a host on the LAN allowlist may be private),
- connects to exactly the address it checked, with the host name for SNI and
  for the certificate check. Nothing resolves the name a second time when it
  connects, so a DNS answer that changes in between (rebinding) can't move the
  connection to another address,
- checks every redirect hop the same way, up to ``MAX_REDIRECTS``,
- caps the body, by its Content-Length first and then while it streams, and
  the whole fetch's time, however slowly the bytes arrive,
- sends a generic User-Agent that names no instance.

Secret headers (an API key, the GitHub token) go with the first request only,
and only when its host is one of ``secret_hosts``. A redirect drops them,
wherever it points. Error messages name the URL, never a header.

Tests replace ``resolve`` and ``_open``, the two places that reach the network.
"""

import ipaddress
import json
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import certifi
import urllib3
from django.utils.translation import gettext as _

USER_AGENT = "Taflor (https://taflor.org)"
MAX_REDIRECTS = 5
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 20
#: The whole fetch, redirects included.
DEADLINE_SECONDS = 90
MAX_JSON_BYTES = 4 * 1024 * 1024
CHUNK = 64 * 1024
REDIRECTS = frozenset({301, 302, 303, 307, 308})


class FetchError(Exception):
    """A request that was refused or failed. The message is for the admin.
    ``status`` is the HTTP status of an answer other than 200, else None."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Target:
    """One checked request: the URL, its host and port, and the address the
    connection goes to."""

    url: str
    host: str
    port: int
    path: str
    address: ipaddress.IPv4Address | ipaddress.IPv6Address

    @property
    def host_header(self):
        host = f"[{self.host}]" if ":" in self.host else self.host
        return host if self.port == 443 else f"{host}:{self.port}"


def host_allowed(host, hosts):
    """``hosts`` holds names (``api.poly.pizza``) and suffixes
    (``.sketchfab.com``). None allows every host."""
    if hosts is None:
        return True
    for allowed in hosts:
        if allowed.startswith("."):
            if host.endswith(allowed) or host == allowed[1:]:
                return True
        elif host == allowed:
            return True
    return False


def resolve(host, port):
    """The addresses ``host`` resolves to, in the resolver's order, each once."""
    infos = socket.getaddrinfo(
        host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
    )
    addresses = []
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if address not in addresses:
            addresses.append(address)
    return addresses


def is_public(address):
    return address.is_global and not address.is_multicast


def check(url, hosts=None, private_hosts=()):
    """The ``Target`` of ``url`` after every check, resolved once. Raises
    FetchError for a URL that may not be fetched."""
    parts = urlsplit(url)
    if parts.scheme != "https":
        raise FetchError(_("Only https links can be imported: %(url)s") % {"url": url})
    host = (parts.hostname or "").rstrip(".").lower()
    if not host or parts.username or parts.password:
        raise FetchError(_("Not a valid link: %(url)s") % {"url": url})
    try:
        port = parts.port or 443
    except ValueError:
        raise FetchError(_("Not a valid link: %(url)s") % {"url": url}) from None
    private = host in private_hosts
    if port != 443 and not private:
        raise FetchError(
            _("Only the standard https port is allowed: %(url)s") % {"url": url}
        )
    if not private and not host_allowed(host, hosts):
        raise FetchError(_("Downloads from %(host)s are not allowed.") % {"host": host})
    try:
        addresses = resolve(host, port)
    except (OSError, UnicodeError, ValueError):
        addresses = []
    if not addresses:
        raise FetchError(_("Unknown host: %(host)s") % {"host": host})
    if not private and not all(is_public(address) for address in addresses):
        raise FetchError(_("%(host)s is not a public address.") % {"host": host})
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    return Target(url=url, host=host, port=port, path=path, address=addresses[0])


def _context():
    """The TLS context: certifi's certificate authorities, the same in every
    image, and Python's default checks."""
    return ssl.create_default_context(cafile=certifi.where())


def _open(target, headers):
    """Send the GET of ``target`` to its checked address and return the
    response unread (urllib3: ``status``, ``headers``, ``stream``,
    ``close``). TLS checks the certificate against the host name,
    and SNI carries it, while the socket goes to ``target.address``."""
    pool = urllib3.HTTPSConnectionPool(
        host=str(target.address),
        port=target.port,
        server_hostname=target.host,
        assert_hostname=target.host,
        ssl_context=_context(),
        timeout=urllib3.Timeout(connect=CONNECT_TIMEOUT, read=READ_TIMEOUT),
        retries=False,
        maxsize=1,
    )
    try:
        return pool.urlopen(
            "GET",
            target.path,
            headers={**headers, "Host": target.host_header},
            redirect=False,
            preload_content=False,
            assert_same_host=False,
            release_conn=False,
        )
    except urllib3.exceptions.HTTPError as error:
        pool.close()
        raise FetchError(
            _("Could not load %(url)s (%(error)s).")
            % {"url": target.url, "error": type(error).__name__}
        ) from None


def fetch(
    url,
    *,
    max_bytes,
    headers=None,
    secret_headers=None,
    secret_hosts=None,
    hosts=None,
    private_hosts=(),
):
    """The body of ``url`` as bytes, after every check of the module docstring.

    ``headers`` go with every request. ``secret_headers`` go with the first
    request only, when its host is in ``secret_hosts`` (None: any host the
    caller allows), and never after a redirect. ``hosts`` is the allowlist
    of host names and suffixes (None: any public host), ``private_hosts``
    the LAN hosts that may resolve to private addresses."""
    deadline = time.monotonic() + DEADLINE_SECONDS
    secrets = dict(secret_headers or {})
    for _hop in range(MAX_REDIRECTS + 1):
        if time.monotonic() > deadline:
            raise FetchError(_("Loading %(url)s took too long.") % {"url": url})
        target = check(url, hosts, private_hosts)
        if secret_hosts is not None and target.host not in secret_hosts:
            secrets = {}
        sent = {
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "identity",
            **(headers or {}),
            **secrets,
        }
        response = _open(target, sent)
        try:
            if response.status in REDIRECTS:
                location = response.headers.get("Location", "")
                if not location:
                    raise FetchError(
                        _("%(url)s answered with status %(status)s.")
                        % {"url": url, "status": response.status}
                    )
                url = urljoin(url, location)
                # A key is meant for the host it was given for, not wherever that points.
                secrets = {}
                continue
            if response.status != 200:
                raise FetchError(
                    _("%(url)s answered with status %(status)s.")
                    % {"url": url, "status": response.status},
                    status=response.status,
                )
            return _read(response, url, max_bytes, deadline)
        finally:
            # Each fetch has its own connection, never reused.
            response.close()
    raise FetchError(_("Too many redirects: %(url)s") % {"url": url})


def _read(response, url, max_bytes, deadline):
    too_big = FetchError(
        _("%(url)s is larger than %(size)s MB.")
        % {"url": url, "size": round(max_bytes / 1024 / 1024, 1)}
    )
    length = response.headers.get("Content-Length")
    if length and length.isdigit() and int(length) > max_bytes:
        raise too_big
    body = bytearray()
    try:
        for chunk in response.stream(CHUNK):
            body += chunk
            if len(body) > max_bytes:
                raise too_big
            if time.monotonic() > deadline:
                raise FetchError(_("Loading %(url)s took too long.") % {"url": url})
    except urllib3.exceptions.HTTPError as error:
        raise FetchError(
            _("Could not load %(url)s (%(error)s).")
            % {"url": url, "error": type(error).__name__}
        ) from None
    return bytes(body)


def fetch_json(url, *, max_bytes=MAX_JSON_BYTES, **options):
    """``fetch``, parsed as JSON. FetchError when it isn't JSON."""
    body = fetch(url, max_bytes=max_bytes, **options)
    try:
        return json.loads(body)
    except ValueError:
        raise FetchError(_("%(url)s sent no valid JSON.") % {"url": url}) from None
