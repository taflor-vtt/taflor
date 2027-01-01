"""Maps, images, audio and video on a table: objects made from an uploaded file.

The size of such an object is known only once its file arrives, so writing the
object list does not create one: its creator answers with the host's way to
upload (``DocHost.upload_hint``). The host signs the fields and serves the
upload; ``check_upload`` checks them before it signs, and ``upload`` checks
them again when the file arrives, places the object (the table may have
changed since) and makes it with ``api.create_file_object`` (the
upload checks of the file, broadcast to open tables) as its last step.

What a host keeps of an upload besides the object (a handout of its plot)
is its own: it registers its image creator in place of the core's
(``register_creator(..., replace=True)``) with its fields, and acts on the
object ``upload`` returns.
"""

import math
from pathlib import PurePosixPath

from django.core.exceptions import ValidationError
from django.db import transaction

from taflor_server import api, protocol
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.table_settings import (
    MAX_GRID_SIZE,
    clean_grid_default,
    default_grid,
    grid_defaults,
)
from taflor_server.uploads import MEDIA_EXTENSIONS, media_matches_type, prepare_image

from .core import operation_errors
from .creators import (
    MAX_NAME,
    Creator,
    common_values,
    creator,
    own_fields,
    register_creator,
)
from .host import get_doc_host
from .placement import parse_position, place

MAX_WIDTH = 50_000
MAX_COLUMNS = 1000
GRID_KEYS = (
    "enabled",
    "size",
    "offset",
    "unit",
    "amount",
    "color",
    "opacity",
    "snap",
)
FORMATS = {
    TableObject.KIND_IMAGE: "JPEG, PNG, WebP or GIF",
    TableObject.KIND_AUDIO: "MP3, Ogg, WAV, WebM, M4A, AAC or FLAC",
    TableObject.KIND_VIDEO: "MP4, WebM or Ogg",
}
FORMATS[TableObject.KIND_MAP] = FORMATS[TableObject.KIND_IMAGE]
FILE_KINDS = (
    TableObject.KIND_MAP,
    TableObject.KIND_IMAGE,
    TableObject.KIND_AUDIO,
    TableObject.KIND_VIDEO,
)


