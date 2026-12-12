"""The catalogues an instance reads, and what their statuses do (SPEC §10.12).

``load(url)`` fetches a catalogue's index, or takes it from the cache for ``CACHE_SECONDS``.
It also keeps the newest version of each plugin for ``NEWEST_SECONDS``, for the update hint of
the plugin list (``newest_listed``), which never fetches.
The official index (``OFFICIAL_INDEX``) must pass ``installs.signing.check``. Every index the
instance accepts leaves its row in ``CatalogueState``: the versions it marks as yanked or
blocked, and for the official index the newest ``generated`` (no rollback) and ``expires``. A
fetch that fails or is refused keeps the row's statuses and notes the ``problem``, so the
install dialog can say why, and changes nothing installed.

``statuses()`` are the statuses in use: those of the catalogues in ``plugins.catalogs``, the
official index's only until its ``expires``. They match an installed version by id, version
and sha256 (``status_of``). What they do:

- ``yanked``: never offered as the newest version or an update (``sources.offered``). An exact
  version still installs, and the review and the plugin's page say why it was yanked.
- ``blocked``: refused from every source (``refusal``), and refused as a new pin in a game.
  Installed copies keep running with a warning, the banner of ``banner``.
- ``blocked`` as ``malware`` by the signed official index: ``apply`` switches the version off
  at once, ``PluginRecord.switched_off``. Every lock drops it (``locks``), with its data kept,
  and nothing switches it on again. The audit log gets a ``plugin.switch_off`` row for the
  instance and one for each game that used it. ``undo_switch_off`` is the admin's way back
  after a false positive, once no accepted index blocks it as malware any more.

The statuses carry a ``kind`` (``plugin`` or ``extension``), so the server extensions of RG-2
use the same rows and checks.
"""

import hashlib
import logging
import threading
from dataclasses import asdict, dataclass
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import close_old_connections, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from taflor_server.installs import audit, signals, signing, sources
from taflor_server.installs import fetch as net
from taflor_server.installs.fetch import FetchError
from taflor_server.installs.policy import OFFICIAL_CATALOG, policy
from taflor_server.models import CatalogueState, PluginRecord

logger = logging.getLogger(__name__)

#: The registry's signed index, listed in ``plugins.catalogs`` by default (§10.10).
OFFICIAL_INDEX = OFFICIAL_CATALOG
#: Where the registry mirrors files: icons and media from here are the only ones the install
#: dialog shows.
MIRROR = "https://taflor.org/registry/files/"
MIRROR_ORIGIN = "https://taflor.org"
#: How long a fetched index is used before it is fetched again.
CACHE_SECONDS = 300
#: The largest index the instance reads.
MAX_INDEX_BYTES = 16 * 1024 * 1024
#: How often the dashboard reads the catalogues again (``refresh_if_due``).
REFRESH_AFTER = timedelta(days=1)
#: How long the newest versions of an accepted index stay known (``newest_listed``): past the
#: daily check, so the plugin list's update hint outlives the index's own cache.
NEWEST_SECONDS = int(2 * REFRESH_AFTER.total_seconds())
_REFRESHING_KEY = "taflor:catalogues:refreshing"

PLUGIN = "plugin"
EXTENSION = "extension"
KINDS = {PLUGIN: "plugins", EXTENSION: "extensions"}

SWITCH_OFF = "plugin.switch_off"
SWITCH_OFF_UNDO = "plugin.switch_off_undo"


@dataclass(frozen=True)
class Status:
    """A catalogue's status of one version: ``status`` is ``yanked`` or ``blocked``,
    ``reason_type`` one of ``sources.REASON_TYPES`` for a block. ``signed``: it comes from
    the signed official index."""

    kind: str
    id: str
    version: str
    sha256: str
    status: str
    reason: str = ""
    reason_type: str = ""
    catalog: str = ""
    signed: bool = False

    @property
    def blocked(self):
        return self.status == sources.BLOCKED

    @property
    def malware(self):
        """A block that switches the version off: malware, from the signed index."""
        return self.blocked and self.reason_type == "malware" and self.signed

    def as_dict(self):
        return asdict(self)


def is_official(url):
    return url == OFFICIAL_INDEX


def _cache_key(url):
    return "taflor:catalogue:" + hashlib.sha256(url.encode()).hexdigest()


def _newest_key(url):
    return _cache_key(url) + ":newest"


