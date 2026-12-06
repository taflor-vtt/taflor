"""Every plugin's stored ids become ``<plugin>:<name>`` (N1, SPEC §7.11).

A stored reference to a registry entry that a plugin owns is ``<plugin>:<name>``, the bundled
base plugins included. A bare name belongs to the core. Kinds follow the same rule: ``marker``
becomes ``markers:marker``, ``die`` becomes ``dice:die``. This migration renames what is stored:
the bare ids of the base plugins (``BASE_IDS``), the legacy effect ``ocean_storm`` and the seven
base kinds (``KINDS``). sea-pack's ids were renamed by 0002 already, which runs first.

The rename goes by model, object kind and JSON path, never by string. ``light`` is a dice skin
in a die's ``data.skin``, a note ink in a note's ``data.ink`` and a marker style in a marker's
``data.style``, and every place has its own registry. A value that is not in the table stays as
it is: the core's own entries (``classic``, ``ripple``, ``arrow``, ``label``), the reserved values
(``none``, ``own``, ``image``), ids that already have a prefix and unknown values. So running it
twice changes nothing.

The places:
- ``TableObject.data`` (``OBJECT_PLACES``), by the object's kind before the rename. The data is
  renamed first, then ``kind``, in the same save.
- ``Table.settings``: ``effect.kind``, ``pattern.key`` and the kind keys of
  ``player_permissions``.
- ``UserPrefs.values``: ``token-frames.frame``, ``pings.style``, ``cursors.style``,
  ``trails.style``, ``dice-skins.skin`` and every event of ``dice-effects.effects``.
- ``TableProp.procedural``: ``candle`` and ``lamp``.

It also retires two older shapes, so that their readers can go (D5): a path's ``animate: true``
becomes ``motion: "own"`` where the path has no motion of its own, and ``animate`` is dropped.
A ``data.border`` loses its ``style`` and ``glow``.

The reverse strips the prefixes at the same places and gives the kinds their bare names back.
``ocean_storm`` comes back as ``ocean-storm``, and the two retired shapes don't come back.

The model's choices for ``TableProp.procedural`` change with it. Their ``AlterField`` changes
only the state: the database has no constraint on them.

The table below is this migration's own copy, frozen as the manifests were when it was written.
``static/table/js/idsUpgrade.json`` is generated from it and 0002's table for the browser's
remembered looks, and ``tests/test_plugin_ids_migration`` holds the three equal.
"""

from django.db import migrations, models

