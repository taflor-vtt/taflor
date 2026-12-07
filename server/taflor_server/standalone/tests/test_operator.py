"""The operator file taflor.toml, its presets and the precedence env > file > DB > default
(``standalone.operator``, SPEC §2.1, §2.5, §10.10, M2-4)."""

import os
import shutil
import tempfile
import textwrap
import tomllib
from pathlib import Path
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings

from taflor_server.standalone import operator
from taflor_server.standalone.models import (
    InstanceSetting,
    instance_setting,
    instance_setting_lock,
    instance_setting_locked,
)
from taflor_server.standalone.setup.forms import InstanceForm


class OperatorFileMixin:
    """A data directory of its own, no ``TAFLOR_`` variables, and a fresh read of the file."""

    def setUp(self):
        super().setUp()
        self.data = Path(tempfile.mkdtemp(prefix="taflor-operator-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        overridden = override_settings(TABLE_DATA_DIR=self.data, TAFLOR_CONFIG="")
        overridden.enable()
        self.addCleanup(overridden.disable)
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for name in list(os.environ):
            if name.startswith("TAFLOR_") or name == "TABLE_SAFE_MODE":
                del os.environ[name]
        operator.reset()
        self.addCleanup(operator.reset)

    def write(self, text):
        path = self.data / "taflor.toml"
        path.write_text(textwrap.dedent(text), encoding="utf-8")
        operator.reset()
        return path


class PrecedenceTests(OperatorFileMixin, TestCase):
    def test_the_file_beats_the_database_and_reads_as_locked(self):
        InstanceSetting.objects.create(key="instance.name", value="From the wizard")
        self.assertEqual(instance_setting("instance.name"), "From the wizard")
        self.assertFalse(instance_setting_locked("instance.name"))

        self.write("""
            [instance]
            name = "Nordlicht"
        """)
        self.assertEqual(instance_setting("instance.name"), "Nordlicht")
        self.assertTrue(instance_setting_locked("instance.name"))
        self.assertEqual(instance_setting_lock("instance.name"), "taflor.toml")
        # Keys the file leaves out still come from the database or the default.
        self.assertIsNone(instance_setting("instance.public_url"))
        self.assertFalse(instance_setting_locked("instance.public_url"))

    def test_env_beats_the_file(self):
        self.write("""
            [instance]
            name = "Nordlicht"
        """)
        os.environ["TAFLOR_INSTANCE_NAME"] = "Südwind"
        self.assertEqual(instance_setting("instance.name"), "Südwind")
        self.assertEqual(instance_setting_lock("instance.name"), "TAFLOR_INSTANCE_NAME")

    def test_text_stays_text(self):
        self.write("""
            [instance]
            name = "2026"
        """)
        self.assertEqual(instance_setting("instance.name"), "2026")

    def test_the_file_path_from_taflor_config(self):
        elsewhere = self.data / "etc" / "operator.toml"
        elsewhere.parent.mkdir()
        elsewhere.write_text('[instance]\nname = "Elsewhere"\n', encoding="utf-8")
        with override_settings(TAFLOR_CONFIG=str(elsewhere)):
            self.assertEqual(instance_setting("instance.name"), "Elsewhere")

    def test_no_file_sets_nothing(self):
        self.assertEqual(operator.operator().values, {})
        self.assertEqual(instance_setting("instance.name", "Taflor"), "Taflor")

    def test_the_setup_form_shows_a_file_key_as_set_by_the_operator(self):
        self.write("""
            [instance]
            name = "Nordlicht"
        """)
        form = InstanceForm(values={"name": "ignored"})
        self.assertTrue(form.fields["name"].disabled)
        self.assertEqual(
            form.fields["name"].help_text, "Set by the operator in taflor.toml."
        )
        self.assertFalse(form.fields["public_url"].disabled)


class FileErrorTests(OperatorFileMixin, TestCase):
    def assert_refused(self, text, *parts):
        path = self.write(text)
        with self.assertRaises(ImproperlyConfigured) as caught:
            operator.check_at_start()
        message = str(caught.exception)
        self.assertIn(str(path), message)
        for part in parts:
            self.assertIn(part, message)

    def test_toml_that_doesnt_parse_names_the_line(self):
        self.assert_refused(
            """
            [instance]
            name = "Nordlicht
        """,
            "line 3",
        )

    def test_an_unknown_key_names_the_line_and_the_known_keys(self):
        self.assert_refused(
            """
            [instance]
            name = "Nordlicht"
            colour = "blue"
        """,
            "line 4",
            "instance.colour is no setting",
            "instance.name",
        )

    def test_an_unknown_section(self):
        self.assert_refused(
            """
            [themes]
            dark = true
        """,
            "line 3",
            "themes.dark is no setting",
        )

    def test_a_key_outside_a_section(self):
        self.assert_refused(
            """
            name = "Nordlicht"
        """,
            "line 2",
            "no section",
        )

    def test_a_number_where_text_is_meant(self):
        self.assert_refused(
            """
            [instance]
            name = 2026
        """,
            "line 3",
            "instance.name must be text in quotes",
        )

    def test_wrong_types_and_choices(self):
        for text, part in (
            ('[plugins]\nsources = "bundled"\n', "plugins.sources must be a list"),
            ('[plugins]\nsources = ["bundled", 3]\n', "plugins.sources must be a list"),
            ('[plugins]\nsources = ["ftp"]\n', "'ftp' isn't one of"),
            ('[plugins]\nmax_archive_mb = "50"\n', "must be a whole number"),
            ("[plugins]\nmax_archive_mb = true\n", "must be a whole number"),
            ('[security]\nsafe_mode = "yes"\n', "must be true or false"),
            ('[plugins]\nplugin_csp = "maybe"\n', "isn't one of allow, deny"),
            ('[setup]\npreset = "cheap"\n', "isn't one of hosted"),
        ):
            with self.subTest(text=text):
                self.assert_refused(text, part, "line 2")

    def test_a_broken_file_stops_the_start(self):
        from django.apps import apps

        self.write("[instance\n")
        with self.assertRaises(ImproperlyConfigured):
            apps.get_app_config("taflor_standalone").ready()


class PresetTests(OperatorFileMixin, TestCase):
    def test_hosted(self):
        self.write("""
            [setup]
            preset = "hosted"
        """)
        policy = operator.plugin_policy()
        self.assertEqual(policy["plugins"]["sources"], ["bundled", "catalog"])
        self.assertEqual(
            policy["plugins"]["allow_tiers"], ["content", "skin", "iframe"]
        )
        self.assertNotIn("module", policy["plugins"]["allow_tiers"])
        self.assertEqual(policy["plugins"]["plugin_csp"], "deny")
        self.assertEqual(instance_setting_lock("plugins.sources"), "preset hosted")
        # What the preset leaves out keeps the standalone default, unlocked.
        self.assertEqual(policy["plugins"]["max_archive_mb"], 50)
        self.assertFalse(instance_setting_locked("plugins.max_archive_mb"))

    def test_the_file_overrides_its_preset(self):
        self.write("""
            [setup]
            preset = "hosted"

            [plugins]
            plugin_csp = "allow"
        """)
        self.assertEqual(operator.plugin_policy()["plugins"]["plugin_csp"], "allow")
        self.assertEqual(instance_setting_lock("plugins.plugin_csp"), "taflor.toml")
        self.assertEqual(instance_setting_lock("plugins.sources"), "preset hosted")

    def test_hosted_toml_is_the_policys_hosted_defaults(self):
        from taflor_server.installs.policy import HOSTED_DEFAULTS

        self.write("""
            [setup]
            preset = "hosted"
        """)
        self.assertEqual(operator.plugin_policy(), HOSTED_DEFAULTS)

    def test_every_preset_parses(self):
        for path in operator.PRESETS_DIR.glob("*.toml"):
            with self.subTest(preset=path.stem):
                operator.parse(path.read_text(encoding="utf-8"), path)
                tomllib.loads(path.read_text(encoding="utf-8"))


class PolicyTests(OperatorFileMixin, TestCase):
    def test_the_standalone_defaults(self):
        self.assertEqual(operator.plugin_policy(), operator.STANDALONE_DEFAULTS)

    def test_every_source_by_its_type(self):
        InstanceSetting.objects.create(
            key="plugins.gm_may_install", value=["content", "skin"]
        )
        InstanceSetting.objects.create(key="plugins.max_archive_mb", value=20)
        self.write("""
            [plugins]
            catalogs = ["https://plugins.example.org/index.json"]
            max_archive_mb = 30
        """)
        os.environ["TAFLOR_PLUGINS_MAX_ARCHIVE_MB"] = "40"
        os.environ["TABLE_SAFE_MODE"] = "1"
        with self.assertNumQueries(1):
            policy = operator.plugin_policy()
        self.assertEqual(policy["plugins"]["gm_may_install"], ["content", "skin"])
        self.assertEqual(
            policy["plugins"]["catalogs"], ["https://plugins.example.org/index.json"]
        )
        self.assertEqual(policy["plugins"]["max_archive_mb"], 40)
        self.assertIs(policy["security"]["safe_mode"], True)
        self.assertEqual(set(policy), {"plugins", "security"})
        self.assertEqual(
            set(policy["plugins"]), set(operator.STANDALONE_DEFAULTS["plugins"])
        )

    def test_env_that_doesnt_fit_is_ignored(self):
        os.environ["TAFLOR_PLUGINS_MAX_ARCHIVE_MB"] = "fifty"
        os.environ["TAFLOR_PLUGINS_SOURCES"] = "bundled,ftp"
        os.environ["TABLE_SAFE_MODE"] = "perhaps"
        with self.assertLogs("taflor_server.standalone.operator", "WARNING") as logs:
            policy = operator.plugin_policy()
        self.assertEqual(policy, operator.STANDALONE_DEFAULTS)
        self.assertEqual(len(logs.records), 3)

    def test_process_variables_are_no_settings(self):
        os.environ["TAFLOR_PLUGIN_BUNDLES"] = "off"
        os.environ["TAFLOR_CONFIG"] = "/elsewhere.toml"
        self.assertEqual(operator.plugin_policy(), operator.STANDALONE_DEFAULTS)
        for name in operator.PROCESS_ENV:
            self.assertFalse(
                any(name in operator.env_names(key) for key in operator.KEYS), name
            )

    def test_setup_keys_come_only_from_the_file(self):
        os.environ["TAFLOR_SETUP_PRESET"] = "hosted"
        InstanceSetting.objects.create(key="setup.preset", value="hosted")
        self.assertIsNone(instance_setting("setup.preset"))
        self.assertFalse(instance_setting_locked("setup.preset"))
