"""The catalogues an instance reads, and what their statuses do (SPEC §10.12).

``load(url)`` fetches a catalogue's index, or takes it from the cache for ``CACHE_SECONDS``.
It also keeps the newest version of each plugin for ``NEWEST_SECONDS``, for the update hint of
the plugin list (``newest_listed``), which never fetches.
The official index (``OFFICIAL_INDEX``) must pass ``installs.signing.check`` when this Taflor
trusts a registry key (``signing.trusted_keys``, the setting ``TABLE_REGISTRY_KEYS``). Without
one it is read unsigned over https, like any other catalogue. Every index the instance accepts
leaves its row in ``CatalogueState``: the plugin versions it marks as yanked or blocked, and for
a signed official index the newest ``generated`` (no rollback) and ``expires``. A fetch that
fails or is refused keeps the row's statuses and notes the ``problem``, so the install dialog
can say why, and changes nothing installed.

``statuses()`` are the statuses in use: those of the catalogues in ``plugins.catalogs``, a
signed index's yanks only until its ``expires``. They match an installed version by id, version
and sha256 (``status_of``). What they do:

- ``yanked``: never offered as the newest version or an update (``sources.offered``). An exact
  version still installs, and the review and the plugin's page say why it was yanked.
- ``blocked``: refused from every source (``refusal``), and refused as a new pin in a game.
  Installed copies keep running with a warning, the banner of ``manage.plugins.notices``, until
  the admin switches them off everywhere or uninstalls them. A block as ``malware`` does the
  same.
"""

import hashlib
import logging
import threading
from dataclasses import asdict, dataclass
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import close_old_connections, transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from taflor_server.installs import fetch as net
from taflor_server.installs import signing, sources
from taflor_server.installs.fetch import FetchError
from taflor_server.installs.policy import OFFICIAL_CATALOG, policy
from taflor_server.models import CatalogueState, PluginRecord

logger = logging.getLogger(__name__)

#: The registry's index, listed in ``plugins.catalogs`` by default (§10.10).
OFFICIAL_INDEX = OFFICIAL_CATALOG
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


@dataclass(frozen=True)
class Status:
    """A catalogue's status of one plugin version: ``status`` is ``yanked`` or ``blocked``,
    ``reason_type`` one of ``sources.REASON_TYPES`` for a block. ``signed``: it comes from
    the official index with a verified signature."""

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
    """The yanked and blocked plugin versions of a parsed index, as ``Status``es."""
    try:
        versions = sources.catalogue_versions(index, "plugins")
    except FetchError:
        return []
    return [
        Status(
            id=item_id,
            version=entry["version"],
            sha256=entry["sha256"],
            status=entry["status"],
            reason=entry["reason"],
            reason_type=entry["reasonType"],
            catalog=catalog,
            signed=signed,
        )
        for item_id, entries in versions.items()
        for entry in entries
        if entry["status"] != sources.STABLE
    ]


def _fetch(url):
    """The accepted index at ``url`` and, for the official one checked against the trusted
    keys, its ``signing.Accepted``. Without a trusted key the official index is read like any
    other catalogue, unsigned, and the second value is None."""
    keys = signing.trusted_keys() if is_official(url) else []
    if not keys:
        index = net.fetch_json(url, max_bytes=MAX_INDEX_BYTES)
        return index, None
    state = CatalogueState.objects.filter(url=url).first()
    accepted = signing.check(
        net.fetch(url, max_bytes=MAX_INDEX_BYTES),
        newest=state.generated if state is not None else None,
        keys=keys,
    )
    return accepted.index, accepted


def _store(url, statuses, accepted):
    """Keep what an accepted index says, under a lock on its row. ``False`` when another
    request stored a newer signed index meanwhile: the older one changes nothing, so the
    rollback floor only rises. ``expires`` is kept for a signed index only, so it marks the row
    as signed (``statuses``)."""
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
        else:
            state.expires = None
        state.save()
    return True


def _note_problem(url, problem):
    CatalogueState.objects.update_or_create(
        url=url, defaults={"problem": str(problem)[:2000], "problem_at": timezone.now()}
    )


