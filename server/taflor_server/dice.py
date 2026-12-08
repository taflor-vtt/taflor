"""Dice on the virtual table: rolls (``roll_expression``), the ``dice.rolled``
broadcast and the rolling user's dice preferences (skin, effects and their
colour).

A roll goes through the host's dice system (``TableHost.dice_system``) when
it has one; without, the core rolls standard expressions (``NdS``, ``NdS+M``).
Rolls are recorded in the host's ``RollLog`` when it has one (the
``rolls`` capability), which the table's dice log reads: the core hands the
host each roll's log entry (``log_entry``, SPEC §8.5) and shapes the entries
of ``RollLog.history`` per reader (``roll_history``).

A die placed on the table (``TableObject.KIND_DIE``) is table state only:
``roll_die`` draws its value without a log entry or exploding.
"""

import json
import logging
import random
import re
import uuid

from django.db import transaction
from django.utils.translation import gettext as _

from taflor_server import bundled, preferences, protocol
from taflor_server.host import MANUAL_ROLLS, ROLE_GM, DieFace, RollResult, get_host
from taflor_server.preferences import CORE_KEYS

logger = logging.getLogger(__name__)

# The client keeps the matching registries (skins and effects); a name that
# is not listed here is never stored or sent.
# The skins of the bundled plugins (their manifests' ``diceSkins``):
# dice-skins, then sea-pack.
SKINS = bundled.ids("diceSkins")
# "none", then the effects of the bundled plugins (their manifests'
# ``diceEffects``): dice-effects, then sea-pack.
EFFECTS = ("none", *bundled.ids("diceEffects"))
# The dice events a user picks an effect for. They follow what the dice system
# sends, with no rule of the core (D13): ``one`` a die's first face is a 1,
# ``six`` a face exploded (the key the d6's 6 had, kept for stored
# preferences), ``explode`` its extra die, ``crit``/``megacrit`` the roll's
# ``classes``.
EVENTS = ("one", "six", "explode", "crit", "megacrit")
# The colour of the effects: each event's own, or the roller's player colour
# as the base, shaded per event on the client.
EFFECT_TINTS = ("event", "player")
DEFAULT_SKIN = "dice-skins:light"
DEFAULT_EFFECT_TINT = "event"
DEFAULT_EFFECTS = {
    "one": "none",
    "six": "dice-effects:glow",
    "explode": "dice-effects:burst",
    "crit": "dice-effects:glow",
    "megacrit": "dice-effects:flash",
}
ROLL_HISTORY_PAGE_SIZE = 20
#: The fields of ``dice.rolled`` a roll log entry keeps (SPEC §8.5): the roll
#: and who rolled, without the tray's look and the delivery fields.
LOG_ENTRY_FIELDS = (
    "roll_id",
    "at",
    "roller",
    "actor",
    "color_user_id",
    "by_user_id",
    "header",
    "description",
    "roll_string",
    "modifier",
    "total",
    "classes",
    "summary",
    "dice",
    "ext",
    "initiative",
)
#: ``roll_message``'s default colour: the user who rolled.
ROLLER = object()

#: A ``RollResult.ext`` encoded as JSON is at most this many bytes.
EXT_MAX_BYTES = 4096
#: ``RollResult.ext`` nests at most this deep (objects and lists).
EXT_MAX_DEPTH = 16
#: The keys of ``RollResult.ext``: dice system ids.
EXT_KEY = re.compile(r"[a-z0-9][a-z0-9-]{0,31}(?:\.[a-z0-9][a-z0-9-]{0,31})?")
#: A roll's ``description`` is at most this long (SPEC §6.6): the socket's
#: ``roll`` refuses a longer one, a host's is cut (``roll_message``).
DESCRIPTION_MAX = 2000
#: A roll's summary line is at most this long in each language, as the client
#: shows it (``diceResult.js`` ``SUMMARY_MAX``): longer ones are cut.
SUMMARY_MAX = 200
#: A language tag of a summary (``common/v1.json#/$defs/lang``).
SUMMARY_LANG = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
#: A summary has at most this many languages.
SUMMARY_LANGS = 32
#: The key of a roll's ``context`` that is the server's (SPEC §6.6, §8.5).
CONTEXT_SERVER_KEY = "taflor"


