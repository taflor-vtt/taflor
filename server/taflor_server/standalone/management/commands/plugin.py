"""``taflor plugin``: install and manage plugins from the command line (SPEC §2.6, §10).

Every subcommand calls the install services (``taflor_server.installs.services``) as
``OPERATOR``, the instance admin without an account, so the CLI and the management screens
share one validation path and write the same audit rows.
"""

import re
import sys
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from taflor_server.documents import migrations
from taflor_server.installs import services
from taflor_server.installs.services import OPERATOR, Refused
from taflor_server.models import Game, PluginRecord

GITHUB_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+(@\S+)?$")
TIER_LABELS = {"content": "T0", "skin": "T1", "iframe": "T2", "module": "T3"}


def source_of(text, *, catalog=None, version=None):
    """The service's source for the command line's ``text``: an https URL is a manifest URL,
    ``catalog:<id>[@<version>]`` a catalogue entry, an existing folder or ``.zip`` file a local
    source, ``owner/repo[@tag]`` a GitHub repository."""
    if text.startswith("https://"):
        return {"type": "manifest_url", "manifest": text}
    if text.startswith("catalog:"):
        plugin_id, _at, named = text[len("catalog:") :].partition("@")
        source = {"type": "catalog", "id": plugin_id}
        if named or version:
            source["version"] = named or version
        if catalog:
            source["catalog"] = catalog
        return source
    path = Path(text).expanduser()
    if path.is_dir():
        return {"type": "folder", "path": str(path.resolve())}
    if path.is_file():
        if path.suffix.lower() != ".zip":
            raise CommandError(f"{text} is no folder and no .zip archive.")
        return {"type": "zip", "upload": path.read_bytes(), "filename": path.name}
    if GITHUB_RE.match(text):
        repo, _at, tag = text.partition("@")
        source = {"type": "github", "repo": repo}
        if tag:
            source["tag"] = tag
        return source
    raise CommandError(
        f"{text} is no folder, .zip file, https URL, catalog:<id> or owner/repo[@tag]."
    )


def _size(count):
    if count is None:
        return "?"
    if count < 1024:
        return f"{count} B"
    if count < 1024 * 1024:
        return f"{count / 1024:.1f} KB"
    return f"{count / 1024 / 1024:.1f} MB"


def review_lines(info):
    """The review (``services.review``) as lines for the terminal."""
    tier = info["tier"]
    lines = [f"{info['id']} {info['version']} ({tier}, {TIER_LABELS.get(tier, '?')})"]
    if info.get("game"):
        lines.append(f"  into the game {info['game']} only")
    source = info["source"]
    shown = {
        key: value for key, value in source.items() if key not in ("type", "upload")
    }
    lines.append(
        f"  source:      {source.get('type')} "
        + " ".join(f"{key}={value}" for key, value in sorted(shown.items()))
    )
    verified = "verified" if info["verified"] else "unverified (trusted on first use)"
    lines.append(f"  sha256:      {info['sha256']}, {verified}")
    lines.append(f"  size:        {_size(info.get('size'))}")
    if info.get("api"):
        lines.append(f"  api:         {info['api']}")
    for key in ("requires", "conflicts"):
        if info.get(key):
            lines.append(
                f"  {key + ':':<12} "
                + ", ".join(
                    f"{item['id']} {item['version']}".strip() for item in info[key]
                )
            )
    for registry, entries in info["contributes"].items():
        shown = ", ".join(entries) if isinstance(entries, list) else entries
        lines.append(f"  contributes: {registry}: {shown}")
    for declared in info.get("types") or ():
        offers = "".join(
            text
            for text, holds in (
                (", players create them", declared["player_creatable"]),
                (", can be tokens", declared["token"]),
            )
            if holds
        )
        lines.append(
            f"  type:        {declared['name']} "
            f"(schema version {declared['schema_version']}{offers})"
        )
    for sheet in info.get("sheets") or ():
        lines.append(f"  sheet:       {sheet['kind']}: {sheet['url']}")
    dice = info.get("dice")
    if dice:
        for roll in dice["rolls"]:
            lines.append(f"  dice roll:   {roll['name']}: {roll['expression']}")
        if dice["classes"]:
            lines.append(f"  dice class:  {', '.join(map(str, dice['classes']))}")
    for permission in info["permissions"]:
        lines.append(f"  permission:  {permission['name']} ({permission['reason']})")
    if info.get("needs"):
        lines.append(f"  needs:       {', '.join(info['needs'])}")
    for directive, origins in info["csp"].items():
        lines.append(f"  csp:         {directive} {' '.join(origins)}")
    if info["modules"]:
        warning = (
            " (more than 10: one request each on every table load)"
            if info["too_many_modules"]
            else ""
        )
        lines.append(f"  modules:     {info['modules']}{warning}")
    for warning in info["warnings"]:
        lines.append(f"  warning:     {warning}")
    if info.get("update_of"):
        lines.append(f"  update of:   {info['update_of']}")
        lines += growth_lines(info.get("growth") or {})
    return lines


