"""The ``docs`` token provider (``documents.tokens``, SPEC §8.4): the game's actors as token
sources, their health mirrored both ways, their initiative, and what a bad mapping does."""

import copy
from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from taflor_server import api, shaping
from taflor_server.documents import access, errors, store, tokens
from taflor_server.documents.tests.helpers import (
    GM,
    PBTA,
    PLAYER,
    VIEWER,
    DocumentsMixin,
    character,
)
from taflor_server.documents.tests.test_socket import DOCS, DocSocketTestCase
from taflor_server.host import SourceRef
from taflor_server.locks import Lock
from taflor_server.models import Document, TableObject
from taflor_server.testing.fixtures import make_table
from taflor_server.tests.utils import fresh_host

#: ``pbta`` with a token mapping for its characters: health from ``harm`` and
#: ``harm_max``, initiative 1d20 plus ``cool``.
MAPPED = copy.deepcopy(PBTA)
MAPPED["types"]["actor"]["character"]["token"] = {
    "health": {"value": "/harm", "max": "/harm_max"},
    "initiative": "1d20+@{/stats/cool}",
}


def hero(**changes):
    return character(harm_max=6, **changes)


class TokensMixin(DocumentsMixin):
    """The ``pbta`` game with the mapping, a table seating the four people, and the test
    host with the ``docs`` provider next to its own."""

    @classmethod
    def setUpTestData(cls):
        cls.make_people()

    def setUp(self):
        super().setUp()
        self.manifests["pbta"] = MAPPED
        self.locks[self.game.pk] = self.lock_with("pbta", "clocks")
        self.locks[self.other_game.pk] = Lock(
            members=self.lock_with("pbta").members, game_pk=self.other_game.pk
        )
        self.host = fresh_host()
        self.enterContext(
            mock.patch.object(
                type(self.host),
                "token_providers",
                lambda host, table: [host.provider, tokens.PROVIDER],
            )
        )
        cache.clear()
        self.table = self.seated_table()

    def seated_table(self, game=None):
        table = make_table(
            game=game or self.game,
            seats={
                self.gm: GM,
                self.alice: PLAYER,
                self.bob: PLAYER,
                self.viewer: VIEWER,
            },
        ).table
        self.host.capabilities[table.pk] = DOCS
        return table

    def actor(self, name="Rook", owner=None, **data):
        created = self.create(name=name, data=hero(**data))
        if owner is not None:
            self.set_access(self.gm, GM, created.pk, owner=owner.pk)
            created.refresh_from_db()
        return created

    def token(self, document, table=None):
        with self.captureOnCommitCallbacks(execute=True):
            [token] = api.create_objects(
                table or self.table,
                [
                    {
                        "kind": api.KIND_TOKEN,
                        "source": tokens.ref_of(document).as_dict(),
                        "x": 0,
                        "y": 0,
                    }
                ],
            )
        return token


