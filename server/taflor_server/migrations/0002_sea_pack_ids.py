"""The sea entries' stored ids become sea-pack's (decision D18, SPEC §7.11).

The seafaring catalogue entries moved from the core into the bundled plugin
``sea-pack``. Its persisted ids are ``sea-pack:<name>``, so every stored bare
id of one of them is renamed, e.g. the image frame ``porthole`` becomes
``sea-pack:porthole``. The legacy dice skin ``scrimshaw`` becomes
``sea-pack:whalebone``.

The rename goes by object kind and JSON path, never by string: ``porthole``
is a token frame in a token's ``data.frame`` and an image frame in
``data.imageFrame``, and ``data.style`` is a note paper, a path style or a
marker style depending on the kind. Every other value stays as it is
(unknown values, other plugins' ids, ids already renamed, ``oldprint``,
``ocean_storm``), so running it twice changes nothing.

It renames these places:
- ``Table.settings``: ``effect.kind``;
- ``TableObject.data`` of any kind: ``effect.kind``, ``imageFrame``,
  ``fog.style``; of a token ``frame``; of a die ``skin``; of a path
  ``style``, ``motion``, ``start``, ``end``; of a marker ``style``; of a note
  ``style`` and ``font``;
- ``UserPrefs.values``: ``token-frames.frame``, ``pings.style``,
  ``cursors.style``, ``trails.style``, ``dice-skins.skin`` and every event of
  ``dice-effects.effects``.

The reverse strips ``sea-pack:`` from the same places (``scrimshaw`` comes
back as ``whalebone``). The table below is this migration's own copy, frozen
as it was written.
"""

from django.db import migrations

PREFIX = "sea-pack:"

SEA_IDS = {
    "tableEffects": ("seagulls", "bioluminescence", "shallows", "tradewinds"),
    "imageFrames": ("porthole", "wanted", "netrope", "hull", "treasuremap"),
    "fogStyles": ("seachart", "deepwater"),
    "tokenFrames": ("helm", "porthole", "lifebuoy", "compassrose", "waves"),
    "pingStyles": ("anchor", "cannonball", "spyglass"),
    "cursorStyles": ("cutlass", "spyglass", "hook"),
    "trails": ("wake",),
    "diceSkins": (
        "seaglass",
        "driftwood",
        "doubloon",
        "whalebone",
        "krakenink",
        "coralreef",
        "barnacle",
        "seachart",
        "jollyroger",
    ),
    "diceEffects": ("tidalwave", "cannonfire", "doubloons"),
    "pathStyles": (
        "wake",
        "pegleg",
        "rhumbline",
        "current",
        "kelp",
        "net",
        "shipsroute",
    ),
    "pathMotions": ("bob", "tide", "gust"),
    "pathMarkers": ("anchor",),
    "markerStyles": ("anchor", "jollyroger", "whirlpool", "seaspray"),
    "notePapers": ("wanted", "logbook"),
    "noteFonts": ("pirate",),
}
OLDER = {"diceSkins": {"scrimshaw": "whalebone"}}

FORWARD = {
    registry: {
        **{name: PREFIX + name for name in names},
        **{old: PREFIX + new for old, new in OLDER.get(registry, {}).items()},
    }
    for registry, names in SEA_IDS.items()
}
BACKWARD = {
    registry: {PREFIX + name: name for name in names}
    for registry, names in SEA_IDS.items()
}

#: ``(kind or None for any kind, path, registry)`` of ``TableObject.data``.
OBJECT_PLACES = (
    (None, ("effect", "kind"), "tableEffects"),
    (None, ("imageFrame",), "imageFrames"),
    (None, ("fog", "style"), "fogStyles"),
    ("token", ("frame",), "tokenFrames"),
    ("die", ("skin",), "diceSkins"),
    ("path", ("style",), "pathStyles"),
    ("path", ("motion",), "pathMotions"),
    ("path", ("start",), "pathMarkers"),
    ("path", ("end",), "pathMarkers"),
    ("marker", ("style",), "markerStyles"),
    ("note", ("style",), "notePapers"),
    ("note", ("font",), "noteFonts"),
)
#: ``(path, registry)`` of ``Table.settings``.
TABLE_PLACES = ((("effect", "kind"), "tableEffects"),)
#: ``UserPrefs.values`` keys holding one id.
PREF_PLACES = (
    ("token-frames.frame", "tokenFrames"),
    ("pings.style", "pingStyles"),
    ("cursors.style", "cursorStyles"),
    ("trails.style", "trails"),
    ("dice-skins.skin", "diceSkins"),
)
#: ``UserPrefs.values`` key holding ``{event: effect id}``.
PREF_EFFECTS = ("dice-effects.effects", "diceEffects")

BATCH = 500


def rename_at(value, path, names):
    """Rename the id at ``path`` in the dict ``value`` in place by ``names``
    (``{old: new}``); whether it changed."""
    for key in path[:-1]:
        value = value.get(key) if isinstance(value, dict) else None
    if not isinstance(value, dict):
        return False
    old = value.get(path[-1])
    if isinstance(old, str) and old in names:
        value[path[-1]] = names[old]
        return True
    return False


def rename_object_data(kind, data, table):
    changed = False
    for place_kind, path, registry in OBJECT_PLACES:
        if place_kind in (None, kind):
            changed |= rename_at(data, path, table[registry])
    return changed


def rename_settings(settings, table):
    changed = False
    for path, registry in TABLE_PLACES:
        changed |= rename_at(settings, path, table[registry])
    return changed


def rename_prefs(values, table):
    changed = False
    for key, registry in PREF_PLACES:
        changed |= rename_at(values, (key,), table[registry])
    key, registry = PREF_EFFECTS
    effects = values.get(key) if isinstance(values, dict) else None
    if isinstance(effects, dict):
        for event in list(effects):
            changed |= rename_at(effects, (event,), table[registry])
    return changed


def _rewrite(queryset, fields, field, rename):
    """Save the rows of ``queryset`` (only ``fields`` loaded) whose ``field``
    ``rename(row)`` changed, in batches."""
    changed = []
    for row in queryset.only("pk", *fields).iterator(chunk_size=BATCH):
        if rename(row):
            changed.append(row)
        if len(changed) >= BATCH:
            queryset.model.objects.bulk_update(changed, [field])
            changed = []
    if changed:
        queryset.model.objects.bulk_update(changed, [field])


def run(apps, table):
    Table = apps.get_model("table", "Table")
    TableObject = apps.get_model("table", "TableObject")
    UserPrefs = apps.get_model("table", "UserPrefs")
    _rewrite(
        Table.objects.all(),
        ("settings",),
        "settings",
        lambda row: rename_settings(row.settings, table),
    )
    _rewrite(
        TableObject.objects.all(),
        ("kind", "data"),
        "data",
        lambda row: rename_object_data(row.kind, row.data, table),
    )
    _rewrite(
        UserPrefs.objects.all(),
        ("values",),
        "values",
        lambda row: rename_prefs(row.values, table),
    )


def forward(apps, schema_editor):
    run(apps, FORWARD)


def backward(apps, schema_editor):
    run(apps, BACKWARD)


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0001_taflor_initial"),
    ]

    operations = [
        migrations.RunPython(forward, backward, elidable=False),
    ]
