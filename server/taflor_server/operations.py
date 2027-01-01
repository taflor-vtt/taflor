"""The game master's changes to a table, shared by the socket, the views and the MCP.

Every function validates its input with the cleaning functions of the table
protocol, saves and broadcasts the change to the open table sockets, so an
open table updates live whoever made the change. They are synchronous; call
them from a request, a sync consumer or the MCP (see "Transactions").

The caller decides who acts: these functions act as the game master
``user`` of ``table`` and check no role. Check it first with
``require_gm(table, user)`` (the socket fixes the role at connect).

Transactions: the broadcasts and the deletion of files wait until the
transaction commits (``after_commit``), so open tables never show a change
that is rolled back. Callers that run an operation inside their own
transaction wrap it in ``uploads.remove_files_on_error()`` (outside
``transaction.atomic()``), so the files an operation stored are removed
again when the transaction fails later. Outside a transaction (the socket,
the views) everything happens at once.

Errors: ``ProtocolError`` for invalid input (its message is translated and
meant for the user), ``UploadError`` for unusable files, ``ValidationError``
for an invalid table name.

- ``create_table(game, name, user=None)``: a new table of ``game``; the
  host lays out its starting content (``TableHost.table_created``).
- ``update_table(table, patch)``: name, cloth, battlemap defaults, start view
  and the other ``table.update`` settings (``table_settings``).
- ``get_object(table, object_id)``: one object of the table.
- ``create_object(table, user, kind, values)``: an ``object.create`` message
  without its ``type``: a note, token (from a ``source`` reference of the
  host's token source providers), map, measure, prop, path, marker, GM
  info or die, centred on ``x``/``y`` where the kind is (tokens, props, GM
  info, dice), on top of everything unless ``z`` is given.
- ``create_file_object(table, user, content, content_type, x, y, ...)``: an
  image, map, audio or video object from an uploaded file or bytes, centred on
  ``x``/``y`` (``TableUploadView``); the MCP adds size, layer, lock and grid.
  With ``keep`` a library keeps it in the same transaction.
- ``update_object(table, object_id, patch)``: an ``object.update`` patch
  (a linked token's mirrored keys go through its provider,
  ``TokenSourceProvider.apply_token_patch``); tokens on a changed battlemap
  move with it.
- ``change_die(table, object_id, value)``: a die set to ``value``, or rolled
  with ``roll=True`` (``die.set``, ``die.roll``).
- ``delete_object(table, obj)``: the object, its file and its place in combat.
- ``reset_fog(table, obj)``: a battlemap's fog of war explored afresh.
- ``remove_battlemap(table, obj)``: a battlemap made a plain image again.

Data keys: the host's data-key policies (SPEC §5.3) decide which keys of
``data`` a client writes: ``as_gm=False`` (a player) drops the GM's keys,
and nobody writes the server's (``protocol.apply_data_policies``).

Fog of war (``fog.py``): creating or moving a player's token
reveals the fog under it (``reveal_for_token``, after the commit), and a map
whose fog is switched on or whose range grows reveals around the tokens on
it. Every change keeps ``TableObject.fogged`` up to date for the objects it
touched and tells the players about those that went into or came out of the
fog (``broadcast_fog_changes``). Objects made outside these functions go
through ``settle_new_objects``. Each of these transactions takes the table's
fog lock (``fog.lock``) first, so they happen one after the other per table.

The socket passes its players' rules through the ``fields``, ``check`` and
``include_hidden`` arguments of ``create_object`` and ``update_object``;
leave them at their defaults for the game master.
"""

import contextvars
import copy
import functools
import re
import uuid

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max, Min, prefetch_related_objects
from django.utils.translation import gettext as _

from taflor_server import (
    capabilities,
    combat,
    conf,
    dice,
    fog,
    hooks,
    placement,
    plugin_kinds,
    props,
    protocol,
    shaping,
    table_settings,
)
from taflor_server.host import SourceRef, get_host
from taflor_server.models import Combatant, Table, TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.table_settings import default_grid
from taflor_server.uploads import (
    MEDIA_EXTENSIONS,
    UPLOAD_TOO_LARGE,
    UploadError,
    image_size,
    media_matches_type,
    prepare_image,
    remove_files_on_error,
    save_file,
)

# The side of a token in world px where no grid gives its cells.
TOKEN_SIZE = 64
# Uploaded images are shown at most this many px on their longest side.
MAX_IMAGE_SIDE = 1024
# The size audio and video players start with.
# The fields ``create_file_object`` takes besides the file's own.
FILE_FIELDS = ("width", "height", "rotation", "layer", "locked", "data")
DEFAULT_SIZES = {
    TableObject.KIND_VIDEO: (480, 270),
    TableObject.KIND_AUDIO: (320, 112),
}


class KeepRefused(ProtocolError):
    """A library's ``keep_as`` refuses to keep an object (§6.9, §8.6): the
    text for the GM, a code of §6.3 (``payload.invalid`` unless given) and
    the HTTP status of the answer (400 unless given)."""

    def __init__(self, message="", code=protocol.PAYLOAD_INVALID, status=400):
        super().__init__(message, code=code)
        self.status = status


class AlreadyKept(KeepRefused):
    """``keep_as`` finds the object kept already: ``kept`` is what it kept
    before, shaped like ``keep_as``'s answer (``name`` and ``url`` let the
    client name and link it). Answered with 409 ``keep.already``."""

    def __init__(self, kept, message=""):
        name = kept.get("name") if isinstance(kept, dict) else None
        if not message:
            message = (
                _('This is kept already as "%(name)s".') % {"name": name}
                if isinstance(name, str) and name
                else _("This is kept already.")
            )
        super().__init__(message, code=protocol.KEEP_ALREADY, status=409)
        self.kept = kept if isinstance(kept, dict) else {}


def after_commit(func, *args, **kwargs):
    """Call ``func`` once the current transaction commits; at once without one."""
    transaction.on_commit(functools.partial(func, *args, **kwargs))


def require_gm(table, user):
    """Raise ``PermissionDenied`` unless ``user`` is the table's game master."""
    from taflor_server import archived

    if archived.role_at(table, user) != Table.ROLE_GM:
        raise PermissionDenied


def create_table(game, name, user=None):
    """A new table of ``game``; the host's ``table_created`` lays out its
    starting content in the same transaction."""
    with remove_files_on_error(), transaction.atomic():
        table = Table(game=game, name=name)
        table.full_clean()
        table.save()
        get_host().table_created(table, user)
    return table


def update_table(table, patch):
    """Apply a ``table.update`` patch and tell everyone; return the saved table."""
    with transaction.atomic():
        table = Table.objects.select_for_update().get(pk=table.pk)
        cleaned = table_settings.clean_table_patch(table, patch)
        table_settings.apply_table_patch(table, cleaned)
    after_commit(table_settings.broadcast_table, table)
    return table


def get_object(table, object_id, queryset=None, include_hidden=True):
    """The object ``object_id`` (a UUID or its text) of ``table``.

    Without ``include_hidden`` an object hidden from players (hidden or in
    unexplored fog) is unknown, as for players.
    """
    try:
        object_id = uuid.UUID(str(object_id))
    except ValueError:
        raise protocol.unknown_object() from None
    queryset = queryset if queryset is not None else TableObject.objects.all()
    queryset = queryset.filter(table=table, pk=object_id)
    if not include_hidden:
        queryset = queryset.visible_to_players()
    obj = queryset.select_related("table").first()
    if obj is None:
        raise protocol.unknown_object()
    return obj


def marker_patch(patch):
    """A new marker: never linked to a token source, its group and style
    checked, its box valid for its group (``protocol.marker_box``). Its
    colour is the creator's, set by the caller (``check``)."""
    if patch.get(protocol.SOURCE_FIELD) is not None:
        raise ProtocolError(_("markers cannot link to token sources"))
    patch["data"] = protocol.marker_data({}, patch.get("data", {}))
    defaults = {
        "x": 0,
        "y": 0,
        "rotation": 0,
        **protocol.CREATE_DEFAULTS[TableObject.KIND_MARKER],
    }
    return protocol.marker_box(defaults, patch, patch["data"]["group"])


def gminfo_patch(patch):
    """New GM info: hidden whatever the patch says, on the objects layer,
    without controllers or token sources, its data checked and completed
    (``protocol.gminfo_data``) and its box ``GMINFO_SIZE`` square, centred on
    ``x``/``y`` (its anchor)."""
    if patch.get(protocol.SOURCE_FIELD) is not None:
        raise ProtocolError(_("GM info cannot link to token sources"))
    check_gminfo_fields(patch)
    patch["hidden"] = True
    patch["data"] = protocol.gminfo_data(None, patch.get("data", {}))
    size = protocol.GMINFO_SIZE
    x, y = patch.get("x", 0.0), patch.get("y", 0.0)
    patch.update(
        x=protocol.clamp(round(x - size / 2, 2)),
        y=protocol.clamp(round(y - size / 2, 2)),
        width=size,
        height=size,
        rotation=0,
    )
    return patch


