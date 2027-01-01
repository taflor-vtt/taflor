"""An upload that a library keeps in the same step (§6.9): ``keep_library`` and
``keep_as`` on the upload, on the stand-in host's adventure library.

Ported from PhaseSix's upload with ``keep_as`` (cut point 5150f653): the object
and what the library keeps come in one transaction, a refusal leaves neither,
and a file the kind doesn't take (audio, video) goes on the table with a notice.
"""

import json
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from taflor_server import api, shaping
from taflor_server.models import TableObject
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.testing.standin import host as standin_host
from taflor_server.testing.standin.fixtures import (
    build_plot_table_world,
    image_file,
    standin,
)
from taflor_server.testing.standin.models import Handout, Location, Plot, TokenLink
from taflor_server.tests.utils import media_bytes
from taflor_server.views import LibraryError, upload_keep


@standin
class UploadKeepTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        self.enterContext(override_settings(MEDIA_ROOT=self.media))
        build_plot_table_world(self)
        self.client.force_login(self.gm)
        self.handouts = Handout.objects.count()
        self.locations = Location.objects.count()
        self.files = self.stored_files()

    def stored_files(self):
        return {path for path in Path(self.media).rglob("*") if path.is_file()}

    def upload(self, file=None, **data):
        url = reverse("table:upload", kwargs={"pk": self.table.pk})
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                url, {"file": file or image_file((60, 30), "poster.png"), **data}
            )

    def assert_nothing_made(self, response, status, code):
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(response.json()["code"], code)
        self.assertFalse(TableObject.objects.exists())
        self.assertEqual(Handout.objects.count(), self.handouts)
        self.assertEqual(Location.objects.count(), self.locations)
        # Neither the object's file nor the item's copy stays.
        self.assertEqual(self.stored_files(), self.files)

    def test_an_image_is_kept_as_a_handout_in_the_same_step(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        response = self.upload(
            name="Wanted poster", keep_library="adventure", keep_as="handout"
        )
        self.assertEqual(response.status_code, 201, response.content)
        answer = response.json()
        obj = TableObject.objects.get(pk=answer["id"])
        handout = Handout.objects.get(name="Wanted poster")
        self.assertEqual(handout.plot, self.plot)
        described = {
            "kind": "handout",
            "id": handout.pk,
            "name": "Wanted poster",
            "plot_id": self.plot.pk,
        }
        self.assertEqual(answer["kept"], described)
        self.assertEqual(answer["meta"], {"standin": {"plot_item": described}})
        self.assertEqual(
            {k: v for k, v in answer.items() if k != "kept"}, shaping.shape(obj, True)
        )
        self.assertNotIn("notice", answer)
        self.assertEqual(TokenLink.objects.get().table_object, obj)
        # One broadcast, with what the library adds for the GM only.
        (message,) = [m for m in gm.receive_all() if m["type"] == "object.upserted"]
        self.assertEqual(message["object"]["meta"], answer["meta"])
        (message,) = [m for m in player.receive_all() if m["type"] == "object.upserted"]
        self.assertEqual(message["object"]["meta"], {})

    def test_an_image_is_kept_as_a_location(self):
        response = self.upload(
            name="Harbour map", keep_library="adventure", keep_as="location"
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["kept"]["kind"], "location")
        location = Location.objects.get(name="Harbour map")
        self.assertEqual(TokenLink.objects.get().location, location)
        self.assertEqual(Handout.objects.count(), self.handouts)

    def test_no_keep_makes_only_the_object(self):
        for data in ({}, {"keep_as": ""}, {"keep_as": "none", "keep_library": "x"}):
            with self.subTest(data=data):
                response = self.upload(**data)
                self.assertEqual(response.status_code, 201, response.content)
                self.assertNotIn("kept", response.json())
                self.assertNotIn("notice", response.json())
        self.assertEqual(TableObject.objects.count(), 3)
        self.assertEqual(Handout.objects.count(), self.handouts)
        self.assertEqual(Location.objects.count(), self.locations)
        self.assertFalse(TokenLink.objects.exists())

    def test_audio_and_video_go_on_the_table_with_a_notice(self):
        for content_type, name in (
            ("audio/ogg", "drone.ogg"),
            ("video/webm", "a.webm"),
        ):
            with self.subTest(content_type=content_type):
                file = SimpleUploadedFile(name, media_bytes(content_type), content_type)
                response = self.upload(
                    file, keep_library="adventure", keep_as="handout"
                )
                self.assertEqual(response.status_code, 201, response.content)
                answer = response.json()
                self.assertIn("Handout", answer["notice"])
                self.assertNotIn("kept", answer)
                self.assertEqual(answer["kind"], f"media:{content_type.split('/')[0]}")
        self.assertEqual(Handout.objects.count(), self.handouts)
        self.assertFalse(TokenLink.objects.exists())

    def test_players_get_nothing_of_a_hidden_upload(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        files = {
            "image": lambda: image_file((60, 30), "secret.png"),
            "media:audio": lambda: SimpleUploadedFile(
                "secret.ogg", media_bytes("audio/ogg"), "audio/ogg"
            ),
            "media:video": lambda: SimpleUploadedFile(
                "secret.webm", media_bytes("video/webm"), "video/webm"
            ),
        }
        for kind, file in files.items():
            for keep in ({}, {"keep_library": "adventure", "keep_as": "handout"}):
                with self.subTest(kind=kind, keep=bool(keep)):
                    response = self.upload(
                        file(), name="The traitor", hidden="true", **keep
                    )
                    self.assertEqual(response.status_code, 201, response.content)
                    answer = response.json()
                    self.assertEqual((answer["kind"], answer["hidden"]), (kind, True))
                    self.assertEqual("kept" in answer, bool(keep) and kind == "image")
                    (message,) = gm.receive_all()
                    self.assertEqual(message["object"]["id"], answer["id"])
                    # Not one message, whatever its type.
                    self.assertEqual(player.receive_all(), [])
        # Nor does a player who joins later find them.
        late = self.sockets.open(self.table, self.player, b"en")
        late.connect()
        state = json.dumps(late.receive_json_from())
        for obj in TableObject.objects.all():
            self.assertNotIn(str(obj.pk), state)
            self.assertNotIn(Path(obj.file.name).name, state)
        self.assertNotIn("The traitor", state)
        # Shown, it arrives with its file.
        with self.captureOnCommitCallbacks(execute=True):
            api.update_object(self.table, obj.pk, {"hidden": False})
        (message,) = [m for m in player.receive_all() if m["type"] == "object.upserted"]
        self.assertEqual(message["object"]["url"], obj.file.url)

    def test_players_get_nothing_of_a_hosts_hidden_upload(self):
        player = self.join(self.player)
        fields = {"kind": "image", "name": "The traitor", "hidden": True}
        api.docs.check_upload(self.table, fields)
        with self.captureOnCommitCallbacks(execute=True):
            obj = api.docs.upload(
                self.table, self.gm, fields, image_file((60, 30), "a.png"), "a.png"
            )
        self.assertTrue(obj.hidden)
        self.assertEqual(player.receive_all(), [])

    def test_an_upload_is_visible_unless_hidden_says_so(self):
        for data in ({}, {"hidden": ""}, {"hidden": "false"}):
            with self.subTest(data=data):
                self.assertIs(self.upload(**data).json()["hidden"], False)

    def test_an_unknown_value_of_hidden_makes_nothing(self):
        for value in ("1", "True", "yes"):
            with self.subTest(value=value):
                self.assert_nothing_made(
                    self.upload(hidden=value), 400, "payload.invalid"
                )

    def test_a_keep_the_table_has_no_place_for_is_refused_and_makes_nothing(self):
        cases = (
            ({"keep_as": "handout"}, 400, "payload.invalid"),
            ({"keep_as": "handout", "keep_library": "nowhere"}, 404, "object.unknown"),
            ({"keep_as": "scene", "keep_library": "adventure"}, 400, "payload.invalid"),
            # The world library keeps nothing.
            ({"keep_as": "handout", "keep_library": "world"}, 400, "payload.invalid"),
        )
        for data, status, code in cases:
            with self.subTest(data=data):
                self.assert_nothing_made(self.upload(**data), status, code)

    def test_the_librarys_refusals_leave_neither_object_nor_item(self):
        keep = {"keep_library": "adventure", "keep_as": "handout"}
        with mock.patch.object(
            standin_host.AdventureLibrary, "keep_as", return_value=None
        ):
            self.assert_nothing_made(self.upload(**keep), 400, "payload.invalid")
        with mock.patch(
            "taflor_server.testing.standin.host.ContentFile", side_effect=OSError
        ):
            response = self.upload(**keep)
        self.assert_nothing_made(response, 400, "payload.invalid")
        self.assertEqual(response.json()["error"], "The picture could not be read.")
        # Refused after the library stored its copy: the copy goes with the rollback.
        keep_as = standin_host.AdventureLibrary.keep_as

        def keep_then_refuse(library, *args):
            keep_as(library, *args)
            self.assertGreater(len(self.stored_files()), len(self.files) + 1)
            raise api.KeepRefused("Refused after keeping.")

        with mock.patch.object(
            standin_host.AdventureLibrary, "keep_as", keep_then_refuse
        ):
            self.assert_nothing_made(self.upload(**keep), 400, "payload.invalid")
        Plot.objects.all().delete()
        self.handouts = self.locations = 0
        self.files = self.stored_files()
        response = self.upload(**keep)
        self.assert_nothing_made(response, 400, "payload.invalid")
        self.assertEqual(response.json()["error"], "This table belongs to no plot.")

    def test_a_kind_that_keeps_no_battlemaps_keeps_an_upload_off_the_map_layer(self):
        kinds = [{"kind": "handout", "label": "Handout", "battlemaps": False}]
        keep = {"keep_library": "adventure", "keep_as": "handout"}
        with mock.patch.object(standin_host.AdventureLibrary, "keep_kinds", kinds):
            # An upload never lands on the map layer, so it is kept.
            response = self.upload(name="Poster", **keep)
            self.assertEqual(response.status_code, 201, response.content)
            self.assertEqual(response.json()["layer"], TableObject.LAYER_OBJECTS)
            self.assertEqual(response.json()["kept"]["kind"], "handout")
            # Should one go to the map layer, it is refused like the keep endpoint.
            request = RequestFactory().post("/", keep)
            with self.assertRaises(LibraryError) as refused:
                upload_keep(request, self.table, "image/png", TableObject.LAYER_MAP)
            self.assertEqual(refused.exception.code, "payload.invalid")
            self.assertEqual(refused.exception.status, 400)

    def test_keeping_the_uploaded_object_again_is_already_kept(self):
        answer = self.upload(
            name="Poster", keep_library="adventure", keep_as="handout"
        ).json()
        url = reverse(
            "table:library_action",
            kwargs={"pk": self.table.pk, "provider": "adventure", "action": "keep"},
        )
        response = self.client.post(
            url,
            {"object": answer["id"], "kind": "location", "name": "Other"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 409, response.content)
        refusal = response.json()
        self.assertEqual(refusal["code"], "keep.already")
        self.assertEqual(refusal["error"], 'This is kept already as "Poster".')
        handout = Handout.objects.get(name="Poster")
        self.assertEqual(refusal["kept"], {**answer["kept"], "url": handout.image.url})
        self.assertEqual(Location.objects.count(), self.locations)
