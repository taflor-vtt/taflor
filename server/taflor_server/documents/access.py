"""Who reads and writes a document, and what a reader sees (SPEC §5.5).

A user's level on a document:

- the game master (role ``gm`` on the table the request names) has ``owner`` (3) on every
  document of the game;
- its owner has ``owner``;
- a player has the higher of the document's ``default_access`` and their ``DocumentAccess``
  row;
- a viewer has their ``DocumentAccess`` row only (``default_access`` is the players'), and
  at most ``observer``. Nobody without a role or account gets anything;
- an embedded document (one with a ``parent``) has the level of its parent, so access is set
  on the top-level document only.

Level 0 reads nothing: the store answers as for a document that doesn't exist. ``limited``
(1) sees the name, the picture and the keys of ``data`` the schema marks
``x-taflor-limited``, ``observer`` (2) everything, and ``owner`` (3) also writes.

``set_access`` is the game master's only way to change ``owner``, ``default_access`` and the
per-user levels, and only to the game's members. A patch never reaches them
(``store.update`` patches ``{name, data}``).
"""

from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import F
from django.utils.translation import gettext as _

from taflor_server.documents import errors
from taflor_server.host import ROLE_GM, ROLE_PLAYER, ROLE_VIEWER
from taflor_server.models import Document, DocumentAccess, Game
from taflor_server.protocol import PAYLOAD_INVALID

NONE, LIMITED, OBSERVER, OWNER = Document.LEVELS
#: The roles that read documents at all.
READING_ROLES = (ROLE_GM, ROLE_PLAYER, ROLE_VIEWER)
#: Leave a field of ``set_access`` as it is.
UNCHANGED = object()


