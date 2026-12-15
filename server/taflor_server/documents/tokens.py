"""The ``docs`` token provider (SPEC §8.4): the actors of the game's system as token sources.

An actor is a top-level document of type ``actor`` of the game's system (``Game.system``, a
plugin of kind ``system`` in the game's lock). Its reference is
``{provider: "docs", kind: "actor", id: <document id>}``. The picker lists the actors the
user may read, grouped by subtype: ``kinds`` are the subtypes, and an entry's ``group``
names its subtype.

The subtype's token mapping (``types.actor.<subtype>.token``, §8.2) decides the rest:

- ``name``: a token takes the actor's name when the actor is renamed (``api.rename_source``):
  a token numbered after the old name keeps its number, any other name becomes the new one.
- ``health``: JSON Pointers to value and max in the actor's data. The token's
  ``data.health`` is ``{value, max}``, mirrored both ways (``mirrored_keys``). A change of
  the document reaches every token of it after the commit (``api.sync_source``), and a
  token's change goes back through the store with the writer's own access level
  (``apply_token_patch``): above it, the store refuses and the token stays as it was.
- ``initiative``: an expression of the system's dice spec whose modifiers may name whole
  numbers of the actor's data (``1d20+@{/abilities/dex}``, ``dice_spec.actor_expression``).

Nothing else is mirrored in v1. The owners of a token are the document's owner and the
users with a level-3 row, its frame is the owner's and its picture the document's.

A bad mapping, from a dev-linked system that an install would refuse (a pointer that isn't
one or names no number of the data, an initiative the spec can't roll), is logged and its
key skipped, so it breaks neither the picker nor the table's state.

The provider is opt-in: a host adds ``PROVIDER`` (``api.documents.provider()``) to its
``token_providers``. The store's changes reach the tokens through the listener here, which
costs nothing for a change of a document no token links but one query.
"""

import logging
import uuid

from django.contrib.auth import get_user_model
from django.contrib.postgres.aggregates import ArrayAgg
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils.translation import gettext as _

from taflor_server import bundled, locks
from taflor_server.documents import access, errors, patch, store
from taflor_server.host import (
    ROLE_GM,
    ROLE_PLAYER,
    DataKeyPolicy,
    InitiativeSpec,
    SourceEntry,
    SourceKind,
    SourceRecord,
    SourceRef,
)
from taflor_server.models import Document, Game, Table

logger = logging.getLogger(__name__)

PROVIDER_ID = "docs"
#: The document type of a token source, the reference's ``kind``.
ACTOR = "actor"
#: The token keys kept equal to the actor.
HEALTH = "health"
#: The most lines the picker gets.
LIST_LIMIT = 200
_MISSING = object()

POLICIES = (
    DataKeyPolicy(
        "token", HEALTH, writable_by="controller", when={"source.provider": PROVIDER_ID}
    ),
)


class Mapping:
    """A subtype's token mapping, checked: ``health`` as ``(value, max)`` pointers or None,
    ``initiative`` as the expression or None."""

    def __init__(self, system, subtype, declared):
        token = declared.get("token") if isinstance(declared, dict) else None
        token = token if isinstance(token, dict) else {}
        self.where = f"{system} actor/{subtype}"
        self.health = None
        health = token.get(HEALTH)
        if health is not None:
            pointers = (
                (health.get("value"), health.get("max"))
                if isinstance(health, dict)
                else (None, None)
            )
            if all(_tokens(pointer) for pointer in pointers):
                self.health = pointers
            else:
                logger.warning(
                    "%s: the token's health %r names no places of the data; it is left out",
                    self.where,
                    health,
                )
        initiative = token.get("initiative")
        self.initiative = initiative if isinstance(initiative, str) else None

    @property
    def mirrored_keys(self):
        return (HEALTH,) if self.health is not None else ()

    def health_of(self, data):
        """``{value, max}`` of ``data``, or None (logged) when a pointer names no whole
        number there."""
        if self.health is None:
            return None
        found = [_number(data, pointer) for pointer in self.health]
        if any(value is None for value in found):
            logger.warning(
                "%s: the token's health %r names no whole numbers of an actor's data; "
                "it is left out",
                self.where,
                list(self.health),
            )
            return None
        return {"value": found[0], "max": found[1]}


