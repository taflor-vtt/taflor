"""The console script ``taflor`` (``standalone.cli``), its commands, the setup state
(``standalone.setup.state``) and the image entrypoint (M1-5)."""

import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from taflor_server.standalone import checks, cli
from taflor_server.standalone.management.commands import backup, serve
from taflor_server.standalone.models import InstanceSetting
from taflor_server.standalone.setup import state

SERVER = Path(__file__).resolve().parents[3]
ENTRYPOINT = SERVER / "docker" / "entrypoint.sh"


class TempDataDirMixin:
    def setUp(self):
        super().setUp()
        self.data = Path(tempfile.mkdtemp(prefix="taflor-cli-"))
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        settings = override_settings(
            TABLE_DATA_DIR=self.data, MEDIA_ROOT=self.data / "media"
        )
        settings.enable()
        self.addCleanup(settings.disable)

    def run_command(self, *args, stdin=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdin", stdin or io.StringIO()):
            call_command(*args, stdout=out, stderr=err)
        return out.getvalue()


class SetupStateTests(TempDataDirMixin, TestCase):
    def test_open_by_default_with_a_token_kept_over_restarts(self):
        self.assertFalse(state.is_complete())
        token = state.ensure_token()
        self.assertEqual(len(token), 43)
        path = self.data / "setup-token"
        self.assertEqual(path.read_text(), token + "\n")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        # Only the digest is stored.
        stored = InstanceSetting.objects.get(key=state.TOKEN_DIGEST).value
        self.assertEqual(stored, state.digest(token))
        self.assertNotIn(
            token, str(InstanceSetting.objects.values_list("value", flat=True))
        )
        self.assertTrue(state.check_token(token))
        self.assertFalse(state.check_token(token[:-1]))
        self.assertFalse(state.check_token(""))
        self.assertFalse(state.check_token(None))
        # A restart prints the same token.
        self.assertEqual(state.ensure_token(), token)

    def test_a_lost_or_changed_file_gets_a_new_token(self):
        first = state.ensure_token()
        (self.data / "setup-token").unlink()
        second = state.ensure_token()
        self.assertNotEqual(first, second)
        self.assertFalse(state.check_token(first))
        (self.data / "setup-token").write_text("forged\n")
        third = state.ensure_token()
        self.assertNotIn(third, (second, "forged"))
        self.assertTrue(state.check_token(third))

    def test_complete_locks_and_reset_reopens(self):
        token = state.ensure_token()
        done = state.complete()
        self.assertEqual(state.completed_at(), done)
        self.assertFalse(state.check_token(token))
        self.assertFalse((self.data / "setup-token").exists())
        self.assertIsNone(state.ensure_token())
        # A leftover file goes once setup is complete.
        (self.data / "setup-token").write_text("old\n")
        state.ensure_token()
        self.assertFalse((self.data / "setup-token").exists())
        new = state.reset()
        self.assertFalse(state.is_complete())
        self.assertTrue(state.check_token(new))
        self.assertEqual(state.ensure_token(), new)


class SetupCommandTests(TempDataDirMixin, TestCase):
    def test_reset_and_status(self):
        state.complete()
        self.assertTrue(self.run_command("setup", "status").startswith("completed at "))
        out = self.run_command("setup", "reset")
        token = (self.data / "setup-token").read_text().strip()
        self.assertIn(token, out)
        self.assertTrue(state.check_token(token))
        self.assertEqual(self.run_command("setup", "status"), "open\n")

    def test_an_action_is_required(self):
        with self.assertRaises(CommandError):
            call_command("setup")


@mock.patch.dict(os.environ, {"TAFLOR_WORKERS": ""})
class ServeTests(TempDataDirMixin, TestCase):
    def serve(self, *args):
        with mock.patch.object(serve.Command, "exec") as exec_:
            out = self.run_command("serve", *args)
        (command,) = exec_.call_args.args
        return out, command

    @override_settings(REDIS_URL="")
    def test_one_worker_and_the_token(self):
        out, command = self.serve()
        self.assertEqual(
            command[1:],
            [
                "-m",
                "hypercorn",
                "--bind",
                "127.0.0.1:8000",
                "--workers",
                "1",
                "taflor_server.standalone.asgi:application",
            ],
        )
        token = (self.data / "setup-token").read_text().strip()
        self.assertIn(token, out)
        # A first start makes the data directory, as a pip install has none yet.
        fresh = self.data / "fresh"
        with override_settings(TABLE_DATA_DIR=fresh):
            self.serve()
        self.assertTrue((fresh / "setup-token").is_file())
        state.complete()
        out, command = self.serve("--bind", "0.0.0.0:9000")
        self.assertNotIn("setup token", out)
        self.assertIn("0.0.0.0:9000", command)

    @override_settings(REDIS_URL="")
    def test_more_workers_need_redis(self):
        for args, env in ((("--workers", "2"), ""), ((), "3")):
            with (
                self.subTest(args=args, env=env),
                mock.patch.dict(os.environ, {"TAFLOR_WORKERS": env}),
                self.assertRaises(CommandError) as raised,
            ):
                self.serve(*args)
            self.assertEqual(raised.exception.returncode, serve.EXIT_CONFIG)
            self.assertIn("need REDIS_URL", str(raised.exception))

    @override_settings(REDIS_URL="redis://redis:6379/0")
    def test_workers_with_redis(self):
        _, command = self.serve("--workers", "3")
        self.assertEqual(command[command.index("--workers") + 1], "3")

    @override_settings(REDIS_URL="")
    def test_migrate_after_the_worker_check(self):
        with mock.patch(f"{serve.__name__}.call_command") as migrate:
            with self.assertRaises(CommandError):
                self.serve("--migrate", "--workers", "2")
            migrate.assert_not_called()
            self.serve("--migrate")
        first = migrate.call_args_list[0]
        self.assertEqual(first.args, ("migrate",))
        self.assertIs(first.kwargs["interactive"], False)
        # The preinstalled plugins after the migrations (SPEC §10.10).
        last = migrate.call_args_list[-1]
        self.assertEqual(last.args, ("taflor_plugins_preinstall",))

    def test_the_start_prunes_the_audit_log(self):
        from datetime import timedelta

        from django.utils import timezone

        from taflor_server.models import AuditEntry

        old = AuditEntry.objects.create(
            action="login", at=timezone.now() - timedelta(days=366)
        )
        recent = AuditEntry.objects.create(
            action="login", at=timezone.now() - timedelta(days=364)
        )
        out, _ = self.serve()
        self.assertFalse(AuditEntry.objects.filter(pk=old.pk).exists())
        self.assertTrue(AuditEntry.objects.filter(pk=recent.pk).exists())
        self.assertIn("Deleted 1 audit rows older than 365 days.", out)

    def test_bad_worker_counts(self):
        for value in ("two", "0", "-1", ""):
            with self.subTest(value=value), self.assertRaises(CommandError) as raised:
                self.serve("--workers", value)
            self.assertEqual(raised.exception.returncode, serve.EXIT_CONFIG)


class DoctorTests(TempDataDirMixin, TestCase):
    def test_all_well(self):
        out = self.run_command("doctor")
        lines = out.splitlines()
        for name in ("database", "migrations", "data_dir", "disk", "redis"):
            self.assertTrue(
                any(line.split()[:2] == ["ok", name] for line in lines), out
            )
        # The CI's process-model job runs the tests with REDIS_URL.
        model = "multi process" if settings.REDIS_URL else "single process"
        self.assertIn(f"process model: {model}", out)
        self.assertIn("setup: open", out)

    def test_before_the_first_start_it_makes_the_data_dir(self):
        target = self.data / "fresh"
        with override_settings(TABLE_DATA_DIR=target, MEDIA_ROOT=target / "media"):
            out = self.run_command("doctor")
        self.assertTrue(target.is_dir())
        self.assertIn(f"ok    data_dir    {target}", out)
        self.assertTrue(any(line.startswith("ok    disk") for line in out.splitlines()))

    def test_a_failing_check_with_its_fix(self):
        # A data directory it can't make, such as below a folder of another user.
        for image, fix in (
            ("", "fix: Create the directory"),
            ("1", "fix: Mount a volume"),
        ):
            with (
                self.subTest(image=image),
                override_settings(TABLE_DATA_DIR=self.data / "gone"),
                mock.patch.object(checks, "make_data_dir"),
                mock.patch.dict(os.environ, {"TAFLOR_IMAGE": image}),
            ):
                out = io.StringIO()
                with self.assertRaises(CommandError):
                    call_command("doctor", stdout=out)
                text = out.getvalue()
                self.assertIn("fail  data_dir", text)
                self.assertIn(fix, text)


class CreateAdminTests(TempDataDirMixin, TestCase):
    def test_from_stdin(self):
        out = self.run_command(
            "createadmin",
            "olga",
            "--email",
            "olga@example.org",
            "--password-stdin",
            stdin=io.StringIO("a long enough passphrase\n"),
        )
        self.assertIn("olga", out)
        user = get_user_model().objects.get(username="olga")
        self.assertTrue(user.is_superuser and user.is_staff)
        self.assertTrue(user.check_password("a long enough passphrase"))

    def test_refusals(self):
        get_user_model().objects.create_user("taken")
        cases = (
            (
                ("taken", "--password-stdin"),
                "a long enough passphrase\n",
                "exists already",
            ),
            (("weak", "--password-stdin"), "123\n", "too short"),
            (("empty", "--password-stdin"), "\n", "empty"),
            (("mail", "--email", "nope", "--password-stdin"), "x" * 20, "no e-mail"),
            (("notty",), "", "--password-stdin"),
        )
        for args, stdin, message in cases:
            with self.subTest(args=args), self.assertRaises(CommandError) as raised:
                self.run_command("createadmin", *args, stdin=io.StringIO(stdin))
            self.assertIn(message, str(raised.exception))
        self.assertEqual(get_user_model().objects.filter(is_superuser=True).count(), 0)


class BackupTests(TempDataDirMixin, TestCase):
    def setUp(self):
        super().setUp()
        (self.data / "media" / "table").mkdir(parents=True)
        (self.data / "media" / "table" / "a.png").write_bytes(b"\x89PNG")

    def fake_dump(self, command, env, **kwargs):
        self.dumped = (command, env)
        path = next(arg for arg in command if arg.startswith("--file=")).removeprefix(
            "--file="
        )
        Path(path).write_bytes(b"PGDMP")
        return subprocess.CompletedProcess(command, 0, "", "")

    @mock.patch("shutil.which", return_value="/usr/bin/pg_dump")
    def test_archive_with_dump_and_media(self, _):
        with mock.patch("subprocess.run", side_effect=self.fake_dump):
            out = self.run_command("backup")
        (archive,) = (self.data / "backups").glob("taflor-*.tar")
        self.assertIn(str(archive), out)
        self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.data / "backups").stat().st_mode & 0o777, 0o700)
        with tarfile.open(archive) as tar:
            names = tar.getnames()
            self.assertEqual(tar.extractfile(backup.DUMP_NAME).read(), b"PGDMP")
        self.assertIn("media/table/a.png", names)
        # Nothing but the archive is left behind.
        self.assertEqual(list((self.data / "backups").iterdir()), [archive])
        command, env = self.dumped
        self.assertIn("--format=custom", command)
        self.assertFalse(
            any("password" in arg.lower() for arg in command[1:] if "=" in arg)
        )

    @mock.patch("shutil.which", return_value="/usr/bin/pg_dump")
    def test_failures(self, _):
        failed = subprocess.CompletedProcess([], 1, "", "server version mismatch")
        with (
            mock.patch("subprocess.run", return_value=failed),
            self.assertRaises(CommandError) as raised,
        ):
            self.run_command("backup")
        self.assertIn("server version mismatch", str(raised.exception))
        self.assertEqual(list((self.data / "backups").iterdir()), [])
        with self.assertRaises(CommandError) as raised:
            self.run_command("backup", "--output", str(self.data / "media" / "b"))
        self.assertIn("inside MEDIA_ROOT", str(raised.exception))
        with (
            mock.patch("shutil.which", return_value=None),
            self.assertRaises(CommandError),
        ):
            self.run_command("backup")

    @mock.patch("shutil.which", return_value="/usr/bin/pg_dump")
    def test_an_archive_without_uploads_has_an_empty_media_folder(self, _):
        shutil.rmtree(self.data / "media")
        with mock.patch("subprocess.run", side_effect=self.fake_dump):
            self.run_command("backup")
        (archive,) = (self.data / "backups").glob("taflor-*.tar")
        with tarfile.open(archive) as tar:
            self.assertEqual(tar.getnames(), [backup.DUMP_NAME, backup.MEDIA_NAME])
            self.assertTrue(tar.getmember(backup.MEDIA_NAME).isdir())

    @mock.patch("shutil.which", return_value="/usr/bin/pg_dump")
    def test_keep_deletes_all_but_the_newest_archives(self, _):
        folder = self.data / "backups"
        folder.mkdir(mode=0o700)
        older = [folder / f"taflor-2020010{day}-030000.tar" for day in range(1, 5)]
        for path in older:
            path.write_bytes(b"old")
        others = [folder / "notes.txt", folder / "taflor-manual.tar"]
        for path in others:
            path.write_text("mine")
        with mock.patch("subprocess.run", side_effect=self.fake_dump):
            out = self.run_command("backup", "--keep", "2")
        (new,) = (path for path in folder.glob("taflor-2*.tar") if path not in older)
        self.assertEqual(sorted(folder.glob("taflor-2*.tar")), [older[-1], new])
        for path in older[:-1]:
            self.assertIn(f"Deleted {path}.", out)
        self.assertTrue(all(path.exists() for path in others))
        for keep in ("0", "-1"):
            with self.subTest(keep=keep), self.assertRaises(CommandError):
                self.run_command("backup", "--keep", keep)

    def test_real_pg_dump(self):
        if not shutil.which("pg_dump"):
            self.skipTest("no pg_dump here; the image run covers it")
        try:
            self.run_command("backup")
        except CommandError as error:
            if "version mismatch" in str(error):
                self.skipTest(f"pg_dump older than the server: {error}")
            raise
        (archive,) = (self.data / "backups").glob("taflor-*.tar")
        with tarfile.open(archive) as tar:
            dump = tar.extractfile(backup.DUMP_NAME).read()
        self.assertTrue(dump.startswith(b"PGDMP"))


