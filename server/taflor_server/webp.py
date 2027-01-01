"""A WebP's headers without its pixels, so checking a large one doesn't take its size in memory."""

import io
import struct

_CHUNK = struct.Struct("<4sI")
#: libwebp refuses larger sizes (``MAX_CHUNK_PAYLOAD``).
_MAX_SIZE = 0xFFFFFFF6
#: What stays of a payload. libwebp reads no more than this of an image before it decodes it.
_KEPT = 10
#: Read in full: the canvas, the loop and the metadata Pillow takes the orientation from.
_WHOLE = {b"VP8X", b"ANIM", b"EXIF", b"XMP "}
_FRAME_HEADER = 16
#: More chunks than this are left to libwebp, which walks them faster.
MAX_CHUNKS = 50_000


class _Unusual(Exception):
    """A structure the outline doesn't copy faithfully."""


def outline(file):
    """A small WebP with the chunks of ``file`` in their order, each payload cut to its first
    bytes, as a ``BytesIO`` for ``Image.open``. Pillow and libwebp judge it as they judge the
    whole file when they open it: size, animation, metadata and every rule about the chunks.
    Its pixels can't be decoded.

    None for anything that isn't a WebP with complete chunks up to the end its header names.
    The caller then opens the file itself, so nothing is accepted for being odd. All sizes come
    from the uploader: each chunk has to end inside the chunk or file around it."""
    length = file.seek(0, io.SEEK_END)
    if length is None:  # a file object whose ``seek`` doesn't return the position
        length = file.tell()
    file.seek(0)
    head = file.read(12)
    if len(head) < 12 or head[:4] != b"RIFF" or head[8:] != b"WEBP":
        return None
    end = 8 + int.from_bytes(head[4:8], "little")
    # Bytes after the end are ignored, as libwebp does.
    if end > min(length, _MAX_SIZE):
        return None
    try:
        chunks = _Outline(file).chunks(12, end)
    except _Unusual:
        return None
    return io.BytesIO(
        b"".join((b"RIFF", struct.pack("<I", 4 + len(chunks)), b"WEBP", chunks))
    )


class _Outline:
    def __init__(self, file):
        self.file = file
        self.count = 0

    def read(self, position, size):
        self.file.seek(position)
        data = self.file.read(size)
        if len(data) != size:
            raise _Unusual
        return data

    def chunks(self, position, end, in_frame=False):
        """The outline of the chunks from ``position`` to exactly ``end``."""
        parts = bytearray()
        while position < end:
            self.count += 1
            if self.count > MAX_CHUNKS or position + _CHUNK.size > end:
                raise _Unusual
            name, size = _CHUNK.unpack(self.read(position, _CHUNK.size))
            position += _CHUNK.size
            after = position + size + (size & 1)
            if after > end:
                raise _Unusual
            if name == b"ANMF":
                if in_frame or size < _FRAME_HEADER or size & 1:
                    raise _Unusual
                payload = self.read(position, _FRAME_HEADER)
                payload += self.chunks(position + _FRAME_HEADER, after, in_frame=True)
            elif name in _WHOLE or size <= _KEPT:
                payload = self.read(position, size)
            else:
                payload = self.read(position, _KEPT)
                if name == b"VP8 ":
                    payload = _without_partition(payload, size)
            parts += _CHUNK.pack(name, len(payload)) + payload
            if len(payload) & 1:
                parts.append(0)
            position = after
        return bytes(parts)


def _without_partition(header, size):
    """The start of a lossy image whose first partition is empty. The size of that partition has
    to be below the chunk's, which libwebp checks: checked here against the real chunk."""
    bits = int.from_bytes(header[:3], "little")
    if bits >> 5 >= size:
        raise _Unusual
    return (bits & 0x1F).to_bytes(3, "little") + header[3:]
