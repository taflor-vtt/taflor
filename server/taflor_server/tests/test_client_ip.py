"""The client's address behind trusted reverse proxies (client_ip.py)."""

from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory, SimpleTestCase, override_settings

from taflor_server.client_ip import client_ip


def request(remote="203.0.113.5", forwarded=None):
    meta = {"REMOTE_ADDR": remote}
    if forwarded is not None:
        meta["HTTP_X_FORWARDED_FOR"] = forwarded
    return RequestFactory().get("/", **meta)


class ClientIpTests(SimpleTestCase):
    def test_without_trusted_proxies_the_peer_is_the_client(self):
        self.assertEqual(client_ip(request(forwarded="198.51.100.7")), "203.0.113.5")
        self.assertEqual(client_ip(request(remote="")), "unknown")

    @override_settings(TABLE_TRUSTED_PROXIES=["10.0.0.0/8", "::1"])
    def test_a_trusted_proxy_names_the_client(self):
        self.assertEqual(client_ip(request("10.0.0.1", "198.51.100.7")), "198.51.100.7")
        self.assertEqual(client_ip(request("::1", " 198.51.100.7 ")), "198.51.100.7")
        # Hops through further trusted proxies are skipped.
        self.assertEqual(
            client_ip(request("10.0.0.1", "198.51.100.7, 10.1.2.3")), "198.51.100.7"
        )

    @override_settings(TABLE_TRUSTED_PROXIES=["10.0.0.0/8"])
    def test_what_the_client_claims_itself_is_not_read(self):
        # Only the hop the trusted proxy appended counts, not one left of it.
        self.assertEqual(
            client_ip(request("10.0.0.1", "1.2.3.4, 198.51.100.7")), "198.51.100.7"
        )
        # A peer that is no trusted proxy: its X-Forwarded-For is ignored.
        self.assertEqual(client_ip(request("203.0.113.5", "1.2.3.4")), "203.0.113.5")
        # A hop that is no address stops the walk at the last trusted proxy.
        self.assertEqual(client_ip(request("10.0.0.1", "junk")), "10.0.0.1")
        self.assertEqual(client_ip(request("10.0.0.1", "")), "10.0.0.1")
        # Only trusted proxies: the leftmost one.
        self.assertEqual(client_ip(request("10.0.0.1", "10.0.0.2")), "10.0.0.2")

    @override_settings(TABLE_TRUSTED_PROXIES="127.0.0.1, 10.0.0.0/8")
    def test_the_setting_may_be_a_comma_separated_string(self):
        self.assertEqual(
            client_ip(request("127.0.0.1", "198.51.100.7")), "198.51.100.7"
        )

    @override_settings(TABLE_TRUSTED_PROXIES=["not-an-address"])
    def test_a_bad_setting_fails_loudly(self):
        with self.assertRaises(ImproperlyConfigured):
            client_ip(request())

    def test_a_bad_setting_stops_the_start(self):
        from django.apps import apps

        with (
            override_settings(TABLE_TRUSTED_PROXIES=["10.0.0.0/33"]),
            self.assertRaises(ImproperlyConfigured),
        ):
            apps.get_app_config("table").ready()

    @override_settings(TABLE_TRUSTED_PROXIES=["10.0.0.1"])
    def test_ipv4_mapped_addresses_count_as_ipv4(self):
        self.assertEqual(
            client_ip(request("::ffff:10.0.0.1", "::ffff:198.51.100.7")), "198.51.100.7"
        )
        self.assertEqual(client_ip(request("::ffff:203.0.113.5")), "203.0.113.5")

    @override_settings(TABLE_TRUSTED_PROXIES=["::ffff:10.0.0.0/104"])
    def test_ipv4_mapped_networks_count_as_ipv4(self):
        self.assertEqual(client_ip(request("10.0.0.9", "198.51.100.7")), "198.51.100.7")