def die_patch(patch, skin):
    """A new die: never linked to a token source, its data checked and
    completed in ``skin``, its creator's dice skin (``protocol.die_data``),
    centred on ``x``/``y`` (the drop point) at ``protocol.DIE_SIZE`` unless
    the patch names a size."""
    if patch.get(protocol.SOURCE_FIELD) is not None:
        raise ProtocolError(_("dice cannot link to token sources"))
    patch["data"] = protocol.die_data(None, patch.get("data", {}), default_skin=skin)
    width = patch.get("width", patch.get("height", protocol.DIE_SIZE))
    height = patch.get("height", width)
    x, y = patch.get("x", 0.0), patch.get("y", 0.0)
    patch.update(
        x=protocol.clamp(round(x - width / 2, 2)),
        y=protocol.clamp(round(y - height / 2, 2)),
        width=width,
        height=height,
    )
    return patch


def check_gminfo_fields(patch):
    """Refuse what GM info can't be: on another layer than the objects layer,
    or controlled by anyone. ``hidden: false`` is refused by updates only
    (``clean_object_patch``); a new one is hidden anyway."""
    if patch.get("layer", TableObject.LAYER_OBJECTS) != TableObject.LAYER_OBJECTS:
        raise ProtocolError(_("GM info lies on the objects layer"))
    if patch.get("controlled_by"):
        raise ProtocolError(_("GM info has no controllers"))
    patch.pop("controlled_by", None)


def next_z(table):
    """The ``z`` that puts a new object on top of everything."""
    top = table.tableobject_set.aggregate(top=Max("z"))["top"]
    return 0 if top is None else top + 1


def source_data(table, record):
    """The ``data`` a new token of ``record``'s source starts with: the
    provider's ``initial_data(table, ref)`` when it has one (built only
    here, at creation), else ``record.data``. A copy, the caller's to
    change. ``ProtocolError`` when the provider no longer knows the
    source."""
    provider = get_host().token_provider(table, record.ref.provider)
    initial_data = getattr(provider, "initial_data", None)
    try:
        data = initial_data(table, record.ref) if initial_data else record.data
    except LookupError:
        # A source gone since its record was cached: as ``resolve_source``.
        raise ProtocolError(_("unknown token source")) from None
    return copy.deepcopy(dict(data or {}))


def create_object(
    table,
    user,
    kind,
    values,
    *,
    fields=protocol.CREATE_FIELDS,
    check=None,
    die_skin=None,
    as_gm=True,
    as_server=False,
):
    """Create an object of ``kind`` from ``values`` and broadcast it.

    ``values`` are the fields of an ``object.create`` message (without
    ``type``, ``kind`` and ``request``), cleaned to ``fields``. ``check``,
    called with the completed values inside the transaction, may refuse
    them or add ``controlled_by``. ``die_skin`` is the skin a new die gets
    unless ``values`` name one; without it, ``user``'s dice skin is read.
    ``as_gm=False`` creates it as a player (the data-key policies).
    ``as_server=True`` is the host's own call through ``api``: it may write
    the data keys only the server writes. The socket never sets it.
    Returns the saved object.
    """
    patch = _clean_new(table, kind, values, fields, as_gm, as_server)
    with transaction.atomic():
        fog.lock(table)
        patch = _complete_new(table, user, kind, patch, die_skin)
        if check is not None:
            check(patch)
        if "z" not in patch:
            patch["z"] = next_z(table)
        obj, related = _new_object(table, user, kind, patch)
        # Saved through apply_patch, which also bounds the size of data.
        protocol.apply_patch(obj, related)
        settle_new_objects(table, [obj])
    _announce_new([obj])
    return obj


def create_objects(
    table, user, kind, values_list, *, as_gm=True, records=None, as_server=False
):
    """Create objects of ``kind`` from ``values_list`` at once and broadcast
    them; the saved objects, in that order.

    The same as ``create_object`` for each of ``values_list``, in one
    transaction with one insert: ``z`` goes up from the top in their order,
    the fog is settled once for all of them, and each is broadcast (and
    reveals fog, a player's token) once committed. A token's source is
    resolved once for all of them; ``records`` (``{SourceRef:
    SourceRecord}``) holds those resolved already and gets the new ones.
    For many copies of one token, such as a library entry placed 99 times.
    """
    return create_many(
        table,
        user,
        [(kind, values) for values in values_list],
        as_gm=as_gm,
        records=records,
        as_server=as_server,
    )


class NewObjects:
    """What a batch of new objects of one table reads once: the host's
    members (``controlled_by``), the table's battlemaps (a token's size and
    snap), the sources (``records``) and the creator's dice skin. The
    batch's own maps don't size its tokens: they are saved last."""

    def __init__(self, table, user, records=None):
        self.table = table
        self.user = user
        self.records = {} if records is None else records
        self._participants = None
        self._maps = None
        self._die_skin = None

    def participants(self, table):
        if self._participants is None:
            self._participants = protocol.participant_ids(table)
        return self._participants

    @property
    def maps(self):
        if self._maps is None:
            self._maps = protocol._battlemaps(self.table)
        return self._maps

    def die_skin(self):
        if self._die_skin is None:
            self._die_skin = dice.die_skin(self.user)
        return self._die_skin


def create_many(table, user, items, *, as_gm=True, records=None, as_server=False):
    """Create the objects ``items`` (``[(kind, values), ...]``, values as for
    ``create_object``) in one transaction and broadcast them; the saved
    objects, in that order. All or nothing: a ``ProtocolError`` names the
    failing item's place in ``items`` as ``error.index``.

    Each item is checked as ``create_object`` checks it. What every item
    reads (members, battlemaps, sources, the dice skin) is read once
    (``NewObjects``), the objects go in with one insert and their
    controllers with one more, the fog is settled once, and they are
    broadcast once committed with one ``Shaper`` (``_announce_new``)."""
    batch = NewObjects(table, user, records)
    patches = []
    for index, (kind, values) in enumerate(items):
        with _item(index):
            patches.append(
                _clean_new(
                    table,
                    kind,
                    values,
                    protocol.CREATE_FIELDS,
                    as_gm,
                    as_server,
                    participants=batch.participants,
                )
            )
    objects = []
    if not patches:
        return objects
    with transaction.atomic():
        fog.lock(table)
        top = next_z(table)
        controllers = []
        for index, ((kind, _values), patch) in enumerate(
            zip(items, patches, strict=True)
        ):
            with _item(index):
                patch = _complete_new(
                    table,
                    user,
                    kind,
                    patch,
                    batch.die_skin() if kind == TableObject.KIND_DIE else None,
                    batch.records,
                    maps=batch.maps,
                )
                patch.setdefault("z", top)
                # As create_object one by one: the next goes above this one.
                top = max(top, patch["z"] + 1)
                obj, related = _new_object(table, user, kind, patch)
                controlled_by = protocol.set_fields(obj, related)
            controllers.extend((obj, user_id) for user_id in controlled_by or ())
            objects.append(obj)
        TableObject.objects.bulk_create(objects)
        hooks.objects_created(objects)
        Controller = TableObject.controlled_by.through
        Controller.objects.bulk_create(
            Controller(tableobject_id=obj.pk, user_id=user_id)
            for obj, user_id in controllers
        )
        # One query for their controllers, which every shape reads.
        prefetch_related_objects(objects, "controlled_by")
        settle_new_objects(table, objects)
    _announce_new(objects)
    return objects


class _item:
    """Mark a ``ProtocolError`` with the place of the item it is about."""

    def __init__(self, index):
        self.index = index

    def __enter__(self):
        return self

    def __exit__(self, kind, error, traceback):
        if isinstance(error, ProtocolError) and not hasattr(error, "index"):
            error.index = self.index
        return False


def _clean_new(table, kind, values, fields, as_gm, as_server=False, participants=None):
    """The cleaned fields of a new object of ``kind``, its data checked
    against the data-key policies."""
    if not protocol.kind_creatable(kind):
        raise ProtocolError(_("unknown kind"), code=protocol.KIND_UNAVAILABLE)
    patch = protocol.clean_patch(
        table,
        values,
        fields,
        gm_fields=protocol.CREATE_FIELDS,
        participants=participants,
    )
    source = patch.get(protocol.SOURCE_FIELD)
    if source is not None and kind != TableObject.KIND_TOKEN:
        raise ProtocolError(_("only tokens link a token source"))
    protocol.apply_data_policies(table, kind, source, patch, as_gm, as_server=as_server)
    spec = protocol.kind_spec(kind)
    if spec is not None:
        patch = plugin_kinds.clean_new(spec, patch)
    return patch


