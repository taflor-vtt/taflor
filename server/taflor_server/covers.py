"""A game's cover picture: its own upload (``Game.cover``) or one of the default covers of the
design system (``static/taflor_ui/img/covers/``, ``Game.cover_art``).

An upload is cut to ``WIDTH`` x ``HEIGHT`` around its centre and stored as WebP, so a cover
stays small whatever comes in. The old file goes once the new one is saved.
"""

import io

from django.core.files.base import ContentFile
from django.db import transaction
from django.templatetags.static import static
from PIL import Image, ImageOps

from taflor_server.uploads import UploadError, prepare_image

#: The default covers, by the name of their file (``<name>.webp``).
DEFAULT_COVERS = (
    "fantasy",
    "sea",
    "horror",
    "scifi",
    "western",
    "steampunk",
    "cyberpunk",
    "wilderness",
)

#: The size of a stored cover, the cards' 16:9.
WIDTH, HEIGHT = 960, 540
QUALITY = 82


def art_url(name):
    return static(f"taflor_ui/img/covers/{name}.webp")


def default_for(number):
    """The default cover for the ``number``-th game: they take turns."""
    return DEFAULT_COVERS[number % len(DEFAULT_COVERS)]


def url(game):
    """The address of the cover ``game`` shows."""
    if game.cover:
        return game.cover.url
    art = game.cover_art if game.cover_art in DEFAULT_COVERS else ""
    return art_url(art or default_for(game.pk or 0))


def encode(upload):
    """The upload as a cover: WebP, ``WIDTH`` x ``HEIGHT``, cut around its centre, without
    its metadata. ``UploadError`` for what isn't an image of a supported format, or is too
    large (``uploads.prepare_image``)."""
    _extension, _width, _height, content = prepare_image(upload)
    try:
        content.seek(0)
        with Image.open(content) as image:
            image = ImageOps.exif_transpose(image)
            image = image.convert(
                "RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB"
            )
            image = ImageOps.fit(image, (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, format="WEBP", quality=QUALITY, method=5)
    except Exception as error:
        raise UploadError(str(error)) from error
    return buffer.getvalue()


def set_cover(game, upload):
    """Store ``upload`` as the game's own cover. ``UploadError`` leaves the game as it was."""
    data = encode(upload)
    old = game.cover.name if game.cover else ""
    storage = game.cover.storage
    game.cover.save("cover.webp", ContentFile(data), save=False)
    game.save(update_fields=["cover", "modified_at"])
    if old:
        transaction.on_commit(lambda: storage.delete(old), robust=True)


def set_art(game, name):
    """Show the default cover ``name``, and drop the game's own cover."""
    if name not in DEFAULT_COVERS:
        raise ValueError(name)
    old = game.cover.name if game.cover else ""
    storage = game.cover.storage
    game.cover = ""
    game.cover_art = name
    game.save(update_fields=["cover", "cover_art", "modified_at"])
    if old:
        transaction.on_commit(lambda: storage.delete(old), robust=True)
