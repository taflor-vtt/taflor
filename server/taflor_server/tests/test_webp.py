"""Large WebPs are checked by their outline (``webp.py``). Pillow's answer for the whole file is
the measure: what it refuses stays refused, and what it reads stays the same."""

import io
import struct
import warnings
from unittest import mock

from django.core.files.base import ContentFile, File
from django.test import SimpleTestCase, override_settings
from PIL import Image
from PIL.ExifTags import Base

from taflor_server import uploads, webp
from taflor_server.tests.utils import image_bytes, webp_with_own_chunk

SIZE = (40, 30)


def noise(mode="RGB"):
    channels = [Image.effect_noise(SIZE, 90) for _ in mode]
    return Image.merge(mode, channels)


def saved(image, **options):
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", **options)
    return buffer.getvalue()


def exif(orientation):
    data = Image.Exif()
    data[Base.Orientation] = orientation
    return data.tobytes()


def xmp(orientation):
    return f'<rdf:Description tiff:Orientation="{orientation}"/>'.encode()


def chunk(name, payload, size=None):
    size = len(payload) if size is None else size
    return struct.pack("<4sI", name, size) + payload + b"\0" * (len(payload) & 1)


def riff(*chunks):
    body = b"WEBP" + b"".join(chunks)
    return b"RIFF" + struct.pack("<I", len(body)) + body


def chunks_of(content):
    """``[(name, payload)]`` of the top level."""
    found, position = [], 12
    while position < len(content):
        name, size = struct.unpack_from("<4sI", content, position)
        found.append((name, content[position + 8 : position + 8 + size]))
        position += 8 + size + (size & 1)
    return found


def image_data(content, position=12, end=None):
    """``(start, end)`` of the image data of every image, the ones in frames included."""
    end = len(content) if end is None else end
    while position < end:
        name, size = struct.unpack_from("<4sI", content, position)
        position += 8
        if name == b"ANMF":
            yield from image_data(content, position + 16, position + size)
        elif name in (b"VP8 ", b"VP8L", b"ALPH"):
            yield position, position + size
        position += size + (size & 1)


def decodes(content):
    try:
        with Image.open(io.BytesIO(content)) as image:
            for frame in range(image.n_frames):
                image.seek(frame)
                image.load()
    except Exception:
        return False
    return True


def samples():
    frames = [noise("RGBA") for _ in range(2)]
    return {
        "lossy": saved(noise()),
        "lossless": saved(noise(), lossless=True),
        "alpha": saved(noise("RGBA")),
        "lossless alpha": saved(noise("RGBA"), lossless=True),
        "one pixel": saved(Image.new("RGB", (1, 1)), lossless=True),
        "exif": saved(noise(), exif=exif(6)),
        "xmp": saved(noise(), xmp=xmp(3)),
        "exif before xmp": saved(noise(), exif=exif(1), xmp=xmp(6)),
        "metadata": saved(noise("RGBA"), exif=exif(8), icc_profile=b"i" * 301),
        "animated": saved(noise("RGBA"), save_all=True, append_images=frames),
        "animated lossless": saved(
            noise("RGBA"), save_all=True, append_images=frames, lossless=True
        ),
        "own chunk": webp_with_own_chunk(False),
        "own chunk, extended": webp_with_own_chunk(True),
    }


