"""The ``doc.*`` messages of a table's socket (SPEC §6.6).

``TableConsumer`` hands every ``doc.*`` message to its socket's ``DocSocket`` after the
checks every message passes (membership, the viewer rule, the capability ``docs``), and
every event of the game's document group (``fanout``) to ``DocSocket.event``. Only a
socket of a table with ``docs`` has one, and only that socket joins the group.

A socket holds up to ``MAX_SUBSCRIPTIONS`` subscriptions, each named by the ``request`` of
its ``doc.subscribe``. The first answer is ``doc.subscribed`` with up to ``PAGE`` documents
and a ``cursor`` for the rest, which the client asks for with the same ``request`` and
``query``: the same subscription, not a new one. Changes of the documents a subscription
matches follow as ``doc.upserted`` and ``doc.deleted``.

The socket remembers the level it last sent each document at (``known``), only for
documents its subscriptions match. So a reader who loses access gets ``doc.deleted``, and
one whose level changes gets the document again in the new shape. A document it never sent
isn't deleted for it.

Events of different writes may arrive in another order than their commits: an upsert
shaped under the old access can come after the access change that took the reader's access
away, or after the delete. Every change gives the document a new revision (an access change
too, ``access.set_access``), so the socket keeps the last revision it saw of each document
(``seen``, a deleted one forever) and drops an upsert that isn't newer. ``seen`` keeps the
``SEEN_MAX`` documents seen last: a late event is late by milliseconds, not by thousands of
other documents.

Reads are bounded too: a ``doc.subscribed`` page holds at most ``PAGE`` documents and
``PAGE_BYTES`` of them, and ``doc.subscribe`` and ``doc.get`` together are limited to
``READ_LIMIT`` per ``READ_WINDOW`` seconds per socket, like ``doc.update`` (§6.7). The further
pages of a cut answer are limited on their own, to ``PAGE_LIMIT``.

Writes go through ``store`` and ``access.set_access``. The writer's socket gets its answer
(``doc.upserted`` or ``doc.deleted`` with ``request``) at once, and the other sockets get
the change through the group (``fanout``). ``doc.update`` is limited to
``UPDATE_LIMIT`` per ``UPDATE_WINDOW`` seconds per socket (§6.7), and ``doc.create`` to
``CREATE_LIMIT`` per ``CREATE_WINDOW`` on its own.
"""

import math
import time
import uuid
from collections import OrderedDict, deque

from asgiref.sync import async_to_sync
from django.utils.translation import gettext as _
from taflor_protocol import validator

from taflor_server import protocol
from taflor_server.documents import access, fanout, store
from taflor_server.host import ROLE_GM
from taflor_server.models import Document
from taflor_server.protocol import ProtocolError

#: The client's ``doc.*`` messages and the method of ``DocSocket`` that handles each.
HANDLERS = {
    "doc.subscribe": "subscribe",
    "doc.unsubscribe": "unsubscribe",
    "doc.get": "get",
    "doc.create": "create",
    "doc.update": "update",
    "doc.delete": "delete",
    "doc.access": "set_access",
}
#: What a viewer may send: reading, never writing (§6.6).
READS = ("doc.subscribe", "doc.unsubscribe", "doc.get")
SCHEMAS = {name: validator(f"protocol/v3/client/{name}.json") for name in HANDLERS}
#: The most subscriptions of one socket (§6.6).
MAX_SUBSCRIPTIONS = 20
#: The most documents of one ``doc.subscribed`` (§6.6).
PAGE = store.QUERY_MAX
#: The most stored bytes of the documents of one ``doc.subscribed``, past its first document. Less
#: than an HTTP page (``store.PAGE_BYTES``): everything else the socket sends waits behind it, the
#: answers to its pings too.
PAGE_BYTES = 256 * 1024
#: ``doc.update`` per socket: at most this many in ``UPDATE_WINDOW`` seconds (§6.7).
UPDATE_LIMIT = 10
#: The rate limits' clock, which tests set.
clock = time.monotonic
UPDATE_WINDOW = 1.0
#: ``doc.create`` per socket (§6.7). The table's "New …" entries and a sheet create one
#: document at a time; an import writes without a socket.
CREATE_LIMIT = 10
CREATE_WINDOW = 1.0
#: ``doc.subscribe`` and ``doc.get`` per socket, together (§6.7).
READ_LIMIT = 10
#: The further pages of cut answers per socket and ``READ_WINDOW``: ``READ_LIMIT`` times 4 MiB, the
#: page of 1.7, in pages of ``PAGE_BYTES``.
PAGE_LIMIT = 160
READ_WINDOW = 1.0
#: How many documents' last revisions a socket keeps.
SEEN_MAX = 4096
#: The revision of a deleted document: no upsert of it is newer.
GONE = math.inf
_PLACE_KEYS = ("system", "type", "subtype", "parent")


