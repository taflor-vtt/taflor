"""``CharacterProvider``: the characters as token sources (design-ex §4)."""

from django.test import TestCase

from taflor_server.host import InitiativeSpec, SourceBadge, SourceRef
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.characters.provider import PROVIDER
from taflor_server.standalone.characters.tests.world import (
    CharactersWorld,
    on_characters_host,
)
from taflor_server.testing.fixtures import make_object


@on_characters_host
class ProviderTests(CharactersWorld, TestCase):
    def test_one_kind_with_a_filter(self):
        (kind,) = PROVIDER.kinds(self.table)
        self.assertEqual(kind.id, "character")
        self.assertEqual(kind.filters[0].id, "played_by")
        self.assertEqual([c[0] for c in kind.filters[0].choices], ["players", "gm"])

    def test_the_picker_lists_the_games_characters_in_one_query(self):
        with self.assertNumQueries(1):
            entries = PROVIDER.list(self.table, self.gm, "", None, {})
        self.assertEqual([e.name for e in entries], ["Anna", "Bert", "Goblin"])
        anna, bert, goblin = entries
        self.assertEqual(anna.ref, self.anna.ref)
        self.assertEqual(anna.group, "character")
        self.assertEqual(anna.health, (10, 10))
        self.assertEqual(bert.health, (4, 12))
        # The player's name, the game account's own name, the NPC mark.
        self.assertEqual(anna.badges[0].label, "player")
        self.assertEqual(bert.badges[0].label, "Bea")
        self.assertEqual(goblin.badges[0].label, "NPC")
        # The initiative bonus as a meter, for 0 to 5 only.
        self.assertEqual(
            anna.badges[1],
            SourceBadge("Init +2", title="Initiative bonus +2", meter=(2, 5)),
        )
        self.assertEqual(len(bert.badges), 1)
        for entry in entries:
            for badge in entry.badges:
                self.assertIsNone(badge.problem())

    def test_search_and_filter(self):
        def names(query="", kind=None, **filters):
            return [
                e.name for e in PROVIDER.list(self.table, self.gm, query, kind, filters)
            ]

        self.assertEqual(names("ber"), ["Bert"])
        self.assertEqual(names(played_by="players"), ["Anna", "Bert"])
        self.assertEqual(names(played_by="gm"), ["Goblin"])
        self.assertEqual(names(kind="foe"), [])
        self.assertEqual(
            [
                e.name
                for e in PROVIDER.list(self.other_table, self.other_gm, "", None, {})
            ],
            ["Kraken"],
        )

    def test_resolve_in_one_query(self):
        with self.assertNumQueries(1):
            record = PROVIDER.resolve(self.table, self.anna.ref)
        self.assertEqual(record.name, "Anna")
        self.assertEqual(record.owner_user_ids, (self.player.pk,))
        self.assertEqual(record.frame_user_id, self.player.pk)
        self.assertEqual(record.mirrored_keys, ("health", "condition"))
        self.assertEqual(record.data, {})
        self.assertIsNone(record.initiative)
        npc = PROVIDER.resolve(self.table, self.goblin.ref)
        self.assertEqual((npc.owner_user_ids, npc.frame_user_id), ((), None))

    def test_unknown_references(self):
        pk = str(self.anna.pk)
        for ref in (
            self.other_npc.ref,
            SourceRef("characters", "character", "x"),
            SourceRef("characters", "character", "0" + pk),
            SourceRef("characters", "character", "999999"),
            SourceRef("characters", "foe", pk),
            SourceRef("fake", "character", pk),
        ):
            with self.subTest(ref=ref):
                with self.assertRaises(LookupError):
                    PROVIDER.resolve(self.table, ref)
                with self.assertRaises(LookupError):
                    PROVIDER.initial_data(self.table, ref)
                self.assertIsNone(PROVIDER.image(self.table, ref, self.gm, 64))

    def test_initial_data(self):
        self.assertEqual(
            PROVIDER.initial_data(self.table, self.bert.ref),
            {"health": {"value": 4, "max": 12}},
        )
        self.assertEqual(
            PROVIDER.initial_data(self.table, self.goblin.ref),
            {"health": {"value": 10, "max": 10}, "condition": "Poisoned"},
        )

    def test_initiative(self):
        self.assertEqual(
            PROVIDER.initiative(self.table, self.anna.ref),
            InitiativeSpec("1d20+2", tiebreak=(2,), label="Initiative (1d20+2)"),
        )
        self.assertEqual(
            PROVIDER.initiative(self.table, self.bert.ref).expression, "1d20-1"
        )

    def test_policies(self):
        policies = {p.key: p for p in PROVIDER.policies()}
        self.assertEqual(set(policies), {"health", "condition", "hide_condition"})
        self.assertEqual(policies["condition"].hidden_by, "hide_condition")
        self.assertEqual(policies["hide_condition"].visible_to, "gm")
        self.assertEqual(policies["hide_condition"].writable_by, "gm")
        for policy in policies.values():
            self.assertTrue(policy.applies_to("token", {"provider": "characters"}))
            self.assertFalse(policy.applies_to("token", {"provider": "fake"}))


