"""Versions and npm-style ranges (``installs.semver``)."""

from django.test import SimpleTestCase

from taflor_server.installs.semver import Range, Version, is_range, satisfies


class VersionTests(SimpleTestCase):
    def test_strict_versions_only(self):
        for text in (
            "1.2.3",
            "0.0.0",
            "1.2.3-beta.1",
            "1.2.3+build.5",
            "10.20.30-rc.1+x",
        ):
            self.assertEqual(str(Version.parse(text)), text.split("+")[0])
        for text in ("1.2", "01.2.3", "1.2.3beta", "v1.2.3", "1.2.3-", "", None, 1):
            with self.assertRaises(ValueError, msg=text):
                Version.parse(text)

    def test_precedence(self):
        ordered = [
            "1.0.0-alpha",
            "1.0.0-alpha.1",
            "1.0.0-alpha.beta",
            "1.0.0-beta",
            "1.0.0-beta.2",
            "1.0.0-beta.11",
            "1.0.0-rc.1",
            "1.0.0",
            "1.0.1",
            "1.1.0",
            "2.0.0",
        ]
        versions = [Version.parse(text) for text in ordered]
        self.assertEqual(sorted(reversed(versions)), versions)
        self.assertEqual(Version.parse("1.0.0+a"), Version.parse("1.0.0+b"))


class RangeTests(SimpleTestCase):
    def assert_range(self, text, inside, outside):
        for version in inside:
            self.assertTrue(satisfies(version, text), f"{version} in {text!r}")
        for version in outside:
            self.assertFalse(satisfies(version, text), f"{version} not in {text!r}")

    def test_caret(self):
        self.assert_range("^1.2.3", ["1.2.3", "1.9.0"], ["1.2.2", "2.0.0", "2.0.0-0"])
        self.assert_range("^1.0", ["1.0.0", "1.99.0"], ["0.9.9", "2.0.0"])
        self.assert_range("^0.2.3", ["0.2.3", "0.2.9"], ["0.3.0", "0.2.2"])
        self.assert_range("^0.0.3", ["0.0.3"], ["0.0.4", "0.0.2"])
        self.assert_range("^0.0", ["0.0.0", "0.0.9"], ["0.1.0"])
        self.assert_range("^1", ["1.0.0", "1.5.5"], ["2.0.0"])
        self.assert_range("^0.x", ["0.0.0", "0.9.9"], ["1.0.0"])

    def test_tilde(self):
        self.assert_range("~1.2.3", ["1.2.3", "1.2.9"], ["1.3.0", "1.2.2"])
        self.assert_range("~1.2", ["1.2.0", "1.2.9"], ["1.3.0"])
        self.assert_range("~1", ["1.0.0", "1.9.9"], ["2.0.0"])

    def test_comparators_and_x_ranges(self):
        self.assert_range(">=1.2.3 <2", ["1.2.3", "1.9.9"], ["2.0.0", "1.2.2"])
        self.assert_range("> 1.2", ["1.3.0"], ["1.2.9"])
        self.assert_range("<=1.2", ["1.2.9", "0.1.0"], ["1.3.0"])
        self.assert_range("<1.2", ["1.1.9"], ["1.2.0"])
        self.assert_range("=1.2.3", ["1.2.3"], ["1.2.4"])
        self.assert_range("1.2.3", ["1.2.3"], ["1.2.4"])
        self.assert_range("1.x", ["1.0.0", "1.9.0"], ["2.0.0"])
        self.assert_range("1.2.*", ["1.2.0", "1.2.7"], ["1.3.0"])
        self.assert_range("*", ["0.0.0", "9.9.9"], [])
        self.assert_range("", ["0.0.0", "9.9.9"], [])
        self.assert_range("v1.2.3", ["1.2.3"], ["1.2.4"])

    def test_hyphen_and_or(self):
        self.assert_range("1.2 - 2.3.4", ["1.2.0", "2.3.4"], ["1.1.9", "2.3.5"])
        self.assert_range("1.2.3 - 2", ["2.9.9"], ["3.0.0"])
        self.assert_range("^1.0 || ^3.0", ["1.5.0", "3.1.0"], ["2.0.0"])

    def test_pre_releases_only_where_named(self):
        self.assert_range("^1.2.3", [], ["1.5.0-beta"])
        self.assert_range(
            "^1.2.3-beta.2",
            ["1.2.3-beta.3", "1.2.3", "1.4.0"],
            ["1.2.3-beta.1", "1.4.0-beta"],
        )
        self.assert_range(
            ">=2.0.0-rc.1", ["2.0.0-rc.2", "2.0.0", "3.0.0"], ["2.1.0-rc.1"]
        )

    def test_x_bounds_as_node_semver(self):
        # Compared with node-semver: ">1" leaves out 2.0.0's pre-releases,
        # "<2" leaves out 2.0.0's pre-releases too.
        self.assert_range(">1", ["2.0.0", "3.0.0"], ["2.0.0-beta", "1.9.9"])
        self.assert_range(">1.2", ["1.3.0"], ["1.3.0-rc.1", "1.2.9"])
        self.assert_range(">=2.0.0-alpha <2", [], ["2.0.0-beta", "2.0.0"])
        self.assert_range(">=1.0.0-0 <2", ["1.0.0-0", "1.9.9"], ["2.0.0-0", "2.0.0"])
        self.assert_range("<2", ["1.9.9"], ["2.0.0-0", "2.0.0"])

    def test_refused_forms(self):
        for text in (
            "~>1.2",
            "1.2.3beta",
            "1.x-beta",
            ">=1 - 2",
            "^ 01.2",
            "abc",
            ">=",
            "1.2.3.4",
            None,
        ):
            self.assertFalse(is_range(text), text)
            with self.assertRaises(ValueError):
                Range.parse(text)
        with self.assertRaises(ValueError):
            satisfies("1.2", "^1.0")
