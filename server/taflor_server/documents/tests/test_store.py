"""The document store's rules (SPEC §5.5): validation, limits, revisions, access, shaping,
quotas, embedded documents and the listeners."""

import time
from unittest import mock

from django.test import override_settings

from taflor_server.documents import access, schemas, store
from taflor_server.documents.errors import DOC_CONFLICT, DOC_FORBIDDEN, DOC_INVALID
from taflor_server.documents.tests.helpers import (
    CHARACTER,
    GM,
    OPEN,
    PBTA,
    PLAYER,
    VIEWER,
    DocumentTestCase,
    character,
    write_plugin,
)
from taflor_server.models import Document, DocumentAccess, Game
from taflor_server.protocol import OBJECT_UNKNOWN, PAYLOAD_TOO_LARGE
from taflor_server.testing.fixtures import make_user

DENIED = "denied"


class CreateTest(DocumentTestCase):
    def test_gm_creates_at_the_systems_schema_version(self):
        document = self.create()
        self.assertEqual(
            (document.revision, document.schema_version, document.owner_id),
            (1, 1, None),
        )
        self.assertEqual(document.size, store.size_of("Rook", character()))

    def test_schema_refusal_names_a_json_pointer(self):
        error = self.assertRefused(
            DOC_INVALID, self.create, data=character(stats={"cool": 9})
        )
        self.assertEqual(error.fields["path"], "/data/stats/cool")
        error = self.assertRefused(
            DOC_INVALID, self.create, data=character(tags=["a", 3])
        )
        self.assertEqual(error.fields["path"], "/data/tags/1")

    def test_name_and_data_shape(self):
        self.assertRefused(DOC_INVALID, self.create, name="")
        self.assertRefused(DOC_INVALID, self.create, name="x" * 201)
        self.assertRefused(DOC_INVALID, self.create, data=[1])

    def test_size_and_depth_limits(self):
        self.assertRefused(
            PAYLOAD_TOO_LARGE, self.create, data=character(notes="x" * (256 * 1024))
        )
        deep = {}
        node = deep
        for _ in range(40):
            node["a"] = {}
            node = node["a"]
        self.assertRefused(PAYLOAD_TOO_LARGE, self.create, data=character(notes=deep))
        self.assertFalse(Document.objects.exists())

    def test_unsafe_integer_is_refused(self):
        self.assertRefused(
            DOC_INVALID,
            self.create,
            type="actor",
            subtype="npc",
            data={"hp": 2**60},
        )

    def test_a_system_not_in_the_lock_gets_no_writes(self):
        error = self.assertRefused(DOC_INVALID, self.create, game=self.other_game)
        self.assertIn("pbta", str(error))
        self.locks[self.game.pk] = self.lock_with("clocks")
        self.assertRefused(DOC_INVALID, self.create)

    def test_only_the_games_system_declares_types(self):
        Game.objects.filter(pk=self.game.pk).update(system="other")
        self.assertRefused(DOC_INVALID, self.create)
        # Its plugin state still works: the plugin is on in the game.
        store.create(
            self.game,
            self.gm,
            GM,
            system="pbta",
            type="plugin-state",
            subtype="notes",
            name="Notes",
            data={},
        )
        self.assertRefused(
            DOC_INVALID,
            store.create,
            self.game,
            self.gm,
            GM,
            system="clocks",
            type="actor",
            subtype="character",
            name="x",
            data={},
        )

    def test_undeclared_type_is_refused(self):
        self.assertRefused(DOC_INVALID, self.create, subtype="")
        self.assertRefused(DOC_INVALID, self.create, type="journal")

    def test_unusable_schema_is_refused_with_its_reason(self):
        (self.folders["pbta"] / "schemas/move.json").write_text(
            '{"type": "object", "$ref": "https://example.com/x"}'
        )
        with self.assertLogs("taflor_server.documents.schemas", "WARNING"):
            error = self.assertRefused(
                DOC_INVALID, self.create, type="item", subtype="move", data={}
            )
        self.assertIn("unusable", str(error))

    def test_players_create_player_creatable_types_and_own_them(self):
        document = self.create(self.alice, PLAYER)
        self.assertEqual(document.owner_id, self.alice.pk)
        self.assertEqual(document.default_access, access.NONE)
        self.assertRefused(
            DOC_FORBIDDEN, self.create, self.alice, PLAYER, subtype="npc", data={}
        )
        self.assertRefused("role.viewer", self.create, self.viewer, VIEWER)
        self.assertRefused("role.denied", self.create, self.bob, DENIED)

    def test_a_player_sets_no_owner_or_access(self):
        self.assertRefused(
            DOC_FORBIDDEN, self.create, self.alice, PLAYER, owner=self.bob.pk
        )
        self.assertRefused(
            DOC_FORBIDDEN, self.create, self.alice, PLAYER, default_access=2
        )
        self.assertRefused(DOC_FORBIDDEN, self.create, self.alice, PLAYER, owner=None)

    def test_gm_gives_owner_and_default_access(self):
        document = self.create(owner=self.alice.pk, default_access=access.LIMITED)
        self.assertEqual(
            (document.owner_id, document.default_access), (self.alice.pk, 1)
        )

    def test_plugin_state_per_user_and_per_game(self):
        mine = store.create(
            self.game,
            self.alice,
            PLAYER,
            system="clocks",
            type="plugin-state",
            subtype="clock",
            name="Mine",
            data={},
        )
        self.assertEqual((mine.owner_id, mine.schema_version), (self.alice.pk, 3))
        self.assertEqual(access.level(mine, self.bob, PLAYER), access.NONE)
        shared = store.create(
            self.game,
            self.gm,
            GM,
            system="clocks",
            type="plugin-state",
            subtype="clock",
            name="Shared",
            data={},
        )
        self.assertEqual((shared.owner_id, shared.default_access), (None, 2))
        self.assertEqual(access.level(shared, self.bob, PLAYER), access.OBSERVER)

    def test_plugin_state_only_for_a_plugin_the_game_has_on(self):
        self.locks[self.game.pk] = self.lock_with("pbta")
        self.assertRefused(
            DOC_INVALID,
            store.create,
            self.game,
            self.alice,
            PLAYER,
            system="clocks",
            type="plugin-state",
            subtype="clock",
            name="Mine",
            data={},
        )