def _newest_of(index):
    """What ``newest_listed`` keeps of an accepted index: ``{id: {"version", "sha256", "api",
    "tier"}}``, the newest offered version of each plugin (``sources.newest_offered``)."""
    try:
        found = sources.newest_offered(index)
    except FetchError:
        return {}
    kept = {}
    for plugin_id, (listing, entry) in found.items():
        api = entry.get("api")
        tier = entry.get("tier") or listing.get("tier")
        kept[plugin_id] = {
            "version": entry["version"],
            "sha256": entry["sha256"],
            "api": api if isinstance(api, str) else "",
            "tier": tier if isinstance(tier, str) else "",
        }
    return kept


def statuses_of_index(index, *, catalog, signed):
    """The yanked and blocked versions of a parsed index, ``Status``es of every kind."""
    found = []
    for kind, key in KINDS.items():
        try:
            versions = sources.catalogue_versions(index, key)
        except FetchError:
            continue
        for item_id, entries in versions.items():
            for entry in entries:
                if entry["status"] == sources.STABLE:
                    continue
                found.append(
                    Status(
                        kind=kind,
                        id=item_id,
                        version=entry["version"],
                        sha256=entry["sha256"],
                        status=entry["status"],
                        reason=entry["reason"],
                        reason_type=entry["reasonType"],
                        catalog=catalog,
                        signed=signed,
                    )
                )
    return found


def _fetch(url):
    """The accepted index at ``url`` and, for the official one, its ``signing.Accepted``."""
    if not is_official(url):
        index = net.fetch_json(url, max_bytes=MAX_INDEX_BYTES)
        return index, None
    # Without a key there is nothing to check, so nothing is fetched.
    keys = signing.usable_keys()
    state = CatalogueState.objects.filter(url=url).first()
    accepted = signing.check(
        net.fetch(url, max_bytes=MAX_INDEX_BYTES),
        newest=state.generated if state is not None else None,
        keys=keys,
    )
    return accepted.index, accepted


def _store(url, statuses, accepted):
    """Keep what an accepted index says, under a lock on its row. ``False`` when another
    request stored a newer official index meanwhile: the older one changes nothing, so the
    rollback floor only rises."""
    now = timezone.now()
    with transaction.atomic():
        state, _created = CatalogueState.objects.select_for_update().get_or_create(
            url=url
        )
        if (
            accepted is not None
            and state.generated is not None
            and accepted.generated < state.generated
        ):
            return False
        state.statuses = [status.as_dict() for status in statuses]
        state.accepted_at = now
        state.problem = ""
        state.problem_at = None
        if accepted is not None:
            state.generated = accepted.generated
            state.expires = accepted.expires
        state.save()
    return True


def _note_problem(url, problem):
    CatalogueState.objects.update_or_create(
        url=url, defaults={"problem": str(problem)[:2000], "problem_at": timezone.now()}
    )


def load(url, *, fresh=False):
    """The index of the catalogue at ``url``: from the cache, or fetched, accepted, its
    statuses stored and applied. ``fresh`` fetches it in any case. ``FetchError`` (with
    ``signing.IndexRefused`` among them) when it fails, with the reason noted."""
    key = _cache_key(url)
    failed_key = key + ":failed"
    if not fresh:
        index = cache.get(key)
        if index is not None:
            return index
        # A failure is kept as long as an index: no fetch, log line and write per page.
        failure = cache.get(failed_key)
        if failure is not None:
            refused, message = failure
            raise (signing.IndexRefused if refused else FetchError)(message)
    try:
        index, accepted = _fetch(url)
        statuses = statuses_of_index(index, catalog=url, signed=accepted is not None)
    except FetchError as error:
        if isinstance(error, signing.NoTrustedKeys):
            logger.info("The catalogue %s isn't read: %s", url, error)
        else:
            logger.warning("The catalogue %s failed: %s", url, error)
        _note_problem(url, error)
        cache.set(
            failed_key,
            (isinstance(error, signing.IndexRefused), str(error)),
            CACHE_SECONDS,
        )
        cache.delete(_newest_key(url))
        raise
    cache.delete(failed_key)
    if not _store(url, statuses, accepted):
        return index
    apply(statuses)
    cache.set(key, index, CACHE_SECONDS)
    cache.set(_newest_key(url), _newest_of(index), NEWEST_SECONDS)
    if accepted is not None:
        for receiver, result in signals.official_index_accepted.send_robust(
            sender=None, index=index, statuses=statuses
        ):
            if isinstance(result, Exception):
                logger.error(
                    "%r failed on the official index", receiver, exc_info=result
                )
    return index


