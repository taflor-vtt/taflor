"""The characters host's roll log (``RollLog``, SPEC §8.5): every roll of a
game, kept so the dice log shows them again after a reload."""

from taflor_server.standalone.characters.models import CharacterRoll


# --8<-- [start:roll_log]
class CharacterRollLog:
    def record(self, game, table, user, actor, result, visibility, entry):
        """Keep ``entry`` as given. Quick, as the core asks: one insert."""
        return CharacterRoll.objects.create(
            game_id=game.pk,
            user=user if getattr(user, "is_authenticated", False) else None,
            entry=entry,
        )

    def history(self, game, user, cursor, limit):
        """A page of the game's entries, newest first. The cursor is the id
        of the oldest entry of the page before. The core shapes each entry
        for ``user``."""
        rows = CharacterRoll.objects.filter(game_id=game.pk).order_by("-pk")
        if isinstance(cursor, str) and cursor.isdigit():
            rows = rows.filter(pk__lt=int(cursor))
        page = list(rows.values_list("pk", "entry")[: limit + 1])
        following = str(page[limit - 1][0]) if len(page) > limit else None
        return {"records": [entry for _pk, entry in page[:limit]], "cursor": following}


# --8<-- [end:roll_log]
