"""The declarative dice spec (SPEC §8.5, OD-23) on the server: a ``DiceSystem``
built from a system plugin's manifest field ``dice``
(``protocol/schemas/dice/v1.json``).

An expression is one dice term and whole-number modifiers: ``[N]dS`` (``w``
as well as ``d``), then ``!`` (a die showing its highest face rolls again and
adds, at most ``MAX_EXPLOSIONS`` times), ``khK`` or ``klK`` (keep the K highest
or lowest dice, a die counting with its explosions), ``>=T`` (count the faces
at or above T, each exploded face on its own: the count is the result), then
``+M`` and ``-M``. ``@<name>`` with modifiers rolls the spec's named roll. The
spec's ``explode`` and ``success`` apply to every roll, its ``classes`` sort a
result by range and its ``initiative`` is how a token rolls initiative when
its source names no expression of its own.

The client reads the same spec with ``static/table/js/diceSpec.js``. Both run
the vectors of ``protocol/conformance/dice/v1.json``.

``game_system(table)`` is ``DefaultHost.dice_system``: the spec of the game's
system plugin, when the game's lock has a plugin of kind ``system`` with the
game's ``system`` id. Any other id is a host system (SPEC §8.1), and nothing is
read from a plugin for it.
"""

import json
import re
import threading
from dataclasses import dataclass

from django.utils.translation import gettext as _

from taflor_server.host import DieFace, InitiativeSpec, RollResult

#: At most this many dice per roll.
MAX_DICE = 100
#: A die has 2 to this many sides.
MAX_SIDES = 9999
#: A die that explodes rolls again at most this many times.
MAX_EXPLOSIONS = 10
#: An expression is at most this long, as the socket's ``roll`` takes it.
MAX_EXPRESSION = 200
#: A modifier, a keep count and a target are at most this large.
MAX_NUMBER = 9999

_TERM = re.compile(
    r"(?P<count>\d{1,3})?[dDwW](?P<sides>\d{1,4})(?P<explode>!)?"
    r"(?:k(?P<keep>[hl])(?P<keep_count>\d{1,3}))?(?:>=(?P<target>\d{1,4}))?"
    r"(?P<modifiers>(?:[+-]\d{1,4})*)"
)
_NAMED = re.compile(
    r"@(?P<name>[a-z0-9][a-z0-9-]{0,31})(?P<modifiers>(?:[+-]\d{1,4})*)"
)
_MODIFIER = re.compile(r"([+-])(\d{1,4})")
_DIGITS_APART = re.compile(r"\d\s+\d")
_POINTER = re.compile(r"([+-])\s*@\{((?:/(?:[^~/{}]|~[01])*)+)\}")


@dataclass(frozen=True)
class Plan:
    """A parsed roll (``SpecSystem.parse``)."""

    expression: str
    count: int
    sides: int
    explode: bool
    keep: str | None  # "h" or "l"
    keep_count: int
    target: int | None
    modifier: int


