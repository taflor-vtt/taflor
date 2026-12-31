"""File downloads that stream under ASGI (``taflor_server.responses``). The ASGI tests of the
places that use them are with those: ``test_installs_serve``, the standalone ``test_media``
(uploads) and ``test_game_transfer`` (the game export)."""

import io
import tempfile
import warnings
from pathlib import Path

from django.http import FileResponse
from django.test import SimpleTestCase

from taflor_server.responses import (
    FilePart,
    RangeNotSatisfiable,
    StreamingFileResponse,
    byte_range,
)


class StreamingFileResponseTests(SimpleTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.content = bytes(range(256)) * 1000  # several chunks
        (self.folder / "map.webp").write_bytes(self.content)

    async def test_reads_the_file_in_chunks_without_a_warning(self):
        with (self.folder / "map.webp").open("rb") as file:
            response = StreamingFileResponse(file)
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                parts = [part async for part in response]
        self.assertEqual(b"".join(parts), self.content)
        self.assertEqual(len(parts[0]), StreamingFileResponse.chunk_size)
        self.assertEqual(caught, [])

    async def test_replaced_content_streams_as_django_streams_it(self):
        # A middleware such as GZipMiddleware replaces the content: no file to read then.
        # The file is closed here: response.close() would send request_finished.
        with (self.folder / "map.webp").open("rb") as file:
            response = StreamingFileResponse(file)
            response.streaming_content = (
                part[:1] for part in response.streaming_content
            )
            self.assertIsNone(response.file_to_stream)
            with warnings.catch_warnings():
                # Django warns about the sync generator here, as it does for any.
                warnings.simplefilter("ignore")
                body = b"".join([part async for part in response])
        # The first byte of each of FileResponse's blocks, which all start with 0 here.
        blocks = -(-len(self.content) // FileResponse.block_size)
        self.assertEqual(body, bytes(blocks))


class ByteRangeTests(SimpleTestCase):
    def test_one_range(self):
        for header, part in {
            "bytes=0-0": (0, 1),
            "bytes=10-19": (10, 10),
            "bytes=90-": (90, 10),
            "bytes=90-500": (90, 10),
            "bytes=-10": (90, 10),
            "bytes=-500": (0, 100),
            "Bytes= 0-4 ": (0, 5),
        }.items():
            with self.subTest(header):
                self.assertEqual(byte_range(header, 100), part)

    def test_what_is_no_single_range_asks_for_the_whole_file(self):
        for header in (
            None,
            "",
            "bytes",
            "bytes=",
            "bytes=-",
            "bytes=a-b",
            "bytes=5-2",
            "bytes=--5",
            "bytes=0-1,5-6",
            "lines=0-5",
            "bytes=\u0661-\u0662",
            f"bytes={'9' * 5000}-",
        ):
            with self.subTest(header):
                self.assertIsNone(byte_range(header, 100))

    def test_a_range_without_a_byte_of_the_file(self):
        for header, size in (
            ("bytes=100-", 100),
            ("bytes=100-200", 100),
            ("bytes=-0", 100),
            ("bytes=0-", 0),
            ("bytes=-5", 0),
        ):
            with self.subTest(header), self.assertRaises(RangeNotSatisfiable):
                byte_range(header, size)

    def test_a_part_ends_where_it_should_and_closes_the_file(self):
        file = io.BytesIO(b"0123456789")
        part = FilePart(file, 2, 5)
        self.assertEqual(
            [part.read(3), part.read(3), part.read(3)], [b"234", b"56", b""]
        )
        self.assertEqual(FilePart(file, 8, 2).read(), b"89")
        part.close()
        self.assertTrue(file.closed)