class ProviderTest(TokensMixin, TestCase):
    def test_the_kinds_are_the_actor_subtypes(self):
        self.assertEqual(
            [(kind.id, kind.label) for kind in tokens.PROVIDER.kinds(self.table)],
            [("character", "Character"), ("npc", "Npc")],
        )

    def test_a_reader_lists_the_actors_they_may_read(self):
        rook = self.actor("Rook", owner=self.alice)
        crow = self.actor("Crow")
        self.actor("Wren")
        self.set_access(self.gm, GM, crow.pk, users={self.alice.pk: access.LIMITED})
        npc = self.create(name="Moth", subtype="npc", data={})
        self.create(name="Rope", type="item", subtype="move", data={})
        self.create(name="Far", data=hero(), game=self.other_game)

        def listed(user, query="", kind=None):
            return [
                (entry.name, entry.group, entry.ref.kind)
                for entry in tokens.PROVIDER.list(self.table, user, query, kind, {})
            ]

        self.assertEqual(
            listed(self.gm),
            [
                ("Crow", "character", "actor"),
                ("Moth", "npc", "actor"),
                ("Rook", "character", "actor"),
                ("Wren", "character", "actor"),
            ],
        )
        self.assertEqual(
            listed(self.alice),
            [("Crow", "character", "actor"), ("Rook", "character", "actor")],
        )
        self.assertEqual(listed(self.bob), [])
        self.assertEqual(
            listed(self.gm, query="ro"),
            [("Crow", "character", "actor"), ("Rook", "character", "actor")],
        )
        self.assertEqual(listed(self.gm, kind="npc"), [("Moth", "npc", "actor")])
        self.assertEqual(listed(self.gm, kind="move"), [])
        [entry] = tokens.PROVIDER.list(self.table, self.gm, "rook", None, {})
        self.assertEqual(entry.ref, SourceRef("docs", "actor", str(rook.pk)))
        self.assertEqual(entry.health, (0, 6))
        self.assertIsNotNone(npc)

    def test_resolve_names_the_owners_and_refuses_other_games(self):
        rook = self.actor(owner=self.alice)
        self.set_access(
            self.gm,
            GM,
            rook.pk,
            users={self.bob.pk: access.OWNER, self.viewer.pk: access.OBSERVER},
        )
        record = tokens.PROVIDER.resolve(self.table, tokens.ref_of(rook))
        self.assertEqual(record.name, "Rook")
        self.assertEqual(record.owner_user_ids, (self.alice.pk, self.bob.pk))
        self.assertEqual(record.frame_user_id, self.alice.pk)
        self.assertEqual(record.mirrored_keys, ("health",))
        far = self.create(name="Far", data=hero(), game=self.other_game)
        item = self.create(name="Rope", type="item", subtype="move", data={})
        for ref in (
            tokens.ref_of(far),
            tokens.ref_of(item),
            SourceRef("docs", "actor", "not-a-uuid"),
            SourceRef("docs", "item", str(rook.pk)),
        ):
            with self.subTest(ref=ref), self.assertRaises(LookupError):
                tokens.PROVIDER.resolve(self.table, ref)

    def test_a_new_token_starts_with_the_actors_health_and_owners(self):
        rook = self.actor(owner=self.alice, harm=2)
        token = self.token(rook)
        self.assertEqual(token.data["health"], {"value": 2, "max": 6})
        self.assertEqual(token.name, "Rook")
        record = shaping.Shaper(self.table).record(token)
        self.assertEqual(record.owner_user_ids, (self.alice.pk,))

    def test_initiative_from_the_mapping_and_the_actors_numbers(self):
        rook = self.actor(stats={"cool": 2, "hard": 0, "hot": 0, "sharp": 0})
        spec = tokens.PROVIDER.initiative(self.table, tokens.ref_of(rook))
        self.assertEqual(spec.expression, "1d20+2")

    def test_the_picture_for_a_reader_only(self):
        rook = self.actor()
        Document.objects.filter(pk=rook.pk).update(image="docs/x/rook.png")
        ref = tokens.ref_of(rook)
        self.assertIn("rook.png", tokens.PROVIDER.image(self.table, ref, self.gm, 64))
        self.assertIsNone(tokens.PROVIDER.image(self.table, ref, self.bob, 64))
        self.set_access(self.gm, GM, rook.pk, default_access=access.LIMITED)
        self.assertIn("rook.png", tokens.PROVIDER.image(self.table, ref, self.bob, 64))