#: ``{registry: {plugin: names}}``: the base plugins' bare ids, as the manifests had them.
BASE_IDS = {
    "tableEffects": {
        "effects-magic": (
            "glow",
            "embers",
            "leaves",
            "fireflies",
            "starfield",
        ),
        "effects-water": (
            "ocean",
            "ocean-storm",
        ),
        "effects-weather": (
            "rain",
            "thunderstorm",
            "snow",
            "fog",
            "sandstorm",
        ),
        "effects-wonders": (
            "aurora",
            "blossoms",
            "underwater",
            "arcane",
            "hologram",
        ),
    },
    "imageFrames": {
        "image-frames": (
            "wood",
            "gilded",
            "iron",
            "neon",
            "polaroid",
            "parchment",
            "stone",
            "vines",
            "frost",
            "hud",
            "arcane",
            "flames",
            "shadow",
            "lightning",
            "stainedglass",
            "ambilight",
            "crackedglass",
            "vignette",
            "passepartout",
            "floating",
            "oldfilm",
            "candlelight",
            "mist",
            "crt",
            "tape",
        ),
    },
    "fogStyles": {
        "fog-styles": (
            "plain",
            "fog",
            "clouds",
            "darkness",
            "stars",
            "parchment",
            "ink",
            "frost",
            "arcane",
            "static",
        ),
    },
    "tokenFrames": {
        "token-frames": (
            "vine",
            "wood",
            "circuit",
            "runestone",
            "filigree",
            "rivets",
            "crystal",
            "ember",
            "arcane",
            "bone",
            "coral",
            "celestial",
            "thorns",
            "gears",
            "neon",
            "stainedglass",
            "rope",
            "feathers",
            "scales",
            "hexshield",
            "tentacles",
            "chains",
            "lightning",
            "radiant",
            "web",
        ),
    },
    "pingStyles": {
        "pings": (
            "beacon",
            "starburst",
            "crosshair",
            "heart",
            "runes",
            "splash",
            "lightning",
            "arrow",
            "flame",
            "compass",
            "portal",
            "bell",
            "eye",
            "feather",
        ),
    },
    "cursorStyles": {
        "cursors": (
            "hand",
            "crosshair",
            "orb",
            "quill",
            "wand",
            "comet",
            "rune",
            "compass",
            "pixel",
            "sword",
            "magnifier",
            "lantern",
            "wisp",
            "eye",
        ),
    },
    "trails": {
        "trails": (
            "steps",
            "stars",
            "sparks",
            "rainbow",
            "paws",
            "hooves",
            "hearts",
            "petals",
            "blood",
            "ghosts",
        ),
    },
    "diceSkins": {
        "dice-skins": (
            "light",
            "dark",
            "wood",
            "obsidian",
            "bronze",
            "jade",
            "pearl",
            "lacquer",
            "frost",
            "galaxy",
            "molten",
            "glass",
            "bone",
            "clockwork",
            "ruby",
            "neon",
            "marble",
            "amethyst",
            "sapphire",
            "gold",
            "stone",
            "aurora",
            "carbon",
            "toxic",
            "parchment",
            "bloodmoon",
            "sakura",
            "tigerseye",
            "opal",
            "malachite",
            "amber",
            "meteorite",
            "titanium",
            "rust",
            "ammonite",
            "honeycomb",
            "dragonscale",
            "sigil",
            "cloisonne",
            "porcelain",
            "kintsugi",
            "circuit",
            "pixel",
        ),
    },
    "diceEffects": {
        "dice-effects": (
            "glow",
            "burst",
            "shake",
            "flash",
            "embers",
            "runes",
            "shockwave",
            "crack",
            "lightning",
            "frostbloom",
            "starfall",
            "vortex",
            "confetti",
            "halo",
            "tendrils",
            "petals",
        ),
    },
    "pathStyles": {
        "paths": (
            "solid",
            "dashed",
            "dotted",
            "double",
            "footprints",
            "boots",
            "barefoot",
            "paws",
            "hooves",
            "claws",
            "leaves",
            "petals",
            "pebbles",
            "river",
            "vines",
            "blood",
            "embers",
            "sparkles",
            "runes",
            "chevrons",
            "string",
            "rope",
            "chain",
            "route",
            "stitches",
            "barbed",
            "wagon",
            "lava",
            "ice",
            "lightning",
            "constellation",
            "tentacles",
            "railway",
            "torches",
        ),
    },
    "pathMotions": {
        "paths": (
            "trail",
            "draw",
            "glint",
            "float",
            "wave",
            "sway",
            "pulse",
            "flicker",
            "spin",
            "turbulence",
            "march",
            "heartbeat",
            "sparkle",
            "ripple",
            "rise",
        ),
    },
    "pathMarkers": {
        "paths": (
            "arrow",
            "dot",
            "cross",
            "flag",
        ),
    },
    "markerStyles": {
        "markers": (
            "pin",
            "bone",
            "ground-arrow",
            "banner",
            "footprint",
            "target",
            "exclamation",
            "treasure",
            "waypoint",
            "warning",
            "fire",
            "light",
            "smoke",
            "sparks",
            "magic-circle",
            "mist",
            "poison",
            "frost",
            "lightning",
            "portal",
            "clouds",
        ),
    },
    "notePapers": {
        "papers": (
            "sticky",
            "parchment",
            "tablet",
            "slate",
            "index",
            "letter",
            "typewriter",
            "hologram",
        ),
    },
    "noteFonts": {
        "papers": (
            "default",
            "hand",
            "serif",
            "fantasy",
            "typewriter",
            "chalk",
            "sans",
            "tech",
            "oldprint",
        ),
    },
    "noteInks": {
        "papers": (
            "light",
            "parchment",
            "red",
            "blue",
            "green",
            "black",
        ),
    },
    "clothPatterns": {
        "cloth-patterns": (
            "grain",
            "linen",
            "marble",
            "planks",
            "flagstones",
            "cobbles",
            "hex",
            "argyle",
            "scales",
            "damask",
            "stars",
            "topo",
            "circuit",
        ),
    },
    "props": {
        "props-basic": (
            "candle",
            "lamp",
        ),
    },
}
#: Ids older than their plugin's current ones: ``{registry: {old: (plugin, name)}}``.
OLDER = {"tableEffects": {"ocean_storm": ("effects-water", "ocean-storm")}}
#: The base plugins' object kinds.
KINDS = {
    "marker": "markers:marker",
    "path": "paths:path",
    "die": "dice:die",
    "measure": "measure:measure",
    "gminfo": "gminfo:gminfo",
    "audio": "media:audio",
    "video": "media:video",
}
BARE_KINDS = {new: old for old, new in KINDS.items()}

FORWARD = {
    registry: {
        **{
            name: f"{plugin}:{name}"
            for plugin, names in plugins.items()
            for name in names
        },
        **{
            old: f"{plugin}:{name}"
            for old, (plugin, name) in OLDER.get(registry, {}).items()
        },
    }
    for registry, plugins in BASE_IDS.items()
}
BACKWARD = {
    registry: {
        f"{plugin}:{name}": name for plugin, names in plugins.items() for name in names
    }
    for registry, plugins in BASE_IDS.items()
}

