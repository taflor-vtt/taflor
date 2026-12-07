"""User preferences (SPEC §5.1, §7.12, OD-9) and the core's own: the frame
of a user's tokens, their ping style, their colour, their cursor style and
their movement trail (the dice preferences are in ``taflor_server.dice``).

Every preference is a namespaced key ``<plugin>.<key>`` in ``UserPrefs``, in
the instance scope or a game's scope; ``user_prefs`` reads them with the
game's values over the instance's, ``set_user_prefs`` writes them. The core's
own keys carry the ids of the base plugins they move to (§7.16) and ``core``
for the colour; ``CORE_KEYS`` lists them. PhaseSix's ``TablePreferences``
and ``DicePreferences`` columns map to these keys one to one (§14.3 pass 1).

Unlike the dice preferences, which travel in every roll, other members see
these on tokens: a token wears the frame of its source's frame user
(``owner.frame_user_id`` in its shape: a player's characters and pets), every
other token the GM's (foes, NPCs, unowned tokens). A user's
colour marks their pings, rulers and the like for everyone; blank means the
automatic colour the client derives from the user id. A user's trail is what
the tokens they move leave behind, on everyone's screen. The state of
a table carries them as ``looks`` (see ``table_looks``), and saving sends a
``looks`` message to the open tables where the user is a member.
"""

import json
import re

from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext as _

from taflor_server import bundled, protocol
from taflor_server.host import ROLE_GM, ROLE_PLAYER, get_host
from taflor_server.models import Table, UserPrefs

#: ``<plugin id>.<short name>`` (SPEC §2.7: prefs ``<id>.<key>``).
KEY_RE = re.compile(r"[a-z0-9][a-z0-9-]{1,31}\.[a-z0-9][a-z0-9-]{0,31}")
#: The most a scope's ``values`` may take, as compact JSON.
MAX_VALUES_BYTES = 16 * 1024

#: The core's preferences: the HTTP API's field names (``FIELDS`` here,
#: ``dice.PREFERENCE_FIELDS``) and their keys in ``UserPrefs.values``.
CORE_KEYS = {
    "token_frame": "token-frames.frame",
    "ping_style": "pings.style",
    "color": "core.color",
    "cursor_style": "cursors.style",
    "trail_style": "trails.style",
    "skin": "dice-skins.skin",
    "effects": "dice-effects.effects",
    "effect_tint": "dice-effects.tint",
}

# The client keeps the matching registries (``tokenFrames.js``, ``Ping.js``,
# ``cursorStyles.js``, ``userTrails.js``);
# a name that is not listed here is never stored or sent.
# Each list starts with the core's own value, followed by the bundled plugins'
# entries in their load order (their manifests' ``tokenFrames``, ``pingStyles``,
# ``cursorStyles`` and ``trails``).
# "classic" is the core's plain ring.
TOKEN_FRAMES = ("classic", *bundled.ids("tokenFrames"))
# The ripple is the core's default ping.
PING_STYLES = ("ripple", *bundled.ids("pingStyles"))
# The client's ghost cursor styles (``cursorStyles.js``), the core's arrow first.
CURSOR_STYLES = ("arrow", *bundled.ids("cursorStyles"))
# The client's movement trails (``userTrails.js``): "none" is the core's, no marks.
TRAIL_STYLES = ("none", *bundled.ids("trails"))
#: The bundled names of each field and its registry (§7.6).
_NAMES = {
    "token_frame": ("tokenFrames", lambda: TOKEN_FRAMES),
    "ping_style": ("pingStyles", lambda: PING_STYLES),
    "cursor_style": ("cursorStyles", lambda: CURSOR_STYLES),
    "trail_style": ("trails", lambda: TRAIL_STYLES),
}


def known(field, value):
    """Whether ``value`` is a name the preference ``field`` may give: the
    core's or a bundled plugin's (``TOKEN_FRAMES`` and the others), or one of
    a plugin installed for the whole instance (``locks.instance_has``).
    Preferences go with the user to every game, so a game that doesn't load
    that plugin shows the default."""
    from taflor_server import locks

    registry, names = _NAMES[field]
    return value in names() or locks.instance_has(registry, value)


DEFAULT_TOKEN_FRAME = "classic"
DEFAULT_PING_STYLE = "ripple"
DEFAULT_CURSOR_STYLE = "arrow"
DEFAULT_TRAIL_STYLE = "trails:steps"
FIELDS = ("token_frame", "ping_style", "color", "cursor_style", "trail_style")
# A change of these shows on other members' screens through ``looks``.
LOOKS_FIELDS = {"token_frame", "color", "trail_style"}
# Always used with fullmatch: "$" in a match would let a trailing newline through.
COLOR_RE = re.compile(r"#[0-9a-f]{6}")


