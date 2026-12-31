"""The GM gives an image or map a new version of its file (``operations.replace_file``)."""

import threading
from unittest import mock

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, transaction
from django.db.models.signals import post_save
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from taflor_server import api, fog, operations, protocol
from taflor_server.models import TableObject
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.test_fog import GRID
from taflor_server.tests.utils import (
    create_table_world,
    has_message,
    image_bytes,
    stored_table_files,
)
from taflor_server.transfer import export
from taflor_server.uploads import UploadError

KEPT = (
    "pk kind table_id x y z width height rotation layer locked hidden fogged name data "
    "source created_by_id created_at"
).split()


def make_image(table, size=(100, 100), **fields):
    fields = {
        "kind": TableObject.KIND_MAP,
        "layer": TableObject.LAYER_MAP,
        "x": 0,
        "y": 0,
        "width": 1000,
        "height": 1000,
        **fields,
    }
    obj = TableObject(table=table, **fields)
    obj.file.save("old.png", ContentFile(image_bytes(size)), save=False)
    obj.save()
    return obj


def got(socket, message_type):
    """The last message of the type that ``socket`` got, waiting for one."""
    messages = receive_until(socket, has_message(message_type))
    return [message for message in messages if message["type"] == message_type][-1]


def exists(obj, name):
    return obj.file.storage.exists(name)


class ReplaceFileTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        super().setUp()
        cache.delete(protocol._showcase_key(self.table.pk))

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        self.assertEqual(socket.receive_json_from()["type"], "state")
        return socket

    def replace(self, obj, size=(200, 200)):
        with self.captureOnCommitCallbacks(execute=True):
            return api.replace_file(self.table, obj.pk, image_bytes(size), "image/png")

    def post(self, obj, content=None, name="new.png", content_type="image/png"):
        content = image_bytes((200, 200)) if content is None else content
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                reverse(
                    "table:object_file",
                    kwargs={"pk": self.table.pk, "object_id": obj.pk},
                ),
                {"file": SimpleUploadedFile(name, content, content_type)},
            )

    def test_everything_but_the_file_stays(self):
        mask = fog.Mask.for_box(1000, 700)
        mask.bits = 0b1011
        obj = make_image(
            self.table,
            x=12.5,
            y=-30.25,
            z=7,
            # Stretched by the GM: not the file's ratio.
            height=700,
            rotation=33.3,
            locked=True,
            name="Vale",
            data={"grid": {**GRID, "offsetX": 12}, "fog": {"enabled": True}},
            fog_explored=mask.encode(),
        )
        before = {field: getattr(obj, field) for field in KEPT}
        old = obj.file.name
        self.replace(obj)
        obj.refresh_from_db()
        self.assertEqual({field: getattr(obj, field) for field in KEPT}, before)
        self.assertEqual(bytes(obj.fog_explored), mask.encode())
        self.assertNotEqual(obj.file.name, old)
        with obj.file.open("rb") as file:
            self.assertEqual(file.read(), image_bytes((200, 200)))
        self.assertEqual(exists(obj, old), False)

    def test_everyone_who_sees_it_gets_the_new_url(self):
        obj = make_image(self.table)
        gm, player = self.join(self.gm), self.join(self.player)
        self.replace(obj)
        obj.refresh_from_db()
        for socket in (gm, player):
            message = got(socket, "object.upserted")
            self.assertEqual(message["object"]["id"], str(obj.pk))
            self.assertEqual(message["object"]["url"], obj.file.url)

    def test_players_hear_nothing_of_hidden_and_fogged_objects(self):
        for flag in ("hidden", "fogged"):
            for size in ((200, 200), (200, 300)):
                with self.subTest(flag, size=size):
                    if flag == "fogged":
                        make_image(
                            self.table,
                            data={"grid": GRID, "fog": {"enabled": True}},
                        )
                    obj = make_image(
                        self.table,
                        kind=TableObject.KIND_IMAGE,
                        layer=TableObject.LAYER_OBJECTS,
                        width=100,
                        height=100,
                        **{flag: True},
                    )
                    gm, player = self.join(self.gm), self.join(self.player)
                    self.replace(obj, size)
                    got(gm, "object.upserted")
                    self.assertEqual(player.receive_all(), [])

    def test_another_ratio_keeps_width_and_corner_and_scales_the_stretch(self):
        for rotation in (0, 90, 33):
            with self.subTest(rotation=rotation):
                obj = make_image(self.table, x=100, y=50, height=500, rotation=rotation)
                corner = protocol._to_world(obj, 0, 0)
                self.replace(obj, (200, 300))
                obj.refresh_from_db()
                # 1:1 stretched to 2:1; the new file is half as high again.
                self.assertEqual((obj.width, obj.height), (1000, 750))
                for value, expected in zip(
                    protocol._to_world(obj, 0, 0), corner, strict=True
                ):
                    self.assertAlmostEqual(value, expected, delta=0.02)

    def test_an_export_in_another_size_has_the_same_ratio(self):
        # 100 x 67 and 300 x 200: one 3:2 picture, rounded to whole pixels.
        obj = make_image(self.table, (100, 67), height=670)
        self.replace(obj, (300, 200))
        obj.refresh_from_db()
        self.assertEqual((obj.x, obj.y, obj.height), (0, 0, 670))

    def test_tokens_stay_on_a_map_with_and_without_a_grid(self):
        for data in ({"grid": GRID}, {}):
            with self.subTest(data=data):
                obj = make_image(self.table, data=data)
                token = TableObject.objects.create(
                    table=self.table,
                    kind=TableObject.KIND_TOKEN,
                    layer=TableObject.LAYER_TOKENS,
                    x=600,
                    y=700,
                    width=50,
                    height=50,
                )
                self.replace(obj, (200, 300))
                token.refresh_from_db()
                self.assertEqual(protocol._box(token), (600, 700, 50, 50, 0))
                obj.delete()

    def test_the_explored_area_stays_at_its_place(self):
        for size, height in (((200, 300), 1500), ((200, 100), 500)):
            with self.subTest(size=size):
                obj = make_image(
                    self.table, data={"grid": GRID, "fog": {"enabled": True}}
                )
                mask = fog.Mask.of(obj)
                mask.reveal(obj, (200, 200), (200, 200), 100)
                mask.reveal(obj, (800, 990), (800, 990), 100)
                obj.fog_explored = mask.encode()
                obj.save()
                self.replace(obj, size)
                obj.refresh_from_db()
                self.assertEqual(obj.height, height)
                new = fog.Mask.of(obj)
                points = [
                    (x, y) for x in range(20, 1000, 40) for y in range(20, height, 40)
                ]
                old = make_image(self.table)
                for x, y in points:
                    near = [
                        mask.explored_at(old, x + dx, y + dy)
                        for dx in (-6, 0, 6)
                        for dy in (-6, 0, 6)
                        if 0 <= y + dy <= 1000
                    ]
                    if len(set(near)) == 1 and y < 990:
                        self.assertEqual(new.explored_at(obj, x, y), near[4], (x, y))
                    elif y > 1010:
                        # What the new file adds.
                        self.assertFalse(new.explored_at(obj, x, y), (x, y))
                TableObject.objects.filter(pk__in=[obj.pk, old.pk]).delete()

    def test_what_leaves_the_fog_is_hidden(self):
        """A shorter map leaves a fogged token outside it: players still hear
        nothing of it, on the table and in the combat."""
        obj = make_image(self.table, data={"grid": GRID, "fog": {"enabled": True}})
        box = {"x": 100, "width": 50, "height": 50}
        kind = {"kind": TableObject.KIND_TOKEN, "layer": TableObject.LAYER_TOKENS}
        ghoul, inside = (
            TableObject.objects.create(
                table=self.table, name="Ghoul", y=y, fogged=True, **box, **kind
            )
            for y in (930, 200)
        )
        with self.captureOnCommitCallbacks(execute=True):
            api.add_combatant(self.table, ghoul.pk)
        gm, player = self.join(self.gm), self.join(self.player)
        self.replace(obj, (100, 90))
        for token, flags in ((ghoul, (True, False)), (inside, (False, True))):
            token.refresh_from_db()
            self.assertEqual((token.hidden, token.fogged), flags)
        upserted = {
            message["object"]["id"]: message["object"]
            for message in receive_until(gm, has_message("object.upserted", 2))
            if message["type"] == "object.upserted"
        }
        self.assertTrue(upserted[str(ghoul.pk)]["hidden"])
        messages = player.receive_all()
        self.assertNotIn("Ghoul", str(messages))
        self.assertNotIn(str(ghoul.pk), str(messages))
        # The GM shows it again as usual.
        with self.captureOnCommitCallbacks(execute=True):
            api.update_object(self.table, ghoul.pk, {"hidden": False})
        self.assertEqual(got(player, "object.upserted")["object"]["id"], str(ghoul.pk))

    def test_an_image_that_leaves_the_fog_itself_is_hidden(self):
        """An image reaches into the fog with its lower part, and the new file
        is too short for it."""
        battlemap = make_image(
            self.table, data={"grid": GRID, "fog": {"enabled": True}}
        )
        mask = fog.Mask.of(battlemap)
        mask.reveal(battlemap, (500, 250), (500, 250), 200)
        battlemap.fog_explored = mask.encode()
        battlemap.save()
        obj = make_image(
            self.table,
            kind=TableObject.KIND_IMAGE,
            layer=TableObject.LAYER_OBJECTS,
            x=475,
            y=150,
            width=50,
            height=800,
            fogged=True,
        )
        gm, player = self.join(self.gm), self.join(self.player)
        self.replace(obj, (100, 10))
        obj.refresh_from_db()
        self.assertEqual((obj.height, obj.hidden, obj.fogged), (80, True, False))
        self.assertTrue(got(gm, "object.upserted")["object"]["hidden"])
        self.assertEqual(player.receive_all(), [])

    def test_the_view_answers_with_the_object(self):
        obj = make_image(self.table)
        self.client.force_login(self.gm)
        response = self.post(obj)
        self.assertEqual(response.status_code, 200, response.content)
        obj.refresh_from_db()
        self.assertEqual(response.json()["id"], str(obj.pk))
        self.assertEqual(response.json()["url"], obj.file.url)

    def test_only_the_gm(self):
        obj = make_image(self.table)
        for user, status in ((self.player, 403), (None, 403)):
            with self.subTest(user=user):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                self.assertEqual(self.post(obj).status_code, status)
        name = obj.file.name
        obj.refresh_from_db()
        self.assertEqual(obj.file.name, name)

    def test_refused_files_leave_the_old_one_and_no_orphan(self):
        obj = make_image(self.table)
        files = stored_table_files()
        self.client.force_login(self.gm)
        note = TableObject.objects.create(table=self.table, kind=TableObject.KIND_NOTE)
        cases = {
            "not an image": (obj, b"nope", "image/png", 400),
            "audio": (obj, b"ID3", "audio/mpeg", 400),
            "a note": (note, None, "image/png", 400),
            "unknown": (TableObject(), None, "image/png", 404),
        }
        for name, (target, content, content_type, status) in cases.items():
            with self.subTest(name):
                response = self.post(target, content, content_type=content_type)
                self.assertEqual(response.status_code, status, response.content)
                self.assertIn("code", response.json())
        with override_settings(TABLE_MAX_UPLOAD_MB=0.0001):
            response = self.post(obj, b"x" * 2000)
            self.assertEqual(response.status_code, 413)
            with self.assertRaises(UploadError):
                self.replace(obj)
        with (
            mock.patch.object(operations, "refresh_fog", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.replace(obj)
        name = obj.file.name
        obj.refresh_from_db()
        self.assertEqual(obj.file.name, name)
        self.assertEqual(stored_table_files(), files)

    def test_a_file_another_object_uses_stays(self):
        obj = make_image(self.table)
        old = obj.file.name
        other = TableObject.objects.create(
            table=self.table, kind=TableObject.KIND_IMAGE, file=old
        )
        self.replace(obj)
        self.assertTrue(exists(obj, old))
        self.replace(other)
        self.assertFalse(exists(obj, old))

    def test_a_duplicate_keeps_its_file(self):
        obj = make_image(self.table)
        gm = self.join(self.gm)
        gm.send_json_to(
            {
                "request": "r1",
                "type": "object.duplicate",
                "ids": [str(obj.pk)],
                "x": 10,
                "y": 10,
            }
        )
        got(gm, "object.duplicated")
        copied = TableObject.objects.exclude(pk=obj.pk).get()
        self.replace(obj)
        with copied.file.open("rb") as file:
            self.assertEqual(file.read(), image_bytes((100, 100)))

    def test_the_showcase_closes(self):
        obj = make_image(
            self.table, kind=TableObject.KIND_IMAGE, layer=TableObject.LAYER_OBJECTS
        )
        gm, player = self.join(self.gm), self.join(self.player)
        gm.send_json_to({"type": "showcase.show", "id": str(obj.pk)})
        self.assertIsNotNone(got(player, "showcase")["showcase"])
        self.replace(obj)
        self.assertIsNone(got(player, "showcase")["showcase"])

    def test_the_page_config_names_the_url_for_the_gm(self):
        self.client.force_login(self.gm)
        page = self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        self.assertContains(page, "/objects/{id}/file/")


class FailureAfterCommitTests(TableSocketTestMixin, TransactionTestCase):
    """What fails once the transaction has committed costs no object its file."""

    def setUp(self):
        super().setUp()
        create_table_world(self)
        cache.delete(protocol._showcase_key(self.table.pk))
        self.obj = make_image(
            self.table, kind=TableObject.KIND_IMAGE, layer=TableObject.LAYER_OBJECTS
        )
        self.old = self.obj.file.name

    def replace(self):
        return operations.replace_file(
            self.table, self.obj.pk, image_bytes((200, 200)), "image/png"
        )

    def assert_replaced(self):
        self.obj.refresh_from_db()
        self.assertNotEqual(self.obj.file.name, self.old)
        self.assertTrue(exists(self.obj, self.obj.file.name))
        self.assertFalse(exists(self.obj, self.old))

    def failing_save(self):
        """Every saved object registers a callback that fails, as a host's could."""

        def saved(sender, instance, **kwargs):
            transaction.on_commit(mock.Mock(side_effect=ConnectionError))

        post_save.connect(saved, sender=TableObject)
        self.addCleanup(post_save.disconnect, saved, sender=TableObject)

    def test_the_broadcast_fails(self):
        with (
            mock.patch.object(protocol, "group_send", side_effect=ConnectionError),
            self.assertRaises(ConnectionError),
        ):
            self.replace()
        self.assert_replaced()

    def test_closing_the_showcase_fails(self):
        gm = self.join(self.gm)
        gm.send_json_to({"type": "showcase.show", "id": str(self.obj.pk)})
        got(gm, "showcase")
        with (
            mock.patch.object(protocol, "set_showcase", side_effect=ConnectionError),
            self.assertRaises(ConnectionError),
        ):
            self.replace()
        self.assert_replaced()

    def test_a_rollback_removes_the_new_file_only(self):
        files = stored_table_files()
        with (
            mock.patch.object(operations, "refresh_fog", side_effect=ConnectionError),
            self.assertRaises(ConnectionError),
        ):
            self.replace()
        self.obj.refresh_from_db()
        self.assertEqual(self.obj.file.name, self.old)
        self.assertEqual(stored_table_files(), files)

    def test_an_upload(self):
        self.failing_save()
        with self.assertRaises(ConnectionError):
            operations.create_file_object(
                self.table, self.gm, image_bytes(), "image/png", 0, 0
            )
        new = TableObject.objects.exclude(pk=self.obj.pk).get()
        self.assertTrue(exists(new, new.file.name))

    def test_a_duplicate_of_two_files(self):
        """The first copy's callback fails before the second file's own."""
        other = make_image(self.table)
        gm = self.join(self.gm)
        self.failing_save()
        ids = [str(self.obj.pk), str(other.pk)]
        gm.send_json_to(
            {"type": "object.duplicate", "ids": ids, "x": 0, "y": 0, "request": "r1"}
        )
        got(gm, "error")
        copies = TableObject.objects.exclude(pk__in=ids)
        self.assertEqual(len(copies), 2)
        for obj in copies:
            self.assertTrue(exists(obj, obj.file.name))


class ExportTests(TransactionTestCase):
    """A replacement waits for an export of the game, and for nothing after it."""

    def setUp(self):
        create_table_world(self)
        self.obj = make_image(self.table)

    def replace(self):
        return operations.replace_file(
            self.table, self.obj.pk, image_bytes((200, 200)), "image/png"
        )

    def test_refused_while_an_export_runs_and_fine_after_it_failed(self):
        running, fail = threading.Event(), threading.Event()
        failed = []

        def stuck(game, out):
            running.set()
            fail.wait(10)
            raise OSError("disk full")

        def run():
            try:
                export.export_game(self.table.game, None)
            except OSError as error:
                failed.append(error)
            finally:
                connection.close()

        with mock.patch.object(export, "_export", stuck):
            thread = threading.Thread(target=run)
            thread.start()
            try:
                self.assertTrue(running.wait(10))
                files = stored_table_files()
                with self.assertRaises(operations.FileBusy):
                    self.replace()
                self.assertEqual(stored_table_files(), files)
                self.client.force_login(self.gm)
                response = self.client.post(
                    reverse(
                        "table:object_file",
                        kwargs={"pk": self.table.pk, "object_id": self.obj.pk},
                    ),
                    {"file": SimpleUploadedFile("a.png", image_bytes(), "image/png")},
                )
                self.assertEqual(response.status_code, 409)
            finally:
                fail.set()
                thread.join(10)
        self.assertEqual(len(failed), 1)
        self.replace()

    def test_a_killed_export_blocks_nothing(self):
        """The lock goes with the export's database connection."""
        other = connection.copy()
        try:
            other.set_autocommit(False)
            with other.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(%s::integer, %s::integer), "
                    "pg_backend_pid()",
                    [export.LOCK_NAMESPACE, self.table.game_id],
                )
                pid = cursor.fetchone()[1]
            with self.assertRaises(operations.FileBusy):
                self.replace()
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_terminate_backend(%s, 5000)", [pid])
            self.replace()
        finally:
            other.connection.close()

    def test_an_export_waits_for_no_finished_replacement(self):
        self.replace()
        with mock.patch.object(export, "_export") as run:
            export.export_game(self.table.game, None)
        run.assert_called_once()
