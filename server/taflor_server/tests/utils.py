import asyncio
import functools
import inspect
import io
import os
import re
import struct

from channels.testing import WebsocketCommunicator as BaseCommunicator
from django.conf import settings
from django.utils import translation
from django.utils.translation import gettext
from PIL import Image

from taflor_server.host import ROLE_GM, ROLE_PLAYER, get_host
from taflor_server.models import UserPrefs
from taflor_server.preferences import CORE_KEYS
from taflor_server.testing.fixtures import make_table, make_user

IN_MEMORY_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# How long a test socket waits for what it expects. Channels' default of 1 s
# is too short when a parallel test run keeps the database and CPUs busy;
# waits that expect nothing (``receive_nothing``) keep their short window.
RECEIVE_TIMEOUT = 10


class WebsocketCommunicator(BaseCommunicator):
    """Channels' test communicator with timeouts that hold under load.

    It skips ``presence`` messages (someone joined or left), which arrive
    whenever another test socket connects, unless ``keep_presence`` is set,
    and the ``protocol`` message that opens every connection, unless
    ``keep_protocol`` is set.
    """

    keep_presence = False
    keep_protocol = False

    async def connect(self, timeout=RECEIVE_TIMEOUT):
        return await super().connect(timeout)

    async def receive_output(self, timeout=RECEIVE_TIMEOUT):
        return await super().receive_output(timeout)

    def _skipped(self, output):
        if output.get("type") != "websocket.send":
            return False
        text = output.get("text", "")
        if not self.keep_protocol and text.startswith('{"type": "protocol"'):
            return True
        return not self.keep_presence and text.startswith('{"type": "presence"')

    async def receive_from(self, timeout=RECEIVE_TIMEOUT):
        while True:
            text = await super().receive_from(timeout)
            if not self._skipped({"type": "websocket.send", "text": text}):
                return text

    async def receive_nothing(self, timeout=0.1, interval=0.01):
        while not await super().receive_nothing(timeout, interval):
            # Drop what arrived when it is a skipped presence message.
            if not self._skipped(self.output_queue._queue[0]):
                return False
            await super().receive_output(timeout)
        return True

    async def receive_json_from(self, timeout=RECEIVE_TIMEOUT):
        return await super().receive_json_from(timeout)

    async def handled(self):
        """Wait until the consumer has handled everything sent so far, and
        check that it answered none of it.

        The consumer handles a socket's messages in order, so the error for an
        unknown message type comes once the ones before are done. Tests that
        mock the consumer's clock wait for it before they move the clock on;
        a short pause instead was too short under a parallel test run.
        """
        await self.send_json_to({"type": "test.handled"})
        reply = await self.receive_json_from()
        # Exactly that error, in whichever language the socket speaks: any other error (a
        # refused cursor or ruler) means something before it was answered.
        assert reply in unknown_type_errors(), reply

    async def disconnect(self, code=1000, timeout=RECEIVE_TIMEOUT):
        return await super().disconnect(code, timeout)


@functools.cache
def unknown_type_errors():
    """The consumer's reply to an unknown message type, in every language of the site."""
    errors = []
    for code, _name in settings.LANGUAGES:
        with translation.override(code):
            errors.append({"type": "error", "message": gettext("unknown message type")})
    return errors


# A statement that locks rows or writes the table's objects (or the table).
ROW_LOCK_OR_WRITE = re.compile(
    r'FOR (NO KEY )?UPDATE|^(INSERT INTO|UPDATE|DELETE FROM) "table_', re.MULTILINE
)


def assert_fog_lock_first(test, queries):
    """``queries`` (a ``CaptureQueriesContext``) take the table's fog lock
    (``fog.lock``) before they lock a row or write the table's objects."""
    statements = [query["sql"] for query in queries]
    locks = [i for i, sql in enumerate(statements) if "pg_advisory_xact_lock" in sql]
    test.assertTrue(locks, "the fog lock was not taken")
    first = next(
        (i for i, sql in enumerate(statements) if ROW_LOCK_OR_WRITE.search(sql)), None
    )
    test.assertIsNotNone(first, "nothing was locked or written")
    test.assertLess(locks[0], first, statements[first])


def fresh_host():
    """The test host (``FakeHost``), emptied: no seats, sources or cached shapes."""
    host = get_host()
    host.reset()
    return host


