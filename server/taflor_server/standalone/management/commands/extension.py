"""``taflor extension``: the server extensions of the instance (SPEC §9.5, §10.7).

    taflor extension install <source> [--app <module>]
    taflor extension remove <app> [--keep-data] [--no-backup] [--yes]
    taflor extension list
    taflor extension sync

``install`` and ``remove`` change ``extensions.lock`` and the extensions' venv
(``taflor_server.standalone.ext_install``), never ``taflor.toml``. Either takes effect at the
next start. ``sync`` builds the venv for the lock and ``[extensions.sources]`` of taflor.toml;
the image's entrypoint runs it before each start.
"""

import os
import sys

from django.apps import apps
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder

from taflor_server.installs import audit
from taflor_server.standalone import operator
from taflor_server.standalone.ext_install import lockfile, records
from taflor_server.standalone.ext_install.pipeline import Pipeline, PipelineError

RESTART = (
    "Restart Taflor to load the change. The start applies the migrations "
    "(taflor serve --migrate, as the image does)."
)


def operator_apps():
    """The apps taflor.toml sets: ``[extensions] enabled`` and the keys of its sources."""
    enabled = (operator.from_file("extensions.enabled") or ([], ""))[0]
    sources = (operator.from_file("extensions.sources") or ({}, ""))[0]
    return set(enabled) | set(sources)


class Command(BaseCommand):
    help = (
        "Install, remove and list the server extensions: install, remove, list, sync. "
        "`taflor extension <subcommand> --help` describes each."
    )

    #: The pipeline's runner (uv and git); the tests set another.
    runner = None

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest="action", required=True)
        install = commands.add_parser(
            "install",
            help="install an extension from pip:<package>==<version>, "
            "git+https://<host>/<path>@<tag> or path:/<folder>",
        )
        install.add_argument("source")
        install.add_argument(
            "--app",
            help="its Django app, when the package doesn't name it in the entry-point group "
            "taflor.extensions",
        )
        remove = commands.add_parser(
            "remove",
            help="back up the database, drop the extension's tables and uninstall it",
        )
        remove.add_argument(
            "app", help="its Django app, as taflor extension list shows it"
        )
        remove.add_argument(
            "--keep-data",
            action="store_true",
            help="leave its tables in the database (needed when it isn't loaded)",
        )
        remove.add_argument(
            "--no-backup",
            action="store_true",
            help="drop its tables without a backup first",
        )
        remove.add_argument(
            "--yes", action="store_true", help="don't ask before dropping its tables"
        )
        commands.add_parser("list", help="list the server extensions and their state")
        commands.add_parser(
            "sync",
            help="build the extensions' venv for this Taflor, the lock and taflor.toml "
            "(the image does at start)",
        )

    def handle(self, *args, action, **options):
        try:
            getattr(self, f"do_{action}")(**options)
        except PipelineError as error:
            raise CommandError(str(error), returncode=1) from None

    def pipeline(self):
        return Pipeline(settings.TABLE_DATA_DIR, runner=self.runner)

    # -- subcommands --------------------------------------------------------------------------

    def do_install(self, *, source, app, **options):
        module, entry = self.pipeline().install(
            source,
            app=app,
            installed_by="taflor extension install",
            taken=operator_apps(),
        )
        records.installed(module, entry)
        audit.record(
            "extension.install",
            target=module,
            detail={"source": entry["source"], "version": entry["version"]},
            sha256=records.lock_hash(entry),
        )
        self.stdout.write(
            f"Installed {entry['distribution']} {entry['version']} as {module}."
        )
        if lockfile.safe_mode(
            settings.TABLE_DATA_DIR,
            lockfile.operator_extensions(records.config_path())[2],
            os.environ,
        ):
            self.stdout.write("Safe mode is on: it loads once safe mode is off again.")
        self.stdout.write(RESTART)

    def do_remove(self, *, app, keep_data, no_backup, yes, **options):
        lock = lockfile.read_lock(settings.TABLE_DATA_DIR)
        entry = lock["extensions"].get(app)
        if entry is None:
            raise CommandError(
                f"{app} isn't installed (taflor extension list).", returncode=1
            )
        if entry.get("origin") == lockfile.ORIGIN_OPERATOR:
            raise CommandError(
                f"taflor.toml installs {app}: take it out of [extensions] there.",
                returncode=1,
            )
        if not keep_data:
            self.drop_tables(app, backup=not no_backup, yes=yes)
        self.pipeline().remove(app)
        records.removed(app)
        audit.record(
            "extension.remove",
            target=app,
            detail={"source": entry.get("source", ""), "keep_data": keep_data},
        )
        self.stdout.write(f"Removed {app}.")
        self.stdout.write(RESTART)

    def drop_tables(self, app, *, backup, yes):
        """Unapply ``app``'s migrations (§10.7), after a backup unless ``backup`` is false."""
        config = next(
            (config for config in apps.get_app_configs() if config.name == app), None
        )
        if config is None:
            raise CommandError(
                f"{app} isn't loaded in this process (safe mode is on, or it can't be "
                "imported), so its tables can't be dropped. Pass --keep-data to remove it "
                "and leave its tables in the database.",
                returncode=1,
            )
        applied = MigrationRecorder(connection).applied_migrations()
        if not any(label == config.label for label, _name in applied):
            return
        if not yes:
            if not sys.stdin.isatty():
                raise CommandError(
                    f"Removing {app} drops its tables. Pass --yes to confirm without a "
                    "terminal, or --keep-data to keep them.",
                    returncode=1,
                )
            answer = input(f"Removing {app} drops its tables. Go on? [y/N] ")
            if answer.strip().lower() not in {"y", "yes"}:
                raise CommandError("Nothing removed.", returncode=1)
        if backup:
            call_command("backup", stdout=self.stdout, stderr=self.stderr)
        call_command(
            "migrate", config.label, "zero", interactive=False, stdout=self.stdout
        )

    def do_list(self, **options):
        lock = lockfile.read_lock(settings.TABLE_DATA_DIR)
        rows = records.state()
        stored = {
            record.app_name: record
            for record in records.ExtensionRecord.objects.filter(app_name__in=rows)
        }
        if not rows:
            self.stdout.write("No server extensions are installed.")
            return
        for app, row in rows.items():
            record = stored.get(app)
            entry = lock["extensions"].get(app, {})
            # The server's own view, as its last start (or the install since) left it. This
            # command loads no extension (cli), so without a row only the lock says more.
            if record:
                status, detail = record.status, record.detail
            else:
                status = entry.get("status") or "not started yet"
                detail = entry.get("detail", "")
            version = row["version"] or entry.get("version", "")
            self.stdout.write(
                f"{app} {version or '-'} ({row['origin']}): {status}"
                + (f", {detail}" if detail else "")
            )
            if row["source"]:
                self.stdout.write(f"  source: {row['source']}")
            resolved = entry.get("resolved", {})
            if resolved.get("commit"):
                self.stdout.write(f"  commit: {resolved['commit']}")

    def do_sync(self, **options):
        sources = (operator.from_file("extensions.sources") or ({}, ""))[0]
        for line in self.pipeline().sync(sources):
            self.stdout.write(line)