class FreshGameTest(DocumentTestCase):
    """A write resolves the type from the game as it is under its row lock, not from the
    caller's object: a write that waited for M3-5's runner sees the new version."""

    def setUp(self):
        super().setUp()
        moved = {
            **PBTA,
            "version": "1.1.0",
            "types": {
                **PBTA["types"],
                "actor": {
                    **PBTA["types"]["actor"],
                    "character": {
                        **PBTA["types"]["actor"]["character"],
                        "schemaVersion": 2,
                    },
                },
            },
        }
        self.manifests["pbta-1.1"] = moved
        self.folders["pbta-1.1"] = write_plugin(
            self.root,
            moved,
            {"schemas/character.json": CHARACTER, "schemas/open.json": OPEN},
        )
        self.named_locks["moved"] = self.lock_with("pbta-1.1", "clocks")
        self.stale = Game.objects.get(pk=self.game.pk)

    def move_game(self, **fields):
        """What M3-5's runner does while a write waits for the game's row."""
        Game.objects.filter(pk=self.game.pk).update(**fields)

    def test_a_create_takes_the_version_of_the_game_under_its_lock(self):
        document = self.create(game=self.stale)
        self.assertEqual(document.schema_version, 1)
        self.move_game(settings={"test-lock": "moved"})
        document = self.create(game=self.stale)
        self.assertEqual(document.schema_version, 2)

    def test_an_update_sees_the_moved_version(self):
        document = self.create(game=self.stale)
        self.move_game(settings={"test-lock": "moved"})
        error = self.assertRefused(
            DOC_INVALID,
            store.update,
            self.stale,
            self.gm,
            GM,
            document.pk,
            base=1,
            operations=[{"op": "replace", "path": "/data/harm", "value": 1}],
        )
        self.assertIn("migration", str(error))

    def test_a_create_sees_the_games_system_under_its_lock(self):
        self.move_game(system="other")
        self.assertRefused(DOC_INVALID, self.create, game=self.stale)


