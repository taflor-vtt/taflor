"""``taflor backup``: the database and the uploads in one archive (SPEC §2.6)."""

import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

DUMP_NAME = "database.pgdump"


def backups_dir():
    """``backups/`` in the data directory: outside ``MEDIA_ROOT``, so never served."""
    return Path(settings.TABLE_DATA_DIR) / "backups"


def inside(path, folder):
    path, folder = Path(path).resolve(), Path(folder).resolve()
    return path == folder or folder in path.parents


class Command(BaseCommand):
    help = (
        "Write a backup of the instance: a tar archive with the database (pg_dump's custom "
        f"format, as {DUMP_NAME}) and the uploads (media/). It goes to <TABLE_DATA_DIR>/backups/ "
        "as taflor-<time>.tar, readable only by this user. Restore into an empty database, "
        "with Taflor stopped: unpack the archive, drop and recreate the database as its owner "
        "(`dropdb <database>`, `createdb <database>`), then `pg_restore --no-owner -d "
        f"<database> {DUMP_NAME}` (no --clean: it would leave the tables of a newer release "
        "behind), and put media/ back as MEDIA_ROOT. Needs pg_dump of the server's PostgreSQL "
        "version or newer."
    )
    requires_system_checks = []

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            default=None,
            help="the folder to write to (default <TABLE_DATA_DIR>/backups); never MEDIA_ROOT",
        )

    def handle(self, *args, output, **options):
        folder = Path(output) if output else backups_dir()
        if inside(folder, settings.MEDIA_ROOT):
            raise CommandError(
                f"{folder} is inside MEDIA_ROOT ({settings.MEDIA_ROOT}), whose files are served "
                "to anyone with the link. Write backups elsewhere."
            )
        try:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as error:
            raise CommandError(
                f"Can't create {folder}: {error.strerror or error}"
            ) from None
        stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
        target = folder / f"taflor-{stamp}.tar"
        with tempfile.TemporaryDirectory(prefix=".taflor-backup-", dir=folder) as work:
            dump = Path(work) / DUMP_NAME
            self.dump(dump)
            partial = Path(work) / target.name
            descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with (
                os.fdopen(descriptor, "wb") as file,
                tarfile.open(fileobj=file, mode="w") as tar,
            ):
                tar.add(dump, arcname=DUMP_NAME)
                media = Path(settings.MEDIA_ROOT)
                if media.is_dir():
                    tar.add(media, arcname="media")
            os.replace(partial, target)
        size = target.stat().st_size / 1024**2
        self.stdout.write(f"Wrote {target} ({size:.1f} MB).")
        return None

    def dump(self, path):
        """``pg_dump`` of the default database into ``path``; the password goes through the
        environment, never the command line."""
        executable = shutil.which("pg_dump")
        if not executable:
            raise CommandError("pg_dump isn't installed (the image has it).")
        params = connection.get_connection_params()
        command = [executable, "--format=custom", "--no-password", f"--file={path}"]
        for option, key in (
            ("--host", "host"),
            ("--port", "port"),
            ("--username", "user"),
        ):
            if params.get(key):
                command.append(f"{option}={params[key]}")
        command.append(
            f"--dbname={params.get('dbname') or settings.DATABASES['default']['NAME']}"
        )
        env = dict(os.environ)
        if params.get("password"):
            env["PGPASSWORD"] = str(params["password"])
        done = subprocess.run(command, env=env, capture_output=True, text=True)
        if done.returncode:
            raise CommandError(f"pg_dump failed: {done.stderr.strip()}")
