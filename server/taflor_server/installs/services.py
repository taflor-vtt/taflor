"""The install services (SPEC §10, §11.2): what the management screens and the ``taflor plugin``
CLI both call, so they share one validation path.

Every source feeds one pipeline, fetch, validate, stage, review, commit (§10.1):

- ``install`` checks the policy and the actor, fetches (``installs.sources``), validates
  (``installs.validate``) and stages (``installs.staging``), and returns a ``Staged`` plugin.
  Nothing is installed yet.
- ``review`` gives what the review screen shows (§10.5), with what grew since the newest
  installed version (``installs.review``).
- ``commit`` checks the policy again, moves the staged files into place and writes the
  ``PluginRecord`` and the audit row. A module (T3) plugin needs ``trust_code=True``, the
  admin's "I trust this code". The instance keeps the two newest versions of a plugin and every
  version a game pins, and removes the others (§10.6).
- ``discard`` removes a staged plugin the review turned down.

The other services work on installed plugins: ``remove`` with ``data_left``, ``verify`` and
``preinstall`` (§10.10 ``preinstalled``). ``enable``, ``disable``, ``update``, ``rollback``,
``update_all_games`` and ``disable_everywhere`` change games' locks through
``taflor_server.locks``. ``install_options``, ``installed``, ``bundled_ids`` and
``catalogue`` give the management screens what they list (§11.1), so they read nothing else.

A version that was removed comes back only with the same bytes (``RemovedPluginVersion``):
browsers cache ``/plugins/<id>/<version>/`` as immutable, and ``locks`` reads a version's
files once per process.

The actor is a user, or ``OPERATOR`` for the operator at the command line, who counts as the
instance admin and has no account. A service changes the database in one transaction and
writes its audit row there (``installs.audit.record``). Refusals raise ``Refused`` with a
``code`` and a message the screen and the CLI show as they are.

A dev link (``{"type": "folder", "path": …, "dev": True}``, DEBUG only) isn't copied: its
record points at the folder, which the ``/plugins/`` route serves with ``no-cache``. Linking
again replaces the record and moves the games that pinned the old one.
"""

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from taflor_server import bundled
from taflor_server.host import get_host
from taflor_server.installs import (
    audit,
    catalogues,
    game_scope,
    semver,
    signing,
    sources,
    staging,
    validate,
)
from taflor_server.installs import review as reviews
from taflor_server.installs.fetch import FetchError
from taflor_server.installs.policy import (
    GM_TIERS,
    TIER_CONTENT,
    TIER_IFRAME,
    TIER_MODULE,
    TIER_SKIN,
    TIERS,
    is_instance_admin,
    policy,
)
from taflor_server.installs.storage import plugins_root
from taflor_server.models import (
    Game,
    PluginRecord,
    RemovedPluginVersion,
    Table,
    TableObject,
    UserPrefs,
    localized,
)

logger = logging.getLogger(__name__)

MB = 1024 * 1024
#: How many of the newest versions of a plugin the instance keeps, pinned or not (§10.6).
KEEP_VERSIONS = 2


class _Operator:
    """The operator at the command line (``taflor plugin``): the instance admin, without an
    account. The audit rows of its actions have no actor."""

    is_authenticated = False

    def __repr__(self):
        return "OPERATOR"


OPERATOR = _Operator()


