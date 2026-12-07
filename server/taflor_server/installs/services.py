"""The install services (SPEC §10, §11.2): what the management screens and the ``taflor plugin``
CLI both call, so they share one validation path.

Every source feeds one pipeline, fetch, validate, stage, review, commit (§10.1):

- ``install`` checks the policy and the actor, fetches, validates and stages, and returns a
  ``Staged`` plugin. Nothing is installed yet.
- ``review`` gives what the review screen shows (§10.5).
- ``commit`` moves the staged files into place and writes the ``PluginRecord`` and the audit
  row. A module (T3) plugin needs ``trust_code=True``, the admin's "I trust this code".

The policy gate is in place now: ``check_install`` and the checks at the start of ``install`` and
``commit``. The steps behind it come with their tasks. Until then they raise
``NotImplementedError``:

- ``_fetch``: M2-3's sources (``installs.sources``) and fetcher (``installs.fetch``);
- ``_validate_and_stage`` and ``_discard``: M2-2's validation and staging
  (``installs.validate``, ``installs.staging``);
- ``_is_game_gm``: the game's GM check for game-scoped installs (M2-11);
- the other services: M2-5 (locks: ``enable``, ``disable``, ``update``, ``rollback``,
  ``update_all_games``, ``disable_everywhere``) and M2-8 (``review``, ``commit``, ``remove``,
  ``verify``).

A service changes the database in one transaction and writes its audit row there
(``installs.audit.record``). Refusals raise ``Refused`` with a ``code`` and a message the screen
and the CLI show as they are.
"""

from dataclasses import dataclass, field
from pathlib import Path

from django.utils.translation import gettext as _

from taflor_server.installs.policy import (
    GM_TIERS,
    TIER_MODULE,
    is_instance_admin,
    policy,
)


class Refused(Exception):
    """The policy or the actor's role doesn't allow it. ``code`` says which check refused:
    ``source``, ``tier``, ``permission`` or ``trust`` (a module plugin without the admin's
    confirmation)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Staged:
    """A validated plugin in ``plugins/.staging/``, waiting for its review (§10.2).

    ``tier`` is the computed tier (``installs.policy.TIERS``), ``source`` what
    ``PluginRecord.source`` keeps, ``verified`` whether the hash matched a catalogue or manifest
    value. ``game`` is set for a game-scoped install. ``path`` is the staged folder."""

    plugin_id: str
    version: str
    kind: str
    tier: str
    source: dict
    sha256: str
    verified: bool
    manifest: dict = field(repr=False)
    path: Path
    game: object = None


def check_install(pol, *, source_type, tier, admin, game=None, game_gm=False):
    """Refuse an install the policy ``pol`` or the actor's role doesn't allow (§10.5, §10.10).

    - The source must be in ``sources`` and the tier in ``allow_tiers``. Without ``module`` there,
      no module (T3) plugin is installed, by anyone (RK-4).
    - Instance-wide (no ``game``): the instance admin only (``admin``).
    - Into one game: content or a skin only. The admin may, and the game's GM (``game_gm``)
      where ``gm_may_install`` has the tier.
    """
    if not pol.allows_source(source_type):
        raise Refused(
            "source",
            _("This instance doesn't install plugins from %(source)s.")
            % {"source": source_type},
        )
    if not pol.allows_tier(tier):
        raise Refused(
            "tier",
            _("This instance doesn't install plugins of the %(tier)s tier.")
            % {"tier": tier},
        )
    if game is None:
        if not admin:
            raise Refused(
                "permission",
                _("Only the instance admin installs plugins for everyone."),
            )
        return
    if tier not in GM_TIERS:
        raise Refused(
            "tier", _("A game takes content and skins only. Ask the instance admin.")
        )
    if not admin and not (game_gm and tier in pol.gm_may_install):
        raise Refused(
            "permission", _("You may not install plugins of this tier into this game.")
        )


def install(source, *, actor, game=None):
    """Fetch, validate and stage a plugin from ``source`` and return it ``Staged``.

    ``source`` is a dict in ``PluginRecord.source``'s shape, its ``type`` one of
    ``installs.policy.SOURCES`` (``{"type": "folder", "path": "…"}``,
    ``{"type": "github", "repo": "owner/repo", "tag": "v1.2.0"}``). ``game``: a game-scoped
    install (§10.5). ``Refused`` before anything is fetched when the source or the actor's role
    rules it out, and after validation when the tier does, with the staged files removed."""
    pol = policy()
    source_type = source.get("type") if isinstance(source, dict) else None
    if not pol.allows_source(source_type):
        raise Refused(
            "source",
            _("This instance doesn't install plugins from %(source)s.")
            % {"source": source_type},
        )
    admin = is_instance_admin(actor)
    if game is None and not admin:
        raise Refused(
            "permission", _("Only the instance admin installs plugins for everyone.")
        )
    game_gm = game is not None and not admin and _is_game_gm(game, actor)
    if game is not None and not admin and not game_gm:
        raise Refused("permission", _("You may not install plugins into this game."))
    staged = _validate_and_stage(_fetch(source, pol), pol, game=game)
    try:
        check_install(
            pol,
            source_type=source_type,
            tier=staged.tier,
            admin=admin,
            game=game,
            game_gm=game_gm,
        )
    except Refused:
        _discard(staged)
        raise
    return staged


def review(staged):
    """What the review screen shows for ``staged`` (§10.5): tier, ``api`` range and
    ``requires``, what it contributes, permissions with their reasons, capabilities, CSP origins
    per directive, a code plugin's module count (a warning above 10), size, source, hash and
    whether it is verified. For an update, what changed since the installed version, and whether
    permissions, CSP origins or the tier grew. A dict (M2-8)."""
    raise NotImplementedError("M2-8")


def commit(staged, *, actor, trust_code=False):
    """Move ``staged`` into ``plugins/<id>/<version>/`` (game-scoped:
    ``plugins/g/<game>/<id>/<version>/``), write ``.install.json``, the ``PluginRecord`` and the
    audit row, and return the record. Installing a version changes no game's lock (§10.6).
    ``Refused("trust")`` for a module (T3) plugin without ``trust_code``. The same ``id@version``
    with other bytes in the same namespace is refused (§10.2 immutability)."""
    if staged.tier == TIER_MODULE and not trust_code:
        raise Refused(
            "trust",
            _("Confirm that you trust this plugin's code before installing it."),
        )
    raise NotImplementedError("M2-8")


def update(game, plugin_id, version, *, actor):
    """Pin ``game`` to the installed ``plugin_id@version`` (§10.6), after the lock resolves with
    it. A grown permission set, CSP origins or tier must have been confirmed on the review
    screen. Returns the game's new lock (M2-5)."""
    raise NotImplementedError("M2-5")


