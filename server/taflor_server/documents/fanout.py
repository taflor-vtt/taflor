"""Document changes to the sockets (SPEC §6.6, §6.7).

Every committed change of the store (``store.on_change``) goes to one channel group per game,
``game-<id>-docs``, which only the sockets of tables with the capability ``docs`` join
(``socket.DocSocket``). The event carries what a socket needs to decide on its own, without
a query: the document's place (system, type, subtype, parent) for its subscriptions, the
access of its top-level document (owner, ``default_access``, the access rows) for the
reader's level, and the document shaped once per level that differs (observer and owner
see the same, limited sees less). The socket adds ``access`` and sends.

Upserts of one document go out at most every ``COALESCE_SECONDS``, carrying its latest
revision: a change within that time after the last one waits, and when the time is up the
document is read again and sent once. The writer's own answer doesn't wait: the socket
sends it at once (``socket.DocSocket``), and the immediate event skips that socket.
Deletes and access changes are never held back.

An access change sends only the document's place and its new access. Each socket works out
the levels of the document and its embedded documents and reads the ones it must send
again (a reader whose level rose, or dropped to limited).
"""

import contextvars
import json
import logging
import threading
import time

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import connections

from taflor_server import locks
from taflor_server.documents import access, errors, schemas, store
from taflor_server.models import Document, DocumentAccess

logger = logging.getLogger(__name__)

EVENT = "doc.event"
UPSERT = "upsert"
DELETE = "delete"
ACCESS = "access"
#: The least time between two broadcasts of one document's upserts (§6.6).
COALESCE_SECONDS = 0.25

#: The channel name of the socket whose handler is writing: its answer is sent directly,
#: so the immediate broadcast skips it.
writer = contextvars.ContextVar("doc_writer", default=None)


def group(game_id):
    """The channel group of a game's documents."""
    return f"game-{game_id}-docs"


def _send(game_id, event):
    async_to_sync(get_channel_layer().group_send)(group(game_id), event)


async def _send_all(events):
    layer = get_channel_layer()
    for game_id, event in events:
        await layer.group_send(group(game_id), event)


def _send_many(events):
    """Send ``[(game id, event)]`` in one pass of the event loop, not one each."""
    if events:
        async_to_sync(_send_all)(events)


def limited_keys(document, lock=None, game=None):
    """The data keys a ``limited`` reader of ``document`` sees, from its schema in the
    lock of its ``game`` (``lock``, else the current one or the game's), or none when the
    type can't be resolved."""
    game = game or document.game
    if lock is None:
        lock = locks.current()
        if lock is None or lock.game_pk != game.pk:
            lock = locks.resolve(game)
    try:
        return schemas.entry(
            game, lock, document.system, document.type, document.subtype
        ).limited_keys
    except errors.DocumentError:
        return frozenset()


def place(document):
    """What a subscription matches a document by."""
    return {
        "system": document.system,
        "type": document.type,
        "subtype": document.subtype,
        "parent": str(document.parent_id) if document.parent_id else None,
    }


def access_of(document):
    """The access of ``document``'s top-level document, which every reader's level comes
    from (``access.level``): owner, ``default_access`` and the access rows, user ids as
    strings (channel layers want string keys)."""
    top = document.parent if document.parent_id else document
    rows = DocumentAccess.objects.filter(document_id=top.pk).values_list(
        "user_id", "level"
    )
    return {
        "owner": top.owner_id,
        "default_access": top.default_access,
        "rows": {str(user_id): level for user_id, level in rows},
    }


def shapes(document, keys):
    """``document`` shaped for an observer or owner (``full``) and for a limited reader,
    as JSON objects without ``access``, which the socket puts in front (``message``).
    Encoded here once per change, not once per socket: a document is up to 256 KiB."""
    found = {}
    for name, level, limited in (
        ("full", access.OBSERVER, frozenset()),
        ("limited", access.LIMITED, keys),
    ):
        shape = access.shape(document, level, limited)
        del shape["access"]
        found[name] = json.dumps(shape)
    return found


def message(encoded, level):
    """The text of ``doc.upserted`` with a document ``shapes`` encoded and the reader's
    ``level``."""
    return f'{{"type": "doc.upserted", "doc": {{"access": {int(level)}, {encoded[1:]}}}'