def _complete_new(table, user, kind, patch, die_skin, records=None, maps=None):
    """``patch`` completed for its kind (a token from its source, a die
    with its skin, …); inside the transaction, under the fog lock.
    ``maps``: the table's battlemaps, read already (``NewObjects``)."""
    if kind == TableObject.KIND_TOKEN:
        patch = token_patch(table, patch, records, maps)
    if kind == TableObject.KIND_MEASURE:
        patch = measure_patch(patch)
    if kind == TableObject.KIND_PROP:
        patch = prop_patch(table, patch)
    if kind == TableObject.KIND_PATH:
        patch["data"] = protocol.path_data({}, patch.get("data", {}))
    if kind == TableObject.KIND_NOTE and "data" in patch:
        patch["data"] = protocol.note_data(patch["data"])
    if kind == TableObject.KIND_MARKER:
        patch = marker_patch(patch)
    if kind == TableObject.KIND_GMINFO:
        patch = gminfo_patch(patch)
    if kind == TableObject.KIND_DIE:
        patch = die_patch(patch, die_skin or dice.die_skin(user))
    spec = protocol.kind_spec(kind)
    if spec is not None:
        patch = plugin_kinds.complete_new(table, spec, patch, maps)
    return patch


def _new_object(table, user, kind, patch):
    """An unsaved object of ``kind`` from a completed ``patch`` (with ``z``),
    and what is left to set through ``protocol.apply_patch`` or
    ``protocol.set_fields``: its data (bounded in size there) and
    ``controlled_by``."""
    related = {"data": patch.pop("data", {})}
    if "controlled_by" in patch:
        related["controlled_by"] = patch.pop("controlled_by")
    obj = TableObject(
        table=table,
        kind=kind,
        created_by=user,
        **{**protocol.CREATE_DEFAULTS.get(kind, {}), **patch},
    )
    if kind == TableObject.KIND_PATH:
        grown = grown_path(protocol._box(obj), related["data"])
        if grown is not None:
            box, related["data"] = grown
            for field, value in zip(protocol.TRANSFORM_FIELDS, box, strict=True):
                setattr(obj, field, value)
    return obj, related


def grown_path(box, data):
    """A path's box ``(x, y, width, height, rotation)`` and ``data`` with its
    box grown to cover the curve (``protocol.grown_path_box``), so the fog
    decides by the whole stroke; None when the box covers it already."""
    nodes = data.get("nodes") if isinstance(data, dict) else None
    if not nodes:
        return None
    grown = protocol.grown_path_box(box, nodes, data.get("closed") is True)
    if grown is None:
        return None
    box, nodes = grown
    return box, {**data, "nodes": nodes}


def _announce_new(objects):
    """Once committed: broadcast new objects (one ``object.upserted`` each,
    shaped by one ``Shaper`` of their table), then let a player's token
    among them reveal the fog it stands in."""
    if not objects:
        return
    table = objects[0].table
    shaper = shaping.Shaper(table)
    revealing = [obj for obj in objects if fog.reveals(obj, shaper)]

    def send():
        sending = shaping.Shaper(table)
        for obj in objects:
            protocol.broadcast_upserted(obj, was_hidden=True, shaper=sending)

    after_commit(send)
    for obj in revealing:
        after_commit(reveal_for_token, obj)


def measure_patch(patch):
    """Complete a new measure: checked data on the objects layer."""
    if patch.get("layer", TableObject.LAYER_OBJECTS) != TableObject.LAYER_OBJECTS:
        raise ProtocolError(_("measures lie on the objects layer"))
    patch["data"] = protocol.measure_data({}, patch.get("data", {}))
    return patch


def prop_patch(table, patch):
    """Complete a new prop (GM only): a prop the table offers, centred on x/y.

    The box is square, ``size`` metres on the grid under the drop point
    (see ``props.box_size``) unless the message names a size; the name
    is the prop's.
    """
    data = props.prop_data(table, {}, patch.get("data", {}))
    prop = props.available_prop(table, data.get("prop"))
    x, y = patch.get("x", 0.0), patch.get("y", 0.0)
    if "width" not in patch and "height" not in patch:
        patch["width"] = patch["height"] = props.box_size(table, prop, x, y)
    width = patch.get("width", patch.get("height"))
    height = patch.get("height", width)
    patch["width"], patch["height"] = width, height
    patch["x"], patch["y"] = x - width / 2, y - height / 2
    patch.setdefault("name", prop.name)
    patch["data"] = data
    return patch


def token_patch(table, patch, records=None, maps=None):
    """Fill a token from its source and centre it on x/y.

    The client sends the drop point. The token takes the cell size of the
    topmost gridded map under that point (else ``TOKEN_SIZE``) times the
    source's footprint in cells, unless the message names a size itself.
    Other fields of the message win over the source's record (name), but
    the keys the source mirrors (``SourceRecord.mirrored_keys``) are always
    the source's: a pasted copy or an undone delete of an older state shows
    the source as it is now. ``records`` (``{SourceRef: SourceRecord}``)
    holds the sources resolved already and gets this one, ``maps`` the
    table's battlemaps if read already.
    """
    defaults = {}
    record_data = {}
    mirrored = ()
    across, down = 1, 1
    source = patch.get(protocol.SOURCE_FIELD)
    if source is not None:
        record = resolve_source(table, SourceRef.from_dict(source), records)
        defaults["name"] = record.name[: TableObject._meta.get_field("name").max_length]
        record_data = source_data(table, record)
        mirrored = tuple(record.mirrored_keys)
        across, down = (max(1, int(side)) for side in record.footprint)
    x, y = patch.get("x", 0.0), patch.get("y", 0.0)
    snapped = None
    if "width" not in patch and "height" not in patch:
        cell = protocol.grid_cell_at(table, x, y, maps)
        patch["width"] = (cell or TOKEN_SIZE) * across
        patch["height"] = (cell or TOKEN_SIZE) * down
        if cell and max(across, down) > 1:
            # The client snaps a drop into one cell; a bigger token lines up
            # with the grid lines instead, as a moved one does.
            snapped = protocol.snap_drop(
                table, x, y, patch["width"], patch["height"], maps=maps
            )
    width = patch.get("width", TOKEN_SIZE * across)
    height = patch.get("height", TOKEN_SIZE * down)
    data = {**record_data, **patch.pop("data", {})}
    for key in mirrored:
        if key in record_data:
            data[key] = record_data[key]
        else:
            data.pop(key, None)
    patch = {**defaults, **patch, "data": data}
    patch["x"], patch["y"] = snapped or (x - width / 2, y - height / 2)
    return patch


def resolve_source(table, ref, records=None):
    """The host's ``SourceRecord`` of ``ref`` at ``table``, from ``records``
    (``{SourceRef: SourceRecord}``) when it holds it, else resolved and kept
    there. ``ProtocolError`` for a source the host doesn't know."""
    if records is not None and ref in records:
        return records[ref]
    try:
        record = get_host().resolve(table, ref)
    except LookupError:
        raise ProtocolError(_("unknown token source")) from None
    if records is not None:
        records[ref] = record
    return record


def max_upload_bytes():
    return conf.setting("TABLE_MAX_UPLOAD_MB") * 1024 * 1024


def _check_size(content):
    """``UploadError`` for a file above the upload limit."""
    if content.size > max_upload_bytes():
        raise UploadError(
            _("The file is larger than %(size)s MB.")
            % {"size": conf.setting("TABLE_MAX_UPLOAD_MB")},
            code=UPLOAD_TOO_LARGE,
        )


