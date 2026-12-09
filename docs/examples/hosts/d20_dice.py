"""A host's own dice system (SPEC §8.5): the d20 rules of the integration guide's example
(docs/integrating/dice.md); server/taflor_server/tests/test_docs_generated.py rolls it.

A host's dice system rolls every roll of its tables, the dice tray's included
(``TableHost.dice_system``). This one rolls exactly the standard rolls the core
rolls without a system (``NdS``, ``NdS±M``), and adds two rules that show what a
system adds:

- A single d20 that shows 20 is classed ``crit``, one that shows 1 ``fail``. The
  dice tray and the dice log already mark both, so no client plugin is needed.
- Initiative: a token whose source gives a spec (a character with its bonus, say)
  rolls with it. Any other token rolls 1d20 instead of having its initiative
  entered by hand.

It imports nothing of the core but ``taflor_server.host``, as a host's own code
would.
"""

import re
from dataclasses import dataclass

from django.utils.translation import gettext as _

from taflor_server.host import DieFace, InitiativeSpec, RollResult

#: What the system rolls, as the core's standard rolls (``dice.STANDARD_ROLL``):
#: an optional count, "d", "D", "w" or "W", the sides, an optional modifier, and
#: whitespace anywhere. "d20" is one die.
ROLL = re.compile(r"^\s*(\d{1,3})?\s*[dDwW]\s*(\d{1,4})\s*(?:([+-])\s*(\d{1,4}))?\s*$")
#: At most this many dice per roll, as the core's standard rolls.
MAX_DICE = 100


@dataclass(frozen=True)
class Plan:
    """A parsed roll: ``count`` dice with ``sides`` sides, plus ``modifier``."""

    expression: str
    count: int
    sides: int
    modifier: int


# --8<-- [start:system]
class D20System:
    id = "example-d20"
    #: No declarative spec for the client: the tray shows the server's results.
    spec: dict = {}

    def parse(self, expression):
        """The ``Plan`` of ``expression``, ValueError for anything the core's
        standard rolls don't take, a second term ("2d6+1d4") included."""
        match = ROLL.match(expression) if isinstance(expression, str) else None
        if match is None:
            raise ValueError(f"not a roll: {expression!r}")
        count = int(match[1] or 1)
        sides = int(match[2])
        if not 1 <= count <= MAX_DICE or sides < 2:
            raise ValueError(f"not a roll: {expression!r}")
        modifier = int(match[4] or 0) * (-1 if match[3] == "-" else 1)
        return Plan(expression.strip(), count, sides, modifier)

    def evaluate(self, plan, context, rng):
        """Roll ``plan`` with ``rng`` (``random`` or a ``random.Random``)."""
        faces = [
            DieFace(plan.sides, rng.randint(1, plan.sides))
            for _count in range(plan.count)
        ]
        classes = []
        if plan.count == 1 and plan.sides == 20:
            if faces[0].value == 20:
                classes = ["crit"]
            elif faces[0].value == 1:
                classes = ["fail"]
        return RollResult(
            expression=plan.expression,
            dice=faces,
            total=sum(face.value for face in faces) + plan.modifier,
            classes=classes,
            detail={"modifier": plan.modifier},
        )

    def initiative(self, record, token):
        """The source's spec, which its provider completed before the core
        asks here (``combat.initiative_spec``), else 1d20."""
        if record is not None and record.initiative is not None:
            return record.initiative
        return InitiativeSpec("1d20", label=_("Initiative (1d20)"))


# --8<-- [end:system]


class D20Host:
    """How a host hands it out: one instance for every table. A host class
    subclasses ``StandaloneHost`` or ``DefaultHost`` and adds this method."""

    # --8<-- [start:host]
    dice = D20System()

    def dice_system(self, table):
        return self.dice

    # --8<-- [end:host]
