"""The public server API (SPEC §9.4): what hosts and server extensions call.

Only names exported here are public. Everything else in ``taflor_server``
is private. docs/extending/reference/server-api.md lists every name with its contract.
``API_VERSION`` is this module's version (semver, SPEC §9.4): a server extension names the
versions it works with as a PEP 440 range (§9.2).

- Operations: the game master's changes to a table, through the same
  validation as the protocol's messages (``create_table``,
  ``update_table``, ``get_object``, ``create_object``,
  ``create_file_object``, ``replace_file``, ``update_object``, ``change_die``,
  ``delete_object``, ``reset_fog``, ``remove_battlemap``,
  ``keep_from_table``). They act as the game master and check no role:
  check it first with ``require_gm``. Invalid input raises
  ``ProtocolError`` (its message is translated and meant for the user),
  an unusable file ``UploadError``. A library's ``keep_as`` refuses with
  ``KeepRefused``, and with ``AlreadyKept`` for an object it kept before.
- The combat tracker, as the game master changes it: ``add_combatant``,
  ``set_initiative`` and ``remove_combatant`` (since 0.7.0), and what it
  holds: ``initiative_of`` (since 0.7.1).
- Links to the host's records: the core's kinds (``KIND_*``), a game's
  tables (``tables``, ``create_game``), an object's source
  (``source_of``), the objects of a source (``objects_with_source``),
  tokens moved to another source (``repoint_sources``) and the signal
  ``objects_duplicated``, where a host copies its links to objects a
  client duplicated.
- Keeping tables in step with the host's records (``sync_source``,
  ``source_removed``, ``object_changed``, ``members_changed``),
  serialising with the core (``table_lock``), copying tables between games
  (``clone_table``) and showing a table without a socket (``snapshot``).
  Hosts also show rolls from outside (``broadcast_roll``, and
  ``roll_log_entry`` for the rolls they log themselves), keep a game's rolls
  in the core's log (``rolls.record_log()`` from ``roll_log``) and a showcase on
  every table of a game (``show``), ask who sits at which table
  (``people``, ``tables_with_people``, ``user_at_any_table``), find room
  for new objects (``place_free``) and store files with the core's
  rollback rules (``save_file`` inside ``remove_files_on_error``).
- Documents: tables and their objects as Markdown for a host's MCP
  (``docs``, with its own registries and ``DocHost``). The document store
  of systems (SPEC §5.5) is ``documents``, a layer of its own. An upload view sizes
  its form with ``max_upload_bytes``, ``MAX_IMAGE_SIDE`` and ``DEFAULT_SIZES``.
- Pages without a socket: ``offline_config`` for a sandbox and
  ``preview_config`` for a preview, and ``note_html`` for the ``html`` of
  the notes and GM info a host puts in an offline config (since API 1.3.0).
- Dice: ``SpecSystem`` rolls by a system plugin's declarative dice spec, and
  ``SpecPlan`` is its parsed roll. A host subclasses it to add rules of its
  own to a spec (since 1.1.0).
- Server extensions register their object kinds, shapes, data-key policies,
  capabilities and document kinds in ``registry`` (SPEC §9.3), and ask
  whether they count in a table's game with ``extension_enabled``.

Changes reach the connected clients after the transaction commits, in the
object shape of protocol version 3 (SPEC §6.5). What the host adds to that
shape is cached (``shaping``), and the functions here forget what they change.

The models: a host links its records to ``Game``, ``Table`` and
``TableObject`` with foreign keys to ``"table.Game"``, ``"table.Table"``
and ``"table.TableObject"``. Of their fields, the ones docs/extending/reference/server-api.md
lists are stable for reading. Hosts write through the functions here.
"""

import copy
import functools
from collections.abc import Mapping

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from taflor_server import (
    archived,
    bundled,
    capabilities,
    combat,
    conf,
    covers,
    dice,
    docs,
    documents,
    hooks,
    kind_recheck,
    locks,
    note_markup,
    operations,
    placement,
    preferences,
    presence,
    props,
    protocol,
    registry,
    rolls,
    saved_views,
    shaping,
)
from taflor_server.dice_spec import Plan as SpecPlan
from taflor_server.dice_spec import SpecSystem
from taflor_server.extensions import API_VERSION
from taflor_server.host import ROLE_GM, ROLE_PLAYER, SourceRef, get_host
from taflor_server.labels import table_labels
from taflor_server.models import Game, Table, TableObject, TableProp
from taflor_server.protocol import ProtocolError
from taflor_server.signals import objects_duplicated
from taflor_server.uploads import (
    UploadError,
    copy_file,
    remove_files_on_error,
    save_file,
)

__all__ = [
    "API_VERSION",
    "AlreadyKept",
    "GAME_NAME_MAX_LENGTH",
    "KIND_AUDIO",
    "KIND_DIE",
    "KIND_GMINFO",
    "KIND_IMAGE",
    "KIND_MAP",
    "KIND_MARKER",
    "KIND_MEASURE",
    "KIND_NOTE",
    "KIND_PATH",
    "KIND_PROP",
    "KIND_TOKEN",
    "KIND_VIDEO",
    "DEFAULT_SIZES",
    "MAX_IMAGE_SIDE",
    "KeepRefused",
    "ProtocolError",
    "SourceRef",
    "SpecPlan",
    "SpecSystem",
    "UploadError",
    "add_combatant",
    "archive_game",
    "broadcast_game_roll",
    "broadcast_roll",
    "change_die",
    "clone_table",
    "create_file_object",
    "create_game",
    "create_object",
    "create_objects",
    "create_table",
    "delete_object",
    "docs",
    "documents",
    "extension_enabled",
    "get_object",
    "hooks",
    "initiative_of",
    "keep_from_table",
    "max_upload_bytes",
    "members_changed",
    "note_html",
    "object_changed",
    "objects_duplicated",
    "objects_with_source",
    "objects_with_sources",
    "offline_config",
    "people",
    "place_free",
    "preview_config",
    "registry",
    "remove_battlemap",
    "remove_combatant",
    "remove_files_on_error",
    "restore_game",
    "repoint_sources",
    "require_gm",
    "reset_fog",
    "roll_log_entry",
    "rename_source",
    "replace_file",
    "rolls",
    "save_file",
    "shape_objects",
    "set_initiative",
    "show",
    "snapshot",
    "source_of",
    "source_removed",
    "sync_source",
    "table_lock",
    "tables",
    "tables_with_people",
    "update_game",
    "update_object",
    "update_table",
    "user_at_any_table",
]