class UpdateTest(DocumentTestCase):
    def setUp(self):
        super().setUp()
        self.document = self.create(self.alice, PLAYER)

    def update(self, operations, user=None, role=PLAYER, base=1):
        return store.update(
            self.game,
            user or self.alice,
            role,
            self.document.pk,
            base=base,
            operations=operations,
        )

    def test_patch_changes_name_and_data(self):
        document = self.update(
            [
                {"op": "replace", "path": "/name", "value": "Rook II"},
                {"op": "replace", "path": "/data/harm", "value": 2},
                {"op": "add", "path": "/data/tags", "value": ["scarred"]},
            ]
        )
        document.refresh_from_db()
        self.assertEqual(document.revision, 2)
        self.assertEqual((document.name, document.data["harm"]), ("Rook II", 2))
        self.assertEqual(document.size, store.size_of(document.name, document.data))

    def test_stale_base_is_a_conflict_with_the_current_revision(self):
        self.update([{"op": "replace", "path": "/data/harm", "value": 1}])
        error = self.assertRefused(
            DOC_CONFLICT,
            self.update,
            [{"op": "replace", "path": "/data/harm", "value": 2}],
        )
        self.assertEqual(error.fields["revision"], 2)

    def test_patch_result_is_validated(self):
        error = self.assertRefused(
            DOC_INVALID,
            self.update,
            [{"op": "replace", "path": "/data/harm", "value": 7}],
        )
        self.assertEqual(error.fields["path"], "/data/harm")
        self.assertRefused(
            DOC_INVALID, self.update, [{"op": "remove", "path": "/name"}]
        )
        self.assertRefused(
            DOC_INVALID,
            self.update,
            [{"op": "add", "path": "/owner", "value": self.alice.pk}],
        )
        self.assertRefused(
            DOC_INVALID, self.update, [{"op": "remove", "path": "/data"}]
        )
        self.document.refresh_from_db()
        self.assertEqual(self.document.revision, 1)

    def test_owner_and_access_are_out_of_a_patchs_reach(self):
        for path in ("/owner", "/default_access", "/access", "/system", "/revision"):
            self.assertRefused(
                DOC_INVALID,
                self.update,
                [{"op": "add", "path": path, "value": 3}],
            )
        self.document.refresh_from_db()
        self.assertEqual(
            (self.document.owner_id, self.document.default_access), (self.alice.pk, 0)
        )

    def test_ten_thousand_operations_are_refused(self):
        error = self.assertRefused(
            DOC_INVALID,
            self.update,
            [{"op": "test", "path": "/name", "value": "Rook"}] * 10_000,
        )
        self.assertNotIn("path", error.fields)
        # The protocol's jsonPatch has maxItems 100.
        test = {"op": "test", "path": "/name", "value": "Rook"}
        self.assertRefused(DOC_INVALID, self.update, [test] * 101)
        self.assertEqual(self.update([test] * 100).revision, 2)

    def test_a_patch_stays_on_name_and_below_data(self):
        for operation in (
            {"op": "add", "path": "/name", "value": "x"},
            {"op": "remove", "path": "/name"},
            {"op": "copy", "from": "/name", "path": "/data/notes"},
            {"op": "move", "from": "/data/notes", "path": "/name"},
            {"op": "replace", "path": "/data", "value": {}},
            {"op": "test", "path": "", "value": {}},
            {"op": "add", "path": "/owner", "value": 1},
        ):
            with self.subTest(operation=operation):
                error = self.assertRefused(DOC_INVALID, self.update, [operation])
                self.assertIn(error.fields["path"], ("/name", "/data", "", "/owner"))
        self.update([{"op": "test", "path": "/name", "value": "Rook"}])

    def test_the_whole_data_may_be_replaced_but_stays(self):
        document = self.update(
            [{"op": "replace", "path": "/data", "value": character(harm=3)}]
        )
        self.assertEqual(document.data["harm"], 3)
        for operation in (
            {"op": "remove", "path": "/data"},
            {"op": "move", "from": "/data", "path": "/data/x"},
            {"op": "replace", "path": "/data", "value": [1]},
        ):
            with self.subTest(operation=operation):
                self.assertRefused(DOC_INVALID, self.update, [operation], base=2)

    def test_a_doubling_patch_is_refused_before_it_grows(self):
        npc = self.create(subtype="npc", name="Long", data={"s": "x" * 250_000})
        operations = [
            {"op": "add", "path": "/data/l", "value": []},
            {"op": "copy", "from": "/data/s", "path": "/data/l/-"},
        ] + [{"op": "copy", "from": "/data/l", "path": "/data/l/-"}] * 15
        started = time.perf_counter()
        self.assertRefused(
            PAYLOAD_TOO_LARGE,
            store.update,
            self.game,
            self.gm,
            GM,
            npc.pk,
            base=1,
            operations=operations,
        )
        self.assertLess(time.perf_counter() - started, 1.0)
        # A thousand references to the string, as the protocol's old cap allowed, too.
        self.assertRefused(
            PAYLOAD_TOO_LARGE,
            store.update,
            self.game,
            self.gm,
            GM,
            npc.pk,
            base=1,
            operations=[
                {"op": "copy", "from": "/data/s", "path": f"/data/c{i}"}
                for i in range(100)
            ],
        )

    def test_numbers_json_cant_hold_are_refused(self):
        for value in (float("nan"), float("inf"), -float("inf"), 2**60):
            with self.subTest(value=value):
                error = self.assertRefused(
                    DOC_INVALID,
                    self.update,
                    [{"op": "add", "path": "/data/tags", "value": ["a", value]}],
                )
                self.assertEqual(error.fields["path"], "/data/tags/1")
        error = self.assertRefused(
            DOC_INVALID, self.create, subtype="npc", data={"x": {"y": float("nan")}}
        )
        self.assertEqual(error.fields["path"], "/data/x/y")

    def test_a_failing_operation_names_its_path(self):
        error = self.assertRefused(
            DOC_INVALID,
            self.update,
            [
                {"op": "replace", "path": "/data/harm", "value": 1},
                {"op": "test", "path": "/data/stats/cool", "value": 3},
            ],
        )
        self.assertEqual(error.fields["path"], "/data/stats/cool")

    def test_move_into_own_child_is_refused(self):
        error = self.assertRefused(
            DOC_INVALID,
            self.update,
            [{"op": "move", "from": "/data/stats", "path": "/data/stats/inner"}],
        )
        self.assertEqual(error.fields["path"], "/data/stats/inner")

    def test_a_test_from_a_reader_who_may_not_write_is_refused_first(self):
        DocumentAccess.objects.create(
            document=self.document, user=self.bob, level=access.OBSERVER
        )
        with mock.patch.object(store.patch, "apply") as apply:
            self.assertRefused(
                DOC_FORBIDDEN,
                self.update,
                [{"op": "test", "path": "/data/harm", "value": 0}],
                self.bob,
            )
            # Stale base and a patch that would fail answer the same: no oracle.
            self.assertRefused(
                DOC_FORBIDDEN,
                self.update,
                [{"op": "test", "path": "/data/harm", "value": 5}],
                self.bob,
                PLAYER,
                99,
            )
            self.assertRefused(
                "role.viewer",
                self.update,
                [{"op": "test", "path": "/data/harm", "value": 0}],
                self.viewer,
                VIEWER,
            )
        apply.assert_not_called()

    def test_a_viewer_never_writes(self):
        DocumentAccess.objects.create(
            document=self.document, user=self.viewer, level=access.OWNER
        )
        self.assertRefused(
            "role.viewer",
            self.update,
            [{"op": "replace", "path": "/data/harm", "value": 1}],
            self.viewer,
            VIEWER,
        )
        # Before the lookup: an unknown id answers the same.
        self.assertRefused(
            "role.viewer",
            store.delete,
            self.game,
            self.viewer,
            VIEWER,
            "00000000-0000-0000-0000-000000000000",
        )

    def test_a_lagging_schema_version_takes_no_writes(self):
        Document.objects.filter(pk=self.document.pk).update(schema_version=0)
        error = self.assertRefused(
            DOC_INVALID,
            self.update,
            [{"op": "replace", "path": "/data/harm", "value": 1}],
        )
        self.assertIn("migration", str(error))

    def test_a_document_of_a_plugin_gone_from_the_lock_takes_no_writes(self):
        self.locks[self.game.pk] = self.lock_with("clocks")
        self.assertRefused(
            DOC_INVALID,
            self.update,
            [{"op": "replace", "path": "/data/harm", "value": 1}],
        )

    def test_unknown_or_other_games_document(self):
        self.assertRefused(
            OBJECT_UNKNOWN,
            store.update,
            self.other_game,
            self.gm,
            GM,
            self.document.pk,
            base=1,
            operations=[{"op": "test", "path": "/name", "value": "Rook"}],
        )
        self.assertRefused(
            OBJECT_UNKNOWN,
            store.get,
            self.game,
            self.gm,
            GM,
            "not-a-uuid",
        )