def rollback(game, plugin_id, version, *, actor):
    """Pin ``game`` back to an older installed ``plugin_id@version`` (§10.6). Refused for a
    system whose schema migrations aren't reversible (§8). Returns the game's new lock (M2-5)."""
    raise NotImplementedError("M2-5")


def update_all_games(plugin_id, version, *, actor):
    """The admin's "update all games": pin every game that enables ``plugin_id`` to ``version``
    where its lock resolves. Returns the games moved and the games left, with why (M2-5)."""
    raise NotImplementedError("M2-5")


def enable(game, plugin_id, *, actor, version=None):
    """Enable ``plugin_id`` in ``game``, from the installed and allowed set, at ``version`` or
    the newest installed one. Refused when the lock doesn't resolve (``requires``,
    ``conflicts``, ranges). Returns the game's new lock (M2-5)."""
    raise NotImplementedError("M2-5")


def disable(game, plugin_id, *, actor):
    """Disable ``plugin_id`` in ``game``. Refused for a ``required`` plugin and while an enabled
    plugin requires it. Returns the game's new lock (M2-5)."""
    raise NotImplementedError("M2-5")


def disable_everywhere(plugin_id, *, actor):
    """Disable ``plugin_id`` in every game that enables it, the step before an uninstall
    (§10.7). Returns the games changed (M2-5)."""
    raise NotImplementedError("M2-5")


def remove(plugin_id, version, *, actor, game=None, delete_data=False):
    """Uninstall ``plugin_id@version`` (§10.7). Refused while a game enables it, and for a
    bundled plugin. ``delete_data`` deletes its data per namespace in one transaction after a
    backup, else the data stays for a re-install (M2-8)."""
    raise NotImplementedError("M2-8")


def verify(plugin_id=None, version=None, *, game=None):
    """Check the installed files against the hashes in ``.install.json`` (``taflor plugin
    verify``, §10.2), for one version, one plugin or everything. Returns the problems, one text
    each, empty when every file matches (M2-8)."""
    raise NotImplementedError("M2-8")


# The pipeline steps of other tasks, see the module docstring.


def _fetch(source, pol):
    """The plugin's bytes or folder from ``source`` (M2-3)."""
    raise NotImplementedError("M2-3")


def _validate_and_stage(fetched, pol, *, game=None):
    """Validate what ``_fetch`` returned, compute its tier, stage it and return it ``Staged``
    (M2-2)."""
    raise NotImplementedError("M2-2")


def _discard(staged):
    """Remove a staged plugin that won't be committed (M2-2)."""
    raise NotImplementedError("M2-2")


def _is_game_gm(game, user):
    """Whether ``user`` is a GM of ``game`` (M2-11)."""
    raise NotImplementedError("M2-11")
