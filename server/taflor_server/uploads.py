"""Content checks and preparation of files uploaded to a table."""

import contextvars
import io
import logging
import posixpath
import warnings
from contextlib import contextmanager

from django.core.files.base import ContentFile, File
from django.db import transaction
from django.utils.translation import gettext as _
from PIL import Image, ImageOps
from PIL.ExifTags import Base

from taflor_server import conf, webp

logger = logging.getLogger(__name__)

# Files saved inside ``remove_files_on_error``; None outside of it.
_saved_files = contextvars.ContextVar("table_saved_files", default=None)

IMAGE_FORMATS = {"PNG": "png", "JPEG": "jpg", "GIF": "gif", "WEBP": "webp"}
MEDIA_EXTENSIONS = {
    "video/mp4": "mp4",
    "video/webm": "webm",
    "video/ogg": "ogv",
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/ogg": "ogg",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/webm": "weba",
    "audio/mp4": "m4a",
    "audio/aac": "aac",
    "audio/flac": "flac",
}


#: The error codes of a refused upload (SPEC §6.3, ``protocol.ERROR_CODES``).
UPLOAD_INVALID = "payload.invalid"
UPLOAD_TOO_LARGE = "payload.too_large"


class UploadError(Exception):
    """An upload that can't be stored; the message is shown to the GM, the
    code (``payload.invalid`` unless it is too large) answers clients."""

    def __init__(self, message="", code=UPLOAD_INVALID):
        super().__init__(message)
        self.code = code


def _is_iso_media(head):
    # MP4/M4A: a box size, then the "ftyp" box type.
    return head[4:8] == b"ftyp"


def _is_matroska(head):
    # WebM is Matroska, which starts with an EBML header.
    return head.startswith(b"\x1a\x45\xdf\xa3")


def _is_ogg(head):
    return head.startswith(b"OggS")


def _is_mp3(head):
    # An ID3 tag, or an MPEG audio frame sync whose layer bits are not 00
    # (00 is AAC's ADTS).
    if head.startswith(b"ID3"):
        return True
    return (
        len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0 and head[1] & 0x06
    )


def _is_wav(head):
    return head.startswith(b"RIFF") and head[8:12] == b"WAVE"


def _is_flac(head):
    return head.startswith(b"fLaC")


def _is_aac(head):
    # ADTS frame sync with layer 00, or an ADIF header.
    if head.startswith(b"ADIF"):
        return True
    return len(head) > 1 and head[0] == 0xFF and head[1] & 0xF6 == 0xF0


MEDIA_SIGNATURES = {
    "video/mp4": _is_iso_media,
    "audio/mp4": _is_iso_media,
    "video/webm": _is_matroska,
    "audio/webm": _is_matroska,
    "video/ogg": _is_ogg,
    "audio/ogg": _is_ogg,
    "audio/mpeg": _is_mp3,
    "audio/mp3": _is_mp3,
    "audio/wav": _is_wav,
    "audio/x-wav": _is_wav,
    "audio/flac": _is_flac,
    "audio/aac": _is_aac,
}


def media_matches_type(upload, content_type):
    """Whether the first bytes of ``upload`` fit the declared media type.

    The browser's content type alone would let any bytes be stored as media.
    """
    upload.seek(0)
    head = upload.read(16)
    upload.seek(0)
    return bool(MEDIA_SIGNATURES[content_type](head))


def _open_image(file, *, decode=True):
    """``Image.open`` without its warning about many pixels: the limit in ``prepare_image`` is
    stricter. Without ``decode`` only the headers are needed. Pillow reads a whole WebP to open
    it, so it gets the file's outline instead, whose pixels can't be decoded."""
    outline = None if decode else webp.outline(file)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
        return Image.open(outline or file)