class AccessTest(DocumentTestCase):
    def setUp(self):
        super().setUp()
        self.document = self.create(self.alice, PLAYER, data=character(look="tall"))

    def level(self, user, role=PLAYER, document=None):
        return access.level(document or self.document, user, role)

    def test_levels(self):
        self.assertEqual(self.level(self.gm, GM), access.OWNER)
        self.assertEqual(self.level(self.alice), access.OWNER)
        self.assertEqual(self.level(self.bob), access.NONE)
        self.assertEqual(self.level(self.alice, DENIED), access.NONE)
        self.set_access(
            self.gm,
            GM,
            self.document.pk,
            default_access=access.LIMITED,
            users={self.bob.pk: access.OWNER, self.viewer.pk: access.OWNER},
        )
        self.document.refresh_from_db()
        self.assertEqual(self.level(self.bob), access.OWNER)
        self.assertEqual(self.level(self.viewer, VIEWER), access.OBSERVER)
        self.assertEqual(self.level(make_user("someone-else")), access.LIMITED)
        # default_access is the players': a viewer has their own row only.
        self.assertEqual(self.level(make_user("someone-else"), VIEWER), access.NONE)
        self.assertEqual(self.level(None, PLAYER), access.NONE)

    def test_read_and_write_per_level(self):
        expectations = {
            access.NONE: (OBJECT_UNKNOWN, OBJECT_UNKNOWN),
            access.LIMITED: (None, DOC_FORBIDDEN),
            access.OBSERVER: (None, DOC_FORBIDDEN),
            access.OWNER: (None, None),
        }
        for level, (read, write) in expectations.items():
            with self.subTest(level=level):
                DocumentAccess.objects.filter(document=self.document).delete()
                if level:
                    DocumentAccess.objects.create(
                        document=self.document, user=self.bob, level=level
                    )
                current = Document.objects.get(pk=self.document.pk).revision
                if read:
                    self.assertRefused(
                        read, store.get, self.game, self.bob, PLAYER, self.document.pk
                    )
                else:
                    _document, found = store.get(
                        self.game, self.bob, PLAYER, self.document.pk
                    )
                    self.assertEqual(found, level)
                operations = [{"op": "replace", "path": "/data/harm", "value": 1}]
                if write:
                    self.assertRefused(
                        write,
                        store.update,
                        self.game,
                        self.bob,
                        PLAYER,
                        self.document.pk,
                        base=current,
                        operations=operations,
                    )
                    self.assertRefused(
                        write,
                        store.delete,
                        self.game,
                        self.bob,
                        PLAYER,
                        self.document.pk,
                    )
                else:
                    store.update(
                        self.game,
                        self.bob,
                        PLAYER,
                        self.document.pk,
                        base=current,
                        operations=operations,
                    )

    def test_limited_shape(self):
        shaped = access.shape(self.document, access.LIMITED, frozenset({"look"}))
        self.assertEqual(shaped["data"], {"look": "tall"})
        self.assertEqual(shaped["name"], "Rook")
        self.assertNotIn("owner", shaped)
        full = access.shape(self.document, access.OBSERVER)
        self.assertEqual(full["data"]["harm"], 0)
        self.assertEqual(
            set(full),
            {
                "id",
                "revision",
                "access",
                "system",
                "type",
                "subtype",
                "schema_version",
                "name",
                "data",
                "image_url",
                "parent",
            },
        )

    def test_limited_keys_come_from_the_schema(self):
        entry = schemas.entry(
            self.game, self.locks[self.game.pk], "pbta", "actor", "character"
        )
        self.assertEqual(entry.limited_keys, {"look"})

    def test_only_the_gm_sets_access(self):
        self.assertRefused(
            DOC_FORBIDDEN,
            self.set_access,
            self.alice,
            PLAYER,
            self.document.pk,
            default_access=access.OBSERVER,
        )
        self.assertRefused(
            DOC_FORBIDDEN,
            self.set_access,
            self.alice,
            PLAYER,
            self.document.pk,
            owner=self.bob.pk,
        )
        # Before the lookup: a document they don't read, or none at all, answers the same.
        for document_id in (self.document.pk, "00000000-0000-0000-0000-000000000000"):
            self.assertRefused(
                DOC_FORBIDDEN,
                self.set_access,
                self.bob,
                PLAYER,
                document_id,
                users={self.bob.pk: 3},
            )
        # A viewer's access change is a write: role.viewer, as everywhere (SPEC §6.3).
        self.assertRefused(
            "role.viewer",
            self.set_access,
            self.viewer,
            VIEWER,
            self.document.pk,
            default_access=access.OBSERVER,
        )
        self.document.refresh_from_db()
        self.assertEqual(
            (self.document.owner_id, self.document.default_access), (self.alice.pk, 0)
        )
        self.assertFalse(DocumentAccess.objects.exists())

    def test_set_access_reports_changed_readers(self):
        change = self.set_access(
            self.gm,
            GM,
            self.document.pk,
            owner=self.bob.pk,
            users={self.viewer.pk: access.LIMITED},
        )
        self.assertEqual(
            change.users,
            {
                self.alice.pk: (access.OWNER, access.NONE),
                self.bob.pk: (access.NONE, access.OWNER),
                self.viewer.pk: (access.NONE, access.LIMITED),
            },
        )
        change = self.set_access(
            self.gm,
            GM,
            self.document.pk,
            users={self.viewer.pk: access.NONE},
        )
        self.assertEqual(change.users, {self.viewer.pk: (access.LIMITED, access.NONE)})
        self.assertFalse(DocumentAccess.objects.exists())

    def test_viewers_levels_leave_default_access_out(self):
        self.set_access(self.gm, GM, self.document.pk, default_access=access.OBSERVER)
        change = self.set_access(
            self.gm, GM, self.document.pk, users={self.viewer.pk: access.LIMITED}
        )
        self.assertEqual(change.users, {self.viewer.pk: (access.NONE, access.LIMITED)})
        self.assertEqual(change.levels(self.viewer.pk, VIEWER), (0, 1))
        self.assertEqual(change.levels(self.viewer.pk, PLAYER), (2, 2))
        self.set_access(
            self.gm, GM, self.document.pk, users={self.viewer.pk: access.OBSERVER}
        )
        change = self.set_access(
            self.gm, GM, self.document.pk, users={self.viewer.pk: access.NONE}
        )
        self.assertEqual(change.levels(self.viewer.pk, VIEWER), (2, 0))

    def test_levels_for_users_not_named(self):
        DocumentAccess.objects.create(
            document=self.document, user=self.bob, level=access.OBSERVER
        )
        change = self.set_access(
            self.gm, GM, self.document.pk, default_access=access.LIMITED
        )
        self.assertEqual(change.users, {})
        self.assertEqual(change.default_access, (0, 1))
        self.assertEqual(change.levels(self.bob.pk, PLAYER), (2, 2))
        self.assertEqual(change.levels(self.viewer.pk, PLAYER), (0, 1))
        self.assertEqual(change.levels(self.viewer.pk, VIEWER), (0, 0))
        self.assertEqual(change.levels(self.alice.pk, PLAYER), (3, 3))

    def test_set_access_refuses_bad_values(self):
        for kwargs in (
            {"default_access": 4},
            {"default_access": True},
            {"users": {self.bob.pk: 7}},
            {"users": {"x": 1}},
        ):
            with self.subTest(**{k: str(v) for k, v in kwargs.items()}):
                self.assertRefused(
                    DOC_INVALID,
                    self.set_access,
                    self.gm,
                    GM,
                    self.document.pk,
                    **kwargs,
                )

    def test_access_goes_to_members_only(self):
        stranger = make_user("stranger")
        for fields in ({"users": {stranger.pk: 1}}, {"owner": stranger.pk}):
            with self.subTest(fields=fields):
                self.assertRefused(
                    "payload.invalid",
                    self.set_access,
                    self.gm,
                    GM,
                    self.document.pk,
                    **fields,
                )
        self.assertFalse(DocumentAccess.objects.exists())

    def test_viewers_read_by_their_own_row(self):
        self.create(name="Public", default_access=access.OBSERVER)
        self.assertEqual(store.query(self.game, self.viewer, VIEWER), [])
        DocumentAccess.objects.create(
            document=self.document, user=self.viewer, level=access.OWNER
        )
        found = store.query(self.game, self.viewer, VIEWER)
        self.assertEqual([(d.name, level) for d, level in found], [("Rook", 2)])

    def test_query_returns_what_the_user_reads(self):
        public = self.create(name="Public", default_access=access.LIMITED)
        self.create(name="Secret", subtype="npc", data={})
        names = {d.name for d, _level in store.query(self.game, self.bob, PLAYER)}
        self.assertEqual(names, {"Public"})
        names = {d.name for d, _level in store.query(self.game, self.alice, PLAYER)}
        self.assertEqual(names, {"Public", "Rook"})
        found = store.query(self.game, self.gm, GM, subtype="character")
        self.assertEqual(len(found), 2)
        self.assertEqual(store.query(self.game, self.bob, DENIED), [])
        levels = dict(
            (d.name, level) for d, level in store.query(self.game, self.alice, PLAYER)
        )
        self.assertEqual(levels, {"Public": access.LIMITED, "Rook": access.OWNER})
        first = store.query(self.game, self.gm, GM, limit=1)[0][0]
        rest = [
            d.pk for d, _level in store.query(self.game, self.gm, GM, after=first.pk)
        ]
        self.assertEqual(len(rest), 2)
        self.assertNotIn(first.pk, rest)
        self.assertIn(public.pk, [first.pk, *rest])


