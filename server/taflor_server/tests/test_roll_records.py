"""The core's roll log (``rolls.RecordLog`` over ``RollRecord``, SPEC §5.1,
§8.5): only for a host whose ``roll_log`` returns it, one log per game."""

import random
from unittest.mock import patch

from django.test import TestCase

from taflor_server import api, dice_spec, rolls
from taflor_server.host import DefaultHost, SourceRef
from taflor_server.models import RollRecord
from taflor_server.testing.fixtures import make_table
from taflor_server.tests.utils import create_table_world

ACTOR = SourceRef("taflor-characters", "character", "7")


class RecordLogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.other = make_table(host=cls.host)

    def test_record_keeps_the_entry_and_its_parts(self):
        entry = {"roll_id": "r1", "at": 1765110000000, "total": 7}
        kept = rolls.record_log().record(
            self.game, self.table, self.player, ACTOR, None, "all", entry
        )
        kept.refresh_from_db()
        self.assertEqual(
            (kept.game, kept.table, kept.user, kept.actor, kept.roll_id, kept.at),
            (self.game, self.table, self.player, ACTOR.as_dict(), "r1", 1765110000000),
        )
        self.assertEqual((kept.entry, kept.visibility), (entry, "all"))

    def test_odd_entry_parts_are_kept_out_of_the_columns(self):
        entry = {"roll_id": "r" * 100, "at": "soon"}
        kept = rolls.record_log().record(
            self.game, None, None, None, None, "all", entry
        )
        self.assertEqual((len(kept.roll_id), kept.at, kept.table), (64, None, None))
        self.assertEqual(kept.entry, entry)

    def test_one_insert(self):
        with self.assertNumQueries(1):
            rolls.record_log().record(
                self.game, self.table, self.gm, None, None, "all", {"roll_id": "q"}
            )

    def test_history_pages_newest_first_per_game(self):
        log = rolls.record_log()
        for n in range(5):
            log.record(
                self.game, self.table, self.gm, None, None, "all", {"roll_id": f"r{n}"}
            )
        log.record(
            self.other.game, self.other.table, None, None, None, "all", {"roll_id": "x"}
        )

        def ids(page):
            return [entry["roll_id"] for entry in page["records"]]

        first = log.history(self.game, self.gm, None, 2)
        self.assertEqual(ids(first), ["r4", "r3"])
        second = log.history(self.game, self.gm, first["cursor"], 2)
        self.assertEqual(ids(second), ["r2", "r1"])
        last = log.history(self.game, self.gm, second["cursor"], 2)
        self.assertEqual((ids(last), last["cursor"]), (["r0"], None))
        self.assertEqual(ids(log.history(self.game, self.gm, "nonsense", 9))[0], "r4")

    def test_deleting_keeps_or_drops_as_the_columns_say(self):
        log = rolls.record_log()
        log.record(
            self.game, self.table, self.player, None, None, "all", {"roll_id": "a"}
        )
        self.table.delete()
        self.player.delete()
        kept = RollRecord.objects.get(roll_id="a")
        self.assertEqual((kept.table_id, kept.user_id), (None, None))
        self.game.delete()
        self.assertFalse(RollRecord.objects.filter(roll_id="a").exists())


class WhoKeepsTheLogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def roll(self, **fields):
        system = dice_spec.SpecSystem("plain", {})
        result = system.evaluate(system.parse("2d6"), {}, random)
        return api.broadcast_roll(self.table, result, self.gm, record=True, **fields)

    def test_the_default_host_keeps_none(self):
        self.assertIsNone(DefaultHost().roll_log(self.table))
        self.assertNotIn("rolls", DefaultHost().table_capabilities(self.table))

    def test_a_host_with_its_own_log_or_none_writes_no_record(self):
        # The test host has its own log (FakeRollLog).
        self.roll()
        self.assertEqual(len(self.host.rolls.records), 1)
        with patch.object(self.host, "roll_log", return_value=None):
            self.roll()
        self.assertFalse(RollRecord.objects.exists())

    def test_a_hosts_long_description_is_cut(self):
        self.host.rolls.records.clear()
        message = self.roll(description="x" * 3000)
        self.assertEqual(len(message["description"]), 2000)
        (record,) = self.host.rolls.records
        self.assertEqual(len(record["entry"]["description"]), 2000)
