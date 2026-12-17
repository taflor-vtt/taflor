"""Reading and writing documents (SPEC §5.5). Every change of a document goes through here.

Each function takes the game, the user and the user's role on the table the request names
(``host.ROLE_*``): access follows that role (``access.level``). A write:

1. locks the game's row and reads it again, then locks the document's. Every write of a
   game's documents takes the game's lock first, so quotas are counted without a race, and
   a write that waits for a migration of the game's documents (M3-5, which holds the same
   lock) sees the game's new plugin lock and system and resolves the type from them. What
   the write resolves before it takes the lock only compiles the schema ahead;
2. checks the user's level and role before it reads the patch, so a ``test`` operation is no
   oracle for someone who may not write;
3. checks ``base`` against the revision (``doc.conflict``);
4. resolves the type in the game's lock (``schemas.entry``): a plugin the game doesn't have,
   or a document whose ``schema_version`` lags behind its system's, takes no writes;
5. checks the core limits (``limits``: size counted without encoding, depth, numbers JSON
   holds exactly) and the schema, then the quota, and saves;
6. hands a ``Change`` to the listeners (``on_change``) after the commit: the socket's
   broadcast and the token sync register there.

Who creates what (user decision Q2): the game master any document of a type the game's
lock declares. A player a document of a type marked ``playerCreatable``, which they then
own, their own ``plugin-state`` documents, and embedded documents in a document they may
write. Viewers write nothing: every write refuses them (``role.viewer``) before it looks
up a document, and anyone without a role (``role.denied``).

A document embedded in another (``parent``) is embedded in a top-level document of the same
system, has its parent's access, and goes with it.
"""

import copy
import json
import logging
import uuid
from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.utils.translation import gettext as _

from taflor_server import locks, plugin_kinds
from taflor_server.documents import access, errors, patch, schemas, sizes
from taflor_server.documents.limits import limits
from taflor_server.host import ROLE_GM, ROLE_PLAYER, ROLE_VIEWER
from taflor_server.models import Document, DocumentAccess, Game
from taflor_server.protocol import ROLE_DENIED as DENIED
from taflor_server.protocol import ROLE_VIEWER as VIEWER

logger = logging.getLogger(__name__)

UPSERTED = "upserted"
DELETED = "deleted"
ACCESS = "access"
#: The most documents ``query`` returns at once.
QUERY_MAX = 500
#: The most stored bytes of the documents of one ``page`` (past its first document): an HTTP list
#: page is cut there and goes on with its cursor (§6.9), a ``doc.subscribed`` earlier
#: (``socket.PAGE_BYTES``).
PAGE_BYTES = 4 * 1024 * 1024
#: Leave ``owner`` to the store's rule (``create``).
DEFAULT = object()


@dataclass
class Change:
    """One committed change, for the listeners: ``action`` is ``UPSERTED`` (created or
    changed), ``DELETED`` (``deleted`` holds the ids of it and its embedded documents) or
    ``ACCESS`` (``access`` is the ``access.AccessChange``). ``limited_keys``: what a limited
    reader sees of its data, where the write resolved its type (None: not resolved).
    ``picture``: the change set or removed the picture (``set_image``), ``renamed``: it
    changed the name, which was ``old_name`` before."""

    action: str
    document: Document
    deleted: list = field(default_factory=list)
    access: object = None
    limited_keys: frozenset = None
    picture: bool = False
    renamed: bool = False
    old_name: str | None = None


_listeners = []


def on_change(callback):
    """Call ``callback(change)`` after every committed change. Returns ``callback``, so it
    works as a decorator."""
    _listeners.append(callback)
    return callback


def remove_listener(callback):
    if callback in _listeners:
        _listeners.remove(callback)


def _call_listeners(change):
    for callback in list(_listeners):
        try:
            callback(change)
        except Exception:
            logger.exception("A document listener failed for %s", change.action)


def notify(change):
    """Hand ``change`` to the listeners once the current transaction commits."""
    transaction.on_commit(lambda: _call_listeners(change))


