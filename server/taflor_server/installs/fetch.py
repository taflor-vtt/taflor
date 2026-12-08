"""Fetching from the network without opening the server to SSRF (SPEC §10.1, RK-13).

The plugin sources (``installs.sources``), the admin's 3D prop import
(``prop_import``) and the OIDC login (``standalone.accounts.oidc``) fetch
through ``fetch``. Every request:

- is https only, on port 443, unless its host is on the caller's LAN allowlist
  (``private_hosts``, a LAN catalogue), which may use another port,
- goes to a host on the caller's allowlist (``hosts``), when it gives one,
- resolves the host once and is refused when any address it resolves to is not
  a public one (a host on the LAN allowlist may be private),
- connects to exactly the address it checked, with the host name for SNI and
  for the certificate check. Nothing resolves the name a second time when it
  connects, so a DNS answer that changes in between (rebinding) can't move the
  connection to another address,
- checks every redirect hop the same way, up to ``MAX_REDIRECTS``. A POST
  (``form``) follows no redirect, so its body never goes to another address,
- caps the body, by its Content-Length first and then while it streams, and
  the whole fetch's time, however slowly the bytes arrive: a timer shuts the
  socket down at the deadline, in the TLS handshake, the headers or the body,
- sends a generic User-Agent that names no instance,
- ignores ``HTTPS_PROXY`` and the other proxy variables, since a proxy would
  connect to whatever its own DNS answers.

Secret headers (an API key, the GitHub token) go with the first request only,
and only when its host is one of ``secret_hosts``. A redirect drops them,
wherever it points. Error messages name the URL, never a header.

Tests replace ``resolve`` and ``_open``, the two places that reach the network.
"""

import http.client
import ipaddress
import json
import os
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urljoin, urlsplit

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
#: NAT64 prefixes (RFC 6052, RFC 8215): the IPv4 address in their last 32 bits is
#: where the packets go.
NAT64 = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)
IPV4_COMPATIBLE = ipaddress.ip_network("::/96")
#: What a broken connection raises, from urllib3, http.client or the socket.
NETWORK_ERRORS = (urllib3.exceptions.HTTPError, http.client.HTTPException, OSError)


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
    """Whether ``address`` reaches the public internet. An IPv6 address that
    embeds an IPv4 one (mapped, NAT64) counts as that IPv4 address."""
    if address.version == 6:
        if address.ipv4_mapped is not None:
            return is_public(address.ipv4_mapped)
        if address in IPV4_COMPATIBLE:
            # The deprecated IPv4-compatible form (::a.b.c.d), as the mapped one.
            return is_public(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))
        if any(address in network for network in NAT64):
            embedded = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
            return address in NAT64[0] and is_public(embedded)
        if address.is_site_local:
            return False
    return address.is_global and not address.is_multicast


def check(url, hosts=None, private_hosts=()):
    """The ``Target`` of ``url`` after every check, resolved once. Raises
    FetchError for a URL that may not be fetched."""
    invalid = FetchError(_("Not a valid link: %(url)s") % {"url": url})
    try:
        parts = urlsplit(url)
        scheme, hostname = parts.scheme, parts.hostname
        port = parts.port or 443
    except ValueError:
        # A broken bracketed host ("https://[bad/") or port.
        if url.lower().startswith("https:"):
            raise invalid from None
        scheme = None
    if scheme != "https":
        raise FetchError(_("Only https links can be imported: %(url)s") % {"url": url})
    host = (hostname or "").rstrip(".").lower()
    if not host or parts.username or parts.password:
        raise invalid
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


class _Watchdog:
    """Shuts a connection's socket down at the deadline, wherever the fetch
    waits then: the per-read timeout alone lets a server that sends one
    byte at a time hold a fetch for as long as it likes.

    It keeps a duplicate of the socket's descriptor, taken before TLS wraps
    it: shutting that down ends the connection for every descriptor, and
    the duplicate is never reused while the timer can still fire."""

    def __init__(self, seconds):
        self.lock = threading.Lock()
        self.handle = None
        self.fired = False
        self.closed = False
        self.timer = threading.Timer(max(seconds, 0), self.fire)
        self.timer.daemon = True
        self.timer.start()

    def attach(self, sock):
        with self.lock:
            if self.closed:
                return
            self.handle = socket.socket(fileno=os.dup(sock.fileno()))
            if self.fired:
                self._shut()

    def fire(self):
        with self.lock:
            self.fired = True
            if self.handle is not None and not self.closed:
                self._shut()

    def _shut(self):
        try:
            self.handle.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self):
        with self.lock:
            self.closed = True
            self.timer.cancel()
            if self.handle is not None:
                self.handle.close()


class _Connection(urllib3.connection.HTTPSConnection):
    def __init__(self, *args, watchdog, **kwargs):
        super().__init__(*args, **kwargs)
        self.watchdog = watchdog

    def _new_conn(self):
        sock = super()._new_conn()
        self.watchdog.attach(sock)
        return sock


class _Pool(urllib3.HTTPSConnectionPool):
    ConnectionCls = _Connection


