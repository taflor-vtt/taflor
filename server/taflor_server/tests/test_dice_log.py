"""The dice log (``TableDiceLogView``): the host's ``RollLog``, page by page."""

from django.test import TestCase
from django.urls import reverse

from taflor_server import dice
from taflor_server.host import ROLE_GM, ROLE_PLAYER, DieFace, RollResult
from taflor_server.testing.fixtures import make_table, make_user
from taflor_server.tests.utils import fresh_host


class DiceLogViewTests(TestCase):
    def setUp(self):
        self.host = fresh_host()
        fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        self.table, self.gm, self.ann = fixture.table, fixture["gm"], fixture["ann"]
        self.url = reverse("table:dice_log", kwargs={"pk": self.table.pk})
        self.ids = []
        for total in range(1, dice.ROLL_HISTORY_PAGE_SIZE + 3):
            result = RollResult("1d6", [DieFace(6, total % 6 + 1)], total)
            message = dice.roll_message(result, self.gm, header=f"Roll {total}")
            dice.record_roll(self.table, self.gm, None, result, message)
            self.ids.append(message["roll_id"])

    def get(self, user, **params):
        self.client.force_login(user)
        return self.client.get(self.url, params)

    def test_pages_through_the_rolls_newest_first(self):
        first = self.get(self.ann).json()
        self.assertEqual(len(first["records"]), dice.ROLL_HISTORY_PAGE_SIZE)
        self.assertIsInstance(first["cursor"], str)
        rest = self.get(self.ann, cursor=first["cursor"]).json()
        self.assertIsNone(rest["cursor"])
        records = first["records"] + rest["records"]
        # The entries of the dice.rolled messages, with their roll ids.
        self.assertEqual([r["roll_id"] for r in records], self.ids[::-1])
        self.assertEqual(records[0]["header"], f"Roll {len(self.ids)}")
        # Every field but "initiative", which only initiative rolls carry.
        self.assertEqual(
            sorted(records[0]),
            sorted(set(dice.LOG_ENTRY_FIELDS) - {"initiative"}),
        )

    def test_strangers_and_bad_cursors_are_refused(self):
        self.assertEqual(self.get(make_user("stranger")).status_code, 403)
        self.assertEqual(self.get(self.ann, cursor="x" * 201).status_code, 400)

    def test_a_host_without_a_roll_log(self):
        self.host.rolls = None
        response = self.get(self.ann)
        self.assertEqual(response.status_code, 404)