def _tokens(pointer):
    """The tokens of a pointer into the data, None for anything else."""
    try:
        tokens = patch.parse_pointer(pointer)
    except ValueError:
        return None
    return tokens or None


def _value(data, pointer):
    current = data
    for token in _tokens(pointer) or ():
        if isinstance(current, dict):
            current = current.get(token, _MISSING)
        elif (
            isinstance(current, list) and token.isdigit() and int(token) < len(current)
        ):
            current = current[int(token)]
        else:
            return _MISSING
        if current is _MISSING:
            return _MISSING
    return current


def _number(data, pointer):
    value = _value(data, pointer)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def actor_types(game):
    """``{subtype: declared}`` of the actors of ``game``'s system: a plugin of kind
    ``system`` in its lock, named by ``Game.system``. Empty for none, a host's system or a
    bundled one (bundled plugins declare no types), without a query then. The lock is the
    socket's when it serves this game (``locks.current``)."""
    system = getattr(game, "system", "")
    if not system or system in bundled.plugin_ids():
        return {}
    lock = locks.current()
    if lock is None or lock.game_pk != game.pk:
        lock = locks.resolve(game)
    for member in lock.members or ():
        if member.id == system:
            if member.kind != "system":
                return {}
            types = member.manifest.get("types")
            actors = types.get(ACTOR) if isinstance(types, dict) else None
            return dict(actors) if isinstance(actors, dict) else {}
    return {}


def _game(table):
    if isinstance(table, Table):
        return table.game
    return Game.objects.get(tables__pk=table)


def _user_role(table, user):
    from taflor_server.host import get_host

    return get_host().role_for(table, user)


def _label(subtype):
    return subtype.replace("-", " ").replace("_", " ").capitalize()


