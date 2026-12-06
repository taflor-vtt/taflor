"""The public server API (SPEC §9.4): what hosts and server extensions call.

Only names exported here are public; everything else in ``taflor_server`` is
private. This first part covers what hosts need to keep tables in step with
their records (``sync_source``, ``source_removed``, ``object_changed``), to
serialise with the core (``table_lock``), to copy tables between games
(``clone_table``) and to show a table without a socket (``snapshot``). Hosts
also show rolls from outside (``broadcast_roll``, and ``roll_log_entry`` for
the rolls they log themselves) and a showcase on every
table of a game (``show``), ask who sits at which table (``people``,
``tables_with_people``), find room for new objects (``place_free``) and
store files with the core's rollback rules (``save_file`` inside
``remove_files_on_error``).

Changes reach the connected clients after the transaction commits, in the
object shape of protocol version 2 (SPEC §6.5). What the host adds to that
shape is cached (``shaping``); the functions here forget what they change.
"""

import copy
import posixpath

from django.core.files.base import ContentFile
from django.db import connection, transaction

from taflor_server import dice, docs, placement, presence, protocol, shaping
from taflor_server.host import ROLE_GM, SourceRef, get_host
from taflor_server.models import Table, TableObject
from taflor_server.uploads import remove_files_on_error, save_file

__all__ = [
    "SourceRef",
    "broadcast_roll",
    "clone_table",
    "docs",
    "members_changed",
    "object_changed",
    "people",
    "place_free",
    "shape_objects",
    "show",
    "snapshot",
    "source_removed",
    "sync_source",
    "remove_files_on_error",
    "roll_log_entry",
    "save_file",
    "table_lock",
    "tables_with_people",
]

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


def sync_source(ref, values):
    """Write ``values`` (``{key: value}``) of the source ``ref`` into the
    ``data`` of every token that links it; a None value removes the key.

    Hosts call it when a source's mirrored keys change (health, conditions).
    Tokens whose data already match are left alone. The tokens are locked in
    pk order, so concurrent syncs of one token keep each other's writes.
    Returns the changed tokens; clients get them after the commit.
    """
    if not values:
        return []
    changed = []
    with transaction.atomic():
        _forget_source(ref)
        tokens = (
            TableObject.objects.with_source(ref)
            .select_for_update(of=("self",))
            .select_related("table")
            .order_by("pk")
        )
        for token in tokens:
            data = token.data if isinstance(token.data, dict) else {}
            merged = {**data, **values}
            merged = {
                key: value
                for key, value in merged.items()
                if not (value is None and key in values)
            }
            if merged == data:
                continue
            token.data = merged
            token.save(update_fields=["data", "modified_at"])
            changed.append(token)
        _publish(changed)
    return changed


def source_removed(ref):
    """The source ``ref`` is gone: its tokens lose the link and keep their
    last data. Returns the changed tokens."""
    changed = []
    with transaction.atomic():
        _forget_source(ref)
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
        _publish(changed)
    return changed


def object_changed(obj):
    """Send ``obj`` to its table again after something the host shows of it
    changed (``TableHost.extend_object``, a source's name or picture)."""
    shaping.forget_object(obj)
    _publish([obj])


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
    """
    with remove_files_on_error(), transaction.atomic():
        clone = Table.objects.create(
            game=to_game,
            name=name or table.name,
            background_color=table.background_color,
            settings=copy.deepcopy(table.settings),
            start_view=copy.deepcopy(table.start_view),
        )
        if table.cloth_image:
            # The upload path needs the copy's pk.
            _copy_file(table.cloth_image, clone.cloth_image)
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
                source=copy.deepcopy(source),
                created_by=created_by,
            )
            if original.file:
                _copy_file(original.file, obj.file)
            obj.save()
            if object_map is not None:
                object_map[original.pk] = obj
        _refresh_fog(clone)
    return clone


def shape_objects(table, objects, for_gm, host=None):
    """The wire shapes (protocol v2, SPEC §6.5) of ``objects`` of ``table``
    for a GM (``for_gm``) or a player.

    Each distinct source is resolved once (and cached, ``shaping``): its
    record gives ``owner`` and, for an object without a file, ``url``. A
    source its provider no longer knows leaves both empty. ``meta`` comes
    from ``host.extend_object``.
    """
    shaper = shaping.Shaper(table, host)
    return [shaper.shape(obj, for_gm) for obj in objects]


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
    from the players like the live message."""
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
    if record:
        dice.record_roll(table, user, actor, result, message, token=token)
    dice.broadcast_roll(table, message, token=token)
    return message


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
    for table in Table.objects.filter(game=game):
        protocol.set_showcase(table, showcase)


def people(table):
    """Who is at ``table`` now: one entry per person (``key``, ``user_id``,
    ``name``, ``role``, ``color``, ``rtt``, ``count`` of sockets), GM first."""
    return presence.current(table)


def tables_with_people(game):
    """The ids of ``game``'s tables someone is at now."""
    return presence.tables_with_people(
        Table.objects.filter(game=game).values_list("pk", flat=True)
    )


def place_free(table, x, y, width, height, layers=None):
    """A free ``(x, y)`` for a new object of ``width`` × ``height`` near x/y,
    clear of ``table``'s objects (on ``layers``, all by default). Call it
    inside the transaction that creates the object: it locks the table, so
    concurrent placements never overlap."""
    return placement.place_free(table, x, y, width, height, layers=layers)


def _forget_source(ref):
    """Forget the cached record of ``ref`` at every table that links it."""
    table_ids = TableObject.objects.with_source(ref).values_list("table_id", flat=True)
    shaping.forget_source(table_ids, ref)


def _copy_file(source, target):
    """Store a copy of ``source``'s file in ``target`` (the row is saved later)."""
    with source.open("rb") as file:
        save_file(
            target,
            posixpath.basename(source.name),
            ContentFile(file.read()),
            save=False,
        )


def _publish(objects):
    """Send ``objects`` to their tables once the transaction commits."""
    if not objects:
        return
    objects = list(objects)

    def send():
        for obj in objects:
            _broadcast_upserted(obj)

    transaction.on_commit(send)


def _broadcast_upserted(obj):
    # Players get no object.deleted: what is hidden from them stays hidden.
    # Imported here: protocol imports this module's neighbours.
    from taflor_server.protocol import broadcast_upserted

    broadcast_upserted(obj, was_hidden=obj.hidden_from_players)


def _refresh_fog(table):
    from taflor_server.fog import refresh_fogged

    refresh_fogged(table)