class SpecSystem:
    """A ``DiceSystem`` (SPEC §8.5) that rolls by a declarative spec."""

    def __init__(self, system_id, spec):
        self.id = system_id
        self.spec = spec if isinstance(spec, dict) else {}

    def parse(self, expression):
        """The ``Plan`` of ``expression``. ValueError for anything the spec's
        grammar doesn't take."""
        if not isinstance(expression, str) or len(expression) > MAX_EXPRESSION:
            raise ValueError(f"not a roll: {expression!r}")
        # Spaces between the parts are fine, inside a number they are not.
        if _DIGITS_APART.search(expression):
            raise ValueError(f"not a roll: {expression!r}")
        compact = re.sub(r"\s+", "", expression)
        named = _NAMED.fullmatch(compact)
        if named is not None:
            roll = (self.spec.get("rolls") or {}).get(named["name"])
            base = roll.get("expression") if isinstance(roll, dict) else None
            if not isinstance(base, str) or base.lstrip().startswith("@"):
                raise ValueError(f"no such roll: {named['name']!r}")
            plan = self.parse(base)
            extra = _modifiers(named["modifiers"])
            return Plan(
                expression.strip(),
                plan.count,
                plan.sides,
                plan.explode,
                plan.keep,
                plan.keep_count,
                plan.target,
                plan.modifier + extra,
            )
        match = _TERM.fullmatch(compact)
        if match is None:
            raise ValueError(f"not a roll: {expression!r}")
        count = int(match["count"] or 1)
        sides = int(match["sides"])
        keep_count = int(match["keep_count"] or 0)
        target = match["target"]
        if not 1 <= count <= MAX_DICE or not 2 <= sides <= MAX_SIDES:
            raise ValueError(f"not a roll: {expression!r}")
        if match["keep"] and not 1 <= keep_count <= count:
            raise ValueError(f"not a roll: {expression!r}")
        if target is None and isinstance(self.spec.get("success"), int):
            target = self.spec["success"]
        if target is not None and not 1 <= int(target) <= MAX_NUMBER:
            raise ValueError(f"not a roll: {expression!r}")
        return Plan(
            expression.strip(),
            count,
            sides,
            bool(match["explode"]) or self.spec.get("explode") is True,
            match["keep"],
            keep_count,
            None if target is None else int(target),
            _modifiers(match["modifiers"]),
        )

    def evaluate(self, plan, context, rng):
        """Roll ``plan`` with ``rng`` (``random`` or a ``random.Random``).
        ``context`` is the roll's (SPEC §8.5): the spec reads nothing of it."""
        faces = []
        dice = []  # per die: the indexes of its faces
        for _die in range(plan.count):
            own = []
            value = rng.randint(1, plan.sides)
            for explosion in range(MAX_EXPLOSIONS + 1):
                again = (
                    plan.explode and value == plan.sides and explosion < MAX_EXPLOSIONS
                )
                own.append(len(faces))
                faces.append(DieFace(plan.sides, value, exploded=again))
                if not again:
                    break
                value = rng.randint(1, plan.sides)
            dice.append(own)
        kept = range(len(dice))
        detail = {"modifier": plan.modifier}
        if plan.keep is not None:
            totals = [sum(faces[index].value for index in own) for own in dice]
            # Ties keep the earlier die, in both directions.
            order = sorted(
                range(len(dice)),
                key=lambda die: (
                    -totals[die] if plan.keep == "h" else totals[die],
                    die,
                ),
            )
            kept = sorted(order[: plan.keep_count])
            dropped = sorted(set(range(len(dice))) - set(kept))
            detail["dropped"] = [index for die in dropped for index in dice[die]]
        kept_faces = [faces[index] for die in kept for index in dice[die]]
        if plan.target is not None:
            total = sum(1 for face in kept_faces if face.value >= plan.target)
        else:
            total = sum(face.value for face in kept_faces)
        total += plan.modifier
        return RollResult(
            expression=plan.expression,
            dice=faces,
            total=total,
            classes=self.classes(total),
            detail=detail,
            summary=self.summary(total),
        )

    def classes(self, total):
        """The names of the spec's classes whose range holds ``total``, in
        the spec's order."""
        return [entry["name"] for entry in self._holding(total)]

    def _holding(self, total):
        """The spec's classes (with a name) whose range holds ``total``."""
        found = []
        for entry in self.spec.get("classes") or ():
            if not isinstance(entry, dict) or not isinstance(entry.get("total"), dict):
                continue
            bounds = entry["total"]
            low, high = bounds.get("min"), bounds.get("max")
            if isinstance(low, int) and total < low:
                continue
            if isinstance(high, int) and total > high:
                continue
            if isinstance(entry.get("name"), str):
                found.append(entry)
        return found

    def summary(self, total):
        """The label of the first of the spec's classes whose range holds
        ``total`` and that has one, as a copy, or None: the line under the
        total (the declarative ``dice.summary``)."""
        for entry in self._holding(total):
            label = entry.get("label")
            if isinstance(label, dict) and label:
                return _texts(label)
        return None

    def initiative(self, record, token):
        """The source's own spec when its provider gives one, else the
        spec's ``initiative`` expression, else None: entered by hand."""
        if record is not None and record.initiative is not None:
            return record.initiative
        expression = self.spec.get("initiative")
        if not isinstance(expression, str) or not expression:
            return None
        return InitiativeSpec(
            expression,
            label=_("Initiative (%(expression)s)") % {"expression": expression},
        )