class ShownTest(TokensMixin, TestCase):
    def rename(self, document, name):
        document.refresh_from_db()
        with (
            mock.patch.object(api, "object_changed") as changed,
            mock.patch.object(api, "_broadcast_upserted") as sent,
            self.captureOnCommitCallbacks(execute=True),
        ):
            api.documents.update(
                self.game,
                self.gm,
                GM,
                document.pk,
                base=document.revision,
                operations=[{"op": "replace", "path": "/name", "value": name}],
            )
        return changed, [call.args[0].pk for call in sent.call_args_list]

    def test_a_renamed_actor_renames_its_tokens(self):
        rook = self.actor(owner=self.alice)
        token = self.token(rook)
        other_table = self.seated_table()
        second, third = self.token(rook, other_table), self.token(rook, other_table)
        TableObject.objects.filter(pk=second.pk).update(name="Rook 2")
        TableObject.objects.filter(pk=third.pk).update(name="Scout")
        changed, sent = self.rename(rook, "Raven")
        # The tokens are sent once, with their new names.
        changed.assert_not_called()
        self.assertCountEqual(sent, [token.pk, second.pk, third.pk])
        names = dict(TableObject.objects.values_list("pk", "name"))
        self.assertEqual(
            [names[t.pk] for t in (token, second, third)],
            ["Raven", "Raven 2", "Raven"],
        )
        record = shaping.Shaper(self.table).record(token)
        self.assertEqual(record.name, "Raven")
        # A token renamed by hand keeps its name until the next rename.
        TableObject.objects.filter(pk=token.pk).update(name="Big bird")
        _changed, sent = self.rename(rook, "Raven")
        self.assertEqual(sent, [])
        self.assertEqual(TableObject.objects.get(pk=token.pk).name, "Big bird")
        self.rename(rook, "Crow")
        names = dict(TableObject.objects.values_list("pk", "name"))
        self.assertEqual(
            [names[t.pk] for t in (token, second, third)], ["Crow", "Crow 2", "Crow"]
        )

    def test_a_change_that_keeps_the_name_sends_health_only(self):
        rook = self.actor(owner=self.alice)
        token = self.token(rook)
        rook.refresh_from_db()
        with (
            mock.patch.object(api, "object_changed") as changed,
            self.captureOnCommitCallbacks(execute=True),
        ):
            api.documents.update(
                self.game,
                self.gm,
                GM,
                rook.pk,
                base=rook.revision,
                operations=[{"op": "replace", "path": "/data/harm", "value": 2}],
            )
        changed.assert_not_called()
        token.refresh_from_db()
        self.assertEqual(token.data["health"], {"value": 2, "max": 6})
        self.assertEqual(token.name, "Rook")

    def test_a_write_back_without_a_writer_is_refused(self):
        rook = self.actor(owner=self.alice, harm=1)
        token = self.token(rook)
        rook.refresh_from_db()
        patch = {"data": {"health": {"value": 4, "max": 6}}}
        with self.assertRaises(errors.DocumentError) as raised:
            tokens.PROVIDER.apply_token_patch(token, patch)
        self.assertEqual(raised.exception.code, errors.DOC_FORBIDDEN)
        before = rook.revision
        rook.refresh_from_db()
        self.assertEqual((rook.data["harm"], rook.revision), (1, before))
        # Unchanged values need no writer: nothing is written.
        same = {"data": {"health": {"value": 1, "max": 6}}}
        self.assertEqual(tokens.PROVIDER.apply_token_patch(token, same), same)


