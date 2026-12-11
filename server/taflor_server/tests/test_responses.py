"""File downloads that stream under ASGI (``taflor_server.responses``). The ASGI tests of the
places that use them are with those: ``test_installs_serve``, the standalone ``test_health``
(uploads) and ``test_game_transfer`` (the game export)."""

import tempfile
import warnings
from pathlib import Path

from django.http import FileResponse, HttpResponse, HttpResponseNotModified
from django.test import RequestFactory, SimpleTestCase
from django.views.static import serve

from taflor_server.responses import StreamingFileResponse, streaming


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

    def test_streaming_keeps_the_file_status_and_headers(self):
        request = RequestFactory().get("/media/map.webp")
        served = serve(request, "map.webp", document_root=self.folder)
        served["X-Extra"] = "kept"
        headers = dict(served.items())
        file = served.file_to_stream
        response = streaming(served)
        self.addCleanup(file.close)
        self.assertIsInstance(response, StreamingFileResponse)
        self.assertIs(response.file_to_stream, file)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(dict(response.items()), headers)
        self.assertEqual(b"".join(response.streaming_content), self.content)

    def test_streaming_passes_other_responses_through(self):
        with (self.folder / "map.webp").open("rb") as file:
            already = StreamingFileResponse(file)
            for response in (
                HttpResponse("text"),
                HttpResponseNotModified(),
                already,
                FileResponse(iter([b"no file"])),
            ):
                with self.subTest(type(response).__name__):
                    self.assertIs(streaming(response), response)