class PreferencesError(ValueError):
    pass


def _authenticated(user):
    return user is not None and user.is_authenticated


def user_prefs(user, game=None):
    """``user``'s preferences as ``{key: value}``: the instance scope, with
    ``game``'s values (a ``Game`` or its id) over it. Empty for anonymous
    users."""
    if not _authenticated(user):
        return {}
    return user_prefs_of([user.pk], game).get(user.pk, {})


def user_prefs_of(user_ids, game=None):
    """``{user_id: {key: value}}`` for ``user_ids`` like ``user_prefs``, in
    one query; users without any preferences are left out."""
    game_id = getattr(game, "pk", game)
    scope = Q(game__isnull=True)
    if game_id is not None:
        scope |= Q(game_id=game_id)
    rows = UserPrefs.objects.filter(scope, user_id__in=user_ids)
    found = {}
    # The instance rows first, so a game's values win.
    for row in sorted(rows, key=lambda row: row.game_id is not None):
        if isinstance(row.values, dict):
            found.setdefault(row.user_id, {}).update(row.values)
    return found


def set_user_prefs(user, values, game=None):
    """Merge ``values`` (``{key: value}``) into ``user``'s preferences in
    the instance scope or ``game``'s and return the scope's keys that
    changed. A value of None removes the key. Callers validate the values;
    this checks the keys and the size."""
    if not isinstance(values, dict):
        raise PreferencesError(_("Expected a JSON object."))
    for key in values:
        if not isinstance(key, str) or not KEY_RE.fullmatch(key):
            raise PreferencesError(_("Unknown field: %(field)s") % {"field": key})
    with transaction.atomic():
        prefs, _created = UserPrefs.objects.select_for_update().get_or_create(
            user=user, game=game
        )
        stored = dict(prefs.values) if isinstance(prefs.values, dict) else {}
        changed = []
        for key, value in values.items():
            if value is None:
                if key in stored:
                    del stored[key]
                    changed.append(key)
            elif stored.get(key) != value:
                stored[key] = value
                changed.append(key)
        if changed:
            size = len(json.dumps(stored, separators=(",", ":")).encode())
            if size > MAX_VALUES_BYTES:
                raise PreferencesError(_("Too many preferences."))
            prefs.values = stored
            prefs.save()
    return changed


def _values(values):
    """The core's table preferences (``FIELDS``) from a user's preferences,
    with defaults for missing or retired names."""
    token_frame = values.get(CORE_KEYS["token_frame"])
    ping_style = values.get(CORE_KEYS["ping_style"])
    color = values.get(CORE_KEYS["color"])
    cursor_style = values.get(CORE_KEYS["cursor_style"])
    trail_style = values.get(CORE_KEYS["trail_style"])
    return {
        "token_frame": token_frame
        if known("token_frame", token_frame)
        else DEFAULT_TOKEN_FRAME,
        "ping_style": ping_style
        if known("ping_style", ping_style)
        else DEFAULT_PING_STYLE,
        "color": color if isinstance(color, str) and COLOR_RE.fullmatch(color) else "",
        "cursor_style": cursor_style
        if known("cursor_style", cursor_style)
        else DEFAULT_CURSOR_STYLE,
        "trail_style": trail_style
        if known("trail_style", trail_style)
        else DEFAULT_TRAIL_STYLE,
    }


def ping_style(user):
    """The style the user's pings show in, for everyone (``ping`` messages)."""
    return preferences(user)["ping_style"]


def cursor_style(user):
    """The style the user's ghost cursor shows in, for everyone (``cursor`` messages)."""
    return preferences(user)["cursor_style"]


def preferences(user):
    """The user's preferences (``FIELDS``), defaults filling the gaps."""
    return _values(user_prefs(user))


def color(user):
    """The colour the user chose (``#rrggbb``), or None for the automatic
    one, which every client derives from the user id."""
    return preferences(user)["color"] or None


def clean_preferences(data):
    """Validate a (partial) update of some of ``FIELDS``.

    ``color`` is ``#rrggbb`` (stored in lower case) or blank for the automatic one.
    """
    if not isinstance(data, dict):
        raise PreferencesError(_("Expected a JSON object."))
    unknown = set(data) - set(FIELDS)
    if unknown:
        raise PreferencesError(
            _("Unknown field: %(field)s") % {"field": sorted(unknown)[0]}
        )
    if "token_frame" in data and not known("token_frame", data["token_frame"]):
        raise PreferencesError(_("Unknown token frame."))
    if "ping_style" in data and not known("ping_style", data["ping_style"]):
        raise PreferencesError(_("Unknown ping style."))
    if "cursor_style" in data and not known("cursor_style", data["cursor_style"]):
        raise PreferencesError(_("Unknown cursor style."))
    if "trail_style" in data and not known("trail_style", data["trail_style"]):
        raise PreferencesError(_("Unknown trail style."))
    cleaned = dict(data)
    if "color" in data:
        color = data["color"].lower() if isinstance(data["color"], str) else None
        if color != "" and (color is None or not COLOR_RE.fullmatch(color)):
            raise PreferencesError(_("A colour is #rrggbb or blank."))
        cleaned["color"] = color
    return cleaned


