"""``taflor game``: export a game as ``<game>.taflor.zip`` (SPEC §2.6, §11.4).

The operator's CLI acts without an account, as the instance admin. The host decides whether
games travel at all (``TableHost.game_transfer``).
"""

import os
import tempfile
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from taflor_server.host import get_host
from taflor_server.installs import audit
from taflor_server.models import Game
from taflor_server.transfer import export

GAME_EXPORT = "game.export"


class Command(BaseCommand):
    help = (
        "Export a game as <key>.taflor.zip, without its users, to move or back it up. "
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
