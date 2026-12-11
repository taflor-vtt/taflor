"""File downloads that an ASGI server streams.

Django's ASGI handler reads a response through ``__aiter__``. For the sync iterator of a
``FileResponse`` that warns ("StreamingHttpResponse must consume synchronous iterators") and
reads the whole file into a list in a thread before it sends a byte. ``StreamingFileResponse``
reads each chunk in a worker thread as it goes out instead, so the event loop never waits on the
disk (a shared data directory may be a network file system) and no file is held whole in
memory. Under WSGI it is a plain ``FileResponse``, with the server's ``wsgi.file_wrapper``.

Used for the installed plugins' files (``installs.serve``), the uploads (``standalone.media``)
and the game export (``manage.games.views.export_game``).
"""

import asyncio

from django.http import FileResponse


class StreamingFileResponse(FileResponse):
    """A ``FileResponse`` that an ASGI server reads chunk by chunk. When a middleware has
    replaced the content (``file_to_stream`` is then None), Django's own ``__aiter__`` reads
    it."""

    chunk_size = 64 * 1024

    async def __aiter__(self):
        filelike = self.file_to_stream
        if filelike is None:
            async for part in super().__aiter__():
                yield part
            return
        while chunk := await asyncio.to_thread(filelike.read, self.chunk_size):
            yield chunk


def streaming(response):
    """``response`` as a ``StreamingFileResponse`` when it is a ``FileResponse`` of a file, as
    ``django.views.static.serve`` returns it: the same file, status and headers. Any other
    response is returned as it is. ``response`` itself is dropped, not closed: closing it would
    close the file and send ``request_finished``."""
    if (
        not isinstance(response, FileResponse)
        or isinstance(response, StreamingFileResponse)
        or response.file_to_stream is None
    ):
        return response
    streamed = StreamingFileResponse(
        response.file_to_stream, status=response.status_code
    )
    # FileResponse sets Content-Length and Content-Type again from the file: the original
    # headers win, unchanged.
    streamed.headers = response.headers
    return streamed