class MainTests(SimpleTestCase):
    def test_usage_and_unknown_commands(self):
        with mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(cli.main(["--help"]), 0)
        self.assertIn("createadmin", out.getvalue())
        with mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli.main([]), 2)
        with mock.patch("sys.stderr", io.StringIO()) as err:
            self.assertEqual(cli.main(["runserver"]), 2)
            self.assertEqual(cli.main(["manage"]), 2)
        self.assertIn("unknown command 'runserver'", err.getvalue())

    def test_dispatch(self):
        with mock.patch("django.core.management.execute_from_command_line") as run:
            self.assertEqual(cli.main(["doctor"]), 0)
            run.assert_called_with(["taflor", "doctor"])
            cli.main(["migrate"])
            run.assert_called_with(["taflor", "migrate", "--noinput"])
            cli.main(["manage", "shell", "-c", "1"])
            run.assert_called_with(["taflor", "shell", "-c", "1"])
            run.side_effect = SystemExit(1)
            self.assertEqual(cli.main(["doctor"]), 1)
            run.side_effect = ImproperlyConfigured("Set SECRET_KEY.")
            with mock.patch("sys.stderr", io.StringIO()) as err:
                self.assertEqual(cli.main(["doctor"]), 1)
            self.assertEqual(err.getvalue(), "taflor: Set SECRET_KEY.\n")

    def test_help_of_each_command(self):
        for command in (
            "serve",
            "migrate",
            "createadmin",
            "setup",
            "doctor",
            "backup",
            "plugin",
        ):
            with (
                self.subTest(command=command),
                mock.patch("sys.stdout", io.StringIO()) as out,
            ):
                self.assertEqual(cli.main([command, "--help"]), 0)
            self.assertIn(f"usage: taflor {command}", out.getvalue())
        with mock.patch("sys.stdout", io.StringIO()) as out:
            self.assertEqual(cli.main(["safe-mode", "--help"]), 0)
        self.assertIn("usage: taflor safe_mode", out.getvalue())


