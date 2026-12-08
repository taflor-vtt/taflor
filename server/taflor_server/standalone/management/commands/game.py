"""``taflor game``: export a game as ``<game>.taflor.zip`` and import one (SPEC §2.6, §11.4).

The operator's CLI acts without an account, as the instance admin: an import names the account
that leads the new game (``--gm``). The host decides whether games travel at all
(``TableHost.game_transfer``). An import here migrates its documents without the page's time
limit (``migrations.unbounded``).
"""

import os
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from taflor_server.documents import migrations
from taflor_server.host import get_host
from taflor_server.installs import audit
from taflor_server.models import Game
from taflor_server.transfer import export, importer
from taflor_server.transfer.archive import ImportRefused
from taflor_server.transfer.jobs import GAME_IMPORT

GAME_EXPORT = "game.export"


class Command(BaseCommand):
    help = (
        "Export a game as <key>.taflor.zip, without its users, to move or back it up, and "
        "import such an archive as a new game. "
        "`taflor game <subcommand> --help` describes each."
    )

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest="action", required=True)
        out = commands.add_parser(
            "export",
            help="write a game, its tables, documents and files to <key>.taflor.zip",
        )
        out.add_argument("key", help="the game's key")
        out.add_argument(
            "--output",
            help="the file to write (default ./<key>.taflor.zip); an existing file is "
            "replaced only with --force",
        )
        out.add_argument(
            "--force", action="store_true", help="replace an existing file"
        )
        into = commands.add_parser(
            "import", help="make a new game of a .taflor.zip, led by --gm"
        )
        into.add_argument("file", help="the archive")
        into.add_argument(
            "--gm",
            required=True,
            help="the username of the account that leads the game",
        )
        into.add_argument("--key", help="the new game's key (default: the archive's)")
        into.add_argument("--name", help="the new game's name (default: the archive's)")

    def handle(self, *args, action, **options):
        getattr(self, f"do_{action}")(**options)

    def do_export(self, *, key, output, force, **options):
        if not get_host().offers_export():
            raise CommandError("This instance's host doesn't offer game export.")
        game = Game.objects.filter(key=key).first()
        if game is None:
            raise CommandError(f"There is no game {key!r}.")
        target = Path(output or export.file_name(game)).expanduser()
        if target.is_dir():
            target = target / export.file_name(game)
        if target.exists() and not force:
            raise CommandError(f"{target} exists. Pass --force to replace it.")
        folder = target.parent if str(target.parent) else Path(".")
        # Written next to the target, then renamed: a failed export leaves no half archive.
        handle, partial = tempfile.mkstemp(
            prefix=".taflor-export-", suffix=".zip", dir=folder
        )
        try:
            with os.fdopen(handle, "wb") as out:
                export.export_game(game, out)
            os.replace(partial, target)
        except export.ExportError as error:
            raise CommandError(str(error)) from None
        finally:
            if os.path.exists(partial):
                os.unlink(partial)
        audit.record(GAME_EXPORT, target=game.key, game=game)
        self.stdout.write(f"Exported {game.key} to {target}.")

    def do_import(self, *, file, gm, key, name, **options):
        if not get_host().offers_import():
            raise CommandError("This instance's host doesn't offer game import.")
        user = get_user_model().objects.filter(username=gm, is_active=True).first()
        if user is None:
            raise CommandError(f"There is no active account {gm!r}.")
        path = Path(file).expanduser()
        if not path.is_file():
            raise CommandError(f"{path} is no file.")
        try:
            with migrations.unbounded():
                report = importer.import_game(
                    path,
                    user,
                    key=key,
                    name=name,
                    command=f"taflor game import {path} --gm {gm}",
                )
        except ImportRefused as refused:
            raise CommandError(str(refused)) from None
        game = report.game
        audit.record(
            GAME_IMPORT, target=game.key, game=game, detail={"file": path.name[:200]}
        )
        self.stdout.write(
            f"Imported {path.name} as {game.key} ({game.name}): {report.tables} tables, "
            f"{report.objects} objects, {report.documents} documents, {report.media} files."
        )
        if report.missing:
            self.stdout.write(
                "Not installed here, their objects keep their data: "
                + ", ".join(report.missing)
            )
        for plugin_id, wanted, used in report.moved:
            self.stdout.write(f"{plugin_id}: {used} instead of {wanted}")
        for plugin, count in sorted(report.unfit.items()):
            self.stdout.write(
                f"{plugin}: {count} objects the installed version wouldn't take, kept "
                "as placeholders as in the game they came from."
            )
        if report.dropped_sources:
            self.stdout.write(
                f"{report.dropped_sources} tokens lost their link to a record of the old "
                "instance and keep their values."
            )
