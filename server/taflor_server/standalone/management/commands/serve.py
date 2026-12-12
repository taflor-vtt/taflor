"""``taflor serve``: serve the standalone instance with hypercorn (SPEC §2.2, §2.6), under the
supervisor that restarts it on request (``standalone.supervisor``, §9.5)."""

import os
import sys

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from taflor_server.standalone import checks
from taflor_server.standalone.ext_install import lockfile
from taflor_server.standalone.setup import state, unattended
from taflor_server.standalone.supervisor import RECORDS_COMMAND, Supervisor

#: The exit code of a refused configuration (EX_USAGE), as the image's entrypoint had it.
EXIT_CONFIG = 64
ASGI_APPLICATION = "taflor_server.standalone.asgi:application"


def workers_from(value):
    """The worker count of ``value`` (an option or ``TAFLOR_WORKERS``); CommandError unless it
    is a whole number of at least 1."""
    text = str(value).strip()
    if not text.isdigit() or int(text) < 1:
        raise CommandError(
            f"TAFLOR_WORKERS must be a number of at least 1, not {text!r}.",
            returncode=EXIT_CONFIG,
        )
    return int(text)


class Command(BaseCommand):
    help = (
        "Serve Taflor with hypercorn. One worker unless REDIS_URL is set: without Redis the "
        "table's messages and the presence cache stay inside one process. On a new instance "
        "with TAFLOR_ADMIN_USERNAME set, creates that administrator and completes setup. While "
        "setup is open, prints the setup token (also in <TABLE_DATA_DIR>/setup-token). Run "
        "`taflor migrate` first, or pass --migrate."
    )
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument(
            "--bind",
            default="127.0.0.1:8000",
            help="host:port to listen on (default 127.0.0.1:8000; the image uses 0.0.0.0:8000)",
        )
        parser.add_argument(
            "--migrate",
            action="store_true",
            help="apply the migrations first, after the worker check (the image does)",
        )
        parser.add_argument(
            "--workers",
            default=None,
            help="worker processes (default TAFLOR_WORKERS, else 1); more than 1 needs REDIS_URL",
        )

    def handle(self, *args, bind, workers, migrate, **options):
        if workers is None:
            workers = os.environ.get("TAFLOR_WORKERS") or "1"
        workers = workers_from(workers)
        if workers > 1 and not settings.REDIS_URL:
            raise CommandError(
                f"{workers} workers need REDIS_URL. Without Redis the table's messages and the "
                "presence cache stay inside one process, and players on different workers "
                "would not see each other. Set REDIS_URL or serve with one worker.",
                returncode=EXIT_CONFIG,
            )
        self.check(display_num_errors=False)
        # The setup token and the operator's files go there; a pip install starts without it.
        checks.make_data_dir()
        if migrate:
            call_command(
                "migrate", interactive=False, stdout=self.stdout, stderr=self.stderr
            )
        try:
            # Before the token: an unattended setup completes setup, and no token is needed.
            done = unattended.apply()
            if done:
                self.stdout.write(done)
            token = state.ensure_token()
            # The server extensions' rows, as this start loaded them (SPEC §9.5). The
            # supervisor's restart runs the same command (supervisor.PREPARE_STEPS).
            call_command(RECORDS_COMMAND, stdout=self.stdout, stderr=self.stderr)
            # The audit log keeps 365 days (SPEC §11.1); a start is the standalone's schedule.
            call_command("taflor_audit_prune", stdout=self.stdout)
        except DatabaseError as error:
            raise CommandError(
                f"The database isn't ready ({error}). Run `taflor migrate` first, and check "
                "with `taflor doctor`."
            ) from None
        except unattended.UnattendedError as error:
            raise CommandError(str(error), returncode=EXIT_CONFIG) from None
        if token:
            # To the log on purpose (SPEC §2.4): the operator needs it to claim the instance.
            self.stdout.write(
                "Setup is open. Open /setup/ on this instance and enter the setup token:\n"
                f"  {token}\n"
                f"(also in {state.token_path()}; `taflor setup reset` makes a new one)"
            )
        self.preinstall()
        command = [
            sys.executable,
            "-m",
            "hypercorn",
            "--bind",
            bind,
            "--workers",
            str(workers),
            ASGI_APPLICATION,
        ]
        self.stdout.flush()
        self.exec(command)

    def preinstall(self):
        """Install the policy's ``preinstalled`` plugins that aren't there yet (SPEC §10.10).
        A failure is logged and the start goes on."""
        try:
            call_command(
                "taflor_plugins_preinstall", stdout=self.stdout, stderr=self.stderr
            )
        except Exception as error:  # noqa: BLE001 - the start must not stop here
            self.stderr.write(f"Preinstalling plugins failed: {error}")

    def exec(self, command):
        """Run ``command`` under the supervisor until it ends, and exit with its exit code (a
        test replaces this)."""
        # The supervisor loads no extension code: its venv may go once hypercorn uses a newer.
        lockfile.release_venv()
        code = Supervisor(command, settings.TABLE_DATA_DIR, write=self.say).run()
        sys.exit(code)

    def say(self, line):
        self.stdout.write(line)
        self.stdout.flush()