def growth_lines(growth):
    """What a version asks for or shows in addition (``installs.review.growth``)."""
    lines = []
    if growth.get("permissions"):
        lines.append(f"  new permissions: {', '.join(growth['permissions'])}")
    for directive, origins in (growth.get("csp") or {}).items():
        lines.append(f"  new origins: {directive} {' '.join(origins)}")
    if growth.get("tier"):
        lines.append(f"  tier grows:  {growth['tier'][0]} to {growth['tier'][1]}")
    if growth.get("shown"):
        lines.append(
            "  players will see what only the game master saw so far: "
            + ", ".join(growth["shown"])
        )
    return lines


class Command(BaseCommand):
    help = (
        "Install and manage plugins: install, list, update, remove, verify, link (DEBUG only), "
        "enable and disable. `taflor plugin <subcommand> --help` describes each."
    )

    def add_arguments(self, parser):
        commands = parser.add_subparsers(dest="action", required=True)

        install = commands.add_parser(
            "install",
            help="install a plugin from a folder, a .zip file, owner/repo[@tag], a manifest "
            "URL or catalog:<id>[@version]",
        )
        install.add_argument("source")
        install.add_argument("--game", help="install into this game only (its key)")
        install.add_argument("--catalog", help="the catalogue for catalog:<id>")
        self._confirm_options(install)

        listing = commands.add_parser("list", help="list the installed plugins")
        listing.add_argument("--game", help="only this game's own installs")

        update = commands.add_parser(
            "update",
            help="install the newest version the plugin's source offers, and with --game or "
            "--all-games move games to a version",
        )
        update.add_argument("plugin")
        update.add_argument("--version", help="this version instead of the newest")
        where = update.add_mutually_exclusive_group()
        where.add_argument("--game", help="move this game to the version")
        where.add_argument("--all-games", action="store_true", help="move every game")
        update.add_argument(
            "--confirm-growth",
            action="store_true",
            help="accept new permissions, CSP origins, a higher tier or data that players will "
            "see",
        )
        self._confirm_options(update)

        remove = commands.add_parser(
            "remove", help="uninstall a plugin, keeping its data unless --delete-data"
        )
        remove.add_argument("plugin")
        remove.add_argument(
            "version", nargs="?", help="one version (default: every version)"
        )
        remove.add_argument("--game", help="remove from this game's own installs")
        remove.add_argument(
            "--delete-data",
            action="store_true",
            help="delete its objects, data and preferences too, after `taflor backup`",
        )
        remove.add_argument(
            "--backup-done",
            action="store_true",
            help="you backed up yourself: --delete-data runs no `taflor backup`",
        )
        remove.add_argument("--yes", action="store_true", help="don't ask")

        verify = commands.add_parser(
            "verify", help="check the installed files against their hashes"
        )
        verify.add_argument("plugin", nargs="?")
        verify.add_argument("version", nargs="?")
        verify.add_argument("--game", help="only this game's own installs")

        link = commands.add_parser(
            "link", help="link a plugin folder for development (DEBUG only), no-cache"
        )
        link.add_argument("folder")

        enable = commands.add_parser("enable", help="enable a plugin in a game")
        enable.add_argument("plugin")
        enable.add_argument("--game", required=True)
        enable.add_argument(
            "--version", help="this installed version (default: the newest)"
        )

        recheck = commands.add_parser(
            "recheck",
            help="check the games' objects of a plugin's kinds against the version each "
            "game uses, as a version change does (after changing a version taflor.toml "
            "forces)",
        )
        recheck.add_argument("plugin")
        recheck.add_argument("--game", help="this game only (its key)")

        disable = commands.add_parser("disable", help="disable a plugin in a game")
        disable.add_argument("plugin")
        target = disable.add_mutually_exclusive_group(required=True)
        target.add_argument("--game")
        target.add_argument("--everywhere", action="store_true", help="in every game")

    def _confirm_options(self, parser):
        parser.add_argument("--yes", action="store_true", help="install without asking")
        parser.add_argument(
            "--trust-code",
            action="store_true",
            help="you trust this plugin's code: needed for a module (T3) plugin",
        )

    def handle(self, *args, action, **options):
        # No request timeout here: a system's document migration runs whatever its size,
        # which a page refuses past ``migrations.REQUEST_WORK`` and sends here.
        try:
            with migrations.unbounded():
                getattr(self, f"do_{action}")(**options)
        except Refused as refused:
            lines = [refused.message, *(f"  {error}" for error in refused.errors)]
            if refused.code == "confirm":
                lines += [*growth_lines(refused.detail), "Accept it: --confirm-growth"]
            raise CommandError("\n".join(lines), returncode=1) from None

    # -- helpers ------------------------------------------------------------------------------

    def game(self, key):
        if key is None:
            return None
        game = Game.objects.filter(key=key).first()
        if game is None:
            raise CommandError(f"There is no game {key!r}.")
        return game

    def ask(self, question, yes):
        if yes:
            return True
        if not sys.stdin.isatty():
            raise CommandError(f"{question} Pass --yes to confirm without a terminal.")
        answer = input(f"{question} [y/N] ")
        return answer.strip().lower() in {"y", "yes"}

    def review_and_commit(self, staged, *, yes, trust_code):
        info = services.review(staged)
        self.stdout.write("\n".join(review_lines(info)))
        if staged.tier == "module" and not trust_code:
            services.discard(staged)
            raise CommandError(
                "This plugin runs its code in the table page, with the rights of everyone who "
                "opens it. Install it only if you trust its author, with --trust-code.",
                returncode=1,
            )
        try:
            confirmed = self.ask(f"Install {staged.plugin_id} {staged.version}?", yes)
        except CommandError:
            services.discard(staged)
            raise
        if not confirmed:
            services.discard(staged)
            raise CommandError("Not installed.", returncode=1)
        record = services.commit(staged, actor=OPERATOR, trust_code=trust_code)
        self.stdout.write(f"Installed {record.plugin_id} {record.version}.")
        return record

    # -- subcommands --------------------------------------------------------------------------

    def do_install(self, *, source, game, catalog, yes, trust_code, **options):
        game = self.game(game)
        staged = services.install(
            source_of(source, catalog=catalog), actor=OPERATOR, game=game
        )
        self.review_and_commit(staged, yes=yes, trust_code=trust_code)
        self.stdout.write(
            "Games don't get it by themselves: `taflor plugin enable "
            f"{staged.plugin_id} --game <key>`."
        )

    def do_list(self, *, game, **options):
        from taflor_server import locks

        records = PluginRecord.objects.filter(bundled=False).select_related("game")
        if game is not None:
            records = records.filter(game=self.game(game))
        rows = []
        for record in records.order_by("plugin_id", "game_id", "installed_at", "pk"):
            games = locks.enabling_games(record.plugin_id, record.version).count()
            rows.append(
                (
                    record.plugin_id,
                    record.version,
                    f"{record.tier} {TIER_LABELS.get(record.tier, '')}",
                    record.game.key if record.game_id else "instance",
                    "verified" if record.verified else "unverified",
                    record.source.get("type", "")
                    + (" (dev)" if record.source.get("dev") else ""),
                    f"{games} game{'s' if games != 1 else ''}",
                )
            )
        if not rows:
            self.stdout.write(
                "No plugins installed. The bundled plugins come with Taflor."
            )
            return
        widths = [
            max(len(row[column]) for row in rows) for column in range(len(rows[0]))
        ]
        for row in rows:
            self.stdout.write(
                "  ".join(
                    cell.ljust(width) for cell, width in zip(row, widths, strict=True)
                ).rstrip()
            )

    def do_update(
        self,
        *,
        plugin,
        version,
        game,
        all_games,
        confirm_growth,
        yes,
        trust_code,
        **options,
    ):
        target = version
        the_game = self.game(game)
        # A game's own uploads are installed in its namespace, beside the instance's.
        namespace = (
            the_game
            if the_game is not None
            and PluginRecord.objects.filter(
                plugin_id=plugin, game=the_game, bundled=False
            ).exists()
            else None
        )
        scope = Q(game=None) if the_game is None else Q(game=None) | Q(game=the_game)

        def has(wanted):
            return PluginRecord.objects.filter(
                scope, plugin_id=plugin, version=wanted, bundled=False
            ).exists()

        installed = version is not None and has(version)
        # A version installed already needs no source: moving games to it works for an
        # upload or a folder too (a system's large migration, §5.5).
        offered, source = (
            (version, None)
            if installed
            else services.update_source(plugin, version, game=namespace)
        )
        if installed:
            self.stdout.write(f"{plugin} {version} is installed already.")
        elif source is None:
            self.stdout.write(f"{plugin} is up to date.")
        elif has(offered):
            self.stdout.write(f"{plugin} {offered} is installed already.")
        else:
            staged = services.install(source, actor=OPERATOR, game=namespace)
            target = self.review_and_commit(
                staged, yes=yes, trust_code=trust_code
            ).version
        if target is None:
            newest = services.newest_record(plugin, game=namespace)
            target = newest.version if newest else None
        if the_game is not None:
            services.update(
                the_game,
                plugin,
                target,
                actor=OPERATOR,
                confirm_growth=confirm_growth,
            )
            self.stdout.write(f"The game {game} uses {plugin} {target} now.")
        elif all_games:
            moved, left = services.update_all_games(
                plugin, target, actor=OPERATOR, confirm_growth=confirm_growth
            )
            self.stdout.write(f"{len(moved)} games use {plugin} {target} now.")
            for left_game, refused in left:
                self.stdout.write(f"  {left_game.key} stays: {refused.message}")
        else:
            self.stdout.write(
                "Games keep their version until you move them: --game <key> or --all-games."
            )

    def do_remove(
        self, *, plugin, version, game, delete_data, backup_done, yes, **options
    ):
        game = self.game(game)
        data = services.data_left(plugin, game=game)
        self.stdout.write(
            f"{plugin} left {data['objects']} objects of its kinds, data on "
            f"{data['object_data']} objects and {data['table_data']} tables, "
            f"preferences of {data['prefs']} users and games, and "
            f"{data['documents']} documents."
        )
        what = "and delete its data" if delete_data else "and keep its data"
        if not self.ask(f"Remove {plugin} {version or '(every version)'} {what}?", yes):
            raise CommandError("Nothing removed.", returncode=1)
        if delete_data and not backup_done:
            self.stdout.write("Backing up first.")
            call_command("backup", stdout=self.stdout, stderr=self.stderr)
        result = services.remove(
            plugin,
            version,
            actor=OPERATOR,
            game=game,
            delete_data=delete_data,
            backup_done=delete_data,
        )
        kept = "deleted its data" if result["deleted"] else "kept its data"
        self.stdout.write(
            f"Removed {plugin} {', '.join(result['removed'])} and {kept}."
        )

    def do_verify(self, *, plugin, version, game, **options):
        problems = services.verify(plugin, version, game=self.game(game))
        for problem in problems:
            self.stdout.write(problem)
        if problems:
            raise CommandError(f"{len(problems)} problems.", returncode=1)
        self.stdout.write("Every installed file is as it was installed.")

    def do_link(self, *, folder, **options):
        path = Path(folder).expanduser().resolve()
        staged = services.install(
            {"type": "folder", "path": str(path), "dev": True}, actor=OPERATOR
        )
        # A dev link is the developer's own code, on a DEBUG instance.
        record = services.commit(staged, actor=OPERATOR, trust_code=True)
        self.stdout.write(
            f"Linked {record.plugin_id} {record.version} to {path}. Link it again after a "
            "change to the manifest."
        )

    def do_enable(self, *, plugin, game, version, **options):
        services.enable(self.game(game), plugin, actor=OPERATOR, version=version)
        self.stdout.write(f"{plugin} is on in {game}.")

    def do_recheck(self, *, plugin, game, **options):
        from taflor_server.kind_recheck import recheck_games

        games = [self.game(game)] if game else Game.objects.order_by("key")
        found = False
        for checked_game, version, checked, unfit in recheck_games(plugin, games):
            found = True
            self.stdout.write(
                f"{checked_game.key}: {checked} objects of {plugin}@{version} checked, "
                f"{unfit} don't fit."
            )
        if not found:
            self.stdout.write(f"No game uses {plugin}.")

    def do_disable(self, *, plugin, game, everywhere, **options):
        if everywhere:
            games, left = services.disable_everywhere(plugin, actor=OPERATOR)
            self.stdout.write(f"{plugin} is off in {len(games)} games.")
            for left_game, refused in left:
                self.stdout.write(f"  {left_game.key} keeps it: {refused.message}")
            return
        services.disable(self.game(game), plugin, actor=OPERATOR)
        self.stdout.write(f"{plugin} is off in {game}.")
