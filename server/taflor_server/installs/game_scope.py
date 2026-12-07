"""Game-scoped installs (SPEC §10.5, OD-17): the content packs and skins a game's GM installs
into their own game.

They live in a namespace of their own:
- files under ``plugins/g/<game>/<id>/<version>/`` (``installs.staging``), served to the game's
  members only at ``/plugins/g/<game>/…`` (``installs.serve``);
- their own immutability namespace: ``PluginRecord.game`` is set, so another game or the
  instance may install a different ``foo@1.0``, and no refusal names what other games installed;
- a quota per game, ``plugins.game_quota_mb`` (``used_bytes``, ``check_staged``);
- content or a skin only, without ``csp``, code or frames.

A game pins one version per id (``locks``). The pin means the game's own install when the game
has that version, else the instance's (``scope_of``). A game uses an id from one namespace at a
time: installing its own while it enables the instance's, or moving a pin from one namespace to
the other, is refused (``check_staged``, ``check_pin``). It switches the plugin off first.

The install services (``installs.services``) call these checks, so the screens and the CLI
share them. They raise the services' ``Refused``.
"""

from django.utils.translation import gettext as _

from taflor_server.installs import semver
from taflor_server.installs.policy import GM_TIERS, policy
from taflor_server.installs.staging import GAMES_DIR
from taflor_server.installs.storage import plugins_root
from taflor_server.models import PluginRecord

MB = 1024 * 1024
#: Where a game's pin of an id points (``scope_of``), as lock entries name it.
SCOPE_INSTANCE = "instance"
SCOPE_GAME = "game"


def _refused(code, message):
    from taflor_server.installs.services import Refused

    return Refused(code, message)


def _pins(game):
    from taflor_server import locks

    return locks.stored(game)["pins"]


def _folder_bytes(folder):
    total = 0
    if folder is None or not folder.is_dir():
        return 0
    for path in folder.rglob("*"):
        if path.is_file() and not path.is_symlink():
            total += path.stat().st_size
    return total


def quota_bytes():
    """How many bytes a game's own installs may take (``plugins.game_quota_mb``)."""
    return policy().game_quota_mb * MB


def used_bytes(game):
    """The bytes ``game``'s own installs take on disk."""
    return _folder_bytes(plugins_root() / GAMES_DIR / game.key)


def scope_of(game, plugin_id, version):
    """What ``game`` gets for ``plugin_id@version``: ``SCOPE_GAME`` when it installed that
    version itself, ``SCOPE_INSTANCE`` when only the instance has it, None when neither does."""
    records = PluginRecord.objects.filter(
        plugin_id=plugin_id, version=version, bundled=False
    )
    if records.filter(game=game).exists():
        return SCOPE_GAME
    if records.filter(game=None).exists():
        return SCOPE_INSTANCE
    return None


def own_versions(game, plugin_id):
    """The versions of ``plugin_id`` that ``game`` installed itself, oldest first."""
    return _sorted_versions(
        PluginRecord.objects.filter(
            game=game, plugin_id=plugin_id, bundled=False
        ).values_list("version", flat=True)
    )


def _sorted_versions(versions):
    parsed = []
    for version in versions:
        try:
            parsed.append((semver.Version.parse(version), version))
        except ValueError:
            continue
    return [version for _key, version in sorted(parsed)]


def default_version(game, plugin_id):
    """The version "enable" pins when nobody names one: the newest of the game's own installs,
    else the newest of the instance's. None when neither has the id."""
    own = own_versions(game, plugin_id)
    if own:
        return own[-1]
    instance = _sorted_versions(
        PluginRecord.objects.filter(
            game=None, plugin_id=plugin_id, bundled=False
        ).values_list("version", flat=True)
    )
    return instance[-1] if instance else None


def check_staged(staged):
    """Refuse a game-scoped install (``staged.game`` set) that breaks §10.5: anything but
    content or a skin, a ``csp``, code or frames, an id the operator locked, an id the game
    enables from the instance's plugins, or more than the game's quota. An instance install passes."""
    game = staged.game
    if game is None:
        return
    manifest = staged.manifest or {}
    if (
        staged.tier not in GM_TIERS
        or manifest.get("csp")
        or manifest.get("entry")
        or manifest.get("frames")
    ):
        raise _refused(
            "tier",
            _(
                "A game takes content and skins only, without code, frames or CSP origins. "
                "Ask the instance admin."
            ),
        )
    if staged.plugin_id in policy().locked:
        # A game's own copy would change what only the operator changes.
        raise _refused(
            "locked",
            _("%(id)s is set by the operator and can't be changed here.")
            % {"id": staged.plugin_id},
        )
    current = _pins(game).get(staged.plugin_id)
    if (
        current is not None
        and scope_of(game, staged.plugin_id, current) == SCOPE_INSTANCE
    ):
        raise _refused(
            "conflict",
            _(
                "This game uses %(id)s from the instance's plugins. Switch it off here before "
                "installing the game's own."
            )
            % {"id": staged.plugin_id},
        )
    checked = staged.checked
    size = checked.size if checked is not None else _folder_bytes(staged.path)
    used = used_bytes(game)
    quota = quota_bytes()
    if used + size > quota:
        raise _refused(
            "quota",
            _(
                "This game's own plugins may take %(quota)s MB. They take %(used)s MB, and "
                "this one needs %(size)s MB more."
            )
            % {
                "quota": quota // MB,
                "used": _megabytes(used),
                "size": _megabytes(size),
            },
        )


def _megabytes(size):
    return f"{size / MB:.1f}"


def check_pin(game, plugin_id, version):
    """Refuse pinning ``plugin_id@version`` in ``game`` when the game pins the id from the
    other namespace now: the instance's while it would be the game's own, or the other way
    round (§10.5)."""
    current = _pins(game).get(plugin_id)
    if current is None or version is None:
        return
    before = scope_of(game, plugin_id, current)
    after = scope_of(game, plugin_id, version)
    if before is None or after is None or before == after:
        return
    if before == SCOPE_INSTANCE:
        message = _(
            "This game uses %(id)s from the instance's plugins. Switch it off before using "
            "the game's own."
        )
    else:
        message = _(
            "This game uses its own %(id)s. Switch it off before using the instance's."
        )
    raise _refused("conflict", message % {"id": plugin_id})


def own_pin_game_ids(plugin_id):
    """The ids of the games whose pin of ``plugin_id`` is their own install: an instance-wide
    change of the id ("update all games", "disable everywhere", an uninstall) leaves them
    alone."""
    from taflor_server import locks

    own = set(
        PluginRecord.objects.filter(
            plugin_id=plugin_id, game__isnull=False, bundled=False
        ).values_list("game_id", "version")
    )
    if not own:
        return set()
    games = locks.enabling_games(plugin_id).filter(
        pk__in={game_id for game_id, _version in own}
    )
    return {game.pk for game in games if (game.pk, _pins(game).get(plugin_id)) in own}