def _number(name, value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationError(f"{name}: expected a number")
    if not (math.isfinite(value) and minimum <= value <= maximum):
        raise ValidationError(f"{name}: must be from {minimum} to {maximum}")
    return float(value)


def _flag(name, value):
    if not isinstance(value, bool):
        raise ValidationError(f"{name}: expected true or false")
    return value


class FileCreator(Creator):
    """A kind made from a file; ``upload`` uses the methods below.

    A host's creator subclasses one of the creators here and registers with
    ``register_creator(..., replace=True)``. It may set ``kind``,
    ``description``, ``fields`` and ``layer`` and override ``clean``,
    ``prepare``, ``box_size`` and ``data``, calling ``super()`` for the
    core's checks. ``intro``, ``size`` and ``create`` answer with the host's
    upload hint and stay as they are.
    """

    def intro(self):
        return f"{self.description} {get_doc_host().upload_hint(self.kind)}"

    def size(self, table, fields, position):
        raise ValidationError(get_doc_host().upload_hint(self.kind))

    def create(self, table, user, fields, values):
        return self.size(table, fields, None)

    def clean(self, own):
        """The creator's own fields (those of ``fields`` the writer gave),
        checked and converted; raises a ``ValidationError``. Runs before the
        host signs the fields and again when the file arrives."""
        return own

    def prepare(self, file):
        """``(content, content_type, width, height)`` of the uploaded ``file``.

        ``file`` is the upload as the host received it (a Django ``File``).
        ``content`` is a file or bytes for ``api.create_file_object``, which
        checks it again; ``width`` and ``height`` are the object's natural
        size in px. Raises a ``ValidationError`` or an ``UploadError`` for a
        file of the wrong type, which ``upload`` answers as a
        ``ValidationError``.
        """
        raise NotImplementedError

    def box_size(self, table, own, width, height):
        """The object's size for the file's ``width`` × ``height`` and the
        cleaned own fields."""
        return width, height

    def data(self, table, own):
        """The object's ``data`` besides what the kind always gets, from the
        cleaned own fields."""
        return {}


class ImageCreator(FileCreator):
    kind = TableObject.KIND_IMAGE
    description = (
        f"A picture ({FORMATS[TableObject.KIND_IMAGE]}) uploaded as a file: a "
        "handout, portrait or scenery on the table."
    )

    @property
    def fields(self):
        return {
            "width": f"Width in px, up to {MAX_WIDTH}; the height follows the "
            "picture. Default: its own size, at most "
            f"{api.MAX_IMAGE_SIDE} px on its longest side.",
        }

    def clean(self, own):
        if "width" in own:
            own = {**own, "width": _number("width", own["width"], 8, MAX_WIDTH)}
        return own

    def prepare(self, file):
        extension, width, height, content = prepare_image(file)
        scale = min(1, api.MAX_IMAGE_SIDE / max(width, height, 1))
        return content, f"image/{extension}", width * scale, height * scale

    def box_size(self, table, own, width, height):
        if "width" in own:
            return own["width"], height * own["width"] / width
        return width, height


class MapCreator(ImageCreator):
    kind = TableObject.KIND_MAP
    layer = TableObject.LAYER_MAP
    description = (
        f"A battlemap ({FORMATS[TableObject.KIND_MAP]}) uploaded as a file, on "
        "the map layer. Tokens on a map with a grid take its cell size; locking "
        "it keeps it from being dragged in play, and its fog of war can hide "
        "what the party hasn't explored yet."
    )

    @property
    def fields(self):
        return {
            **super().fields,
            "columns": "How many cells of the table grid the map is wide, e.g. the "
            "squares drawn across the picture: the map becomes that wide and its "
            "grid is on, with the table grid's cell size, so tokens fit the "
            f"squares. Up to {MAX_COLUMNS}; instead of width.",
            "grid": "The map's grid, over the table's defaults for new maps: "
            '{"enabled": true/false, "size": px per cell, "offset": [x, y] px, '
            '"unit": "m", "km", "ft" or "mi", "amount": distance per cell, "color": "#rrggbb", '
            '"opacity": 0 to 1, "snap": true/false (default true: tokens moved '
            "onto the map in play snap to its cells)}, each optional. Giving it "
            '(or columns) turns the grid on unless "enabled" is false; without '
            "either the map has none.",
            "fog": "The map's fog of war (it needs the grid): "
            '{"enabled": true/false, "range": how far a player character\'s token '
            'reveals, in the grid\'s unit (default 6 cells), "style": '
            f"{' | '.join(protocol.fog_styles())}}}, each optional. While it is on, "
            "players see only what their characters' tokens explored; tokens of "
            "player characters on the map reveal around them at once.",
        }

    def clean(self, own):
        own = super().clean(own)
        if "columns" in own:
            columns = own["columns"]
            if isinstance(columns, bool) or not isinstance(columns, int):
                raise ValidationError("columns: expected an integer")
            if not 1 <= columns <= MAX_COLUMNS:
                raise ValidationError(f"columns: must be from 1 to {MAX_COLUMNS}")
            if "width" in own:
                raise ValidationError("columns: give columns or width, not both")
        if "fog" in own:
            try:
                own = {**own, "fog": protocol.clean_fog(own["fog"])}
            except ProtocolError as error:
                raise ValidationError(f"fog: {error}") from error
        if "grid" in own:
            own = {**own, "grid": self.clean_grid(own["grid"])}
            if "columns" in own and "size" in own["grid"]:
                raise ValidationError(
                    "grid.size: columns sets the cell size; give one of them"
                )
        return own

    @staticmethod
    def clean_grid(grid):
        """``grid`` checked, in the keys of a map's ``data.grid``."""
        if not isinstance(grid, dict):
            raise ValidationError("grid: expected an object")
        unknown = sorted(set(grid) - set(GRID_KEYS))
        if unknown:
            raise ValidationError(
                f"grid: unknown key '{unknown[0]}'; keys: {', '.join(GRID_KEYS)}"
            )
        cleaned = {}
        for key, value in grid.items():
            if key in ("enabled", "snap"):
                cleaned[key] = _flag(f"grid.{key}", value)
            elif key == "offset":
                if not isinstance(value, list) or len(value) != 2:
                    raise ValidationError("grid.offset: expected [x, y]")
                cleaned["offsetX"], cleaned["offsetY"] = (
                    _number("grid.offset", item, -MAX_GRID_SIZE, MAX_GRID_SIZE)
                    for item in value
                )
            else:
                try:
                    cleaned[key] = clean_grid_default(key, value)
                except ProtocolError as error:
                    raise ValidationError(f"grid.{key}: {error}") from error
        return cleaned

    def box_size(self, table, own, width, height):
        if "columns" in own:
            own = {**own, "width": own["columns"] * grid_defaults(table)["size"]}
        return super().box_size(table, own, width, height)

    def data(self, table, own):
        data = {}
        if "columns" in own or "grid" in own:
            data["grid"] = {
                **default_grid(table),
                "enabled": True,
                **own.get("grid", {}),
            }
        if "fog" in own:
            data["fog"] = own["fog"]
        return data


class MediaCreator(FileCreator):
    @property
    def fields(self):
        return {
            "loop": "true plays it in a loop (default false).",
            "volume": "Volume from 0 to 1 (default 0.8).",
        }

    #: The first part of the content types of this kind ("audio", "video").
    media = None

    def clean(self, own):
        if "loop" in own:
            _flag("loop", own["loop"])
        if "volume" in own:
            own = {**own, "volume": _number("volume", own["volume"], 0, 1)}
        return own

    def prepare(self, file):
        """The file with the first media type of this kind its first bytes match."""
        for content_type in MEDIA_EXTENSIONS:
            if content_type.startswith(f"{self.media}/") and media_matches_type(
                file, content_type
            ):
                return file, content_type, *api.DEFAULT_SIZES[self.kind]
        raise ValidationError(
            f"The file is not {self.media} in a supported format ({FORMATS[self.kind]})."
        )

    def data(self, table, own):
        playback = {key: own[key] for key in ("loop", "volume") if key in own}
        if not playback:
            return {}
        return {"playback": {**protocol.default_playback(), **playback}}


class AudioCreator(MediaCreator):
    kind = TableObject.KIND_AUDIO
    media = "audio"
    description = (
        f"A sound or music ({FORMATS[TableObject.KIND_AUDIO]}) uploaded as a "
        "file, as a player the game master starts."
    )


class VideoCreator(MediaCreator):
    kind = TableObject.KIND_VIDEO
    media = "video"
    description = (
        f"A video ({FORMATS[TableObject.KIND_VIDEO]}) uploaded as a file, as a "
        "player the game master starts."
    )


for _creator in (ImageCreator, MapCreator, AudioCreator, VideoCreator):
    register_creator(_creator)


def check_fields(fields):
    """``(creator, own fields, common values, parsed position)`` of ``fields``.

    The same checks as writing the object list, without the database.
    """
    if not isinstance(fields, dict):
        raise ValidationError("'fields' must be an object of field values.")
    kind = fields.get("kind")
    found = creator(kind) if kind in FILE_KINDS else None
    if not isinstance(found, FileCreator):
        kinds = [k for k in FILE_KINDS if isinstance(creator(k), FileCreator)]
        raise ValidationError(f"kind: one of {', '.join(kinds)}")
    own = own_fields(fields, found)
    values = common_values(fields, found)
    position = parse_position(fields.get("position"))
    return found, found.clean(own), values, position


def check_upload(table, fields):
    """Check an upload of ``fields`` to ``table`` before the host signs it.

    Places a stand-in box, so an unknown ``near`` or ``on`` object or a cell
    off the map is refused now rather than at the upload. The caller has
    checked that its user is the table's game master (``gm_table``).
    """
    _creator, _own, _values, position = check_fields(fields)
    with transaction.atomic(), operation_errors():
        place(table, position, 1, 1)


def upload(table, user, fields, file, filename=""):
    """Create the object of signed ``fields`` from ``file`` on ``table``; return it.

    Runs inside the caller's transaction (``place`` locks the table row),
    which the caller wraps in ``remove_files_on_error``. The name defaults to
    the file name without its suffix, as on the table.

    It checks no role: the host's upload view calls ``gm_table(user,
    table.pk)`` first, as before it signed the fields.
    """
    found, own, values, position = check_fields(fields)
    with operation_errors():
        content, content_type, width, height = found.prepare(file)
        width, height = found.box_size(table, own, width, height)
        box = place(table, position, width, height)
        name = values["name"] or PurePosixPath(filename).stem[:MAX_NAME]
        return api.create_file_object(
            table,
            user,
            content,
            content_type,
            box["x"] + box["width"] / 2,
            box["y"] + box["height"] / 2,
            name=name,
            kind=found.kind if isinstance(found, ImageCreator) else None,
            hidden=values["hidden"],
            fields={
                "width": box["width"],
                "height": box["height"],
                "rotation": box["rotation"],
                "layer": values["layer"],
                "locked": values["locked"],
                "data": found.data(table, own),
            },
        )
