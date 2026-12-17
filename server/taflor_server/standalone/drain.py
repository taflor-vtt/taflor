"""Closing the websockets of a hypercorn process before its supervisor restarts it
(``standalone.supervisor``).

Hypercorn's graceful shutdown waits for open connections and then cuts them, and a table's
client would see the connection drop. ``Drain`` is the ASGI middleware around the websocket
routes: it keeps the open connections, and ``drain()`` closes each with code 1012 (service
restart) and tells the consumer that the client went (``websocket.disconnect``), so it leaves
its groups as it does when a player closes the tab. The table's client connects again with its
usual backoff and gets the full state from the new process.

``watch()`` runs in each hypercorn process that a supervisor started, from the ASGI lifespan
startup: once a second it looks for ``restart/drain-<supervisor id>`` and drains when it
appears.
"""

import asyncio
import contextlib
import logging

from django.conf import settings

from taflor_server.standalone import restart

logger = logging.getLogger(__name__)

#: The close code of a server that restarts (RFC 6455, IANA registry).
SERVICE_RESTART = 1012
WATCH_SECONDS = 1.0
#: How long a connection gets to take the close. One whose client doesn't read can't, and the
#: supervisor stops the process after ``supervisor.DRAIN_SECONDS``.
CLOSE_SECONDS = 1.0


class Connection:
    """One websocket: the app's ``receive`` and ``send``, with a way to end it from outside."""

    def __init__(self, receive, send):
        self._receive = receive
        self._send = send
        self._injected = asyncio.Queue()
        self._pending = None
        self.accepted = False
        self.closed = False

    async def receive(self):
        """The next message from the client, or one ``close`` put in first."""
        if not self._injected.empty():
            return self._injected.get_nowait()
        if self._pending is None:
            self._pending = asyncio.ensure_future(self._receive())
        injected = asyncio.ensure_future(self._injected.get())
        done, _pending = await asyncio.wait(
            {self._pending, injected}, return_when=asyncio.FIRST_COMPLETED
        )
        if injected in done:
            # The client's next message stays pending for a later call.
            return injected.result()
        injected.cancel()
        message, self._pending = self._pending.result(), None
        return message

    async def send(self, message):
        if self.closed:
            # The drain closed it: what the consumer still sends has nowhere to go.
            return
        if message["type"] == "websocket.accept":
            self.accepted = True
        elif message["type"] == "websocket.close":
            self.closed = True
        await self._send(message)

    async def close(self, code):
        """Close the connection with ``code`` and tell the app the client went."""
        if self.accepted and not self.closed:
            self.closed = True
            with contextlib.suppress(Exception):
                await asyncio.wait_for(
                    self._send({"type": "websocket.close", "code": code}), CLOSE_SECONDS
                )
        await self._injected.put({"type": "websocket.disconnect", "code": code})

    def finish(self):
        if self._pending is not None:
            self._pending.cancel()


class Drain:
    """The ASGI middleware that keeps the open websockets (see the module)."""

    def __init__(self, app):
        self.app = app
        self.connections = set()
        self.draining = False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "websocket":
            await self.app(scope, receive, send)
            return
        if self.draining:
            # The client would connect to the process that stops: it tries again later.
            await receive()
            await send({"type": "websocket.close", "code": SERVICE_RESTART})
            return
        connection = Connection(receive, send)
        self.connections.add(connection)
        try:
            await self.app(scope, connection.receive, connection.send)
        finally:
            self.connections.discard(connection)
            connection.finish()

    async def drain(self, code=SERVICE_RESTART):
        """Close every open websocket with ``code``. How many."""
        self.draining = True
        connections = list(self.connections)
        # At the same time: one that doesn't read holds up no other.
        await asyncio.gather(*(connection.close(code) for connection in connections))
        return len(connections)


async def watch(middleware, supervisor, data_dir=None):
    """Drain ``middleware`` once ``restart/drain-<supervisor>`` appears, then go on looking
    (the process may live on when a restart fails later on)."""
    path = restart.drain_path(supervisor, data_dir or settings.TABLE_DATA_DIR)
    drained = False
    while True:
        exists = path.exists()
        if exists and not drained:
            count = await middleware.drain()
            logger.info("Closed %s websockets for the restart", count)
        elif drained and not exists:
            middleware.draining = False
        drained = exists
        await asyncio.sleep(WATCH_SECONDS)