def save_preferences(user, data):
    """Apply a validated update, tell the user's open tables and return the result."""
    cleaned = clean_preferences(data)
    # The automatic colour is no stored value: blank removes the key.
    values = {
        CORE_KEYS[field]: (None if field == "color" and value == "" else value)
        for field, value in cleaned.items()
    }
    with transaction.atomic():
        stored_before = user_prefs(user)
        set_user_prefs(user, values)
        stored_after = user_prefs(user)
        before, after = _values(stored_before), _values(stored_after)
        # Compared as read, defaults included: storing a default changes
        # nothing, except that a frame chosen now (or no longer) moves the
        # user in or out of ``looks.frames_unset``, which a skin's default
        # frame follows.
        if any(before[field] != after[field] for field in LOOKS_FIELDS) or (
            _frame_chosen(stored_before) != _frame_chosen(stored_after)
        ):
            transaction.on_commit(lambda: broadcast_looks(user))
    return after


def _frame_chosen(values):
    """Whether a user's stored preferences name a token frame a plugin offers:
    if not, their tokens wear the default, which a skin may replace."""
    return known("token_frame", values.get(CORE_KEYS["token_frame"]))


def table_looks(table, members=None):
    """The token frames, colours and trails of a table's members, as its
    clients resolve them.

    ``frames`` maps the id of every member (``TableHost.members``, the GMs
    and players) to their token frame: a token wears the frame of its
    ``owner.frame_user_id``. ``gm`` is the frame of the other tokens, the
    first GM's (``gm_id``, ``TableHost.gm_user_ids``). ``colors`` maps the id
    of every member who chose a colour to it; the others keep their
    automatic colour. ``trails`` maps the id of every member who chose
    another trail than the default to it: what the tokens that member moves
    leave behind, for everyone.

    ``frames_unset`` lists, in order, the members in ``frames`` who chose no
    frame (or one no plugin offers any more): their frame is the default,
    which the page's skin may replace with its own (its ``defaults.frame``,
    SPEC §7.6). A frame chosen on purpose, "classic" too, is not in it.
    """
    host = get_host()
    if members is None:
        members = host.members(table)
    user_ids = {
        member.user_id for member in members if member.role in (ROLE_GM, ROLE_PLAYER)
    }
    gm_ids = host.gm_user_ids(table)
    gm_id = gm_ids[0] if gm_ids else None
    if gm_id is not None:
        user_ids.add(gm_id)
    stored = user_prefs_of(user_ids, table.game_id)
    values = {user_id: _values(prefs) for user_id, prefs in stored.items()}
    frames = {user_id: value["token_frame"] for user_id, value in values.items()}
    chosen = {user_id for user_id, prefs in stored.items() if _frame_chosen(prefs)}
    return {
        "colors": {
            str(user_id): value["color"]
            for user_id, value in values.items()
            if value["color"]
        },
        "trails": {
            str(user_id): value["trail_style"]
            for user_id, value in values.items()
            if value["trail_style"] != DEFAULT_TRAIL_STYLE
        },
        "gm": frames.get(gm_id, DEFAULT_TOKEN_FRAME),
        "gm_id": gm_id,
        "frames": {
            str(user_id): frames.get(user_id, DEFAULT_TOKEN_FRAME)
            for user_id in sorted(user_ids)
        },
        "frames_unset": sorted(user_ids - chosen),
    }


def broadcast_looks(user):
    """Send the new ``looks`` to every open table where ``user`` is a member.

    Only tables with somebody at them are asked (one cache read for all,
    then the host's members per open table); the others get the looks when
    they are opened.
    """
    # Imported here: ``presence`` reads a viewer's colour from this module.
    from taflor_server import presence

    open_ids = presence.tables_with_people(Table.objects.values_list("pk", flat=True))
    host = get_host()
    for table in Table.objects.filter(pk__in=open_ids).select_related("game"):
        members = host.members(table)
        if any(member.user_id == user.pk for member in members):
            send_looks(table, members)


def send_looks(table, members=None):
    """Send ``table``'s current ``looks`` to everyone at it, e.g. after its
    members changed (``api.members_changed``)."""
    message = {"type": "looks", "looks": table_looks(table, members)}
    protocol.group_send(table.gm_group, message)
    protocol.group_send(table.players_group, message)
