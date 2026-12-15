"""``api``'s operations and link helpers (SPEC §9.4), called as a host calls them."""

import shutil
import tempfile
import uuid
from unittest import mock

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from taflor_server import api, protocol
from taflor_server.host import ROLE_GM, ROLE_PLAYER, DefaultHost, SourceRef, get_host
from taflor_server.models import Table, TableObject
from taflor_server.testing.fixtures import (
    make_game,
    make_object,
    make_table,
    make_user,
)
from taflor_server.tests.utils import image_bytes

FAKE_HOST = "taflor_server.testing.fakehost.FakeHost"


class ExportTests(TestCase):
    def test_every_exported_name_exists(self):
        for name in api.__all__:
            with self.subTest(name=name):
                self.assertTrue(hasattr(api, name))

    def test_the_kinds_are_the_models(self):
        kinds = {getattr(api, name) for name in api.__all__ if name.startswith("KIND_")}
        self.assertEqual(kinds, {*TableObject.CORE_KINDS, *TableObject.BUNDLED_KINDS})


class OperationTestCase(TestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=self.media))
        self.fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        self.table, self.game = self.fixture.table, self.fixture.game
        self.gm = self.fixture["gm"]

    def sent(self, run):
        """What ``run`` sends to the table's groups once it commits, and its result."""
        with (
            mock.patch("taflor_server.protocol.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            result = run()
        return result, [call.args[1] for call in group_send.call_args_list]


@override_settings(TABLE_HOST=FAKE_HOST)
class OperationTests(OperationTestCase):
    def test_require_gm(self):
        api.require_gm(self.table, self.gm)
        with self.assertRaises(PermissionDenied):
            api.require_gm(self.table, self.fixture["ann"])

    def test_create_and_update_a_table(self):
        with mock.patch.object(DefaultHost, "table_created") as created:
            table = api.create_table(self.game, "Harbour", self.gm)
        created.assert_called_once_with(table, self.gm)
        self.assertEqual((table.game, table.name), (self.game, "Harbour"))
        with self.assertRaises(ValidationError):
            api.create_table(self.game, "x" * 81)
        with (
            mock.patch("taflor_server.table_settings.group_send") as group_send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            api.update_table(table, {"name": "Dock"})
        table.refresh_from_db()
        self.assertEqual(table.name, "Dock")
        self.assertEqual(group_send.call_args.args[1]["type"], "table.updated")

    def test_create_get_update_and_delete_an_object(self):
        note, messages = self.sent(
            lambda: api.create_object(
                self.table, None, api.KIND_NOTE, {"x": 10, "y": 20, "name": "Hello"}
            )
        )
        self.assertEqual(
            (note.kind, note.name, note.created_by), ("note", "Hello", None)
        )
        self.assertEqual(messages[0]["type"], "object.upserted")
        self.assertEqual(api.get_object(self.table, str(note.pk)), note)
        (moved, carried), messages = self.sent(
            lambda: api.update_object(self.table, note.pk, {"x": 50}, by=self.gm.pk)
        )
        self.assertEqual((moved.x, carried), (50, []))
        self.assertEqual(messages[0]["by"], self.gm.pk)
        _, messages = self.sent(lambda: api.delete_object(self.table, note))
        self.assertEqual(messages[0]["type"], "object.deleted")
        with self.assertRaises(api.ProtocolError):
            api.get_object(self.table, note.pk)

    def test_a_host_hands_a_token_over(self):
        ann = self.fixture["ann"]
        token = api.create_object(self.table, None, api.KIND_TOKEN, {"x": 0, "y": 0})
        (token, _carried), messages = self.sent(
            lambda: api.update_object(self.table, token.pk, {"controlled_by": [ann.pk]})
        )
        self.assertEqual(list(token.controlled_by.all()), [ann])
        self.assertEqual(messages[0]["object"]["controlled_by"], [ann.pk])
        api.update_object(self.table, token.pk, {"controlled_by": []})
        self.assertFalse(token.controlled_by.exists())
        stranger = make_user("stranger")
        with self.assertRaises(api.ProtocolError):
            api.update_object(self.table, token.pk, {"controlled_by": [stranger.pk]})

    def test_deleting_tables_by_queryset_removes_their_files_after_the_commit(self):
        import os

        from django.conf import settings

        image = api.create_file_object(
            self.table, self.gm, image_bytes(), "image/png", 0, 0
        )
        path = os.path.join(settings.MEDIA_ROOT, image.file.name)
        self.assertTrue(os.path.exists(path))
        with self.captureOnCommitCallbacks() as callbacks:
            api.tables(self.game).delete()
            self.assertTrue(os.path.exists(path), "kept until the commit")
        for callback in callbacks:
            callback()
        self.assertFalse(os.path.exists(path))

    def test_the_protocol_checks_what_a_host_writes(self):
        cases = (
            lambda: api.create_object(self.table, None, "nobody:thing", {}),
            lambda: api.create_object(self.table, None, "die", {}),
            lambda: api.create_object(
                self.table, None, api.KIND_NOTE, {"source": {"provider": "x"}}
            ),
            lambda: api.update_object(self.table, uuid.uuid4(), {"x": 1}),
        )
        for case in cases:
            with self.subTest(case=case), self.assertRaises(api.ProtocolError):
                case()
        self.assertFalse(self.table.tableobject_set.exists())

    def test_an_object_of_another_table_is_unknown(self):
        other = make_object(make_table().table, kind=api.KIND_NOTE)
        with self.assertRaises(api.ProtocolError):
            api.get_object(self.table, other.pk)
        with self.assertRaises(api.ProtocolError):
            api.delete_object(self.table, other)
        self.assertTrue(TableObject.objects.filter(pk=other.pk).exists())

        class Library:
            def keep_as(self, *args):
                raise AssertionError("kept another table's object")

        with self.assertRaises(api.ProtocolError):
            api.keep_from_table(self.table, self.gm, Library(), other, "handout", "")

    def test_a_kind_the_table_does_not_offer_is_refused(self):
        from taflor_server.host import get_host

        get_host().capabilities[self.table.pk] = {"core"}
        with self.assertRaises(api.ProtocolError) as refused:
            api.create_object(self.table, None, api.KIND_DIE, {"x": 0, "y": 0})
        self.assertEqual(refused.exception.code, "capability.missing")
        self.assertFalse(self.table.tableobject_set.exists())
        api.create_object(self.table, None, api.KIND_NOTE, {"x": 0, "y": 0})

    def test_a_die_is_set_and_rolled(self):
        die = api.create_object(self.table, self.gm, api.KIND_DIE, {"x": 0, "y": 0})
        die, messages = self.sent(lambda: api.change_die(self.table, die.pk, 3))
        self.assertEqual(die.data["value"], 3)
        self.assertEqual(messages[0]["die"], {"action": "set", "value": 3})
        die, messages = self.sent(
            lambda: api.change_die(self.table, die.pk, roll=True, by=self.gm.pk)
        )
        self.assertEqual(messages[0]["die"]["action"], "roll")
        self.assertEqual(messages[0]["by"], self.gm.pk)

    def test_files_battlemaps_and_fog(self):
        image = api.create_file_object(
            self.table, self.gm, image_bytes((40, 20)), "image/png", 0, 0, name="Bay"
        )
        self.assertEqual((image.kind, image.name), (api.KIND_IMAGE, "Bay"))
        battlemap = api.create_file_object(
            self.table,
            self.gm,
            image_bytes((40, 20)),
            "image/png",
            0,
            0,
            kind=api.KIND_MAP,
            hidden=True,
            fields={"data": {"fog": {"enabled": True}}},
        )
        self.assertEqual(
            (battlemap.kind, battlemap.layer, battlemap.hidden),
            (api.KIND_MAP, TableObject.LAYER_MAP, True),
        )
        battlemap.fog_explored = b"\x01"
        battlemap.save(update_fields=["fog_explored"])
        self.assertEqual(api.reset_fog(self.table, battlemap).fog_explored, b"")
        plain = api.remove_battlemap(self.table, battlemap)
        self.assertEqual(plain.layer, TableObject.LAYER_OBJECTS)
        with self.assertRaises(api.UploadError):
            api.create_file_object(self.table, self.gm, b"no png", "image/png", 0, 0)
        self.assertGreater(api.max_upload_bytes(), 0)

    def test_keep_from_table(self):
        image = api.create_file_object(
            self.table, self.gm, image_bytes(), "image/png", 0, 0
        )

        class Library:
            id = "handouts"

            def keep_as(self, table, user, obj, kind, name):
                return {"kind": kind, "name": name} if kind == "handout" else None

        kept, messages = self.sent(
            lambda: api.keep_from_table(
                self.table, self.gm, Library(), image, "handout", "Map"
            )
        )
        self.assertEqual(kept, {"kind": "handout", "name": "Map"})
        self.assertEqual(messages[0]["type"], "object.upserted")
        with self.assertRaises(api.ProtocolError):
            api.keep_from_table(self.table, self.gm, Library(), image, "pin", "")


@override_settings(TABLE_HOST=FAKE_HOST)
class CreateObjectsTests(OperationTestCase):
    """``api.create_objects``: many objects in one go, as ``create_object``
    checks each of them."""

    def setUp(self):
        super().setUp()
        self.host = get_host()
        self.ann = self.fixture["ann"]

    def foes(self, count, **fields):
        return [
            {
                "kind": api.KIND_TOKEN,
                "source": self.host.provider.add(
                    self.game, "foe", f"Wolf {i}"
                ).as_dict(),
                "x": i * 60,
                "y": 0,
                "controlled_by": [self.ann.pk],
                "data": {"protection_used": 1},
                **fields,
            }
            for i in range(count)
        ]

    def test_the_queries_do_not_grow_with_the_number_of_objects(self):
        one = self.foes(1, hidden=True)
        twenty = self.foes(20, hidden=True)
        with (
            mock.patch("taflor_server.protocol.group_send"),
            self.captureOnCommitCallbacks(execute=True),
            CaptureQueriesContext(connection) as queries,
        ):
            api.create_objects(self.table, one)
        with (
            mock.patch("taflor_server.protocol.group_send"),
            self.captureOnCommitCallbacks(execute=True),
            self.assertNumQueries(len(queries)),
        ):
            created = api.create_objects(self.table, twenty)
        self.assertEqual(len(created), 20)
        self.assertEqual(
            TableObject.objects.filter(
                table=self.table, controlled_by=self.ann
            ).count(),
            21,
        )

    def test_each_spec_is_checked_and_a_failure_leaves_nothing(self):
        before = TableObject.objects.count()
        cases = (
            # Cleaning: a data key without a policy.
            ({"kind": api.KIND_NOTE, "x": 0, "y": 0, "data": {"nonsense": 1}}, None),
            # Cleaning: a controller who isn't at the table.
            ({"kind": api.KIND_NOTE, "x": 0, "y": 0, "controlled_by": [10**9]}, None),
            # Completing, under the fog lock: a source the host doesn't know.
            (
                {
                    "kind": api.KIND_TOKEN,
                    "x": 0,
                    "y": 0,
                    "source": {"provider": "fake", "kind": "foe", "id": "nobody"},
                },
                None,
            ),
            ({"x": 0, "y": 0}, protocol.KIND_UNAVAILABLE),
        )
        for bad, code in cases:
            with self.subTest(bad=bad):
                specs = [*self.foes(2), bad, *self.foes(1)]
                with (
                    mock.patch("taflor_server.protocol.group_send") as group_send,
                    self.captureOnCommitCallbacks(execute=True),
                    self.assertRaises(api.ProtocolError) as raised,
                ):
                    api.create_objects(self.table, specs)
                self.assertEqual(raised.exception.index, 2)
                if code is not None:
                    self.assertEqual(raised.exception.code, code)
                self.assertEqual(TableObject.objects.count(), before)
                group_send.assert_not_called()
        # A kind the table doesn't offer, as create_object refuses it.
        self.host.capabilities[self.table.pk] = {"core"}
        self.addCleanup(self.host.capabilities.pop, self.table.pk, None)
        with self.assertRaises(api.ProtocolError) as raised:
            api.create_objects(
                self.table, [*self.foes(1), {"kind": api.KIND_DIE, "x": 0, "y": 0}]
            )
        self.assertEqual(raised.exception.index, 1)
        self.assertEqual(TableObject.objects.count(), before)
        self.assertEqual(api.create_objects(self.table, []), [])
        # A spec that isn't a mapping is a bad spec like the others.
        for bad in (None, ["kind", "token"], "token"):
            with (
                self.subTest(bad=bad),
                self.assertRaises(api.ProtocolError) as raised,
            ):
                api.create_objects(self.table, [*self.foes(1), bad])
            self.assertEqual(raised.exception.index, 1)
        self.assertEqual(TableObject.objects.count(), before)

    def test_what_clients_get(self):
        specs = [
            *self.foes(1),
            *self.foes(1, hidden=True),
            {"kind": api.KIND_NOTE, "x": 0, "y": 0, "name": "Clue", "hidden": True},
        ]
        with mock.patch("taflor_server.protocol.group_send") as group_send:
            with self.captureOnCommitCallbacks() as callbacks:
                created = api.create_objects(self.table, specs, user=self.gm)
            self.assertEqual(len(callbacks), 1, "one broadcast for the batch")
            group_send.assert_not_called()
            for callback in callbacks:
                callback()
        sent = [(call.args[0], call.args[1]) for call in group_send.call_args_list]
        gm = [message for group, message in sent if group == self.table.gm_group]
        players = [
            message for group, message in sent if group == self.table.players_group
        ]
        # Every object to the GM in the order of the specs, the visible one to
        # the players, and nothing about the hidden ones.
        self.assertEqual(
            [(m["type"], m["object"]["id"]) for m in gm],
            [("object.upserted", str(obj.pk)) for obj in created],
        )
        self.assertEqual(
            [(m["type"], m["object"]["id"]) for m in players],
            [("object.upserted", str(created[0].pk))],
        )
        first, second, note = (m["object"] for m in gm)
        self.assertLess(first["z"], second["z"])
        self.assertLess(second["z"], note["z"])
        self.assertEqual(first["controlled_by"], [self.ann.pk])
        self.assertEqual(first["data"]["protection_used"], 1)
        self.assertEqual(note["name"], "Clue")
        self.assertEqual(created[2].created_by, self.gm)

    def test_a_client_shaped_file_object_keeps_to_the_data_policies(self):
        from taflor_server import operations

        content = image_bytes()
        with self.assertRaises(api.ProtocolError):
            operations.create_file_object(
                self.table,
                self.gm,
                content,
                "image/png",
                0,
                0,
                fields={"data": {"nonsense": 1}},
            )
        self.assertFalse(TableObject.objects.filter(kind=api.KIND_IMAGE).exists())
        image = operations.create_file_object(
            self.table,
            self.gm,
            content,
            "image/png",
            0,
            0,
            fields={"data": {"imageFrame": None}},
        )
        self.assertIn("imageFrame", image.data)
        # The host's own call through api writes its own keys, as in 0.6.0.
        image = api.create_file_object(
            self.table,
            self.gm,
            content,
            "image/png",
            0,
            0,
            fields={"data": {"handout": True}},
        )
        self.assertTrue(image.data["handout"])


class LinkTests(TestCase):
    """What a host's link tables and signals use instead of the models."""

    def test_create_game(self):
        game = api.create_game("harbour-campaign", "Harbour", system="phasesix")
        self.assertEqual(
            (game.key, game.name, game.system),
            ("harbour-campaign", "Harbour", "phasesix"),
        )
        self.assertEqual(api.GAME_NAME_MAX_LENGTH, 128)
        api.create_game("long-name", "x" * api.GAME_NAME_MAX_LENGTH)
        with self.assertRaises(ValidationError):
            api.create_game("too-long", "x" * (api.GAME_NAME_MAX_LENGTH + 1))
        # A key taken between the check and the save (a concurrent request).
        with (
            mock.patch.object(type(game), "full_clean"),
            self.assertRaises(ValidationError),
        ):
            api.create_game("harbour-campaign", "Again")
        for key, system in (
            ("harbour-campaign", ""),
            ("no spaces", ""),
            ("ok", "Bad!"),
        ):
            with (
                self.subTest(key=key, system=system),
                self.assertRaises(ValidationError),
            ):
                api.create_game(key, "x", system=system)

    def test_objects_with_sources(self):
        first, second = make_game(), make_game()
        a = make_table(game=first).table
        b = make_table(game=first).table
        c = make_table(game=second).table

        def linked(table, provider, kind, id):
            return make_object(
                table, kind="token", source=SourceRef(provider, kind, id).as_dict()
            )

        wolf_a = linked(a, "lore", "foe", "1")
        wolf_b = linked(b, "lore", "foe", "1")
        bear_c = linked(c, "lore", "foe", "2")
        pet_a = linked(a, "lore", "pet", "1")
        hero_a = linked(a, "chars", "foe", "1")
        make_object(a, kind="token")

        def found(*args, **kwargs):
            return set(api.objects_with_sources(*args, **kwargs))

        self.assertEqual(found("lore"), {wolf_a, wolf_b, bear_c, pet_a})
        self.assertEqual(found("lore", "foe"), {wolf_a, wolf_b, bear_c})
        self.assertEqual(found("lore", "foe", ["1", "2"]), {wolf_a, wolf_b, bear_c})
        self.assertEqual(found("lore", "foe", iter(["2", "9"])), {bear_c})
        self.assertEqual(found("lore", None, {"1"}), {wolf_a, wolf_b, pet_a})
        self.assertEqual(found("chars"), {hero_a})
        self.assertEqual(found("lore", "foe", []), set())
        self.assertEqual(found("lore", None, ()), set())
        for games in (first, [first], [first.pk], api.tables(first).values("game")):
            with self.subTest(games=games):
                self.assertEqual(found("lore", "foe", games=games), {wolf_a, wolf_b})
        for tables in (b, [b], [b.pk], api.tables(first).filter(pk=b.pk)):
            with self.subTest(tables=tables):
                self.assertEqual(found("lore", "foe", ["1"], tables=tables), {wolf_b})
        self.assertEqual(
            found("lore", "foe", ["1", "2"], tables=[b, c]), {wolf_b, bear_c}
        )
        self.assertEqual(found("lore", "foe", tables=api.tables(second)), {bear_c})
        self.assertEqual(
            found("lore", "foe", ["1", "2"], games=second, tables=[a, c]), {bear_c}
        )
        with self.assertRaises(TypeError):
            api.objects_with_sources("lore", "foe", "12")

    def test_update_game(self):
        game = api.create_game("harbour", "Harbour")
        before = game.modified_at
        self.assertIs(api.update_game(game, name="Harbour nights"), game)
        api.update_game(game, public_view=True)
        game.refresh_from_db()
        self.assertEqual((game.name, game.public_view), ("Harbour nights", True))
        self.assertGreater(game.modified_at, before)
        api.update_game(game)
        with self.assertRaises(ValidationError):
            api.update_game(game, name="x" * (api.GAME_NAME_MAX_LENGTH + 1))
        with self.assertRaises(ValidationError):
            api.update_game(game, name="")
        self.assertEqual(game.name, "Harbour nights")
        game.refresh_from_db()
        self.assertEqual(game.name, "Harbour nights")

    def test_tables(self):
        game, other = make_game(), make_game()
        second = Table.objects.create(game=game, name="B")
        first = Table.objects.create(game=game, name="A")
        elsewhere = Table.objects.create(game=other, name="C")
        self.assertEqual(list(api.tables(game)), [first, second])
        self.assertEqual(
            list(api.tables([game.pk, other.pk])), [first, second, elsewhere]
        )
        self.assertEqual(
            list(api.tables(type(game).objects.filter(pk=other.pk))), [elsewhere]
        )

    def test_sources(self):
        ref = SourceRef("fake", "character", "7")
        table, other = make_table().table, make_table().table
        token = make_object(table, kind=api.KIND_TOKEN, source=ref)
        far = make_object(other, kind=api.KIND_TOKEN, source=ref)
        note = make_object(table, kind=api.KIND_NOTE)
        self.assertEqual(api.source_of(token), ref)
        self.assertIsNone(api.source_of(note))
        self.assertEqual(set(api.objects_with_source(ref)), {token, far})
        self.assertEqual(list(api.objects_with_source(ref, table)), [token])
        self.assertFalse(api.objects_with_source(SourceRef("fake", "character", "8")))


@override_settings(TABLE_HOST=FAKE_HOST)
class DeletionSignalTests(OperationTestCase):
    def test_a_host_hears_deletions_by_label(self):
        from django.db.models.signals import post_delete

        deleted = []

        def heard(sender, instance, **kwargs):
            deleted.append((sender._meta.label, instance.pk))

        post_delete.connect(heard, sender="table.TableObject")
        post_delete.connect(heard, sender="table.Table")
        self.addCleanup(post_delete.disconnect, heard, sender="table.TableObject")
        self.addCleanup(post_delete.disconnect, heard, sender="table.Table")
        note = api.create_object(self.table, None, api.KIND_NOTE, {"x": 0, "y": 0})
        other = api.create_object(self.table, None, api.KIND_NOTE, {"x": 9, "y": 9})
        api.delete_object(self.table, note)
        self.assertEqual(deleted, [("table.TableObject", note.pk)])
        table_pk = self.table.pk
        self.table.delete()
        self.assertEqual(
            deleted[1:], [("table.TableObject", other.pk), ("table.Table", table_pk)]
        )


class RepointTests(TestCase):
    def setUp(self):
        self.old = SourceRef("fake", "character", "1")
        self.new = SourceRef("fake", "character", "2")
        self.table, self.other = make_table().table, make_table().table
        self.here = make_object(
            self.table, kind=api.KIND_TOKEN, source=self.old, data={"health": 3}
        )
        self.there = make_object(self.other, kind=api.KIND_TOKEN, source=self.old)
        self.unrelated = make_object(
            self.table, kind=api.KIND_TOKEN, source=SourceRef("fake", "foe", "1")
        )

    def repoint(self, *args, **kwargs):
        with (
            mock.patch.object(api, "_broadcast_upserted") as broadcast,
            self.captureOnCommitCallbacks(execute=True),
        ):
            changed = api.repoint_sources(*args, **kwargs)
        return changed, [call.args[0] for call in broadcast.call_args_list]

    def test_tokens_follow_the_mapping(self):
        changed, sent = self.repoint({self.old: self.new})
        self.assertEqual(set(changed), {self.here, self.there})
        self.assertEqual(set(sent), {self.here, self.there})
        for token in (self.here, self.there):
            token.refresh_from_db()
            self.assertEqual(api.source_of(token), self.new)
        self.assertEqual(self.here.data, {"health": 3}, "the data stay")
        self.unrelated.refresh_from_db()
        self.assertEqual(api.source_of(self.unrelated).kind, "foe")

    def test_only_on_the_tables_given(self):
        changed, _sent = self.repoint({self.old: self.new}, tables=[self.other.pk])
        self.assertEqual(changed, [self.there])
        self.here.refresh_from_db()
        self.assertEqual(api.source_of(self.here), self.old)
        changed, _sent = self.repoint(
            {self.old: self.new}, tables=api.tables(self.table.game)
        )
        self.assertEqual(changed, [self.here])

    def test_none_unlinks_and_nothing_to_do_changes_nothing(self):
        self.assertEqual(self.repoint({}), ([], []))
        self.assertEqual(self.repoint({self.old: self.old}), ([], []))
        changed, _sent = self.repoint({self.old: None})
        self.assertEqual(len(changed), 2)
        self.here.refresh_from_db()
        self.assertIsNone(api.source_of(self.here))
        self.assertEqual(self.here.data, {"health": 3})


@override_settings(TABLE_HOST=FAKE_HOST)
class PageConfigTests(OperationTestCase):
    def request(self, user=None):
        from django.contrib.auth.models import AnonymousUser
        from django.test import RequestFactory

        request = RequestFactory().get("/preview/")
        request.user = user or AnonymousUser()
        return request

    def test_offline_config(self):
        from taflor_server import bundled

        config = api.offline_config(
            None, skin="skin-x:night", labels={"status.offline": "Sandbox"}
        )
        self.assertEqual(config["theme"], {"skin": "skin-x:night"})
        self.assertEqual(config["labels"]["status.offline"], "Sandbox")
        self.assertIn("map.title", config["labels"])
        self.assertEqual(config["plugins"], bundled.page_entries())
        self.assertEqual(config["host_id"], "fake")
        self.assertEqual(
            config["dice_prefs"]["skin"], api.offline_config()["dice_prefs"]["skin"]
        )
        self.assertEqual(api.offline_config(self.gm)["theme"], {"skin": ""})
        for key in ("props", "prefs", "max_upload_mb", "debug"):
            self.assertIn(key, config)

    def test_note_html(self):
        """The html of a note in an offline config, as the table's messages
        send it: the same as the shaped object's."""
        text = "**Tide** at dusk\nsee [the chart](https://example.org/chart) <script>x</script>"
        note = make_object(self.table, kind=api.KIND_NOTE, data={"text": text})
        html = api.note_html(text)
        self.assertEqual(html, note.as_dict()["html"])
        self.assertIn("<strong>Tide</strong>", html)
        self.assertIn("<br", html)
        self.assertIn('target="_blank" rel="noopener noreferrer"', html)
        self.assertNotIn("<script", html)
        for empty in ("", "  ", None, 3):
            self.assertEqual(api.note_html(empty), "")

    def test_preview_config(self):
        from taflor_server.host import get_host

        hidden = make_object(self.table, kind=api.KIND_NOTE, hidden=True)
        gminfo = make_object(self.table, kind=api.KIND_GMINFO)
        get_host().pages[self.table.pk] = {"host": {"theme": {"skin": "skin-x:dawn"}}}
        config = api.preview_config(self.request(), self.table, portrait_url="/p/{id}/")
        self.assertEqual(config["table"], self.table.as_dict())
        self.assertEqual(
            {obj["id"] for obj in config["objects"]}, {str(hidden.pk), str(gminfo.pk)}
        )
        self.assertEqual(
            config["me"], {"user_id": None, "is_gm": False, "role": "preview"}
        )
        self.assertEqual(config["gm_user_ids"], [self.gm.pk])
        self.assertEqual(config["theme"], {"skin": "skin-x:dawn"})
        self.assertEqual(config["portrait_url"], "/p/{id}/")
        self.assertEqual(config["saved_views"], [])
        self.assertIn("frames", config["looks"])
        self.assertIn("dice", config["capabilities"])
        self.assertIsInstance(config["props"], list)
        staff = make_user("staff")
        get_host().seat(self.table, staff, ROLE_GM)
        looks = api.preview_config(self.request(), self.table, skin="")["looks"]
        self.assertIn(str(self.fixture["ann"].pk), {str(k) for k in looks["frames"]})
        self.assertNotIn(str(staff.pk), {str(k) for k in looks["frames"]})
        # The host's own skin wins over the table page's.
        config = api.preview_config(self.request(self.gm), self.table, skin="")
        self.assertEqual(config["theme"], {"skin": ""})
