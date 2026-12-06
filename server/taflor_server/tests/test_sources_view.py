"""The GM's token picker (``TableSourcesView``): the host's kinds and sources."""

from django.test import TestCase
from django.urls import reverse

from taflor_server.host import ROLE_GM, ROLE_PLAYER
from taflor_server.testing.fixtures import make_game, make_table
from taflor_server.tests.utils import fresh_host


class SourcesViewTests(TestCase):
    def setUp(self):
        self.host = fresh_host()
        fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        self.table, self.game = fixture.table, fixture.game
        self.gm, self.ann = fixture["gm"], fixture["ann"]
        provider = self.host.provider
        self.mira = provider.add(
            self.game, "character", "Mira", image_url="/mira.webp", tags={"role": "pc"}
        )
        self.wolf = provider.add(self.game, "foe", "Wolf", tags={"tier": "2"})
        provider.add(make_game(), "foe", "Elsewhere")
        self.url = reverse("table:sources", kwargs={"pk": self.table.pk})

    def get(self, user, **params):
        self.client.force_login(user)
        return self.client.get(self.url, params)

    def test_kinds_and_flat_references(self):
        response = self.get(self.gm)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(
            [(kind["provider"], kind["kind"]) for kind in data["kinds"]],
            [
                ("fake", "character"),
                ("fake", "pet"),
                ("fake", "vehicle"),
                ("fake", "foe"),
            ],
        )
        self.assertEqual(
            data["kinds"][0]["filters"],
            [
                {
                    "id": "role",
                    "label": "Role",
                    "choices": [["pc", "PC"], ["npc", "NPC"]],
                }
            ],
        )
        # Each entry carries its reference's fields: the client sends them
        # back as the token's ``source``. Other games' sources stay out.
        self.assertEqual(
            data["sources"],
            [
                {
                    **self.mira.as_dict(),
                    "name": "Mira",
                    "image_url": "/mira.webp",
                    "group": "character",
                    "detail": "",
                },
                {
                    **self.wolf.as_dict(),
                    "name": "Wolf",
                    "image_url": None,
                    "group": "foe",
                    "detail": "",
                },
            ],
        )

    def test_query_kind_and_filters(self):
        names = lambda response: [s["name"] for s in response.json()["sources"]]  # noqa: E731
        self.assertEqual(names(self.get(self.gm, q="wol")), ["Wolf"])
        self.assertEqual(names(self.get(self.gm, kind="character")), ["Mira"])
        self.assertEqual(names(self.get(self.gm, **{"filter.tier": "2"})), ["Wolf"])
        self.assertEqual(names(self.get(self.gm, **{"filter.tier": "3"})), [])

    def test_only_the_gm(self):
        self.assertEqual(self.get(self.ann).status_code, 403)
