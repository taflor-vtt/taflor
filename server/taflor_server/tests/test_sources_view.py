"""The GM's token picker (``TableSourcesView``): the host's kinds and sources."""

from unittest import mock

from django.test import TestCase
from django.urls import reverse

from taflor_server.host import (
    BADGE_METER_MAX,
    BADGE_TEXT_MAX,
    ROLE_GM,
    ROLE_PLAYER,
    SourceBadge,
    SourceEntry,
    SourceRef,
)
from taflor_server.testing.fixtures import make_game, make_table
from taflor_server.tests.utils import fresh_host

#: What an entry without a type, badges or health sends besides its name.
NO_LINE = {
    "type": "",
    "role": None,
    "role_display": None,
    "tier": None,
    "badges": [],
    "health": None,
}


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
                    **NO_LINE,
                },
                {
                    **self.wolf.as_dict(),
                    "name": "Wolf",
                    "image_url": None,
                    "group": "foe",
                    "detail": "",
                    **NO_LINE,
                },
            ],
        )

    def test_query_kind_and_filters(self):
        names = lambda response: [s["name"] for s in response.json()["sources"]]  # noqa: E731
        self.assertEqual(names(self.get(self.gm, q="wol")), ["Wolf"])
        self.assertEqual(names(self.get(self.gm, kind="character")), ["Mira"])
        self.assertEqual(names(self.get(self.gm, **{"filter.tier": "2"})), ["Wolf"])
        self.assertEqual(names(self.get(self.gm, **{"filter.tier": "3"})), [])

    def test_a_kind_no_provider_lists_gives_no_sources(self):
        # The core asks only the providers that list the kind, so the answer
        # doesn't depend on what a provider does with a kind it doesn't know.
        with mock.patch.object(
            self.host.provider, "list", wraps=self.host.provider.list
        ) as listed:
            data = self.get(self.gm, kind="dragon").json()
            self.assertEqual(data["sources"], [])
            self.assertTrue(data["kinds"], "the picker still gets every kind")
            listed.assert_not_called()
            self.get(self.gm, kind="character")
            listed.assert_called_once()

    def test_type_badges_and_health(self):
        # What the picker's line shows of a foe (SourceEntry): its type, its
        # role and tier as badges, and its health.
        ghoul = self.host.provider.add(
            self.game,
            "foe",
            "Ghoul",
            entry={
                "type": "Undead",
                "role": "bruiser",
                "role_display": "Bruiser",
                "tier": 3,
                "health": (12, 15),
            },
        )
        sources = self.get(self.gm, q="ghoul").json()["sources"]
        self.assertEqual(
            sources,
            [
                {
                    **ghoul.as_dict(),
                    "name": "Ghoul",
                    "image_url": None,
                    "group": "foe",
                    "detail": "",
                    "type": "Undead",
                    "role": "bruiser",
                    "role_display": "Bruiser",
                    "tier": 3,
                    "badges": [],
                    "health": {"value": 12, "max": 15},
                }
            ],
        )

    def test_badges(self):
        # SourceEntry.badges (since 0.8.0): in their order, a meter as {value, max}.
        self.host.provider.add(
            self.game,
            "foe",
            "Wight",
            entry={
                "badges": [
                    SourceBadge("Lurker", title="Hides in shadows"),
                    SourceBadge("Tier 2", meter=(2, 4)),
                ]
            },
        )
        (wight,) = self.get(self.gm, q="wight").json()["sources"]
        self.assertEqual(
            wight["badges"],
            [
                {"label": "Lurker", "title": "Hides in shadows", "meter": None},
                {"label": "Tier 2", "title": "", "meter": {"value": 2, "max": 4}},
            ],
        )
        self.assertEqual((wight["role"], wight["tier"]), (None, None))

    def test_bad_badges_are_left_out(self):
        # A badge the picker can't draw costs only itself, with a warning: the
        # line and the list still show.
        self.host.provider.add(
            self.game,
            "foe",
            "Ghast",
            entry={
                "badges": [
                    SourceBadge(""),
                    SourceBadge("Tier 9", meter=(9, 4)),
                    {"label": "Raw"},
                    SourceBadge("Brute"),
                ]
            },
        )
        self.host.provider.add(self.game, "foe", "Ghoul", entry={"badges": "Solo"})
        with self.assertLogs("taflor_server.views", "WARNING") as logs:
            response = self.get(self.gm, q="gh")
        self.assertEqual(response.status_code, 200)
        badges = {
            source["name"]: source["badges"] for source in response.json()["sources"]
        }
        self.assertEqual(
            badges,
            {
                "Ghast": [{"label": "Brute", "title": "", "meter": None}],
                "Ghoul": [],
            },
        )
        self.assertEqual(len(logs.output), 4)
        self.assertIn("the label is not a non-empty string", logs.output[0])
        self.assertIn("the meter is not (value, max)", logs.output[1])
        self.assertIn("no SourceBadge", logs.output[2])
        self.assertIn(
            "badges is a str, not a list or tuple of SourceBadge", logs.output[3]
        )

    def test_only_the_gm(self):
        self.assertEqual(self.get(self.ann).status_code, 403)


class SourceBadgeTests(TestCase):
    """What ``SourceBadge`` and ``SourceEntry.badges`` take: what the picker can draw."""

    def test_valid(self):
        badge = SourceBadge("Tier 1", meter=[0, 1])
        self.assertEqual(badge.meter, (0, 1))
        self.assertIsNone(badge.problem())
        self.assertEqual(
            badge.as_dict(),
            {"label": "Tier 1", "title": "", "meter": {"value": 0, "max": 1}},
        )
        SourceBadge("x" * BADGE_TEXT_MAX, title="y" * BADGE_TEXT_MAX)
        SourceBadge("Full", meter=(BADGE_METER_MAX, BADGE_METER_MAX))

    def test_problems(self):
        for kwargs in (
            {"label": ""},
            {"label": "  "},
            {"label": None},
            {"label": "x" * (BADGE_TEXT_MAX + 1)},
            {"label": "a", "title": None},
            {"label": "a", "title": "y" * (BADGE_TEXT_MAX + 1)},
            {"label": "a", "meter": 3},
            {"label": "a", "meter": (1, 2, 3)},
            {"label": "a", "meter": (1, 0)},
            {"label": "a", "meter": (-1, 4)},
            {"label": "a", "meter": (5, 4)},
            {"label": "a", "meter": (1, BADGE_METER_MAX + 1)},
            {"label": "a", "meter": (1.0, 4)},
            {"label": "a", "meter": (True, 4)},
            {"label": "a", "meter": ("1", "4")},
        ):
            with self.subTest(**kwargs):
                self.assertIsNotNone(SourceBadge(**kwargs).problem())

    def test_entry_badges(self):
        ref = SourceRef("p", "foe", "1")
        badge = SourceBadge("Solo")
        self.assertEqual(SourceEntry(ref, "A", badges=[badge]).badges, (badge,))
        self.assertEqual(SourceEntry(ref, "A").badges, ())
        # Anything else is kept as given, for the view to leave out.
        self.assertEqual(SourceEntry(ref, "A", badges="Solo").badges, "Solo")