class Refused(Exception):
    """The policy, the actor's role or the plugin doesn't allow it. ``code`` says which check
    refused:

    - ``source``, ``tier``, ``permission`` or ``trust`` (a module plugin without the admin's
      confirmation): the policy and the actor;
    - ``fetch`` (the source failed), ``invalid`` (validation, with one line per reason in
      ``errors``), ``installed`` (that version is there already), ``missing`` (it isn't);
    - ``bundled``, ``enabled`` (a game still enables it), ``data``, ``backup`` (``remove``);
    - ``confirm`` (an update grows permissions, CSP origins or the tier, in ``detail``),
      ``locked`` (``plugins.locked``: only the operator changes the plugin);
    - ``quota`` (a game's own installs would take more than ``game_quota_mb``) and
      ``conflict`` (the game uses the id from the other namespace, ``installs.game_scope``);
    - ``blocked``: a catalogue in use blocks that version, or the official index switched it
      off as malware (§10.12, ``installs.catalogues``);
    - the codes of ``taflor_server.locks.LockRefused`` for a lock change."""

    def __init__(self, code, message, *, errors=(), detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.errors = list(errors)
        self.detail = detail


@dataclass(frozen=True)
class Staged:
    """A validated plugin in ``plugins/.staging/``, waiting for its review (§10.2).

    ``tier`` is the computed tier (``installs.policy.TIERS``), ``source`` what
    ``PluginRecord.source`` keeps, ``verified`` whether the hash matched a catalogue or manifest
    value. ``game`` is set for a game-scoped install. ``path`` is the staged folder, or the
    linked folder of a dev link. ``checked`` is validation's ``Checked``, for the review."""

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
    checked: object = field(default=None, repr=False, compare=False)


def is_admin(actor):
    """Whether ``actor`` is the instance admin: ``OPERATOR``, or a user with the role."""
    return actor is OPERATOR or is_instance_admin(actor)


def _user(actor):
    """The account behind ``actor``, None for the operator."""
    return (
        actor
        if actor is not OPERATOR and getattr(actor, "is_authenticated", False)
        else None
    )


def _is_dev(source):
    return (
        isinstance(source, dict)
        and source.get("type") == "folder"
        and bool(source.get("dev"))
    )


def _label(plugin_id, version):
    return f"{plugin_id}@{version}"


def _refuse_source(source_type):
    raise Refused(
        "source",
        _("This instance doesn't install plugins from %(source)s.")
        % {"source": source_type},
    )


def _refuse_folder():
    raise Refused(
        "permission", _("Only the instance admin installs from a folder on the server.")
    )


def check_install(
    pol, *, source_type, tier, admin, game=None, game_gm=False, dev=False
):
    """Refuse an install the policy ``pol`` or the actor's role doesn't allow (§10.5, §10.10).

    - The source must be in ``sources`` and the tier in ``allow_tiers``. Without ``module`` there,
      no module (T3) plugin is installed, by anyone (RK-4). A dev link (``dev``) is no source of
      the policy: it needs DEBUG instead, and the instance admin.
    - Instance-wide (no ``game``): the instance admin only (``admin``).
    - Into one game: content or a skin only. The admin may, and the game's GM (``game_gm``)
      where ``gm_may_install`` has the tier.
    """
    if dev:
        if not settings.DEBUG:
            raise Refused("source", _("Dev links work only with DEBUG on."))
        if game is not None:
            raise Refused(
                "source", _("A dev link is for the whole instance, not one game.")
            )
    elif not pol.allows_source(source_type):
        _refuse_source(source_type)
    if source_type == "folder" and not admin:
        _refuse_folder()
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
    ``installs.policy.SOURCES``:

    - ``{"type": "folder", "path": "/srv/lantern"}``, a dev link with ``"dev": True``;
    - ``{"type": "zip", "upload": <bytes or an uploaded file>, "filename": "lantern.zip"}``;
    - ``{"type": "github", "repo": "owner/repo", "tag": "v1.2.0"}`` (the tag is optional);
    - ``{"type": "manifest_url", "manifest": "https://…/table-plugin.json"}``;
    - ``{"type": "catalog", "id": "lantern", "version": "1.2.0", "catalog": "https://…"}``:
      version and catalogue are optional, and the catalogue must be one of ``catalogs``.

    ``{"type": "bundled"}`` is refused: bundled plugins come with Taflor. ``game``: a
    game-scoped install (§10.5). ``Refused`` before anything is fetched when the source or the
    actor's role rules it out, and after validation when the tier does, with the staged files
    removed."""
    pol = policy()
    source_type = source.get("type") if isinstance(source, dict) else None
    dev = _is_dev(source)
    if source_type == "bundled":
        raise Refused(
            "source",
            _(
                "Bundled plugins come with Taflor. They are never installed, only switched on or "
                "off per game."
            ),
        )
    if dev:
        if not settings.DEBUG:
            raise Refused("source", _("Dev links work only with DEBUG on."))
    elif not pol.allows_source(source_type):
        _refuse_source(source_type)
    admin = is_admin(actor)
    if game is None and not admin:
        raise Refused(
            "permission", _("Only the instance admin installs plugins for everyone.")
        )
    if source_type == "folder" and not admin:
        _refuse_folder()
    game_gm = game is not None and not admin and _is_game_gm(game, actor)
    if game is not None and not admin and not game_gm:
        raise Refused("permission", _("You may not install plugins into this game."))
    staged = _validate_and_stage(_fetch(source, pol), pol, game=game, actor=actor)
    try:
        check_install(
            pol,
            source_type=source_type,
            tier=staged.tier,
            admin=admin,
            game=game,
            game_gm=game_gm,
            dev=dev,
        )
        game_scope.check_staged(staged)
        _refuse_blocked(staged.plugin_id, staged.version, staged.sha256)
    except Refused:
        _discard(staged)
        raise
    return staged


def _refuse_blocked(plugin_id, version, sha256):
    """``Refused("blocked")`` when a catalogue in use blocks ``plugin_id@version`` with
    ``sha256`` (§10.12)."""
    reason = catalogues.refusal(plugin_id, version, sha256)
    if reason:
        raise Refused("blocked", reason)


def _refuse_blocked_record(record):
    """``Refused("blocked")`` for a pin of ``record`` it may not get: blocked, or switched off
    as malware."""
    if record.switched_off:
        raise Refused(
            "blocked",
            _(
                "%(plugin)s was switched off because the official index blocks it as "
                "malware: %(reason)s"
            )
            % {
                "plugin": _label(record.plugin_id, record.version),
                "reason": record.switched_off.get("reason", ""),
            },
        )
    _refuse_blocked(record.plugin_id, record.version, record.sha256)


def review(staged):
    """What the review screen shows for ``staged`` (§10.5), a dict (``installs.review.summary``)
    with ``game`` (the game's key or None) and, when an older version is installed in the same
    namespace, ``update_of`` (its version), ``growth`` (``installs.review.growth``) and ``grew``.
    """
    checked = staged.checked
    info = reviews.summary(
        staged.manifest,
        tier=staged.tier,
        source=staged.source,
        sha256=staged.sha256,
        verified=staged.verified,
        size=checked.size if checked is not None else None,
        modules=checked.modules if checked is not None else (),
        warnings=checked.warnings if checked is not None else (),
        files=checked.files if checked is not None else None,
    )
    info["version"] = staged.version
    info["game"] = staged.game.key if staged.game is not None else None
    status = catalogues.status_of(staged.plugin_id, staged.version, staged.sha256)
    info["yanked"] = (
        {"reason": status.reason, "catalog": status.catalog}
        if status is not None and status.status == sources.YANKED
        else None
    )
    previous = newest_record(
        staged.plugin_id, game=staged.game, other_than=staged.version
    )
    info["update_of"] = previous.version if previous else None
    info["growth"] = None
    info["grew"] = False
    if previous is not None:
        change = reviews.growth(
            previous.manifest, previous.tier, staged.manifest, staged.tier
        )
        info["growth"] = change
        info["grew"] = reviews.grew(change)
    return info


def commit(staged, *, actor, trust_code=False, note=None):
    """Move ``staged`` into ``plugins/<id>/<version>/`` (game-scoped:
    ``plugins/g/<game>/<id>/<version>/``) and write the ``PluginRecord`` and the audit row, in
    one transaction, and return the record. Installing a version changes no game's lock
    (§10.6).

    The policy and the actor are checked again, as they are now: a staged plugin the policy no
    longer allows is refused and discarded. A game-scoped commit holds a lock on the game's row
    while it checks the game's rules and quota (``game_scope.check_staged``) and moves the
    files, so commits into one game run one after the other. ``Refused("trust")`` for a module
    (T3) plugin without ``trust_code``, which keeps it staged. The same ``id@version`` in the same namespace
    is refused (§10.2 immutability). ``note`` goes into the audit row's detail
    (``"preinstalled"``).

    ``staged.tier`` and ``staged.source`` are trusted as ``install`` found them, so a screen that
    spans two requests keeps the ``Staged`` on the server and never rebuilds it from form data.
    """
    pol = policy()
    admin = is_admin(actor)
    game = staged.game
    dev = _is_dev(staged.source)
    try:
        game_gm = game is not None and not admin and _is_game_gm(game, actor)
        check_install(
            pol,
            source_type=staged.source.get("type"),
            tier=staged.tier,
            admin=admin,
            game=game,
            game_gm=game_gm,
            dev=dev,
        )
        _refuse_blocked(staged.plugin_id, staged.version, staged.sha256)
    except Refused:
        _discard(staged)
        raise
    if staged.tier == TIER_MODULE and not trust_code:
        raise Refused(
            "trust",
            _("Confirm that you trust this plugin's code before installing it."),
        )
    root = None if dev else plugins_root()
    game_key = game.key if game is not None else None
    target = None
    try:
        with transaction.atomic():
            checking = staged
            if game is not None:
                # One commit into a game at a time, so two can't both pass the quota below,
                # and the check reads the game's pins as they are under the lock.
                locked = Game.objects.select_for_update().get(pk=game.pk)
                checking = replace(staged, game=locked)
            try:
                game_scope.check_staged(checking)
            except Refused:
                _discard(staged)
                raise
            replaced = []
            if dev:
                replaced = list(
                    _records(staged.plugin_id, game=None)
                    .select_for_update()
                    .filter(source__dev=True)
                    .exclude(version=staged.version)
                )
            try:
                with transaction.atomic():
                    record = PluginRecord.objects.create(
                        plugin_id=staged.plugin_id,
                        version=staged.version,
                        kind=staged.kind,
                        tier=staged.tier,
                        source=staged.source,
                        sha256=staged.sha256,
                        verified=staged.verified,
                        manifest=staged.manifest,
                        game=game,
                        installed_by=_user(actor),
                    )
            except IntegrityError:
                raise Refused(
                    "installed",
                    _("%(plugin)s is installed already.")
                    % {"plugin": _label(staged.plugin_id, staged.version)},
                ) from None
            if not dev:
                try:
                    target = staging.commit(root, staged, game=game_key)
                except staging.StagingError as error:
                    raise Refused("installed", str(error)) from None
            detail = {
                "kind": staged.kind,
                "tier": staged.tier,
                "source": staged.source.get("type"),
                "verified": staged.verified,
            }
            if note:
                detail["note"] = note
            audit.record(
                audit.PLUGIN_INSTALL,
                actor=actor,
                target=_label(staged.plugin_id, staged.version),
                game=game,
                detail=detail,
                sha256=staged.sha256,
            )
            if replaced:
                _replace_dev_links(replaced, record, actor)
            else:
                _prune(staged.plugin_id, game, actor, installed=record)
    except BaseException:
        if target is not None:
            staging.uninstall(root, staged.plugin_id, staged.version, game_key)
        raise
    if not dev:
        # Hash the new files now, not on the first table page (``locks.warm``).
        transaction.on_commit(lambda: _warm(record))
    return record


def _warm(record):
    from taflor_server import locks

    try:
        locks.warm(record)
    except OSError:
        logger.exception("Could not read the files of %s", record)


def discard(staged):
    """Remove a staged plugin the review turned down."""
    _discard(staged)


def _replace_dev_links(replaced, record, actor):
    """Linking a folder again: the games that pinned an older link of it move to the new one,
    and the older records go."""
    from taflor_server import locks

    for old in replaced:
        own = game_scope.own_pin_game_ids(old.plugin_id)
        for game in locks.enabling_games(old.plugin_id, old.version):
            if game.pk not in own:
                locks.pin(game, old.plugin_id, record.version)
        old.delete()


def _prune(plugin_id, game, actor, *, installed):
    """Keep the ``KEEP_VERSIONS`` newest versions of ``plugin_id`` in the namespace, every
    version a game pins and ``installed``, the record the commit just wrote, and remove the
    others (§10.6), their files after the transaction commits. An older version installed
    again stays until the next install, so a game can pin it first."""
    from taflor_server import locks

    # In Python: a JSON lookup on a missing "dev" key is NULL, which ``exclude`` drops too.
    records = _by_version(
        record
        for record in _records(plugin_id, game=game).select_for_update()
        if not _is_dev(record.source)
    )
    if len(records) <= KEEP_VERSIONS:
        return
    pinned = locks.pinned_versions(plugin_id)
    for record in records[:-KEEP_VERSIONS]:
        if record.pk == installed.pk or record.version in pinned:
            continue
        audit.record(
            audit.PLUGIN_REMOVE,
            actor=actor,
            target=_label(record.plugin_id, record.version),
            game=game,
            detail={"note": "pruned", "data": "kept"},
            sha256=record.sha256,
        )
        _remove_files_on_commit(record)
        record.delete()


def _remove_files_on_commit(record):
    """Remove ``record``'s files once the transaction commits, and make ``locks`` read the
    installed files again: it keeps what it read per folder, and the same version may come
    back. In the transaction, a ``RemovedPluginVersion`` keeps its hash, so it comes back only
    with the same bytes."""
    if _is_dev(record.source):
        return
    RemovedPluginVersion.objects.update_or_create(
        plugin_id=record.plugin_id,
        version=record.version,
        game=record.game,
        defaults={"sha256": record.sha256, "removed_at": timezone.now()},
    )
    root = plugins_root()
    game_key = record.game.key if record.game_id else None
    plugin_id, version = record.plugin_id, record.version

    def remove_files():
        from taflor_server import locks

        staging.uninstall(root, plugin_id, version, game_key)
        locks.forget_installed_assets()

    transaction.on_commit(remove_files)


# -- installed plugins ---------------------------------------------------------------------


def _records(plugin_id=None, *, game=None):
    """The install records of ``plugin_id`` (or all) in the namespace of ``game``."""
    records = PluginRecord.objects.filter(bundled=False, game=game)
    if plugin_id is not None:
        records = records.filter(plugin_id=plugin_id)
    return records


def _version_key(record):
    try:
        return (
            1,
            semver.parse_version(record.version.split("+", 1)[0]),
            record.installed_at,
        )
    except ValueError:
        return (0, None, record.installed_at)


def _by_version(records):
    """``records`` oldest version first: semver order, then the install time."""
    records = list(records)
    semvers = sorted(
        (r for r in records if _version_key(r)[0]), key=lambda r: _version_key(r)[1:]
    )
    others = sorted(
        (r for r in records if not _version_key(r)[0]), key=lambda r: r.installed_at
    )
    return others + semvers


def newest_record(plugin_id, *, game=None, other_than=None):
    """The record of the newest installed version of ``plugin_id`` in the namespace of
    ``game``, leaving out ``other_than``. None without one."""
    records = _records(plugin_id, game=game)
    if other_than is not None:
        records = records.exclude(version=other_than)
    ordered = _by_version(records)
    return ordered[-1] if ordered else None


def data_left(plugin_id, *, game=None):
    """What ``plugin_id`` left behind (§7.11, §10.7), counted per namespace: ``objects`` of its
    kinds (``<id>:<name>``), objects with ``data.ext.<id>``, tables with ``table.ext.<id>``,
    user preferences with ``<id>.<key>`` keys and its ``documents`` (§5.5, its ``system``).
    Only ``game``'s for a game-scoped plugin."""
    from taflor_server.documents import store as documents

    objects = TableObject.objects.all()
    tables = Table.objects.all()
    prefs = UserPrefs.objects.all()
    if game is not None:
        objects = objects.filter(table__game=game)
        tables = tables.filter(game=game)
        prefs = prefs.filter(game=game)
    return {
        "objects": objects.filter(kind__startswith=f"{plugin_id}:").count(),
        "object_data": objects.filter(data__ext__has_key=plugin_id).count(),
        "table_data": tables.filter(settings__ext__has_key=plugin_id).count(),
        "prefs": _with_prefs(prefs, plugin_id).count(),
        "documents": documents.of_plugin(plugin_id, game).count(),
    }


def _with_prefs(prefs, plugin_id):
    """The rows of ``prefs`` with a key of ``plugin_id`` (``<id>.<key>``)."""
    column = (
        f"{connection.ops.quote_name(UserPrefs._meta.db_table)}."
        f"{connection.ops.quote_name('values')}"
    )
    # A plugin id has only a-z, 0-9 and "-", so it needs no LIKE escapes.
    return prefs.extra(
        where=[
            f"EXISTS (SELECT 1 FROM jsonb_object_keys({column}) AS k WHERE k LIKE %s)"
        ],
        params=[f"{plugin_id}.%"],
    )


def _delete_data(plugin_id, game):
    """Delete what ``data_left`` counts, in the caller's transaction."""
    from taflor_server.documents import store as documents

    documents.delete_of_plugin(plugin_id, game)
    objects = TableObject.objects.all()
    tables = Table.objects.all()
    prefs = UserPrefs.objects.all()
    if game is not None:
        objects = objects.filter(table__game=game)
        tables = tables.filter(game=game)
        prefs = prefs.filter(game=game)
    objects.filter(kind__startswith=f"{plugin_id}:").delete()
    for obj in objects.select_for_update().filter(data__ext__has_key=plugin_id):
        ext = dict(obj.data["ext"])
        ext.pop(plugin_id, None)
        obj.data = {**obj.data, "ext": ext}
        obj.save(update_fields=["data"])
    for table in tables.select_for_update().filter(settings__ext__has_key=plugin_id):
        ext = dict(table.settings["ext"])
        ext.pop(plugin_id, None)
        table.settings = {**table.settings, "ext": ext}
        table.save(update_fields=["settings"])
    prefix = f"{plugin_id}."
    for row in _with_prefs(prefs, plugin_id).select_for_update():
        row.values = {
            key: value
            for key, value in row.values.items()
            if not key.startswith(prefix)
        }
        row.save(update_fields=["values"])


def remove(
    plugin_id, version=None, *, actor, game=None, delete_data=False, backup_done=False
):
    """Uninstall ``plugin_id@version``, or every version of it without ``version`` (§10.7), from
    the namespace of ``game``. Returns ``{"removed": [versions], "data": data_left(...),
    "deleted": delete_data}``.

    Refused for a bundled plugin, which can only be disabled, and while a game enables the
    plugin (``Refused("enabled")``, its ``detail`` names the games). ``delete_data`` deletes
    what ``data_left`` counts in the same transaction, only with the last version and only after
    a backup: ``backup_done`` says the caller made one. The standalone ``taflor plugin remove``
    runs ``taflor backup`` first. A preconfigured host owns its backups and confirms them
    (``--backup-done``). Without ``delete_data`` the data stays: fallbacks render, and a
    re-install brings it back."""
    from taflor_server import locks

    admin = is_admin(actor)
    if game is None and not admin:
        raise Refused("permission", _("Only the instance admin removes plugins."))
    if game is not None and not admin and not _is_game_gm(game, actor):
        raise Refused("permission", _("You may not remove plugins from this game."))
    if game is None and plugin_id in bundled.plugin_ids():
        raise Refused(
            "bundled",
            _("%(plugin)s comes with Taflor. It can only be switched off per game.")
            % {"plugin": plugin_id},
        )
    records = _records(plugin_id, game=game)
    if version is not None:
        records = records.filter(version=version)
    if not records.exists():
        raise Refused(
            "missing",
            _("%(plugin)s is not installed.")
            % {"plugin": _label(plugin_id, version) if version else plugin_id},
        )
    enabling = list(locks.enabling_games(plugin_id, version, game=game))
    if game is None:
        # A game that pins its own install of the id doesn't use the instance's.
        own = game_scope.own_pin_game_ids(plugin_id)
        enabling = [g for g in enabling if g.pk not in own]
    else:
        # Only a pin of the game's own install keeps it: the instance's may go on.
        enabling = [
            g
            for g in enabling
            if game_scope.scope_of(g, plugin_id, _pinned(g, plugin_id))
            == game_scope.SCOPE_GAME
        ]
    if enabling:
        raise Refused(
            "enabled",
            _("%(plugin)s is still enabled in %(games)s. Disable it there first.")
            % {"plugin": plugin_id, "games": ", ".join(str(g) for g in enabling)},
            detail={"games": [g.key for g in enabling]},
        )
    data = data_left(plugin_id, game=game)
    if delete_data:
        # Any namespace: the instance's data includes the games that have their own install.
        others = PluginRecord.objects.filter(
            plugin_id=plugin_id, bundled=False
        ).exclude(pk__in=records.values("pk"))
        if game is not None:
            # The instance's and this game's own: what other games installed stays unnamed.
            others = others.filter(Q(game=None) | Q(game=game))
        if others.exists():
            raise Refused(
                "data",
                _("Other installs of %(plugin)s stay, so its data stays too.")
                % {"plugin": plugin_id},
            )
        if not backup_done:
            raise Refused(
                "backup", _("Back up the instance before deleting a plugin's data.")
            )
    removed = []
    with transaction.atomic():
        if delete_data:
            _delete_data(plugin_id, game)
        for record in _by_version(records.select_for_update()):
            audit.record(
                audit.PLUGIN_REMOVE,
                actor=actor,
                target=_label(record.plugin_id, record.version),
                game=game,
                detail={"data": "deleted" if delete_data else "kept", "left": data},
                sha256=record.sha256,
            )
            _remove_files_on_commit(record)
            removed.append(record.version)
            record.delete()
    return {"removed": removed, "data": data, "deleted": delete_data}


def verify(plugin_id=None, version=None, *, game=None):
    """Check the installed files against the hashes in ``.install.json`` (``taflor plugin
    verify``, §10.2), for one version, one plugin or everything (every namespace unless
    ``game`` is given). Returns the problems, one text each, empty when every file matches. A
    dev link's folder changes by design, so only its presence is checked."""
    records = PluginRecord.objects.filter(bundled=False).select_related("game")
    if plugin_id is not None:
        records = records.filter(plugin_id=plugin_id)
    if version is not None:
        records = records.filter(version=version)
    if game is not None:
        records = records.filter(game=game)
    problems = []
    root = None
    for record in records.order_by("plugin_id", "game_id", "installed_at", "pk"):
        label = _label(record.plugin_id, record.version)
        if record.game_id:
            label += f" ({record.game.key})"
        if _is_dev(record.source):
            if not Path(record.source.get("path", "")).is_dir():
                problems.append(f"{label}: the linked folder is missing")
            continue
        root = root or plugins_root()
        folder = staging.target_of(
            root,
            record.plugin_id,
            record.version,
            record.game.key if record.game_id else None,
        )
        if not folder.is_dir():
            problems.append(f"{label}: its folder is missing")
            continue
        problems += [f"{label}: {problem}" for problem in staging.verify(folder)]
    return problems


def update_source(plugin_id, version=None, *, game=None):
    """The on-demand update check (§10.7) of ``plugin_id``'s newest installed version: ``(the
    version its source offers, the source to ``install`` it from)``, or ``(None, None)`` when it
    is up to date. ``version`` asks for that version instead of the newest. ``Refused("missing")``
    when it isn't installed, ``Refused("source")`` when its source has no update check
    (folders, uploads, branches)."""
    record = newest_record(plugin_id, game=game)
    if record is None:
        raise Refused(
            "missing", _("%(plugin)s is not installed.") % {"plugin": plugin_id}
        )
    stored = dict(record.source)
    kind = stored.get("type")
    if kind not in ("github", "manifest_url", "catalog") or stored.get("track_branch"):
        raise Refused(
            "source",
            _(
                "%(plugin)s came from %(source)s, which has no update check. Install the new "
                "version from its source."
            )
            % {"plugin": plugin_id, "source": kind},
        )
    if version is None:
        try:
            version = sources.available_version(
                stored,
                token=policy().github_token or None,
                index=catalogues.load(stored["catalog"], fresh=True)
                if kind == "catalog"
                else None,
            )
        except FetchError as error:
            raise Refused("fetch", str(error)) from None
        if version is None or not _by_version_text(record.version) < _by_version_text(
            version
        ):
            return None, None
    if kind == "github":
        source = {"type": "github", "repo": stored["repo"]}
        if version is not None and stored.get("tag", "").startswith("v"):
            source["tag"] = f"v{version}"
        elif version is not None:
            source["tag"] = version
    elif kind == "manifest_url":
        # A manifest URL always names its latest version.
        source = {"type": "manifest_url", "manifest": stored["manifest"]}
    else:
        source = {
            "type": "catalog",
            "catalog": stored["catalog"],
            "id": stored.get("id", plugin_id),
            "version": version,
        }
    return version, source


def _by_version_text(version):
    try:
        return (1, semver.parse_version(version.split("+", 1)[0]))
    except ValueError:
        return (0,)


# -- preinstalled plugins (§10.10) -----------------------------------------------------------


def preinstall(*, actor=OPERATOR):
    """Install every ``preinstalled`` entry (``id@range``) that no installed version satisfies,
    the newest matching version from the configured catalogues, at ``taflor serve`` start and
    through ``taflor_plugins_preinstall``. A bundled id is a no-op. The operator's
    configuration names them, so a module plugin needs no "I trust this code", but the policy's
    tiers still hold. A failure is logged and the next entry goes on. Returns ``[(entry,
    outcome)]``, the outcome ``"bundled"``, ``"present"``, ``"installed <version>"`` or
    ``"failed: <reason>"``. Running it again installs nothing new."""
    pol = policy()
    bundled_ids = set(bundled.plugin_ids())
    results = []
    for entry in pol.preinstalled:
        plugin_id, _at, wanted = entry.partition("@")
        if plugin_id in bundled_ids:
            results.append((entry, "bundled"))
            continue
        versions = _records(plugin_id, game=None).values_list("version", flat=True)
        if any(_satisfies(version, wanted) for version in versions):
            results.append((entry, "present"))
            continue
        try:
            source = _catalogue_source(pol, plugin_id, wanted)
            staged = install(source, actor=actor)
            try:
                record = commit(
                    staged, actor=actor, trust_code=True, note="preinstalled"
                )
            except BaseException:
                _discard(staged)
                raise
        except Exception as error:  # noqa: BLE001 - a failure must not stop the start
            reason = error.message if isinstance(error, Refused) else str(error)
            logger.warning("Preinstalling %s failed: %s", entry, reason)
            results.append((entry, f"failed: {reason}"))
            continue
        results.append((entry, f"installed {record.version}"))
    return results


def _satisfies(version, wanted):
    try:
        return semver.satisfies(version, wanted)
    except ValueError:
        return False


def _catalogue_source(pol, plugin_id, wanted):
    """The catalogue source of the newest version of ``plugin_id`` in ``wanted``."""
    if not pol.allows_source("catalog") or not pol.catalogs:
        raise Refused(
            "source",
            _("Preinstalling %(plugin)s needs a catalogue in plugins.catalogs.")
            % {"plugin": plugin_id},
        )
    for catalog in pol.catalogs:
        try:
            entries = sources.parse_catalogue(catalogues.load(catalog, fresh=True))
        except FetchError as error:
            logger.warning("The catalogue %s failed: %s", catalog, error)
            continue
        matching = [
            entry["version"]
            for entry in sources.offered(entries.get(plugin_id, ()))
            if _satisfies(entry["version"], wanted)
        ]
        if matching:
            return {
                "type": "catalog",
                "catalog": catalog,
                "id": plugin_id,
                "version": sources.newest(matching),
            }
    raise Refused(
        "missing",
        _("No catalogue has %(plugin)s in %(range)s.")
        % {"plugin": plugin_id, "range": wanted},
    )


# -- games' locks (§10.6, taflor_server.locks) -----------------------------------------------


def _may_manage(game, actor):
    if not is_admin(actor) and not _is_game_gm(game, actor):
        raise Refused(
            "permission", _("Only the game's GM or the instance admin may do that.")
        )


def _lock(call, *args):
    """Run a lock change and turn its refusal into ``Refused``."""
    from taflor_server import locks

    try:
        return call(*args)
    except locks.LockRefused as error:
        raise Refused(error.code, error.message) from None


def _visible_record(game, plugin_id, version):
    """The record of ``plugin_id@version`` the game can pin: the instance's or its own."""
    record = (
        PluginRecord.objects.filter(plugin_id=plugin_id, version=version, bundled=False)
        .filter(Q(game=None) | Q(game=game))
        .first()
    )
    if record is None:
        raise Refused(
            "missing",
            _("%(plugin)s is not installed.") % {"plugin": _label(plugin_id, version)},
        )
    return record


def _pinned(game, plugin_id):
    from taflor_server import locks

    return (locks.stored(game).get("pins") or {}).get(plugin_id)


def _check_growth(game, plugin_id, record, confirm_growth):
    """``growth`` from the version ``game`` pins now to ``record``. ``Refused("confirm")`` when
    it grew and isn't confirmed (SAS3 L-C12)."""
    current = _pinned(game, plugin_id)
    if current is None or current == record.version:
        return current, None
    old = (
        PluginRecord.objects.filter(plugin_id=plugin_id, version=current, bundled=False)
        .filter(Q(game=None) | Q(game=game))
        .first()
    )
    if old is None:
        return current, None
    change = reviews.growth(old.manifest, old.tier, record.manifest, record.tier)
    if reviews.grew(change) and not confirm_growth:
        raise Refused(
            "confirm",
            _(
                "%(plugin)s %(version)s asks for more than %(current)s. Confirm the update."
            )
            % {"plugin": plugin_id, "version": record.version, "current": current},
            detail=change,
        )
    return current, change


def _refuse_locked(plugin_id):
    """A ``plugins.locked`` plugin is the operator's (§10.10): no screen and no command switches
    it on or off, or moves its version, in one game or in all. The operator changes it in the
    policy (``taflor.toml``)."""
    if plugin_id in policy().locked:
        raise Refused(
            "locked",
            _("%(id)s is set by the operator and can't be changed here.")
            % {"id": plugin_id},
        )


def _repin(action, game, plugin_id, version, actor, confirm_growth):
    _may_manage(game, actor)
    _refuse_locked(plugin_id)
    record = _visible_record(game, plugin_id, version)
    _refuse_blocked_record(record)
    game_scope.check_pin(game, plugin_id, version)
    with transaction.atomic():
        current, change = _check_growth(game, plugin_id, record, confirm_growth)
        from taflor_server import locks

        lock = _lock(locks.pin, game, plugin_id, version)
        audit.record(
            action,
            actor=actor,
            target=_label(plugin_id, version),
            game=game,
            detail={"from": current, "growth": change},
            sha256=record.sha256,
        )
    return lock


def update(game, plugin_id, version, *, actor, confirm_growth=False):
    """Pin ``game`` to the installed ``plugin_id@version`` (§10.6), after the lock resolves with
    it. Grown permissions, CSP origins or a higher tier need ``confirm_growth``. Returns the
    game's new lock."""
    return _repin(audit.PLUGIN_UPDATE, game, plugin_id, version, actor, confirm_growth)


def rollback(game, plugin_id, version=None, *, actor, confirm_growth=False):
    """Pin ``game`` back to an older installed ``plugin_id@version``, by default the newest
    version older than the pinned one (§10.6). Returns the game's new lock."""
    current = _pinned(game, plugin_id)
    if current is None:
        raise Refused(
            "missing",
            _("%(plugin)s is not enabled in this game.") % {"plugin": plugin_id},
        )
    if version is None:
        visible = PluginRecord.objects.filter(
            plugin_id=plugin_id, bundled=False
        ).filter(Q(game=None) | Q(game=game))
        ordered = [record.version for record in _by_version(visible)]
        older = ordered[: ordered.index(current)] if current in ordered else []
        if not older:
            raise Refused(
                "missing",
                _("No version of %(plugin)s older than %(version)s is installed.")
                % {"plugin": plugin_id, "version": current},
            )
        version = older[-1]
    return _repin(
        audit.PLUGIN_ROLLBACK, game, plugin_id, version, actor, confirm_growth
    )


def update_all_games(plugin_id, version, *, actor, confirm_growth=False):
    """The admin's "update all games": pin every game that enables ``plugin_id`` to ``version``
    where its lock resolves. Returns ``(moved games, [(game, locks.LockRefused) left])``."""
    from taflor_server import locks
    from taflor_server.documents import migrations

    if not is_admin(actor):
        raise Refused("permission", _("Only the instance admin updates every game."))
    _refuse_locked(plugin_id)
    record = PluginRecord.objects.filter(
        plugin_id=plugin_id, version=version, bundled=False, game=None
    ).first()
    if record is None:
        raise Refused(
            "missing",
            _("%(plugin)s is not installed.") % {"plugin": _label(plugin_id, version)},
        )
    _refuse_blocked_record(record)
    # A game that pins its own install of the id stays as it is (§10.5).
    own = game_scope.own_pin_game_ids(plugin_id)
    games = [
        g for g in locks.enabling_games(plugin_id).order_by("pk") if g.pk not in own
    ]
    # Every growth is confirmed before any game moves.
    changes = {
        game.pk: _check_growth(game, plugin_id, record, confirm_growth)
        for game in games
    }
    with migrations.shared_budget():
        return _update_games(games, plugin_id, version, record, changes, actor)


def _update_games(games, plugin_id, version, record, changes, actor):
    from taflor_server import locks

    moved, left = [], []
    for game in games:
        # One transaction per game: a system's document migration runs in it (§5.5), and a
        # game it refuses stays as it was without holding the others back. Their runs
        # share one budget (``migrations.shared_budget``): a request does them one after
        # another.
        try:
            with transaction.atomic():
                locks.pin(game, plugin_id, version)
                current, change = changes.get(game.pk, (None, None))
                audit.record(
                    audit.PLUGIN_UPDATE,
                    actor=actor,
                    target=_label(plugin_id, version),
                    game=game,
                    detail={"from": current, "growth": change, "note": "all games"},
                    sha256=record.sha256,
                )
        except locks.LockRefused as error:
            left.append((game, error))
        else:
            moved.append(game)
    return moved, left


#: The audit action of a change of a game's system (§8.1).
GAME_SYSTEM = "game.system"
#: The system of a new standalone game unless its creator picks another (§8.1).
DEFAULT_SYSTEM = "standard"


def system_choices(game=None):
    """The systems a game may choose (§8.1): ``standard`` and every system plugin installed
    or bundled, the instance's and ``game``'s own, as ``[(id, label)]``. A game's current
    system that isn't among them (a host's, such as ``phasesix``) is added as it is."""
    found = {DEFAULT_SYSTEM: DEFAULT_SYSTEM}
    for plugin in bundled.plugins():
        if plugin.kind == "system":
            found[plugin.id] = _system_label(plugin.id, plugin.manifest)
    records = PluginRecord.objects.filter(kind="system", bundled=False)
    records = (
        records.filter(Q(game=None) | Q(game=game))
        if game
        else records.filter(game=None)
    )
    for record in records.order_by("plugin_id"):
        found.setdefault(
            record.plugin_id, _system_label(record.plugin_id, record.manifest or {})
        )
    if game is not None and game.system and game.system not in found:
        found[game.system] = game.system
    return sorted(found.items())


def _system_label(plugin_id, manifest):
    """The title of a system plugin in the request's language, or its id."""
    from taflor_server.models import localized

    title = manifest.get("title")
    title = localized(title) if isinstance(title, dict) else ""
    return title or plugin_id


def set_system(game, system, *, actor):
    """Make ``system`` the system of ``game`` (§8.1, Q9): allowed while the game has no
    documents of its current system (other than plugin state), else ``Refused("documents")``
    with their count. A system plugin installed for the game but off is switched on with
    it. Writes an audit row. Returns the game's row."""
    from django.core.exceptions import ValidationError

    from taflor_server.documents import schemas
    from taflor_server.models import Document, Game

    _may_manage(game, actor)
    system = (system or "").strip()
    try:
        Game._meta.get_field("system").run_validators(system)
    except ValidationError:
        raise Refused("invalid", _("That is no system id.")) from None
    with transaction.atomic():
        row = Game.objects.select_for_update().get(pk=game.pk)
        old = row.system
        if old == system:
            return row
        if old:
            count = (
                Document.objects.filter(game=row, system=old)
                .exclude(type=schemas.PLUGIN_STATE)
                .count()
            )
            if count:
                raise Refused(
                    "documents",
                    ngettext(
                        "The game has %(count)s document of %(system)s. A game changes "
                        "its system only while it has none.",
                        "The game has %(count)s documents of %(system)s. A game changes "
                        "its system only while it has none.",
                        count,
                    )
                    % {"count": count, "system": old},
                )
        row.system = system
        row.save(update_fields=["system", "modified_at"])
        switch_on_system(row)
        audit.record(
            GAME_SYSTEM,
            actor=actor,
            target=system or "-",
            game=row,
            detail={"from": old, "to": system},
        )
    game.system = row.system
    game.settings = Game.objects.get(pk=row.pk).settings
    return row


def switch_on_system(game):
    """Switch the game's system plugin on when it is installed (or bundled) for the game but
    off. Nothing for a host system. ``Refused`` when its lock refuses."""
    from taflor_server import locks
    from taflor_server.documents import migrations

    if not game.system or not _installed_system(game, game.system):
        return
    if migrations.system_plugin(locks.resolve(game), game.system) is None:
        _lock(locks.enable, game, game.system)


def _installed_system(game, system):
    """Whether ``system`` is a system plugin the game can switch on: bundled, or installed
    for the instance or the game."""
    if any(p.id == system and p.kind == "system" for p in bundled.plugins()):
        return True
    return (
        PluginRecord.objects.filter(plugin_id=system, kind="system", bundled=False)
        .filter(Q(game=None) | Q(game=game))
        .exists()
    )


def enable(game, plugin_id, *, actor, version=None):
    """Enable ``plugin_id`` in ``game``, from the installed and allowed set, at ``version`` or
    the newest installed one. Refused when the lock doesn't resolve (``requires``,
    ``conflicts``, ranges). Returns the game's new lock."""
    from taflor_server import locks

    _may_manage(game, actor)
    _refuse_locked(plugin_id)
    if plugin_id not in bundled.plugin_ids():
        # A game's own install before the instance's, and one namespace at a time (§10.5).
        version = version or game_scope.default_version(game, plugin_id)
        if version is not None and _pinned(game, plugin_id) != version:
            # A blocked version stays where it is on, and goes into no other game (§10.12).
            try:
                record = _visible_record(game, plugin_id, version)
            except Refused:
                record = None
            if record is not None:
                _refuse_blocked_record(record)
        game_scope.check_pin(game, plugin_id, version)
    with transaction.atomic():
        lock = _lock(locks.enable, game, plugin_id, version)
        audit.record(
            audit.PLUGIN_ENABLE,
            actor=actor,
            target=_label(plugin_id, version) if version else plugin_id,
            game=game,
            detail={"version": version},
        )
    return lock


def disable(game, plugin_id, *, actor):
    """Disable ``plugin_id`` in ``game``. Refused for a ``required`` plugin and while an enabled
    plugin requires it. Returns the game's new lock."""
    from taflor_server import locks

    _may_manage(game, actor)
    _refuse_locked(plugin_id)
    with transaction.atomic():
        lock = _lock(locks.disable, game, plugin_id)
        audit.record(audit.PLUGIN_DISABLE, actor=actor, target=plugin_id, game=game)
    return lock


def disable_everywhere(plugin_id, *, actor):
    """Disable ``plugin_id`` in every game that enables it, the step before an uninstall
    (§10.7). A game where another enabled plugin needs it stays as it is. Returns ``(changed
    games, [(game, locks.LockRefused) left])``."""
    from taflor_server import locks

    if not is_admin(actor):
        raise Refused(
            "permission", _("Only the instance admin disables a plugin everywhere.")
        )
    _refuse_locked(plugin_id)
    with transaction.atomic():
        if plugin_id in bundled.plugin_ids():
            games, left = _lock(locks.disable_everywhere, plugin_id)
        else:
            # A game that pins its own install of the id keeps it (§10.5).
            own = game_scope.own_pin_game_ids(plugin_id)
            games, left = [], []
            for game in locks.enabling_games(plugin_id).order_by("pk"):
                if game.pk in own:
                    continue
                try:
                    locks.disable(game, plugin_id)
                except locks.LockRefused as error:
                    left.append((game, error))
                else:
                    games.append(game)
        for game in games:
            audit.record(
                audit.PLUGIN_DISABLE,
                actor=actor,
                target=plugin_id,
                game=game,
                detail={"note": "everywhere"},
            )
    return games, left


def undo_switch_off(plugin_id, version, *, actor, game=None):
    """The admin's undo of a malware switch-off (§10.12) of ``plugin_id@version`` in the
    instance's namespace, or ``game``'s own: the games that pin it get it back. Refused
    (``blocked``) while the official index still blocks it as malware."""
    if not is_admin(actor):
        raise Refused(
            "permission",
            _("Only the instance admin switches a blocked plugin back on."),
        )
    record = _records(plugin_id, game=game).filter(version=version).first()
    if record is None or not record.switched_off:
        raise Refused(
            "missing",
            _("%(plugin)s isn't switched off.")
            % {"plugin": _label(plugin_id, version)},
        )
    try:
        return catalogues.undo_switch_off(record, actor=actor)
    except ValueError as error:
        raise Refused("blocked", str(error)) from None


# -- what the management screens read (§11.1) -------------------------------------------------


def install_options(actor, *, game=None):
    """What ``actor`` may install, for the screens to offer no more: ``{"sources": [...],
    "tiers": [...], "max_archive_mb": n, "catalogs": [...]}``. Instance-wide (no ``game``)
    only the instance admin may install. Into a game, a GM may install the tiers of
    ``gm_may_install``, never from a folder on the server. ``catalog`` counts only with a
    catalogue in ``catalogs``. Empty lists mean nothing."""
    pol = policy()
    admin = is_admin(actor)
    # Without a catalogue, the catalogue source has nothing to offer.
    sources_ = [
        source
        for source in pol.sources
        if source != "bundled" and (source != "catalog" or pol.catalogs)
    ]
    tiers = list(pol.allow_tiers)
    if game is None:
        if not admin:
            sources_, tiers = [], []
    else:
        tiers = [tier for tier in tiers if tier in GM_TIERS]
        if not admin:
            if not _is_game_gm(game, actor):
                sources_, tiers = [], []
            else:
                sources_ = [source for source in sources_ if source != "folder"]
                tiers = [tier for tier in tiers if tier in pol.gm_may_install]
    if not tiers:
        sources_ = []
    return {
        "sources": sources_,
        "tiers": tiers,
        "max_archive_mb": pol.max_archive_mb,
        "catalogs": list(pol.catalogs) if "catalog" in sources_ else [],
    }


def installed(*, game=None, game_ids=None):
    """The installed plugins of one namespace for the screens: the instance's, or ``game``'s
    own. One dict per plugin id, by id: ``id``, ``title``, ``kind`` and ``versions``, the newest
    first, each with ``version``, ``tier``, ``source`` (the stored dict), ``verified``,
    ``sha256``, ``installed_at``, ``installed_by`` (a name), ``dev``, ``games``, the games
    whose lock pins it, ``status`` (``catalogues.Status``: yanked or blocked, or None) and
    ``switched_off`` (the malware switch-off, §10.12, or an empty dict). ``game_ids`` limits
    ``games`` to those a GM may see."""
    from taflor_server import locks

    records = list(_records(game=game).select_related("installed_by"))
    marked = catalogues.installed_statuses(records)
    by_id = {}
    for record in records:
        by_id.setdefault(record.plugin_id, []).append(record)
    plugins = []
    for plugin_id in sorted(by_id):
        ordered = list(reversed(_by_version(by_id[plugin_id])))
        games_by_version = {}
        using = locks.enabling_games(plugin_id, game=game).order_by("name", "pk")
        if game_ids is not None:
            using = using.filter(pk__in=game_ids)
        # A game's pin is in one namespace only (§10.5): the instance's list leaves out the
        # games that pin their own install, and a game's own list a pin of the instance's.
        own = game_scope.own_pin_game_ids(plugin_id)
        using = [g for g in using if (g.pk in own) == (game is not None)]
        for using_game in using:
            pinned = (locks.stored(using_game).get("pins") or {}).get(plugin_id)
            games_by_version.setdefault(pinned, []).append(using_game)
        newest = ordered[0]
        plugins.append(
            {
                "id": plugin_id,
                "title": localized(newest.manifest.get("title"), plugin_id),
                "kind": newest.kind,
                "versions": [
                    {
                        "version": record.version,
                        "tier": record.tier,
                        "source": dict(record.source),
                        "verified": record.verified,
                        "sha256": record.sha256,
                        "installed_at": record.installed_at,
                        "installed_by": (
                            record.installed_by.get_username()
                            if record.installed_by
                            else ""
                        ),
                        "dev": _is_dev(record.source),
                        "games": games_by_version.get(record.version, []),
                        "status": marked.get(record.pk),
                        "switched_off": record.switched_off or {},
                    }
                    for record in ordered
                ],
            }
        )
    return plugins


def available_versions(game=None):
    """What a game can resolve a plugin's ``requires`` and ``conflicts`` against:
    ``{plugin id: [versions]}`` of the instance's installs and, with ``game``, the game's own,
    and the bundled plugins with None for their version (they ship with Taflor and their
    versions are not compared)."""
    found = {}
    records = _records(game=None)
    if game is not None:
        records = records | _records(game=game)
    for plugin_id, version in records.values_list("plugin_id", "version"):
        found.setdefault(plugin_id, []).append(version)
    for plugin_id in bundled.plugin_ids():
        found[plugin_id] = None
    return found


def bundled_ids():
    """The ids of the plugins that come with Taflor: they can only be switched off per game."""
    return sorted(bundled.plugin_ids())


def catalogue(*, query="", kind="", tier="", actor, game=None):
    """The catalogue browser (§11.1): the newest stable version of every plugin in the
    instance's catalogues, filtered by ``query`` (id or title), ``kind`` and ``tier``. Each a
    dict with ``catalog``, ``official`` (the signed registry), ``id``, ``title``,
    ``description``, ``kind``, ``version``, ``tier``, ``api``, ``compatible`` (no ``api``
    range, or one that holds this Taflor's API), ``verified_with`` (advisory), ``installed``
    (this version is), ``installed_version`` (the newest installed one in the namespace, or
    ""), ``update`` (this version is newer than that), ``refused`` (why the policy or the
    actor's role rules the tier out, ``install_options``, or ""), ``category``, ``systems``,
    ``license``, ``icon`` and ``screenshots`` (the registry's mirror only, see ``_mirrored``),
    ``videos`` (links), ``needs_new`` (no manifest for Taflor 1.1, §10.12) and ``deprecated``
    (the listing's reason, or None). A version that a catalogue in use yanks or blocks is left
    out (§10.12). ``problems`` lists the catalogues that failed, each a dict with ``catalog``,
    ``message`` and ``refused`` (the index came but wasn't accepted: signature, expiry). Indexes
    are cached for ``catalogues.CACHE_SECONDS``."""
    options = install_options(actor, game=game)
    entries, failed = [], []
    query = query.strip().lower()
    have = set(_records(game=game).values_list("plugin_id", "version"))
    newest_installed = {}
    for record in _by_version(_records(game=game)):
        newest_installed[record.plugin_id] = record.version
    indexes = []
    for url in options["catalogs"]:
        try:
            indexes.append((url, _catalogue_index(url)))
        except Refused as error:
            failed.append(
                {
                    "catalog": url,
                    "message": error.message,
                    "refused": bool((error.detail or {}).get("refused")),
                }
            )
    # After the loads: they store what each index marks.
    in_use = catalogues.statuses() if indexes else []
    refusals = {}
    for url, index in indexes:
        official = catalogues.is_official(url)
        for plugin in index:
            entry = plugin["entry"]
            listing = plugin["listing"]
            entry_tier = entry.get("tier") or plugin.get("tier") or ""
            entry_kind = entry.get("kind") or plugin.get("kind") or ""
            if (tier and entry_tier != tier) or (kind and entry_kind != kind):
                continue
            title = localized(plugin.get("title"), plugin["id"])
            if query and query not in plugin["id"] and query not in title.lower():
                continue
            if catalogues.status_of(
                plugin["id"], entry["version"], entry.get("sha256", ""), found=in_use
            ):
                continue
            if entry_tier not in refusals:
                refusals[entry_tier] = _tier_refusal(
                    entry_tier, options, actor=actor, game=game
                )
            api = entry.get("api") if isinstance(entry.get("api"), str) else ""
            compatible = _compatible(api)
            verified_with = entry.get("verifiedWith")
            media = (
                listing.get("media") if isinstance(listing.get("media"), list) else []
            )
            media = [item for item in media if isinstance(item, dict)]
            entries.append(
                {
                    "catalog": url,
                    "official": official,
                    "id": plugin["id"],
                    "title": title,
                    "description": localized(plugin.get("description")),
                    "kind": entry_kind,
                    "version": entry["version"],
                    "tier": entry_tier,
                    "api": api,
                    "compatible": compatible,
                    "verified_with": verified_with
                    if isinstance(verified_with, str)
                    else "",
                    "installed": (plugin["id"], entry["version"]) in have,
                    "installed_version": newest_installed.get(plugin["id"], ""),
                    "update": _newer(
                        entry["version"], newest_installed.get(plugin["id"])
                    ),
                    "refused": refusals[entry_tier],
                    "category": _text_of(listing.get("category")),
                    "systems": _systems_of(listing.get("systems")),
                    "license": _text_of(listing.get("license")),
                    "icon": _mirrored(listing.get("icon"), official),
                    "screenshots": [
                        {
                            "url": _mirrored(item.get("url"), official),
                            "caption": localized(item.get("caption")),
                        }
                        for item in media
                        if item.get("type") in ("screenshot", "cover")
                        and _mirrored(item.get("url"), official)
                    ][:4],
                    "videos": [
                        item["url"]
                        for item in media
                        if item.get("type") == "video"
                        and isinstance(item.get("url"), str)
                        and item["url"].startswith("https://")
                    ],
                    "needs_new": not (
                        isinstance(entry.get("manifest"), str)
                        and entry["manifest"].startswith("https://")
                    ),
                    "deprecated": _text_of(listing.get("reason"))
                    if listing.get("status") == "deprecated"
                    else None,
                }
            )
    entries.sort(key=lambda item: (item["title"].lower(), item["id"], item["catalog"]))
    return {"entries": entries, "problems": failed}


def listed_updates(plugins, *, actor, game=None):
    """For the plugin list: ``{id: {"version", "catalog"}}`` of the plugins of ``plugins``
    (``installed`` of the namespace of ``game``) that a catalogue lists a newer version of, which
    ``actor`` may install there. The version is the one the catalogue browser offers as "Update
    to": the newest stable one, compatible, of a tier ``install_options`` has, neither yanked
    nor blocked by a catalogue in use (§10.12), and newer than the newest installed one. Where
    two catalogues list one, the newer wins. Read from what each catalogue's last accepted
    index left (``catalogues.newest_listed``), never fetched: nothing from a catalogue that
    can't be read."""
    options = install_options(actor, game=game)
    if "catalog" not in options["sources"]:
        return {}
    listed = catalogues.newest_listed()
    if not listed:
        return {}
    in_use = catalogues.statuses()
    updates = {}
    for plugin in plugins:
        have = plugin["versions"][0]["version"] if plugin["versions"] else ""
        for url, newest in listed:
            entry = newest.get(plugin["id"])
            if (
                entry is None
                or not _newer(entry["version"], have)
                or entry["tier"] not in options["tiers"]
                or not _compatible(entry["api"])
                or catalogues.status_of(
                    plugin["id"], entry["version"], entry["sha256"], found=in_use
                )
            ):
                continue
            best = updates.get(plugin["id"])
            if best is None or _newer(entry["version"], best["version"]):
                updates[plugin["id"]] = {"version": entry["version"], "catalog": url}
    return updates


def _compatible(api):
    """Whether a catalogue entry's ``api`` range holds this Taflor's plugin API. No range
    means any plugin API, as the install validator reads a manifest without one (content
    plugins have none)."""
    import taflor_protocol

    try:
        return not api or semver.satisfies(taflor_protocol.API_VERSION, api)
    except ValueError:
        return False


def _tier_names():
    return {
        TIER_CONTENT: _("T0 content"),
        TIER_SKIN: _("T1 skin"),
        TIER_IFRAME: _("T2 frame"),
        TIER_MODULE: _("T3 code"),
    }


def _tier_refusal(tier, options, *, actor, game=None):
    """Why ``actor`` may not install a plugin of ``tier`` (into ``game``), for the catalogue
    browser's card, or "" when ``install_options`` has the tier."""
    if tier in options["tiers"]:
        return ""
    pol = policy()
    if not pol.allows_tier(tier):
        names = _tier_names()
        allowed = [names[name] for name in TIERS if pol.allows_tier(name)]
        return _("The operator allows plugins of these tiers only: %(tiers)s.") % {
            "tiers": ", ".join(allowed)
        }
    if game is not None and tier not in GM_TIERS:
        return _("A game takes content and skins only. Ask the instance admin.")
    if game is None and not is_admin(actor):
        return _("Only the instance admin installs plugins for everyone.")
    return _("You may not install plugins of this tier into this game.")


def _newer(version, than):
    """Whether ``version`` is newer than ``than`` by semver; False when either isn't one."""
    key, other = sources.version_key(version), sources.version_key(than or "")
    return key is not None and other is not None and key > other


def _text_of(value):
    return value if isinstance(value, str) else ""


def _systems_of(value):
    """The listing's ``systems`` (``[{"id", "version"?}]``, manifest/v2) as texts: the id, and
    the version range where it has one."""
    if not isinstance(value, list):
        return []
    found = []
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        version = item.get("version")
        found.append(
            f"{item['id']} {version}"
            if isinstance(version, str) and version
            else item["id"]
        )
    return found


def _mirrored(url, official):
    """``url`` when the official index names it on the registry's mirror, else "": the
    management interface loads no picture from anywhere else (§10.12)."""
    if official and isinstance(url, str) and url.startswith(catalogues.MIRROR):
        return url
    return ""


def _catalogue_index(url):
    """The plugins of the catalogue at ``url``, each ``{"id", "title", "description",
    "kind", "tier", "listing", "entry"}`` with its newest stable version as ``entry`` and the
    listing's own fields as ``listing``. A plugin without a stable version is left out.
    ``Refused("fetch")`` when the catalogue fails or is refused, the latter with
    ``detail={"refused": True}``."""
    try:
        found = sources.newest_offered(catalogues.load(url))
    except FetchError as error:
        raise Refused(
            "fetch",
            str(error),
            detail={"refused": isinstance(error, signing.IndexRefused)},
        ) from None
    plugins = []
    for plugin_id, (info, entry) in found.items():
        plugins.append(
            {
                "id": plugin_id,
                "title": info.get("title")
                if isinstance(info.get("title"), dict)
                else {},
                "description": info.get("description")
                if isinstance(info.get("description"), dict)
                else {},
                "kind": info.get("kind") if isinstance(info.get("kind"), str) else "",
                "tier": info.get("tier") if isinstance(info.get("tier"), str) else "",
                "listing": info,
                "entry": entry,
            }
        )
    return plugins


# -- the pipeline steps ------------------------------------------------------------------------


def _fetch(source, pol):
    """The plugin from ``source`` (``installs.sources``), a ``sources.Fetched``. ``Refused``
    with the code ``fetch`` when the source fails, ``source`` when it misses a field."""
    max_bytes = pol.max_archive_mb * MB
    kind = source["type"]
    try:
        if kind == "folder":
            if source.get("dev"):
                return sources.from_dev_link(source["path"])
            return sources.from_folder(source["path"])
        if kind == "zip":
            return sources.from_zip_upload(
                source["upload"],
                max_bytes=max_bytes,
                filename=source.get("filename", ""),
            )
        if kind == "github":
            spec = source["repo"]
            ref = source.get("tag") or source.get("branch")
            if ref:
                spec = f"{spec}@{ref}"
            return sources.from_github(
                spec,
                token=pol.github_token or None,
                max_bytes=max_bytes,
                track_branch=bool(source.get("track_branch")),
            )
        if kind == "manifest_url":
            return sources.from_manifest_url(source["manifest"], max_bytes=max_bytes)
        if kind == "catalog":
            return _from_catalogues(source, pol, max_bytes)
    except KeyError as error:
        raise Refused(
            "source",
            _("The %(source)s source needs %(field)s.")
            % {"source": kind, "field": error.args[0]},
        ) from None
    except FetchError as error:
        raise Refused("fetch", str(error)) from None
    _refuse_source(kind)


def _from_catalogues(source, pol, max_bytes):
    """``source["id"]`` from its catalogue, which must be one of ``catalogs``, or from the
    first of them that has it."""
    catalog = source.get("catalog")
    if catalog and catalog not in pol.catalogs:
        raise Refused(
            "source",
            _("%(catalog)s is not one of this instance's catalogues.")
            % {"catalog": catalog},
        )
    catalogs = [catalog] if catalog else list(pol.catalogs)
    if not catalogs:
        raise Refused("source", _("This instance has no catalogue (plugins.catalogs)."))
    error = None
    for url in catalogs:
        try:
            return sources.from_catalogue(
                url,
                source["id"],
                source.get("version"),
                index=catalogues.load(url, fresh=True),
                max_bytes=max_bytes,
            )
        except sources.BlockedVersion as blocked:
            raise Refused("blocked", str(blocked)) from None
        except FetchError as failed:
            error = failed
    raise error


def _validate_and_stage(fetched, pol, *, game=None, actor=None):
    """Validate what ``_fetch`` returned (``installs.validate``), compute its tier, stage it
    (``installs.staging``, a dev link stays where it is) and return it ``Staged``."""
    dev = _is_dev(fetched.source)
    limits = validate.Limits.of(pol.max_archive_mb)

    def installed_sha256(plugin_id, version):
        return (
            _records(plugin_id, game=game)
            .filter(version=version)
            .values_list("sha256", flat=True)
            .first()
        )

    try:
        if fetched.folder is not None:
            files = validate.read_folder(fetched.folder, limits)
            folder_name, archive_sha256 = Path(fetched.folder).name, None
        else:
            files = validate.read_zip(fetched.data, limits)
            folder_name, archive_sha256 = None, fetched.sha256
        checked = validate.check(
            files,
            folder_name=folder_name,
            archive_sha256=archive_sha256,
            expected_sha256=fetched.expected_sha256,
            installed_sha256=None if dev else installed_sha256,
        )
    except validate.InvalidPlugin as error:
        raise Refused(
            "invalid", _("The plugin can't be installed."), errors=error.errors
        ) from None
    if dev:
        version = fetched.version
    else:
        version = checked.version
        named = fetched.version
        if named and semver.is_version(named) and named != version:
            raise Refused(
                "invalid",
                _(
                    "The source names version %(named)s, but the plugin says %(version)s."
                )
                % {"named": named, "version": version},
            )
    if not dev:
        removed = (
            RemovedPluginVersion.objects.filter(
                plugin_id=checked.id, version=version, game=game
            )
            .values_list("sha256", flat=True)
            .first()
        )
        if removed is not None and removed != checked.sha256:
            raise Refused(
                "invalid",
                _(
                    "%(plugin)s was installed before with other bytes. Browsers and the "
                    "server keep a version's files, so a new build needs a new version."
                )
                % {"plugin": _label(checked.id, version)},
            )
    if _records(checked.id, game=game).filter(version=version).exists():
        raise Refused(
            "installed",
            _("%(plugin)s is installed already.")
            % {"plugin": _label(checked.id, version)},
        )
    if dev:
        path = Path(fetched.folder)
    else:
        user = _user(actor)
        path = staging.stage(
            plugins_root(),
            checked,
            source=fetched.source,
            installed_by=user.get_username() if user else None,
        ).path
    return Staged(
        plugin_id=checked.id,
        version=version,
        kind=checked.kind,
        tier=checked.tier,
        source=fetched.source,
        sha256=checked.sha256,
        verified=checked.verified,
        manifest=checked.manifest,
        path=Path(path),
        game=game,
        checked=checked,
    )


def _discard(staged):
    """Remove a staged plugin that won't be committed. A dev link has nothing staged."""
    if _is_dev(staged.source):
        return
    staging.discard(staged)


def _is_game_gm(game, user):
    """Whether ``user`` is a GM of ``game``, as the host says (``led_game_ids``)."""
    if user is None or user is OPERATOR or not getattr(user, "is_authenticated", False):
        return False
    return game.pk in set(get_host().led_game_ids(user))
