# Seed for T24: a stand-in campaign whose tables carry the old sandbox's demo scene
# (``scene.py``) with the stand-in host's records behind the tokens, plus what makes it the
# busy scene of S4 (``EXTRAS``): every catalogue of the base plugins 1-6 (SPEC §7.16) is on
# it, animated where the catalogue animates.
#
#   table "scene":        the scene with a table effect, no cloth pattern
#   table "scene-<key>":  the same scene, cloth pattern <key> on (PATTERNS env: keys, or
#                         "all" for every pattern of the cloth-patterns plugin; default
#                         linen)
#
# On the scene: the effect marker (fire), markers, two image frames (wood, polaroid), notes on
# their papers, animated paths (march, glint, sparkle), candles and a lamp, dice. The GM and
# the player have token frames, trails, cursors and pings of their own (preferences), so the
# looks, the trails of a drag and the ghost cursors use them.
#
# The campaign's GM ("t24-gm") and player ("t24-player", who plays the three heroes and owns
# the pet) get their roles from ``StandInHost``. The heroes, the pet and the foes have token
# pictures, generated into MEDIA_ROOT. Prints JSON with the table ids and a session key for
# the GM and one for the player. Run it with the scratch settings, after ``migrate``:
#   DJANGO_SETTINGS_MODULE=taflor_server.tools.perf.scratch_settings \
#       uv run python manage.py shell < taflor_server/tools/perf/seed.py
# The tables open at /<table id>/. ``ab.mjs`` runs this file with ``runpy`` against an older
# revision too: it then takes ``scene.py`` from beside this file, not from that revision.
import hashlib
import importlib.util
import io
import json
import os
import re

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.auth.models import User
from django.contrib.sessions.backends.db import SessionStore
from django.core.files import File
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from PIL import Image, ImageDraw

from taflor_server.models import Game, Table, TableObject, TableProp
from taflor_server.table_settings import PATTERN_IMAGE
from taflor_server.testing.standin.models import Campaign, ScopeLink, World

# Run as a file (runpy, ab.mjs): the scene beside it, also against an older revision. Piped
# into ``manage.py shell`` there is no such file (``__file__`` is the shell command's).
HERE = os.path.dirname(os.path.abspath(globals().get("__file__", "")))
if os.path.exists(os.path.join(HERE, "scene.py")):
    import sys

    sys.path.insert(0, HERE)
    import scene as demo
else:
    from taflor_server.tools.perf import scene as demo

# The scene names every plugin's entries and kinds as ``<plugin>:<name>`` (N1, migration
# 0003). A revision before it knows the base plugins' entries and kinds by their bare names
# (sea-pack's had its prefix already), so an A/B across N1 seeds the older side with those.
PREFIXED_IDS = (
    importlib.util.find_spec("taflor_server.migrations.0003_plugin_ids") is not None
)
# The plugins whose ids 0003 prefixed (its BASE_IDS and KINDS), so no other text is touched.
BASE_PLUGINS = (
    "cloth-patterns",
    "cursors",
    "dice",
    "dice-effects",
    "dice-skins",
    "effects-magic",
    "effects-water",
    "effects-weather",
    "effects-wonders",
    "fog-styles",
    "gminfo",
    "image-frames",
    "markers",
    "measure",
    "media",
    "papers",
    "paths",
    "pings",
    "props-basic",
    "token-frames",
    "trails",
)
BASE_PREFIX = re.compile(rf"^(?:{'|'.join(BASE_PLUGINS)}):([a-z0-9][a-z0-9-]*)$")