class ImageTests(SimpleTestCase):
    def test_restore_into_an_empty_database(self):
        # --clean leaves a newer release's tables behind, and the next migrate fails.
        text = backup.Command.help
        self.assertNotIn("--clean ", text.replace("no --clean:", ""))
        self.assertIn("dropdb", text)
        self.assertIn("createdb", text)
        # The archive is checked before the database is dropped.
        self.assertLess(text.index("tar -tf"), text.index("dropdb"))

    def test_the_pgdg_key_is_committed(self):
        dockerfile = (SERVER / "Dockerfile").read_text()
        key = SERVER / "docker" / "apt.postgresql.org.asc"
        self.assertTrue(
            key.read_text().startswith("-----BEGIN PGP PUBLIC KEY BLOCK-----")
        )
        self.assertIn("COPY server/docker/apt.postgresql.org.asc", dockerfile)
        self.assertNotIn("curl", dockerfile)

    def test_tini_is_pid_1(self):
        # The supervisor of `taflor serve` waits only for its own hypercorn. Workers whose
        # hypercorn ended are orphans, and PID 1 has to reap them (RC-FIX1).
        dockerfile = (SERVER / "Dockerfile").read_text()
        self.assertIn(
            'ENTRYPOINT ["/usr/bin/tini", "-s", "--", "/usr/local/lib/taflor/entrypoint.sh"]',
            dockerfile,
        )
        self.assertRegex(dockerfile, r"apt-get install[^\n]*\\\n\s+tini")

    def test_the_wheel_has_every_template_and_static_file(self):
        # A template the wheel leaves out is a 500 in the image only.
        config = tomllib.loads((SERVER / "pyproject.toml").read_text())["tool"][
            "setuptools"
        ]

        def matched(table):
            files = set()
            for package, patterns in table.items():
                base = SERVER / package.replace(".", "/")
                for pattern in patterns:
                    files.update(path for path in base.glob(pattern) if path.is_file())
            return files

        shipped = matched(config["package-data"]) - matched(
            config["exclude-package-data"]
        )
        package = SERVER / "taflor_server"
        wanted = {
            path
            for folder in ("templates", "static")
            for directory in package.rglob(folder)
            if directory.is_dir()
            and "tests" not in directory.relative_to(package).parts
            for path in directory.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        }
        wanted -= matched(config["exclude-package-data"])
        self.assertEqual(sorted(map(str, wanted - shipped)), [])