def create_file_object(
    table,
    user,
    content,
    content_type,
    x,
    y,
    name="",
    kind=None,
    hidden=False,
    fields=None,
    keep=None,
    as_server=False,
):
    """Create an image, map, audio or video object from a file and broadcast it.

    ``content`` is a file (an upload, a ``ContentFile``) or bytes, checked
    like an upload: images go through ``prepare_image`` and are shown at
    most ``MAX_IMAGE_SIDE`` px, media must match ``content_type``. An image
    becomes a map with ``kind="map"``: on the map layer, with the table's
    default grid. ``fields`` are more of the object's ``FILE_FIELDS``,
    cleaned like an ``object.update``: ``width``/``height`` replace the size
    (``rotation`` turns the object),
    ``layer`` and ``locked`` the kind's, and ``data`` is merged over the
    kind's data (a map's grid, media playback). Without ``as_server`` its
    keys are checked against the data-key policies like a GM's patch;
    ``as_server`` is the host's own call through ``api``, whose data is
    the host's (a ``FileCreator``'s keys) and stays unchecked as in 0.6.0.
    The object is centred on
    ``x``/``y`` and put on top. The stored name never comes from the caller,
    so the file is always served with the type that was checked here.

    ``keep`` is ``(provider, kind)``: the library ``provider`` keeps the new
    object as its ``kind`` (``LibraryProvider.keep_as``, under the object's
    name) in the same transaction, and ``obj.kept`` is what it kept. A
    refusal (``KeepRefused``, or ``keep_as`` returning None) leaves neither
    the object nor its file. The caller checks that the kind takes the
    object's kind (``keep_kinds``).
    """
    if isinstance(content, bytes):
        content = ContentFile(content)
    _check_size(content)
    position = protocol.clean_patch(table, {"x": x, "y": y}, ("x", "y"))
    x, y = position["x"], position["y"]
    content_type = (content_type or "").split(";")[0].strip().lower()
    if kind not in (None, TableObject.KIND_IMAGE, TableObject.KIND_MAP):
        raise ProtocolError(_("unknown kind"), code=protocol.KIND_UNAVAILABLE)
    extra = protocol.clean_patch(table, fields or {}, FILE_FIELDS)
    fields = {}
    if content_type.startswith("image/"):
        extension, width, height, content = prepare_image(content)
        scale = min(1, MAX_IMAGE_SIDE / max(width, height, 1))
        width, height = width * scale, height * scale
        if kind == TableObject.KIND_MAP:
            fields = {
                "layer": TableObject.LAYER_MAP,
                "data": {"grid": default_grid(table)},
            }
        kind = kind or TableObject.KIND_IMAGE
    elif kind is not None:
        raise UploadError(_("Only images can be maps."))
    elif content_type in MEDIA_EXTENSIONS:
        if not media_matches_type(content, content_type):
            raise UploadError(_("The file content does not match its type."))
        kind = f"media:{content_type.split('/')[0]}"
        extension = MEDIA_EXTENSIONS[content_type]
        width, height = DEFAULT_SIZES[kind]
        fields = {"data": {"playback": protocol.default_playback()}}
    else:
        raise UploadError(_("Only images, videos and audio files are allowed."))

    if not as_server:
        # The caller's data as a GM's patch; the kind's own above stays.
        protocol.apply_data_policies(table, kind, None, extra, True)
    elif isinstance(extra.get("data"), dict) and "ext" in extra["data"]:
        protocol.check_ext_parts(protocol.clean_ext(extra["data"]["ext"]))
    data = {**fields.pop("data", {}), **extra.pop("data", {})}
    width = extra.pop("width", width)
    height = extra.pop("height", height)
    with remove_files_on_error(), transaction.atomic():
        fog.lock(table)
        obj = TableObject(
            table=table,
            kind=kind,
            name=name[: TableObject._meta.get_field("name").max_length],
            x=x - width / 2,
            y=y - height / 2,
            width=width,
            height=height,
            z=next_z(table),
            hidden=hidden,
            created_by=user,
            **{**fields, **extra},
        )
        save_file(obj.file, f"{uuid.uuid4().hex}.{extension}", content, save=False)
        # Saved through apply_patch, which also bounds the size of data.
        protocol.apply_patch(obj, {"data": data})
        settle_new_objects(table, [obj])
        if keep is not None:
            provider, keep_kind = keep
            obj.kept = keep_in_library(table, user, provider, obj, keep_kind, obj.name)
            shaping.forget_object(obj)
    after_commit(protocol.broadcast_upserted, obj, was_hidden=True)
    return obj


class FileBusy(ProtocolError):
    """The object's file can't be replaced now, because its game is being exported."""


#: The kinds whose file ``replace_file`` replaces.
REPLACE_KINDS = (TableObject.KIND_IMAGE, TableObject.KIND_MAP)


def replace_file(table, object_id, content, content_type):
    """Give the image or map ``object_id`` a new version of its file and
    broadcast it. Returns the object.

    ``content`` is a file or bytes, checked like an upload
    (``create_file_object``). Everything else of the object stays: id, place,
    size, data, grid, fog and explored area. Only when the new image has
    another aspect ratio than the old one, the height changes by the ratio's
    change (so a box the GM stretched stays stretched). The width and the top
    left corner stay, from which the grid is measured, so the grid and the
    tokens on the map stay where they are, and so does the explored area: a
    part the new file adds is unexplored. Objects that come out of the fog
    because of it, for example below a map that got shorter, are hidden, so
    the players see nothing new until the GM shows it.

    The old file is removed once the transaction commits. A showcase of the
    image closes (``showcase_guard``). ``UploadError`` for an unusable file,
    ``FileBusy`` while the game is exported (``transfer.export.hold_off``),
    ``ProtocolError`` for another kind or an unknown object.
    """
    from taflor_server.transfer import export

    if isinstance(content, bytes):
        content = ContentFile(content)
    # Before the image is decoded; the kind never changes.
    _check_replaceable(get_object(table, object_id))
    _check_size(content)
    if not str(content_type or "").strip().lower().startswith("image/"):
        raise UploadError(_("Only an image can replace an image."))
    extension, width, height, content = prepare_image(content)
    with remove_files_on_error(), transaction.atomic():
        # First, before the object's row: see fog.lock.
        fog.lock(table)
        try:
            export.hold_off(table.game_id)
        except export.ExportBusy as busy:
            raise FileBusy(str(busy), code=protocol.RATE_LIMITED) from None
        locked = TableObject.objects.select_for_update(of=("self",))
        obj = get_object(table, object_id, locked)
        _check_replaceable(obj)
        before = copy.copy(obj)
        was_hidden = obj.hidden_from_players
        storage, old_name = obj.file.storage, obj.file.name
        old_size = image_size(obj.file) if old_name else None
        box = _box_for_image(obj, old_size, (width, height))
        if box is not None:
            box = clean_object_patch(table, obj, box, protocol.GM_FIELDS)
            if obj.fog_explored:
                mask = fog.Mask.of(obj).on_height(obj, box["height"])
                obj.fog_explored = mask.encode()
            # Not update_object: it would carry the tokens on the map along.
            protocol.set_fields(obj, box)
        save_file(obj.file, f"{uuid.uuid4().hex}.{extension}", content, save=False)
        if old_name:
            # Before the save, whose own callbacks may fail and drop later ones.
            transaction.on_commit(
                functools.partial(_remove_replaced_file, storage, old_name),
                robust=True,
            )
        obj.save()
        changes = refresh_fog(table, before, obj)
        _hide_uncovered(obj, changes)
        after_commit(protocol.broadcast_upserted, obj, was_hidden=was_hidden)
        broadcast_fog_changes(table, changes, told={obj.pk})
    return obj


def _hide_uncovered(obj, changes):
    """Hide the objects that came out of the fog when ``obj`` got a new file
    (``changes`` from ``refresh_fog``). Their callers broadcast them after it,
    so the players never get them. Call inside the transaction."""
    uncovered = [pk for pk, fogged in changes.items() if not fogged]
    if obj.pk in uncovered and not obj.hidden:
        # An image that lies in the fog itself.
        obj.hidden = True
        obj.save(update_fields=["hidden", "modified_at"])
    others = (
        TableObject.objects.select_for_update(of=("self",))
        .filter(pk__in=uncovered, hidden=False)
        .exclude(pk=obj.pk)
        .select_related("table")
        .order_by("pk")
    )
    for other in others:
        other.hidden = True
        # Saved one by one, so the host hears of it (hooks.object_changed).
        other.save(update_fields=["hidden", "modified_at"])


def _check_replaceable(obj):
    if obj.kind not in REPLACE_KINDS:
        raise ProtocolError(_("Only the file of an image or a map can be replaced."))


def _box_for_image(obj, old, new):
    """The patch of ``obj``'s box when its image of ``old`` px gives way to one
    of ``new`` px, or None when both have the same aspect ratio. Two exports of
    one picture in different sizes have it too: each side is rounded to a whole
    pixel. ``old`` is None for a file that doesn't read; then the box counts."""
    tolerance = 1 / min(new)
    if old is None:
        old = (obj.width, obj.height)
    else:
        tolerance = max(tolerance, 1 / min(old))
    change = (new[1] / new[0]) / (old[1] / old[0])
    if abs(change - 1) <= tolerance:
        return None
    height = round(obj.height * change, 2)
    # The centre of the new box, seen from the old one, whose corner stays.
    centre_x, centre_y = protocol._to_world(obj, obj.width / 2, height / 2)
    return {
        "x": round(centre_x - obj.width / 2, 2),
        "y": round(centre_y - height / 2, 2),
        "width": obj.width,
        "height": height,
    }


