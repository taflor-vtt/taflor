"""The host interface (SPEC §5.8), its types, ``FakeHost`` and ``api``."""

import shutil
import tempfile
import uuid
from unittest import mock

import psycopg
from django.contrib.auth.models import AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, connections, transaction
from django.test import TestCase, override_settings

from taflor_server import api, dice
from taflor_server.host import (
    DEFAULT_CAPABILITIES,
    ROLE_DENIED,
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    DataKeyPolicy,
    DefaultHost,
    SourceRecord,
    SourceRef,
    TableHost,
    TokenSourceProvider,
    get_host,
)
from taflor_server.models import Table, TableObject
from taflor_server.testing.fakehost import FakeHost, FakeProvider
from taflor_server.testing.fixtures import make_game, make_object, make_table, make_user

FAKE_HOST = "taflor_server.testing.fakehost.FakeHost"


class SourceRefTests(TestCase):
    def test_round_trip(self):
        ref = SourceRef("docs", "actor", "6f1c")
        self.assertEqual(SourceRef.from_dict(ref.as_dict()), ref)
        self.assertEqual(
            SourceRef.from_dict({"provider": "p", "kind": "k", "id": 12}).id, "12"
        )

    def test_invalid(self):
        for value in (None, [], {"provider": "p", "kind": "k"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                SourceRef.from_dict(value)
        with self.assertRaises(ValueError):
            SourceRef("p", "", "1")

    def test_record_owner(self):
        ref = SourceRef("p", "k", "1")
        self.assertIsNone(SourceRecord(ref, "A").owner())
        self.assertEqual(
            SourceRecord(ref, "A", owner_user_ids=(3, 4), frame_user_id=3).owner(),
            {"user_ids": [3, 4], "frame_user_id": 3},
        )


class DataKeyPolicyTests(TestCase):
    def test_values_are_checked(self):
        DataKeyPolicy("token", "x", writable_by="player-permission:move")
        for fields in (
            {"writable_by": "anyone"},
            {"writable_by": "player-permission:"},
            {"visible_to": "players"},
            {"when": {"name": "x"}},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                DataKeyPolicy("token", "x", **fields)

    def test_applies_to(self):
        policy = DataKeyPolicy("token", "x", when={"source.kind": "foe"})
        foe = {"provider": "p", "kind": "foe", "id": "1"}
        self.assertTrue(policy.applies_to("token", foe))
        self.assertFalse(policy.applies_to("token", {**foe, "kind": "pet"}))
        self.assertFalse(policy.applies_to("token", None))
        self.assertFalse(policy.applies_to("image", foe))
        self.assertTrue(DataKeyPolicy("*", "x").applies_to("image", None))


class GetHostTests(TestCase):
    @override_settings(TABLE_HOST=None)
    def test_default(self):
        self.assertIs(type(get_host()), DefaultHost)
        self.assertIs(get_host(), get_host())

    def test_setting_names_the_host(self):
        with override_settings(TABLE_HOST=FAKE_HOST):
            host = get_host()
            self.assertIsInstance(host, FakeHost)
            self.assertIsInstance(host, TableHost)
            self.assertIsInstance(host.provider, TokenSourceProvider)
        with override_settings(TABLE_HOST=None):
            self.assertIs(type(get_host()), DefaultHost)


class DefaultHostTests(TestCase):
    def setUp(self):
        self.host = DefaultHost()
        self.table = make_table(host=FakeHost()).table

    def test_only_superusers_get_in(self):
        admin = make_user("admin", is_superuser=True)
        self.assertEqual(self.host.role_for(self.table, admin), ROLE_GM)
        self.assertEqual(self.host.role_for(self.table, make_user("ann")), ROLE_DENIED)
        self.assertEqual(self.host.role_for(self.table, AnonymousUser()), ROLE_DENIED)
        self.assertEqual(self.host.recheck_role(self.table, admin, ROLE_GM), ROLE_GM)

    def test_defaults(self):
        # The key of its additions in object shapes, as SPEC §8.4 names it.
        self.assertEqual(self.host.id, "host")
        self.assertEqual(
            self.host.table_capabilities(self.table), set(DEFAULT_CAPABILITIES)
        )
        self.assertNotIn("rolls", self.host.table_capabilities(self.table))
        self.assertEqual(self.host.token_providers(self.table), [])
        self.assertEqual(self.host.policies(self.table), [])
        self.assertIsNone(self.host.controls(TableObject(table=self.table), None))
        self.assertEqual(
            self.host.extend_object(TableObject(table=self.table), True), {}
        )
        with self.assertRaises(LookupError):
            self.host.resolve(self.table, SourceRef("fake", "foe", "1"))


@override_settings(TABLE_HOST=FAKE_HOST)
class FakeHostTests(TestCase):
    def setUp(self):
        self.host = get_host()
        self.fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        self.table = self.fixture.table

    def test_roles(self):
        self.assertEqual(self.host.role_for(self.table, self.fixture["gm"]), ROLE_GM)
        self.assertEqual(
            self.host.role_for(self.table, self.fixture["ann"]), ROLE_PLAYER
        )
        self.assertEqual(self.host.role_for(self.table, make_user("eve")), ROLE_DENIED)
        self.assertEqual(self.host.role_for(self.table, AnonymousUser()), ROLE_DENIED)
        public = make_table(game=make_game(public_view=True)).table
        self.assertEqual(self.host.role_for(public, AnonymousUser()), ROLE_VIEWER)
        self.assertEqual(self.host.gm_user_ids(self.table), [self.fixture["gm"].pk])
        self.assertEqual(
            [(m.name, m.role) for m in self.host.members(self.table)],
            [("gm", ROLE_GM), ("ann", ROLE_PLAYER)],
        )

    def test_capabilities(self):
        self.assertIn("rolls", self.host.table_capabilities(self.table))
        self.host.capabilities[self.table.pk] = {"core", "fog"}
        self.assertEqual(self.host.table_capabilities(self.table), {"core", "fog"})

    def test_provider_lists_only_its_game(self):
        provider = self.host.provider
        mira = provider.add(self.fixture.game, "character", "Mira", tags={"role": "pc"})
        provider.add(self.fixture.game, "character", "Nob", tags={"role": "npc"})
        provider.add(self.fixture.game, "foe", "Wolf", tags={"tier": "1"})
        provider.add(make_game(), "character", "Elsewhere")
        gm = self.fixture["gm"]
        names = [e.name for e in provider.list(self.table, gm, "", None, {})]
        self.assertEqual(names, ["Mira", "Nob", "Wolf"])
        entries = provider.list(self.table, gm, "", "character", {"role": "pc"})
        self.assertEqual([e.ref for e in entries], [mira])
        self.assertEqual(
            [e.name for e in provider.list(self.table, gm, "wol", None, {})], ["Wolf"]
        )

    def test_resolve_refuses_other_games(self):
        provider = self.host.provider
        here = provider.add(
            self.fixture.game,
            "vehicle",
            "Cart",
            footprint=(2, 3),
            data={"health": 9},
            mirrored_keys=("health",),
        )
        there = provider.add(make_game(), "vehicle", "Ship")
        record = self.host.resolve(self.table, here)
        self.assertEqual(
            (record.name, record.footprint, record.data),
            ("Cart", (2, 3), {"health": 9}),
        )
        with self.assertRaises(LookupError):
            self.host.resolve(self.table, there)
        with self.assertRaises(LookupError):
            self.host.resolve(self.table, SourceRef("nobody", "x", "1"))

    def test_private_pictures(self):
        provider = self.host.provider
        ann = self.fixture["ann"]
        ref = provider.add(
            self.fixture.game,
            "character",
            "Mira",
            image_url="/mira-token.webp",
            portrait_url="/mira.webp",
            private_portrait=True,
            owner_user_ids=(ann.pk,),
        )
        self.assertEqual(provider.image(self.table, ref, ann, 64), "/mira.webp")
        self.assertEqual(
            provider.image(self.table, ref, self.fixture["gm"], 64), "/mira.webp"
        )
        # The token picture is everyone's; the portrait isn't.
        self.assertEqual(
            self.host.resolve(self.table, ref).image_url, "/mira-token.webp"
        )
        self.assertIsNone(provider.image(self.table, ref, make_user("eve"), 64))

    def test_write_back(self):
        provider = self.host.provider
        pet = provider.add(
            self.fixture.game,
            "pet",
            "Rex",
            data={"health": 5, "renown": 1},
            mirrored_keys=("health", "renown"),
            write_back=("health",),
        )
        token = make_object(self.table, kind="token", source=pet)
        patch = provider.apply_token_patch(
            token, {"x": 3, "data": {"health": 2, "renown": 4, "mood": "ok"}}
        )
        self.assertEqual(patch, {"x": 3, "data": {"health": 2, "mood": "ok"}})
        self.assertEqual(provider.sources[pet].data, {"health": 2, "renown": 1})
        plain = make_object(self.table, kind="token")
        self.assertEqual(
            provider.apply_token_patch(plain, {"data": {"renown": 1}}),
            {"data": {"renown": 1}},
        )


@override_settings(TABLE_HOST=FAKE_HOST)
class SyncSourceTests(TestCase):
    def setUp(self):
        self.host = get_host()
        self.fixture = make_table()
        self.provider = self.host.provider
        self.ref = self.provider.add(
            self.fixture.game,
            "character",
            "Mira",
            data={"health": 5},
            mirrored_keys=("health", "renown"),
        )
        other_table = make_table(game=self.fixture.game).table
        self.tokens = [
            make_object(
                self.fixture.table,
                kind="token",
                source=self.ref,
                data={"health": 5, "mood": "ok"},
            ),
            make_object(other_table, kind="token", source=self.ref, data={"health": 5}),
        ]
        self.unrelated = make_object(
            self.fixture.table, kind="token", data={"health": 5}
        )

    def test_one_update_for_all_changed_tokens(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def sync(health):
            with (
                mock.patch("taflor_server.protocol.group_send"),
                self.captureOnCommitCallbacks(execute=True),
                CaptureQueriesContext(connection) as queries,
            ):
                changed = api.sync_source(self.ref, {"health": health})
            updates = [q for q in queries if q["sql"].startswith("UPDATE")]
            return changed, len(queries), len(updates)

        before = self.tokens[0].modified_at
        changed, few, updates = sync(4)
        self.assertEqual((len(changed), updates), (2, 1))
        for _ in range(8):
            make_object(self.fixture.table, kind="token", source=self.ref, data={})
        changed, many, updates = sync(3)
        self.assertEqual((len(changed), updates, many), (10, 1, few))
        self.tokens[0].refresh_from_db()
        self.assertEqual(self.tokens[0].data, {"health": 3, "mood": "ok"})
        self.assertGreater(self.tokens[0].modified_at, before)

    def test_mirrored_keys_reach_every_token(self):
        with mock.patch.object(api, "_broadcast_upserted") as broadcast:
            with self.captureOnCommitCallbacks(execute=True):
                changed = self.provider.update(self.ref, health=2, notes="not mirrored")
        self.assertCountEqual(changed, self.tokens)
        self.assertCountEqual(
            [call.args[0] for call in broadcast.call_args_list], self.tokens
        )
        for token in self.tokens:
            token.refresh_from_db()
            self.assertEqual(token.data["health"], 2)
            self.assertNotIn("notes", token.data)
        self.assertEqual(self.tokens[0].data["mood"], "ok")
        self.unrelated.refresh_from_db()
        self.assertEqual(self.unrelated.data, {"health": 5})

    def test_unchanged_tokens_are_left_alone(self):
        with mock.patch.object(api, "_broadcast_upserted") as broadcast:
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(api.sync_source(self.ref, {"health": 5}), [])
                self.assertEqual(api.sync_source(self.ref, {}), [])
        broadcast.assert_not_called()

    def test_none_removes_the_key(self):
        api.sync_source(self.ref, {"renown": 3})
        with (
            self.captureOnCommitCallbacks(),
            mock.patch.object(api, "_broadcast_upserted"),
        ):
            api.sync_source(self.ref, {"renown": None})
        self.tokens[0].refresh_from_db()
        self.assertEqual(self.tokens[0].data, {"health": 5, "mood": "ok"})

    def sync(self, *args, **kwargs):
        with (
            mock.patch.object(api, "_broadcast_upserted") as broadcast,
            self.captureOnCommitCallbacks(execute=True),
        ):
            changed = api.sync_source(*args, **kwargs)
        return changed, [call.args[0] for call in broadcast.call_args_list]

    def stored(self):
        for token in self.tokens:
            token.refresh_from_db()
        return [token.data for token in self.tokens]

    def test_keys_limit_the_write_but_a_missing_key_is_filled(self):
        changed, sent = self.sync(
            self.ref, {"health": 2, "renown": 3}, keys=("renown",)
        )
        self.assertCountEqual(changed, self.tokens)
        self.assertCountEqual(sent, self.tokens)
        self.assertEqual(
            self.stored(),
            [{"health": 5, "mood": "ok", "renown": 3}, {"health": 5, "renown": 3}],
        )
        # Every token has both keys now: only renown is written.
        changed, _sent = self.sync(
            self.ref, {"health": 1, "renown": 3}, keys=["renown"]
        )
        self.assertEqual(changed, [])
        # A key no token has is filled even when ``keys`` leaves it out.
        self.sync(self.ref, {"health": 1, "status": ["prone"]}, keys=())
        self.assertEqual(
            [(data["health"], data["status"]) for data in self.stored()],
            [(5, ["prone"]), (5, ["prone"])],
        )

    def test_each_table_gets_its_own_values(self):
        first, second = (token.table for token in self.tokens)
        asked = []

        def for_table(table, values):
            asked.append(table)
            if table == second:
                # This table keeps its own health and shows no renown score.
                return {
                    **{k: v for k, v in values.items() if k != "health"},
                    "renown": None,
                }
            return values

        api.sync_source(self.ref, {"renown": 4})
        changed, _sent = self.sync(
            self.ref, {"health": 2, "renown": 3}, for_table=for_table
        )
        self.assertCountEqual(changed, self.tokens)
        self.assertCountEqual(asked, [first, second])
        self.assertEqual(
            self.stored(),
            [{"health": 2, "mood": "ok", "renown": 3}, {"health": 5}],
        )

    def test_a_dry_run_only_finds_the_tokens(self):
        changed, sent = self.sync(self.ref, {"health": 2}, dry_run=True)
        self.assertCountEqual(changed, self.tokens)
        self.assertEqual(sent, [])
        self.assertEqual(self.stored(), [{"health": 5, "mood": "ok"}, {"health": 5}])
        changed, _sent = self.sync(self.ref, {"health": 5}, dry_run=True)
        self.assertEqual(changed, [])

    def test_the_cache_is_forgotten_again_after_the_commit(self):
        # A socket that reads the old record before the host's transaction
        # commits caches it again: the core forgets it once more at the commit.
        from django.core.cache import cache

        from taflor_server import shaping

        token = self.tokens[0]
        record = shaping.record_key(token.table_id, self.ref)
        meta = shaping.meta_keys(token.pk)
        moved = SourceRef("fake", "character", "elsewhere")
        for name, call, keys in (
            ("sync_source", lambda: api.sync_source(self.ref, {"health": 1}), [record]),
            ("rename_source", lambda: api.rename_source(self.ref, "Mira"), [record]),
            ("object_changed", lambda: api.object_changed(token), [record, *meta]),
            (
                "repoint_sources",
                lambda: api.repoint_sources({self.ref: moved}),
                [record, *meta],
            ),
        ):
            with (
                mock.patch.object(api, "_broadcast_upserted"),
                self.captureOnCommitCallbacks(execute=True),
            ):
                call()
                cache.set_many(dict.fromkeys(keys, "stale"))
            for key in keys:
                with self.subTest(call=name, key=key):
                    self.assertIsNone(cache.get(key))

    def test_source_removed(self):
        with mock.patch.object(api, "_broadcast_upserted") as broadcast:
            with self.captureOnCommitCallbacks(execute=True):
                changed = self.provider.remove(self.ref)
        self.assertCountEqual(changed, self.tokens)
        self.assertEqual(broadcast.call_count, 2)
        for token in self.tokens:
            token.refresh_from_db()
            self.assertIsNone(token.source)
            self.assertEqual(token.data["health"], 5)

    def test_object_changed(self):
        with mock.patch.object(api, "_broadcast_upserted") as broadcast:
            with self.captureOnCommitCallbacks(execute=True):
                api.object_changed(self.unrelated)
        # With its controllers, read once for the batch (none here).
        broadcast.assert_called_once_with(self.unrelated, [], mock.ANY)

    def rename(self, *args, **kwargs):
        from django.test.utils import CaptureQueriesContext

        with (
            mock.patch.object(api, "_broadcast_upserted") as broadcast,
            self.captureOnCommitCallbacks(execute=True),
            CaptureQueriesContext(connection) as queries,
        ):
            changed = api.rename_source(*args, **kwargs)
        updates = [q for q in queries if q["sql"].startswith("UPDATE")]
        return changed, [call.args[0] for call in broadcast.call_args_list], updates

    def test_rename_source_names_every_token(self):
        by_hand = make_object(
            self.fixture.table, kind="token", source=self.ref, name="Scout"
        )
        TableObject.objects.filter(pk=self.tokens[0].pk).update(name="Mira")
        TableObject.objects.filter(pk=self.tokens[1].pk).update(name="Mira 2")
        TableObject.objects.filter(pk=self.unrelated.pk).update(name="Mira")
        before = TableObject.objects.get(pk=by_hand.pk).modified_at
        changed, sent, updates = self.rename(self.ref, "Mara", old="Mira")
        tokens = [*self.tokens, by_hand]
        self.assertCountEqual(changed, tokens)
        self.assertCountEqual(sent, tokens)
        self.assertEqual(len(updates), 1)
        names = dict(
            TableObject.objects.filter(
                pk__in=[token.pk for token in (*tokens, self.unrelated)]
            ).values_list("pk", "name")
        )
        self.assertEqual(
            [names[token.pk] for token in (*tokens, self.unrelated)],
            ["Mara", "Mara 2", "Mara", "Mira"],
        )
        self.assertGreater(TableObject.objects.get(pk=by_hand.pk).modified_at, before)
        # Named so already: nothing to write, nothing sent.
        self.assertEqual(self.rename(self.ref, "Mara", old="Mira")[:2], ([], []))
        # Without the old name a number after the new one stays, any other name goes.
        TableObject.objects.filter(pk=by_hand.pk).update(name="Scout")
        changed, sent, _updates = self.rename(self.ref, "Mara")
        self.assertEqual((changed, sent), ([by_hand], [by_hand]))
        self.assertEqual(
            list(
                TableObject.objects.filter(pk__in=[token.pk for token in tokens])
                .order_by("name")
                .values_list("name", flat=True)
            ),
            ["Mara", "Mara", "Mara 2"],
        )


class TableLockTests(TestCase):
    def test_needs_a_transaction(self):
        table = make_table(host=FakeHost()).table
        # TestCase wraps every test in a transaction; leave it for the check.
        with mock.patch.object(connections["default"], "in_atomic_block", False):
            with self.assertRaises(RuntimeError):
                api.table_lock(table)

    def test_conflicts_with_itself(self):
        table = make_table(host=FakeHost()).table
        settings = connection.settings_dict
        with transaction.atomic():
            api.table_lock(table)
            api.table_lock(table)  # again in the same transaction
            with psycopg.connect(
                dbname=settings["NAME"],
                host=settings["HOST"] or None,
                port=settings["PORT"] or None,
                user=settings["USER"] or None,
                password=settings["PASSWORD"] or None,
                autocommit=True,
            ) as other:
                taken = other.execute(
                    "SELECT pg_try_advisory_lock(%s::integer, %s::integer)",
                    [api.LOCK_NAMESPACE, table.pk],
                ).fetchone()[0]
                other_table = other.execute(
                    "SELECT pg_try_advisory_lock(%s::integer, %s::integer)",
                    [api.LOCK_NAMESPACE, table.pk + 1],
                ).fetchone()[0]
        self.assertFalse(taken)
        self.assertTrue(other_table)


@override_settings(TABLE_HOST=FAKE_HOST)
class CloneTableTests(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=self.media))
        self.host = get_host()
        self.fixture = make_table(
            seats={"gm": ROLE_GM, "ann": ROLE_PLAYER},
            settings={"pattern": "linen"},
            start_view={"x": 1, "y": 2, "scale": 1},
        )
        self.provider = self.host.provider
        game = self.fixture.game
        self.npc = self.provider.add(game, "character", "Nob", tags={"role": "npc"})
        self.pc = self.provider.add(game, "character", "Mira", tags={"role": "pc"})
        self.foe = self.provider.add(game, "foe", "Wolf")
        table = self.fixture.table
        self.npc_token = make_object(table, kind="token", source=self.npc, z=3)
        self.pc_token = make_object(
            table, kind="token", source=self.pc, controlled_by=[self.fixture["ann"]]
        )
        self.foe_token = make_object(
            table, kind="token", source=self.foe, controlled_by=[self.fixture["ann"]]
        )
        self.marker = make_object(
            table, kind="markers:marker", data={}, created_by=self.fixture["gm"]
        )
        self.image = make_object(table, kind="image", hidden=True, locked=True)
        self.image.file = SimpleUploadedFile("map.png", b"not really a png")
        self.image.save()

    def clone(self, **kwargs):
        to_game = make_game()
        new_npc = SourceRef("fake", "character", "99")

        def remap(ref):
            if ref == self.npc:
                return new_npc
            if ref == self.pc:
                return None
            return ref

        with mock.patch.object(api, "_refresh_fog") as refresh:
            clone = api.clone_table(self.fixture.table, to_game, remap, **kwargs)
        refresh.assert_called_once_with(clone)
        return clone, to_game, new_npc

    def test_copy(self):
        object_map = {}
        clone, to_game, new_npc = self.clone(
            object_map=object_map, created_by=self.fixture["gm"]
        )
        self.assertEqual(clone.game, to_game)
        self.assertEqual(
            (clone.name, clone.settings, clone.start_view),
            ("Table", {"pattern": "linen"}, {"x": 1, "y": 2, "scale": 1}),
        )
        objects = {obj.pk: obj for obj in clone.tableobject_set.all()}
        self.assertEqual(len(objects), 4)  # the player character's token is gone
        self.assertNotIn(self.pc_token.pk, object_map)
        self.assertEqual(object_map[self.npc_token.pk].source, new_npc.as_dict())
        self.assertEqual(object_map[self.foe_token.pk].source, self.foe.as_dict())
        self.assertEqual(object_map[self.foe_token.pk].controller_ids(), [])
        marker = object_map[self.marker.pk]
        self.assertEqual(marker.data["color_user_id"], self.fixture["gm"].pk)
        image = object_map[self.image.pk]
        self.assertTrue(image.hidden and image.locked)
        self.assertNotEqual(image.file.name, self.image.file.name)
        with image.file.open("rb") as file:
            self.assertEqual(file.read(), b"not really a png")
        self.assertEqual(set(objects), {obj.pk for obj in object_map.values()})

    def test_keep(self):
        clone, _game, _ref = self.clone(keep=lambda obj: obj.kind == "token")
        self.assertEqual(
            sorted(clone.tableobject_set.values_list("kind", flat=True)),
            ["token", "token"],
        )

    def test_without_remap_references_stay(self):
        to_game = make_game()
        with mock.patch.object(api, "_refresh_fog"):
            clone = api.clone_table(self.fixture.table, to_game)
        sources = [obj.source for obj in clone.tableobject_set.exclude(source=None)]
        self.assertCountEqual(
            sources, [r.as_dict() for r in (self.npc, self.pc, self.foe)]
        )


@override_settings(TABLE_HOST=FAKE_HOST)
class SnapshotTests(TestCase):
    def setUp(self):
        self.host = get_host()
        self.fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        table = self.fixture.table
        game = self.fixture.game
        ann = self.fixture["ann"]
        self.mira = self.host.provider.add(
            game,
            "character",
            "Mira",
            image_url="/mira.webp",
            owner_user_ids=(ann.pk,),
            frame_user_id=ann.pk,
        )
        self.wolf = self.host.provider.add(game, "foe", "Wolf", image_url="/wolf.webp")
        self.tokens = [
            make_object(table, kind="token", source=self.mira, z=1),
            make_object(table, kind="token", source=self.mira, z=2),
            make_object(
                table, kind="token", source=self.wolf, z=3, data={"protection_used": 1}
            ),
            make_object(
                table, kind="token", source=SourceRef("fake", "foe", "gone"), z=4
            ),
        ]
        self.hidden = make_object(table, kind="image", hidden=True, z=5)
        self.fogged = make_object(table, kind="image", fogged=True, z=6)
        self.host.set_meta(
            self.tokens[2], everyone={"tier": 2}, gm={"plot_item": {"id": 3}}
        )
        self.as_dict = mock.patch.object(
            Table, "as_dict", lambda table: {"id": table.pk}
        )
        self.as_dict.start()
        self.addCleanup(self.as_dict.stop)

    def test_gm(self):
        with mock.patch.object(
            FakeProvider, "resolve", wraps=self.host.provider.resolve
        ) as resolve:
            state = api.snapshot(self.fixture.table)
        self.assertEqual(resolve.call_count, 3)  # each source once
        self.assertEqual(state["table"], {"id": self.fixture.table.pk})
        self.assertIn("rolls", state["capabilities"])
        objects = state["objects"]
        self.assertEqual(len(objects), 6)
        mira, _copy, wolf, gone = objects[:4]
        ann = self.fixture["ann"].pk
        self.assertEqual(mira["owner"], {"user_ids": [ann], "frame_user_id": ann})
        self.assertEqual(mira["url"], "/mira.webp")
        self.assertIsNone(wolf["owner"])
        self.assertEqual(wolf["meta"], {"fake": {"tier": 2, "plot_item": {"id": 3}}})
        self.assertEqual(wolf["data"], {"protection_used": 1})
        self.assertIsNone(gone["owner"])
        self.assertIsNone(gone["url"])

    def test_player(self):
        state = api.snapshot(self.fixture.table, as_role=ROLE_PLAYER)
        ids = [obj["id"] for obj in state["objects"]]
        self.assertEqual(ids, [str(token.pk) for token in self.tokens])
        wolf = state["objects"][2]
        self.assertEqual(wolf["meta"], {"fake": {"tier": 2}})
        self.assertEqual(wolf["data"], {})


class NoteTextHookTests(TestCase):
    """``TableHost.note_text``: the host's Markdown for a note's ``html``, cached,
    rendered like any note text, and never stored."""

    WIKI = r"\[\[([a-z-]+)\|([^\]]+)\]\]"

    def setUp(self):
        self.host = get_host()
        self.host.reset()  # the calls and the cache of earlier tests
        self.fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        self.table = self.fixture.table
        self.text = "Ask [[tilda|Tilda]] about the [[harbour-gate|gate]]."
        self.note = make_object(self.table, kind="note", data={"text": self.text})
        self.info = make_object(
            self.table, kind="gminfo:gminfo", data={"text": "[[tilda|Tilda]] lies."}
        )

        def wiki_links(table, obj, text, for_gm):
            import re

            link = "/worlds/sea/wiki/{}/" if for_gm else "/worlds/sea/lore/{}/"
            return re.sub(self.WIKI, lambda m: f"[{m[2]}]({link.format(m[1])})", text)

        self.host.note_texts = wiki_links

    def html(self, state, obj):
        return next(o["html"] for o in state["objects"] if o["id"] == str(obj.pk))

    def test_the_snapshot_renders_the_hosts_text_and_stores_nothing(self):
        state = api.snapshot(self.table)
        self.assertEqual(
            self.html(state, self.note),
            '<p>Ask <a target="_blank" rel="noopener noreferrer" '
            'href="/worlds/sea/wiki/tilda/">Tilda</a> about the <a target="_blank" '
            'rel="noopener noreferrer" href="/worlds/sea/wiki/harbour-gate/">gate</a>.</p>',
        )
        self.assertIn('href="/worlds/sea/wiki/tilda/"', self.html(state, self.info))
        # Players get their own version; the text in data and the database stay.
        players = api.snapshot(self.table, as_role=ROLE_PLAYER)
        self.assertIn('href="/worlds/sea/lore/tilda/"', self.html(players, self.note))
        note = next(o for o in players["objects"] if o["id"] == str(self.note.pk))
        self.assertEqual(note["data"]["text"], self.text)
        self.note.refresh_from_db()
        self.assertEqual(self.note.data["text"], self.text)

    def test_it_is_asked_once_per_object_and_role_until_the_text_changes(self):
        api.snapshot(self.table)
        api.snapshot(self.table, as_role=ROLE_PLAYER)
        self.assertEqual(self.host.calls["note_text"], 3)  # GM: two, players: one
        api.snapshot(self.table)
        api.snapshot(self.table, as_role=ROLE_PLAYER)
        self.assertEqual(self.host.calls["note_text"], 3)
        # A live update with a new text asks again, for that object only.
        with (
            mock.patch("taflor_server.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            api.update_object(
                self.table,
                self.note.pk,
                {"data": {"text": "[[tilda|Tilda]] left."}},
                by=self.fixture["gm"],
            )
        shapes = [
            call.args[1]["object"]
            for call in group_send.call_args_list
            if call.args[1].get("type") == "object.upserted"
        ]
        self.assertTrue(shapes)
        for shape in shapes:
            self.assertIn("/tilda/", shape["html"])
            self.assertIn("left.", shape["html"])
        asked = self.host.calls["note_text"]
        self.assertEqual(asked, 5)  # once for the GM's shape, once for the players'
        # Moving it doesn't ask the host.
        with mock.patch("taflor_server.protocol.group_send"):
            api.update_object(
                self.table, self.note.pk, {"x": 40}, by=self.fixture["gm"]
            )
        self.assertEqual(self.host.calls["note_text"], asked)
        # api.object_changed forgets the cached text: the host's wiki changed.
        with mock.patch("taflor_server.protocol.group_send"):
            with self.captureOnCommitCallbacks(execute=True):
                api.object_changed(self.note)
        self.assertGreater(self.host.calls["note_text"], asked)

    def test_the_hosts_text_is_sanitised_like_any_note(self):
        self.host.note_texts = lambda table, obj, text, for_gm: (
            "<script>alert(1)</script>[x](javascript:alert(1)) "
            '<a href="//evil.example">y</a> <img src="https://evil.example/p.png">'
            '<b onclick="x()">z</b>'
        )
        html = self.html(api.snapshot(self.table), self.note)
        for snippet in ("<script", "javascript", "evil.example", "<img", "onclick"):
            with self.subTest(snippet=snippet):
                self.assertNotIn(snippet, html)
        self.assertIn("<b>z</b>", html)

    def test_a_text_that_isnt_a_str_is_refused(self):
        from django.core.exceptions import ImproperlyConfigured

        self.host.note_texts = lambda table, obj, text, for_gm: None
        with self.assertRaises(ImproperlyConfigured):
            api.snapshot(self.table)

    def test_empty_texts_and_other_kinds_never_ask(self):
        TableObject.objects.filter(pk__in=[self.note.pk, self.info.pk]).delete()
        make_object(self.table, kind="note", data={"text": "  "})
        make_object(self.table, kind="image", data={"text": "[[a|b]]"})
        api.snapshot(self.table)
        self.assertEqual(self.host.calls["note_text"], 0)

    def test_a_host_without_note_text_is_never_asked(self):
        from taflor_server import shaping

        host = DefaultHost()
        self.assertEqual(
            host.note_text(self.table, self.note, "[[a|b]]", True), "[[a|b]]"
        )
        self.assertFalse(shaping.host_has_note_text(host))
        self.assertTrue(shaping.host_has_note_text(self.host))
        with mock.patch.object(DefaultHost, "note_text") as note_text:
            shape = shaping.Shaper(self.table, host=host).shape(self.note, True)
        note_text.assert_not_called()
        self.assertIn("[[tilda|Tilda]]", shape["html"])


@mock.patch("taflor_server.protocol.group_send")
class ServerKeyTests(TestCase):
    """Data keys only the server writes (``writable_by="server"``): the host
    writes them through ``api``, no client patch does, the GM's neither."""

    def setUp(self):
        from taflor_server import operations

        self.operations = operations
        self.fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        self.table = self.fixture.table
        self.wolf = get_host().provider.add(self.fixture.game, "foe", "Wolf")
        self.token = make_object(
            self.table,
            kind="token",
            source=self.wolf.as_dict(),
            data={"protection_used": 1},
        )

    def stored(self, obj):
        obj.refresh_from_db()
        return obj.data.get("protection_used")

    def values(self, used):
        return {
            "source": self.wolf.as_dict(),
            "x": 0,
            "y": 0,
            "data": {"protection_used": used},
        }

    def test_api_update_object_writes_a_server_key(self, _send):
        api.update_object(self.table, self.token.pk, {"data": {"protection_used": 2}})
        self.assertEqual(self.stored(self.token), 2)

    def test_a_client_patch_does_not(self, _send):
        # The socket's call: as the GM, and as a player.
        for as_gm in (True, False):
            with self.subTest(as_gm=as_gm):
                self.operations.update_object(
                    self.table,
                    self.token.pk,
                    {"data": {"protection_used": 5, "health": 3}},
                    as_gm=as_gm,
                )
                self.assertEqual(self.stored(self.token), 1)
                self.assertEqual(self.token.data["health"], 3)

    def test_api_create_object_writes_a_server_key(self, _send):
        token = api.create_object(self.table, None, api.KIND_TOKEN, self.values(4))
        self.assertEqual(self.stored(token), 4)

    def test_a_client_create_does_not(self, _send):
        gm = self.fixture["gm"]
        token = self.operations.create_object(self.table, gm, "token", self.values(4))
        self.assertIsNone(self.stored(token))
        tokens = self.operations.create_objects(
            self.table, gm, "token", [self.values(4), self.values(5)]
        )
        self.assertEqual([self.stored(token) for token in tokens], [None, None])

    def test_api_still_refuses_a_key_without_a_policy(self, _send):
        with self.assertRaises(api.ProtocolError):
            api.update_object(self.table, self.token.pk, {"data": {"nonsense": 1}})


class HostFacingApiTests(TestCase):
    """``api.broadcast_roll``, ``show``, ``people``, ``tables_with_people``
    and ``place_free``: what hosts call besides the source hooks."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.fixture = make_table(seats={"gm": ROLE_GM})
        self.table, self.game = self.fixture.table, self.fixture.game
        self.other = Table.objects.create(game=self.game, name="Second")
        self.elsewhere = make_table().table

    def sent(self, run):
        with (
            mock.patch("taflor_server.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            run()
        return [(call.args[0], call.args[1]) for call in group_send.call_args_list]

    def test_broadcast_roll(self):
        from taflor_server.host import DieFace, RollResult

        foe = SourceRef("fake", "foe", "9")
        token = make_object(self.table, kind="token", hidden=True, source=foe)
        result = RollResult("2d6", [DieFace(6, 4), DieFace(6, 6, True)], 10, ["crit"])
        sent = self.sent(
            lambda: api.broadcast_roll(
                self.table, result, self.fixture["gm"], name="Mira", token=token
            )
        )
        (gm_group, gm), (players_group, players) = sent
        self.assertEqual(
            (gm_group, players_group), (self.table.gm_group, self.table.players_group)
        )
        self.assertEqual(gm["type"], "dice.rolled")
        self.assertEqual((gm["total"], gm["classes"]), (10, ["crit"]))
        self.assertEqual(gm["dice"][1], {"value": 6, "sides": 6, "exploded": True})
        self.assertEqual((gm["token_id"], gm["roller"]), (str(token.pk), "Mira"))
        # The token is hidden: players see the dice, not on whom they fell.
        self.assertEqual(gm["actor"], foe.as_dict())
        self.assertEqual(
            (players["token_id"], players["roller"], players["actor"]),
            (None, None, None),
        )

    def test_broadcast_roll_records_on_request(self):
        from taflor_server.host import DieFace, RollResult

        log = get_host().rolls
        log.records.clear()
        result = RollResult("1d20", [DieFace(20, 17)], 17)
        gm = self.fixture["gm"]
        sent = self.sent(lambda: api.broadcast_roll(self.table, result, gm))
        self.assertEqual(log.records, [], "the host keeps its own record by default")
        sent = self.sent(
            lambda: api.broadcast_roll(self.table, result, gm, record=True)
        )
        (record,) = log.records
        self.assertEqual(record["entry"]["roll_id"], sent[0][1]["roll_id"])
        self.assertEqual(record["entry"]["at"], sent[0][1]["at"])

    def test_broadcast_game_roll_is_one_roll_at_every_table(self):
        from taflor_server.host import DieFace, RollResult

        log = get_host().rolls
        log.records.clear()
        gm = self.fixture["gm"]
        result = RollResult("1d20", [DieFace(20, 17)], 17)
        entry = None

        def roll():
            nonlocal entry
            entry = api.broadcast_game_roll(
                self.game, result, gm, name="Mira", record=True, batch="b1"
            )

        sent = self.sent(roll)
        groups = [group for group, _message in sent]
        self.assertEqual(
            sorted(groups),
            sorted(
                [
                    self.table.gm_group,
                    self.table.players_group,
                    self.other.gm_group,
                    self.other.players_group,
                ]
            ),
        )
        self.assertEqual(
            {message["roll_id"] for _group, message in sent}, {entry["roll_id"]}
        )
        self.assertEqual({message["batch"] for _group, message in sent}, {"b1"})
        self.assertEqual((entry["roller"], entry["total"]), ("Mira", 17))
        self.assertNotIn("hidden", entry)
        # Logged once, not once per table, with the first table by name.
        (record,) = log.records
        self.assertEqual(record["entry"], entry)
        self.assertEqual(record["table_id"], self.other.pk)
        # The history every table's dice log reads shows it once.
        (shown,) = dice.roll_history(self.table, gm)["records"]
        self.assertEqual(shown["roll_id"], entry["roll_id"])

    def test_broadcast_game_roll_keeps_a_hidden_token_from_that_tables_players(self):
        from taflor_server.host import DieFace, RollResult

        foe = SourceRef("fake", "foe", "9")
        hidden = make_object(self.table, kind="token", hidden=True, source=foe)
        shown = make_object(self.other, kind="token", source=foe)
        # On the second table a hidden copy too: the dice land on the visible one.
        make_object(self.other, kind="token", hidden=True, source=foe)
        result = RollResult("1d20", [DieFace(20, 3)], 3)
        entry = None

        def roll():
            nonlocal entry
            entry = api.broadcast_game_roll(
                self.game, result, self.fixture["gm"], name="Wolf", actor=foe
            )

        sent = dict(self.sent(roll))
        gm, players = sent[self.table.gm_group], sent[self.table.players_group]
        self.assertEqual((gm["token_id"], gm["roller"]), (str(hidden.pk), "Wolf"))
        self.assertEqual(
            (players["token_id"], players["roller"], players["actor"]),
            (None, None, None),
        )
        for group in (self.other.gm_group, self.other.players_group):
            self.assertEqual(
                (sent[group]["token_id"], sent[group]["roller"]),
                (str(shown.pk), "Wolf"),
            )
        # Hidden at one table: the log keeps the roller from all players.
        self.assertTrue(entry["hidden"])

    def test_broadcast_game_roll_hidden_at_one_table_and_absent_at_another(self):
        from taflor_server.host import DieFace, RollResult

        foe = SourceRef("fake", "foe", "9")
        make_object(self.table, kind="token", hidden=True, source=foe)
        result = RollResult("1d20", [DieFace(20, 3)], 3)
        entry = {}
        sent = dict(
            self.sent(
                lambda: entry.update(
                    api.broadcast_game_roll(
                        self.game, result, self.fixture["gm"], name="Wolf", actor=foe
                    )
                )
            )
        )
        # The second table has no token of the wolf: its players learn no
        # more than the history tells them.
        players = sent[self.other.players_group]
        self.assertEqual(
            tuple(
                players.get(key)
                for key in ("token_id", "roller", "actor", "color_user_id", "ext")
            ),
            (None, None, None, None, None),
        )
        self.assertEqual(sent[self.other.gm_group]["roller"], "Wolf")
        self.assertTrue(entry["hidden"])
        # Nothing hidden anywhere: the second table's players see the roller.
        self.assertEqual(
            dict(
                self.sent(
                    lambda: api.broadcast_game_roll(
                        self.game,
                        result,
                        name="Mira",
                        actor=SourceRef("fake", "pc", "1"),
                    )
                )
            )[self.other.players_group]["roller"],
            "Mira",
        )

    def test_broadcast_game_roll_lands_on_the_token_the_host_names(self):
        from taflor_server.host import DieFace, RollResult

        foe = SourceRef("fake", "foe", "9")
        wolf_1 = make_object(self.table, kind="token", name="Wolf 1", source=foe)
        wolf_4 = make_object(self.table, kind="token", name="Wolf 4", source=foe)
        hidden_wolf = make_object(self.table, kind="token", hidden=True, source=foe)
        other_wolf = make_object(self.other, kind="token", source=foe)
        bear = make_object(
            self.other, kind="token", source=SourceRef("fake", "foe", "2")
        )
        result = RollResult("1d20", [DieFace(20, 5)], 5)

        def landed(tokens):
            sent = dict(
                self.sent(
                    lambda: api.broadcast_game_roll(
                        self.game, result, name="Wolf", actor=foe, tokens=tokens
                    )
                )
            )
            return {
                group: (message.get("token_id"), message.get("roller"))
                for group, message in sent.items()
            }

        # The named token, with pks as numbers, text or UUIDs.
        for tokens in (
            {self.table.pk: wolf_4.pk},
            {str(self.table.pk): str(wolf_4.pk)},
        ):
            with self.subTest(tokens=tokens):
                shown = landed(tokens)
                self.assertEqual(shown[self.table.players_group][0], str(wolf_4.pk))
                self.assertEqual(shown[self.other.players_group][0], str(other_wolf.pk))
        # Another table's token, another source's or an unknown id: the core's
        # own choice, the visible token first by pk.
        first_visible = min((wolf_1, wolf_4), key=lambda token: str(token.pk))
        for tokens in (
            {self.table.pk: other_wolf.pk},
            {self.other.pk: bear.pk},
            {self.table.pk: uuid.uuid4()},
        ):
            with self.subTest(tokens=tokens):
                shown = landed(tokens)
                self.assertEqual(
                    shown[self.table.players_group][0], str(first_visible.pk)
                )
                self.assertEqual(shown[self.other.players_group][0], str(other_wolf.pk))
        # A hidden named token: that table's players learn nothing, the GMs
        # see where the dice fell. The other table has a visible wolf.
        shown = landed({self.table.pk: hidden_wolf.pk})
        self.assertEqual(shown[self.table.gm_group], (str(hidden_wolf.pk), "Wolf"))
        self.assertEqual(shown[self.table.players_group], (None, None))
        self.assertEqual(shown[self.other.players_group], (str(other_wolf.pk), "Wolf"))

    def test_broadcast_game_roll_to_some_tables(self):
        from taflor_server.host import DieFace, RollResult

        result = RollResult("1d6", [DieFace(6, 2)], 2)
        for tables in (
            [self.other],
            [self.other.pk],
            Table.objects.filter(name="Second"),
        ):
            with self.subTest(tables=tables):
                sent = self.sent(
                    lambda tables=tables: api.broadcast_game_roll(
                        self.game, result, tables=[*tables, self.elsewhere]
                    )
                )
                self.assertEqual(
                    sorted(group for group, _message in sent),
                    sorted([self.other.gm_group, self.other.players_group]),
                )
        game = make_game()
        log = get_host().rolls
        log.records.clear()
        entry = {}
        self.assertEqual(
            self.sent(
                lambda: entry.update(api.broadcast_game_roll(game, result, record=True))
            ),
            [],
        )
        self.assertEqual((entry["total"], log.records), (2, []))

    def test_a_host_logged_roll_on_a_hidden_token_keeps_it_from_players(self):
        # A host that logs a roll itself stores api.roll_log_entry: the history
        # keeps the hidden token's roller and actor from the players, as live.
        from taflor_server import dice
        from taflor_server.host import DieFace, RollResult

        log = get_host().rolls
        log.records.clear()
        gm = self.fixture["gm"]
        ann = make_user("ann")
        get_host().seat(self.table, ann, ROLE_PLAYER)
        foe = SourceRef("fake", "foe", "9")
        token = make_object(self.table, kind="token", hidden=True, source=foe)
        result = RollResult("1d20", [DieFace(20, 17)], 17)
        sent = self.sent(
            lambda: api.broadcast_roll(self.table, result, gm, name="Mira", token=token)
        )
        message = sent[0][1]
        entry = api.roll_log_entry(message, token)
        self.assertEqual(
            (entry["roll_id"], entry["at"], entry["hidden"]),
            (message["roll_id"], message["at"], True),
        )
        log.record(self.game, self.table, gm, foe, result, "all", entry)
        (gm_entry,) = dice.roll_history(self.table, gm)["records"]
        self.assertEqual(
            (gm_entry["roller"], gm_entry["actor"], gm_entry["hidden"]),
            ("Mira", foe.as_dict(), True),
        )
        (player_entry,) = dice.roll_history(self.table, ann)["records"]
        self.assertEqual((player_entry["roller"], player_entry["actor"]), (None, None))
        self.assertNotIn("hidden", player_entry)
        self.assertEqual(player_entry["roll_id"], message["roll_id"])
        # A shown token's roll has no hidden flag.
        shown = make_object(self.table, kind="token", source=foe)
        self.assertNotIn("hidden", api.roll_log_entry(message, shown))

    def test_show_on_every_table_of_the_game(self):
        from taflor_server import protocol

        showcase = {
            "key": "map-1",
            "kind": "map",
            "name": "Map",
            "image_url": "/m.webp",
        }
        sent = self.sent(lambda: api.show(self.game, showcase))
        groups = {group for group, _message in sent}
        self.assertEqual(
            groups,
            {
                self.table.gm_group,
                self.table.players_group,
                self.other.gm_group,
                self.other.players_group,
            },
        )
        self.assertEqual(protocol.get_showcase(self.other), showcase)
        self.assertIsNone(protocol.get_showcase(self.elsewhere))
        # Without a key it gets a new one.
        self.sent(lambda: api.show(self.game, {**showcase, "key": ""}))
        self.assertNotIn(protocol.get_showcase(self.table)["key"], ("", "map-1"))
        self.sent(lambda: api.show(self.game, None))
        self.assertIsNone(protocol.get_showcase(self.table))

    def test_people_and_tables_with_people(self):
        from taflor_server import presence

        self.assertEqual(api.people(self.table), [])
        self.assertEqual(api.tables_with_people(self.game), [])
        gm = self.fixture["gm"]
        presence.join(self.other, "channel-1", presence.entry_for(gm, ROLE_GM))
        presence.join(self.elsewhere, "channel-2", presence.entry_for(gm, ROLE_GM))
        self.assertEqual(api.tables_with_people(self.game), [self.other.pk])
        (person,) = api.people(self.other)
        self.assertEqual((person["user_id"], person["role"]), (gm.pk, ROLE_GM))

    def test_user_at_any_table(self):
        from taflor_server import presence

        gm, ann = self.fixture["gm"], make_user("ann")
        self.assertFalse(api.user_at_any_table(gm, api.tables(self.game)))
        presence.join(self.other, "channel-1", presence.entry_for(gm, ROLE_GM))
        self.assertTrue(api.user_at_any_table(gm, api.tables(self.game)))
        self.assertTrue(api.user_at_any_table(gm.pk, [self.table, self.other]))
        self.assertTrue(api.user_at_any_table(gm, [self.other.pk]))
        self.assertFalse(api.user_at_any_table(gm, [self.table, self.elsewhere]))
        self.assertFalse(api.user_at_any_table(ann, api.tables(self.game)))
        self.assertFalse(api.user_at_any_table(None, [self.other]))
        self.assertFalse(api.user_at_any_table(gm, []))

    def test_broadcast_roll_in_a_batch_for_initiative(self):
        from taflor_server.host import DieFace, RollResult

        gm = self.fixture["gm"]
        result = RollResult("1d20", [DieFace(20, 12)], 12)
        returned = []
        sent = self.sent(
            lambda: returned.append(
                api.broadcast_roll(self.table, result, gm, batch="b2", initiative=True)
            )
        )
        for message in (returned[0], *(message for _group, message in sent)):
            self.assertEqual((message["batch"], message["initiative"]), ("b2", True))
        (_gm, plain), _players = self.sent(
            lambda: api.broadcast_roll(self.table, result, gm)
        )
        self.assertNotIn("batch", plain)
        self.assertNotIn("initiative", plain)
        # A recorded initiative roll says so in its log entry (RollLog.record).
        log = get_host().rolls
        log.records.clear()
        self.sent(
            lambda: api.broadcast_roll(
                self.table, result, gm, initiative=True, record=True
            )
        )
        self.assertIs(log.records[0]["entry"]["initiative"], True)
        log.records.clear()
        self.sent(
            lambda: api.broadcast_game_roll(
                self.game, result, gm, initiative=True, record=True
            )
        )
        self.assertIs(log.records[0]["entry"]["initiative"], True)

    def test_place_free(self):
        make_object(self.table, x=0, y=0, width=200, height=200)
        with transaction.atomic():
            x, y = api.place_free(self.table, 50, 50, 100, 100)
        self.assertFalse(x < 200 and y < 200 and x + 100 > 0 and y + 100 > 0)
        with transaction.atomic():
            self.assertEqual(api.place_free(self.table, 400, 400, 100, 100), (400, 400))


class TablePropsHookTests(TestCase):
    """``TableHost.table_props`` decides which active props a table offers."""

    def setUp(self):
        from taflor_server.models import TableProp

        TableProp.objects.all().delete()
        for identifier in ("candle", "lamp"):
            TableProp.objects.create(
                identifier=identifier, names={"en": identifier}, procedural=identifier
            )
        self.table = make_table().table

    def test_all_active_props_by_default(self):
        from taflor_server import props

        self.assertEqual(
            [prop["identifier"] for prop in props.library(self.table)],
            ["candle", "lamp"],
        )

    def test_the_host_narrows_them(self):
        from taflor_server import props
        from taflor_server.protocol import ProtocolError

        with mock.patch.object(
            type(get_host()),
            "table_props",
            lambda host, table, offered: offered.filter(identifier="lamp"),
            create=True,
        ):
            self.assertEqual(
                [prop["identifier"] for prop in props.library(self.table)], ["lamp"]
            )
            self.assertEqual(list(props.state_props(self.table)), ["lamp"])
            with self.assertRaises(ProtocolError):
                props.available_prop(self.table, "candle")