class EntrypointTests(SimpleTestCase):
    """The image's entrypoint, with ``taflor`` replaced by a stub that prints its arguments."""

    def run_entrypoint(self, *args, sync_fails=False):
        bin_dir = Path(tempfile.mkdtemp(prefix="taflor-entry-"))
        self.addCleanup(shutil.rmtree, bin_dir, ignore_errors=True)
        stub = bin_dir / "taflor"
        fail = (
            'if [ "$1 $2" = "extension sync" ]; then exit 1; fi\n' if sync_fails else ""
        )
        stub.write_text(f'#!/bin/sh\necho "taflor $*"\n{fail}')
        stub.chmod(0o755)
        return subprocess.run(
            ["sh", str(ENTRYPOINT), *args],
            env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_serve_syncs_the_extensions_migrates_then_serves(self):
        for args in ((), ("serve",)):
            with self.subTest(args=args):
                done = self.run_entrypoint(*args)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(
                    done.stdout,
                    "taflor extension sync\ntaflor serve --migrate --bind 0.0.0.0:8000\n",
                )
        done = self.run_entrypoint("serve", "--workers", "2")
        self.assertEqual(
            done.stdout,
            "taflor extension sync\n"
            "taflor serve --migrate --bind 0.0.0.0:8000 --workers 2\n",
        )
        # A sync that fails leaves the extensions out, and the server starts all the same.
        done = self.run_entrypoint("serve", sync_fails=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(
            done.stdout.endswith("taflor serve --migrate --bind 0.0.0.0:8000\n")
        )
        self.assertIn("couldn't be synced", done.stderr)

    def test_taflor_commands_and_others(self):
        self.assertEqual(self.run_entrypoint("doctor").stdout, "taflor doctor\n")
        self.assertEqual(
            self.run_entrypoint("plugin", "list").stdout, "taflor plugin list\n"
        )
        self.assertEqual(
            self.run_entrypoint("safe-mode", "on").stdout, "taflor safe-mode on\n"
        )
        self.assertEqual(
            self.run_entrypoint("setup", "reset").stdout, "taflor setup reset\n"
        )
        self.assertEqual(self.run_entrypoint("echo", "hi").stdout, "hi\n")

    def test_every_taflor_command_reaches_taflor(self):
        # The entrypoint's list and the CLI's commands can't drift apart: `docker compose run
        # taflor game export ...` ran `game` as a program while `game` was missing here.
        for command in set(cli.COMMANDS) - {"serve"}:
            with self.subTest(command):
                done = self.run_entrypoint(command, "--help")
                self.assertEqual(done.stdout, f"taflor {command} --help\n", done.stderr)


class DataDirDefaultTests(SimpleTestCase):
    """Where the data goes without TABLE_DATA_DIR (M3-17)."""

    def test_a_checkout_keeps_it_next_to_manage_py(self):
        from taflor_server.standalone.settings import default_data_dir

        self.assertEqual(
            default_data_dir(SERVER, debug=False, env={}), SERVER / ".data"
        )

    def test_an_installed_package_needs_it_outside_debug(self):
        from taflor_server.standalone.settings import default_data_dir

        site = Path(tempfile.mkdtemp(prefix="taflor-site-"))
        self.addCleanup(shutil.rmtree, site, ignore_errors=True)
        with self.assertRaises(ImproperlyConfigured) as raised:
            default_data_dir(site, debug=False, env={})
        self.assertIn("Set TABLE_DATA_DIR", str(raised.exception))
        self.assertEqual(
            default_data_dir(site, debug=True, env={"XDG_DATA_HOME": "/srv/xdg"}),
            Path("/srv/xdg/taflor"),
        )
        self.assertEqual(
            default_data_dir(site, debug=True, env={}),
            Path.home() / ".local" / "share" / "taflor",
        )

    def test_the_data_of_0_11_inside_the_package_is_named(self):
        from taflor_server.standalone.settings import default_data_dir

        site = Path(tempfile.mkdtemp(prefix="taflor-site-"))
        self.addCleanup(shutil.rmtree, site, ignore_errors=True)
        (site / ".data" / "media").mkdir(parents=True)
        for debug in (False, True):
            with self.subTest(debug=debug):
                with self.assertRaises(ImproperlyConfigured) as raised:
                    default_data_dir(site, debug=debug, env={})
                message = str(raised.exception)
                self.assertIn(str(site / ".data"), message)
                self.assertIn("set TABLE_DATA_DIR", message)
                self.assertIn("collectstatic", message)


class LifespanTests(SimpleTestCase):
    def test_the_application_answers_the_lifespan_protocol(self):
        from asgiref.sync import async_to_sync

        from taflor_server.standalone.asgi import application

        incoming = [{"type": "lifespan.startup"}, {"type": "lifespan.shutdown"}]
        sent = []

        async def receive():
            return incoming.pop(0)

        async def send(message):
            sent.append(message["type"])

        async_to_sync(application)({"type": "lifespan"}, receive, send)
        self.assertEqual(
            sent, ["lifespan.startup.complete", "lifespan.shutdown.complete"]
        )