class DocumentProvider:
    id = PROVIDER_ID

    def kinds(self, table):
        return [
            SourceKind(subtype, _label(subtype))
            for subtype in sorted(actor_types(table.game))
        ]

    def list(self, table, user, query, kind, filters):
        game = table.game
        subtypes = actor_types(game)
        if not subtypes or (kind is not None and kind not in subtypes):
            return []
        actors = Document.objects.filter(
            game=game,
            system=game.system,
            type=ACTOR,
            parent__isnull=True,
            subtype__in=[kind] if kind is not None else list(subtypes),
        )
        if query:
            actors = actors.filter(name__icontains=query)
        actors = store._readable(actors, user, _user_role(table, user))
        mappings = {}
        entries = []
        for document in actors.order_by(Lower("name"), "pk")[:LIST_LIMIT]:
            mapping = mappings.get(document.subtype)
            if mapping is None:
                mapping = mappings[document.subtype] = Mapping(
                    game.system, document.subtype, subtypes[document.subtype]
                )
            health = mapping.health_of(document.data)
            entries.append(
                SourceEntry(
                    ref=ref_of(document),
                    name=document.name,
                    image_url=access.image_url(document),
                    group=document.subtype,
                    health=(health["value"], health["max"]) if health else None,
                )
            )
        return entries

    def actor(self, table, ref, *, owners=False):
        """``(document, mapping)`` of ``ref`` in ``table``'s game (a table, or its id),
        LookupError without one. ``owners`` adds ``owner_ids``, the users with a level-3
        row, in the same query."""
        if ref.provider != PROVIDER_ID or ref.kind != ACTOR:
            raise LookupError(f"no actor {ref}")
        try:
            pk = uuid.UUID(ref.id)
        except ValueError:
            raise LookupError(f"no actor {ref}") from None
        game = _game(table)
        types = actor_types(game)
        documents = Document.objects.filter(
            pk=pk,
            game=game,
            system=game.system,
            type=ACTOR,
            parent__isnull=True,
            subtype__in=list(types),
        )
        if owners:
            documents = documents.annotate(
                owner_ids=ArrayAgg(
                    "access__user_id",
                    filter=Q(access__level=access.OWNER),
                    default=[],
                )
            )
        document = documents.first() if types else None
        if document is None:
            raise LookupError(f"no actor {ref}")
        return document, Mapping(game.system, document.subtype, types[document.subtype])

    def resolve(self, table, ref):
        document, mapping = self.actor(table, ref, owners=True)
        owners = [document.owner_id] if document.owner_id is not None else []
        owners += [pk for pk in document.owner_ids if pk not in owners]
        return SourceRecord(
            ref=ref,
            name=document.name,
            image_url=access.image_url(document),
            mirrored_keys=mapping.mirrored_keys,
            owner_user_ids=tuple(owners),
            frame_user_id=document.owner_id,
        )

    def initial_data(self, table, ref):
        document, mapping = self.actor(table, ref)
        health = mapping.health_of(document.data)
        return {HEALTH: health} if health is not None else {}

    def initiative(self, table, ref):
        """The subtype's ``initiative`` with the actor's numbers, None without one: the
        spec's own then (``DiceSystem.initiative``). An expression the game's dice can't
        roll is logged and left out."""
        from taflor_server import dice_spec

        document, mapping = self.actor(table, ref)
        if mapping.initiative is None:
            return None
        expression = dice_spec.actor_expression(mapping.initiative, document.data)
        system = dice_spec.game_system(table)
        try:
            if system is None:
                raise ValueError(expression)
            system.parse(expression)
        except ValueError:
            logger.warning(
                "%s: the token's initiative %r can't be rolled; it is left out",
                mapping.where,
                mapping.initiative,
            )
            return None
        return InitiativeSpec(
            expression,
            label=_("Initiative (%(expression)s)") % {"expression": expression},
        )

    def image(self, table, ref, user, size):
        """The document's picture for a user who reads it (``limited`` on), else None."""
        try:
            document, _mapping = self.actor(table, ref)
        except LookupError:
            return None
        if access.level(document, user, _user_role(table, user)) < access.LIMITED:
            return None
        return access.image_url(document)

    def apply_token_patch(self, token, patch):
        """A token's ``health`` goes to the actor through the store, with the writer's
        access level (``operations.token_writer``): a writer below ``owner`` is refused
        (``doc.forbidden``), and the token stays as it was. Without a writer (a call that
        doesn't come through ``operations.write_back``) it is refused too. What the store saved is what the
        token keeps. The actor's other tokens follow after the commit (the listener)."""
        from taflor_server import operations

        data = patch.get("data")
        ref = token.source_ref
        if not isinstance(data, dict) or HEALTH not in data or ref is None:
            return patch
        rest = {key: value for key, value in data.items() if key != HEALTH}
        dropped = {**patch, "data": rest}
        try:
            document, mapping = self.actor(token.table, ref)
        except LookupError:
            return dropped
        health = data[HEALTH]
        if mapping.health is None or not isinstance(health, dict):
            return dropped
        operations_ = []
        for part, pointer in zip(("value", "max"), mapping.health, strict=True):
            value = health.get(part)
            if isinstance(value, bool) or not isinstance(value, int):
                continue
            found = _value(document.data, pointer)
            if found == value and not isinstance(found, bool):
                continue
            operations_.append(
                {
                    "op": "add" if found is _MISSING else "replace",
                    "path": "/data" + pointer,
                    "value": value,
                }
            )
        if operations_:
            writer = operations.token_writer()
            if writer is None:
                raise errors.forbidden()
            by, as_gm = writer
            user = None
            if by is not None:
                user = get_user_model().objects.filter(pk=by).first()
            role = ROLE_GM if as_gm else ROLE_PLAYER
            game = store._lock_game(document.game)
            # Under the game's lock, so ``base`` is the revision the write sees.
            current = store.locked(game, document.pk)
            document = store.update(
                game,
                user,
                role,
                document.pk,
                base=current.revision,
                operations=operations_,
            )
        stored = mapping.health_of(document.data)
        if stored is None:
            return dropped
        return {**patch, "data": {**rest, HEALTH: stored}}

    def policies(self):
        return list(POLICIES)