def _matches(query, document_id, place):
    ids = query.get("ids")
    if ids is not None and document_id not in ids:
        return False
    return all(key not in query or query[key] == place[key] for key in _PLACE_KEYS)


class DocSocket:
    """The document side of one table socket (``TableConsumer.docs``)."""

    def __init__(self, consumer):
        self.consumer = consumer
        #: request -> query
        self.subscriptions = {}
        #: document id -> (level sent, place)
        self.known = {}
        self.update_times = deque(maxlen=UPDATE_LIMIT)
        self.create_times = deque(maxlen=CREATE_LIMIT)
        self.read_times = deque(maxlen=READ_LIMIT)
        self.page_times = deque(maxlen=PAGE_LIMIT)
        #: document id -> the last revision this socket saw of it
        self.seen = OrderedDict()
        #: (system, type, subtype) -> the data keys a limited reader sees, in ``_keys_of``
        self._keys = {}
        self._keys_of = None

    # -- the socket's life ---------------------------------------------------------------

    @property
    def game(self):
        return self.consumer.table.game

    @property
    def group(self):
        return fanout.group(self.consumer.table.game_id)

    def join(self):
        layer = self.consumer.channel_layer
        async_to_sync(layer.group_add)(self.group, self.consumer.channel_name)

    def leave(self):
        layer = self.consumer.channel_layer
        async_to_sync(layer.group_discard)(self.group, self.consumer.channel_name)

    # -- helpers -------------------------------------------------------------------------

    @property
    def user(self):
        return self.consumer.user

    @property
    def role(self):
        return self.consumer.role

    def send(self, message):
        self.consumer.send_json(message)

    def limited_keys(self, document):
        lock = self.consumer.plugin_lock
        if lock is not self._keys_of:
            self._keys, self._keys_of = {}, lock
        key = (document.system, document.type, document.subtype)
        found = self._keys.get(key)
        if found is None:
            found = fanout.limited_keys(document, lock, self.game)
            self._keys[key] = found
        return found

    def shape(self, document, level):
        return access.shape(document, level, self.limited_keys(document))

    def matches(self, document_id, place):
        """Whether one of the subscriptions covers the document."""
        return any(
            _matches(query, document_id, place) for query in self.subscriptions.values()
        )

    def remember(self, document, level):
        """Note what the socket sent of ``document``, if a subscription covers it."""
        document_id, place = str(document.pk), fanout.place(document)
        self.note(document_id, document.revision)
        if self.matches(document_id, place):
            self.known[document_id] = (level, place)

    def note(self, document_id, revision):
        """Whether ``revision`` is newer than the last one seen of the document; it is
        noted if so."""
        last = self.seen.get(document_id)
        if last is not None and last >= revision:
            return False
        self.seen[document_id] = revision
        self.seen.move_to_end(document_id)
        if len(self.seen) > SEEN_MAX:
            self.seen.popitem(last=False)
        return True

    @staticmethod
    def throttle(times, limit, window, message):
        now = clock()
        if len(times) >= limit and now - times[-limit] < window:
            raise ProtocolError(message, code=protocol.RATE_LIMITED)
        times.append(now)

    def level_from(self, found):
        """The reader's level from a document's access as an event carries it."""
        if self.role == ROLE_GM:
            return access.OWNER
        pk = access._user_pk(self.user)
        if pk is None:
            return access.NONE
        own = (
            access.OWNER
            if found["owner"] == pk
            else found["rows"].get(str(pk), access.NONE)
        )
        return access.combine(own, found["default_access"], self.role)

    # -- client messages -----------------------------------------------------------------

    def handle(self, content):
        message_type = content["type"]
        error = next(iter(SCHEMAS[message_type].iter_errors(content)), None)
        if error is not None:
            raise ProtocolError(_("invalid %(type)s") % {"type": message_type})
        getattr(self, HANDLERS[message_type])(content)

    def reading(self, further=False):
        self.throttle(
            self.page_times if further else self.read_times,
            PAGE_LIMIT if further else READ_LIMIT,
            READ_WINDOW,
            _("too many document reads, slow down"),
        )

    def subscribe(self, content):
        request, query = content["request"], content["query"]
        cursor = content.get("cursor")
        self.reading(further=cursor is not None)
        after = None
        if cursor is not None:
            if self.subscriptions.get(request) != query:
                raise ProtocolError(_("this cursor belongs to no open subscription"))
            try:
                after = uuid.UUID(cursor)
            except ValueError:
                raise ProtocolError(_("invalid cursor")) from None
        elif (
            request not in self.subscriptions
            and len(self.subscriptions) >= MAX_SUBSCRIPTIONS
        ):
            raise ProtocolError(
                _("a socket holds at most %(max)s subscriptions")
                % {"max": MAX_SUBSCRIPTIONS}
            )
        replaced = self.subscriptions.get(request) not in (None, query)
        self.subscriptions[request] = query
        if replaced:
            self.forget_unmatched()
        found, cursor = store.page(
            self.game,
            self.user,
            self.role,
            system=query.get("system"),
            type=query.get("type"),
            subtype=query.get("subtype"),
            parent=query.get("parent", store.DEFAULT),
            ids=query.get("ids"),
            after=after,
            limit=PAGE,
            max_bytes=PAGE_BYTES,
        )
        docs = []
        for document, level in found:
            docs.append(self.shape(document, level))
            self.remember(document, level)
        self.send(
            {
                "type": "doc.subscribed",
                "request": request,
                "docs": docs,
                "cursor": cursor,
            }
        )

    def unsubscribe(self, content):
        self.subscriptions.pop(content["request"], None)
        self.forget_unmatched()

    def forget_unmatched(self):
        """Forget the documents no subscription covers any more."""
        self.known = {
            document_id: (level, place)
            for document_id, (level, place) in self.known.items()
            if self.matches(document_id, place)
        }

    def get(self, content):
        self.reading()
        document, level = store.get(self.game, self.user, self.role, content["id"])
        self.note(str(document.pk), document.revision)
        self.send(
            {
                "type": "doc.got",
                "request": content["request"],
                "doc": self.shape(document, level),
            }
        )

    def answer(self, request, document):
        """The writer's ``doc.upserted``, at once (§6.6)."""
        level = access.level(document, self.user, self.role)
        self.send(
            {
                "type": "doc.upserted",
                "request": request,
                "doc": self.shape(document, level),
            }
        )
        self.remember(document, level)

    def writing(self):
        """Mark this socket as the writer, so the immediate broadcast skips it."""
        return fanout.writer.set(self.consumer.channel_name)

    def create(self, content):
        self.throttle(
            self.create_times,
            CREATE_LIMIT,
            CREATE_WINDOW,
            _("too many new documents, slow down"),
        )
        fields = content["doc"]
        token = self.writing()
        try:
            document = store.create(
                self.game,
                self.user,
                self.role,
                system=fields["system"],
                type=fields["type"],
                subtype=fields.get("subtype"),
                name=fields["name"],
                data=fields["data"],
                parent=fields.get("parent"),
            )
        finally:
            fanout.writer.reset(token)
        self.answer(content["request"], document)

    def update(self, content):
        self.throttle(
            self.update_times,
            UPDATE_LIMIT,
            UPDATE_WINDOW,
            _("too many document changes, slow down"),
        )
        token = self.writing()
        try:
            document = store.update(
                self.game,
                self.user,
                self.role,
                content["id"],
                base=content["base"],
                operations=content["patch"],
            )
        finally:
            fanout.writer.reset(token)
        self.answer(content["request"], document)

    def delete(self, content):
        deleted = store.delete(self.game, self.user, self.role, content["id"])
        for document_id in deleted:
            self.known.pop(str(document_id), None)
            self.note(str(document_id), GONE)
        self.send(
            {
                "type": "doc.deleted",
                "id": str(deleted[0]),
                "request": content["request"],
            }
        )

    def set_access(self, content):
        fields = {
            key: content[key]
            for key in ("owner", "default_access", "users")
            if key in content
        }
        members = [
            member.user_id
            for member in self.consumer.shaper.host.members(self.consumer.table)
        ]
        change = access.set_access(
            self.game, self.user, self.role, content["id"], members=members, **fields
        )
        self.answer(content["request"], change.document)

    # -- events of the game's document group ---------------------------------------------

    def event(self, event):
        kind = event["kind"]
        if kind == fanout.DELETE:
            for document_id in event["ids"]:
                self.note(document_id, GONE)
                if self.known.pop(document_id, None) is not None:
                    self.send({"type": "doc.deleted", "id": document_id})
        elif kind == fanout.UPSERT:
            if event.get("exclude") != self.consumer.channel_name:
                self.upserted(event)
        elif kind == fanout.ACCESS:
            self.access_changed(event)

    def lost(self, document_id):
        """The reader can't read the document any more: ``doc.deleted`` if they had it."""
        if self.known.pop(document_id, None) is not None:
            self.send({"type": "doc.deleted", "id": document_id})

    def upserted(self, event):
        document_id, place = event["id"], event["place"]
        if not self.matches(document_id, place):
            return
        if not self.note(document_id, event["revision"]):
            return  # shaped before a change the socket already got: stale
        level = self.level_from(event["access"])
        if level == access.NONE:
            self.lost(document_id)
            return
        shape = event["shapes"]["full" if level >= access.OBSERVER else "limited"]
        self.consumer.send(text_data=fanout.message(shape, level))
        self.known[document_id] = (level, place)

    def access_changed(self, event):
        """A document's access changed: its readers' levels, and those of its embedded
        documents, are worked out again. Those that changed are read and sent again."""
        candidates = [(event["id"], event["place"], event["revision"])]
        candidates += [tuple(child) for child in event["children"]]
        # Older events of these documents are stale from now on, a GM's too.
        fresh = {
            document_id: self.note(document_id, revision)
            for document_id, _place, revision in candidates
        }
        if self.role == ROLE_GM:
            return
        level = self.level_from(event["access"])
        resend = []
        for document_id, place, _revision in candidates:
            if not fresh[document_id] or not self.matches(document_id, place):
                continue
            if level == access.NONE:
                self.lost(document_id)
                continue
            sent = self.known.get(document_id)
            if sent is None or sent[0] != level:
                resend.append(document_id)
        if not resend:
            return
        documents = Document.objects.filter(
            game_id=self.consumer.table.game_id, pk__in=resend
        ).select_related("parent")
        for document in documents:
            self.send({"type": "doc.upserted", "doc": self.shape(document, level)})
            self.remember(document, level)
