"""The standalone server's dice: the ``standard`` system (SPEC §8.5) with two
rules of the characters app.

A game without a system, or with ``standard``, rolls by the declarative spec of
the bundled ``standard`` plugin (``dice_spec.SpecSystem``), so every suffix the
spec's grammar has works at the table: ``4d6kh3``, ``2d6!``, ``6d10>=8``. The
characters app adds:

- A single plain d20 that shows 20 is classed ``crit``, one that shows 1
  ``fail``. "Plain" means no explosion and no success count, whose totals are
  no longer the die's face. The dice tray and the dice log mark both classes
  already, so no client plugin is needed.
- Initiative: a token whose source gives a spec (a character, through
  ``CharacterProvider.initiative``) rolls with it, then the spec's own
  ``initiative``. Any other token rolls 1d20 instead of having its initiative
  entered by hand.
"""

import functools

from django.utils.translation import gettext as _

from taflor_server.dice_spec import SpecSystem
from taflor_server.host import InitiativeSpec

#: The id of the bundled system plugin whose spec the characters' dice use.
STANDARD = "standard"


# --8<-- [start:system]
class CharactersDice(SpecSystem):
    """A ``SpecSystem`` with the single d20's marks and 1d20 initiative."""

    def evaluate(self, plan, context, rng):
        result = super().evaluate(plan, context, rng)
        mark = single_d20_mark(plan, result)
        if mark is not None and mark not in result.classes:
            result.classes = [*result.classes, mark]
        return result

    def initiative(self, record, token):
        spec = super().initiative(record, token)
        if spec is not None:
            return spec
        return InitiativeSpec("1d20", label=_("Initiative (1d20)"))


def single_d20_mark(plan, result):
    """``crit`` or ``fail`` for a single plain d20 that shows 20 or 1, else
    None. Keeping the one die (``1d20kh1``) changes nothing, an explosion or a
    success count does."""
    if plan.count != 1 or plan.sides != 20 or plan.explode or plan.target is not None:
        return None
    face = result.dice[0].value
    if face == 20:
        return "crit"
    if face == 1:
        return "fail"
    return None


# --8<-- [end:system]

#: The dice of a game without a system: the bundled ``standard`` plugin's spec,
#: which is empty (``plugins/standard/table-plugin.json``, a test holds them
#: equal). The sheet rolls with it too.
DICE = CharactersDice(STANDARD, {})


def standard(system):
    """The characters' dice over ``system``, what ``DefaultHost.dice_system``
    gives for the game: the ``standard`` plugin's ``SpecSystem`` with the
    game's spec, ``DICE`` for None. A Python dice system that a server
    extension registered for the plugin keeps its own rules."""
    if system is None:
        return DICE
    if type(system) is SpecSystem:
        return _over(system)
    return system


@functools.lru_cache(maxsize=64)
def _over(system):
    # One instance per spec system: the core keeps one per plugin version and
    # spec (``dice_spec.system_of``), and a table asks for its dice often.
    return CharactersDice(system.id, system.spec)
