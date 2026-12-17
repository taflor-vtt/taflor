"""A table's socket never waits for the person who reads it (``outbox``)."""

import asyncio
from unittest import mock

from django.test import SimpleTestCase

from taflor_server import outbox

GONE = {"type": "websocket.disconnect", "code": 1006}
CONNECT = {"type": "websocket.connect"}


def text(value):
    return {"type": "websocket.send", "text": value}


class Server:
    """The ASGI server's side: ``receive`` from a queue, ``send`` held while ``reads`` is clear."""

    def __init__(self):
        self.arriving = asyncio.Queue()
        self.reads = asyncio.Event()
        self.written = []

    async def receive(self):
        return await self.arriving.get()

    async def send(self, message):
        await self.reads.wait()
        self.written.append(message)

    def serve(self, app):
        return asyncio.create_task(outbox.serve(app, {}, self.receive, self.send))


async def settle():
    for _ in range(20):
        await asyncio.sleep(0)


class OutboxTests(SimpleTestCase):
    def run_app(self, app, scenario):
        async def main():
            server = Server()
            task = server.serve(app)
            try:
                await asyncio.wait_for(scenario(server, task), 5)
            finally:
                task.cancel()

        asyncio.run(main())

    def test_sending_waits_for_nobody_and_keeps_the_order(self):
        sent = [{"type": "websocket.accept"}, *(text(str(i)) for i in range(50))]
        sent.append({"type": "websocket.close", "code": 4403})

        async def app(scope, receive, send):
            for message in sent:
                await send(message)
            # Nothing goes out after the close.
            await send(text("late"))
            done.set()
            while (await receive())["type"] != "websocket.disconnect":
                pass

        async def scenario(server, task):
            await settle()
            self.assertTrue(done.is_set())
            self.assertEqual(server.written, [])
            server.reads.set()
            await settle()
            self.assertEqual(server.written, sent)
            server.arriving.put_nowait(GONE)
            await task

        done = asyncio.Event()
        self.run_app(app, scenario)

    def falls_behind(self, messages, taken):
        """``messages`` sent to a client that reads nothing: closed after ``taken``."""
        got = []

        async def app(scope, receive, send):
            await receive()
            for message in messages:
                await send(message)
                # The first one is on its way, the others wait behind it.
                await settle()
            while True:
                got.append(await receive())
                if got[-1]["type"] == "websocket.disconnect":
                    return

        async def scenario(server, task):
            server.arriving.put_nowait(CONNECT)
            while not got:
                await asyncio.sleep(0)
            # The consumer leaves at once, and the close waits for the line.
            self.assertEqual(got, [{**GONE, "code": outbox.FELL_BEHIND}])
            self.assertEqual(server.written, [])
            # What the client still says is taken from the server until the connection ends.
            for _ in range(30):
                server.arriving.put_nowait({"type": "websocket.receive", "text": "x"})
            await settle()
            while not server.arriving.empty():
                await asyncio.sleep(0)
            server.reads.set()
            await settle()
            self.assertEqual(
                server.written,
                [
                    *messages[:taken],
                    {"type": "websocket.close", "code": outbox.FELL_BEHIND},
                ],
            )
            self.assertFalse(task.done())
            server.arriving.put_nowait(GONE)
            await task

        self.run_app(app, scenario)

    def test_too_many_bytes_close_the_connection(self):
        with mock.patch.object(outbox, "MAX_BYTES", 10):
            self.falls_behind([text("a"), text("ääää"), text("bbb")], 1)

    def test_too_many_messages_close_the_connection(self):
        with mock.patch.object(outbox, "MAX_MESSAGES", 2):
            self.falls_behind([text("a"), text("b"), text("c"), text("d")], 1)

    def test_all_connections_have_a_limit_together(self):
        """Beyond it a connection keeps only a little, and what ends gives its place back."""

        def boxes(count):
            return [
                outbox.Outbox(Server().receive, Server().send) for _ in range(count)
            ]

        async def main():
            before = outbox.Outbox.total
            full, small = boxes(2)
            for _ in range(3):
                await full.send(text("x" * 10))
            await small.send(text("y"))
            self.assertEqual(outbox.Outbox.total - before, 31)
            # There is no room left: the small one goes on, the one that holds much is closed.
            await small.send(text("yy"))
            self.assertFalse(small.closed)
            await full.send(text("x"))
            self.assertTrue(full.closed)
            self.assertEqual(outbox.Outbox.total - before, 3)
            # There is room again.
            await small.send(text("y" * 20))
            self.assertFalse(small.closed)
            for box in (full, small, small):
                box.drop()
            self.assertEqual(outbox.Outbox.total, before)

        with (
            mock.patch.object(outbox, "MAX_BYTES", 30),
            mock.patch.object(outbox, "MAX_TOTAL", 31),
            mock.patch.object(outbox, "MAX_BYTES_WHEN_FULL", 5),
        ):
            asyncio.run(main())

    def test_one_message_over_the_limit_gets_through(self):
        async def app(scope, receive, send):
            await send(text("protocol"))
            await settle()
            await send(text("state" * 10))
            await receive()

        async def scenario(server, task):
            await settle()
            await settle()
            server.reads.set()
            await settle()
            self.assertEqual(server.written, [text("protocol"), text("state" * 10)])
            server.arriving.put_nowait(GONE)
            await task

        with mock.patch.object(outbox, "MAX_BYTES", 10):
            self.run_app(app, scenario)

    def test_what_a_failing_consumer_said_is_still_written(self):
        async def app(scope, receive, send):
            await send(text("last words"))
            raise LookupError("broken")

        async def scenario(server, task):
            await settle()
            self.assertFalse(task.done())
            server.reads.set()
            with self.assertRaises(LookupError):
                await task
            self.assertEqual(server.written, [text("last words")])

        self.run_app(app, scenario)

    def test_a_server_that_can_not_write_ends_the_consumer(self):
        got = []

        async def app(scope, receive, send):
            await send(text("a"))
            got.append(await receive())

        async def scenario(server, task):
            await task
            self.assertEqual(got, [GONE])

        with mock.patch.object(Server, "send", side_effect=ConnectionResetError):
            self.run_app(app, scenario)

    def test_the_client_going_ends_it_while_a_message_is_stuck(self):
        async def app(scope, receive, send):
            await send(text("stuck"))
            await receive()

        async def scenario(server, task):
            await settle()
            server.arriving.put_nowait(GONE)
            await task
            self.assertEqual(server.written, [])

        self.run_app(app, scenario)