def _remove_replaced_file(storage, name):
    """Delete a replaced file, unless a row still uses it: a host may have
    given two objects one file."""
    if (
        TableObject.objects.filter(file=name).exists()
        or Table.objects.filter(cloth_image=name).exists()
    ):
        return
    storage.delete(name)


#: Who makes the change ``write_back`` hands to a provider: ``(user id or None, gm)``,
#: ``gm`` true for the game master and the host's own calls. A provider that writes with
#: the user's rights reads it (``token_writer``).
_token_writer = contextvars.ContextVar("token_writer", default=None)


def token_writer():
    """``(user id or None, gm)`` of the change being written back
    (``TokenSourceProvider.apply_token_patch``), or None outside one."""
    return _token_writer.get()


def write_back(obj, patch, *, by=None, as_gm=True):
    """Hand a linked token's data patch to its source's provider
    (``TokenSourceProvider.apply_token_patch``): the mirrored keys the source
    takes go to the source and stay in the patch, the others are dropped.
    Only a patch that changes ``data`` asks the provider, so moves never
    reach the host (P-7). Called inside the update's transaction, with the
    writer (``by``, ``as_gm``) in ``token_writer``."""
    if not obj.source or not patch.get("data"):
        return patch
    provider = get_host().token_provider(obj.table, obj.source.get("provider"))
    if provider is None:
        return patch
    token = _token_writer.set((by, as_gm))
    try:
        return provider.apply_token_patch(obj, patch)
    finally:
        _token_writer.reset(token)


def update_object(
    table,
    object_id,
    patch,
    *,
    fields=protocol.GM_FIELDS,
    check=None,
    include_hidden=True,
    by=None,
    fling=None,
    roll_check=None,
    as_gm=True,
    as_server=False,
    reply_to=None,
):
    """Apply an ``object.update`` patch and broadcast the change.

    ``fields`` are the fields the patch may change, or a function of the
    object returning them (it may refuse the object); ``check(obj, patch)``
    sees the cleaned patch before it is applied. Without ``include_hidden``
    objects hidden from players are unknown and stay where they are. Tokens
    on a battlemap move, turn and scale with it, keeping their cells. A player
    character's token that moves (or shows up) reveals fog, a map whose fog
    is switched on or whose range grows reveals around its tokens, and the
    objects the change moved into or out of the fog are told so. ``by`` is the
    id of the user who made the change, sent along with the object and with
    the tokens it carried. Returns the object and the tokens it carried.

    ``fling`` (from ``protocol.clean_fling``) makes it a toss: only a die or
    3D object, a patch of ``x``, ``y`` and ``rotation`` only
    (``protocol.check_fling``), and the upsert carries ``fling: {ms}``. With
    ``roll`` the die is rolled in the same transaction, after
    ``roll_check(obj)`` allowed it (it refuses the whole toss), like
    ``change_die``: the upsert also carries ``die: {action: "roll", value}``.

    ``as_gm=False`` applies it as a player (the data-key policies), and
    ``as_server=True`` as the host's own call through ``api``, which may
    write the data keys only the server writes. The socket never sets it.
    ``reply_to`` ``(channel name, request)``: that socket's copy of the change
    carries the request.
    """
    die = None
    with transaction.atomic():
        # First, before the object's row: see fog.lock.
        fog.lock(table)
        # Lock only the object row: PostgreSQL refuses FOR UPDATE on the
        # nullable side of the outer joins select_related adds.
        locked = TableObject.objects.select_for_update(of=("self",))
        obj = get_object(table, object_id, locked, include_hidden)
        protocol.check_kind_available(obj.kind)
        allowed = fields(obj) if callable(fields) else fields
        if fling is not None:
            protocol.check_fling(obj, patch, fling)
        patch = clean_object_patch(table, obj, patch, allowed)
        protocol.apply_data_policies(
            table,
            obj.kind,
            obj.source,
            patch,
            as_gm,
            as_server=as_server,
            stored=obj.data,
        )
        spec = protocol.kind_spec(obj.kind)
        if spec is not None:
            patch = plugin_kinds.check_update(table, spec, obj, patch)
            if obj.unfit and "data" in patch:
                # check_update took the data after the change: with the kind's layer, the
                # object fits again and is the kind's own once more (kind_recheck).
                obj.unfit = patch.get("layer", obj.layer) != spec.layer
        if check is not None:
            check(obj, patch)
        patch = write_back(obj, patch, by=by, as_gm=as_gm or as_server)
        if fling is not None and fling["roll"]:
            if roll_check is not None:
                roll_check(obj)
            value = dice.roll_die(protocol.die_sides(obj.data))
            # apply_patch merges it into the stored data.
            patch["data"] = {"value": value}
            die = {"action": protocol.DIE_ROLL, "value": value}
        was_hidden = obj.hidden_from_players
        # apply_patch takes controlled_by out of the patch.
        controllers_changed = "controlled_by" in patch
        # apply_patch replaces data instead of changing it, so the copy
        # keeps the old grid.
        before = copy.copy(obj)
        protocol.apply_patch(obj, patch)
        carried = []
        if protocol.battlemap_changed(before, obj):
            carried = protocol.carry_tokens_on(
                obj, before, include_hidden=include_hidden
            )
        carried_hidden = {token.pk: token.hidden_from_players for token in carried}
        # After the carry, so the tokens stand where they end up.
        reveal_on_map(before, obj)
        changes = refresh_fog(table, before, obj, controllers_changed)
        for token in carried:
            token.fogged = changes.get(token.pk, token.fogged)
    # Of these broadcasts alone: it reads the cache and the lock after the commit.
    sending = shaping.Shaper(table)
    after_commit(
        protocol.broadcast_upserted,
        obj,
        was_hidden=was_hidden,
        shaper=sending,
        by=by,
        die=die,
        fling=None if fling is None else {"ms": fling["ms"]},
        reply_to=reply_to,
    )
    moved = protocol._box(before) != protocol._box(obj)
    if (before.hidden or moved) and fog.reveals(obj):
        # A token that shows up reveals only where it stands.
        after_commit(
            reveal_for_token, obj, None if before.hidden else fog.centre(before)
        )
    if obj.hidden != before.hidden and combat.is_combatant(obj):
        after_commit(combat.broadcast, table, groups=("players",))
    for token in carried:
        after_commit(
            protocol.broadcast_upserted,
            token,
            was_hidden=carried_hidden[token.pk],
            shaper=sending,
            by=by,
        )
    broadcast_fog_changes(table, changes, told={obj.pk, *carried_hidden})
    return obj, carried


def refresh_fog(table, before, obj, controllers_changed=False):
    """Update ``fogged`` after ``obj`` changed from ``before``; return the changes.

    A change of a map-layer object that can move the fog (``fog.changes_fog``)
    refreshes everything on the map before and after it; another object
    that moved or got other controllers (the fog spares controlled objects)
    refreshes itself. ``obj`` gets its new flag in memory; the result is
    ``{pk: fogged}`` as from ``fog.refresh_fogged``.
    """
    if fog.changes_fog(before, obj):
        changes = fog.refresh_fogged(table, fog.area_of(before, obj))
        if obj.layer == TableObject.LAYER_MAP and obj.fogged:
            # Battlemaps are never fogged.
            TableObject.objects.filter(pk=obj.pk).update(fogged=False)
            changes[obj.pk] = False
    elif obj.layer != TableObject.LAYER_MAP and (
        controllers_changed
        or before.layer != obj.layer
        or protocol._box(before) != protocol._box(obj)
    ):
        fogged = fog.is_fogged(table, obj)
        changes = {obj.pk: fogged} if fogged != obj.fogged else {}
        if changes:
            TableObject.objects.filter(pk=obj.pk).update(fogged=fogged)
    else:
        changes = {}
    obj.fogged = changes.get(obj.pk, obj.fogged)
    return changes


def settle_new_objects(table, objects):
    """Fog of war for objects just saved: maps with fog on reveal around the
    player characters' tokens on them, and everything in their area gets its
    ``fogged``. The objects get their flag in memory (their callers broadcast
    them as new); other objects that went into the fog are told so. Call
    inside the transaction that saved them, which took ``fog.lock`` before
    saving anything.
    """
    if not objects:
        return
    # Taken again here in case a caller forgot (it should come first).
    fog.lock(table)
    for obj in objects:
        reveal_on_map(None, obj)
    changes = fog.refresh_fogged(table, fog.area_of(*objects))
    for obj in objects:
        obj.fogged = changes.get(obj.pk, obj.fogged)
    broadcast_fog_changes(table, changes, told={obj.pk for obj in objects})