def official_index(*, fresh=False):
    """The signed official index as accepted, parsed, or None: when the policy leaves the
    catalogue source or the official index out, or when it can't be fetched, is refused or
    expired (the reason is noted for the screens). ``fresh`` skips the cache."""
    pol = policy()
    if not pol.allows_source("catalog") or OFFICIAL_INDEX not in pol.catalogs:
        return None
    try:
        return load(OFFICIAL_INDEX, fresh=fresh)
    except FetchError:
        return None


def official_listings(kind=EXTENSION, *, fresh=False):
    """The listings of ``kind`` (``plugin`` or ``extension``) in the signed official index,
    verified, its statuses stored and applied: ``{id: {"listing": the listing's own fields,
    "versions": [entries]}}``. Each version entry has ``status`` (``stable``, ``yanked`` or
    ``blocked``), ``reason`` and ``reasonType`` filled in (``sources.catalogue_versions``), a
    listing's block included. An extension's entry keeps ``download``, ``sha256``, ``size``,
    ``api``, ``protocol`` and ``dependencies`` as the index gives them (a blocked one has no
    ``download``). ``FetchError`` (``signing.IndexRefused`` among them) when the index fails or
    is refused, with the reason noted for the screens. ``fresh`` skips the cache: use it to
    install, not to browse."""
    index = load(OFFICIAL_INDEX, fresh=fresh)
    key = KINDS[kind]
    versions = sources.catalogue_versions(index, key)
    return {
        listing["id"]: {
            "listing": {k: v for k, v in listing.items() if k != "versions"},
            "versions": versions.get(listing["id"], []),
        }
        for listing in sources.listings(index, key)
    }


def newest_listed():
    """``[(url, {id: {"version", "sha256", "api", "tier"}})]``: the newest version of each
    plugin the catalogues of ``plugins.catalogs`` list, as each one's last accepted index left
    it, for the plugin list's update hint. From the cache only, never fetched: a catalogue
    not read for ``NEWEST_SECONDS``, one whose last read failed and the official index past
    its ``expires`` give nothing."""
    pol = policy()
    if not pol.allows_source("catalog") or not pol.catalogs:
        return []
    found = []
    for url in pol.catalogs:
        newest = cache.get(_newest_key(url))
        if newest:
            found.append((url, newest))
    if any(is_official(url) for url, _newest in found):
        state = CatalogueState.objects.filter(url=OFFICIAL_INDEX).first()
        if state is None or state.expires is None or state.expires <= timezone.now():
            found = [(url, newest) for url, newest in found if not is_official(url)]
    return found


def refresh():
    """Fetch every catalogue of ``plugins.catalogs`` again, when the policy allows the
    catalogue source, and apply its statuses. ``[(url, problem or "")]``."""
    pol = policy()
    if not pol.allows_source("catalog"):
        return []
    results = []
    for url in pol.catalogs:
        try:
            load(url, fresh=True)
        except FetchError as error:
            results.append((url, str(error)))
        else:
            results.append((url, ""))
    return results


def refresh_if_due():
    """Start ``refresh`` in a background thread when a catalogue of ``plugins.catalogs``
    hasn't been read for ``REFRESH_AFTER``: the daily check, for the dashboard to call. One
    at a time per cache. ``TABLE_INSTALL_JOBS_INLINE`` runs it in the request (tests)."""
    pol = policy()
    if not pol.allows_source("catalog") or not pol.catalogs:
        return False
    since = timezone.now() - REFRESH_AFTER
    states = {
        state.url: state
        for state in CatalogueState.objects.filter(url__in=pol.catalogs)
    }
    due = any(
        url not in states
        or max(
            (
                moment
                for moment in (states[url].accepted_at, states[url].problem_at)
                if moment
            ),
            default=since - REFRESH_AFTER,
        )
        < since
        for url in pol.catalogs
    )
    if not due or not cache.add(_REFRESHING_KEY, True, 600):
        return False
    if getattr(settings, "TABLE_INSTALL_JOBS_INLINE", False):
        _refresh_and_release()
    else:
        transaction.on_commit(
            lambda: threading.Thread(
                target=_refresh_in_thread, name="taflor-catalogues", daemon=True
            ).start()
        )
    return True


