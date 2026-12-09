"""The unattended setup (``standalone.setup.unattended``), secrets from files and the generated
secret key (``standalone.environment``)."""

import io
import os
import shutil
import stat
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from taflor_server.standalone import environment, operator
from taflor_server.standalone.management.commands import serve
from taflor_server.standalone.models import InstanceSetting, instance_setting
from taflor_server.standalone.setup import state, unattended

User = get_user_model()
PASSWORD = "Lantern-Harbour-42"


class TempDirMixin:
    def setUp(self):
        super().setUp()
        self.dir = Path(tempfile.mkdtemp(prefix="taflor-unattended-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def secret(self, name, text):
        path = self.dir / name
        path.write_text(text)
        return str(path)


class EnvValueTests(TempDirMixin, SimpleTestCase):
    def test_the_variable_or_the_file(self):
        self.assertEqual(environment.env_value("X", {}), "")
        self.assertEqual(environment.env_value("X", {"X": "plain"}), "plain")
        path = self.secret("x", "from a file\n")
        self.assertEqual(environment.env_value("X", {"X_FILE": path}), "from a file")
        # Only one line break goes: a value may end in spaces or have more lines.
        path = self.secret("y", "two\nlines \n")
        self.assertEqual(environment.env_value("X", {"X_FILE": path}), "two\nlines ")
        # An empty X_FILE counts as unset.
        self.assertEqual(environment.env_value("X", {"X": "a", "X_FILE": ""}), "a")

    def test_both_or_a_missing_file_stop_the_start(self):
        path = self.secret("x", "s")
        with self.assertRaisesRegex(ImproperlyConfigured, "Set X or X_FILE, not both"):
            environment.env_value("X", {"X": "s", "X_FILE": path})
        missing = str(self.dir / "missing")
        with self.assertRaisesRegex(ImproperlyConfigured, "X_FILE names .*missing"):
            environment.env_value("X", {"X_FILE": missing})


class StoredSecretKeyTests(TempDirMixin, SimpleTestCase):
    def test_generated_once_then_read(self):
        data = self.dir / "data"
        key = environment.stored_secret_key(data)
        path = data / environment.SECRET_KEY_FILE_NAME
        self.assertGreaterEqual(len(key), 50)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(environment.stored_secret_key(data), key)
        self.assertEqual([p.name for p in data.iterdir()], ["secret-key"])

    def test_an_existing_key_is_used(self):
        (self.dir / "secret-key").write_text("the operator's key\n")
        self.assertEqual(environment.stored_secret_key(self.dir), "the operator's key")

    def test_an_empty_or_unusable_file_stops_the_start(self):
        (self.dir / "secret-key").write_text("\n")
        with self.assertRaisesRegex(ImproperlyConfigured, "is empty"):
            environment.stored_secret_key(self.dir)
        blocked = self.dir / "file"
        blocked.write_text("")
        with self.assertRaisesRegex(ImproperlyConfigured, "Set SECRET_KEY"):
            environment.stored_secret_key(blocked / "data")


class FromEnvFileTests(TempDirMixin, SimpleTestCase):
    def test_an_instance_setting_from_a_file(self):
        path = self.secret("token", "ghp_secret\n")
        with mock.patch.dict(os.environ, {"TAFLOR_PLUGINS_GITHUB_TOKEN_FILE": path}):
            self.assertEqual(
                operator.from_env("plugins.github_token"),
                ("ghp_secret", "TAFLOR_PLUGINS_GITHUB_TOKEN"),
            )

    def test_a_file_that_cant_be_read_stops_the_start(self):
        with (
            mock.patch.dict(
                os.environ, {"TAFLOR_INSTANCE_NAME_FILE": str(self.dir / "missing")}
            ),
            self.assertRaisesRegex(ImproperlyConfigured, "TAFLOR_INSTANCE_NAME_FILE"),
        ):
            operator.check_at_start()


class UnattendedTestCase(TempDirMixin, TestCase):
    """A new instance (no ``setup.completed_at``) without any ``TAFLOR_`` variable."""

    def setUp(self):
        super().setUp()
        overrides = override_settings(
            TABLE_DATA_DIR=self.dir, MEDIA_ROOT=self.dir / "media"
        )
        overrides.enable()
        self.addCleanup(overrides.disable)
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in list(os.environ):
            if key.startswith("TAFLOR_"):
                del os.environ[key]
        state.forget()
        self.addCleanup(state.forget)
        InstanceSetting.objects.filter(key__startswith="setup.").delete()

    def admin_env(self, **values):
        env = {"TAFLOR_ADMIN_USERNAME": "ada", "TAFLOR_ADMIN_PASSWORD": PASSWORD}
        env.update(values)
        return mock.patch.dict(
            os.environ, {k: v for k, v in env.items() if v is not None}
        )


class ApplyTests(UnattendedTestCase):
    def test_without_the_variables_nothing_happens(self):
        self.assertIsNone(unattended.apply())
        self.assertFalse(state.ever_completed_or_reset())

    def test_creates_the_administrator_and_completes_setup(self):
        with self.admin_env(TAFLOR_ADMIN_EMAIL="ada@example.org"):
            done = unattended.apply()
        self.assertIn("created the administrator 'ada'", done)
        ada = User.objects.get(username="ada")
        self.assertTrue(ada.is_superuser and ada.is_staff)
        self.assertEqual(ada.email, "ada@example.org")
        self.assertTrue(ada.check_password(PASSWORD))
        self.assertTrue(state.is_complete())
        self.assertFalse(state.token_issued())

    def test_every_later_start_changes_nothing(self):
        with self.admin_env():
            unattended.apply()
            ada = User.objects.get(username="ada")
            ada.set_password("Changed-On-The-Instance-7")
            ada.save()
            completed = state.completed_at()
            self.assertIsNone(unattended.apply())
        ada.refresh_from_db()
        self.assertTrue(ada.check_password("Changed-On-The-Instance-7"))
        self.assertEqual(state.completed_at(), completed)
        # Another name later creates no second administrator.
        with self.admin_env(TAFLOR_ADMIN_USERNAME="bob"):
            self.assertIsNone(unattended.apply())
        self.assertFalse(User.objects.filter(username="bob").exists())

    def test_a_reset_wizard_stays_open(self):
        state.reset()
        with self.admin_env():
            self.assertIsNone(unattended.apply())
        self.assertFalse(state.is_complete())
        self.assertFalse(User.objects.filter(username="ada").exists())

    def test_an_open_wizard_that_never_finished_is_completed(self):
        state.ensure_token()
        with self.admin_env():
            unattended.apply()
        self.assertTrue(state.is_complete())
        self.assertFalse((self.dir / "setup-token").exists())

    def test_an_existing_administrator_needs_no_password(self):
        User.objects.create_superuser("ada", password=PASSWORD)
        with self.admin_env(TAFLOR_ADMIN_PASSWORD=None):
            self.assertIn("exists already", unattended.apply())
        self.assertTrue(state.is_complete())

    def test_the_password_from_a_file(self):
        path = self.secret("admin-password", PASSWORD + "\n")
        with self.admin_env(
            TAFLOR_ADMIN_PASSWORD=None, TAFLOR_ADMIN_PASSWORD_FILE=path
        ):
            unattended.apply()
        self.assertTrue(User.objects.get(username="ada").check_password(PASSWORD))

    def test_variables_that_cant_be_followed_change_nothing(self):
        User.objects.create_user("eve", password=PASSWORD)
        cases = (
            ({"TAFLOR_ADMIN_PASSWORD": None}, "needs its password"),
            ({"TAFLOR_ADMIN_PASSWORD": "12345678"}, "TAFLOR_ADMIN_PASSWORD: "),
            ({"TAFLOR_ADMIN_EMAIL": "nope"}, "no e-mail address"),
            ({"TAFLOR_ADMIN_USERNAME": "bad name!"}, "TAFLOR_ADMIN_USERNAME: "),
            ({"TAFLOR_ADMIN_USERNAME": "eve"}, "isn't an administrator"),
        )
        for values, message in cases:
            with (
                self.subTest(values=values),
                self.admin_env(**values),
                self.assertRaisesRegex(unattended.UnattendedError, message),
            ):
                unattended.apply()
        self.assertFalse(User.objects.filter(is_superuser=True).exists())
        self.assertFalse(state.ever_completed_or_reset())

    def test_instance_settings_come_from_env(self):
        with self.admin_env(
            TAFLOR_INSTANCE_NAME="Nordlicht",
            TAFLOR_INSTANCE_PUBLIC_URL="https://table.example.org",
            TAFLOR_AUTH_METHODS="password",
        ):
            unattended.apply()
            self.assertEqual(instance_setting("instance.name"), "Nordlicht")
            self.assertEqual(instance_setting("auth.methods"), ["password"])


@mock.patch.dict(os.environ, {"TAFLOR_WORKERS": ""})
@override_settings(REDIS_URL="")
class CommandTests(UnattendedTestCase):
    def run_command(self, *args):
        out = io.StringIO()
        call_command(*args, stdout=out)
        return out.getvalue()

    def test_serve_completes_setup_and_prints_no_token(self):
        with self.admin_env(), mock.patch.object(serve.Command, "exec"):
            out = self.run_command("serve")
        self.assertIn("Unattended setup: created the administrator 'ada'.", out)
        self.assertNotIn("setup token", out)
        self.assertFalse((self.dir / "setup-token").exists())

    def test_serve_stops_for_variables_it_cant_follow(self):
        with (
            self.admin_env(TAFLOR_ADMIN_PASSWORD="short"),
            mock.patch.object(serve.Command, "exec") as exec_,
            self.assertRaises(CommandError) as raised,
        ):
            self.run_command("serve")
        self.assertEqual(raised.exception.returncode, serve.EXIT_CONFIG)
        self.assertIn("TAFLOR_ADMIN_PASSWORD", str(raised.exception))
        exec_.assert_not_called()

    def test_setup_apply(self):
        with self.assertRaisesRegex(CommandError, "Set TAFLOR_ADMIN_USERNAME"):
            self.run_command("setup", "apply")
        with self.admin_env():
            self.assertIn("Setup is complete.", self.run_command("setup", "apply"))
            self.assertIn("Nothing to do", self.run_command("setup", "apply"))


class SettingsTests(SimpleTestCase):
    def test_the_settings_read_their_secrets_through_env_value(self):
        source = (Path(__file__).resolve().parents[1] / "settings.py").read_text()
        for name in (
            "SECRET_KEY",
            "DATABASE_PASSWORD",
            "REDIS_URL",
            "EMAIL_URL",
            "POLY_PIZZA_API_KEY",
            "SKETCHFAB_API_TOKEN",
        ):
            with self.subTest(name=name):
                self.assertIn(f'env_value("{name}")', source)
                self.assertNotIn(f'os.environ.get("{name}"', source)
