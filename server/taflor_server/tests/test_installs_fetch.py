"""The install pipeline's fetcher (``installs.fetch``, SPEC §10.1, RK-13).

The checks run against a fake web (``tests.fakeweb``). The pinned connection
runs against a real TLS server on 127.0.0.1 with a certificate for a host
name, whose resolver changes its answer after the first lookup."""

import datetime
import http.server
import ipaddress
import socket
import ssl
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from django.test import SimpleTestCase
from django.utils import translation

from taflor_server.installs import fetch
from taflor_server.tests.fakeweb import FakeResponse, FakeWeb, redirect

URL = "https://cdn.example/plugin.zip"


class FetchChecksTests(SimpleTestCase):
    def setUp(self):
        translation.activate("en")
        self.addCleanup(translation.deactivate)
        self.web = FakeWeb(self, pages={URL: FakeResponse(b"x" * 10)})

    def test_https_on_port_443_with_a_name_only(self):
        self.assertEqual(fetch.fetch(URL, max_bytes=100), b"x" * 10)
        for url, message in (
            ("http://cdn.example/plugin.zip", "Only https"),
            ("https://cdn.example:8443/plugin.zip", "standard https port"),
            ("https://user:pw@cdn.example/plugin.zip", "Not a valid link"),
            ("https:///plugin.zip", "Not a valid link"),
            ("https://[bad/plugin.zip", "Not a valid link"),
            ("https://[zz]/plugin.zip", "Not a valid link"),
            ("http://[bad/plugin.zip", "Only https"),
        ):
            with (
                self.subTest(url=url),
                self.assertRaisesMessage(fetch.FetchError, message),
            ):
                fetch.fetch(url, max_bytes=100)
        with self.assertRaisesMessage(fetch.FetchError, "not allowed"):
            fetch.fetch(URL, max_bytes=100, hosts=("other.example",))

    def test_only_public_addresses(self):
        for answer in (
            "127.0.0.1",
            "10.1.2.3",
            "192.168.0.5",
            "169.254.169.254",
            "100.64.0.1",
            "::1",
            "fd00::1",
            "224.0.0.1",
            "::ffff:127.0.0.1",
            "64:ff9b::a00:1",
            "64:ff9b:1::a00:1",
            "fec0::1",
            "::127.0.0.1",
            "::a9fe:a9fe",
        ):
            self.web.addresses["cdn.example"] = answer
            with (
                self.subTest(answer=answer),
                self.assertRaisesMessage(fetch.FetchError, "not a public address"),
            ):
                fetch.fetch(URL, max_bytes=100)
        self.assertEqual(self.web.calls, [])
        # NAT64 to a public IPv4 address is public.
        self.web.addresses["cdn.example"] = "64:ff9b::5db8:d70e"
        self.assertEqual(fetch.fetch(URL, max_bytes=100), b"x" * 10)

    def test_one_private_answer_among_public_ones_is_refused(self):
        def mixed(host, port):
            return [
                ipaddress.ip_address("93.184.215.14"),
                ipaddress.ip_address("10.0.0.1"),
            ]

        with (
            patch("taflor_server.installs.fetch.resolve", side_effect=mixed),
            self.assertRaisesMessage(fetch.FetchError, "not a public address"),
        ):
            fetch.fetch(URL, max_bytes=100)

    def test_a_lan_host_on_the_allowlist_may_be_private_and_use_another_port(self):
        url = "https://catalog.lan:8443/index.json"
        self.web.addresses["catalog.lan"] = "192.168.1.20"
        self.web.pages[url] = FakeResponse({"plugins": []})
        self.assertEqual(
            fetch.fetch_json(url, private_hosts={"catalog.lan"}), {"plugins": []}
        )
        self.assertEqual(self.web.connections, [("catalog.lan", "192.168.1.20", 8443)])
        with self.assertRaisesMessage(fetch.FetchError, "standard https port"):
            fetch.fetch(url, max_bytes=100)

    def test_the_connection_goes_to_the_one_checked_answer(self):
        """DNS rebinding: the resolver answers a public address, then a
        private one. The fetcher asks once and connects to the first."""
        self.web.addresses["cdn.example"] = ["93.184.215.14", "127.0.0.1"]
        self.assertEqual(fetch.fetch(URL, max_bytes=100), b"x" * 10)
        self.assertEqual(self.web.lookups, ["cdn.example"])
        self.assertEqual(self.web.connections, [("cdn.example", "93.184.215.14", 443)])

    def test_every_redirect_hop_is_checked(self):
        self.web.pages["https://cdn.example/a"] = redirect("https://inside.example/x")
        self.web.addresses["inside.example"] = "10.0.0.7"
        with self.assertRaisesMessage(fetch.FetchError, "not a public address"):
            fetch.fetch("https://cdn.example/a", max_bytes=100)
        self.web.pages["https://cdn.example/b"] = redirect("http://cdn.example/x")
        with self.assertRaisesMessage(fetch.FetchError, "Only https"):
            fetch.fetch("https://cdn.example/b", max_bytes=100)
        self.web.pages["https://cdn.example/c"] = redirect("https://elsewhere.example/")
        with self.assertRaisesMessage(fetch.FetchError, "not allowed"):
            fetch.fetch("https://cdn.example/c", max_bytes=100, hosts=("cdn.example",))
        self.web.pages["https://cdn.example/loop"] = redirect("/loop")
        with self.assertRaisesMessage(fetch.FetchError, "Too many redirects"):
            fetch.fetch("https://cdn.example/loop", max_bytes=100)
        self.assertEqual(
            len([url for url, _h in self.web.calls if url.endswith("/loop")]),
            fetch.MAX_REDIRECTS + 1,
        )

    def test_secret_headers_go_to_their_host_and_never_past_a_redirect(self):
        self.web.pages["https://api.example/asset"] = redirect(
            "https://downloads.example/asset.zip"
        )
        self.web.pages["https://downloads.example/asset.zip"] = FakeResponse(b"zip")
        self.web.pages["https://api.example/same"] = redirect("/asset2")
        self.web.pages["https://api.example/asset2"] = FakeResponse(b"zip")
        secret = {"Authorization": "Bearer t0ken"}
        for url in ("https://api.example/asset", "https://api.example/same"):
            self.web.calls.clear()
            fetch.fetch(
                url, max_bytes=100, secret_headers=secret, secret_hosts={"api.example"}
            )
            first, second = (headers for _url, headers in self.web.calls)
            self.assertEqual(first["Authorization"], "Bearer t0ken")
            self.assertNotIn("Authorization", second)
        # A first request to another host doesn't get it either.
        self.web.calls.clear()
        fetch.fetch(
            "https://downloads.example/asset.zip",
            max_bytes=100,
            secret_headers=secret,
            secret_hosts={"api.example"},
        )
        self.assertNotIn("Authorization", self.web.calls[0][1])

    def test_errors_name_the_url_and_the_status_never_a_secret(self):
        with self.assertRaises(fetch.FetchError) as raised:
            fetch.fetch(
                "https://cdn.example/missing",
                max_bytes=100,
                secret_headers={"Authorization": "Bearer t0ken"},
            )
        self.assertEqual(raised.exception.status, 404)
        self.assertIn("https://cdn.example/missing", str(raised.exception))
        self.assertNotIn("t0ken", str(raised.exception))

    def test_the_size_cap_by_header_and_while_streaming(self):
        with self.assertRaisesMessage(fetch.FetchError, "larger than"):
            fetch.fetch(URL, max_bytes=5)
        lying = FakeResponse(b"y" * 300_000)
        lying.headers["Content-Length"] = "10"
        self.web.pages[URL] = lying
        with self.assertRaisesMessage(fetch.FetchError, "larger than"):
            fetch.fetch(URL, max_bytes=100_000)
        self.assertTrue(lying.closed)

    def test_the_deadline_covers_the_whole_fetch(self):
        clock = iter(
            [0, 1, fetch.DEADLINE_SECONDS + 1] + [fetch.DEADLINE_SECONDS + 2] * 10
        )
        self.web.pages[URL] = FakeResponse(b"z" * (fetch.CHUNK * 3))
        with (
            patch("taflor_server.installs.fetch.time.monotonic", side_effect=clock),
            self.assertRaisesMessage(fetch.FetchError, "took too long"),
        ):
            fetch.fetch(URL, max_bytes=10**6)

    def test_a_generic_user_agent_and_no_compression(self):
        fetch.fetch(URL, max_bytes=100)
        headers = self.web.calls[0][1]
        self.assertEqual(headers["User-Agent"], "Taflor (https://taflor.org)")
        self.assertEqual(headers["Accept-Encoding"], "identity")

    def test_a_compressed_answer_is_refused(self):
        self.web.pages[URL] = FakeResponse(
            b"x" * 10, headers={"Content-Encoding": "gzip"}
        )
        with self.assertRaisesMessage(fetch.FetchError, "compressed answer (gzip)"):
            fetch.fetch(URL, max_bytes=100)
        self.web.pages[URL] = FakeResponse(
            b"x" * 10, headers={"Content-Encoding": "identity"}
        )
        self.assertEqual(fetch.fetch(URL, max_bytes=100), b"x" * 10)

    def test_json_that_isnt(self):
        with self.assertRaisesMessage(fetch.FetchError, "no valid JSON"):
            fetch.fetch_json(URL)


