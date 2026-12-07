"""``CharacterRollLog``: a game's rolls, newest first."""

from django.test import TestCase

from taflor_server.standalone.characters.models import CharacterRoll
from taflor_server.standalone.characters.rolls import CharacterRollLog
from taflor_server.standalone.characters.tests.world import CharactersWorld


class RollLogTests(CharactersWorld, TestCase):
    def test_record_keeps_the_entry_as_given(self):
        log = CharacterRollLog()
        entry = {"roll_id": "r1", "at": "2026-12-07T12:00:00Z", "total": 7}
        kept = log.record(self.game, self.table, self.player, None, None, "all", entry)
        self.assertEqual(CharacterRoll.objects.get(pk=kept.pk).entry, entry)
        self.assertEqual(kept.user, self.player)

    def test_history_pages_newest_first_per_game(self):
        log = CharacterRollLog()
        for n in range(5):
            log.record(
                self.game, self.table, self.gm, None, None, "all", {"roll_id": f"r{n}"}
            )
        log.record(
            self.other_game,
            self.other_table,
            self.other_gm,
            None,
            None,
            "all",
            {"roll_id": "x"},
        )

        def ids(page):
            return [e["roll_id"] for e in page["records"]]

        first = log.history(self.game, self.gm, None, 2)
        self.assertEqual(ids(first), ["r4", "r3"])
        second = log.history(self.game, self.gm, first["cursor"], 2)
        self.assertEqual(ids(second), ["r2", "r1"])
        last = log.history(self.game, self.gm, second["cursor"], 2)
        self.assertEqual((ids(last), last["cursor"]), (["r0"], None))
        self.assertEqual(ids(log.history(self.game, self.gm, "nonsense", 10))[0], "r4")
        self.assertEqual(
            ids(log.history(self.other_game, self.other_gm, None, 10)), ["x"]
        )