class BadMappingTest(TokensMixin, TestCase):
    def mapped(self, token):
        manifest = copy.deepcopy(MAPPED)
        manifest["types"]["actor"]["character"]["token"] = token
        self.manifests["pbta"] = manifest
        self.locks[self.game.pk] = self.lock_with("pbta", "clocks")

    def test_a_pointer_that_is_none_is_logged_and_skipped(self):
        self.mapped({"health": {"value": "harm", "max": "/harm_max"}})
        rook = self.actor()
        with self.assertLogs("taflor_server.documents.tokens", "WARNING") as logs:
            record = tokens.PROVIDER.resolve(self.table, tokens.ref_of(rook))
            token = self.token(rook)
        self.assertIn("names no places of the data", logs.output[0])
        self.assertEqual(record.mirrored_keys, ())
        self.assertNotIn("health", token.data)

    def test_a_pointer_to_no_number_is_logged_and_skipped(self):
        self.mapped({"health": {"value": "/harm", "max": "/nowhere"}})
        rook = self.actor()
        with self.assertLogs("taflor_server.documents.tokens", "WARNING") as logs:
            token = self.token(rook)
            [entry] = tokens.PROVIDER.list(self.table, self.gm, "", None, {})
        self.assertIn("names no whole numbers", logs.output[0])
        self.assertNotIn("health", token.data)
        self.assertIsNone(entry.health)

    def test_an_initiative_the_dice_can_not_roll_is_logged_and_skipped(self):
        self.mapped({"initiative": "1d1+@{/harm}"})
        rook = self.actor()
        with self.assertLogs("taflor_server.documents.tokens", "WARNING") as logs:
            spec = tokens.PROVIDER.initiative(self.table, tokens.ref_of(rook))
        self.assertIsNone(spec)
        self.assertIn("can't be rolled", logs.output[0])