# -- the pinned connection, over real TLS --------------------------------------


def make_certificates(folder, name):
    """A CA and a server certificate for ``name``, signed by it. Returns the
    CA file and the server's certificate and key files."""
    now = datetime.datetime.now(datetime.UTC)

    def certificate(subject, issuer, key, signer, *, ca, sans=()):
        builder = (
            x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, subject)]))
            .issuer_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, issuer)]))
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(hours=1))
            .add_extension(
                x509.BasicConstraints(ca=ca, path_length=None), critical=True
            )
        )
        # The extensions Python's strict verification (VERIFY_X509_STRICT) asks for.
        builder = builder.add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        ).add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(signer.public_key()),
            critical=False,
        )
        if ca:
            builder = builder.add_extension(
                x509.KeyUsage(
                    digital_signature=False,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
        if sans:
            builder = builder.add_extension(
                x509.SubjectAlternativeName([x509.DNSName(san) for san in sans]),
                critical=False,
            ).add_extension(
                x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
                critical=False,
            )
        return builder.sign(signer, hashes.SHA256())

    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca = certificate("Test CA", "Test CA", ca_key, ca_key, ca=True)
    key = ec.generate_private_key(ec.SECP256R1())
    server = certificate(name, "Test CA", key, ca_key, ca=False, sans=(name,))
    pem = serialization.Encoding.PEM
    ca_file = folder / "ca.pem"
    ca_file.write_bytes(ca.public_bytes(pem))
    cert_file = folder / "server.pem"
    cert_file.write_bytes(server.public_bytes(pem))
    key_file = folder / "server.key"
    key_file.write_bytes(
        key.private_bytes(
            pem,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return ca_file, cert_file, key_file


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (http.server's name)
        self.server.requests.append((self.path, self.headers.get("Host")))
        if self.server.trickle:
            self.trickle()
            return
        body = b"plugin bytes"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def trickle(self):
        """Headers or a body one piece every 0.1 s, each well inside the
        read timeout, for 10 s at most."""
        if self.server.trickle == "body":
            self.send_response(200)
            self.send_header("Content-Length", "1000")
            self.end_headers()
        else:
            # send_response buffers the status line until end_headers.
            self.wfile.write(b"HTTP/1.1 200 OK\r\n")
        self.wfile.flush()
        try:
            for number in range(100):
                if self.server.trickle == "body":
                    self.wfile.write(b"x")
                else:
                    self.wfile.write(f"X-Slow-{number}: 1\r\n".encode())
                self.wfile.flush()
                time.sleep(0.1)
        except OSError:
            pass

    def log_message(self, *args):
        pass


class PinnedConnectionTests(SimpleTestCase):
    """The fetcher connects to the address it checked, and TLS checks the
    certificate against the host name, not the address."""

    NAME = "plugins.test"

    def setUp(self):
        translation.activate("en")
        self.addCleanup(translation.deactivate)
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ca_file, cert_file, key_file = make_certificates(folder, self.NAME)
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(cert_file, key_file)
        self.sni = []
        context.sni_callback = lambda sock, name, ctx: self.sni.append(name)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.requests = []
        server.trickle = None
        # A refused handshake is the point of one test, not an error to print.
        server.handle_error = lambda request, address: None
        server.socket = context.wrap_socket(server.socket, server_side=True)
        self.server = server
        self.port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        client = ssl.create_default_context(cafile=str(ca_file))
        self.enterContext(
            patch("taflor_server.installs.fetch._context", return_value=client)
        )
        self.lookups = []

    def resolver(self, *answers):
        def resolve(host, port):
            self.lookups.append(host)
            answer = answers[min(len(self.lookups), len(answers)) - 1]
            return [ipaddress.ip_address(answer)]

        return patch("taflor_server.installs.fetch.resolve", side_effect=resolve)

    def test_the_checked_address_is_the_one_connected_to(self):
        url = f"https://{self.NAME}:{self.port}/plugin.zip"
        # The first answer is the test server. A second lookup would get an
        # address nobody listens on, and the fetch would fail.
        with self.resolver("127.0.0.1", "192.0.2.1"):
            body = fetch.fetch(url, max_bytes=100, private_hosts={self.NAME})
        self.assertEqual(body, b"plugin bytes")
        self.assertEqual(self.lookups, [self.NAME])
        self.assertEqual(self.sni, [self.NAME])
        self.assertEqual(
            self.server.requests, [("/plugin.zip", f"{self.NAME}:{self.port}")]
        )

    def test_the_certificate_must_name_the_host(self):
        url = f"https://other.test:{self.port}/plugin.zip"
        with (
            self.resolver("127.0.0.1"),
            self.assertRaisesMessage(fetch.FetchError, "Could not load"),
        ):
            fetch.fetch(url, max_bytes=100, private_hosts={"other.test"})
        self.assertEqual(self.server.requests, [])

    def test_the_deadline_bounds_a_server_that_trickles(self):
        """A server that sends its headers or its body slowly, each piece
        inside the read timeout, is cut off at the deadline."""
        url = f"https://{self.NAME}:{self.port}/slow.zip"
        for trickle in ("headers", "body"):
            self.server.trickle = trickle
            started = time.monotonic()
            with (
                self.subTest(trickle=trickle),
                self.resolver("127.0.0.1"),
                patch("taflor_server.installs.fetch.DEADLINE_SECONDS", 1),
                self.assertRaisesMessage(fetch.FetchError, "took too long"),
            ):
                fetch.fetch(url, max_bytes=10_000, private_hosts={self.NAME})
            self.assertLess(time.monotonic() - started, 3)

    def test_the_deadline_bounds_a_silent_handshake(self):
        """A server that accepts and never answers the TLS handshake."""
        silent = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(silent.close)
        url = f"https://{self.NAME}:{silent.getsockname()[1]}/plugin.zip"
        started = time.monotonic()
        with (
            self.resolver("127.0.0.1"),
            patch("taflor_server.installs.fetch.DEADLINE_SECONDS", 1),
            self.assertRaisesMessage(fetch.FetchError, "took too long"),
        ):
            fetch.fetch(url, max_bytes=100, private_hosts={self.NAME})
        self.assertLess(time.monotonic() - started, 3)