class EmbeddedTest(DocumentTestCase):
    def setUp(self):
        super().setUp()
        self.actor = self.create(self.alice, PLAYER, data=character())

    def embed(self, user=None, role=PLAYER, parent=None, **fields):
        fields.setdefault("type", "item")
        fields.setdefault("subtype", "move")
        fields.setdefault("name", "Go aggro")
        fields.setdefault("data", {"text": "roll+hard"})
        return self.create(
            user or self.alice, role, parent=parent or self.actor.pk, **fields
        )

    def test_a_player_embeds_in_a_document_they_write(self):
        move = self.embed()
        self.assertEqual(move.parent_id, self.actor.pk)
        self.assertEqual(move.owner_id, None)
        self.assertEqual(access.level(move, self.alice, PLAYER), access.OWNER)
        self.assertEqual(access.level(move, self.bob, PLAYER), access.NONE)
        self.assertRefused(OBJECT_UNKNOWN, self.embed, self.bob)
        DocumentAccess.objects.create(document=self.actor, user=self.bob, level=2)
        self.assertRefused(DOC_FORBIDDEN, self.embed, self.bob)
        self.assertEqual(access.level(move, self.bob, PLAYER), access.OBSERVER)

    def test_embedded_documents_take_no_access_of_their_own(self):
        for fields in ({"owner": self.bob.pk}, {"default_access": 2}, {"owner": None}):
            with self.subTest(fields=fields):
                self.assertRefused(DOC_INVALID, self.embed, self.gm, GM, **fields)
        move = self.embed(self.gm, GM)
        self.assertEqual((move.owner_id, move.default_access), (None, 0))

    def test_one_level_and_same_system(self):
        move = self.embed()
        self.assertRefused(DOC_INVALID, self.embed, parent=move.pk)
        self.assertRefused(
            DOC_INVALID,
            store.create,
            self.game,
            self.alice,
            PLAYER,
            system="clocks",
            type="plugin-state",
            subtype="clock",
            name="Clock",
            data={},
            parent=self.actor.pk,
        )

    def test_embedded_documents_go_with_their_parent(self):
        moves = [self.embed(name=f"Move {i}") for i in range(3)]
        with self.captureOnCommitCallbacks(execute=True):
            deleted = store.delete(self.game, self.alice, PLAYER, self.actor.pk)
        self.assertEqual(deleted[0], self.actor.pk)
        self.assertEqual(set(deleted[1:]), {move.pk for move in moves})
        self.assertFalse(Document.objects.exists())

    def test_access_is_set_on_the_parent(self):
        move = self.embed()
        self.assertRefused(
            DOC_INVALID,
            self.set_access,
            self.gm,
            GM,
            move.pk,
            default_access=access.OBSERVER,
        )

    def test_query_finds_embedded_documents_the_user_reads(self):
        self.embed()
        self.assertEqual(
            len(store.query(self.game, self.alice, PLAYER, parent=self.actor.pk)), 1
        )
        self.assertEqual(
            store.query(self.game, self.bob, PLAYER, parent=self.actor.pk), []
        )
        DocumentAccess.objects.create(document=self.actor, user=self.bob, level=1)
        found = store.query(self.game, self.bob, PLAYER, parent=self.actor.pk)
        self.assertEqual([level for _d, level in found], [access.LIMITED])