def revision_ids(value):
    """``value`` with the ids as this revision stores them: as they are from N1 on, else
    every base plugin's ``<plugin>:<name>`` (strings, dict keys and values, lists) bare."""
    if PREFIXED_IDS:
        return value
    if isinstance(value, str):
        match = BASE_PREFIX.match(value)
        return match.group(1) if match else value
    if isinstance(value, dict):
        return {revision_ids(key): revision_ids(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(revision_ids(item) for item in value)
    return value


def short(key):
    """A cloth pattern's name without its plugin: the tables are named by it, the same on
    both sides of an A/B."""
    return key.rsplit(":", 1)[-1]


gm, _ = User.objects.get_or_create(username="t24-gm")
player, _ = User.objects.get_or_create(username="t24-player")
users = {demo.GM_ID: gm, demo.PLAYER_ID: player}

for identifier, procedural in (
    ("candle", "props-basic:candle"),
    ("electric-lamp", "props-basic:lamp"),
):
    candle = procedural == "props-basic:candle"
    TableProp.objects.get_or_create(
        identifier=identifier,
        defaults=dict(
            names={"en": identifier},
            procedural=revision_ids(procedural),
            size=0.12 if candle else 0.35,
            light_color="#ffb35c" if candle else "#e9f1ff",
            light_radius=3 if candle else 6,
            light_intensity=1,
            light_flicker=candle,
        ),
    )

# A fresh campaign each run: its records are the tokens' sources.
Game.objects.filter(key="t24").delete()
Campaign.objects.filter(name="T24 campaign").delete()
world, _ = World.objects.get_or_create(name="T24 world")
campaign = Campaign.objects.create(name="T24 campaign", gm=gm, world=world)
game = Game.objects.create(key="t24", name="T24 campaign")
ScopeLink.objects.create(game=game, campaign=campaign)


def picture(name):
    """A 256 px token picture for ``name``: a coloured disc with its initial."""
    path = f"standin/tokens/{hashlib.sha1(name.encode()).hexdigest()[:12]}.png"
    if not default_storage.exists(path):
        hue = int(hashlib.sha1(name.encode()).hexdigest()[:6], 16)
        color = ((hue >> 16) & 0xFF, (hue >> 8) & 0xFF, hue & 0xFF)
        image = Image.new("RGB", (256, 256), color)
        draw = ImageDraw.Draw(image)
        draw.ellipse((24, 24, 232, 232), fill=tuple(255 - c for c in color))
        draw.text((112, 104), name[:1], fill=color, font_size=48)
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        default_storage.save(path, ContentFile(buffer.getvalue()))
    return default_storage.url(path)


heroes, foes, pet = demo.standin_sources(campaign, player, picture)
objects, _views = demo.scene(heroes, foes, pet)


def extras():
    """What S4's busy scene adds to the sandbox scene: animated paths in sight (the scene's
    own one is hidden) and more markers, on the battlemap."""
    z = max(obj["z"] for obj in objects) + 1
    return [
        demo.path(
            "perf-path-glint",
            "Glint",
            [demo.point(2, 12.5), demo.point(6, 13), demo.point(10, 12.5)],
            z,
            style="paths:dashed",
            color="#f2c14e",
            motion="paths:glint",
        ),
        demo.path(
            "perf-path-sparkle",
            "Sparkle",
            [demo.point(12, 1.5), demo.point(15, 1), demo.point(18, 1.5)],
            z,
            color="#7ad0f0",
            motion="paths:sparkle",
        ),
        demo.marker(
            "perf-marker-treasure",
            "Treasure",
            demo.point(13, 9),
            z,
            "position",
            "markers:treasure",
        ),
        demo.marker(
            "perf-marker-waypoint",
            "Waypoint",
            demo.point(4, 3),
            z,
            "position",
            "markers:waypoint",
        ),
    ]


objects = revision_ids([*objects, *extras()])
# The looks: each member's token frame, trail, ghost cursor and ping (preferences.FIELDS).
LOOKS = {
    gm: {
        "token_frame": "token-frames:runestone",
        "trail_style": "trails:sparks",
        "cursor_style": "cursors:orb",
        "ping_style": "pings:starburst",
    },
    player: {
        "token_frame": "token-frames:filigree",
        "trail_style": "trails:stars",
        "cursor_style": "cursors:quill",
        "ping_style": "pings:beacon",
    },
}
try:
    from taflor_server.preferences import save_preferences
except ImportError:
    save_preferences = None
for user, looks in LOOKS.items():
    if save_preferences:
        save_preferences(user, revision_ids(looks))
# The table effect of the plain scene (catalogue 1 of SPEC §7.16).
EFFECT = revision_ids(
    {"kind": "effects-magic:fireflies", "layer": "below", "intensity": 0.6}
)
battlemap = os.path.join(
    settings.BASE_DIR, "taflor_server/static/table/sandbox/battlemap.jpg"
)


def known_patterns():
    """The cloth patterns this revision knows: the cloth-patterns plugin's
    (``table_settings.pattern_keys()``), or before the plugin (S4-E2) ``PATTERNS``; ab.mjs
    seeds older revisions with this file too."""
    try:
        from taflor_server.table_settings import pattern_keys
    except ImportError:
        from taflor_server.table_settings import PATTERNS as keys
    else:
        keys = pattern_keys()
    return [key for key in keys if key != PATTERN_IMAGE]


# Only patterns the revision knows get a table: a table with an unknown key would draw some
# fallback, and an A/B would compare that with the other side's real pattern. The skipped ones
# are printed, so ab.mjs can say so.
# PATTERNS names them without their plugin (``linen``, as the tables are named).
requested = [short(key) for key in os.environ.get("PATTERNS", "linen").split(",")]
known = {short(key): key for key in known_patterns()}
patterns = (
    list(known.values())
    if requested == ["all"]
    else [known[key] for key in requested if key in known]
)
skipped_patterns = (
    [] if requested == ["all"] else [key for key in requested if key not in known]
)
ids = {}
for name, table_settings in (
    ("scene", {"effect": EFFECT}),
    *(
        (
            f"scene-{short(key)}",
            {"pattern": {"enabled": True, "key": key, "opacity": 0.3}},
        )
        for key in patterns
    ),
):
    table = Table.objects.create(game=game, name=name, settings=table_settings)
    for obj in objects:
        row = TableObject(
            table=table,
            kind=obj["kind"],
            name=obj["name"],
            x=obj["x"],
            y=obj["y"],
            width=obj["width"],
            height=obj["height"],
            z=obj["z"],
            layer=obj["layer"],
            hidden=obj["hidden"],
            locked=obj["locked"],
            source=obj.get("source"),
            data=obj["data"],
            created_by=gm,
        )
        if obj["kind"] == "map":
            with open(battlemap, "rb") as handle:
                row.file.save("battlemap.jpg", File(handle), save=False)
        row.save()
        # The player's die (the heroes' tokens are the player's through their sources).
        controllers = [users[user_id] for user_id in obj.get("controlled_by", ())]
        if controllers and obj["kind"] != "token":
            row.controlled_by.set(controllers)
    ids[name] = table.pk


def session_for(user):
    session = SessionStore()
    session[SESSION_KEY] = str(user.pk)
    session[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
    session[HASH_SESSION_KEY] = user.get_session_auth_hash()
    session.create()
    return session.session_key


print(
    json.dumps(
        {
            "tables": ids,
            "skipped_patterns": skipped_patterns,
            "session": session_for(gm),
            "player_session": session_for(player),
        }
    )
)