#: A library's refusals in ``LibraryProvider.keep_as`` (SPEC §6.9, §8.6).
KeepRefused = operations.KeepRefused
AlreadyKept = operations.AlreadyKept

#: The core's object kinds (bare, SPEC §5.2) and the bundled base plugins'
#: (``<plugin>:<name>``, §7.7): what ``TableObject.kind`` holds for them.
KIND_IMAGE = TableObject.KIND_IMAGE
KIND_MAP = TableObject.KIND_MAP
KIND_TOKEN = TableObject.KIND_TOKEN
KIND_NOTE = TableObject.KIND_NOTE
KIND_PROP = TableObject.KIND_PROP
KIND_AUDIO = TableObject.KIND_AUDIO
KIND_VIDEO = TableObject.KIND_VIDEO
KIND_MEASURE = TableObject.KIND_MEASURE
KIND_PATH = TableObject.KIND_PATH
KIND_MARKER = TableObject.KIND_MARKER
KIND_GMINFO = TableObject.KIND_GMINFO
KIND_DIE = TableObject.KIND_DIE

#: The first key of a table's advisory lock; the second is the table's pk.
#: The same lock as ``fog.lock``, so extensions serialise with the core.
LOCK_NAMESPACE = 0x464F47


def table_lock(table):
    """Hold ``table``'s lock until the transaction ends (SPEC §5.7).

    A PostgreSQL advisory lock: it conflicts only with itself, so it blocks
    neither row locks nor inserts. Take it first, before any row lock, in
    every transaction that changes what is fogged or must not interleave
    with other changes of the table's objects. It may be taken again in the
    same transaction. Call it inside ``transaction.atomic()``; outside a
    transaction it would end with the statement, so that raises.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("table_lock needs a transaction (transaction.atomic())")
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(%s::integer, %s::integer)",
            [LOCK_NAMESPACE, table.pk],
        )


def extension_enabled(table, extension_id):
    """Whether the server extension ``extension_id`` counts in ``table``'s game:
    it is active, and if its descriptor names a ``plugin``, the game has that
    plugin enabled. The listener hooks (``hooks``) fire for every game, so a
    receiver of an extension with a ``plugin`` asks this first."""
    from taflor_server import extensions

    return extension_id in extensions.enabled_for_table(table)


def sync_source(ref, values, *, keys=None, for_table=None, dry_run=False):
    """Write ``values`` (``{key: value}``) of the source ``ref`` into the
    ``data`` of every token that links it. A None value removes the key.

    Hosts call it when a source's mirrored keys change (health, conditions).
    ``keys`` limits the write to those keys, but a key of ``values`` that a
    token's data lacks is always filled in. ``for_table(table, values)``
    returns the values one table's tokens get (called once per table): it
    may drop keys, so a table keeps its own, or set one to None to remove
    it there. Tokens whose data already match are left alone.

    The tables' fog locks are taken first and then the tokens in pk order,
    as every change of a table locks, so concurrent syncs of one token
    keep each other's writes. Returns the changed tokens, and clients get
    them after the commit. ``dry_run=True`` only finds the tokens that
    would change: no lock, no write, no broadcast, their data untouched.
    """
    if not values:
        return []
    keys = None if keys is None else frozenset(keys)
    by_table = {}
    changed = []
    now = timezone.now()
    with transaction.atomic():
        tokens = (
            TableObject.objects.with_source(ref).select_related("table").order_by("pk")
        )
        if not dry_run:
            _forget_source(ref)
            # The fog locks first, as every writer takes them (``fog.lock``):
            # a host may go on with ``object_changed`` in its transaction.
            _lock_tables(TableObject.objects.with_source(ref))
            tokens = tokens.select_for_update(of=("self",))
        for token in tokens:
            if for_table is None:
                wanted = values
            else:
                if token.table_id not in by_table:
                    by_table[token.table_id] = dict(
                        for_table(token.table, dict(values))
                    )
                wanted = by_table[token.table_id]
            data = token.data if isinstance(token.data, dict) else {}
            if keys is not None:
                wanted = {
                    key: value
                    for key, value in wanted.items()
                    if key in keys or key not in data
                }
            merged = {**data, **wanted}
            merged = {
                key: value
                for key, value in merged.items()
                if not (value is None and key in wanted)
            }
            if merged == data:
                continue
            changed.append(token)
            if not dry_run:
                token.data = merged
                token.modified_at = now
        if not dry_run and changed:
            # One UPDATE for all of them; bulk_update sets no auto_now field.
            TableObject.objects.bulk_update(changed, ["data", "modified_at"])
            hooks.objects_changed(changed, ["data", "modified_at"])
            _publish(changed)
    return changed


def rename_source(ref, name, *, old=None):
    """The source ``ref`` is called ``name`` now: every token that links it
    takes the name (``operations.renamed_token_name``). A token numbered
    after the old name ``old`` keeps its number, so "Ghoul 3" becomes
    "Ghast 3". Every other name, one the GM gave a token by hand included,
    becomes ``name``: the source's name wins, and a token renamed by hand
    keeps its own name until the source is renamed again. Without ``old``
    only tokens numbered after ``name`` already keep theirs.

    Locks as ``sync_source`` does, writes the changed tokens with one
    UPDATE and returns them, and clients get them after the commit. The
    cached record of ``ref`` is forgotten too, so call it instead of
    ``object_changed`` for a new name."""
    max_length = TableObject._meta.get_field("name").max_length
    name = str(name)[:max_length]
    changed = []
    now = timezone.now()
    with transaction.atomic():
        _forget_source(ref)
        _lock_tables(TableObject.objects.with_source(ref))
        tokens = (
            TableObject.objects.with_source(ref)
            .select_for_update(of=("self",))
            .select_related("table")
            .order_by("pk")
        )
        for token in tokens:
            wanted = operations.renamed_token_name(token.name, name, old)
            if wanted == token.name:
                continue
            token.name = wanted
            token.modified_at = now
            changed.append(token)
        if changed:
            TableObject.objects.bulk_update(changed, ["name", "modified_at"])
            hooks.objects_changed(changed, ["name", "modified_at"])
            _publish(changed)
    return changed


def source_removed(ref):
    """The source ``ref`` is gone: its tokens lose the link and keep their
    last data. Tokens no player owns any more go into the fog where it is
    unexplored. Returns the changed tokens."""
    changed = []
    with transaction.atomic():
        _forget_source(ref)
        _lock_tables(TableObject.objects.with_source(ref))
        tokens = (
            TableObject.objects.with_source(ref)
            .select_for_update(of=("self",))
            .select_related("table")
            .order_by("pk")
        )
        for token in tokens:
            token.source = None
            token.save(update_fields=["source", "modified_at"])
            changed.append(token)
        _refresh_fogged(changed)
        _publish(changed)
    return changed


def repoint_sources(mapping, tables=None):
    """Point the tokens that link a source to another one: ``mapping`` is
    ``{old SourceRef: new SourceRef}``, and a new ``None`` unlinks the
    tokens like ``source_removed``. With ``tables`` (tables or their pks)
    only their tokens change.

    The tokens keep their data. Call ``sync_source`` afterwards when the
    new source mirrors other values. A token whose owners change goes into
    or out of the fog. The tokens are locked in pk order and reach the
    clients after the commit. Returns the changed tokens."""
    mapping = {old: new for old, new in mapping.items() if old != new}
    if not mapping:
        return []
    linked = Q()
    for old in mapping:
        linked |= Q(source=old.as_dict())
    changed = []
    with transaction.atomic():
        for ref in {*mapping, *(new for new in mapping.values() if new)}:
            _forget_source(ref)
        tokens = TableObject.objects.filter(linked)
        if tables is not None:
            tokens = tokens.filter(table__in=tables)
        _lock_tables(tokens)
        tokens = (
            tokens.select_for_update(of=("self",))
            .select_related("table")
            .order_by("pk")
        )
        for token in tokens:
            token.source_ref = mapping[token.source_ref]
            token.save(update_fields=["source", "modified_at"])
            _forget_object(token)
            changed.append(token)
        _refresh_fogged(changed)
        _publish(changed)
    return changed


def object_changed(obj):
    """Send ``obj`` to its table again after something the host shows of it
    changed (``TableHost.extend_object``, ``TableHost.note_text``, a source's
    name, picture or owners). A token whose owners changed goes into or out
    of the fog."""
    _forget_object(obj)
    if not obj.source:
        # Only a source's owners put a token into or out of the fog here.
        _publish([obj])
        return
    with transaction.atomic():
        _lock_tables([obj.table_id])
        # Where it stands now: the host's instance may be older than a move.
        fresh = TableObject.objects.select_related("table").filter(pk=obj.pk).first()
        if fresh is None:
            return
        _refresh_fogged([fresh])
        obj.fogged = fresh.fogged
        _publish([fresh])


def members_changed(table):
    """Tell ``table``'s clients that its members changed (who plays, whose
    frame their tokens wear): they get fresh ``looks``. The data-key
    policies are read again too."""
    from taflor_server.preferences import send_looks

    shaping.forget_table(table)
    transaction.on_commit(lambda: send_looks(table))


def clone_table(
    table,
    to_game,
    remap=None,
    keep=None,
    *,
    name=None,
    created_by=None,
    object_map=None,
):
    """Copy ``table`` with its objects into the game ``to_game``; return the copy.

    The core's rules: files are copied (and removed again if the copy
    fails), controllers and combat are not copied, battlemaps keep their fog
    settings but start unexplored, so ``fogged`` is worked out afresh. A
    marker without a colour of its own keeps its creator's
    (``data.color_user_id``), since the copy is ``created_by``'s.

    ``remap(ref) -> SourceRef | None`` gives each linked source's reference
    in the new game; None drops the object (a player character's token).
    Without ``remap`` the references stay. ``keep(obj) -> bool`` drops other
    objects. ``object_map``, if given, is filled with ``{original pk: copy}``
    so the host can copy its own links.

    An object marked ``unfit`` (``kind_recheck``) stays marked in the same
    game. Into another game, an object of a plugin kind is checked against
    that game's version of the plugin, as a version change checks it.
    """
    refit = _Refit(table.game_id, to_game)
    with remove_files_on_error(), transaction.atomic():
        clone = Table.objects.create(
            game=to_game,
            name=name or table.name,
            background_color=table.background_color,
            settings=copy.deepcopy(table.settings),
            start_view=copy.deepcopy(table.start_view),
        )
        _lock_tables([clone.pk])
        if table.cloth_image:
            # The upload path needs the copy's pk.
            copy_file(table.cloth_image, clone.cloth_image)
            clone.save(update_fields=["cloth_image"])
        for original in table.tableobject_set.order_by("z", "created_at"):
            if keep is not None and not keep(original):
                continue
            source = original.source
            if source and remap is not None:
                ref = remap(original.source_ref)
                if ref is None:
                    continue
                source = ref.as_dict()
            data = copy.deepcopy(original.data)
            if (
                original.kind == TableObject.KIND_MARKER
                and isinstance(data, dict)
                and data.get("color") is None
                and "color_user_id" not in data
            ):
                data["color_user_id"] = original.created_by_id
            data, unfit = refit(original, data)
            obj = TableObject(
                table=clone,
                kind=original.kind,
                name=original.name,
                x=original.x,
                y=original.y,
                width=original.width,
                height=original.height,
                rotation=original.rotation,
                z=original.z,
                layer=original.layer,
                hidden=original.hidden,
                locked=original.locked,
                data=data,
                unfit=unfit,
                source=copy.deepcopy(source),
                created_by=created_by,
            )
            if original.file:
                copy_file(original.file, obj.file)
            obj.save()
            if object_map is not None:
                object_map[original.pk] = obj
        _refresh_fog(clone)
    return clone


class _Refit:
    """``(data, unfit)`` of an object's copy in ``to_game`` (``clone_table``): the
    original's mark in its own game. In another game, an object of a kind of
    that game's lock is checked against it (``kind_recheck.check``), and any
    other one keeps its mark: its kind is unavailable there, and enabling the
    plugin checks it."""

    def __init__(self, from_game_id, to_game):
        self.same = from_game_id == to_game.pk
        self.to_game = to_game
        self._kinds = None

    def __call__(self, original, data):
        if self.same:
            return data, original.unfit
        if self._kinds is None:
            self._kinds = locks.resolve(self.to_game).kinds()
        spec = self._kinds.get(original.kind)
        if spec is None:
            return data, original.unfit
        fitting = kind_recheck.check(spec, original.layer, data)
        return (data, True) if fitting is None else (fitting, False)


def shape_objects(table, objects, for_gm, host=None):
    """The wire shapes (protocol v3, SPEC §6.5) of ``objects`` of ``table``
    for a GM (``for_gm``) or a player.

    Each distinct source is resolved once (and cached, ``shaping``): its
    record gives ``owner`` and, for an object without a file, ``url``. A
    source its provider no longer knows leaves both empty. ``meta`` comes
    from ``host.extend_object``.
    """
    shaper = shaping.Shaper(table, host)
    objects = list(objects)
    # Their controllers in one query, unless the caller prefetched them
    # (``for_state``).
    prefetched = all(
        "controlled_by" in getattr(obj, "_prefetched_objects_cache", {})
        for obj in objects
    )
    controllers = {} if prefetched else TableObject.controller_ids_of(objects)
    return [shaper.shape(obj, for_gm, controllers.get(obj.pk)) for obj in objects]


def snapshot(table, as_role=ROLE_GM):
    """``table`` as someone with ``as_role`` would receive it, for pages that
    only show it (a preview): the table, its capabilities and the objects
    they may see, in their shape."""
    host = get_host()
    for_gm = as_role == ROLE_GM
    objects = table.tableobject_set.for_state()
    if not for_gm:
        objects = objects.visible_to_players()
    return {
        "table": table.as_dict(),
        "capabilities": sorted(host.table_capabilities(table)),
        "objects": shape_objects(table, objects, for_gm, host=host),
    }


def broadcast_roll(
    table,
    result,
    user=None,
    *,
    name=None,
    header="",
    description="",
    token=None,
    actor=None,
    record=False,
    batch=None,
    initiative=False,
):
    """Show a roll made outside the table (``result``, a ``RollResult``) to
    everyone at ``table`` once committed, as a ``dice.rolled`` message with
    ``user``'s dice preferences. ``name`` is who rolled as the log shows it,
    ``actor`` whose sheet it belongs to (a ``SourceRef``; the token's source
    by default); a roll for ``token`` lands on it (players never learn the
    token, the name or the actor of a token hidden from them). ``header`` and
    ``description`` go to everyone as given: they must not name a hidden
    token.

    With ``record`` the core keeps the roll in the host's ``RollLog``
    (``record`` with the roll's log entry, SPEC §8.5). Without, a host that
    logs the roll itself stores ``roll_log_entry(message, token)`` of the
    returned message, with the same ``token``: that entry has the message's
    ``roll_id`` and ``at``, so the dice log shows the roll once, and
    ``hidden`` for a hidden token, so the history keeps its roller and actor
    from the players like the live message.

    ``batch`` (a short text) groups the rolls of one request, so the dice
    tray shows them together, and ``initiative=True`` marks an initiative
    roll. Both go into the returned message as well."""
    if actor is None and token is not None:
        actor = token.source_ref
    message = dice.roll_message(
        result,
        user,
        name=name,
        header=header,
        description=description,
        actor=actor,
    )
    if initiative:
        # Before the record: the log entry keeps it (``RollLog.record``).
        message["initiative"] = True
    if record:
        dice.record_roll(table, user, actor, result, message, token=token)
    dice.broadcast_roll(table, message, token=token, batch=batch, initiative=initiative)
    if batch is not None:
        message["batch"] = batch
    return message


def broadcast_game_roll(
    game,
    result,
    user=None,
    *,
    name=None,
    header="",
    description="",
    actor=None,
    record=False,
    batch=None,
    initiative=False,
    tables=None,
    tokens=None,
):
    """Show one roll made outside the tables (a sheet) at every table of
    ``game``, or at ``tables`` (tables, pks or a queryset) of it: one
    ``dice.rolled`` message with one ``roll_id``, so each table's dice log
    shows it once. The arguments are ``broadcast_roll``'s.

    On each table the dice land on a token that links ``actor``: the one
    ``tokens`` (``{table id: object id}``) names for that table, if it is a
    token of ``actor`` there, else a visible one if there is one. Once that
    token is hidden from the players at any
    of the tables, the players of every table without a visible token of
    ``actor`` get the roll without token, roller, actor, colour and
    ``ext``, as ``broadcast_roll`` sends it for a hidden token.

    Returns the roll's log entry (``roll_log_entry``): ``hidden`` when the
    token is hidden on any of the tables, so the history keeps the roller
    from every table's players. With ``record`` the core keeps it once
    through ``RollLog.record``, with the first of the tables (by name) as
    ``table``. Without, a host that logs rolls itself stores the entry as
    given. A game without tables shows and records nothing."""
    chosen = Table.objects.filter(game=game)
    if tables is not None:
        chosen = chosen.filter(pk__in=_table_pks(tables))
    chosen = list(chosen)
    message = dice.roll_message(
        result,
        user,
        name=name,
        header=header,
        description=description,
        actor=actor,
    )
    if initiative:
        message["initiative"] = True
    landing = {}
    if actor is not None:
        named = {
            str(table_id): str(object_id)
            for table_id, object_id in (tokens or {}).items()
        }
        linked = TableObject.objects.with_source(actor).filter(
            table__in=[table.pk for table in chosen]
        )
        for token in linked.order_by("pk"):
            current = landing.get(token.table_id)
            wanted = named.get(str(token.table_id))
            if wanted is not None and current is not None and str(current.pk) == wanted:
                continue
            if (
                current is None
                or str(token.pk) == wanted
                or (current.hidden_from_players and not token.hidden_from_players)
            ):
                landing[token.table_id] = token
    hidden = any(token.hidden_from_players for token in landing.values())
    entry = dice.log_entry(message)
    if hidden:
        entry["hidden"] = True
    if not chosen:
        return entry
    if record:
        first = chosen[0]
        log = get_host().roll_log(first)
        if log is not None:
            log.record(game, first, user, actor, result, "all", entry)
            hooks.send(
                hooks.roll_recorded,
                table=first,
                user=user,
                actor=actor,
                result=result,
                entry=entry,
                visibility="all",
            )
    for table in chosen:
        token = landing.get(table.pk)
        dice.broadcast_roll(
            table,
            message,
            token=token,
            batch=batch,
            initiative=initiative,
            # Hidden somewhere: only a table where the players see a token
            # of the actor shows them who rolled.
            anonymous=hidden and (token is None or token.hidden_from_players),
        )
    return entry


def roll_log_entry(message, token=None):
    """The roll log entry (SPEC §8.5) of a ``dice.rolled`` ``message`` that
    ``broadcast_roll`` returned, for a host that logs the roll itself: the
    fields the dice log shows, with the message's ``roll_id`` and ``at``,
    and ``hidden: True`` when ``token`` (the one the roll was for) is hidden
    from the players. Store it as given and return it from
    ``RollLog.history``."""
    return dice.log_entry(message, token)


def show(game, showcase):
    """Show ``showcase`` (``{"kind", "name", "image_url"}``, §6.6) on every
    table of ``game``, or hide it there (``None``). A ``key`` is added when
    it has none."""
    if showcase is not None and not showcase.get("key"):
        showcase = protocol.new_showcase(
            showcase.get("kind", ""),
            showcase.get("name", ""),
            showcase.get("image_url"),
        )
    for table in tables(game):
        protocol.set_showcase(table, showcase)


def people(table):
    """Who is at ``table`` now: one entry per person (``key``, ``user_id``,
    ``name``, ``role``, ``color``, ``rtt``, ``count`` of sockets), GM first."""
    return presence.current(table)


def tables_with_people(game):
    """The ids of ``game``'s tables someone is at now."""
    return presence.tables_with_people(tables(game).values_list("pk", flat=True))


def user_at_any_table(user, tables):
    """Whether ``user`` (a user or their id) has the page of one of
    ``tables`` (tables, their pks or a queryset) open now. One cache read,
    and no query beyond the one that yields the pks."""
    user_id = getattr(user, "pk", user)
    return presence.user_at_any_table(user_id, list(_table_pks(tables)))


def place_free(table, x, y, width, height, layers=None):
    """A free ``(x, y)`` for a new object of ``width`` × ``height`` near x/y,
    clear of ``table``'s objects (on ``layers``, all by default). Call it
    inside the transaction that creates the object: it locks the table, so
    concurrent placements never overlap."""
    return placement.place_free(table, x, y, width, height, layers=layers)


# -- operations (SPEC §9.4): the game master's changes to a table ----------------


def require_gm(table, user):
    """Raise ``django.core.exceptions.PermissionDenied`` unless the host
    makes ``user`` the game master of ``table`` (``TableHost.role_for``).

    The operations below check no role, as the socket checks it once at
    connect. Call this first when a person asks for the change."""
    operations.require_gm(table, user)


def create_table(game, name, user=None):
    """A new table of ``game`` named ``name`` and return it.

    ``TableHost.table_created(table, user)`` lays out its starting content
    in the same transaction. ``ValidationError`` for an invalid name."""
    return operations.create_table(game, name, user)


def delete_table(table):
    """Delete ``table`` with its objects, saved views and combat. Their files go with
    them once the transaction commits (``file_cleanup``), the roll log keeps its entries without the
    table, and the table's open sockets close with 4403 once the transaction commits. The
    caller checks who may (``require_gm`` or the host's own rule)."""
    groups = (table.gm_group, table.players_group)
    with transaction.atomic():
        _lock_tables([table.pk])
        table.delete()
        transaction.on_commit(functools.partial(archived.close_deleted, groups))


@locks.for_table
def update_table(table, patch):
    """Apply a ``table.update`` patch (name, cloth, battlemap defaults,
    start view and the other table settings, protocol v3) and tell
    everyone. Returns the saved table."""
    with transaction.atomic():
        # Fog lock, then the table's row: the order a placement takes them.
        _lock_tables([table.pk])
        return operations.update_table(table, patch)


def get_object(table, object_id):
    """The object ``object_id`` (a UUID or its text) of ``table``, hidden
    ones included. ``ProtocolError`` when the table has none such."""
    return operations.get_object(table, object_id)


@locks.for_table
def create_object(table, user, kind, values):
    """Create an object of ``kind`` from ``values`` and tell everyone.
    Returns it.

    ``values`` are the fields of an ``object.create`` message (protocol v3)
    without ``type``, ``kind`` and ``request``: ``x``, ``y``, ``name``,
    ``data``, ``source`` (a token's ``SourceRef.as_dict()``) and the rest
    there. Tokens, props, GM info and dice are centred on ``x``/``y``, and a new
    object goes on top unless ``z`` is given. ``user`` is its creator
    (``None`` for the host's own content). A new die takes their dice skin
    unless ``values`` name one. A marker gets no colour of its own, so the
    clients derive it from its creator. A kind the table's capabilities
    leave out (dice, paths, GM info) is refused, as at the socket.

    It acts as the server: ``data`` may hold the keys a policy reserves for
    the server (``writable_by="server"``), which clients never write. A
    token's mirrored keys still come from its source."""
    if capabilities.missing_for_kind(kind, get_host().table_capabilities(table)):
        raise ProtocolError(
            _("this table does not offer this"), code=capabilities.MISSING
        )
    return operations.create_object(table, user, kind, values, as_server=True)


@locks.for_table
def create_objects(table, specs, *, user=None):
    """Create many objects at once, all or nothing, and tell everyone:
    seeding a table with the players' tokens and hidden NPCs and foes.
    Returns the saved objects in the order of ``specs``.

    Each spec is ``create_object``'s ``values`` with its ``kind`` added
    (``{"kind": api.KIND_TOKEN, "source": ..., "x": ..., "y": ...}``), and
    each is checked as ``create_object`` checks it, acting as the server for
    the data-key policies. ``user`` is their creator (``None`` for the
    host's own content). A ``ProtocolError`` for a spec leaves nothing
    behind, its ``index`` the spec's place in ``specs``.

    The queries don't grow with the number of objects, but for the fog a
    player's token reveals after the commit: one insert for the objects
    and one for their controllers, and the host's members, the battlemaps
    and each source read once. Clients get one ``object.upserted`` per
    object, sent together after the commit. Maps among ``specs`` don't
    size or snap the tokens among them: create those first."""
    if isinstance(specs, Mapping):
        raise TypeError("specs is a list of object specs, not one spec")
    offered = get_host().table_capabilities(table)
    items = []
    for index, spec in enumerate(specs):
        if not isinstance(spec, Mapping):
            error = ProtocolError(_("patch must be an object"))
            error.index = index
            raise error
        values = dict(spec)
        kind = values.pop("kind", None)
        if capabilities.missing_for_kind(kind, offered):
            error = ProtocolError(
                _("this table does not offer this"), code=capabilities.MISSING
            )
            error.index = index
            raise error
        items.append((kind, values))
    return operations.create_many(table, user, items, as_server=True)


@locks.for_table
def create_file_object(
    table,
    user,
    content,
    content_type,
    x,
    y,
    *,
    name="",
    kind=None,
    hidden=False,
    fields=None,
):
    """Create an image, map, audio or video object from a file and tell
    everyone. Returns it.

    ``content`` is a file or bytes, checked like an upload (size, type,
    images re-encoded). ``kind=KIND_MAP`` makes an image a battlemap with
    the table's default grid. ``fields`` may set ``width``, ``height``,
    ``rotation``, ``layer``, ``locked`` and ``data`` like an
    ``object.update``. Centred on ``x``/``y``, on top. ``UploadError`` for
    an unusable file."""
    return operations.create_file_object(
        table,
        user,
        content,
        content_type,
        x,
        y,
        name=name,
        kind=kind,
        as_server=True,
        hidden=hidden,
        fields=fields,
    )


@locks.for_table
def replace_file(table, object_id, content, content_type):
    """Give the image or map ``object_id`` a new version of its file and tell
    everyone. Returns the object.

    ``content`` is a file or bytes, checked like an upload. The object keeps
    everything else. When the new image has another aspect ratio than the old
    one, its height follows, and its width and top left corner stay. The old
    file is removed after the commit, and a showcase of the image closes.
    ``UploadError`` for an unusable file, ``ProtocolError`` for another kind
    or while the game is being exported (code ``rate.limited``). Since API
    1.4.0."""
    return operations.replace_file(table, object_id, content, content_type)


@locks.for_table
def update_object(table, object_id, patch, *, by=None):
    """Apply an ``object.update`` patch (protocol v3) to the object
    ``object_id`` and tell everyone. Return ``(obj, carried)``: the object
    and the tokens a moved battlemap carried along.

    A linked token's mirrored keys go through its provider
    (``TokenSourceProvider.apply_token_patch``). ``by`` is the id of the
    user the clients show as the one who made the change.

    It acts as the server: the patch may write the data keys a policy
    reserves for the server (``writable_by="server"``), which clients
    never write."""
    return operations.update_object(table, object_id, patch, by=by, as_server=True)


@locks.for_table
def change_die(table, object_id, value=None, *, roll=False, by=None):
    """Set the die ``object_id`` to ``value``, or roll it (``roll=True``:
    1 to its sides), and tell everyone. Returns the die. No ``Roll`` is
    recorded and nothing explodes: it is a value the group tracks."""
    with transaction.atomic():
        # The socket's change takes only the die's row. A host may go on
        # with a change that takes the fog lock, so take it first here.
        _lock_tables([table.pk])
        return operations.change_die(table, object_id, value, roll=roll, by=by)


def add_combatant(table, object_id, initiative=None):
    """Put the token ``object_id`` of ``table`` into the table's combat, as
    the game master's "add to combat" does, and tell everyone. A combat
    starts when none runs. A token already in it stays one combatant, and
    gets ``initiative`` when that is given. ``initiative`` (a whole number
    from -99 to 999) is stored as if rolled or entered, and the combat
    begins once every combatant has one. Hidden tokens are added as a GM
    adds them: players see neither them nor their turn. Returns True when
    the token joined, False when it was in the combat already.

    ``ProtocolError`` with ``object.unknown`` for an object that is no
    token of ``table``, and with ``payload.invalid`` for an initiative out
    of range. Since 0.7.0."""
    token_id = combat.clean_token_id(object_id)
    if initiative is not None:
        initiative = combat.clean_initiative(initiative)
    with transaction.atomic():
        # The fog lock first (``table_lock``), then the combat and its rows.
        _lock_tables([table.pk])
        (token,) = combat.tokens_for(table, [token_id], None, True)
        return bool(combat.join(table, [token], initiative))


def set_initiative(table, object_id, value, *, keep_existing=False):
    """Set the initiative of the combatant ``object_id`` of ``table`` to
    ``value`` (a whole number from -99 to 999), as an entered roll, and tell
    everyone. The combat begins once every combatant has one.

    With ``keep_existing`` (since 0.7.1) an initiative the combatant has
    already stays, as for the table's own rolls, so a re-roll can't replace
    the first one; nothing is sent then. Returns whether ``value`` was set.

    ``ProtocolError``: ``object.unknown`` for no token of ``table``,
    ``combat.inactive`` without a combat, ``payload.invalid`` for a token
    outside the combat or a value out of range. Since 0.7.0."""
    token_id = combat.clean_token_id(object_id)
    value = combat.clean_initiative(value)
    with transaction.atomic():
        _lock_tables([table.pk])
        (token,) = combat.tokens_for(table, [token_id], None, True)
        return combat.store_initiative(
            table, token.pk, value, keep_rolled=keep_existing
        )


def initiative_of(table, object_id):
    """The initiative of the token ``object_id`` of ``table`` in the table's
    combat: a whole number, or None when it has none yet, isn't a combatant
    or no combat runs. ``ProtocolError`` with ``object.unknown`` for no
    token of ``table``. Since 0.7.1."""
    token_id = combat.clean_token_id(object_id)
    (token,) = combat.tokens_for(table, [token_id], None, True)
    return combat.initiative_of(table, token)


def remove_combatant(table, object_id):
    """Take the token ``object_id`` of ``table`` out of the table's combat,
    as the game master's "remove from combat" does, and tell everyone. An
    active combatant hands the turn to the next. Returns False, and changes
    nothing, when the token wasn't in a combat. ``ProtocolError`` with
    ``object.unknown`` for no token of ``table``. Since 0.7.0."""
    token_id = combat.clean_token_id(object_id)
    with transaction.atomic():
        _lock_tables([table.pk])
        (token,) = combat.tokens_for(table, [token_id], None, True)
        return combat.leave(table, token)


def delete_object(table, obj):
    """Delete ``obj`` of ``table`` with its file and its place in combat,
    and tell everyone."""
    operations.delete_object(table, obj)


def reset_fog(table, obj):
    """Clear the explored fog of the battlemap ``obj`` and tell everyone.
    Returns the map. The players' tokens on it reveal around them again."""
    return operations.reset_fog(table, obj)


def remove_battlemap(table, obj):
    """Make the battlemap ``obj`` a plain image again (objects layer, no
    grid, no fog) and tell everyone. Returns it."""
    return operations.remove_battlemap(table, obj)


@locks.for_table
def keep_from_table(table, user, provider, obj, kind, name):
    """Keep ``obj`` as ``provider``'s library content of ``kind``
    (``LibraryProvider.keep_as``) and send the object again. Returns what
    the provider kept. ``ProtocolError`` when it keeps nothing or ``obj``
    is not an object of ``table``."""
    obj = operations.get_object(table, obj.pk)
    return operations.keep_from_table(table, user, provider, obj, kind, name)


def max_upload_bytes():
    """The largest file ``create_file_object`` takes, in bytes (the setting
    ``TABLE_MAX_UPLOAD_MB``): for a host's upload form or view."""
    return operations.max_upload_bytes()


#: The longest side, in px, of the box a new image object gets (its picture
#: keeps its own size).
MAX_IMAGE_SIDE = operations.MAX_IMAGE_SIDE
#: ``{kind: (width, height)}``: the box new audio and video players get.
DEFAULT_SIZES = operations.DEFAULT_SIZES


# -- the host's links to games, tables and objects --------------------------------


#: The longest name a game takes (``create_game``).
GAME_NAME_MAX_LENGTH = Game._meta.get_field("name").max_length


def create_game(key, name, *, system=""):
    """A new game (SPEC §5.1): ``key`` a unique slug, ``name`` for people,
    ``system`` the plugin id of its game system (blank for none). The host
    links its own record to it (a foreign key to ``"table.Game"``). A
    ``name`` longer than ``GAME_NAME_MAX_LENGTH`` is refused.
    ``ValidationError`` for an invalid or taken key or system."""
    # The default covers take turns (``covers``); the GM can choose another or upload one.
    game = Game(
        key=key,
        name=name,
        system=system,
        cover_art=covers.default_for(Game.objects.count()),
    )
    game.full_clean()
    try:
        # A savepoint: a key taken since the check fails here alone.
        with transaction.atomic():
            game.save()
    except IntegrityError:
        # The model's own message for the key that is taken now.
        game.validate_unique()
        raise
    return game


def update_game(game, *, name=None, public_view=None):
    """Rename ``game`` (at most ``GAME_NAME_MAX_LENGTH`` characters) or let
    everyone watch its tables as viewers (``public_view``). ``None`` leaves
    a field as it is. Returns the game. ``ValidationError`` for an invalid
    name, and then the game keeps its old values.

    Open table pages show the game's name only in their title, which
    follows on the next load. Viewers already at a table that is no longer
    public lose it at their next heartbeat (``TableHost.recheck_role``,
    within about a minute). New viewers may join at once."""
    changes = {}
    if name is not None:
        changes["name"] = name
    if public_view is not None:
        changes["public_view"] = bool(public_view)
    if not changes:
        return game
    before = {field: getattr(game, field) for field in changes}
    for field, value in changes.items():
        setattr(game, field, value)
    try:
        game.clean_fields(
            exclude=[f.name for f in Game._meta.fields if f.name not in changes]
        )
    except ValidationError:
        for field, value in before.items():
            setattr(game, field, value)
        raise
    game.save(update_fields=[*changes, "modified_at"])
    return game


def archive_game(game):
    """Archive ``game``: its table pages show that it is archived, its tables' requests are
    refused, and its open sockets close once the transaction commits (``archived``). Its lock,
    tables and documents stay. Returns the game. Archiving an archived game changes nothing."""
    if game.archived_at is None:
        game.archived_at = timezone.now()
        game.save(update_fields=["archived_at", "modified_at"])
        transaction.on_commit(functools.partial(archived.close_tables, game))
    return game


def restore_game(game):
    """Bring an archived ``game`` back: its tables open again. Returns the game."""
    if game.archived_at is not None:
        game.archived_at = None
        game.save(update_fields=["archived_at", "modified_at"])
    return game


def tables(games):
    """The tables of ``games``, by name: a game, or several (games, their
    pks, or a queryset of either). A queryset of ``Table``."""
    if isinstance(games, Game):
        return Table.objects.filter(game=games)
    return Table.objects.filter(game__in=games)


def source_of(obj):
    """The source the token ``obj`` links (a ``SourceRef``), or ``None``."""
    return obj.source_ref


def objects_with_source(ref, table=None):
    """The objects that link the source ``ref`` (a ``SourceRef``), of
    ``table`` only if given. A queryset of ``TableObject``."""
    objects = TableObject.objects.with_source(ref)
    return objects if table is None else objects.filter(table=table)


def objects_with_sources(provider, kind=None, ids=None, *, games=None, tables=None):
    """The objects that link a source of ``provider`` (a provider id), of
    ``kind`` only if given, and with an id in ``ids`` (an iterable of
    strings, not one string) only if given. ``games`` (as ``tables`` takes
    them) and ``tables`` (a table, several, their pks or a queryset) narrow
    it down. A queryset of ``TableObject``, empty for empty ``ids``.

    With ``kind`` and ``ids`` the database finds the objects through its
    index of sources. Without ``ids``, give ``games`` or ``tables``: then it
    reads only their objects. ``ids`` without ``kind`` reads every linked
    object of the tables in question, so pass ``kind`` where you know it."""
    if isinstance(ids, str):
        raise TypeError("ids is an iterable of source ids, not one id")
    objects = TableObject.objects.filter(source__isnull=False)
    if ids is not None:
        ids = sorted({str(id) for id in ids})
        if not ids:
            return objects.none()
    if kind is not None and ids is not None:
        # Exactly what ``with_source`` compares (``SOURCE_REF_CHECK`` allows
        # no other keys), so the source index answers it.
        objects = objects.filter(
            source__in=[SourceRef(provider, kind, id).as_dict() for id in ids]
        )
    else:
        objects = objects.filter(source__provider=provider)
        if kind is not None:
            objects = objects.filter(source__kind=kind)
        if ids is not None:
            objects = objects.filter(source__id__in=ids)
    if games is not None:
        if isinstance(games, Game):
            objects = objects.filter(table__game=games)
        else:
            objects = objects.filter(table__game__in=games)
    if tables is not None:
        if isinstance(tables, Table):
            objects = objects.filter(table=tables)
        else:
            objects = objects.filter(table__in=tables)
    return objects


# -- pages without a socket (SPEC §9.4): previews and sandboxes ----------------------


def offline_config(user=None, *, skin="", labels=None):
    """The parts of an offline table page's config that come from the core,
    for a page whose table lives in the browser (a sandbox, a demo).

    ``labels`` (the table's texts) with ``labels`` over them, ``plugins``
    (the plugin lock, as the table page has it), ``props`` (every active
    prop), ``prefs`` and ``dice_prefs`` (``user``'s, defaults for anonymous
    visitors), ``max_upload_mb``, ``host_id``, ``debug`` and ``theme``:
    ``{"skin": skin}``, a ``skins`` entry (``<plugin>:<name>``) or "" for
    the core's look. The host adds its scene: ``table``, ``me``,
    ``objects`` and what its page's script reads besides."""
    return {
        "labels": {**table_labels(), **(labels or {})},
        "plugins": bundled.page_entries(),
        "props": [prop.as_dict() for prop in TableProp.objects.active()],
        "prefs": preferences.preferences(user),
        "dice_prefs": dice.dice_preferences(user),
        "max_upload_mb": conf.setting("TABLE_MAX_UPLOAD_MB"),
        "host_id": getattr(get_host(), "id", "host"),
        "debug": settings.DEBUG,
        "theme": {"skin": skin or ""},
    }


def note_html(text):
    """A note's or GM info's text (``data.text``, the table's Markdown) as
    the table shows it: the cleaned HTML that ``snapshot`` and the table's
    messages send as the object's ``html``, "" for none. Links keep only
    http, https, mailto or a path on the site and open in a new tab.

    A host fills ``html`` with it for the notes and GM info of an offline
    config (``offline_config``), whose objects reach the page without the
    server's shaping (since API 1.3.0)."""
    return note_markup.note_html(text)


def preview_config(request, table, *, portrait_url=None, skin=None, labels=None):
    """The config of a preview page (``static/table/js/preview/main.js``):
    ``table`` as its game master would receive it, for a visitor who only
    looks and is nobody at the table (role ``preview``).

    ``offline_config`` with ``table``, ``capabilities``, ``objects`` (all of
    them, hidden and fogged ones and GM info too), the table's ``props``,
    ``looks`` and ``gm_user_ids``, the visitor's own ``saved_views`` and
    ``portrait_url`` (a host endpoint with ``{id}`` for a token's whole
    picture, or None). ``looks`` leaves out the table's other game masters
    (the staff): nobody acts here.

    The config holds everything the game master sees: hidden objects,
    what lies in fog, GM info and the host's GM-only ``meta``. Call it only
    for visitors who may see all of that (a plot's staff, or someone who
    accepted its spoilers). The page's spoiler switch hides it only on
    screen.

    The skin is the table page's (``TableHost.page_config``'s
    ``host.theme.skin``, checked as for the table page) unless ``skin`` is
    given. Pass ``skin`` when the host knows it: its ``page_config`` then
    doesn't run for a visitor who isn't at the table."""
    from taflor_server.views import host_page_config

    host = get_host()
    if skin is None:
        fragment = host_page_config(host, request, table, participant=False)
        skin = fragment.get("host", {}).get("theme", {}).get("skin", "")
    shown = snapshot(table, ROLE_GM)
    return {
        **offline_config(request.user, skin=skin, labels=labels),
        "table": shown["table"],
        "capabilities": shown["capabilities"],
        "objects": shown["objects"],
        "me": {"user_id": None, "is_gm": False, "role": "preview"},
        "props": list(props.state_props(table).values()),
        "looks": preferences.table_looks(
            table,
            [member for member in host.members(table) if member.role == ROLE_PLAYER],
        ),
        "saved_views": saved_views.saved_views(table, request.user),
        "gm_user_ids": host.gm_user_ids(table),
        "portrait_url": portrait_url,
    }


def _table_pks(tables):
    """The pks of ``tables`` (tables, their pks or a queryset): a list, or
    for a queryset its ``values_list``."""
    if hasattr(tables, "values_list"):
        return tables.values_list("pk", flat=True)
    return [getattr(table, "pk", table) for table in tables]


def _forget_source(ref):
    """Forget the cached record of ``ref`` at every table that links it, now
    and once the transaction commits: a socket that reads the record in
    between still gets the old one and would cache it again."""
    table_ids = list(
        TableObject.objects.with_source(ref).values_list("table_id", flat=True)
    )
    shaping.forget_source(table_ids, ref)
    transaction.on_commit(lambda: shaping.forget_source(table_ids, ref))


def _forget_object(obj):
    """``shaping.forget_object``, now and once the transaction commits (see
    ``_forget_source``)."""
    shaping.forget_object(obj)
    transaction.on_commit(lambda: shaping.forget_object(obj))


def publish_objects(objects):
    """Send ``objects`` (with their ``table`` loaded) to their tables once the transaction
    commits, as they are stored now: after a change the host or the core made to their
    rows without the operations here."""
    _publish(objects)


def _publish(objects):
    """Send ``objects`` to their tables once the transaction commits."""
    if not objects:
        return
    objects = list(objects)

    def send():
        # One query for the controllers of all of them, which every shape reads.
        controllers = TableObject.controller_ids_of(objects)
        shapers = {}
        for obj in objects:
            shaper = shapers.setdefault(obj.table_id, shaping.Shaper(obj.table))
            _broadcast_upserted(obj, controllers[obj.pk], shaper)

    transaction.on_commit(send)


def _broadcast_upserted(obj, controllers=None, shaper=None):
    # Players get no object.deleted: what is hidden from them stays hidden.
    # Imported here: protocol imports this module's neighbours.
    from taflor_server.protocol import broadcast_upserted

    broadcast_upserted(
        obj,
        was_hidden=obj.hidden_from_players,
        controllers=controllers,
        shaper=shaper,
    )


def _refresh_fog(table):
    from taflor_server.fog import refresh_fogged

    refresh_fogged(table)


def _lock_tables(objects):
    """Take the fog lock of the tables of ``objects`` (a queryset of
    objects, or table pks), in pk order, before any row lock (``fog.lock``)."""
    from taflor_server import fog

    if hasattr(objects, "values_list"):
        objects = objects.values_list("table_id", flat=True)
    for table in Table.objects.filter(pk__in=set(objects)).order_by("pk"):
        fog.lock(table)


def _refresh_fogged(objects):
    """Bring ``fogged`` of ``objects`` up to date (after their source or its
    owners changed) and tell the players what went into or out of the fog.
    Their tables' fog locks are held (``_lock_tables``)."""
    from taflor_server import fog

    by_table = {}
    for obj in objects:
        by_table.setdefault(obj.table_id, []).append(obj)
    for group in by_table.values():
        table = group[0].table
        changes = fog.refresh_fogged(table, fog.area_of(*group))
        for obj in group:
            obj.fogged = changes.get(obj.pk, obj.fogged)
        operations.broadcast_fog_changes(table, changes)