def notify_many(changes):
    """Hand ``changes`` to the listeners once the current transaction commits, all at
    once to a listener that has a ``many(changes)`` (a migration's thousands of upserts),
    else one by one."""
    changes = list(changes)
    if changes:
        transaction.on_commit(lambda: _call_listeners_many(changes))


def _call_listeners_many(changes):
    for callback in list(_listeners):
        many = getattr(callback, "many", None)
        try:
            if many is not None:
                many(changes)
            else:
                for change in changes:
                    callback(change)
        except Exception:
            logger.exception("A document listener failed for %s changes", len(changes))


def size_of(name, data):
    """The bytes ``name`` and ``data`` take, as the quotas count them."""
    return len(
        json.dumps(
            {"name": name, "data": data}, separators=(",", ":"), ensure_ascii=False
        ).encode()
    )


def _uuid(value):
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except ValueError:
        raise errors.unknown() from None


def locked(game, document_id):
    """The document ``document_id`` of ``game`` under a row lock, with its parent;
    ``object.unknown`` when there is none."""
    found = (
        Document.objects.select_for_update(of=("self",))
        .select_related("parent")
        .filter(game=game, pk=_uuid(document_id))
        .first()
    )
    if found is None:
        raise errors.unknown()
    return found


def _lock_game(game):
    """``game``'s row, locked and read again: its plugin lock (``settings``) and ``system``
    as they are now, not as the caller's object had them."""
    return Game.objects.select_for_update().get(pk=game.pk)


def _compile_ahead(game, system, type_, subtype):
    """Compile the schema of ``(system, type, subtype)`` before the game's lock is taken:
    a large schema takes seconds to check once per plugin version, and the game's other
    writes shouldn't wait for it. Nothing resolved here is used for the write: it resolves
    again under the lock, and refuses there."""
    try:
        schemas.entry(game, locks.resolve(game), system, type_, subtype)
    except errors.DocumentError:
        pass


def _clean_name(name):
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise errors.invalid(_("a name is a text of 1 to 200 characters"))
    return name


