"""The clock kind and the two commands that change clocks."""

import json
from pathlib import Path

from taflor_server import api

#: The kind, named after the plugin: the server half of its kind ``clock``.
KIND = "clocks:clock"

#: The data's schema, the same file as the plugin's ``data/clock.schema.json``.
SCHEMA = json.loads(
    (Path(__file__).parent / "clock.schema.json").read_text(encoding="utf-8")
)

#: The kind's fields, as the plugin's manifest has them but ``dataSchema``.
SPEC = {
    "layer": "objects",
    "unit": "px",
    "minSize": 48,
    "maxSize": 240,
    "defaults": {"width": 96, "height": 96, "data": {"segments": 4, "filled": 0}},
    "playerFields": {"create": False, "update": []},
}


def clean(patch, obj):
    """Refuses a clock with more segments filled than it has."""
    data = patch.get("data")
    if data is None:
        return patch
    current = obj.data if obj is not None else {}
    segments = data.get("segments", current.get("segments", 4))
    filled = data.get("filled", current.get("filled", 0))
    if filled > segments:
        raise api.ProtocolError(
            f"a clock of {segments} segments can't have {filled} filled",
            code="x.clocks.overfilled",
        )
    return patch


#: ``x.clocks.add``: a new clock with ``segments`` segments, centred on ``x``, ``y``.
ADD_SCHEMA = {
    "type": "object",
    "required": ["x", "y", "segments"],
    "properties": {
        "x": {"type": "number", "minimum": -100000, "maximum": 100000},
        "y": {"type": "number", "minimum": -100000, "maximum": 100000},
        "segments": {"enum": [4, 6, 8]},
        "name": {"type": "string", "maxLength": 100},
    },
    "additionalProperties": False,
}


def add(message):
    """Creates the clock and replies with its id."""
    size = SPEC["defaults"]["width"]
    payload = message.payload
    clock = api.create_object(
        message.table,
        message.user,
        KIND,
        {
            "x": payload["x"] - size / 2,
            "y": payload["y"] - size / 2,
            "name": payload.get("name", ""),
            "data": {"segments": payload["segments"], "filled": 0},
        },
    )
    return {"id": str(clock.pk)}


#: ``x.clocks.tick``: fill one more segment of the clock ``id`` (``by`` 1) or clear one (-1).
TICK_SCHEMA = {
    "type": "object",
    "required": ["id", "by"],
    "properties": {
        "id": {"type": "string", "maxLength": 64},
        "by": {"enum": [-1, 1]},
    },
    "additionalProperties": False,
}


def tick(message):
    """Fills or clears one segment and replies with the number filled."""
    # It reads, adds and writes: the table's lock, held until the handler's transaction ends,
    # keeps a second tick from reading the clock in between.
    api.table_lock(message.table)
    clock = api.get_object(message.table, message.payload["id"])
    if clock.kind != KIND:
        raise api.ProtocolError("that is no clock", code="x.clocks.no-clock")
    data = clock.data or {}
    filled = data.get("filled", 0) + message.payload["by"]
    if filled > data.get("segments", 4):
        raise api.ProtocolError("the clock is full", code="x.clocks.full")
    if filled < 0:
        raise api.ProtocolError("the clock is empty", code="x.clocks.empty")
    api.update_object(
        message.table,
        clock.pk,
        {"data": {**data, "filled": filled}},
        by=message.user.pk,
    )
    return {"filled": filled}