def broadcast_fog_changes(table, changes, told=()):
    """Once committed, tell everyone about the objects that went into or came
    out of the fog: ``changes`` maps their pk to their new ``fogged``.

    Players get ``object.deleted`` for an object now in fog and
    ``object.upserted`` for one that came out (unless the GM hides it). The
    objects in ``told`` are broadcast by the caller. The players' combat
    tracker follows when a combatant changed.
    """
    pks = [pk for pk in changes if pk not in told]
    if pks:

        def send():
            objects = (
                TableObject.objects.filter(pk__in=pks)
                .select_related("table")
                .prefetch_related("controlled_by")
            )
            sending = shaping.Shaper(table)
            for obj in objects:
                was_hidden = obj.hidden or not changes[obj.pk]
                protocol.broadcast_upserted(obj, was_hidden=was_hidden, shaper=sending)

        after_commit(send)
    if changes and Combatant.objects.filter(token_id__in=list(changes)).exists():
        after_commit(combat.broadcast, table, groups=("players",))


def reveal_on_map(before, obj):
    """Reveal around the tokens on ``obj`` when its fog just became active or
    its range grew (``before``: the map before the change, None for a new
    one); save the mask. Call inside the transaction that saved ``obj``.
    """
    if fog.newly_revealing(before, obj) and fog.reveal_present(obj):
        obj.save(update_fields=["fog_explored"])


def reveal_for_token(token, start=None):
    """Reveal the fog a player's token explored on its way; tell everyone.

    The token now stands at its box; ``start`` is its centre before the
    move (None: it was just placed or shown). On the fog map under its new
    centre (``fog.fog_map_at``) it reveals the capsule from ``start`` to its
    new centre, with the map's reveal range plus half its width as radius;
    only around the new centre when ``start`` was not on that map.

    Call it once the token's change has committed (``after_commit``): in a
    transaction of its own it takes the fog lock and then the map, so it never
    holds the token while waiting for the map, which a map change locks
    before the tokens it carries. Objects in the revealed area come out of
    the fog.
    """
    table = token.table
    end = fog.centre(token)
    maps = protocol._battlemaps(table)
    battlemap = fog.fog_map_at(maps, *end, exclude=token.pk)
    if battlemap is None:
        return
    if (
        start is None
        or protocol.battlemap_at(maps, *start, exclude=token.pk) is not battlemap
    ):
        start = end
    with transaction.atomic():
        fog.lock(table)
        seen = battlemap
        battlemap = (
            TableObject.objects.select_for_update().filter(pk=battlemap.pk).first()
        )
        if battlemap is None or not fog.is_active(battlemap):
            return
        battlemap.table = table
        if protocol._box(battlemap) != protocol._box(seen):
            # A map change committed before the lock carried the token
            # along: its way keeps its place on the map.
            start, end = (fog.carried_point(seen, battlemap, p) for p in (start, end))
        mask = fog.Mask.of(battlemap)
        radius = fog.range_px(battlemap) + token.width / 2
        if not mask.reveal(battlemap, start, end, radius):
            return
        battlemap.fog_explored = mask.encode()
        battlemap.save(update_fields=["fog_explored", "modified_at"])
        after_commit(
            protocol.broadcast_upserted,
            battlemap,
            was_hidden=battlemap.hidden_from_players,
        )
        (sx, sy), (ex, ey) = start, end
        area = (
            min(sx, ex) - radius,
            min(sy, ey) - radius,
            max(sx, ex) + radius,
            max(sy, ey) + radius,
        )
        broadcast_fog_changes(table, fog.refresh_fogged(table, area))


def reset_fog(table, obj):
    """Clear the explored fog of the map ``obj`` and tell everyone; return the map.

    The players' tokens on it reveal around them again at once;
    the objects on it outside that go back into the fog.
    """
    with transaction.atomic():
        fog.lock(table)
        locked = TableObject.objects.select_for_update(of=("self",))
        obj = get_object(table, obj.pk, locked)
        if obj.layer != TableObject.LAYER_MAP:
            raise ProtocolError(_("only battlemaps have fog of war"))
        obj.fog_explored = b""
        fog.reveal_present(obj)
        obj.save(update_fields=["fog_explored", "modified_at"])
        after_commit(
            protocol.broadcast_upserted, obj, was_hidden=obj.hidden_from_players
        )
        broadcast_fog_changes(table, fog.refresh_fogged(table, fog.area_of(obj)))
    return obj


def remove_battlemap(table, obj):
    """Turn the battlemap ``obj`` back into a plain image and tell everyone; return it.

    It leaves the map layer for the objects layer, below everything there, so
    it stays under what lay on it, and loses its grid, its fog settings and
    its explored fog. The tokens on it stay where they are, and the objects
    its fog hid come out of it. ``obj`` is read again under the fog lock.
    """
    with transaction.atomic():
        fog.lock(table)
        locked = TableObject.objects.select_for_update(of=("self",))
        obj = get_object(table, obj.pk, locked)
        if obj.kind not in (TableObject.KIND_IMAGE, TableObject.KIND_MAP):
            raise ProtocolError(_("only images can be battlemaps"))
        data = obj.data if isinstance(obj.data, dict) else {}
        if obj.layer != TableObject.LAYER_MAP and not (
            {"grid", "fog"} & set(data) or obj.fog_explored
        ):
            raise ProtocolError(_("this image is no battlemap"))
        was_hidden = obj.hidden_from_players
        before = copy.copy(obj)
        bottom = (
            table.tableobject_set.filter(layer=TableObject.LAYER_OBJECTS)
            .exclude(pk=obj.pk)
            .aggregate(bottom=Min("z"))["bottom"]
        )
        if bottom is not None and bottom <= obj.z:
            obj.z = max(-protocol.MAX_Z, bottom - 1)
        obj.layer = TableObject.LAYER_OBJECTS
        obj.data = {
            key: value for key, value in data.items() if key not in ("grid", "fog")
        }
        obj.fog_explored = b""
        obj.save()
        changes = refresh_fog(table, before, obj)
    after_commit(protocol.broadcast_upserted, obj, was_hidden=was_hidden)
    broadcast_fog_changes(table, changes, told={obj.pk})
    return obj


def _without_ext(obj, data):
    """``obj``'s stored data without ``ext``, and ``data``: a kind whose whole data goes into
    the patch must not add the plugins' parts, which would be checked as if they were sent."""
    stored = obj.data if isinstance(obj.data, dict) else {}
    return {key: value for key, value in stored.items() if key != "ext"}, data


def clean_object_patch(table, obj, patch, fields):
    """``patch`` for ``obj`` cleaned to ``fields``, its data checked by kind."""
    patch = protocol.clean_patch(table, patch, fields, gm_fields=protocol.GM_FIELDS)
    if obj.kind == TableObject.KIND_MEASURE:
        if patch.get("layer", obj.layer) != TableObject.LAYER_OBJECTS:
            raise ProtocolError(_("measures lie on the objects layer"))
        if "data" in patch:
            patch["data"] = protocol.measure_data(*_without_ext(obj, patch["data"]))
    if obj.kind == TableObject.KIND_PATH and {"width", "height"} & set(patch):
        data = patch.get("data")
        if not (isinstance(data, dict) and "nodes" in data):
            # A new size without nodes: they scale with the box, as the
            # client's resize scales them.
            nodes = obj.data.get("nodes") if isinstance(obj.data, dict) else None
            if nodes:
                scaled = protocol.scaled_path_nodes(
                    nodes,
                    patch.get("width", obj.width) / obj.width,
                    patch.get("height", obj.height) / obj.height,
                )
                patch["data"] = {
                    **(data if isinstance(data, dict) else {}),
                    "nodes": scaled,
                }
    if obj.kind == TableObject.KIND_PATH and "data" in patch:
        patch["data"] = protocol.path_data(*_without_ext(obj, patch["data"]))
    if obj.kind == TableObject.KIND_PATH and {"data", "width", "height"} & set(patch):
        # New nodes or a new size: the box still covers the curve.
        box = tuple(
            patch.get(field, getattr(obj, field)) for field in protocol.TRANSFORM_FIELDS
        )
        grown = grown_path(box, patch.get("data", obj.data))
        if grown is not None:
            box, data = grown
            patch.update(zip(protocol.TRANSFORM_FIELDS[:4], box[:4], strict=True))
            patch["data"] = {**patch.get("data", {}), "nodes": data["nodes"]}
    if obj.kind == TableObject.KIND_PROP and "data" in patch:
        patch["data"] = props.prop_data(table, obj.data, patch["data"])
    if obj.kind == TableObject.KIND_NOTE and "data" in patch:
        patch["data"] = protocol.note_data(patch["data"])
    if obj.kind == TableObject.KIND_MARKER:
        if "data" in patch:
            patch["data"] = protocol.marker_data(obj.data, patch["data"])
        box = {key: getattr(obj, key) for key in protocol.TRANSFORM_FIELDS}
        patch = protocol.marker_box(box, patch, protocol.marker_group(obj.data, patch))
    if obj.kind == TableObject.KIND_GMINFO:
        if patch.get("hidden") is False:
            raise ProtocolError(_("GM info is never shown to players"))
        check_gminfo_fields(patch)
        if "data" in patch:
            patch["data"] = protocol.gminfo_data(obj.data, patch["data"])
        box = {key: getattr(obj, key) for key in protocol.TRANSFORM_FIELDS}
        patch = protocol.fixed_box(box, patch, protocol.GMINFO_SIZE)
    if obj.kind == TableObject.KIND_DIE and "data" in patch:
        patch["data"] = protocol.die_data(obj.data, patch["data"])
    return patch