def _user_pk(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return user.pk


def _top(document):
    return document.parent if document.parent_id else document


def combine(own, default_access, role):
    """A reader's level from their ``own`` level on a document (their ``DocumentAccess`` row,
    or ``owner`` for its owner), its ``default_access`` and their ``role``: the game master
    3, a player the higher of ``own`` and ``default_access``, a viewer ``own`` up to
    ``observer``, anyone else nothing."""
    if role == ROLE_GM:
        return OWNER
    if role == ROLE_PLAYER:
        return max(own, default_access)
    if role == ROLE_VIEWER:
        return min(own, OBSERVER)
    return NONE


def level(document, user, role, rows=None):
    """``user``'s level on ``document`` with ``role`` on the table the request names.
    ``rows``: ``{document id: level}`` of the user's ``DocumentAccess`` rows, read when None."""
    if role == ROLE_GM:
        return OWNER
    pk = _user_pk(user)
    if role not in READING_ROLES or pk is None:
        return NONE
    top = _top(document)
    if top.owner_id == pk:
        own = OWNER
    else:
        if rows is None:
            row = (
                DocumentAccess.objects.filter(document_id=top.pk, user_id=pk)
                .values_list("level", flat=True)
                .first()
            )
        else:
            row = rows.get(top.pk)
        own = row or NONE
    return combine(own, top.default_access, role)


def may_write(level_, role):
    """Whether a reader with ``level_`` and ``role`` changes the document."""
    return level_ >= OWNER and role in (ROLE_GM, ROLE_PLAYER)


def image_url(document):
    return document.image.url if document.image else None


def shape(document, level_, limited_keys=frozenset()):
    """``document`` as a reader with ``level_`` (1 to 3) gets it (``common.json#/$defs/doc``):
    without owner, size and timestamps, the picture as ``image_url``, and with ``limited``
    only the name, the picture and ``limited_keys`` of the data. Any other level is a bug
    of the caller (a reader without access read in a race): it raises ``ValueError``
    rather than shape the whole document."""
    if level_ not in (LIMITED, OBSERVER, OWNER):
        raise ValueError(f"no document shape for access level {level_!r}")
    data = document.data if isinstance(document.data, dict) else {}
    if level_ == LIMITED:
        data = {key: value for key, value in data.items() if key in limited_keys}
    return {
        "id": str(document.pk),
        "revision": document.revision,
        "access": level_,
        "system": document.system,
        "type": document.type,
        "subtype": document.subtype,
        "schema_version": document.schema_version,
        "name": document.name,
        "data": data,
        "image_url": image_url(document),
        "parent": str(document.parent_id) if document.parent_id else None,
    }


@dataclass
class AccessChange:
    """What ``set_access`` changed: the document's ``default_access`` before and after, and
    the users whose own level changed (their row, or ``owner`` for the owner), ``{user id:
    (before, after)}``. ``own`` has the same pair for every user with an own level before or
    after. Neither is a reader's level yet: that depends on the reader's role at the table,
    which ``levels`` combines it with. A change of ``default_access`` changes the level of
    every player whose own level is below it, in ``users`` or not."""

    document: Document
    default_access: tuple
    users: dict = field(default_factory=dict)
    own: dict = field(default_factory=dict)

    def levels(self, user_id, role):
        """``(before, after)``: the level of the user ``user_id`` with ``role``. A reader
        whose level rose from 0 now reads the document, one whose level fell to 0 no longer
        does."""
        own = self.own.get(user_id, (NONE, NONE))
        return (
            combine(own[0], self.default_access[0], role),
            combine(own[1], self.default_access[1], role),
        )


def _clean_level(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value not in Document.LEVELS
    ):
        raise errors.invalid(_("an access level is 0, 1, 2 or 3"))
    return value


def _clean_user_pk(value):
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        raise errors.invalid(_("users are named by their id"))
    return value


def set_access(
    game,
    user,
    role,
    document_id,
    *,
    members,
    default_access=UNCHANGED,
    owner=UNCHANGED,
    users=None,
):
    """Set the ``default_access``, the ``owner`` (a user id or None) and per-user levels
    (``users``: ``{user id: level}``, 0 removes the user's row) of a top-level document of
    ``game``. ``members``: the ids of the game's members (``TableHost.members``), the only
    users ``owner`` and ``users`` may name, else ``payload.invalid``. Only the game master
    (``role``) may: a viewer gets ``role.viewer`` and no role ``role.denied``, as for
    every write (SPEC §6.3), anyone else ``doc.forbidden``, whatever the id. Returns
    ``AccessChange``; the store's listeners get it after the commit."""
    from taflor_server.documents import store

    store._require_writer(role)
    if role != ROLE_GM:
        raise errors.forbidden(_("only the game master sets access"))
    if default_access is not UNCHANGED:
        default_access = _clean_level(default_access)
    if owner is not UNCHANGED and owner is not None:
        owner = _clean_user_pk(owner)
    users = users or {}
    if not isinstance(users, dict):
        raise errors.invalid(_("users maps user ids to levels"))
    levels = {_clean_user_pk(pk): _clean_level(value) for pk, value in users.items()}
    named = set(levels) | ({owner} if owner not in (UNCHANGED, None) else set())
    if named - set(members):
        raise errors.DocumentError(
            _("access goes to the game's members only"), code=PAYLOAD_INVALID
        )
    with transaction.atomic():
        Game.objects.select_for_update().only("pk").get(pk=game.pk)
        document = store.locked(game, document_id)
        if document.parent_id:
            raise errors.invalid(
                _("an embedded document has its parent's access: set it there")
            )
        rows = dict(
            DocumentAccess.objects.filter(document=document).values_list(
                "user_id", "level"
            )
        )
        # Everyone with an own level before or after: the rows, the owners and the named.
        affected = set(rows) | set(levels) | {document.owner_id}
        if owner is not UNCHANGED:
            affected.add(owner)
        affected.discard(None)

        def own_levels():
            return {
                pk: max(rows.get(pk, NONE), OWNER if pk == document.owner_id else NONE)
                for pk in affected
            }

        before_default = document.default_access
        before = own_levels()
        if default_access is not UNCHANGED:
            document.default_access = default_access
        if owner is not UNCHANGED:
            document.owner_id = owner
        # A new revision for the document and its embedded ones: a reader's socket drops
        # an upsert it gets later that was shaped under the old access (socket.DocSocket).
        document.revision += 1
        document.save(
            update_fields=["default_access", "owner", "revision", "modified_at"]
        )
        Document.objects.filter(parent_id=document.pk).update(
            revision=F("revision") + 1
        )
        for pk, value in levels.items():
            if value == NONE:
                DocumentAccess.objects.filter(document=document, user_id=pk).delete()
                rows.pop(pk, None)
            else:
                DocumentAccess.objects.update_or_create(
                    document=document, user_id=pk, defaults={"level": value}
                )
                rows[pk] = value
        after = own_levels()
        change = AccessChange(
            document=document,
            default_access=(before_default, document.default_access),
            users={
                pk: (before[pk], after[pk])
                for pk in affected
                if before[pk] != after[pk]
            },
            own={pk: (before[pk], after[pk]) for pk in affected},
        )
        store.notify(store.Change(store.ACCESS, document, access=change))
    return change
