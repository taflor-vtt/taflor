"""What a table's socket sends, without waiting for the person who reads it.

``TableConsumer`` is a synchronous consumer, and all of a process's consumers share one thread.
The ASGI server's ``send`` returns once the message is written, so a consumer that waited for it
would hold up every table as soon as one person's line is slower than what is on its way to them.
If that person then leaves, both could wait for each other for good: hypercorn hands over the
disconnect through a queue of ten messages, and only the waiting thread empties it.

``serve`` runs a consumer with an ``Outbox`` per connection instead. Its ``send`` puts the message
into a queue and returns at once, and a task of the connection's own writes the queue in order,
``accept`` and ``close`` included.

The queue has a limit. A connection that falls further behind is closed with ``FELL_BEHIND`` in
place of everything that still waited, and its consumer is told that the client went, so it leaves
its groups. The table's client connects again and gets the full state, as after any lost
connection. All connections of the process have a limit together too, so many slow ones don't use
up a small server's memory: beyond it each may keep only a little.

The client's messages are read on until the server reports the disconnect: if nobody
emptied hypercorn's queue, the connection would never end.
"""

import asyncio
import logging
from collections import deque

logger = logging.getLogger(__name__)

#: What may wait behind the message that is being written, per connection. The first message that
#: waits is always taken, so a large ``state`` gets through. 8 MiB hold a page of documents for each
#: of a socket's 20 subscriptions (5 MiB, ``documents.socket.PAGE_BYTES``) and 3 MiB of changes.
MAX_BYTES = 8 * 1024 * 1024
MAX_MESSAGES = 10_000
#: What may wait in all the process's outboxes together, and what one connection may still keep
#: beyond that.
MAX_TOTAL = 64 * 1024 * 1024
MAX_BYTES_WHEN_FULL = 1024 * 1024
#: The close code of a connection that fell too far behind ("try again later", IANA registry).
FELL_BEHIND = 1013


def size_of(message):
    """The bytes of a message's payload."""
    text = message.get("text")
    if text is not None:
        return len(text) if text.isascii() else len(text.encode())
    return len(message.get("bytes") or b"")


class Outbox:
    """One connection: the consumer's ``receive`` and ``send`` (see the module)."""

    #: The bytes in the queues of all outboxes. Only the event loop's thread changes it.
    total = 0

    def __init__(self, receive, send):
        self._receive = receive
        self._send = send
        self._queue = deque()
        #: The bytes in the queue.
        self._waiting = 0
        self._wake = asyncio.Event()
        #: The server's next message, which outlives a cancelled ``receive``.
        self._pending = None
        #: Set with the code when the outbox gives the connection up before the server does.
        self._given_up = asyncio.get_running_loop().create_future()
        #: Nothing more is taken: a close is in the queue, or the connection is given up.
        self.closed = False
        #: The server said that the client went.
        self.gone = False

    async def send(self, message):
        """Queue ``message``, and return without waiting for the client."""
        if self.closed or self.gone:
            return
        size = size_of(message)
        if message["type"] == "websocket.close":
            self.closed = True
        elif self._queue and (
            len(self._queue) >= MAX_MESSAGES or self._waiting + size > self._limit(size)
        ):
            logger.info(
                "Closed a websocket that fell behind (%s messages, %s bytes waiting)",
                len(self._queue),
                self._waiting,
            )
            self.give_up(FELL_BEHIND)
            message, size = {"type": "websocket.close", "code": FELL_BEHIND}, 0
        self._put(message, size)

    def _limit(self, size):
        """The bytes that may wait here when ``size`` more come."""
        return MAX_BYTES if Outbox.total + size <= MAX_TOTAL else MAX_BYTES_WHEN_FULL

    def _count(self, size):
        self._waiting += size
        Outbox.total += size

    def _put(self, message, size=0):
        self._queue.append((message, size))
        self._count(size)
        self._wake.set()

    def _clear(self):
        self._queue.clear()
        self._count(-self._waiting)

    def give_up(self, code):
        """Drop what waits and tell the consumer that the client went."""
        self.closed = True
        self._clear()
        if not self._given_up.done():
            self._given_up.set_result(code)

    async def write(self):
        """Write the queue in order, until a None (``finish``) or an error of the server."""
        while True:
            while not self._queue:
                self._wake.clear()
                await self._wake.wait()
            message, size = self._queue.popleft()
            self._count(-size)
            if message is None:
                return
            try:
                await self._send(message)
            except Exception as error:  # noqa: BLE001 - servers differ in what they raise
                if not isinstance(error, OSError):
                    logger.exception("Writing to a websocket failed")
                self.give_up(1006)
                return

    async def receive(self):
        """The client's next message, or its disconnect once the connection is given up."""
        await self._arrival(self._given_up)
        if self._given_up.done():
            return {"type": "websocket.disconnect", "code": self._given_up.result()}
        return self._take()

    async def _arrival(self, *others):
        """Wait for the server's next message or one of ``others``."""
        if self._pending is None:
            self._pending = asyncio.ensure_future(self._receive())
        await asyncio.wait(
            {self._pending, *others}, return_when=asyncio.FIRST_COMPLETED
        )

    def _take(self):
        message, self._pending = self._pending.result(), None
        self.gone = self.gone or message["type"] == "websocket.disconnect"
        return message

    async def finish(self, writer):
        """After the consumer has ended: write what it still said, and read on until the client
        went. A connection that was given up has only its close to write, and stays until then."""
        if not self._given_up.done():
            self._put(None)
        while not self.gone and not writer.done():
            await self._arrival(writer)
            if self._pending.done():
                self._take()

    def drop(self):
        """The connection has ended."""
        self.closed = True
        self._clear()
        if self._pending is not None:
            self._pending.cancel()


async def serve(app, scope, receive, send):
    """Run the ASGI websocket ``app`` with an ``Outbox`` between it and the server."""
    outbox = Outbox(receive, send)
    writer = asyncio.ensure_future(outbox.write())
    try:
        try:
            await app(scope, outbox.receive, outbox.send)
        except Exception:
            await outbox.finish(writer)
            raise
        await outbox.finish(writer)
    finally:
        # Also when the server cancels the connection: nothing waits then.
        writer.cancel()
        outbox.drop()
