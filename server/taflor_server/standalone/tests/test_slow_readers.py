"""One person's slow or dead line, on a real hypercorn: the others go on, and the server ends."""

import asyncio
import base64
import os
import socket
import struct
import time
from unittest import mock

from django.test import SimpleTestCase
from hypercorn.asyncio import serve
from hypercorn.config import Config

from taflor_server import outbox
from taflor_server.consumers import TableConsumer
from taflor_server.standalone import drain

PAGE = 4_000_000


class Talker(TableConsumer):
    """The table's consumer without a table: "ping" gets a pong, anything else 4 MB."""

    left = []

    def connect(self):
        self.accept()

    def receive(self, text_data=None, bytes_data=None):
        self.send(text_data="pong" if text_data == "ping" else "x" * PAGE)

    def disconnect(self, code):
        Talker.left.append(code)


class Client:
    """A websocket client that reads only when it is told to."""

    made = []

    @classmethod
    async def connect(cls, port):
        self, loop = cls(), asyncio.get_running_loop()
        self.socket = socket.socket()
        cls.made.append(self)
        # The system would otherwise take in much of what the client doesn't read.
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
        self.socket.setblocking(False)
        await loop.sock_connect(self.socket, ("127.0.0.1", port))
        key = base64.b64encode(os.urandom(16)).decode()
        head = (
            f"GET /ws/table/1/ HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        await loop.sock_sendall(self.socket, head.encode())
        self.data = b""
        while b"\r\n\r\n" not in self.data:
            await self.more()
        self.data = self.data.split(b"\r\n\r\n", 1)[1]
        return self

    async def more(self):
        chunk = await asyncio.get_running_loop().sock_recv(self.socket, 65536)
        if not chunk:
            raise ConnectionError("closed")
        self.data += chunk

    async def say(self, text):
        # Masked with zeros: the text as it is.
        frame = bytes([0x81, 0x80 | len(text)]) + bytes(4) + text.encode()
        await asyncio.get_running_loop().sock_sendall(self.socket, frame)

    async def ping(self):
        """Seconds until the pong, the only short message the client gets."""
        start = time.monotonic()
        await self.say("ping")
        while len(self.data) < 6:
            await self.more()
        frame, self.data = self.data[:6], self.data[6:]
        assert frame == b"\x81\x04pong", frame
        return time.monotonic() - start

    def leave(self):
        """Gone without a word, as when the browser is killed."""
        if self.socket.fileno() == -1:
            return
        linger = struct.pack("ii", 1, 0)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
        self.socket.close()


class SlowReaderTests(SimpleTestCase):
    def serving(self, scenario):
        """Run ``scenario(port, middleware)`` on a server, which then stops in time."""

        async def main():
            middleware = drain.Drain(Talker.as_asgi())

            async def app(scope, receive, send):
                if scope["type"] == "lifespan":
                    while True:
                        kind = (await receive())["type"]
                        await send({"type": f"{kind}.complete"})
                        if kind == "lifespan.shutdown":
                            return
                await middleware(scope, receive, send)

            listening = socket.create_server(("127.0.0.1", 0))
            config, stop = Config(), asyncio.Event()
            config.bind = [f"fd://{listening.fileno()}"]
            config.errorlog = None
            server = asyncio.create_task(
                serve(app, config, mode="asgi", shutdown_trigger=stop.wait)
            )
            port = listening.getsockname()[1]
            try:
                await asyncio.wait_for(scenario(port, middleware), 20)
            finally:
                # The loop doesn't end while a client holds a connection (a failed test).
                for client in Client.made:
                    client.leave()
            stop.set()
            # As on SIGTERM. Hypercorn gives open connections 3 s.
            await asyncio.wait_for(server, 10)
            listening.detach()

        Talker.left.clear()
        Client.made.clear()
        asyncio.run(main())

    def test_the_others_go_on_beside_a_reader_that_stands_still_and_after_it_left(self):
        async def scenario(port, middleware):
            stuck, other = await Client.connect(port), await Client.connect(port)
            for _ in range(3):
                await stuck.say("page")
            self.assertLess(await other.ping(), 1)
            # More than hypercorn's queue holds, so that its place for the disconnect is taken.
            for _ in range(30):
                await stuck.say("ping")
            self.assertLess(await other.ping(), 1)
            stuck.leave()
            self.assertLess(await other.ping(), 1)
            self.assertLess(await (await Client.connect(port)).ping(), 1)
            while len(middleware.connections) > 2:
                await asyncio.sleep(0.01)
            self.assertEqual(Talker.left, [1006])

        self.serving(scenario)

    def test_readers_that_fall_behind_hold_no_more_than_the_limit(self):
        async def scenario(port, middleware):
            stuck = [await Client.connect(port) for _ in range(4)]
            other = await Client.connect(port)
            for client in stuck:
                for _ in range(8):
                    await client.say("page")
            while len(Talker.left) < len(stuck):
                self.assertLess(await other.ping(), 1)
                for box in boxes:
                    self.assertLessEqual(box._waiting, outbox.MAX_BYTES)
            self.assertEqual(Talker.left, [outbox.FELL_BEHIND] * len(stuck))
            # Only the message on its way is left, with the close behind it.
            self.assertEqual([box._waiting for box in boxes], [0] * len(boxes))

        boxes = []
        original = outbox.Outbox.__init__

        def noted(box, *args):
            original(box, *args)
            boxes.append(box)

        with mock.patch.object(outbox.Outbox, "__init__", noted):
            self.serving(scenario)

    def test_a_restart_closes_the_others_at_once(self):
        written, told = [], []

        async def stuck(message):
            await asyncio.Event().wait()

        async def reads(message):
            written.append(message)

        async def scenario():
            middleware = drain.Drain(None)
            connections = [
                drain.Connection(asyncio.Event().wait, send) for send in (stuck, reads)
            ]
            for connection in connections:
                connection.accepted = True
            middleware.connections = connections
            draining = asyncio.create_task(middleware.drain())
            told.append(await connections[1].receive())
            self.assertFalse(draining.done())
            # The one that stands still holds it up no longer than CLOSE_SECONDS.
            self.assertEqual(await draining, 2)
            told.append(await connections[0].receive())

        with mock.patch.object(drain, "CLOSE_SECONDS", 0.05):
            asyncio.run(asyncio.wait_for(scenario(), 5))
        self.assertEqual(written, [{"type": "websocket.close", "code": 1012}])
        self.assertEqual(told, [{"type": "websocket.disconnect", "code": 1012}] * 2)