def change_die(
    table,
    object_id,
    value=None,
    *,
    roll=False,
    check=None,
    include_hidden=True,
    by=None,
):
    """Set the die ``object_id`` to ``value``, or roll it (``roll``): the
    server draws 1 to its sides (``dice.roll_die``). Return the die.

    ``check(obj)`` may refuse the locked die before it changes; without
    ``include_hidden`` a die hidden from players is unknown. Everyone who
    sees the die hears ``object.upserted`` with ``by`` and
    ``die: {action, value}`` (``protocol.DIE_SET`` or ``DIE_ROLL``), so a
    client turns a set die to its face and lets a rolled one tumble. Only the
    die's ``data.value`` changes; there is no ``Roll``, no log entry and no
    exploding.
    """
    with transaction.atomic():
        # Only the die's value changes, never its box or visibility, so no
        # fog lock: the die's row is the one lock this takes.
        locked = TableObject.objects.select_for_update(of=("self",))
        obj = get_object(table, object_id, locked, include_hidden)
        if obj.kind != TableObject.KIND_DIE:
            raise ProtocolError(_("only dice can be set or rolled"))
        if check is not None:
            check(obj)
        sides = protocol.die_sides(obj.data)
        if roll:
            value = dice.roll_die(sides)
        else:
            value = protocol.die_value(value, sides)
        obj.data = {**obj.data, "value": value}
        obj.save(update_fields=["data", "modified_at"])
    action = protocol.DIE_ROLL if roll else protocol.DIE_SET
    after_commit(
        protocol.broadcast_upserted,
        obj,
        was_hidden=obj.hidden_from_players,
        by=by,
        die={"action": action, "value": value},
    )
    return obj


def delete_object(table, obj, reply_to=None):
    """Delete ``obj`` with its file, take it out of combat and tell everyone.

    The objects under a deleted battlemap come out of its fog. ``obj`` is
    read again under the fog lock, so a change committed since it was loaded
    (a map moved or put on another layer) decides what comes out. A plain
    read is enough there (the fog lock serialises those changes); locking
    the row before ``combat.forget_token`` locks the combat would invert
    ``combat.add``'s order (combat, then the token's key share).
    ``reply_to`` as for ``update_object``.
    """
    with transaction.atomic():
        fog.lock(table)
        obj = get_object(table, obj.pk)
        battlemap = obj.layer == TableObject.LAYER_MAP
        object_id, was_hidden = obj.pk, obj.hidden_from_players
        in_combat = combat.forget_token(table, obj)
        obj.delete()
        # Its file goes after the commit (``file_cleanup``).
        after_commit(shaping.forget_object, obj)
        after_commit(
            protocol.broadcast_deleted,
            table,
            object_id,
            was_hidden,
            reply_to=reply_to,
        )
        if in_combat:
            after_commit(combat.broadcast, table)
        if battlemap:
            changes = fog.refresh_fogged(table, fog.area_of(obj))
            broadcast_fog_changes(table, changes)


# -- libraries (SPEC §8.6) ---------------------------------------------------

#: How many objects one library entry may add.
MAX_LIBRARY_OBJECTS = 50
#: How many tokens the GM may place of an entry that offers a ``count``.
MAX_LIBRARY_COUNT = 99
#: Gap between the tokens a library entry places and other tokens: none, so
#: tokens of one grid cell take neighbouring cells.
LIBRARY_TOKEN_MARGIN = 0
#: A numbered token name: the name, a space and a number ("Ghoul 3").
NUMBERED_NAME = re.compile(r"(.+) ([0-9]+)")
#: The fields of an object spec (``host.ObjectSpec``) the core takes.
SPEC_FIELDS = frozenset(
    {
        "kind",
        "name",
        "width",
        "height",
        "data",
        "source",
        "hidden",
        "file",
        "content_type",
    }
)
SPEC_FILE_KINDS = (TableObject.KIND_IMAGE, TableObject.KIND_MAP)


def add_from_library(
    table, user, provider, entry_id, x, y, *, hidden=False, count=None
):
    """Add the library entry ``entry_id`` of ``provider`` near x/y and return
    the new objects (the GM's; call ``require_gm`` first).

    ``provider.add`` gives the object specs, which are created like the GM's
    own: files through the upload checks (``create_file_object``), the rest
    through ``create_object``. Tokens snap to the grid cell under x/y and take
    the free cells around it (``placement.place_free_many`` over the tokens
    layer, no gap), the rest goes where it covers nothing
    (``placement.place_free``). ``hidden`` hides them all. A spec carries
    ``kind`` and optionally ``name``, ``width``, ``height``, ``data``,
    ``source`` (tokens), ``hidden``, and for images and maps ``file`` (bytes
    or a file) with its ``content_type``; the core never fetches a URL.

    ``count`` (1 to ``MAX_LIBRARY_COUNT``) is for an entry that offers one
    (its ``count``, e.g. a scene's foes): its specs must be tokens of one
    source, and the first is placed ``count`` times, numbered after the
    tokens of that source already on the table (``numbered_names``).

    All or nothing: ``ProtocolError``, ``UploadError`` or ``LookupError``
    (an unknown entry) leave the table as it was.
    """
    specs = provider.add(table, user, entry_id, {"x": x, "y": y})
    if not isinstance(specs, list) or len(specs) > MAX_LIBRARY_OBJECTS:
        raise ProtocolError(_("The library entry cannot be added."))
    offered = get_host().table_capabilities(table)
    with remove_files_on_error(), transaction.atomic():
        for spec in specs:
            if not isinstance(spec, dict) or not SPEC_FIELDS.issuperset(spec):
                raise ProtocolError(_("The library entry cannot be added."))
            # Like the GM's own objects: no kind the table's capabilities
            # leave out (dice, paths, GM info).
            kind = spec.get("kind")
            if isinstance(kind, str) and capabilities.missing_for_kind(kind, offered):
                raise ProtocolError(
                    _("this table does not offer this"), code=capabilities.MISSING
                )
        if count is not None:
            specs = _counted_specs(specs, count)
        objects = [None] * len(specs)
        tokens = []
        for index, spec in enumerate(specs):
            hide = bool(hidden or spec.get("hidden"))
            if "file" in spec:
                objects[index] = _create_file_from_spec(table, user, spec, x, y, hide)
            elif spec.get("kind") == TableObject.KIND_TOKEN:
                tokens.append((index, spec, hide))
            else:
                objects[index] = _create_from_spec(table, user, spec, x, y, hide)
        for index, obj in _create_tokens(table, user, tokens, x, y, count is not None):
            objects[index] = obj
    return objects


def _counted_specs(specs, count):
    """``count`` copies of the first of ``specs``, which must all be tokens
    of one source."""
    if (
        isinstance(count, bool)
        or not isinstance(count, int)
        or not 1 <= count <= MAX_LIBRARY_COUNT
    ):
        raise ProtocolError(
            _("Place 1 to %(max)d at a time.") % {"max": MAX_LIBRARY_COUNT}
        )
    if not specs or any(
        spec.get("kind") != TableObject.KIND_TOKEN
        or "file" in spec
        or not spec.get("source")
        or spec.get("source") != specs[0].get("source")
        for spec in specs
    ):
        raise ProtocolError(_("This library entry cannot be placed several times."))
    return [copy.deepcopy(specs[0]) for _number in range(count)]