#: ``(bare kind or None for any kind, path, registry)`` of ``TableObject.data``.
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
    ("note", ("ink",), "noteInks"),
)
#: ``(path, registry)`` of ``Table.settings``.
TABLE_PLACES = (
    (("effect", "kind"), "tableEffects"),
    (("pattern", "key"), "clothPatterns"),
)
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
#: What a token's border held before the frames replaced its line style.
RETIRED_BORDER_KEYS = ("style", "glow")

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


def retire_shapes(kind, data):
    """Forward only: a path's ``animate`` becomes its own motion, a border loses
    its line style and glow (D5); whether ``data`` changed."""
    changed = False
    if kind == "path" and "animate" in data:
        if data.pop("animate") is True and data.get("motion", "none") == "none":
            data["motion"] = "own"
        changed = True
    border = data.get("border")
    if isinstance(border, dict):
        for key in RETIRED_BORDER_KEYS:
            if key in border:
                del border[key]
                changed = True
    return changed


def rename_object_data(kind, data, table, forward=True):
    """Rename the ids in an object's ``data`` (a dict, in place) of the kind
    ``kind``, old or new; whether it changed."""
    if not isinstance(data, dict):
        return False
    bare = BARE_KINDS.get(kind, kind)
    changed = False
    for place_kind, path, registry in OBJECT_PLACES:
        if place_kind in (None, bare):
            changed |= rename_at(data, path, table[registry])
    if forward:
        changed |= retire_shapes(bare, data)
    return changed


def rename_kind(kind, forward=True):
    return (KINDS if forward else BARE_KINDS).get(kind, kind)


def rename_permission_keys(permissions, forward=True):
    """The kind keys of ``player_permissions`` renamed, in their order; a key
    whose new name is there already stays as it is."""
    kinds = KINDS if forward else BARE_KINDS
    renamed = {}
    for key, value in permissions.items():
        new = kinds.get(key, key)
        renamed[key if new in permissions else new] = value
    return renamed


def rename_settings(settings, table, forward=True):
    if not isinstance(settings, dict):
        return False
    changed = False
    for path, registry in TABLE_PLACES:
        changed |= rename_at(settings, path, table[registry])
    permissions = settings.get("player_permissions")
    if isinstance(permissions, dict):
        renamed = rename_permission_keys(permissions, forward)
        if list(renamed) != list(permissions):
            settings["player_permissions"] = renamed
            changed = True
    return changed


def rename_prefs(values, table):
    if not isinstance(values, dict):
        return False
    changed = False
    for key, registry in PREF_PLACES:
        changed |= rename_at(values, (key,), table[registry])
    key, registry = PREF_EFFECTS
    effects = values.get(key)
    if isinstance(effects, dict):
        for event in list(effects):
            changed |= rename_at(effects, (event,), table[registry])
    return changed


def rename_object(row, table, forward):
    changed = rename_object_data(row.kind, row.data, table, forward)
    kind = rename_kind(row.kind, forward)
    if kind != row.kind:
        row.kind = kind
        changed = True
    return changed


def rename_procedural(row, table):
    names = table["props"]
    if row.procedural in names:
        row.procedural = names[row.procedural]
        return True
    return False


def _rewrite(queryset, fields, rename):
    """Save the rows of ``queryset`` (only ``fields`` loaded) that ``rename(row)``
    changed, in batches."""
    changed = []
    for row in queryset.only("pk", *fields).iterator(chunk_size=BATCH):
        if rename(row):
            changed.append(row)
        if len(changed) >= BATCH:
            queryset.model.objects.bulk_update(changed, fields)
            changed = []
    if changed:
        queryset.model.objects.bulk_update(changed, fields)


def run(apps, table, forward):
    Table = apps.get_model("table", "Table")
    TableObject = apps.get_model("table", "TableObject")
    TableProp = apps.get_model("table", "TableProp")
    UserPrefs = apps.get_model("table", "UserPrefs")
    _rewrite(
        Table.objects.all(),
        ["settings"],
        lambda row: rename_settings(row.settings, table, forward),
    )
    _rewrite(
        TableObject.objects.all(),
        ["kind", "data"],
        lambda row: rename_object(row, table, forward),
    )
    _rewrite(
        UserPrefs.objects.all(),
        ["values"],
        lambda row: rename_prefs(row.values, table),
    )
    _rewrite(
        TableProp.objects.exclude(procedural=""),
        ["procedural"],
        lambda row: rename_procedural(row, table),
    )


def forward(apps, schema_editor):
    run(apps, FORWARD, forward=True)


def backward(apps, schema_editor):
    run(apps, BACKWARD, forward=False)


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0002_sea_pack_ids"),
    ]

    operations = [
        migrations.AlterField(
            model_name="tableprop",
            name="procedural",
            field=models.CharField(
                blank=True,
                choices=[
                    ("props-basic:candle", "candle"),
                    ("props-basic:lamp", "electric lamp"),
                ],
                max_length=20,
                verbose_name="procedural mesh",
            ),
        ),
        migrations.RunPython(forward, backward, elidable=False),
    ]
