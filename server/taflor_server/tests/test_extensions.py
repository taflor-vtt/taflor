"""The server extensions' loader (SPEC §9.2): descriptors read from the app configs and
checked against the server API's and the protocol's versions, their URLs at x/<id>/, and
``state.extensions``. The test settings install one extension,
``taflor_server.testing.extension``."""

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, TestCase

from taflor_server import api, extensions, protocol

DESCRIPTOR = {
    "id": "pbta",
    "version": "1.2.0",
    "api": ">=1.0,<2",
    "protocol": [protocol.PROTOCOL_VERSION],
}


def app(descriptor=None, label="pbta_table", **fields):
    """An app config with ``table_extension`` (the descriptor, changed by ``fields``)."""
    config = SimpleNamespace(label=label, name=label)
    if descriptor is not None:
        config.table_extension = (
            {**descriptor, **fields} if isinstance(descriptor, dict) else descriptor
        )
    return config


class RangeTests(SimpleTestCase):
    def test_pep_440_ranges(self):
        cases = {
            ">=1.0,<2": True,
            ">=1.0, <2": True,
            ">1.0": False,
            ">0.9": True,
            "<1": False,
            "<=1": True,
            "==1.0": True,
            "==1.*": True,
            "==2.*": False,
            "!=1.*": False,
            "!=1.0.1": True,
            "~=1.0": True,
            "~=0.9": False,
            ">=0": True,
        }
        for spec, expected in cases.items():
            with self.subTest(spec=spec):
                self.assertIs(extensions.satisfies("1.0.0", spec), expected)

    def test_what_it_doesnt_read(self):
        for spec in ("1.0", "", ">=1.0,", "~=1", ">=1.*", "===1.0", ">=1.0rc1", "^1.0"):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                extensions.satisfies("1.0.0", spec)


class CheckTests(SimpleTestCase):
    def test_the_server_api_has_a_version(self):
        self.assertEqual(api.API_VERSION, "1.2.0")
        self.assertIn("API_VERSION", api.__all__)

    def test_a_good_descriptor_is_active(self):
        extension = extensions.check(app(DESCRIPTOR))
        self.assertEqual(
            extension.as_dict(),
            {
                "id": "pbta",
                "version": "1.2.0",
                "app": "pbta_table",
                "plugin": None,
                "status": "active",
                "reasons": [],
            },
        )

    def test_an_app_without_a_descriptor_is_no_extension(self):
        self.assertIsNone(extensions.check(app()))

    def test_versions_that_dont_fit_are_incompatible(self):
        extension = extensions.check(app(DESCRIPTOR, api=">=2"))
        self.assertEqual(extension.status, extensions.INCOMPATIBLE)
        self.assertEqual(
            extension.reasons, ["needs the server API >=2, this server has 1.2.0"]
        )
        extension = extensions.check(app(DESCRIPTOR, protocol=[2]))
        self.assertEqual(extension.status, extensions.INCOMPATIBLE)
        self.assertIn("the table protocol [2]", extension.reasons[0])

    def test_a_broken_descriptor_fails(self):
        cases = {
            "not a dict": (app(["pbta"]), "table_extension isn't a dict"),
            "no api": (
                app({k: v for k, v in DESCRIPTOR.items() if k != "api"}),
                "api",
            ),
            "an unknown field": (app(DESCRIPTOR, urlz="x"), "urlz"),
            "a range it can't read": (app(DESCRIPTOR, api="^1.0"), "PEP 440"),
        }
        for name, (config, text) in cases.items():
            with self.subTest(name):
                extension = extensions.check(config)
                self.assertEqual(extension.status, extensions.FAILED)
                self.assertIn(text, "\n".join(extension.reasons))
        # The app's label stands in for a missing id.
        nameless = app({k: v for k, v in DESCRIPTOR.items() if k != "id"})
        self.assertEqual(extensions.check(nameless).id, "pbta_table")

    def test_failed_wins_over_incompatible(self):
        extension = extensions.check(app(DESCRIPTOR, protocol=[2]), taken={"pbta"})
        self.assertEqual(extension.status, extensions.FAILED)
        self.assertEqual(len(extension.reasons), 2)

    def test_ids_are_one_namespace_with_the_bundled_plugins(self):
        loaded = extensions.load(
            [
                app(DESCRIPTOR),
                app(DESCRIPTOR, label="pbta_copy"),
                app(DESCRIPTOR, label="dice_ext", id="dice"),
            ]
        )
        self.addCleanup(extensions.load)
        self.assertEqual(
            [(ext.app_label, ext.status) for ext in loaded],
            [("pbta_table", "active"), ("pbta_copy", "failed"), ("dice_ext", "failed")],
        )
        self.assertIn("taken", loaded[2].reasons[0])
        self.assertEqual([ext.id for ext in extensions.active()], ["pbta"])

    def test_a_descriptor_that_raises_fails_only_its_extension(self):
        class Broken:
            label = name = "broken_table"

            @property
            def table_extension(self):
                raise RuntimeError("boom")

        with self.assertLogs("taflor_server.extensions", "ERROR"):
            loaded = extensions.load([Broken(), app(DESCRIPTOR)])
        self.addCleanup(extensions.load)
        self.assertEqual(
            [(ext.id, ext.status) for ext in loaded],
            [("broken_table", "failed"), ("pbta", "active")],
        )
        self.assertIn("RuntimeError('boom')", loaded[0].reasons[0])