def prepare_image(upload):
    """Check an uploaded image and return ``(extension, width, height, content)``.

    ``content`` is the upload itself, byte for byte, or a re-encoded file when
    the image had to be turned upright (its EXIF orientation, or the XMP one
    when EXIF has none) or was larger than ``TABLE_MAX_IMAGE_PX`` on its
    longest side. A re-encoded file loses what the format's own encoder
    doesn't write, such as a program's own RIFF chunks in a WebP. Animated
    images are kept as they are. The docs promise the unchanged file
    (docs/extending/reference/host.md, Stored images).

    Raises ``UploadError`` for files Pillow can't read, formats that are not
    allowed and images with more than ``TABLE_MAX_IMAGE_PIXELS`` pixels,
    which are refused before any pixel is decoded.
    """
    unsupported = _("Unsupported image format.")
    try:
        image = _open_image(upload, decode=False)
        image_format = image.format
        if image_format not in IMAGE_FORMATS:
            raise UploadError(unsupported)
        width, height = image.size
        if width * height > conf.setting("TABLE_MAX_IMAGE_PIXELS"):
            raise UploadError(
                _("The image has more than %(megapixels)s megapixels.")
                % {"megapixels": conf.setting("TABLE_MAX_IMAGE_PIXELS") // 1_000_000},
                code=UPLOAD_TOO_LARGE,
            )
        if getattr(image, "is_animated", False):
            upload.seek(0)
            return IMAGE_FORMATS[image_format], *image.size, upload
        orientation = image.getexif().get(Base.Orientation, 1)
        # 2 to 8 turn or mirror the image, any other value means nothing.
        upright = orientation not in range(2, 9)
        limit = conf.setting("TABLE_MAX_IMAGE_PX")
        if upright and max(image.size) <= limit:
            upload.seek(0)
            return IMAGE_FORMATS[image_format], *image.size, upload
        if image_format == "WEBP":
            image = _open_image(upload)
        if image_format == "JPEG":
            # Let the decoder skip detail the downscale would drop anyway.
            image.draft(image.mode, (limit, limit))
        if not upright:
            # Transposing copies the whole image, so only when needed.
            image = ImageOps.exif_transpose(image)
        if image.mode == "P":
            image = image.convert("RGBA" if "transparency" in image.info else "RGB")
        image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        options = {"JPEG": {"quality": 90}, "WEBP": {"quality": 90}}.get(
            image_format, {}
        )
        image.save(buffer, format=image_format, **options)
    except UploadError:
        raise
    except Exception as error:
        raise UploadError(unsupported) from error
    return IMAGE_FORMATS[image_format], *image.size, ContentFile(buffer.getvalue())


def image_size(field_file):
    """``(width, height)`` of the stored image ``field_file``, or None when it is missing or
    doesn't read as an image."""
    try:
        with field_file.open("rb") as file:
            return _open_image(file, decode=False).size
    except Exception:
        return None


class _SavedFile:
    """A file ``save_file`` stored. Once the transaction it was stored in has
    ``committed``, its row refers to it and no failure may remove it."""

    def __init__(self, storage, name, in_transaction):
        self.storage, self.name = storage, name
        self.in_transaction, self.committed = in_transaction, False


def _mark_committed():
    """The outermost transaction has committed, and with it every file stored
    in it so far. All of them are marked, not only the one that registered
    this: a later callback of the commit may raise, and Django then drops the
    rest, the marks of the other files among them."""
    for file in _saved_files.get() or ():
        file.committed = file.committed or file.in_transaction


@contextmanager
def remove_files_on_error():
    """Delete the files ``save_file`` stored inside this block if it fails.

    Wrap it tightly around the ``transaction.atomic()`` block whose rows
    refer to the files: an exception that rolls the rows back also removes
    the files, so no file is left without its row. Nested in another one,
    a block that succeeds hands its files to the outer block, whose
    transaction may still roll their rows back.

    Callbacks of ``transaction.on_commit`` run inside the block, too. When one
    of them fails, the rows are committed already, so the files stay. That
    holds for callbacks registered after the first ``save_file`` of the block:
    when one registered before it fails after the commit, the new file is still
    deleted, although its row is there.
    """
    saved = []
    outer = _saved_files.get()
    token = _saved_files.set(saved)
    try:
        yield
    except BaseException:
        for file in saved:
            if file.committed:
                continue
            try:
                file.storage.delete(file.name)
            except OSError:
                logger.warning("Could not remove %s after a failed save", file.name)
        raise
    else:
        if outer is not None:
            outer.extend(saved)
    finally:
        _saved_files.reset(token)


def save_file(field_file, name, content, save=True):
    """Store ``content`` in ``field_file`` and remember it for a rollback.

    The file is registered before the row is saved, so a failing save of
    the row still removes it.
    """
    field_file.save(name, content, save=False)
    saved = _saved_files.get()
    if saved is not None:
        in_transaction = transaction.get_connection().in_atomic_block
        saved.append(_SavedFile(field_file.storage, field_file.name, in_transaction))
        if in_transaction:
            transaction.on_commit(_mark_committed)
    if save:
        field_file.instance.save()


def copy_file(source, target):
    """Store a copy of the field file ``source`` in ``target``, chunk by chunk, so a large
    file is never held in memory. The row is saved later."""
    with source.open("rb") as file:
        save_file(target, posixpath.basename(source.name), File(file), save=False)