def answer(file):
    """What the upload check asks Pillow, or None for a file it refuses."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            image = Image.open(file)
        orientation = image.getexif().get(Base.Orientation, 1)
        return image.format, image.size, image.mode, image.n_frames, orientation
    except Exception:
        return None


class CountingFile(File):
    """Counts the bytes read from it."""

    count = 0

    def read(self, *args):
        data = self.file.read(*args)
        self.count += len(data)
        return data


class OutlineTests(SimpleTestCase):
    def assertSameAnswer(self, content, refused=None):
        expected = answer(io.BytesIO(content))
        if refused is not None:
            self.assertEqual(expected is None, refused, "Pillow's own answer")
        outline = webp.outline(io.BytesIO(content))
        if outline is not None:
            self.assertEqual(answer(outline), expected)
        return outline

    def test_sound_files(self):
        for name, content in samples().items():
            with self.subTest(name):
                self.assertIsNotNone(self.assertSameAnswer(content, refused=False))

    def test_a_cut_file(self):
        for name, content in samples().items():
            for length in range(len(content)):
                with self.subTest(name, length=length):
                    self.assertIsNone(webp.outline(io.BytesIO(content[:length])))

    def test_every_changed_byte_of_the_structure(self):
        for name, content in samples().items():
            positions, start = set(range(30)), 12
            for _name, payload in chunks_of(content):
                # The chunk's header, then a frame's header with the one of its first chunk.
                positions.update(range(start, start + 8 + min(len(payload), 34)))
                start += 8 + len(payload) + (len(payload) & 1)
            for position in sorted(positions):
                for flip in (0x01, 0x02, 0x10, 0x80, 0xFF):
                    changed = bytearray(content)
                    changed[position] ^= flip
                    with self.subTest(name, position=position, flip=flip):
                        self.assertSameAnswer(bytes(changed))

    def test_damaged_pixels(self):
        """Pillow doesn't look at the pixels when it opens a file, so the outline may leave them
        out. If this fails with another Pillow, it does look, and the outline checks less."""
        undecodable = set()
        for name, content in samples().items():
            for start, end in image_data(content):
                middle = (start + end) // 2
                damages = {
                    "middle": (middle, min(middle + 4, end)),
                    "end": (max(end - 4, start), end),
                    "second half": (middle, end),
                }
                for place, (first, last) in damages.items():
                    if first < start + 10:
                        continue  # the headers, see above
                    for value in (0x00, 0xFF):
                        changed = bytearray(content)
                        changed[first:last] = bytes([value]) * (last - first)
                        with self.subTest(name, at=first, place=place, value=value):
                            outline = self.assertSameAnswer(
                                bytes(changed), refused=False
                            )
                            self.assertIsNotNone(outline)
                        if not decodes(bytes(changed)):
                            undecodable.add(name)
        # The damage is real: decoding these files fails.
        self.assertLessEqual({"lossy", "lossless", "animated lossless"}, undecodable)

    def test_chunks_missing_twice_or_out_of_order(self):
        for name, content in samples().items():
            parts = [chunk(*part) for part in chunks_of(content)]
            for index, part in enumerate(parts):
                rest = parts[:index] + parts[index + 1 :]
                for place in range(len(parts) + 1):
                    with self.subTest(name, chunk=index, twice_at=place):
                        self.assertSameAnswer(
                            riff(*parts[:place], part, *parts[place:])
                        )
                with self.subTest(name, missing=index):
                    self.assertSameAnswer(riff(*rest))
                with self.subTest(name, moved_last=index):
                    self.assertSameAnswer(riff(*rest, part))

    def test_sizes_that_lie(self):
        (name, pixels), *_rest = chunks_of(saved(noise()))
        wide = bytearray(saved(noise(), exif=exif(1)))
        wide[24:27] = (99).to_bytes(3, "little")
        partition = bytearray(pixels)
        bits = int.from_bytes(partition[:3], "little") & 0x1F
        partition[:3] = (bits | len(pixels) << 5).to_bytes(3, "little")
        for case, content in {
            "a chunk past the end": riff(chunk(name, pixels, len(pixels) + 2)),
            "the largest size": riff(chunk(name, pixels, 0xFFFFFFFF)),
            "a canvas that isn't the image's": bytes(wide),
            "a partition as large as the chunk": riff(chunk(name, bytes(partition))),
            "no image": riff(chunk(b"KNBA", b"own")),
            "nothing": riff(),
        }.items():
            with self.subTest(case):
                self.assertSameAnswer(content, refused=True)

    def test_data_after_the_end_is_ignored(self):
        content = saved(noise()) + b"more"
        self.assertIsNotNone(self.assertSameAnswer(content, refused=False))

    def test_too_many_chunks_are_left_to_pillow(self):
        content = webp_with_own_chunk(True)
        many = riff(*[chunk(*part) for part in chunks_of(content)], chunk(b"KNBA", b""))
        with mock.patch.object(webp, "MAX_CHUNKS", len(chunks_of(content))):
            self.assertIsNotNone(webp.outline(io.BytesIO(content)))
            self.assertIsNone(webp.outline(io.BytesIO(many)))

    def test_other_files_have_no_outline(self):
        for content in (b"", b"RIFF", image_bytes(), b"RIFF\x04\0\0\0WAVE"):
            with self.subTest(content[:12]):
                self.assertIsNone(webp.outline(io.BytesIO(content)))


class CheckTests(SimpleTestCase):
    def large(self, **options):
        """A WebP with 4 MiB in a chunk of a program's own."""
        parts = [chunk(*part) for part in chunks_of(saved(noise(), **options))]
        return riff(*parts, chunk(b"KNBA", bytes(4 * 1024 * 1024)))

    def test_an_image_that_stays_is_not_read(self):
        frames = [noise("RGBA")]
        for name, content in {
            "extended": self.large(exif=exif(1)),
            "animated": self.large(save_all=True, append_images=frames),
        }.items():
            with self.subTest(name):
                file = CountingFile(io.BytesIO(content))
                checked = uploads.prepare_image(file)
                self.assertEqual(checked, ("webp", *SIZE, file))
                self.assertLess(file.count, 2000)
                self.assertEqual(file.tell(), 0)
                self.assertEqual(file.file.getvalue(), content)

    def test_too_many_pixels_are_refused_unread(self):
        file = CountingFile(io.BytesIO(self.large(exif=exif(6))))
        with override_settings(TABLE_MAX_IMAGE_PIXELS=100):
            with self.assertRaises(uploads.UploadError) as refused:
                uploads.prepare_image(file)
        self.assertEqual(refused.exception.code, uploads.UPLOAD_TOO_LARGE)
        self.assertLess(file.count, 2000)

    def test_an_image_to_turn_or_scale_is_decoded(self):
        for limit, options, size in (
            (8192, {"exif": exif(6)}, (30, 40)),
            (8192, {"xmp": xmp(6)}, (30, 40)),
            (20, {"exif": exif(1)}, (20, 15)),
        ):
            with self.subTest(options), override_settings(TABLE_MAX_IMAGE_PX=limit):
                content = saved(Image.new("RGB", SIZE, "red"), **options)
                extension, *found, new = uploads.prepare_image(ContentFile(content))
                self.assertEqual((extension, *found), ("webp", *size))
                with Image.open(new) as image:
                    self.assertEqual(image.size, size)
                    red, green, blue = image.convert("RGB").getpixel((5, 5))
                self.assertTrue(red > 200 and green < 50 and blue < 50)

    def test_the_size_of_a_stored_image(self):
        file = CountingFile(io.BytesIO(self.large(exif=exif(1))))
        field_file = mock.MagicMock()
        field_file.open.return_value.__enter__.return_value = file
        self.assertEqual(uploads.image_size(field_file), SIZE)
        self.assertLess(file.count, 2000)