def clean_ext(ext):
    """``RollResult.ext`` as the message carries it: a JSON object keyed by
    dice system ids, at most ``EXT_MAX_BYTES`` encoded, as a copy. ValueError
    for anything else (a host's dice system made it)."""
    if ext is None:
        return {}
    if not isinstance(ext, dict):
        raise ValueError("RollResult.ext must be a dict")
    for key in ext:
        if not isinstance(key, str) or not EXT_KEY.fullmatch(key):
            raise ValueError(f"RollResult.ext key {key!r} is no dice system id")
    _check_depth(ext, EXT_MAX_DEPTH)
    try:
        text = json.dumps(ext, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError(f"RollResult.ext is not JSON: {error}") from None
    if len(text.encode()) > EXT_MAX_BYTES:
        raise ValueError(f"RollResult.ext is over {EXT_MAX_BYTES} bytes")
    copy = json.loads(text)
    if copy != ext:
        # json.dumps turns tuples into lists and int keys into strings.
        raise ValueError("RollResult.ext must be JSON (lists, string keys)")
    return copy


def clean_summary(summary):
    """``RollResult.summary`` as the message carries it: None, or a copy of a
    ``{lang: text}`` with ``en`` and non-empty texts, each cut to
    ``SUMMARY_MAX`` characters. ValueError for anything else (a host's dice
    system made it)."""
    if summary is None:
        return None
    if not isinstance(summary, dict) or "en" not in summary:
        raise ValueError("RollResult.summary must be a dict with 'en'")
    if len(summary) > SUMMARY_LANGS:
        raise ValueError(f"RollResult.summary has over {SUMMARY_LANGS} languages")
    cleaned = {}
    for lang, text in summary.items():
        if not isinstance(lang, str) or not SUMMARY_LANG.fullmatch(lang):
            raise ValueError(f"RollResult.summary key {lang!r} is no language")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"RollResult.summary[{lang!r}] must be text")
        line = " ".join(text.split())
        if len(line) > SUMMARY_MAX:
            line = line[: SUMMARY_MAX - 1].rstrip() + "…"
        cleaned[lang] = line
    return cleaned


def clean_context(context, actor=None, token=None):
    """A ``roll``'s ``context`` for ``DiceSystem.evaluate`` (SPEC §6.6, §8.5):
    a JSON object of at most ``EXT_MAX_BYTES`` encoded and ``EXT_MAX_DEPTH``
    levels, as a copy, without a key ``taflor`` the sender gave, and with the
    server's ``{"actor", "token"}`` there: the checked ``SourceRef`` and token
    (None when the roll names none). ValueError for anything else."""
    if context is None:
        context = {}
    if not isinstance(context, dict):
        raise ValueError("a roll's context must be an object")
    _check_depth(context, EXT_MAX_DEPTH)
    try:
        text = json.dumps(context, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError, RecursionError) as error:
        raise ValueError(f"a roll's context is not JSON: {error}") from None
    if len(text.encode()) > EXT_MAX_BYTES:
        raise ValueError(f"a roll's context is over {EXT_MAX_BYTES} bytes")
    cleaned = json.loads(text)
    cleaned[CONTEXT_SERVER_KEY] = {
        "actor": actor.as_dict() if actor is not None else None,
        "token": str(token.pk) if token is not None else None,
    }
    return cleaned


def _check_depth(value, levels):
    """ValueError when ``value`` nests objects and lists deeper than
    ``levels`` (also for a circular reference), before ``json.dumps`` could
    run out of stack."""
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, dict | list | tuple):
            if depth > levels:
                raise ValueError(f"RollResult.ext nests deeper than {levels} levels")
            children = item.values() if isinstance(item, dict) else item
            stack.extend((child, depth + 1) for child in children)


PreferencesError = preferences.PreferencesError
#: The dice preferences of the HTTP API (``CORE_KEYS`` names their keys).
PREFERENCE_FIELDS = ("skin", "effects", "effect_tint")