def create_table_world(test):
    """A game with a GM, two players (a character each), a stranger and one table.

    Sets ``host`` (the emptied ``FakeHost``), ``gm``, ``player``,
    ``other_player``, ``stranger`` (no seat), ``game``, ``table`` and the
    players' characters as sources of ``FakeProvider``: ``character`` and
    ``other_character`` (``SourceRef``; their owners control their tokens
    and their tokens wear their frames).
    """
    test.host = fresh_host()
    fixture = make_table(
        seats={
            "table-gm": ROLE_GM,
            "table-player": ROLE_PLAYER,
            "table-other-player": ROLE_PLAYER,
        },
        name="Ruins",
    )
    test.gm = fixture["table-gm"]
    test.player = fixture["table-player"]
    test.other_player = fixture["table-other-player"]
    test.stranger = make_user("table-stranger")
    test.game = fixture.game
    test.table = fixture.table
    provider = test.host.provider
    test.character = provider.add(
        test.game,
        "character",
        "Player character",
        owner_user_ids=(test.player.pk,),
        frame_user_id=test.player.pk,
        tags={"role": "pc"},
    )
    test.other_character = provider.add(
        test.game,
        "character",
        "Other character",
        owner_user_ids=(test.other_player.pk,),
        frame_user_id=test.other_player.pk,
        tags={"role": "pc"},
    )


def add_source(test, kind, name, **fields):
    """Another source of the test's game (``FakeProvider.add``): an NPC
    (``kind="character"``, no owners), a foe, a pet or a vehicle."""
    return test.host.provider.add(test.game, kind, name, **fields)


def seat(test, user, role):
    """Give ``user`` ``role`` (``"gm"``, ``"player"``, ``"viewer"``) at the
    test's table."""
    test.host.seat(test.table, user, role)


def make_public(test, public=True):
    """Let everyone without a seat watch the test's table (``Game.public_view``)."""
    test.game.public_view = public
    test.game.save(update_fields=["public_view"])


def image_bytes(size=(10, 10), image_format="PNG", mode="RGB", **options):
    buffer = io.BytesIO()
    Image.new(mode, size, "red").save(buffer, format=image_format, **options)
    return buffer.getvalue()


def riff_chunk(name, content):
    """A chunk of a RIFF file, padded to an even length."""
    return name + struct.pack("<I", len(content)) + content + b"\0" * (len(content) % 2)


def webp_with_own_chunk(extended, content=b"own data" * 40, size=(40, 30)):
    """A WebP with the RIFF chunk ``KNBA`` of a program of its own after the image: in the
    simple file format, or in the ``extended`` one, which starts with a ``VP8X`` chunk."""
    chunks = image_bytes(size, "WEBP")[12:]
    if extended:
        width, height = ((side - 1).to_bytes(3, "little") for side in size)
        chunks = riff_chunk(b"VP8X", bytes(4) + width + height) + chunks
    chunks += riff_chunk(b"KNBA", content)
    return b"RIFF" + struct.pack("<I", len(chunks) + 4) + b"WEBP" + chunks


def stored_table_files():
    """Every file below MEDIA_ROOT/table, as relative paths."""
    root = os.path.join(settings.MEDIA_ROOT, "table")
    return {
        os.path.relpath(os.path.join(folder, name), root)
        for folder, _dirs, names in os.walk(root)
        for name in names
    }


# The first bytes of a real file of each media type.
MEDIA_HEADS = {
    "video/mp4": b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00",
    "audio/mp4": b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00",
    "video/webm": b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01",
    "audio/webm": b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01",
    "video/ogg": b"OggS\x00\x02\x00\x00",
    "audio/ogg": b"OggS\x00\x02\x00\x00",
    "audio/mpeg": b"ID3\x04\x00\x00\x00\x00",
    "audio/mp3": b"\xff\xfb\x90\x64\x00",
    "audio/wav": b"RIFF\x24\x08\x00\x00WAVEfmt ",
    "audio/x-wav": b"RIFF\x24\x08\x00\x00WAVEfmt ",
    "audio/flac": b"fLaC\x00\x00\x00\x22",
    "audio/aac": b"\xff\xf1\x50\x80\x02\x1f\xfc",
}


def media_bytes(content_type):
    return MEDIA_HEADS[content_type] + b"\x00" * 64


