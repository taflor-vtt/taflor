"""Writing a game export (SPEC §11.4, protocol ``export/v1/``).

``export_game(game, out)`` writes ``<game>.taflor.zip`` into the binary file ``out``, one part
after the other, so it holds at most one part in memory:

- ``export.json``: the format, the Taflor and protocol versions, the game record, its plugin
  lock as ``id@version`` with sha256 and scope, and the list of parts. It is written last, as
  the zip's last entry, once the parts are known;
- ``tables/<n>.json``: one table with its objects and its combat;
- ``documents/<n>.json``: at most ``DOCUMENTS_PER_PART`` documents and ``PART_BYTES``, the
  top-level documents first, so a document's parent is in the same or an earlier part;
- ``media/<n>.<ext>``: the files the records name (a table's cloth, an object's file, a
  document's picture), copied from the storage in chunks and stored as they are, not
  deflated: they are compressed formats already. A file the storage has lost is left
  out and its reference is null, logged.

One export of a game runs at a time (``ExportBusy`` for a second one), and the screens write
the archive into ``work_dir()`` in the data directory, never into the system's temporary
folder. ``estimate(game)`` says about how large it gets: a page refuses above ``PAGE_LIMIT``
and names the CLI.

Records keep their ids, so the import can remap references. Nothing of a user goes out: no
owners, ``created_by``, ``controlled_by``, document access rows, memberships, saved views or
rolls. Plugins are referenced, never included.
"""

import base64
import json
import logging
import posixpath
import re
import shutil
import zipfile
import zlib
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connection, transaction
from django.db.models import Sum
from django.db.models.functions import Length
from django.utils import timezone
from django.utils.translation import gettext as _

import taflor_server
from taflor_server import bundled, locks
from taflor_server.models import Combat, Document, Table, TableObject
from taflor_server.protocol import PROTOCOL_VERSION

logger = logging.getLogger(__name__)

FORMAT = 1
EXPORT_JSON = "export.json"
#: The largest JSON file of an archive (§11.4).
PART_BYTES = 32 * 1024 * 1024
#: The most documents of one part (``export/v1/documents.json``).
DOCUMENTS_PER_PART = 5000
#: A JSON part that deflates more than this is stored as it is: an import refuses entries
#: that unpack more than 100 times their packed size (the zip-bomb rule of §10.2), and a fog
#: of one value deflates far more than that.
MAX_RATIO = 80
#: Documents read from the database at once.
CHUNK = 500
#: The largest archive (by ``estimate``) a page writes. Larger ones are the CLI's.
PAGE_LIMIT = 512 * 1024 * 1024
#: What an object's record takes in an archive at most, about, without its fog.
OBJECT_BYTES = 2048
#: The first key of a game's export lock; the second is the game's pk.
LOCK_NAMESPACE = 0x544658
_SAFE = re.compile(r"[^A-Za-z0-9]")


class ExportError(Exception):
    """A game that can't be written as an archive, with the reason for people."""


class ExportBusy(ExportError):
    """Another export of the game is running."""


def work_dir():
    """``transfer/`` in the data directory (``TABLE_DATA_DIR``), created readable only by
    Taflor's user: where the screens write archives. Not the system's temporary folder,
    which may be memory. ``ImproperlyConfigured`` without a data directory."""
    data_dir = getattr(settings, "TABLE_DATA_DIR", None)
    if not data_dir:
        raise ImproperlyConfigured("Game export and import need TABLE_DATA_DIR.")
    folder = Path(data_dir) / "transfer"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _file_size(field_file):
    try:
        return field_file.storage.size(field_file.name)
    except (OSError, NotImplementedError):
        return 0


def estimate(game):
    """About how many bytes ``game``'s archive takes at most: its files as stored, its
    documents' sizes, its fog as base64 and ``OBJECT_BYTES`` per object."""
    total = _file_size(game.cover) if game.cover else 0
    for table in Table.objects.filter(game=game).exclude(cloth_image=""):
        total += _file_size(table.cloth_image)
    objects = TableObject.objects.filter(table__game=game)
    for obj in objects.exclude(file="").only("file").iterator(CHUNK):
        total += _file_size(obj.file)
    found = objects.aggregate(fog=Sum(Length("fog_explored")))
    total += objects.count() * OBJECT_BYTES + (found["fog"] or 0) * 4 // 3
    documents = Document.objects.filter(game=game)
    for document in documents.exclude(image="").only("image").iterator(CHUNK):
        total += _file_size(document.image)
    total += documents.aggregate(size=Sum("size"))["size"] or 0
    return total