def dice_preferences(user):
    """The user's skin, effects and effect colour, defaults filling whatever
    is not stored."""
    values = preferences.user_prefs(user)
    skin = values.get(CORE_KEYS["skin"])
    effect_tint = values.get(CORE_KEYS["effect_tint"])
    stored = values.get(CORE_KEYS["effects"])
    effects = dict(DEFAULT_EFFECTS)
    if isinstance(stored, dict):
        effects.update(
            (event, name)
            for event, name in stored.items()
            if event in EVENTS and known_effect(name)
        )
    return {
        "skin": skin if known_skin(skin) else DEFAULT_SKIN,
        "effects": effects,
        "effect_tint": effect_tint
        if effect_tint in EFFECT_TINTS
        else DEFAULT_EFFECT_TINT,
    }


def known_skin(value):
    """Whether a user's dice preferences may name the skin ``value``: a
    bundled plugin's (``SKINS``) or one installed for the instance
    (``locks.instance_has``)."""
    from taflor_server import locks

    return value in SKINS or locks.instance_has("diceSkins", value)


def known_effect(value):
    """Whether a user's dice preferences may name the effect ``value``:
    ``EFFECTS`` or one installed for the instance."""
    from taflor_server import locks

    return value in EFFECTS or locks.instance_has("diceEffects", value)


def die_skin(user):
    """The skin a new die of ``user`` gets: their dice skin, else the default."""
    return dice_preferences(user)["skin"]


def roll_die(sides):
    """One throw of a placed die: 1 to ``sides`` (Python's ``random``),
    never exploding."""
    return random.randint(1, sides)


def clean_preferences(data):
    """Validate a (partial) update ``{skin?, effects?: {event: effect},
    effect_tint?}``."""
    if not isinstance(data, dict):
        raise PreferencesError(_("Expected a JSON object."))
    unknown = set(data) - set(PREFERENCE_FIELDS)
    if unknown:
        raise PreferencesError(
            _("Unknown field: %(field)s") % {"field": sorted(unknown)[0]}
        )
    cleaned = {}
    if "skin" in data:
        skin = data["skin"]
        if not known_skin(skin):
            raise PreferencesError(_("Unknown dice skin."))
        cleaned["skin"] = skin
    if "effect_tint" in data:
        if data["effect_tint"] not in EFFECT_TINTS:
            raise PreferencesError(_("Unknown effect colour."))
        cleaned["effect_tint"] = data["effect_tint"]
    if "effects" in data:
        effects = data["effects"]
        if not isinstance(effects, dict):
            raise PreferencesError(_("effects must be a JSON object."))
        cleaned["effects"] = {}
        for event, name in effects.items():
            if event not in EVENTS:
                raise PreferencesError(_("Unknown dice event."))
            if not known_effect(name):
                raise PreferencesError(_("Unknown dice effect."))
            cleaned["effects"][event] = name
    return cleaned


def save_preferences(user, data):
    """Apply a validated update and return the resulting preferences."""
    cleaned = clean_preferences(data)
    with transaction.atomic():
        if "effects" in cleaned:
            stored = preferences.user_prefs(user).get(CORE_KEYS["effects"])
            stored = stored if isinstance(stored, dict) else {}
            cleaned["effects"] = {**stored, **cleaned["effects"]}
        preferences.set_user_prefs(
            user, {CORE_KEYS[field]: value for field, value in cleaned.items()}
        )
    return dice_preferences(user)


#: A standard expression the core rolls without a dice system: ``2d6+1``.
STANDARD_ROLL = re.compile(
    r"^\s*(\d{1,3})?\s*[dDwW]\s*(\d{1,4})\s*(?:([+-])\s*(\d{1,4}))?\s*$"
)
#: At most this many dice per standard roll.
MAX_STANDARD_DICE = 100