def _refresh_and_release():
    try:
        refresh()
    finally:
        cache.delete(_REFRESHING_KEY)


def _refresh_in_thread():
    close_old_connections()
    try:
        _refresh_and_release()
    except Exception:  # noqa: BLE001 - a background check never stops the process
        logger.exception("The catalogue check failed")
    finally:
        close_old_connections()


def problems():
    """``{url: problem}`` of the catalogues in ``plugins.catalogs`` whose last fetch failed
    or was refused."""
    pol = policy()
    return dict(
        CatalogueState.objects.filter(url__in=pol.catalogs)
        .exclude(problem="")
        .values_list("url", "problem")
    )


def statuses(kind=PLUGIN):
    """The ``Status``es in use: those of the catalogues in ``plugins.catalogs``. Past its
    ``expires`` the official index's blocks stay in use until a newer accepted index replaces
    them, as a block only ever restricts, and only its yanks lapse (§10.12: an index out of
    reach changes nothing on the instance)."""
    pol = policy()
    if not pol.catalogs:
        return []
    now = timezone.now()
    found = []
    for state in CatalogueState.objects.filter(url__in=pol.catalogs):
        signed = is_official(state.url)
        expired = signed and (state.expires is None or state.expires <= now)
        for item in state.statuses or ():
            if not isinstance(item, dict) or item.get("kind") != kind:
                continue
            if expired and item.get("status") != sources.BLOCKED:
                continue
            try:
                found.append(Status(**{**item, "catalog": state.url, "signed": signed}))
            except TypeError:
                continue
    return found


def _severity(status):
    return (status.malware, status.blocked, status.signed)


def status_of(item_id, version, sha256, *, kind=PLUGIN, found=None):
    """The status in use of ``item_id@version`` with ``sha256``, the gravest when catalogues
    disagree, or None. ``found`` is ``statuses(kind)`` when the caller has it."""
    matching = [
        status
        for status in (statuses(kind) if found is None else found)
        if status.id == item_id
        and status.version == version
        and status.sha256 == sha256
    ]
    return max(matching, key=_severity) if matching else None


def refusal(item_id, version, sha256, *, kind=PLUGIN):
    """Why ``item_id@version`` (``sha256``) may not be installed or pinned: a text, or None.
    A block by any catalogue in use refuses it."""
    status = status_of(item_id, version, sha256, kind=kind)
    if status is None or not status.blocked:
        return None
    return _("%(catalog)s blocks %(id)s %(version)s: %(reason)s") % {
        "catalog": status.catalog,
        "id": item_id,
        "version": version,
        "reason": status.reason or status.reason_type,
    }


def _games_using(record):
    """The games whose lock pins ``record``: its own game, or for the instance's record the
    games that pin the id at its version from the instance (§10.5)."""
    from taflor_server import locks
    from taflor_server.installs import game_scope

    games = locks.enabling_games(record.plugin_id, version=record.version)
    if record.game_id is not None:
        return list(games.filter(pk=record.game_id))
    own = game_scope.own_pin_game_ids(record.plugin_id)
    return [game for game in games.order_by("name", "pk") if game.pk not in own]


#: The table message that tells the open tables of a game that one of its plugins was switched
#: off or on again (SPEC §6.6 ``plugins.changed``). They reload, as plugin code can't be unloaded.
PLUGINS_CHANGED = "plugins.changed"
SWITCHED_OFF = "switched_off"
SWITCHED_ON = "switched_on"


def tell_tables(games, plugin_id, change):
    """Send ``plugins.changed`` to the open tables of ``games`` (Game objects or pks) once the
    transaction commits, so a table that reloads finds the change saved."""
    pks = sorted({getattr(game, "pk", game) for game in games})
    if not pks:
        return

    def send():
        from taflor_server.models import Table
        from taflor_server.protocol import group_send

        message = {"type": PLUGINS_CHANGED, "plugin": plugin_id, "change": change}
        for table in Table.objects.filter(game_id__in=pks).only("pk"):
            for group in (table.gm_group, table.players_group):
                try:
                    group_send(group, message)
                except Exception:
                    logger.exception(
                        "The tables of game %s weren't told.", table.game_id
                    )
                    return

    transaction.on_commit(send)


def _label(record):
    return f"{record.plugin_id}@{record.version}"


