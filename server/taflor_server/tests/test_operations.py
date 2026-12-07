from unittest import mock

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.test import TestCase
from django.utils import translation

from taflor_server import operations
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.tests.utils import (
    create_table_world,
    image_bytes,
    media_bytes,
    stored_table_files,
)
from taflor_server.uploads import UploadError, remove_files_on_error


def sent(group_send, group):
    """The messages ``group_send`` sent to ``group``, in order."""
    return [call.args[1] for call in group_send.call_args_list if call.args[0] == group]


@mock.patch("taflor_server.protocol.group_send")
class ObjectOperationsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.foe = cls.host.provider.add(cls.game, "foe", "Wolf")

    def setUp(self):
        self.enterContext(translation.override("en"))

    def note(self, **fields):
        return TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_NOTE, **fields
        )

    def test_a_moved_battlemap_and_the_tokens_it_carries_name_their_mover(
        self, group_send
    ):
        battlemap = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            width=1000,
            height=1000,
            data={"grid": {"size": 50}},
        )
        token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer=TableObject.LAYER_TOKENS,
            x=100,
            y=100,
            width=50,
            height=50,
            source=self.character.as_dict(),
        )

        with self.captureOnCommitCallbacks(execute=True):
            _map, carried = operations.update_object(
                self.table, battlemap.pk, {"x": 300}, by=self.gm.pk
            )

        self.assertEqual([obj.pk for obj in carried], [token.pk])
        token.refresh_from_db()
        self.assertEqual(token.x, 400)
        # Whoever moved the map moved the token: not its player.
        for group in (self.table.gm_group, self.table.players_group):
            moved = {
                message["object"]["id"]: message.get("by")
                for message in sent(group_send, group)
                if message["type"] == "object.upserted"
            }
            self.assertEqual(
                moved, {str(battlemap.pk): self.gm.pk, str(token.pk): self.gm.pk}
            )

        # A change nobody made (the server's own) names nobody.
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            operations.update_object(self.table, battlemap.pk, {"x": 500})
        for message in sent(group_send, self.table.gm_group):
            self.assertNotIn("by", message)

    def test_require_gm_refuses_everyone_else(self, group_send):
        operations.require_gm(self.table, self.gm)
        for user in (self.player, self.stranger):
            with self.subTest(user=user), self.assertRaises(PermissionDenied):
                operations.require_gm(self.table, user)

    def test_create_object_puts_a_note_on_top_and_tells_everyone(self, group_send):
        self.note(z=7)

        with self.captureOnCommitCallbacks() as callbacks:
            obj = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_NOTE,
                {"x": 10, "y": 20, "name": "Clue", "data": {"text": "Look up"}},
            )
            group_send.assert_not_called()
        for callback in callbacks:
            callback()

        obj.refresh_from_db()
        self.assertEqual((obj.z, obj.width, obj.height), (8, 240, 180))
        self.assertEqual((obj.name, obj.data["text"]), ("Clue", "Look up"))
        self.assertEqual(obj.created_by, self.gm)
        upserted = {"type": "object.upserted", "object": obj.as_dict()}
        self.assertEqual(upserted["object"]["html"], "<p>Look up</p>")
        self.assertEqual(sent(group_send, self.table.gm_group), [upserted])
        self.assertEqual(sent(group_send, self.table.players_group), [upserted])

        # A hidden object reaches the GM only.
        group_send.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            operations.create_object(
                self.table, self.gm, TableObject.KIND_NOTE, {"hidden": True}
            )
        self.assertEqual(len(sent(group_send, self.table.gm_group)), 1)
        self.assertEqual(sent(group_send, self.table.players_group), [])

        # A token is filled from its character and centred on the drop point.
        token = operations.create_object(
            self.table,
            self.gm,
            TableObject.KIND_TOKEN,
            {"x": 500, "y": 300, "source": self.character.as_dict()},
        )
        self.assertEqual(token.source_ref, self.character)
        self.assertEqual(token.name, "Player character")
        self.assertEqual(token.layer, TableObject.LAYER_TOKENS)
        self.assertEqual(
            (token.x + token.width / 2, token.y + token.height / 2), (500, 300)
        )

    def test_invalid_objects_are_refused_and_nothing_is_created(self, group_send):
        for kind, values, message in (
            ("dragon", {}, "unknown kind"),
            (TableObject.KIND_NOTE, {"source": self.foe.as_dict()}, "only tokens"),
            (
                TableObject.KIND_TOKEN,
                {"source": {"provider": "fake", "kind": "character", "id": "999"}},
                "unknown token source",
            ),
            (
                TableObject.KIND_TOKEN,
                {"source": {"provider": "fake", "kind": "character"}},
                "unknown token source",
            ),
            (TableObject.KIND_MEASURE, {"layer": "map"}, "objects layer"),
            (TableObject.KIND_NOTE, {"kind": "map"}, ""),
        ):
            with (
                self.subTest(kind=kind, values=values),
                self.assertRaisesMessage(ProtocolError, message),
            ):
                operations.create_object(self.table, self.gm, kind, values)

        # ``check`` may refuse a new object ...
        def refuse(patch):
            raise ProtocolError("no")

        with self.assertRaisesMessage(ProtocolError, "no"):
            operations.create_object(
                self.table, self.player, TableObject.KIND_NOTE, {}, check=refuse
            )
        self.assertFalse(self.table.tableobject_set.exists())
        group_send.assert_not_called()

        # ... or complete it.
        def control(patch):
            patch["controlled_by"] = [self.player]

        obj = operations.create_object(
            self.table, self.player, TableObject.KIND_NOTE, {}, check=control
        )
        self.assertEqual(list(obj.controlled_by.all()), [self.player])

    def test_update_object_hides_an_object_from_the_players(self, group_send):
        obj = self.note(name="Old")
        hidden = self.note(hidden=True)
        for object_id, patch, kwargs in (
            (obj.pk, {"kind": "map"}, {}),
            (obj.pk, {"x": "far"}, {}),
            (obj.pk, {"hidden": True}, {"fields": ("x", "y")}),
            ("not-a-uuid", {"x": 1}, {}),
            (hidden.pk, {"x": 1}, {"include_hidden": False}),
        ):
            with (
                self.subTest(patch=patch, kwargs=kwargs),
                self.assertRaises(ProtocolError),
            ):
                operations.update_object(self.table, object_id, patch, **kwargs)
        obj.refresh_from_db()
        self.assertEqual((obj.name, obj.hidden), ("Old", False))
        group_send.assert_not_called()

        with self.captureOnCommitCallbacks(execute=True):
            updated, carried = operations.update_object(
                self.table, str(obj.pk), {"name": "New", "hidden": True}
            )

        obj.refresh_from_db()
        self.assertEqual((obj.name, obj.hidden, carried), ("New", True, []))
        self.assertEqual(
            sent(group_send, self.table.gm_group),
            [{"type": "object.upserted", "object": updated.as_dict()}],
        )
        self.assertEqual(
            sent(group_send, self.table.players_group),
            [{"type": "object.deleted", "id": str(obj.pk)}],
        )

        # Moving a battlemap carries its tokens.
        group_send.reset_mock()
        battlemap = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            width=640,
            height=640,
            data={"grid": {"enabled": True, "size": 64}},
        )
        token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            layer=TableObject.LAYER_TOKENS,
            x=64,
            y=64,
            width=64,
            height=64,
        )

        with self.captureOnCommitCallbacks(execute=True):
            _obj, carried = operations.update_object(
                self.table, battlemap.pk, {"x": 100, "y": 50}
            )

        token.refresh_from_db()
        self.assertEqual([t.pk for t in carried], [token.pk])
        self.assertEqual((token.x, token.y), (164, 114))
        self.assertEqual(len(sent(group_send, self.table.gm_group)), 2)

    def test_a_tokens_size_follows_its_sources_footprint(self, group_send):
        cart = self.host.provider.add(self.game, "vehicle", "Cart", footprint=(2, 3))
        with self.captureOnCommitCallbacks(execute=True):
            token = operations.create_object(
                self.table,
                self.gm,
                TableObject.KIND_TOKEN,
                {"source": cart.as_dict(), "x": 500, "y": 500},
            )
        # Off any grid a cell is ``TOKEN_SIZE``; the drop point is the centre.
        self.assertEqual((token.width, token.height), (128, 192))
        self.assertEqual((token.x, token.y), (436, 404))
        self.assertEqual(token.name, "Cart")

    def test_create_table_lets_the_host_lay_it_out(self, group_send):
        def table_created(table, user):
            TableObject.objects.create(table=table, kind=TableObject.KIND_NOTE)

        with mock.patch.object(self.host, "table_created", side_effect=table_created):
            table = operations.create_table(self.game, "Second", self.gm)
        self.assertEqual(table.game, self.game)
        self.assertEqual(table.tableobject_set.get().kind, TableObject.KIND_NOTE)

    def test_a_tokens_mirrored_keys_write_back_to_its_source(self, group_send):
        pet = self.host.provider.add(
            self.game,
            "pet",
            "Hound",
            data={"health": {"value": 6, "max": 6}, "renown": 2},
            mirrored_keys=("health", "renown"),
            write_back=("health",),
        )
        token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            source=pet.as_dict(),
            data={"health": {"value": 6, "max": 6}, "renown": 2},
        )
        self.host.calls.clear()
        with self.captureOnCommitCallbacks(execute=True):
            operations.update_object(
                self.table,
                token.pk,
                {
                    "data": {
                        "health": {"value": 4, "max": 6},
                        "renown": 5,
                        "ext": {"sticky-notes": {"mark": 1}},
                    }
                },
            )
        token.refresh_from_db()
        # Health goes to the source; renown is the source's alone and stays.
        self.assertEqual(self.host.provider.sources[pet].data["health"]["value"], 4)
        self.assertEqual(token.data["health"]["value"], 4)
        self.assertEqual(token.data["renown"], 2)
        self.assertEqual(token.data["ext"], {"sticky-notes": {"mark": 1}})
        # A move doesn't ask the provider (P-7).
        self.host.calls.clear()
        with mock.patch.object(
            self.host.provider, "apply_token_patch", side_effect=AssertionError
        ):
            operations.update_object(self.table, token.pk, {"x": 64})

    def test_a_rolled_back_write_broadcasts_nothing_and_keeps_files(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            kept = operations.create_file_object(
                self.table, self.gm, image_bytes(), "image/png", 0, 0, hidden=True
            )
        kept_pk, kept_file = kept.pk, kept.file.name
        note = self.note(name="Old")
        group_send.reset_mock()
        before = stored_table_files()

        with (
            self.captureOnCommitCallbacks(execute=True) as callbacks,
            self.assertRaisesMessage(RuntimeError, "later"),
            remove_files_on_error(),
            transaction.atomic(),
        ):
            operations.delete_object(self.table, kept)
            operations.update_object(self.table, note.pk, {"name": "New"})
            operations.create_object(self.table, self.gm, TableObject.KIND_NOTE, {})
            operations.create_file_object(
                self.table, self.gm, image_bytes(), "image/png", 0, 0
            )
            raise RuntimeError("later")

        self.assertEqual(callbacks, [])
        group_send.assert_not_called()
        self.assertTrue(TableObject.objects.filter(pk=kept_pk).exists())
        self.assertTrue(kept.file.storage.exists(kept_file))
        note.refresh_from_db()
        self.assertEqual(note.name, "Old")
        self.assertEqual(self.table.tableobject_set.count(), 2)
        self.assertEqual(stored_table_files(), before)

        # A committed delete removes the object and its file; a hidden object's
        # deletion reaches the GM only.
        with self.captureOnCommitCallbacks(execute=True):
            operations.delete_object(
                self.table, operations.get_object(self.table, kept_pk)
            )

        self.assertFalse(TableObject.objects.filter(pk=kept_pk).exists())
        self.assertFalse(kept.file.storage.exists(kept_file))
        deleted = {"type": "object.deleted", "id": str(kept_pk)}
        self.assertEqual(sent(group_send, self.table.gm_group), [deleted])
        self.assertEqual(sent(group_send, self.table.players_group), [])


@mock.patch("taflor_server.protocol.group_send")
class FileObjectTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        self.enterContext(translation.override("en"))

    def create(self, content, content_type, **kwargs):
        return operations.create_file_object(
            self.table, self.gm, content, content_type, 100, 200, **kwargs
        )

    def test_an_image_from_bytes_is_centred_and_broadcast(self, group_send):
        with self.captureOnCommitCallbacks(execute=True):
            obj = self.create(image_bytes((40, 20)), "image/png", name="Inn")

        obj.refresh_from_db()
        self.assertEqual((obj.kind, obj.name, obj.layer), ("image", "Inn", "objects"))
        self.assertEqual((obj.x, obj.y, obj.width, obj.height), (80, 190, 40, 20))
        self.assertTrue(obj.file.name.endswith(".png"))
        self.assertNotIn("html", obj.as_dict())  # only notes carry rendered html
        self.assertEqual(
            sent(group_send, self.table.players_group),
            [{"type": "object.upserted", "object": obj.as_dict()}],
        )

        # A large image becomes a scaled map, media get their player.
        obj = self.create(image_bytes((2048, 1024)), "image/png", kind="map")
        self.assertEqual((obj.kind, obj.layer), ("map", "map"))
        self.assertEqual((obj.width, obj.height), (1024, 512))
        self.assertIn("grid", obj.data)
        obj = self.create(media_bytes("audio/ogg"), "audio/ogg")
        self.assertEqual((obj.kind, obj.width, obj.height), ("media:audio", 320, 112))
        self.assertIn("playback", obj.data)

        # Explicit fields set size, layer, lock and data.
        grid = {"enabled": True, "size": 50, "unit": "ft", "amount": 5}
        obj = self.create(
            image_bytes((40, 20)),
            "image/png",
            kind="map",
            fields={
                "width": 400,
                "height": 200,
                "layer": "objects",
                "locked": True,
                "data": {"grid": grid},
            },
        )

        obj.refresh_from_db()
        self.assertEqual((obj.x, obj.y, obj.width, obj.height), (-100, 100, 400, 200))
        self.assertEqual((obj.kind, obj.layer, obj.locked), ("map", "objects", True))
        self.assertEqual(obj.data, {"grid": grid})
        audio = self.create(
            media_bytes("audio/ogg"), "audio/ogg", fields={"data": {"label": "Rain"}}
        )
        self.assertEqual(audio.data["label"], "Rain")
        self.assertIn("playback", audio.data)

    def test_unusable_files_are_refused_and_nothing_is_stored(self, group_send):
        before = stored_table_files()
        for content, content_type, kwargs, error in (
            (b"not an image", "image/png", {}, UploadError),
            (image_bytes(), "audio/ogg", {}, UploadError),
            (media_bytes("audio/ogg"), "audio/ogg", {"kind": "map"}, UploadError),
            (b"%PDF-1.4", "application/pdf", {}, UploadError),
            (image_bytes(), "image/png", {"kind": "token"}, ProtocolError),
        ):
            with (
                self.subTest(content_type=content_type, kwargs=kwargs),
                self.assertRaises(error),
            ):
                self.create(content, content_type, **kwargs)
        with (
            mock.patch("taflor_server.operations.max_upload_bytes", return_value=10),
            self.assertRaisesMessage(UploadError, "larger than"),
        ):
            self.create(image_bytes(), "image/png")
        with self.assertRaises(ProtocolError):
            operations.create_file_object(
                self.table, self.gm, image_bytes(), "image/png", 1e12, 0
            )
        for fields in (
            {"width": -1},
            {"layer": "sky"},
            {"hidden": True},
            {"data": {"text": "x" * 70_000}},
        ):
            with self.subTest(fields=fields), self.assertRaises(ProtocolError):
                self.create(image_bytes(), "image/png", fields=fields)
        self.assertFalse(self.table.tableobject_set.exists())
        self.assertEqual(stored_table_files(), before)
        group_send.assert_not_called()