class _Response:
    """urllib3's response with the connection's watchdog: ``status``,
    ``headers``, ``read1``, ``timed_out`` and ``close``."""

    def __init__(self, response, watchdog):
        self.response = response
        self.watchdog = watchdog
        self.status = response.status
        self.headers = response.headers

    def read1(self, size):
        return self.response.read1(size)

    @property
    def timed_out(self):
        return self.watchdog.fired

    def close(self):
        self.watchdog.close()
        self.response.close()


def _open(target, headers, deadline, method="GET", body=None):
    """Send the request (a GET, or ``method`` with ``body``) of ``target`` to
    its checked address and return the response unread (``status``,
    ``headers``, ``read1``, ``timed_out``, ``close``). TLS checks the
    certificate against the host name, and SNI carries it, while the socket
    goes to ``target.address``. At the ``deadline`` (``time.monotonic``) the
    socket is shut down."""
    watchdog = _Watchdog(deadline - time.monotonic())
    pool = _Pool(
        host=str(target.address),
        port=target.port,
        server_hostname=target.host,
        assert_hostname=target.host,
        ssl_context=_context(),
        timeout=urllib3.Timeout(connect=CONNECT_TIMEOUT, read=READ_TIMEOUT),
        retries=False,
        maxsize=1,
        watchdog=watchdog,
    )
    try:
        response = pool.urlopen(
            method,
            target.path,
            body=body,
            headers={**headers, "Host": target.host_header},
            redirect=False,
            preload_content=False,
            assert_same_host=False,
            release_conn=False,
            # The bytes as sent: a body decoded here could grow far past the
            # cap within one read. A compressed answer is refused below.
            decode_content=False,
        )
    except NETWORK_ERRORS as error:
        watchdog.close()
        pool.close()
        if watchdog.fired:
            raise _too_slow(target.url) from None
        raise FetchError(
            _("Could not load %(url)s (%(error)s).")
            % {"url": target.url, "error": type(error).__name__}
        ) from None
    return _Response(response, watchdog)


def _too_slow(url):
    return FetchError(_("Loading %(url)s took too long.") % {"url": url})


def fetch(
    url,
    *,
    max_bytes,
    headers=None,
    secret_headers=None,
    secret_hosts=None,
    hosts=None,
    private_hosts=(),
    form=None,
):
    """The body of ``url`` as bytes, after every check of the module docstring.

    With ``form`` (a dict) the request is a POST of the form, URL-encoded,
    and a redirect is an error. ``headers`` go with every request. ``secret_headers`` go with the first
    request only, when its host is in ``secret_hosts`` (None: any host the
    caller allows), and never after a redirect. ``hosts`` is the allowlist
    of host names and suffixes (None: any public host), ``private_hosts``
    the LAN hosts that may resolve to private addresses."""
    deadline = time.monotonic() + DEADLINE_SECONDS
    secrets = dict(secret_headers or {})
    for _hop in range(MAX_REDIRECTS + 1):
        if time.monotonic() > deadline:
            raise _too_slow(url)
        target = check(url, hosts, private_hosts)
        if secret_hosts is not None and target.host not in secret_hosts:
            secrets = {}
        sent = {
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "identity",
            **(headers or {}),
            **secrets,
        }
        if form is None:
            response = _open(target, sent, deadline)
        else:
            sent["Content-Type"] = "application/x-www-form-urlencoded"
            response = _open(
                target, sent, deadline, method="POST", body=urlencode(form).encode()
            )
        try:
            if response.status in REDIRECTS and form is not None:
                raise FetchError(
                    _("%(url)s answered with status %(status)s.")
                    % {"url": url, "status": response.status},
                    status=response.status,
                )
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
            encoding = response.headers.get("Content-Encoding", "").strip().lower()
            if encoding not in ("", "identity"):
                # Asked for identity: a compressed body would be stored as it came.
                raise FetchError(
                    _("%(url)s sent a compressed answer (%(encoding)s).")
                    % {"url": url, "encoding": encoding}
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
        # read1 returns what has arrived, so the size and the deadline are
        # checked after every read, not after every full chunk.
        while chunk := response.read1(CHUNK):
            body += chunk
            if len(body) > max_bytes:
                raise too_big
            if time.monotonic() > deadline:
                raise _too_slow(url)
    except NETWORK_ERRORS as error:
        if response.timed_out or time.monotonic() > deadline:
            raise _too_slow(url) from None
        raise FetchError(
            _("Could not load %(url)s (%(error)s).")
            % {"url": url, "error": type(error).__name__}
        ) from None
    if response.timed_out:
        # The shutdown can look like the end of a body without a length.
        raise _too_slow(url)
    return bytes(body)


def fetch_json(url, *, max_bytes=MAX_JSON_BYTES, **options):
    """``fetch``, parsed as JSON. FetchError when it isn't JSON."""
    body = fetch(url, max_bytes=max_bytes, **options)
    try:
        return json.loads(body)
    except ValueError:
        raise FetchError(_("%(url)s sent no valid JSON.") % {"url": url}) from None