def apply(found):
    """Switch off every installed plugin version that ``found`` blocks as malware from the
    signed index and that isn't switched off yet, with its audit rows. Returns the records
    it switched off."""
    malware = [status for status in found if status.kind == PLUGIN and status.malware]
    if not malware:
        return []
    switched = []
    for status in malware:
        with transaction.atomic():
            records = PluginRecord.objects.select_for_update().filter(
                plugin_id=status.id,
                version=status.version,
                sha256=status.sha256,
                bundled=False,
                switched_off={},
            )
            for record in records:
                games = _games_using(record)
                record.switched_off = {
                    "at": timezone.now().isoformat(),
                    "reason": status.reason,
                    "catalog": status.catalog,
                    "games": [game.pk for game in games],
                }
                record.save(update_fields=["switched_off"])
                tell_tables(games, record.plugin_id, SWITCHED_OFF)
                detail = {
                    "reason": status.reason,
                    "reasonType": status.reason_type,
                    "catalog": status.catalog,
                }
                audit.record(
                    SWITCH_OFF,
                    target=_label(record),
                    game=record.game,
                    detail={**detail, "games": len(games)},
                    sha256=record.sha256,
                )
                for game in games:
                    if game.pk != record.game_id:
                        audit.record(
                            SWITCH_OFF,
                            target=_label(record),
                            game=game,
                            detail=detail,
                            sha256=record.sha256,
                        )
                logger.warning(
                    "Switched off %s in %d games: the official index blocks it as "
                    "malware (%s).",
                    _label(record),
                    len(games),
                    status.reason,
                )
                switched.append(record)
    if switched:
        from taflor_server import locks

        locks.forget_installed_assets()
    return switched


def undo_switch_off(record, *, actor):
    """The admin's undo of a malware switch-off after a false positive: the games that pin
    ``record`` get it back. Refused (``ValueError`` with the reason) while an accepted index
    still blocks it as malware. Writes a ``plugin.switch_off_undo`` row for the instance and
    each game that pins it."""
    status = status_of(record.plugin_id, record.version, record.sha256)
    if status is not None and status.malware:
        raise ValueError(
            _(
                "The official index still blocks %(plugin)s as malware. It can be switched "
                "on again once the registry lifts the block."
            )
            % {"plugin": _label(record)}
        )
    with transaction.atomic():
        record = PluginRecord.objects.select_for_update().get(pk=record.pk)
        if not record.switched_off:
            return record
        before = record.switched_off
        record.switched_off = {}
        record.save(update_fields=["switched_off"])
        games = _games_using(record)
        tell_tables(games, record.plugin_id, SWITCHED_ON)
        detail = {
            "reason": before.get("reason", ""),
            "catalog": before.get("catalog", ""),
        }
        audit.record(
            SWITCH_OFF_UNDO,
            actor=actor,
            target=_label(record),
            game=record.game,
            detail={**detail, "games": len(games)},
            sha256=record.sha256,
        )
        for game in games:
            if game.pk != record.game_id:
                audit.record(
                    SWITCH_OFF_UNDO,
                    actor=actor,
                    target=_label(record),
                    game=game,
                    detail=detail,
                    sha256=record.sha256,
                )
    from taflor_server import locks

    locks.forget_installed_assets()
    return record


def installed_statuses(records):
    """``{record pk: Status}`` for the installed ``records`` a catalogue in use marks."""
    found = statuses(PLUGIN)
    if not found:
        return {}
    marked = {}
    for record in records:
        status = status_of(record.plugin_id, record.version, record.sha256, found=found)
        if status is not None:
            marked[record.pk] = status
    return marked


def blocked_installs(*, game_ids=None):
    """The installed plugin versions that are blocked or switched off, for the banner:
    ``[(record, Status or None)]``, by id and version. ``game_ids`` limits them to the
    records of those games and the instance's records those games pin."""
    found = [status for status in statuses(PLUGIN) if status.blocked]
    query = ~Q(switched_off={})
    if found:
        query |= Q(plugin_id__in={status.id for status in found})
    records = PluginRecord.objects.filter(query, bundled=False).order_by(
        "plugin_id", "version", "pk"
    )
    result = []
    for record in records:
        status = status_of(record.plugin_id, record.version, record.sha256, found=found)
        if status is None and not record.switched_off:
            continue
        if game_ids is not None and not _seen_by(record, game_ids):
            continue
        result.append((record, status))
    return result


def _seen_by(record, game_ids):
    if record.game_id is not None:
        return record.game_id in game_ids
    return any(game.pk in game_ids for game in _games_using(record))