def access_of_many(documents):
    """``access_of`` of each of ``documents`` by id, from two queries. A document whose
    parent is gone (deleted since, with it) is left out."""
    tops = {document.parent_id or document.pk for document in documents}
    own = {document.pk: document for document in documents if not document.parent_id}
    parents = Document.objects.filter(pk__in=tops - set(own)).only(
        "pk", "owner_id", "default_access"
    )
    top_rows = {**own, **{parent.pk: parent for parent in parents}}
    rows = {}
    for document_id, user_id, level in DocumentAccess.objects.filter(
        document_id__in=tops
    ).values_list("document_id", "user_id", "level"):
        rows.setdefault(document_id, {})[str(user_id)] = level
    found = {}
    for document in documents:
        top_id = document.parent_id or document.pk
        top = top_rows.get(top_id)
        if top is None:
            continue
        found[document.pk] = {
            "owner": top.owner_id,
            "default_access": top.default_access,
            "rows": rows.get(top_id, {}),
        }
    return found


def upsert_event(document, keys=None, exclude=None, access=None):
    if keys is None:
        keys = limited_keys(document)
    return {
        "type": EVENT,
        "kind": UPSERT,
        "id": str(document.pk),
        "revision": document.revision,
        "exclude": exclude,
        "place": place(document),
        "access": access_of(document) if access is None else access,
        "shapes": shapes(document, keys),
    }


class Coalescer:
    """At most one upsert broadcast per document every ``interval`` seconds. ``clock``
    and ``schedule(delay, function)`` are replaceable for tests."""

    def __init__(self, interval=None, clock=time.monotonic, schedule=None):
        self.interval = interval
        self.clock = clock
        self.schedule = schedule or self._timer
        self.last = {}
        self.pending = set()
        self.lock = threading.Lock()

    @staticmethod
    def _timer(delay, function):
        timer = threading.Timer(delay, function)
        timer.daemon = True
        timer.start()

    def offer(self, document_id):
        """Whether an upsert of ``document_id`` may go out now. If not, one is scheduled
        for when the interval is up, unless one is already."""
        interval = COALESCE_SECONDS if self.interval is None else self.interval
        if interval <= 0:
            return True
        with self.lock:
            now = self.clock()
            last = self.last.get(document_id)
            if last is None or now - last >= interval:
                self.last[document_id] = now
                if len(self.last) > 4096:
                    self.last = {
                        key: at for key, at in self.last.items() if now - at < interval
                    }
                return True
            if document_id not in self.pending:
                self.pending.add(document_id)
                self.schedule(interval - (now - last), lambda: self.fire(document_id))
            return False

    def fire(self, document_id):
        """Send the document as it is now: the latest revision of the changes held back."""
        with self.lock:
            self.pending.discard(document_id)
            self.last[document_id] = self.clock()
        try:
            document = (
                Document.objects.select_related("game", "parent")
                .filter(pk=document_id)
                .first()
            )
            if document is not None:
                _send(document.game_id, upsert_event(document))
        except Exception:
            logger.exception("A held back document broadcast failed")
        finally:
            if threading.current_thread() is not threading.main_thread():
                # A timer's thread: its connection would stay open otherwise.
                connections.close_all()


coalescer = Coalescer()


@store.on_change
def broadcast(change):
    """Send a committed change to the game's document sockets (``store.on_change``)."""
    document = change.document
    if change.action == store.DELETED:
        _send(
            document.game_id,
            {
                "type": EVENT,
                "kind": DELETE,
                "ids": [str(pk) for pk in change.deleted],
            },
        )
        return
    if change.action == store.ACCESS:
        _send(
            document.game_id,
            {
                "type": EVENT,
                "kind": ACCESS,
                "id": str(document.pk),
                "revision": document.revision,
                "place": place(document),
                "access": access_of(document),
                # Its embedded documents, whose access is its own.
                "children": [
                    [str(child.pk), place(child), child.revision]
                    for child in Document.objects.filter(parent_id=document.pk).only(
                        "pk", "system", "type", "subtype", "parent_id", "revision"
                    )
                ],
            },
        )
        return
    if coalescer.offer(document.pk):
        _send(
            document.game_id,
            upsert_event(document, change.limited_keys, exclude=writer.get()),
        )


def broadcast_many(changes):
    """``broadcast`` for many committed changes at once (``store.notify_many``): the
    upserts with their access read in two queries and sent in one pass. One whose parent
    was deleted since goes out with its deletion, not here."""
    upserts = []
    for change in changes:
        if change.action != store.UPSERTED:
            broadcast(change)
        elif coalescer.offer(change.document.pk):
            upserts.append(change)
    access = access_of_many([change.document for change in upserts])
    exclude = writer.get()
    _send_many(
        [
            (
                change.document.game_id,
                upsert_event(
                    change.document,
                    change.limited_keys,
                    exclude=exclude,
                    access=access[change.document.pk],
                ),
            )
            for change in upserts
            if change.document.pk in access
        ]
    )


broadcast.many = broadcast_many
