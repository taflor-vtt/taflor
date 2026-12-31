"""File downloads that an ASGI server streams.

Django's ASGI handler reads a response through ``__aiter__``. For the sync iterator of a
``FileResponse`` that warns ("StreamingHttpResponse must consume synchronous iterators") and
reads the whole file into a list in a thread before it sends a byte. ``StreamingFileResponse``
reads each chunk in a worker thread as it goes out instead, so the event loop never waits on the
disk (a shared data directory may be a network file system) and no file is held whole in
memory. Under WSGI it is a plain ``FileResponse``, with the server's ``wsgi.file_wrapper``.

Used for the installed plugins' files (``installs.serve``), the uploads (``standalone.media``)
and the game export (``manage.games.views.export_game``). ``byte_range`` and ``FilePart`` are
for an answer with a part of a file (206).
"""

import asyncio
import re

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


#: One range of bytes: ``bytes=<first>-<last>``, ``bytes=<first>-`` or ``bytes=-<count>``.
_RANGE = re.compile(r"bytes=[ \t]*([0-9]{0,18})-([0-9]{0,18})[ \t]*", re.IGNORECASE)


class RangeNotSatisfiable(Exception):
    """A range that names no byte of the file (416)."""


def byte_range(header, size):
    """The part of a file of ``size`` bytes the ``Range`` header asks for, as ``(start, length)``.
    None for a header that is missing, malformed or names several ranges: the answer is then
    the whole file (RFC 9110, 14.2). ``RangeNotSatisfiable`` when no byte of the file is in it."""
    match = _RANGE.fullmatch(header or "")
    if match is None or not any(match.groups()):
        return None
    first, last = match.groups()
    if not first:
        start, end = max(size - int(last), 0), size
    else:
        start = int(first)
        if last and int(last) < start:
            return None
        end = min(int(last) + 1, size) if last else size
    if start >= end:
        raise RangeNotSatisfiable
    return start, end - start


class FilePart:
    """``length`` bytes of the binary ``file`` from ``start`` on, for a ``FileResponse``, which
    reads and closes it. It has no ``seek`` or ``tell``: the view sets ``Content-Length``."""

    def __init__(self, file, start, length):
        file.seek(start)
        self.file = file
        self.left = length

    def read(self, size=-1):
        if size is None or size < 0 or size > self.left:
            size = self.left
        chunk = self.file.read(size) if size else b""
        self.left -= len(chunk)
        return chunk

    def close(self):
        self.file.close()