#: The one instance hosts add (``api.documents.provider()``).
PROVIDER = DocumentProvider()


def provider():
    """The ``docs`` token provider, for a host's ``token_providers``."""
    return PROVIDER


def ref_of(document):
    return SourceRef(PROVIDER_ID, ACTOR, str(document.pk))


# -- keeping the tokens in step -------------------------------------------------------------


def _linked(ids):
    """The ids among ``ids`` (strings) that a token links. One query."""
    from taflor_server import api

    if not ids:
        return set()
    return set(
        api.objects_with_sources(PROVIDER_ID, kind=ACTOR, ids=ids)
        .values_list("source__id", flat=True)
        .distinct()
    )


def sync_stored(document_id, *, renamed=False, old_name=None):
    """Every token of the actor ``document_id`` gets its health as stored now, and with
    ``renamed`` its name (``api.rename_source``, ``old_name`` the name before): read under the
    locks of the tables ``api.sync_source`` writes, taken first and in its order, so of two
    changes that commit close together the sync that writes last has read the later values.
    Returns the changed tokens.
    """
    from taflor_server import api

    ref = SourceRef(PROVIDER_ID, ACTOR, str(document_id))
    with transaction.atomic():
        tables = Table.objects.filter(
            pk__in=api.objects_with_source(ref).values("table_id")
        ).order_by("pk")
        for table in tables:
            api.table_lock(table)
        document = (
            Document.objects.select_related("game").filter(pk=document_id).first()
        )
        if document is None or document.type != ACTOR or document.parent_id:
            return []
        changed = []
        if renamed:
            changed += api.rename_source(ref, document.name, old=old_name)
        declared = actor_types(document.game).get(document.subtype)
        if declared is None or document.system != document.game.system:
            return changed
        mapping = Mapping(document.system, document.subtype, declared)
        if mapping.health is None:
            return changed
        synced = api.sync_source(
            ref, {HEALTH: mapping.health_of(document.data)}, keys=(HEALTH,)
        )
        return changed + [token for token in synced if token not in changed]


def _shown_changed(document_id):
    """The name, the picture or the owners changed: the tokens are sent again."""
    from taflor_server import api

    ref = SourceRef(PROVIDER_ID, ACTOR, str(document_id))
    for token in api.objects_with_source(ref):
        api.object_changed(token)


def _actor_ids(change):
    document = change.document
    if change.action == store.DELETED:
        return [str(pk) for pk in change.deleted]
    if document.type != ACTOR or document.parent_id:
        return []
    return [str(document.pk)]


def _handle(changes):
    wanted = {}
    for change in changes:
        for pk in _actor_ids(change):
            wanted.setdefault(pk, []).append(change)
    linked = _linked(list(wanted))
    for pk in sorted(linked):
        for change in wanted[pk]:
            _apply(pk, change)


def _apply(pk, change):
    from taflor_server import api

    if change.action == store.DELETED:
        api.source_removed(SourceRef(PROVIDER_ID, ACTOR, pk))
    elif change.action == store.ACCESS:
        _shown_changed(pk)
    else:
        # A new name reaches the tokens as their own (``api.rename_source``), which sends
        # them again.
        sync_stored(pk, renamed=change.renamed, old_name=change.old_name)
        if change.picture:
            _shown_changed(pk)


@store.on_change
def document_changed(change):
    """A committed change of an actor that tokens link reaches them (``store.on_change``):
    health after a write, a new name as the tokens' own, the tokens sent again for a new
    picture or owners, the link gone after a delete. One query for a change no token links."""
    _handle([change])


document_changed.many = _handle