@on_characters_host
class WriteBackTests(CharactersWorld, TestCase):
    def token(self, character, table=None, **data):
        return make_object(
            table or self.table, kind="token", source=character.ref, data=data
        )

    def test_health_and_condition_go_back_clamped(self):
        token = self.token(self.bert)
        with self.captureOnCommitCallbacks(execute=True):
            patch = PROVIDER.apply_token_patch(
                token,
                {
                    "x": 3,
                    "data": {
                        "health": {"value": 40, "max": 99},
                        "condition": "  Prone  ",
                        "mood": "ok",
                    },
                },
            )
        self.assertEqual(
            patch,
            {
                "x": 3,
                "data": {
                    "health": {"value": 12, "max": 12},
                    "condition": "Prone",
                    "mood": "ok",
                },
            },
        )
        self.bert.refresh_from_db()
        self.assertEqual((self.bert.health, self.bert.condition), (12, "Prone"))

    def test_bad_values_keep_the_characters(self):
        token = self.token(self.bert)
        patch = PROVIDER.apply_token_patch(
            token, {"data": {"health": {"value": True}, "condition": 5}}
        )
        self.assertEqual(
            patch["data"], {"health": {"value": 4, "max": 12}, "condition": None}
        )

    def test_other_patches_pass(self):
        token = self.token(self.bert)
        with self.assertNumQueries(0):
            self.assertEqual(
                PROVIDER.apply_token_patch(token, {"data": {"mood": "ok"}}),
                {"data": {"mood": "ok"}},
            )
        plain = make_object(self.table, kind="token")
        self.assertEqual(
            PROVIDER.apply_token_patch(plain, {"data": {"health": 1}}),
            {"data": {"health": 1}},
        )

    def test_a_token_of_another_games_character_writes_nothing(self):
        token = self.token(self.other_npc)
        patch = PROVIDER.apply_token_patch(
            token, {"data": {"health": {"value": 1}, "mood": "ok"}}
        )
        self.assertEqual(patch, {"data": {"mood": "ok"}})
        self.other_npc.refresh_from_db()
        self.assertEqual(self.other_npc.health, 10)

    def test_the_other_tokens_follow_after_the_commit(self):
        from taflor_server.models import Table

        second = Table.objects.create(game=self.game, name="Cellar")
        here = self.token(self.goblin, health={"value": 10, "max": 10})
        there = self.token(self.goblin, second, health={"value": 10, "max": 10})
        with self.captureOnCommitCallbacks(execute=True):
            PROVIDER.apply_token_patch(
                here, {"data": {"health": {"value": 3}, "condition": ""}}
            )
        there.refresh_from_db()
        self.assertEqual(there.data["health"], {"value": 3, "max": 10})
        self.assertNotIn("condition", there.data)
        self.assertEqual(Character.objects.get(pk=self.goblin.pk).condition, "")