def _take_lock(game):
    """The game's export lock until the transaction ends, or ``ExportBusy``."""
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_try_advisory_xact_lock(%s::integer, %s::integer)",
            [LOCK_NAMESPACE, game.pk],
        )
        if not cursor.fetchone()[0]:
            raise ExportBusy(
                _("This game is being exported already. Try again when that is done.")
            )


def hold_off(game_id):
    """Keep an export of the game from starting until the current transaction ends, or
    ``ExportBusy`` while one runs (the page's and the command line's alike). For a change that
    removes a file the export may still have to copy. Several changes may hold it off at once.

    Both sides use PostgreSQL's advisory lock of the export's transaction, never a flag: the
    database drops it when the transaction or its connection ends, so an export that was killed
    blocks nothing."""
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_try_advisory_xact_lock_shared(%s::integer, %s::integer)",
            [LOCK_NAMESPACE, game_id],
        )
        if not cursor.fetchone()[0]:
            raise ExportBusy(
                _("This game is being exported. Try again when that is done.")
            )


def file_name(game):
    """The archive's name: ``<game key>.taflor.zip``."""
    return f"{game.key}.taflor.zip"


def _now_tuple():
    return timezone.now().timetuple()[:6]


def _iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class _Writer:
    def __init__(self, out):
        self.zip = zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED)
        self.media = 0

    def json(self, name, value, what):
        content = _encode(value)
        if len(content) > PART_BYTES:
            raise ExportError(
                _("%(what)s is larger than the %(limit)s MiB an export part may have.")
                % {"what": what, "limit": PART_BYTES // (1024 * 1024)}
            )
        packed = len(zlib.compress(content, 6))
        compression = (
            zipfile.ZIP_STORED
            if len(content) > MAX_RATIO * max(packed, 1)
            else zipfile.ZIP_DEFLATED
        )
        self.zip.writestr(name, content, compress_type=compression)
        return len(content)

    def file(self, field_file, where):
        """``media/<n>.<ext>`` with the content of ``field_file``, or None for no file or one
        the storage has lost."""
        if not field_file:
            return None
        extension = posixpath.splitext(field_file.name)[1].lstrip(".").lower()
        extension = _SAFE.sub("", extension)[:10]
        self.media += 1
        name = f"media/{self.media}" + (f".{extension}" if extension else "")
        try:
            with (
                field_file.storage.open(field_file.name, "rb") as source,
                self.zip.open(self._stored(name), "w", force_zip64=True) as target,
            ):
                shutil.copyfileobj(source, target, 1024 * 1024)
        except OSError as error:
            logger.warning(
                "Export: %s lost its file %s (%s); its reference is left out",
                where,
                field_file.name,
                error,
            )
            return None
        return name

    @staticmethod
    def _stored(name):
        info = zipfile.ZipInfo(name, date_time=_now_tuple())
        info.compress_type = zipfile.ZIP_STORED
        return info

    def close(self):
        self.zip.close()


def lock_entries(game):
    """``export.json``'s ``lock``: the game's plugins as ``{id, version, sha256, scope}``."""
    lock = locks.resolve(game)
    if lock.members is None:
        return [
            {
                "id": plugin.id,
                "version": plugin.version,
                "sha256": None,
                "scope": "bundled",
            }
            for plugin in bundled.plugins()
        ]
    return [
        {
            "id": member.id,
            "version": member.version,
            "sha256": None if member.bundled else (member.sha256 or None),
            "scope": "bundled" if member.bundled else member.scope,
        }
        for member in lock.members
    ]


def _object(obj, writer):
    explored = bytes(obj.fog_explored or b"")
    return {
        "id": str(obj.pk),
        "kind": obj.kind,
        "name": obj.name,
        "x": obj.x,
        "y": obj.y,
        "width": obj.width,
        "height": obj.height,
        "rotation": obj.rotation,
        "z": obj.z,
        "layer": obj.layer,
        "hidden": obj.hidden,
        "locked": obj.locked,
        "file": writer.file(obj.file, f"the object {obj.pk}"),
        "data": obj.data if isinstance(obj.data, dict) else {},
        "source": obj.source or None,
        "fog_explored": base64.b64encode(explored).decode("ascii")
        if explored
        else None,
        "fogged": obj.fogged,
    }


def _combat(table):
    combat = Combat.objects.filter(table=table).select_related("active").first()
    if combat is None:
        return None
    return {
        "round": combat.round,
        "started": combat.started,
        # The schema names the token whose turn it is, not the combatant row.
        "active": str(combat.active.token_id) if combat.active_id else None,
        "combatants": [
            {
                "token": str(combatant.token_id),
                "initiative": combatant.initiative,
                "tiebreak": combatant.tiebreak,
                "joined_round": combatant.joined_round,
            }
            for combatant in combat.combatants.order_by("pk")
        ],
    }


def _table(table, writer):
    objects = TableObject.objects.filter(table=table).order_by("z", "pk")
    return {
        "table": {
            "id": table.pk,
            "name": table.name,
            "background_color": table.background_color,
            "cloth": writer.file(table.cloth_image, f"the table {table.pk}"),
            "settings": table.settings if isinstance(table.settings, dict) else {},
            "start_view": table.start_view
            if isinstance(table.start_view, dict)
            else None,
        },
        "objects": [_object(obj, writer) for obj in objects.iterator(CHUNK)],
        "combat": _combat(table),
    }


def _document(document, writer):
    return {
        "id": str(document.pk),
        "system": document.system,
        "type": document.type,
        "subtype": document.subtype,
        "schema_version": document.schema_version,
        "name": document.name,
        "data": document.data if isinstance(document.data, dict) else {},
        "parent": str(document.parent_id) if document.parent_id else None,
        "image": writer.file(document.image, f"the document {document.pk}"),
        "default_access": document.default_access,
    }


def document_order(game):
    """The ids of ``game``'s documents, parents before their children: level by level from
    the top-level ones, each level by id. A document in a parent cycle (which the store
    doesn't make) comes last."""
    children, top = {}, []
    rows = Document.objects.filter(game=game).values_list("pk", "parent_id")
    for pk, parent in rows.order_by("pk").iterator(CHUNK * 10):
        if parent is None:
            top.append(pk)
        else:
            children.setdefault(parent, []).append(pk)
    order, level = [], top
    while level:
        order.extend(level)
        level = [child for pk in level for child in children.pop(pk, ())]
    order.extend(pk for rest in children.values() for pk in rest)
    return order


def _document_parts(game, writer):
    """Write the documents' parts, parents before their children; their names."""
    names, part, size = [], [], 0

    def flush():
        nonlocal part, size
        name = f"documents/{len(names) + 1}.json"
        writer.json(name, {"documents": part}, name)
        names.append(name)
        part, size = [], 0

    order = document_order(game)
    for start in range(0, len(order), CHUNK):
        chunk = order[start : start + CHUNK]
        found = Document.objects.in_bulk(chunk)
        for pk in chunk:
            record = _document(found[pk], writer)
            record_size = len(_encode(record)) + 1
            if part and (
                len(part) >= DOCUMENTS_PER_PART or size + record_size > PART_BYTES - 64
            ):
                flush()
            part.append(record)
            size += record_size
    if part:
        flush()
    return names


def export_game(game, out):
    """Write ``game`` as a ``.taflor.zip`` into the binary file ``out``, from one snapshot of
    the database (REPEATABLE READ on PostgreSQL, when no transaction is open yet), so a change
    while it runs can't leave a combatant without its token or a child without its parent.
    ``ExportBusy`` while another export of the game runs, ``ExportError`` for a part larger
    than ``PART_BYTES``: what ``out`` holds then is no archive."""
    snapshot = connection.vendor == "postgresql" and not connection.in_atomic_block
    with transaction.atomic():
        if snapshot:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
                )
        _take_lock(game)
        _export(game, out)


def _export(game, out):
    writer = _Writer(out)
    try:
        tables = []
        for number, table in enumerate(
            Table.objects.filter(game=game).order_by("pk"), start=1
        ):
            name = f"tables/{number}.json"
            writer.json(
                name,
                _table(table, writer),
                _("The table %(name)s") % {"name": table.name},
            )
            tables.append(name)
        documents = _document_parts(game, writer)
        writer.json(
            EXPORT_JSON,
            {
                "format": FORMAT,
                "taflor": taflor_server.__version__,
                "protocol": PROTOCOL_VERSION,
                "exported_at": _iso(timezone.now()),
                "game": {
                    "key": game.key,
                    "name": game.name,
                    "system": game.system,
                    "settings": game.settings
                    if isinstance(game.settings, dict)
                    else {},
                    "public_view": game.public_view,
                    "cover": writer.file(game.cover, "the game's cover"),
                    "cover_art": game.cover_art,
                },
                "lock": lock_entries(game),
                "tables": tables,
                "documents": documents,
            },
            EXPORT_JSON,
        )
    finally:
        writer.close()
