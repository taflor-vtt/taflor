"""A dice system on the server (SPEC §8.5): "2d6+1 Go aggro" rolls 2d6 plus one, and tells its
client plugin which move was rolled through ``RollResult.ext``. The systems guide's example
(docs/extending/systems.md); server/taflor_server/tests/test_docs_generated.py rolls it."""

import re

from taflor_server.host import DieFace, RollResult

MOVE = re.compile(r"^\s*2d6\s*(?:([+-])\s*(\d{1,2}))?\s*(.*?)\s*$", re.IGNORECASE)


class PbtaDice:
    id = "pbta"
    #: The declarative spec the client gets; this system needs none.
    spec = {}

    def parse(self, expression):
        match = MOVE.match(expression or "")
        if match is None:
            raise ValueError(f"not a move roll: {expression!r}")
        sign, amount, move = match.groups()
        modifier = int(amount or 0) * (-1 if sign == "-" else 1)
        return {"modifier": modifier, "move": move}

    def evaluate(self, plan, context, rng):
        faces = [DieFace(6, rng.randint(1, 6)) for _ in range(2)]
        total = sum(face.value for face in faces) + plan["modifier"]
        return RollResult(
            expression=f"2d6{plan['modifier']:+d}" if plan["modifier"] else "2d6",
            dice=faces,
            total=total,
            classes=["success"] if total >= 10 else ["fail"] if total < 7 else [],
            detail={"modifier": plan["modifier"]},
            # For the client plugin, under this system's id; JSON, small, not too deep.
            ext={"pbta": {"move": plan["move"]}} if plan["move"] else {},
        )

    def initiative(self, record, token):
        # PbtA games have no initiative: the combat tracker asks for it by hand.
        return None
