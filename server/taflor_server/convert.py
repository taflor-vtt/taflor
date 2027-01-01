"""Converting notes to GM info and back (``object.convert``, MCP ``convert_to``).

The object keeps its id, ``z`` and ``locked`` and changes its kind in place:

- A note becomes GM info pinned 24 px right of and below its top-left
  corner, hidden whatever it was. Its name without a trailing "(GM)", "(SL)"
  or "(Spielleitung)" is the heading; a blank one takes the first line of the
  text. The text stays, the note's look (paper, font, colour, ...), size,
  rotation and controllers go. A wide "Titel: ..." banner of at most two
  lines becomes a section, headed by its text's first heading. A note whose
  text is longer than ``protocol.GMINFO_MAX_TEXT`` is refused, not cut.
- GM info becomes a hidden note whose top-left corner lies 24 px left of and
  above the pin, ``NOTE_WIDTH`` wide and as tall as its text needs. Its
  section flag and icon go.

Players who saw a converted note get ``object.deleted``; a hidden note or GM
info never reached them, so they hear nothing. Migration
``table/0030_convert_gm_notes`` applies the note rules once to the old hidden
GM notes; keep the two in step.
"""

import copy
import re

from django.db import transaction
from django.utils.translation import gettext as _

from taflor_server import fog, operations, protocol, shaping
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError

# Where the pin of a converted note goes: this far into it from its top-left
# corner, so it sits on the note's first line.
ANCHOR_OFFSET = 24
# At most this many objects are converted by one ``object.convert``.
MAX_CONVERT = 50
GM_SUFFIX = re.compile(r"\s*\((?:GM|SL|Spielleitung)\)\s*$")
BANNER_PREFIX = re.compile(r"^\s*(?:Titel|Title)\s*:\s*", re.IGNORECASE)
HEADING = re.compile(r"^#{1,6}\s+")
MAX_NAME = TableObject._meta.get_field("name").max_length
TARGETS = {
    TableObject.KIND_GMINFO: TableObject.KIND_NOTE,
    TableObject.KIND_NOTE: TableObject.KIND_GMINFO,
}

# A converted note's width, and the bounds of its height, in px.
NOTE_WIDTH = 360
NOTE_HEIGHTS = (200, 600)
# Roughly what fits in one line and the height of a line of a note, in px.
NOTE_LINE_CHARACTERS = 45
NOTE_LINE_HEIGHT = 22


def note_height(text):
    """A height that shows short texts whole. The table makes a paper note
    taller where a longer text needs it."""
    lines = sum(
        max(1, -(-len(line) // NOTE_LINE_CHARACTERS)) for line in text.splitlines()
    )
    low, high = NOTE_HEIGHTS
    return max(low, min(high, 60 + lines * NOTE_LINE_HEIGHT))


def note_text(obj):
    data = obj.data if isinstance(obj.data, dict) else {}
    return data.get("text") if isinstance(data.get("text"), str) else ""


def text_lines(text):
    return [line.strip() for line in text.splitlines() if line.strip()]


def first_line(text, headings_only=False):
    """The first line of ``text`` (with ``headings_only``: its first Markdown
    heading) without heading marks and emphasis, or ""."""
    for line in text_lines(text):
        if HEADING.match(line):
            return HEADING.sub("", line).strip("*_ ")
        if not headings_only:
            return line.lstrip("#").strip("*_ ")
    return ""


def is_banner(obj, text):
    """A "Titel: ..." banner: a wide note of at most two lines."""
    return (
        bool(BANNER_PREFIX.match(obj.name))
        and obj.width > obj.height
        and len(text_lines(text)) <= 2
    )


def gminfo_heading(name, text, banner):
    if banner:
        heading = first_line(text, headings_only=True) or BANNER_PREFIX.sub("", name)
    else:
        heading = GM_SUFFIX.sub("", name).strip() or first_line(text)
    return heading.strip()[:MAX_NAME]


def to_gminfo(obj):
    """Turn the note ``obj`` into GM info in memory."""
    data = obj.data if isinstance(obj.data, dict) else {}
    text = note_text(obj)
    banner = is_banner(obj, text)
    size = protocol.GMINFO_SIZE
    obj.name = gminfo_heading(obj.name, text, banner)
    obj.kind = TableObject.KIND_GMINFO
    obj.x = protocol.clamp(round(obj.x + ANCHOR_OFFSET - size / 2, 2))
    obj.y = protocol.clamp(round(obj.y + ANCHOR_OFFSET - size / 2, 2))
    obj.width = obj.height = size
    obj.rotation = 0
    obj.layer = TableObject.LAYER_OBJECTS
    obj.hidden = True
    obj.data = protocol.with_ext(
        {**protocol.GMINFO_DEFAULTS, "text": text, "section": banner}, data
    )


def to_note(obj):
    """Turn the GM info ``obj`` into a hidden note in memory."""
    data = obj.data if isinstance(obj.data, dict) else {}
    text = data.get("text") if isinstance(data.get("text"), str) else ""
    half = obj.width / 2
    obj.kind = TableObject.KIND_NOTE
    obj.x = protocol.clamp(round(obj.x + half - ANCHOR_OFFSET, 2))
    obj.y = protocol.clamp(round(obj.y + half - ANCHOR_OFFSET, 2))
    obj.width = NOTE_WIDTH
    obj.height = note_height(text)
    obj.rotation = 0
    obj.layer = TableObject.LAYER_OBJECTS
    obj.hidden = True
    obj.data = protocol.with_ext({"text": text}, data)


def convert_objects(table, ids, to):
    """Convert the objects ``ids`` of ``table`` to ``to`` (the kind
    ``TableObject.KIND_GMINFO`` or ``KIND_NOTE``) and tell everyone; return them in the order of ``ids``.

    Every one must be of the other kind (notes for GM info, GM info for
    notes), or nothing changes.
    """
    if to not in TARGETS:
        raise ProtocolError(_("unknown kind"))
    source = TARGETS[to]
    with transaction.atomic():
        fog.lock(table)
        locked = table.tableobject_set.select_for_update(of=("self",))
        found = {obj.pk: obj for obj in locked.filter(pk__in=ids)}
        if len(found) != len(ids):
            raise protocol.unknown_object()
        if any(obj.kind != source for obj in found.values()):
            raise ProtocolError(
                _("only notes become GM info")
                if to == TableObject.KIND_GMINFO
                else _("only GM info becomes a note")
            )
        if to == TableObject.KIND_GMINFO:
            # Refused rather than cut: nothing of a note's text is lost.
            for object_id in ids:
                if len(note_text(found[object_id])) > protocol.GMINFO_MAX_TEXT:
                    raise ProtocolError(
                        _("the text of %(name)s is too long for GM info")
                        % {"name": found[object_id].name or _("a note")},
                        code=protocol.PAYLOAD_TOO_LARGE,
                    )
        converted, was_hidden, changes = [], {}, {}
        for object_id in ids:
            obj = found[object_id]
            was_hidden[obj.pk] = obj.hidden_from_players
            before = copy.copy(obj)
            (to_gminfo if to == TableObject.KIND_GMINFO else to_note)(obj)
            obj.save()
            obj.controlled_by.clear()
            changes.update(operations.refresh_fog(table, before, obj))
            converted.append(obj)
    sending = shaping.Shaper(table)
    for obj in converted:
        operations.after_commit(
            protocol.broadcast_upserted,
            obj,
            was_hidden=was_hidden[obj.pk],
            shaper=sending,
        )
    operations.broadcast_fog_changes(table, changes, told=set(was_hidden))
    return converted