def disconnect_sockets(cls):
    """Close every socket a test opened, even when the test fails.

    Django runs async test methods through async_to_sync and never calls
    ``asyncTearDown``, so the cleanup has to run inside the test's own loop.
    """

    def wrap(method):
        @functools.wraps(method)
        async def test(self):
            try:
                await method(self)
            finally:
                for socket in self.sockets:
                    await socket.disconnect()

        return test

    for name, method in list(vars(cls).items()):
        if name.startswith("test_") and inspect.iscoroutinefunction(method):
            setattr(cls, name, wrap(method))
    return cls


async def receive_until(socket, until, timeout=10):
    """The messages ``socket`` gets until ``until(messages)`` holds, then any
    that follow within 0.2 s.

    Waiting for a pause alone is flaky: under a parallel test run the server
    can pause longer than that between the messages of one action.
    """
    messages = []
    async with asyncio.timeout(timeout):
        while not until(messages):
            messages.append(await socket.receive_json_from(timeout=timeout))
    while not await socket.receive_nothing(timeout=0.2):
        messages.append(await socket.receive_json_from())
    return messages


def has_message(message_type, number=1, **fields):
    """``until`` for ``receive_until``: ``number`` messages of the type whose
    fields equal ``fields``."""

    def until(messages):
        found = [
            message
            for message in messages
            if message.get("type") == message_type
            and all(message.get(key) == value for key, value in fields.items())
        ]
        return len(found) >= number

    return until


# Keys of a page config that would let an offline page (sandbox, preview) talk to the server.
SERVER_KEYS = re.compile(r"^(?:ws|csrf)|_url$")
# Static or media files such a page shows: the only URLs its config may hold.
ASSET_KEYS = {"url", "image_url", "model_url", "preview_url"}
# A relative import of a module of the table client.
IMPORT = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(?\s*)["'](?P<path>\.{1,2}/[^"']+)["']"""
)


def walk(value, path=""):
    """Every ``(path, key, value)`` of a JSON-like value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield path, key, item
            yield from walk(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from walk(item, f"{path}[{index}]")


def set_prefs(user, **fields):
    """Store the core's preferences ``fields`` (``token_frame="token-frames:vine"``,
    ``skin="dice-skins:dark"``, by their HTTP API names) for ``user`` in the instance
    scope, unchecked, so tests can store retired or invalid values."""
    prefs, _created = UserPrefs.objects.get_or_create(user=user, game=None)
    prefs.values = {
        **prefs.values,
        **{CORE_KEYS[field]: value for field, value in fields.items()},
    }
    prefs.save()


def stored_prefs(user):
    """What ``user``'s instance scope stores of the core's preferences, by
    their HTTP API names; None for a key that is not stored."""
    prefs = UserPrefs.objects.filter(user=user, game=None).first()
    values = prefs.values if prefs is not None else {}
    return {field: values.get(key) for field, key in CORE_KEYS.items()}


def plugin_ids(plugin, registry):
    """The persisted ids the bundled plugin ``plugin`` gives ``registry``, in
    its manifest's order (``<plugin>:<name>``)."""
    from taflor_server import bundled

    return tuple(
        name for name in bundled.ids(registry) if name.startswith(f"{plugin}:")
    )


def add_extension(test, extension_id, *, plugin=None, status="active"):
    """A server extension ``extension_id`` beside the test extension for the rest of ``test``
    (``extensions.all_extensions``), with ``status``. What it registers goes afterwards."""
    from unittest import mock

    from taflor_server import extensions, registry

    descriptor = {
        "id": extension_id,
        "version": "1.0.0",
        "api": ">=1.0,<2",
        "protocol": [3],
    }
    if plugin is not None:
        descriptor["plugin"] = plugin
    label = extension_id.replace("-", "_")
    extension = extensions.Extension(
        id=extension_id,
        version="1.0.0",
        app_label=label,
        app_name=label,
        descriptor=descriptor,
    )
    if status != extensions.ACTIVE:
        extension.fail(status, "a test says so")
    patcher = mock.patch.object(
        extensions, "_extensions", [*extensions.all_extensions(), extension]
    )
    patcher.start()
    test.addCleanup(patcher.stop)
    test.addCleanup(registry.drop, extension_id)
    test.addCleanup(extensions._later_failures.pop, extension_id, None)
    return extension
