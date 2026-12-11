"""``taflor extension``: the server extensions of the instance (SPEC §9.5, §10.7).

    taflor extension install <source> [--app <module>]
    taflor extension remove <app> [--keep-data] [--no-backup] [--yes]
    taflor extension list
    taflor extension sync

``<source>`` is ``registry:<id>[@<version>]`` (the official registry), ``pip:``, ``git+https:``
or ``path:``. ``install`` and ``remove`` change ``extensions.lock`` and the extensions' venv
(``taflor_server.standalone.ext_install``), never ``taflor.toml``. Either takes effect at the
next start. ``sync`` builds the venv for the lock and ``[extensions.sources]`` of taflor.toml;
the image's entrypoint runs it before each start.
"""

import os
import sys

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from taflor_server.standalone import operator
from taflor_server.standalone.ext_install import actions, lockfile, records
from taflor_server.standalone.ext_install.pipeline import PipelineError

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
            help="install an extension from registry:<id>[@<version>] (the official "
            "registry), pip:<package>==<version>, git+https://<host>/<path>@<tag> or "
            "path:/<folder>",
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
        return actions.pipeline(self.runner)

    # -- subcommands --------------------------------------------------------------------------

    def do_install(self, *, source, app, **options):
        module, entry = actions.install(
            source,
            app=app,
            installed_by="taflor extension install",
            taken=operator_apps(),
            runner=self.runner,
        )
        for warning in entry.get("resolved", {}).get("warnings", ()):
            self.stderr.write(f"Warning: {warning}")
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
        actions.entry_of(app)
        if not keep_data:
            try:
                drops = actions.has_tables(app)
            except actions.NotLoaded as error:
                raise CommandError(
                    f"{error}. Pass --keep-data to remove it and leave its tables in the "
                    "database.",
                    returncode=1,
                ) from None
            if drops and not yes:
                self.confirm(app)
        actions.remove(
            app,
            keep_data=keep_data,
            backup=not no_backup,
            out=self.stdout,
            runner=self.runner,
        )
        self.stdout.write(f"Removed {app}.")
        self.stdout.write(RESTART)

    def confirm(self, app):
        """Ask before the tables of ``app`` go (§10.7)."""
        if not sys.stdin.isatty():
            raise CommandError(
                f"Removing {app} drops its tables. Pass --yes to confirm without a "
                "terminal, or --keep-data to keep them.",
                returncode=1,
            )
        answer = input(f"Removing {app} drops its tables. Go on? [y/N] ")
        if answer.strip().lower() not in {"y", "yes"}:
            raise CommandError("Nothing removed.", returncode=1)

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
            if entry.get(lockfile.BLOCKED):
                status = "blocked"
                detail = records.blocked_detail(entry[lockfile.BLOCKED])
            elif record:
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