def load(url, *, fresh=False):
    """The index of the catalogue at ``url``: from the cache, or fetched, accepted and its
    statuses stored. ``fresh`` fetches it in any case. ``FetchError`` (with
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
    if _store(url, statuses, accepted):
        cache.set(key, index, CACHE_SECONDS)
        cache.set(_newest_key(url), _newest_of(index), NEWEST_SECONDS)
    return index


def newest_listed():
    """``[(url, {id: {"version", "sha256", "api", "tier"}})]``: the newest version of each
    plugin the catalogues of ``plugins.catalogs`` list, as each one's last accepted index left
    it, for the plugin list's update hint. From the cache only, never fetched: a catalogue
    not read for ``NEWEST_SECONDS``, one whose last read failed and a signed official index
    past its ``expires`` give nothing."""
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
        if state is None or (
            state.expires is not None and state.expires <= timezone.now()
        ):
            found = [(url, newest) for url, newest in found if not is_official(url)]
    return found


def refresh():
    """Fetch every catalogue of ``plugins.catalogs`` again, when the policy allows the
    catalogue source, and store its statuses. ``[(url, problem or "")]``."""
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


def statuses():
    """The ``Status``es in use: those of the catalogues in ``plugins.catalogs``. A row with
    ``expires`` holds a signed index (``_store``): past its ``expires`` its blocks stay in use
    until a newer accepted index replaces them, as a block only ever restricts, and only its
    yanks lapse (§10.12: an index out of reach changes nothing on the instance). An unsigned
    index has no expiry, so its yanks stay too. A row stored before 1.2 dropped server
    extensions from the statuses may carry a ``kind``: its plugin statuses count, its
    extension statuses don't."""
    pol = policy()
    if not pol.catalogs:
        return []
    now = timezone.now()
    found = []
    for state in CatalogueState.objects.filter(url__in=pol.catalogs):
        signed = state.expires is not None
        expired = signed and state.expires <= now
        for item in state.statuses or ():
            if not isinstance(item, dict):
                continue
            item = dict(item)
            if item.pop("kind", "plugin") != "plugin":
                continue
            if expired and item.get("status") != sources.BLOCKED:
                continue
            try:
                found.append(Status(**{**item, "catalog": state.url, "signed": signed}))
            except TypeError:
                continue
    return found


def _severity(status):
    return (status.blocked, status.signed)


def status_of(item_id, version, sha256, *, found=None):
    """The status in use of ``item_id@version`` with ``sha256``, the gravest when catalogues
    disagree, or None. ``found`` is ``statuses()`` when the caller has it."""
    matching = [
        status
        for status in (statuses() if found is None else found)
        if status.id == item_id
        and status.version == version
        and status.sha256 == sha256
    ]
    return max(matching, key=_severity) if matching else None


def refusal(item_id, version, sha256):
    """Why ``item_id@version`` (``sha256``) may not be installed or pinned: a text, or None.
    A block by any catalogue in use refuses it."""
    status = status_of(item_id, version, sha256)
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


def installed_statuses(records):
    """``{record pk: Status}`` for the installed ``records`` a catalogue in use marks."""
    found = statuses()
    if not found:
        return {}
    marked = {}
    for record in records:
        status = status_of(record.plugin_id, record.version, record.sha256, found=found)
        if status is not None:
            marked[record.pk] = status
    return marked


def blocked_installs(*, game_ids=None):
    """The installed plugin versions that are blocked, for the banner: ``[(record, Status)]``,
    by id and version. ``game_ids`` limits them to the records of those games and the
    instance's records those games pin."""
    found = [status for status in statuses() if status.blocked]
    if not found:
        return []
    records = PluginRecord.objects.filter(
        plugin_id__in={status.id for status in found}, bundled=False
    ).order_by("plugin_id", "version", "pk")
    result = []
    for record in records:
        status = status_of(record.plugin_id, record.version, record.sha256, found=found)
        if status is None:
            continue
        if game_ids is not None and not _seen_by(record, game_ids):
            continue
        result.append((record, status))
    return result


def _seen_by(record, game_ids):
    if record.game_id is not None:
        return record.game_id in game_ids
    return any(game.pk in game_ids for game in _games_using(record))