@override_settings(TABLE_DOCUMENTS={"quota_documents": 2, "quota_bytes": 600})
class QuotaTest(DocumentTestCase):
    def test_documents_per_plugin_and_game(self):
        self.create()
        self.create()
        self.assertRefused(PAYLOAD_TOO_LARGE, self.create)
        # Another game and another plugin have quotas of their own.
        store.create(
            self.game,
            self.gm,
            GM,
            system="clocks",
            type="plugin-state",
            subtype="clock",
            name="Clock",
            data={},
        )

    def test_bytes_per_plugin_and_game(self):
        document = self.create(data=character(notes="x" * 200))
        self.assertRefused(
            PAYLOAD_TOO_LARGE, self.create, data=character(notes="x" * 300)
        )
        self.assertRefused(
            PAYLOAD_TOO_LARGE,
            store.update,
            self.game,
            self.gm,
            GM,
            document.pk,
            base=1,
            operations=[{"op": "replace", "path": "/data/notes", "value": "y" * 600}],
        )
        # Shrinking always passes.
        store.update(
            self.game,
            self.gm,
            GM,
            document.pk,
            base=1,
            operations=[{"op": "replace", "path": "/data/notes", "value": "y"}],
        )


class ListenerTest(DocumentTestCase):
    def test_listeners_hear_committed_changes(self):
        heard = []
        store.on_change(heard.append)
        self.addCleanup(store.remove_listener, heard.append)
        with self.captureOnCommitCallbacks(execute=True):
            document = self.create(self.alice, PLAYER)
        with self.captureOnCommitCallbacks(execute=True):
            store.update(
                self.game,
                self.alice,
                PLAYER,
                document.pk,
                base=1,
                operations=[{"op": "replace", "path": "/data/harm", "value": 1}],
            )
        with self.captureOnCommitCallbacks(execute=True):
            self.set_access(self.gm, GM, document.pk, users={self.bob.pk: 1})
        with self.captureOnCommitCallbacks(execute=True):
            store.delete(self.game, self.alice, PLAYER, document.pk)
        self.assertEqual(
            [change.action for change in heard],
            [store.UPSERTED, store.UPSERTED, store.ACCESS, store.DELETED],
        )
        self.assertEqual(heard[2].access.users, {self.bob.pk: (0, 1)})

    def test_refused_writes_tell_nobody(self):
        heard = []
        store.on_change(heard.append)
        self.addCleanup(store.remove_listener, heard.append)
        with self.captureOnCommitCallbacks(execute=True):
            self.assertRefused(DOC_INVALID, self.create, data=character(harm=99))
        self.assertEqual(heard, [])

    def test_a_failing_listener_doesnt_stop_the_others(self):
        heard = []

        def broken(change):
            raise RuntimeError("boom")

        store.on_change(broken)
        store.on_change(heard.append)
        self.addCleanup(store.remove_listener, broken)
        self.addCleanup(store.remove_listener, heard.append)
        with self.assertLogs("taflor_server.documents.store", "ERROR"):
            with self.captureOnCommitCallbacks(execute=True):
                self.create()
        self.assertEqual(len(heard), 1)


