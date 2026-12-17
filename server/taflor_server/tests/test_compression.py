"""What an ``Accept-Encoding`` header allows (``taflor_server.compression``)."""

from django.test import SimpleTestCase

from taflor_server.compression import accepts


class AcceptsTests(SimpleTestCase):
    def test_by_name_and_weight(self):
        for header, expected in (
            ("gzip", True),
            ("br;q=1.0, GZIP ; q=0.5", True),
            ("deflate, gzip;q=0.001", True),
            ("gzip;q=0", False),
            ("gzip; Q=0.000", False),
            ("gzip;q=high", False),
            ("x-gzip, br", False),
            ("*", False),
            ("identity;q=1, *;q=0", False),
            ("", False),
            (None, False),
        ):
            with self.subTest(header=header):
                self.assertIs(accepts(header, "gzip"), expected)