def _check_core(name, data, found_limits):
    """The core limits (§5.5): the name, ``data`` an object, its depth, its numbers and its
    size, counted first without encoding (``sizes.measure``) and then exactly. Returns the
    size."""
    _clean_name(name)
    if not isinstance(data, dict):
        raise errors.invalid(_("data must be an object"), path="/data")
    try:
        counted = sizes.measure(
            data,
            limit=found_limits["max_bytes"],
            max_depth=found_limits["max_depth"],
        )
    except sizes.TooDeep:
        raise errors.too_large(
            _("data nests deeper than %(depth)s") % {"depth": found_limits["max_depth"]}
        ) from None
    except sizes.BadNumber as error:
        path = patch.pointer_of(["data", *error.tokens])[: schemas.PATH_MAX_CHARS]
        raise errors.invalid(
            _(
                "data holds a number JSON can't hold exactly (NaN, an infinity or a "
                "whole number past %(max)s)"
            )
            % {"max": plugin_kinds.MAX_SAFE_INTEGER},
            path=path,
        ) from None
    size = None if counted is None else size_of(name, data)
    if size is None or size > found_limits["max_bytes"]:
        raise errors.too_large(
            _("a document is at most %(size)s KB")
            % {"size": found_limits["max_bytes"] // 1024}
        )
    return size


def _check_quota(game, system, found_limits, *, documents=0, size=0, without=None):
    """Refuse a write past ``system``'s quota in ``game``: ``documents`` more documents,
    ``size`` the new size of the written ones, ``without`` the document being replaced."""
    rows = Document.objects.filter(game=game, system=system)
    if without is not None:
        rows = rows.exclude(pk=without)
    used = rows.aggregate(count=Count("pk"), size=Sum("size"))
    if documents and (used["count"] or 0) + documents > found_limits["quota_documents"]:
        raise errors.too_large(
            _("this game has the most documents of %(system)s it may have (%(max)s)")
            % {"system": system, "max": found_limits["quota_documents"]}
        )
    if (used["size"] or 0) + size > found_limits["quota_bytes"]:
        raise errors.too_large(
            _(
                "the documents of %(system)s in this game would take more than %(max)s MB"
            )
            % {"system": system, "max": found_limits["quota_bytes"] // (1024 * 1024)}
        )


def _check_paths(operations):
    """Refuse a patch that reaches past ``/name`` and ``data`` (``common.json#/$defs/
    jsonPatch``): ``path`` and ``from`` are ``/name``, ``/data`` or below it, only
    ``replace`` and ``test`` touch ``/name``, and ``/data`` itself isn't removed or moved.
    Malformed operations are left to ``patch.apply``."""
    if not isinstance(operations, list):
        return
    for operation in operations:
        if not isinstance(operation, dict):
            continue
        for key in ("path", "from"):
            pointer = operation.get(key)
            if not isinstance(pointer, str):
                continue
            op = operation.get("op")
            if pointer == "/name":
                if key == "path" and op in ("replace", "test"):
                    continue
            elif pointer == "/data":
                # The whole data: it may be replaced or copied, but stays.
                if op != "remove" and not (key == "from" and op == "move"):
                    continue
            elif pointer.startswith("/data/"):
                continue
            raise errors.invalid(
                _("a patch changes /name (replace or test) and the values below /data"),
                path=pointer[: schemas.PATH_MAX_CHARS],
            )


def _operation_path(operations, index):
    """The ``path`` of operation ``index`` of a refused patch, if it has one."""
    if index is None:
        return None
    pointer = operations[index].get("path")
    return pointer[: schemas.PATH_MAX_CHARS] if isinstance(pointer, str) else None


def _require_writer(role):
    """Refuse a write by a role that never writes, before any document is looked up:
    ``role.viewer`` for a viewer, ``role.denied`` for anyone without a role."""
    if role in (ROLE_GM, ROLE_PLAYER):
        return
    if role == ROLE_VIEWER:
        raise errors.DocumentError(_("viewers don't change documents"), code=VIEWER)
    raise errors.DocumentError(_("you have no role at this table"), code=DENIED)


def _writable(document, user, role):
    """The user's level on ``document``, which they must be able to write:
    ``object.unknown`` when they can't read it, ``doc.forbidden`` when they only read it."""
    found = access.level(document, user, role)
    if found == access.NONE:
        raise errors.unknown()
    if not access.may_write(found, role):
        raise errors.forbidden()
    return found


def _creator_rules(entry, user, role, owner, default_access, parent):
    """``(owner id, default_access)`` of a new document, after who may create what (Q2)."""
    user_pk = access._user_pk(user)
    if parent is not None and (owner is not DEFAULT or default_access is not None):
        raise errors.invalid(
            _("an embedded document has its parent's access: set it there")
        )
    if role == ROLE_GM:
        if parent is not None:
            # The parent's access counts: the new document has no access of its own.
            return None, access.NONE
        if owner is DEFAULT:
            owner = None
        elif owner is not None:
            owner = access._clean_user_pk(owner)
        if default_access is None:
            default_access = (
                access.OBSERVER
                if entry.type == schemas.PLUGIN_STATE and owner is None
                else access.NONE
            )
        return owner, access._clean_level(default_access)
    if role != ROLE_PLAYER or user_pk is None:
        raise errors.forbidden(_("you may not create documents"))
    if owner not in (DEFAULT, user_pk) or default_access not in (None, access.NONE):
        raise errors.forbidden(_("only the game master sets access"))
    if parent is not None:
        # The parent's access counts: the new document has no access of its own.
        return None, access.NONE
    if entry.type == schemas.PLUGIN_STATE or entry.player_creatable:
        return user_pk, access.NONE
    raise errors.forbidden(
        _("players may not create documents of the type %(type)s/%(subtype)s")
        % {"type": entry.type, "subtype": entry.subtype}
    )


def _validate_new(entry, data, given, found_limits):
    """``schemas.validate`` for a new document. A refusal when its creator sent no data, or
    at a key they didn't send, is the starting data's (``create``)."""
    try:
        schemas.validate(entry, data, found_limits["max_depth"])
    except errors.DocumentError as error:
        path = error.fields.get("path")
        try:
            key = patch.parse_pointer(path)[1:2]
        except ValueError:
            key = []
        # Nothing sent: whatever is wrong is the starting data's. Else only a value below a
        # key the creator didn't send.
        if error.code != errors.DOC_INVALID or (given and (not key or key[0] in given)):
            raise
        raise errors.invalid(
            _(
                "the starting data of %(type)s/%(subtype)s in %(system)s doesn't fit "
                "its schema: %(problem)s"
            )
            % {
                "type": entry.type,
                "subtype": entry.subtype,
                "system": entry.system,
                "problem": error,
            },
            path=path,
        ) from None


def create(
    game,
    user,
    role,
    *,
    system,
    type,
    subtype,
    name,
    data,
    parent=None,
    owner=DEFAULT,
    default_access=None,
):
    """A new document of ``game``, as ``user`` with ``role``, at the schema version the
    game's system has now. ``parent``: the id of a top-level document of the same system
    the user may write. ``owner`` (a user id or None) and ``default_access`` are the game
    master's to give, and a player's new document is their own.

    The new document's data is the subtype's starting data (``Entry.initial_data``) with
    ``data``'s keys over it, top-level key by top-level key. A refusal of a value that only
    the starting data gave names the system: its starting data doesn't fit its schema."""
    _require_writer(role)
    found_limits = limits()
    if parent is not None:
        parent = _uuid(parent)
    _compile_ahead(game, system, type, subtype)
    with transaction.atomic():
        game = _lock_game(game)
        # The type and its schema version only now, from the game as it is under its lock
        # (M3-5's migration runner holds it while it moves the game to a new version).
        entry = schemas.entry(game, locks.resolve(game), system, type, subtype)
        parent_document = None
        if parent is not None:
            parent_document = locked(game, parent)
            _writable(parent_document, user, role)
            if parent_document.parent_id:
                raise errors.invalid(
                    _("a document embeds in a top-level document only")
                )
            if parent_document.system != system:
                raise errors.invalid(
                    _("a document embeds in a document of its own system")
                )
        owner_pk, default_access = _creator_rules(
            entry, user, role, owner, default_access, parent_document
        )
        given = data
        if isinstance(data, dict):
            data = {**copy.deepcopy(entry.initial_data), **data}
        size = _check_core(name, data, found_limits)
        _validate_new(entry, data, given, found_limits)
        _check_quota(game, system, found_limits, documents=1, size=size)
        document = Document.objects.create(
            game=game,
            system=system,
            type=type,
            subtype=subtype,
            schema_version=entry.schema_version,
            name=name,
            data=data,
            parent=parent_document,
            owner_id=owner_pk,
            default_access=default_access,
            size=size,
        )
        notify(Change(UPSERTED, document, limited_keys=entry.limited_keys))
    return document


def update(game, user, role, document_id, *, base, operations):
    """Apply the RFC 6902 patch ``operations`` to ``{name, data}`` of a document the user
    may write, based on its revision ``base``. Returns the saved document."""
    _require_writer(role)
    found_limits = limits()
    declared = (
        Document.objects.filter(game=game, pk=_uuid(document_id))
        .values_list("system", "type", "subtype")
        .first()
    )
    if declared is not None:
        _compile_ahead(game, *declared)
    with transaction.atomic():
        game = _lock_game(game)
        document = locked(game, document_id)
        _writable(document, user, role)
        if isinstance(base, bool) or not isinstance(base, int):
            raise errors.invalid(_("base must be a revision"))
        if base != document.revision:
            raise errors.conflict(document.revision)
        entry = schemas.entry(
            game, locks.resolve(game), document.system, document.type, document.subtype
        )
        if entry.schema_version != document.schema_version:
            raise errors.invalid(
                _(
                    "the document waits for a migration to version %(version)s of its schema"
                )
                % {"version": entry.schema_version}
            )
        _check_paths(operations)
        try:
            result = patch.apply(
                {"name": document.name, "data": document.data},
                operations,
                max_operations=patch.MAX_OPERATIONS,
                max_bytes=found_limits["max_bytes"],
            )
        except patch.PatchError as error:
            if error.too_large:
                raise errors.too_large(str(error)) from None
            path = _operation_path(operations, error.index)
            if path is None:
                raise errors.invalid(str(error)) from None
            raise errors.invalid(str(error), path=path) from None
        if not isinstance(result, dict) or set(result) != {"name", "data"}:
            raise errors.invalid(_("a patch changes name and data only"))
        size = _check_core(result["name"], result["data"], found_limits)
        schemas.validate(entry, result["data"], found_limits["max_depth"])
        if size > document.size:
            _check_quota(
                game, document.system, found_limits, size=size, without=document.pk
            )
        old_name = document.name
        renamed = result["name"] != old_name
        document.name = result["name"]
        document.data = result["data"]
        document.size = size
        document.revision += 1
        document.save(update_fields=["name", "data", "size", "revision", "modified_at"])
        notify(
            Change(
                UPSERTED,
                document,
                limited_keys=entry.limited_keys,
                renamed=renamed,
                old_name=old_name if renamed else None,
            )
        )
    return document


def set_image(game, user, role, document_id, upload, *, base=None):
    """Store ``upload`` (an image, checked as every upload is) as the document's picture, or
    remove the picture with None. The old file goes after the commit."""
    from taflor_server.uploads import prepare_image, remove_files_on_error, save_file

    _require_writer(role)
    content = extension = None
    if upload is not None:
        extension, _width, _height, content = prepare_image(upload)
    with remove_files_on_error(), transaction.atomic():
        _lock_game(game)
        document = locked(game, document_id)
        _writable(document, user, role)
        if base is not None and base != document.revision:
            raise errors.conflict(document.revision)
        old = document.image.name if document.image else ""
        storage = document.image.storage
        if content is None:
            document.image = ""
        else:
            save_file(document.image, f"{uuid.uuid4().hex}.{extension}", content, False)
        document.revision += 1
        document.save(update_fields=["image", "revision", "modified_at"])
        if old:
            transaction.on_commit(lambda: _delete_file(storage, old))
        notify(Change(UPSERTED, document, picture=True))
    return document


def _delete_file(storage, name):
    try:
        storage.delete(name)
    except OSError:
        logger.warning("Could not remove the document picture %s", name)


def delete(game, user, role, document_id, *, base=None):
    """Delete a document the user may write, with its embedded documents. Returns the ids
    deleted, the document's first."""
    _require_writer(role)
    with transaction.atomic():
        _lock_game(game)
        document = locked(game, document_id)
        _writable(document, user, role)
        if base is not None and base != document.revision:
            raise errors.conflict(document.revision)
        children = Document.objects.filter(parent=document).values_list("pk", flat=True)
        deleted = [document.pk, *children]
        # file_cleanup removes their pictures after the commit.
        document.delete()
        notify(Change(DELETED, document, deleted=deleted))
    return deleted


def get(game, user, role, document_id):
    """``(document, level)`` of a document of ``game`` the user reads; ``object.unknown``
    for one that doesn't exist, is another game's or can't be read."""
    document = (
        Document.objects.select_related("parent")
        .filter(game=game, pk=_uuid(document_id))
        .first()
    )
    if document is None:
        raise errors.unknown()
    found = access.level(document, user, role)
    if found == access.NONE:
        raise errors.unknown()
    return document, found


def _readable(documents, user, role):
    """``documents`` narrowed to those the user reads at a level of 1 or more."""
    if role == ROLE_GM:
        return documents
    pk = access._user_pk(user)
    if role not in access.READING_ROLES or pk is None:
        return documents.none()
    rows = DocumentAccess.objects.filter(user_id=pk, level__gte=access.LIMITED)
    own = Q(owner_id=pk) | Exists(rows.filter(document=OuterRef("pk")))
    parents = Q(parent__owner_id=pk) | Exists(
        rows.filter(document=OuterRef("parent_id"))
    )
    if role == ROLE_PLAYER:
        # default_access is the players' level: a viewer reads by their own row only.
        own |= Q(default_access__gte=access.LIMITED)
        parents |= Q(parent__default_access__gte=access.LIMITED)
    return documents.filter(
        (Q(parent__isnull=True) & own) | (Q(parent__isnull=False) & parents)
    )


def _matching(
    game,
    user,
    role,
    *,
    system=None,
    type=None,
    subtype=None,
    parent=DEFAULT,
    ids=None,
    after=None,
):
    """The documents of ``query`` the user reads, as a queryset."""
    documents = Document.objects.filter(game=game)
    if ids is not None:
        documents = documents.filter(pk__in=[_uuid(pk) for pk in ids])
    for name, value in (("system", system), ("type", type), ("subtype", subtype)):
        if value is not None:
            documents = documents.filter(**{name: value})
    if parent is None:
        documents = documents.filter(parent__isnull=True)
    elif parent is not DEFAULT:
        documents = documents.filter(parent_id=_uuid(parent))
    if after is not None:
        documents = documents.filter(pk__gt=_uuid(after))
    return _readable(documents, user, role)


def _with_levels(found, user, role):
    """``[(document, level)]`` of ``found`` the user reads. The levels come from the rows
    as they are now: a document whose access was taken away since ``found`` was read is
    left out."""
    rows = {}
    pk = access._user_pk(user)
    if role != ROLE_GM and pk is not None and found:
        tops = {document.parent_id or document.pk for document in found}
        rows = dict(
            DocumentAccess.objects.filter(user_id=pk, document_id__in=tops).values_list(
                "document_id", "level"
            )
        )
    levels = (
        (document, access.level(document, user, role, rows)) for document in found
    )
    return [(document, level) for document, level in levels if level >= access.LIMITED]


def query(game, user, role, *, limit=QUERY_MAX, **filters):
    """``[(document, level)]`` of the documents of ``game`` the user reads, filtered by
    ``system``, ``type``, ``subtype``, ``parent`` (an id, or None for top-level ones) and
    ``ids``, ordered by id, at most ``limit`` (up to ``QUERY_MAX``), after the id ``after``.
    """
    limit = max(1, min(int(limit), QUERY_MAX))
    documents = _matching(game, user, role, **filters).select_related("parent")
    return _with_levels(list(documents.order_by("pk")[:limit]), user, role)


def page(game, user, role, *, limit=QUERY_MAX, max_bytes=None, **filters):
    """One page of ``query``: ``([(document, level)], cursor)``. A page holds at most
    ``limit`` documents and, past its first, at most ``max_bytes`` of their stored size,
    (``PAGE_BYTES`` by default), which is counted before any of their data is read.
    ``cursor`` is the id of the page's last document when more follow (``after`` for the
    next page), else None."""
    limit = max(1, min(int(limit), QUERY_MAX))
    if max_bytes is None:
        max_bytes = PAGE_BYTES
    documents = _matching(game, user, role, **filters)
    sized = list(documents.order_by("pk").values_list("pk", "size")[: limit + 1])
    chosen, total = [], 0
    for pk, size in sized[:limit]:
        if chosen and total + size > max_bytes:
            break
        chosen.append(pk)
        total += size
    if not chosen:
        return [], None
    found = list(
        Document.objects.filter(pk__in=chosen).select_related("parent").order_by("pk")
    )
    cursor = str(chosen[-1]) if len(chosen) < len(sized) else None
    return _with_levels(found, user, role), cursor


# -- the plugin's documents at an uninstall ----------------------------------------------


def of_plugin(plugin_id, game=None):
    """The documents of the plugin ``plugin_id`` (its ``system``), of ``game`` or of every
    game."""
    documents = Document.objects.filter(system=plugin_id)
    if game is not None:
        documents = documents.filter(game=game)
    return documents


def delete_of_plugin(plugin_id, game=None):
    """Delete the documents of ``plugin_id`` in the caller's transaction, their pictures
    after the commit (``file_cleanup``). Returns how many went. No listener hears of it:
    the plugin is gone."""
    documents = of_plugin(plugin_id, game)
    count = documents.count()
    documents.delete()
    return count
