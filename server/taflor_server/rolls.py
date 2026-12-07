"""The core's roll log (SPEC §5.1, §8.5): a ``RollLog`` over ``RollRecord``
for hosts that keep no log of their own.

A host turns it on by returning ``record_log()`` from
``TableHost.roll_log``, as the standalone hosts do. The core records only
through ``roll_log``, so a game has exactly one log: a host with its own log
returns that, one whose override returns None keeps none, and ``DefaultHost``
keeps none. Nothing records a roll here behind a host's back."""

from taflor_server.models import RollRecord


class RecordLog:
    """A ``RollLog``: ``record`` keeps a roll's log entry with one insert,
    ``history`` pages them newest first."""

    def record(self, game, table, user, actor, result, visibility, entry):
        """Keep ``entry`` as given. Quick, as the core asks: one insert."""
        return RollRecord.objects.create(
            game_id=game.pk,
            table_id=getattr(table, "pk", None),
            user=user if getattr(user, "is_authenticated", False) else None,
            actor=actor.as_dict() if actor is not None else None,
            roll_id=str(entry.get("roll_id") or "")[:64],
            at=entry.get("at") if isinstance(entry.get("at"), int) else None,
            entry=entry,
            visibility=visibility,
        )

    def history(self, game, user, cursor, limit):
        """A page of the game's entries, newest first. The cursor is the id
        of the oldest entry of the page before. Every entry goes to every
        reader: the core shapes each for ``user`` (``dice.roll_history``)."""
        rows = RollRecord.objects.filter(game_id=game.pk).order_by("-pk")
        if isinstance(cursor, str) and cursor.isdigit():
            rows = rows.filter(pk__lt=int(cursor))
        page = list(rows.values_list("pk", "entry")[: limit + 1])
        following = str(page[limit - 1][0]) if len(page) > limit else None
        return {"records": [entry for _pk, entry in page[:limit]], "cursor": following}


_LOG = RecordLog()


def record_log():
    """The core's ``RollLog`` for a host's ``roll_log`` (``api.rolls``)."""
    return _LOG