def _token_values(table, spec, cell, hidden, records):
    """``(values, width, height, name)`` of a library token: its size from
    its source's footprint in grid cells of ``cell`` (the cell under the
    drop point, else ``TOKEN_SIZE``), unless it gives one, and its name (the
    spec's, else its source's). ``records`` as for ``resolve_source``."""
    values = {
        key: spec[key]
        for key in ("name", "width", "height", "data", "source")
        if key in spec
    }
    values["hidden"] = hidden
    name = values.get("name", "")
    if "source" in values:
        try:
            ref = SourceRef.from_dict(values["source"])
        except ValueError:
            raise ProtocolError(_("unknown token source")) from None
        record = resolve_source(table, ref, records)
        name = name or record.name
        across, down = (max(1, int(side)) for side in record.footprint)
        values.setdefault("width", cell * across)
        values.setdefault("height", cell * down)
    defaults = protocol.CREATE_DEFAULTS.get(TableObject.KIND_TOKEN, {})
    width = values.get("width", defaults.get("width", TOKEN_SIZE))
    height = values.get("height", defaults.get("height", TOKEN_SIZE))
    if not all(
        isinstance(side, (int, float)) and not isinstance(side, bool) and side > 0
        for side in (width, height)
    ):
        raise ProtocolError(_("invalid size"))
    return values, width, height, name


def _create_tokens(table, user, tokens, x, y, numbered):
    """Create the library tokens ``[(index, spec, hidden)]`` around x/y:
    ``[(index, object)]``.

    Tokens of one size are placed together: the first on the grid cell
    under x/y (``protocol.drop_grid``) or, when a token takes it, the
    nearest free cell of that grid, the others on the free cells around it.
    Without a snapping battlemap there, side by side around x/y. With ``numbered`` (a counted entry) they
    are named after the tokens of their source on the table. A group is
    created at once (``create_objects``), and each source is resolved once."""
    if not tokens:
        return []
    cell = protocol.grid_cell_at(table, x, y) or TOKEN_SIZE
    records = {}
    groups = {}
    for index, spec, hidden in tokens:
        values, width, height, name = _token_values(table, spec, cell, hidden, records)
        groups.setdefault((width, height), []).append((index, values, name))
    created = []
    dropped = protocol.drop_grid(table, x, y)
    for (width, height), group in groups.items():
        left, top = x - width / 2, y - height / 2
        grid = None
        if dropped is not None:
            # The cell under x/y, and around it only cells of that grid.
            step, snap = dropped
            left, top = snap(left, top, width, height)
            grid = (step, functools.partial(_snapped, snap, width, height))
        # Each group is created before the next is placed, so the next keeps
        # clear of it.
        positions = placement.place_free_many(
            table,
            len(group),
            left,
            top,
            width,
            height,
            layers=(TableObject.LAYER_TOKENS,),
            margin=LIBRARY_TOKEN_MARGIN,
            grid=grid,
        )
        if numbered:
            # Under the table lock ``place_free_many`` took, so two placements
            # at once don't hand out the same numbers.
            _index, first, name = group[0]
            names = numbered_names(
                name,
                len(group),
                TableObject.objects.with_source(SourceRef.from_dict(first["source"]))
                .filter(table=table)
                .values_list("name", flat=True),
            )
            for (_index, values, _name), numbered_name in zip(
                group, names, strict=True
            ):
                values["name"] = numbered_name
        for (_index, values, _name), (spot_left, spot_top) in zip(
            group, positions, strict=True
        ):
            # A token is centred on its x/y (``token_patch``).
            values["x"], values["y"] = spot_left + width / 2, spot_top + height / 2
        objects = create_objects(
            table,
            user,
            TableObject.KIND_TOKEN,
            [values for _index, values, _name in group],
            records=records,
        )
        created.extend(
            (index, obj)
            for (index, _values, _name), obj in zip(group, objects, strict=True)
        )
    return created


def _snapped(snap, width, height, left, top):
    return snap(left, top, width, height)


def numbered_names(name, count, taken):
    """The names of ``count`` new tokens named ``name``, next to the names
    ``taken`` by the tokens of their source already on the table.

    The numbers go on from the highest among ``taken``: with "Ghoul 1" to
    "Ghoul 3" on the table, three more are "Ghoul 4" to "Ghoul 6". One token
    alone keeps the plain name, unless a token has it or a number already: a
    plain "Ghoul" and one more makes "Ghoul" and "Ghoul 1". Tokens on the
    table keep their names. A name too long for its number is cut to make
    room for it (``TableObject.name``'s length).
    """
    max_length = TableObject._meta.get_field("name").max_length
    highest, plain = 0, False
    for other in taken:
        if other == name:
            plain = True
            continue
        number = _number_after(other, name, max_length)
        if number is not None:
            highest = max(highest, number)
    if count == 1 and not plain and not highest:
        return [name[:max_length]]
    return [
        f"{name[: max_length - len(suffix)]}{suffix}"
        for suffix in (
            f" {number}" for number in range(highest + 1, highest + count + 1)
        )
    ]


def _number_after(other, name, max_length):
    """The number of ``other`` when it is ``name`` numbered (``numbered_names``),
    else None. A name cut for its number is the start of ``name``, as long as a
    name can be."""
    match = NUMBERED_NAME.fullmatch(other)
    if match and (
        match[1] == name or (len(other) == max_length and name.startswith(match[1]))
    ):
        return int(match[2])
    return None


def renamed_token_name(current, name, old=None):
    """The name of a token named ``current`` once its source is renamed to
    ``name`` (``api.rename_source``). A token numbered after the old name
    ``old`` keeps its number: "Ghoul 3" becomes "Ghast 3". A token that has
    ``name`` already, plain or numbered, keeps its name. Every other name,
    one the GM gave the token by hand included, becomes ``name``: the
    source's name wins, until the token is renamed again."""
    max_length = TableObject._meta.get_field("name").max_length
    if current == name[:max_length]:
        return current
    if _number_after(current, name, max_length) is not None:
        return current
    number = None
    if old is not None and current != old[:max_length]:
        number = _number_after(current, old, max_length)
    if number is None:
        return name[:max_length]
    suffix = f" {number}"
    return f"{name[: max_length - len(suffix)]}{suffix}"


def _create_file_from_spec(table, user, spec, x, y, hidden):
    kind = spec.get("kind")
    if kind not in SPEC_FILE_KINDS:
        raise ProtocolError(_("unknown kind"), code=protocol.KIND_UNAVAILABLE)
    content = spec["file"]
    if isinstance(content, bytes):
        content = ContentFile(content)
    _check_size(content)
    content_type = str(spec.get("content_type") or "")
    if not content_type.startswith("image/"):
        raise UploadError(_("Only images can be added from a library."))
    # The size first, to find room for it; create_file_object checks it again.
    _extension, width, height, _prepared = prepare_image(content)
    content.seek(0)
    scale = min(1, MAX_IMAGE_SIDE / max(width, height, 1))
    width, height = width * scale, height * scale
    left, top = placement.place_free(
        table, x - width / 2, y - height / 2, width, height
    )
    return create_file_object(
        table,
        user,
        content,
        content_type,
        left + width / 2,
        top + height / 2,
        name=str(spec.get("name") or ""),
        kind=None if kind == TableObject.KIND_IMAGE else kind,
        hidden=hidden,
    )


def _create_from_spec(table, user, spec, x, y, hidden):
    kind = spec.get("kind")
    if kind not in protocol.CREATE_KINDS:
        raise ProtocolError(_("unknown kind"), code=protocol.KIND_UNAVAILABLE)
    values = {
        key: spec[key]
        for key in ("name", "width", "height", "data", "source")
        if key in spec
    }
    values["hidden"] = hidden
    defaults = protocol.CREATE_DEFAULTS.get(kind, {})
    width = values.get("width", defaults.get("width", TOKEN_SIZE))
    height = values.get("height", defaults.get("height", TOKEN_SIZE))
    if not all(
        isinstance(side, (int, float)) and not isinstance(side, bool) and side > 0
        for side in (width, height)
    ):
        raise ProtocolError(_("invalid size"))
    left, top = placement.place_free(
        table, x - width / 2, y - height / 2, width, height
    )
    values["x"], values["y"] = left, top
    return create_object(table, user, kind, values)


def keep_in_library(table, user, provider, obj, kind, name):
    """What ``provider`` keeps of ``obj`` as ``kind`` (``LibraryProvider.keep_as``);
    ``KeepRefused`` when it keeps nothing (it returns None, or has no
    ``keep_as``) or refuses, ``AlreadyKept`` when it kept the object before."""
    keep_as = getattr(provider, "keep_as", None)
    result = keep_as(table, user, obj, kind, name) if keep_as is not None else None
    if result is None:
        raise KeepRefused(_("This cannot be kept in the library."))
    return result


def keep_from_table(table, user, provider, obj, kind, name):
    """Turn ``obj`` into ``provider``'s library content as ``kind``
    (``keep_in_library``) and send the object again, with what the host now
    adds to it. Returns what the provider kept."""
    result = keep_in_library(table, user, provider, obj, kind, name)
    shaping.forget_object(obj)
    after_commit(protocol.broadcast_upserted, obj, was_hidden=obj.hidden_from_players)
    return result