class RevokedWhileReadingTest(DocumentTestCase):
    """Access taken away between reading a page's documents and the reader's rows: the
    document is left out, never shaped at level 0."""

    def setUp(self):
        super().setUp()
        self.sheet = self.create(data=character(notes="secret"))
        self.set_access(
            self.gm, GM, self.sheet.pk, users={self.alice.pk: access.OBSERVER}
        )

    def revoking_first(self):
        original = store._with_levels

        def revoke_then_level(found, user, role):
            self.set_access(self.gm, GM, self.sheet.pk, users={self.alice.pk: 0})
            return original(found, user, role)

        return mock.patch.object(store, "_with_levels", side_effect=revoke_then_level)

    def test_page_leaves_the_document_out(self):
        with self.revoking_first():
            found, cursor = store.page(self.game, self.alice, PLAYER)
        self.assertEqual((found, cursor), ([], None))

    def test_query_leaves_the_document_out(self):
        with self.revoking_first():
            found = store.query(self.game, self.alice, PLAYER)
        self.assertEqual(found, [])

    def test_shape_refuses_any_level_without_access(self):
        for level in (access.NONE, -1, None, 4):
            with self.subTest(level=level), self.assertRaises(ValueError):
                access.shape(self.sheet, level)
        for level in (access.LIMITED, access.OBSERVER, access.OWNER):
            self.assertEqual(access.shape(self.sheet, level)["access"], level)
