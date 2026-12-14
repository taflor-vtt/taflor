"""The fetcher's refusals, without the network."""

import unittest

from registry_tools import fetch


class FetchTests(unittest.TestCase):
    def test_only_public_https(self):
        for url in ("http://example.org/x.zip", "https://127.0.0.1/x.zip", "https://10.0.0.1/x.zip", "ftp://x/y"):
            with self.subTest(url), self.assertRaises(fetch.FetchError):
                fetch.download(url)