def roll_expression(table, expression, context=None):
    """Roll ``expression`` at ``table``: a ``RollResult``. ValueError when
    it can't be rolled.

    The table's dice system (a server extension's or the host's,
    ``registry.dice_system_for``) parses and evaluates it, with ``context``
    (``clean_context``, ``{}`` without one), when there is one; without,
    the core rolls ``NdS`` and ``NdS±M`` (no exploding)."""
    from taflor_server import registry

    system = registry.dice_system_for(table)
    if system is not None:
        return system.evaluate(system.parse(expression), context or {}, random)
    match = STANDARD_ROLL.match(expression or "")
    if match is None:
        raise ValueError(f"not a standard roll: {expression!r}")
    count = int(match[1] or 1)
    sides = int(match[2])
    if not 1 <= count <= MAX_STANDARD_DICE or sides < 2:
        raise ValueError(f"not a standard roll: {expression!r}")
    modifier = int(match[4] or 0) * (-1 if match[3] == "-" else 1)
    faces = [DieFace(sides, roll_die(sides)) for _ in range(count)]
    return RollResult(
        expression=expression.strip(),
        dice=faces,
        total=sum(face.value for face in faces) + modifier,
        detail={"modifier": modifier},
    )


def manual_rolls(table):
    """Which rolls ``table``'s players make with real dice: "none",
    "initiative" or "all" (``MANUAL_ROLLS``, SPEC §8.5). The host's answer
    (``manual_rolls``, by default the game's setting), or more where the
    dice system's ``manual_rolls`` asks for more."""
    host = get_host()
    rank = MANUAL_ROLLS.index
    value = host.manual_rolls(table)
    if value not in MANUAL_ROLLS:
        logger.warning("The host's manual_rolls answered %r, read as none", value)
        value = "none"
    from taflor_server import registry

    forced = getattr(registry.dice_system_for(table, host), "manual_rolls", None)
    if forced in MANUAL_ROLLS and rank(forced) > rank(value):
        value = forced
    return value


def owner_color(record):
    """Whose colour a roll for a source shows in the dice log: the player
    it belongs to (``SourceRecord.frame_user_id``, else its one owner), None
    for a source of nobody or of several players (an NPC, a foe)."""
    if record is None:
        return None
    if record.frame_user_id is not None:
        return record.frame_user_id
    owners = record.owner_user_ids
    return owners[0] if len(owners) == 1 else None


def roll_message(
    result,
    user=None,
    *,
    name=None,
    header="",
    description="",
    actor=None,
    color_user_id=ROLLER,
):
    """The ``dice.rolled`` message of ``result`` (a ``RollResult``) as the GM
    gets it, with the roller's dice preferences for the dice tray.

    ``name`` is who rolled as the log shows it (a token's name), None for
    the user themselves; ``actor`` the ``SourceRef`` of the token's source
    (whose sheet the roll belongs to), or None. ``color_user_id`` is whose
    colour the log row shows: the roller's unless given, e.g. the owner of
    the source rolled for (``owner_color``). ``description`` is cut to
    ``DESCRIPTION_MAX`` characters: a host may pass a long text field."""
    prefs = dice_preferences(user)
    user_id = user.pk if user is not None and user.is_authenticated else None
    if color_user_id is ROLLER:
        color_user_id = user_id
    return {
        "type": "dice.rolled",
        # The roll's one id: the log entry the host keeps has it too.
        "roll_id": uuid.uuid4().hex,
        "at": protocol.server_time(),
        "roller": name,
        "actor": actor.as_dict() if actor is not None else None,
        "color_user_id": color_user_id,
        "header": header,
        "description": str(description or "")[:DESCRIPTION_MAX],
        "roll_string": result.expression,
        "modifier": (result.detail or {}).get("modifier", 0),
        "total": result.total,
        "classes": list(result.classes),
        "summary": clean_summary(getattr(result, "summary", None)),
        "dice": [
            {"value": face.value, "sides": face.sides, "exploded": face.exploded}
            for face in result.dice
        ],
        "ext": clean_ext(getattr(result, "ext", None)),
        "by_user_id": user_id,
        "skin": prefs["skin"],
        "effects": prefs["effects"],
        "effect_tint": prefs["effect_tint"],
        "player_color": _player_color(user)
        if prefs["effect_tint"] == "player"
        else None,
    }