class LoadedTests(TestCase):
    def test_the_test_extension_is_active_and_mounted(self):
        (extension,) = extensions.all_extensions()
        self.assertEqual(
            (extension.id, extension.app_label, extension.status),
            ("test-extension", "test_extension", "active"),
        )
        response = self.client.get("/x/test-extension/hello/")
        self.assertEqual(response.json(), {"extension": "test-extension"})

    def test_only_active_extensions_are_mounted(self):
        good = extensions.check(
            app(DESCRIPTOR, urls="taflor_server.testing.extension.urls")
        )
        old = extensions.check(
            app(DESCRIPTOR, label="old", id="old", api=">=2", urls="x.urls")
        )
        missing = extensions.check(
            app(DESCRIPTOR, label="gone", id="gone", urls="no_such_module.urls")
        )
        # The package instead of its urls module: it imports but has no urlpatterns.
        package = extensions.check(
            app(
                DESCRIPTOR,
                label="pkg",
                id="pkg",
                urls="taflor_server.testing.extension",
            )
        )
        with (
            mock.patch.object(extensions, "_extensions", [good, old, missing, package]),
            mock.patch.dict(extensions._later_failures),
            self.assertLogs("taflor_server.extensions", "ERROR"),
        ):
            patterns = extensions.url_patterns()
        self.assertEqual([str(pattern.pattern) for pattern in patterns], ["x/pbta/"])
        for extension, error in (
            (missing, "ModuleNotFoundError"),
            (package, "patterns"),
        ):
            with self.subTest(extension.id):
                self.assertEqual(extension.status, extensions.FAILED)
                self.assertIn("can't be mounted", extension.reasons[0])
                self.assertIn(error, extension.reasons[0])

    def test_state_lists_what_the_games_lock_enables(self):
        instance_wide = extensions.check(app(DESCRIPTOR, id="clocks", label="clocks"))
        for_pbta = extensions.check(app(DESCRIPTOR, plugin="pbta"))
        off = extensions.check(app(DESCRIPTOR, id="old", label="old", api=">=2"))
        lock = mock.Mock(ids=lambda: ("dice", "pbta"))
        with mock.patch.object(
            extensions, "_extensions", [instance_wide, for_pbta, off]
        ):
            self.assertEqual(
                extensions.enabled(lock), {"clocks": "1.2.0", "pbta": "1.2.0"}
            )
            lock = mock.Mock(ids=lambda: ("dice",))
            self.assertEqual(extensions.enabled(lock), {"clocks": "1.2.0"})