def _modifiers(text):
    total = sum(
        int(number) * (-1 if sign == "-" else 1)
        for sign, number in _MODIFIER.findall(text or "")
    )
    return total


def actor_expression(expression, data):
    """``expression`` with every ``@{/pointer}`` modifier replaced by the
    whole number at that JSON Pointer of ``data`` (an actor's data, SPEC
    §8.4), 0 where there is none or it isn't a whole number. Each value is cut
    to ``MAX_NUMBER`` either way, so the result parses like any expression."""

    def number(match):
        value = _pointer(data, match[2])
        if isinstance(value, bool) or not isinstance(value, int):
            value = 0
        value = max(-MAX_NUMBER, min(MAX_NUMBER, value))
        if match[1] == "-":
            value = -value
        return f"{'-' if value < 0 else '+'}{abs(value)}"

    return _POINTER.sub(number, expression)


def _pointer(data, pointer):
    current = data
    for part in pointer.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict):
            if part not in current:
                return None
            current = current[part]
        elif isinstance(current, list) and part.isdigit():
            index = int(part)
            if index >= len(current) or (len(part) > 1 and part[0] == "0"):
                return None
            current = current[index]
        else:
            return None
    return current


_lock = threading.Lock()
#: ``SpecSystem`` per (plugin id, version, spec): a manifest is read once per
#: process, a dev link that changes its spec gets a new one.
_systems = {}


def system_of(plugin_id, version, spec):
    """The ``SpecSystem`` of a system plugin's ``dice`` field."""
    spec = spec if isinstance(spec, dict) else {}
    key = (plugin_id, version, json.dumps(spec, sort_keys=True))
    with _lock:
        system = _systems.get(key)
        if system is None:
            if len(_systems) > 256:
                _systems.clear()
            system = _systems[key] = SpecSystem(plugin_id, spec)
        return system


def game_system(table):
    """The dice of ``table``'s game by its system plugin, or None.

    A plugin of kind ``system`` whose id is the game's ``system``, in the
    game's lock: its spec (``dice``, or none: the plain rolls with its
    grammar), or the ``DiceSystem`` a server extension of the plugin
    registered (``registry.dice_systems``, §8.5), which takes the spec's place.
    Any other id, also one whose plugin is of another kind (a host system such
    as PhaseSix's, with a client plugin of the same id), gives None. The lock is the socket's when it serves this game
    (``locks.current``), else resolved, which costs no query for a game that
    stores no lock."""
    from taflor_server import bundled, locks, registry

    game = getattr(table, "game", None)
    system_id = getattr(game, "system", "")
    if not system_id:
        return None
    lock = locks.current()
    if lock is None or lock.game_pk != game.pk:
        lock = locks.resolve(game)
    if lock.is_default:
        members = bundled.plugins()
    else:
        members = lock.members
    for member in members:
        if member.id == system_id:
            if member.kind != "system":
                return None
            python = registry.dice_systems.of_plugin(member.id)
            if python is not None:
                return python
            return system_of(member.id, member.version, member.manifest.get("dice"))
    return None


def _texts(label):
    """A class ``label`` as a roll's summary: its texts that are not blank,
    under language tags, ``en`` first, at most ``dice.SUMMARY_LANGS`` of them,
    or None without an English one. The manifest's schema refuses blank texts, so this only keeps
    a spec that slipped past it from breaking every roll of the class
    (``dice.clean_summary`` refuses them)."""
    from taflor_server.dice import SUMMARY_LANG, SUMMARY_LANGS

    texts = {
        lang: text
        for lang, text in label.items()
        if isinstance(lang, str)
        and SUMMARY_LANG.fullmatch(lang)
        and isinstance(text, str)
        and text.strip()
    }
    if "en" not in texts:
        return None
    kept = {"en": texts.pop("en")}
    for lang, text in list(texts.items())[: SUMMARY_LANGS - 1]:
        kept[lang] = text
    return kept