def broadcast_roll(
    table,
    message,
    token=None,
    batch=None,
    initiative=False,
    reply_to=None,
    anonymous=False,
):
    """Send a ``dice.rolled`` message (``roll_message``) to both groups of
    ``table`` once committed.

    A roll for ``token`` carries its ``token_id``, so the dice land on it;
    players never get the id of a token hidden from them. ``batch`` groups
    the rolls of one request, ``initiative`` marks an initiative roll.
    ``reply_to`` ``(channel name, request)``: the sender's copy echoes the
    request (``protocol.group_send``). ``anonymous`` keeps the roller from
    the players as for a hidden token, also without a token here (a game
    roll whose token is hidden at another table)."""
    message = dict(message)
    if initiative:
        message["initiative"] = True
    if batch is not None:
        message["batch"] = batch
    if token is not None:
        message["token_id"] = str(token.pk)
    players_message = message
    if anonymous or (token is not None and token.hidden_from_players):
        players_message = {
            **message,
            "token_id": None,
            "roller": None,
            "actor": None,
            # The owner's colour and the system's data (a skill, a minimum)
            # may tell whose roll it was.
            "color_user_id": None,
            "ext": None,
        }

    def send():
        protocol.group_send(table.gm_group, message, reply_to=reply_to)
        protocol.group_send(table.players_group, players_message, reply_to=reply_to)

    transaction.on_commit(send)


def log_entry(message, token=None):
    """The roll log entry of a ``dice.rolled`` ``message`` (``roll_message``):
    its ``LOG_ENTRY_FIELDS`` as the GM gets them, and ``hidden`` when the roll
    is for ``token`` and that is hidden from the players (``roll_history``
    shapes it for them)."""
    entry = {key: message[key] for key in LOG_ENTRY_FIELDS if key in message}
    if token is not None and token.hidden_from_players:
        entry["hidden"] = True
    return entry


def record_roll(table, user, actor, result, message, token=None, visibility="all"):
    """Keep ``result`` in the host's ``RollLog`` (``actor``: the token's
    ``SourceRef`` or None), with the log entry of its ``dice.rolled``
    ``message`` (``log_entry``; ``token``: the token the dice land on);
    nothing without a log."""
    log = get_host().roll_log(table)
    if log is not None:
        from taflor_server import hooks

        entry = log_entry(message, token)
        log.record(table.game, table, user, actor, result, visibility, entry)
        hooks.send(
            hooks.roll_recorded,
            table=table,
            user=user,
            actor=actor,
            result=result,
            entry=entry,
            visibility=visibility,
        )


def roll_history(table, user, cursor=None):
    """A page of the game's logged rolls for a table's dice log, newest
    first: ``{"records": [entry, ...], "cursor": <the next older page's> or
    None}`` from the host's ``RollLog.history``, None without a log.

    Each entry keeps the ``LOG_ENTRY_FIELDS``. Readers other than the GM get
    a roll for a hidden token like its ``dice.rolled``: ``roller``,
    ``actor``, ``color_user_id`` and ``ext`` null; only the GM sees
    ``hidden``."""
    host = get_host()
    log = host.roll_log(table)
    if log is None:
        return None
    page = log.history(table.game, user, cursor, ROLL_HISTORY_PAGE_SIZE)
    for_gm = host.role_for(table, user) == ROLE_GM
    following = page.get("cursor")
    return {
        "records": [_shape_entry(entry, for_gm) for entry in page["records"]],
        "cursor": None if following is None else str(following),
    }


def _shape_entry(entry, for_gm):
    shaped = {key: entry[key] for key in LOG_ENTRY_FIELDS if key in entry}
    if entry.get("hidden"):
        if for_gm:
            shaped["hidden"] = True
        else:
            shaped["roller"] = None
            shaped["actor"] = None
            shaped["color_user_id"] = None
            shaped["ext"] = None
    return shaped


def _player_color(user):
    """The colour the user chose for the table (``#rrggbb``), or None for the
    automatic one, which every client derives from the user id."""
    if user is None or not user.is_authenticated:
        return None
    return preferences.color(user)