class MirrorTest(TokensMixin, DocSocketTestCase):
    def setUp(self):
        super().setUp()
        # Players change tokens' data only with the table's switch (``edit_all``).
        self.table.settings = {"player_permissions": {"edit_all": True}}
        self.table.save(update_fields=["settings"])
        self.rook = self.actor(owner=self.alice, harm=1)
        self.rook_token = self.token(self.rook)

    def tokens_of(self, socket):
        return [
            message["object"]
            for message in socket.receive_all()
            if message["type"] == "object.upserted"
        ]

    def test_a_change_on_the_sheet_reaches_every_token(self):
        second = self.token(self.rook, self.seated_table())
        gm, alice = self.join(self.gm), self.join(self.alice)
        self.subscribe(alice, system="pbta")
        answer = self.ask(
            alice,
            {
                "type": "doc.update",
                "id": str(self.rook.pk),
                "base": self.rook.revision,
                "patch": [{"op": "replace", "path": "/data/harm", "value": 4}],
            },
        )
        self.assertEqual(answer["type"], "doc.upserted")
        for token in (self.rook_token, second):
            token.refresh_from_db()
            self.assertEqual(token.data["health"], {"value": 4, "max": 6})
        seen = self.tokens_of(gm)
        self.assertEqual(
            [o["data"]["health"] for o in seen if o["id"] == str(self.rook_token.pk)],
            [{"value": 4, "max": 6}],
        )

    def test_a_rename_on_the_sheet_reaches_every_client(self):
        second = self.token(self.rook, self.seated_table())
        gm, alice = self.join(self.gm), self.join(self.alice)
        self.subscribe(alice, system="pbta")
        alice.send_json_to(
            {
                "type": "doc.update",
                "id": str(self.rook.pk),
                "base": self.rook.revision,
                "patch": [{"op": "replace", "path": "/name", "value": "Dremmer"}],
                "request": "rename",
            }
        )
        # The writer's socket gets the answer and the token in one go.
        got = {"gm": gm.receive_all(), "alice": alice.receive_all()}
        self.assertEqual(
            [m["type"] for m in got["alice"] if m.get("request") == "rename"],
            ["doc.upserted"],
        )
        for token in (self.rook_token, second):
            token.refresh_from_db()
            self.assertEqual(token.name, "Dremmer")
        for who, messages in got.items():
            with self.subTest(who=who):
                self.assertEqual(
                    [
                        m["object"]["name"]
                        for m in messages
                        if m["type"] == "object.upserted"
                        and m["object"]["id"] == str(self.rook_token.pk)
                    ],
                    ["Dremmer"],
                )
        # After a reload too.
        state = api.snapshot(self.table, "player")["objects"]
        self.assertEqual(
            [o["name"] for o in state if o["id"] == str(self.rook_token.pk)],
            ["Dremmer"],
        )

    def test_a_change_on_a_token_reaches_the_document_and_the_open_sheet(self):
        gm, alice = self.join(self.gm), self.join(self.alice)
        self.subscribe(gm, system="pbta")
        alice.send_json_to(
            {
                "type": "object.update",
                "id": str(self.rook_token.pk),
                "patch": {"data": {"health": {"value": 3, "max": 6}}},
            }
        )
        alice.receive_all()
        before = self.rook.revision
        self.rook.refresh_from_db()
        self.assertEqual((self.rook.data["harm"], self.rook.revision), (3, before + 1))
        self.rook_token.refresh_from_db()
        self.assertEqual(self.rook_token.data["health"], {"value": 3, "max": 6})
        sheets = [m["doc"] for m in self.pushed(gm) if m["type"] == "doc.upserted"]
        self.assertEqual(
            [(d["data"]["harm"], d["revision"]) for d in sheets], [(3, before + 1)]
        )

    def test_a_write_back_above_the_writers_level_is_refused(self):
        # Bob controls the token, but only observes the actor.
        self.set_access(self.gm, GM, self.rook.pk, users={self.bob.pk: access.OBSERVER})
        self.rook_token.controlled_by.add(self.bob)
        self.rook.refresh_from_db()
        bob = self.join(self.bob)
        answer = self.ask(
            bob,
            {
                "type": "object.update",
                "id": str(self.rook_token.pk),
                "patch": {"data": {"health": {"value": 5, "max": 6}}},
            },
        )
        self.assertEqual(answer["code"], errors.DOC_FORBIDDEN)
        self.rook_token.refresh_from_db()
        self.assertEqual(self.rook_token.data["health"], {"value": 1, "max": 6})
        before = self.rook.revision
        self.rook.refresh_from_db()
        self.assertEqual((self.rook.data["harm"], self.rook.revision), (1, before))

    def test_a_value_the_schema_refuses_leaves_both_alone(self):
        alice = self.join(self.alice)
        answer = self.ask(
            alice,
            {
                "type": "object.update",
                "id": str(self.rook_token.pk),
                "patch": {"data": {"health": {"value": 9, "max": 6}}},
            },
        )
        self.assertEqual(answer["code"], errors.DOC_INVALID, answer)
        self.rook_token.refresh_from_db()
        self.assertEqual(self.rook_token.data["health"], {"value": 1, "max": 6})

    def test_a_deleted_actor_leaves_its_tokens_their_data(self):
        with self.captureOnCommitCallbacks(execute=True):
            api.documents.delete(self.game, self.gm, GM, self.rook.pk)
        self.rook_token.refresh_from_db()
        self.assertIsNone(self.rook_token.source)
        self.assertEqual(self.rook_token.data["health"], {"value": 1, "max": 6})


class CostTest(TokensMixin, TestCase):
    def test_fifty_tokens_cost_one_query_per_cold_record_then_none(self):
        actors = [self.actor(f"A{index:02}") for index in range(50)]
        for actor in actors:
            self.token(actor)
        objects = list(TableObject.objects.filter(table=self.table))
        cache.clear()
        with CaptureQueriesContext(connection) as cold:
            shaper = shaping.Shaper(self.table)
            records = [shaper.record(obj) for obj in objects]
        self.assertEqual(len(cold), 50)
        self.assertTrue(all(record is not None for record in records))
        with CaptureQueriesContext(connection) as warm:
            shaper = shaping.Shaper(self.table)
            for obj in objects:
                shaper.record(obj)
        self.assertEqual(len(warm), 0)

    def test_a_change_of_an_actor_no_token_links_costs_one_query(self):
        rook = self.actor()
        changes = [store.Change(store.UPSERTED, rook) for _ in range(3)]
        with CaptureQueriesContext(connection) as queries:
            tokens.document_changed(changes[0])
            tokens.document_changed.many(changes)
        self.assertEqual(len(queries), 2, [q["sql"] for q in queries])
