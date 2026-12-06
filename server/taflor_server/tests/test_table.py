import io
import json
import time
from unittest import mock
from urllib.parse import urlencode

from channels.routing import URLRouter
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import (
    SimpleTestCase,
    TestCase,
    TransactionTestCase,
    override_settings,
)
from django.urls import reverse
from PIL import Image, ImageFile

from taflor_server import api, operations
from taflor_server.consumers import VIEWER_MESSAGES, TableConsumer
from taflor_server.models import Table, TableObject
from taflor_server.permissions import DEFAULTS as PERMISSION_DEFAULTS
from taflor_server.routing import websocket_urlpatterns
from taflor_server.testing.fixtures import make_game
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import (
    IN_MEMORY_LAYERS,
    MEDIA_HEADS,
    WebsocketCommunicator,
    add_source,
    create_table_world,
    disconnect_sockets,
    image_bytes,
    make_public,
    media_bytes,
    stored_table_files,
)


class ConsumerLanguageTests(SimpleTestCase):
    def language(self, cookies=None, accept=None):
        consumer = TableConsumer()
        consumer.scope = {"cookies": cookies or {}, "headers": []}
        if accept is not None:
            consumer.scope["headers"].append((b"accept-language", accept))
        return consumer.get_language()

    @override_settings(LANGUAGE_CODE="de")
    def test_language_follows_cookie_then_accept_language(self):
        self.assertEqual(self.language(), "de")
        self.assertEqual(self.language(accept=b"en-US,en;q=0.9"), "en")
        self.assertEqual(self.language(accept=b"fr, *;q=0.5"), "de")
        self.assertEqual(self.language(accept=b"fr, en;q=0.5"), "en")
        self.assertEqual(
            self.language(cookies={"django_language": "en"}, accept=b"de"), "en"
        )
        self.assertEqual(
            self.language(cookies={"django_language": "xx"}, accept=b"en"), "en"
        )


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TableViewTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.detail_url = reverse("table:detail", kwargs={"pk": self.table.pk})
        self.upload_url = reverse("table:upload", kwargs={"pk": self.table.pk})

    def assert_status_by_user(self, method, url, expected, data=None):
        for name, user in (
            ("anonymous", None),
            ("stranger", self.stranger),
            ("player", self.player),
            ("gm", self.gm),
        ):
            with self.subTest(user=name):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                response = getattr(self.client, method)(url, data or {})
                self.assertEqual(response.status_code, expected[name])

    def test_only_the_gm_uploads_and_opens_the_gm_endpoints(self):
        # Only the GM uploads; the GM endpoints stay closed to everyone else.
        make_public(self)
        for user in (None, self.stranger, self.player):
            self.client.logout()
            if user:
                self.client.force_login(user)
            response = self.upload(image_bytes(), "a.png", "image/png")
            self.assertEqual(response.status_code, 403)
        self.assertFalse(self.table.tableobject_set.exists())
        urls = [
            reverse(f"table:{name}", kwargs={"pk": self.table.pk})
            for name in ("sources", "props")
        ]
        for user in (None, self.stranger, self.player):
            for url in urls:
                with self.subTest(user=user, url=url):
                    self.client.logout()
                    if user:
                        self.client.force_login(user)
                    self.assertEqual(self.client.get(url).status_code, 403)
            for name in ("upload", "cloth"):
                with self.subTest(user=user, url=name):
                    url = reverse(f"table:{name}", kwargs={"pk": self.table.pk})
                    self.assertEqual(self.client.post(url).status_code, 403)

    def test_create_table_rejects_an_empty_name(self):
        table = operations.create_table(self.game, "Tavern", self.gm)
        self.assertEqual((table.game, table.name), (self.game, "Tavern"))
        with self.assertRaises(ValidationError):
            operations.create_table(self.game, "", self.gm)
        self.assertEqual(self.game.tables.count(), 2)

    def config(self, response):
        return json.loads(
            response.content.decode()
            .split('<script id="table-config" type="application/json">')[1]
            .split("</script>")[0]
        )

    def roles_by_user(self):
        roles = {}
        for name, user in (
            ("anonymous", None),
            ("stranger", self.stranger),
            ("player", self.player),
            ("gm", self.gm),
        ):
            self.client.logout()
            if user:
                self.client.force_login(user)
            response = self.client.get(self.detail_url)
            roles[name] = (
                response.status_code,
                self.config(response)["identity"]["me"]["role"],
            )
        return roles

    def test_detail_gives_everyone_their_role(self):
        make_public(self)
        self.assertEqual(
            self.roles_by_user(),
            {
                "anonymous": (200, "viewer"),
                "stranger": (200, "viewer"),
                "player": (200, "player"),
                "gm": (200, "gm"),
            },
        )

        # The player's client config.
        self.client.force_login(self.player)
        config = self.config(self.client.get(self.detail_url))
        self.assertEqual(config["table_id"], self.table.pk)
        self.assertEqual(
            config["identity"]["me"],
            {"userId": self.player.pk, "role": "player", "name": self.player.username},
        )
        self.assertEqual(config["ws_url"], f"ws://testserver/ws/table/{self.table.pk}/")
        self.assertEqual(config["host"]["files"]["uploadUrl"], self.upload_url)
        self.assertTrue(config["csrf_token"])
        self.assertEqual(config["host"]["files"]["maxUploadMb"], 50)
        # The host's members, the roll log of its "rolls" capability.
        self.assertEqual(
            config["identity"]["members"],
            [
                {"userId": self.gm.pk, "name": self.gm.username, "role": "gm"},
                {
                    "userId": self.player.pk,
                    "name": self.player.username,
                    "role": "player",
                },
                {
                    "userId": self.other_player.pk,
                    "name": self.other_player.username,
                    "role": "player",
                },
            ],
        )
        self.assertEqual(config["identity"]["gmIds"], [self.gm.pk])
        self.assertEqual(
            config["host"]["rolls"],
            {"url": reverse("table:dice_log", kwargs={"pk": self.table.pk})},
        )
        # Without the "rolls" capability there is no roll log.
        capabilities = self.host.table_capabilities(self.table)
        self.host.capabilities[self.table.pk] = capabilities - {"rolls"}
        config = self.config(self.client.get(self.detail_url))
        self.assertNotIn("rolls", config["host"])
        del self.host.capabilities[self.table.pk]
        # Viewers get no member details; anonymous ones a login URL back here.
        self.client.force_login(self.stranger)
        config = self.config(self.client.get(self.detail_url))
        self.assertEqual(config["identity"]["members"], [])
        self.assertEqual(config["identity"]["gmIds"], [])
        self.assertNotIn("loginUrl", config["identity"])
        self.client.logout()
        identity = self.config(self.client.get(self.detail_url))["identity"]
        self.assertEqual(identity["me"], {"userId": None, "role": "viewer", "name": ""})
        self.assertEqual(
            identity["loginUrl"],
            "/accounts/login/?" + urlencode({"next": self.detail_url}),
        )

        make_public(self, False)
        self.assertEqual(
            self.roles_by_user(),
            {
                "anonymous": (403, "denied"),
                "stranger": (403, "denied"),
                "player": (200, "player"),
                "gm": (200, "gm"),
            },
        )
        # The denied page hides the table.
        self.client.force_login(self.stranger)
        response = self.client.get(self.detail_url)
        self.assertNotContains(response, "Ruins", status_code=403)
        config = self.config(response)
        self.assertEqual(set(config), {"table_id", "identity", "labels", "debug"})
        self.assertEqual(
            config["identity"],
            {
                "me": {
                    "userId": self.stranger.pk,
                    "role": "denied",
                    "name": self.stranger.username,
                }
            },
        )

    def upload(self, content, name, content_type, **data):
        return self.client.post(
            self.upload_url,
            {"file": SimpleUploadedFile(name, content, content_type), **data},
        )

    def stored_image(self, response):
        self.assertEqual(response.status_code, 201)
        obj = TableObject.objects.get(pk=response.json()["id"])
        return Image.open(obj.file.open("rb"))

    @override_settings(TABLE_MAX_IMAGE_PX=400)
    def test_large_images_are_downscaled_keeping_format(self):
        self.client.force_login(self.gm)
        png = self.upload(image_bytes((800, 100), mode="RGBA"), "map.png", "image/png")
        with self.stored_image(png) as image:
            self.assertEqual(
                (image.format, image.mode, image.size), ("PNG", "RGBA", (400, 50))
            )
        self.assertEqual((png.json()["width"], png.json()["height"]), (400, 50))

        jpeg = self.upload(image_bytes((100, 1000), "JPEG"), "map.jpg", "image/jpeg")
        with self.stored_image(jpeg) as image:
            self.assertEqual((image.format, image.size), ("JPEG", (40, 400)))

        webp = self.upload(image_bytes((500, 500), "WEBP"), "map.webp", "image/webp")
        with self.stored_image(webp) as image:
            self.assertEqual((image.format, image.size), ("WEBP", (400, 400)))

        palette = Image.new("P", (600, 300))
        palette.info["transparency"] = 0
        buffer = io.BytesIO()
        palette.save(buffer, format="PNG", transparency=0)
        response = self.upload(buffer.getvalue(), "p.png", "image/png")
        with self.stored_image(response) as image:
            self.assertEqual((image.mode, image.size), ("RGBA", (400, 200)))

        # A large JPEG is decoded at reduced size.
        from PIL.JpegImagePlugin import JpegImageFile

        with mock.patch.object(
            JpegImageFile, "draft", autospec=True, side_effect=JpegImageFile.draft
        ) as draft:
            response = self.upload(
                image_bytes((1700, 900), "JPEG"), "a.jpg", "image/jpeg"
            )
        # Our call, before Pillow's own thumbnail() may draft again.
        self.assertEqual(draft.call_args_list[0].args[2], (400, 400))
        with self.stored_image(response) as image:
            self.assertEqual((image.format, image.size), ("JPEG", (400, 212)))

        # Upright images are not transposed.
        exif = Image.Exif()
        exif[0x0112] = 1
        for content in (
            image_bytes((800, 100), "JPEG"),
            image_bytes((800, 100), "JPEG", exif=exif.tobytes()),
        ):
            with mock.patch(
                "taflor_server.uploads.ImageOps.exif_transpose"
            ) as transpose:
                response = self.upload(content, "map.jpg", "image/jpeg")
            transpose.assert_not_called()
            with self.stored_image(response) as image:
                self.assertEqual(image.size, (400, 50))

    @override_settings(TABLE_MAX_IMAGE_PX=400)
    def test_small_and_animated_images_are_stored_unchanged(self):
        self.client.force_login(self.gm)
        content = image_bytes((300, 200), "JPEG")
        response = self.upload(content, "small.jpg", "image/jpeg")
        obj = TableObject.objects.get(pk=response.json()["id"])
        self.assertEqual(obj.file.open("rb").read(), content)

        frames = [Image.new("RGB", (500, 100), color) for color in ("red", "blue")]
        buffer = io.BytesIO()
        frames[0].save(buffer, format="GIF", save_all=True, append_images=frames[1:])
        response = self.upload(buffer.getvalue(), "anim.gif", "image/gif")
        with self.stored_image(response) as image:
            self.assertEqual((image.size, image.n_frames), ((500, 100), 2))

    def test_decompression_bombs_are_refused_before_decoding(self):
        self.client.force_login(self.gm)
        self.client.defaults["HTTP_ACCEPT_LANGUAGE"] = "en"
        buffer = io.BytesIO()
        Image.new("1", (12000, 12000)).save(buffer, format="PNG", optimize=True)
        self.assertLess(len(buffer.getvalue()), 100_000)
        with (
            mock.patch("taflor_server.uploads.ImageOps.exif_transpose") as transpose,
            mock.patch.object(ImageFile.ImageFile, "load") as load,
        ):
            response = self.upload(buffer.getvalue(), "bomb.png", "image/png")
            transpose.assert_not_called()
            load.assert_not_called()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["error"], "The image has more than 64 megapixels."
        )
        self.assertFalse(TableObject.objects.exists())

        # The pixel limit is inclusive.
        with self.settings(TABLE_MAX_IMAGE_PIXELS=100 * 100):
            ok = self.upload(image_bytes((100, 100)), "ok.png", "image/png")
            self.assertEqual(ok.status_code, 201)
            too_big = self.upload(image_bytes((101, 100)), "big.png", "image/png")
            self.assertEqual(too_big.status_code, 400)

    def test_exif_orientation_is_applied(self):
        self.client.force_login(self.gm)
        exif = Image.Exif()
        exif[0x0112] = 6  # rotated 90° clockwise
        content = image_bytes((40, 20), "JPEG", exif=exif.tobytes())
        response = self.upload(content, "photo.jpg", "image/jpeg")
        self.assertEqual(
            (response.json()["width"], response.json()["height"]), (20, 40)
        )
        with self.stored_image(response) as image:
            self.assertEqual(image.size, (20, 40))
            self.assertEqual(image.getexif().get(0x0112, 1), 1)

    def test_too_large_upload_is_rejected_before_reading_the_body(self):
        self.client.force_login(self.gm)
        # A failed save leaves no file.
        before = stored_table_files()
        with (
            mock.patch.object(TableObject, "save", side_effect=RuntimeError("db")),
            self.assertRaises(RuntimeError),
        ):
            self.upload(image_bytes(), "a.png", "image/png")
        self.assertEqual(stored_table_files(), before)
        self.assertFalse(TableObject.objects.exists())

        huge = str(60 * 1024 * 1024)
        with mock.patch(
            "django.http.request.HttpRequest._load_post_and_files"
        ) as parse:
            response = self.client.post(
                self.upload_url,
                {"file": SimpleUploadedFile("a.png", image_bytes(), "image/png")},
                CONTENT_LENGTH=huge,
            )
            self.assertEqual(response.status_code, 413)
            self.assertIn("50", response.json()["error"])
            parse.assert_not_called()
        self.client.force_login(self.player)
        response = self.client.post(self.upload_url, {}, CONTENT_LENGTH=huge)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(TableObject.objects.exists())

    def test_upload_rejects_other_files(self):
        self.client.force_login(self.gm)
        for content, content_type in (
            (b"<script>alert(1)</script>", "text/html"),
            (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml"),
            (b"not an image", "image/png"),
            (b"%PDF-1.4", "application/pdf"),
        ):
            with self.subTest(content_type=content_type):
                response = self.upload(content, "file", content_type)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post(self.upload_url).status_code, 400)
        self.assertFalse(TableObject.objects.exists())

        # Media content must match its type.
        for content_type in MEDIA_HEADS:
            with self.subTest(content_type=content_type):
                response = self.upload(media_bytes(content_type), "clip", content_type)
                self.assertEqual(response.status_code, 201)
        self.assertEqual(TableObject.objects.count(), len(MEDIA_HEADS))
        for content, content_type in (
            (b"<html><script>alert(1)</script></html>", "video/mp4"),
            (media_bytes("audio/ogg"), "video/mp4"),
            (media_bytes("video/mp4"), "audio/mpeg"),
            (media_bytes("audio/aac"), "audio/mpeg"),
            (media_bytes("audio/mp3"), "audio/aac"),
            (b"RIFF\x24\x08\x00\x00AVI LIST", "audio/wav"),
            (b"", "audio/flac"),
        ):
            with self.subTest(content=content[:12], content_type=content_type):
                response = self.upload(content, "clip", content_type)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(TableObject.objects.count(), len(MEDIA_HEADS))

        # Uploaded media start stopped, with a server stamp.
        before = time.time() * 1000
        video = self.upload(media_bytes("video/webm"), "clip.webm", "video/webm").json()
        audio = self.upload(media_bytes("audio/ogg"), "drone.ogg", "audio/ogg").json()
        image = self.upload(image_bytes(), "a.png", "image/png").json()
        for obj, size in ((video, (480, 270)), (audio, (320, 112))):
            playback = obj["data"]["playback"]
            self.assertEqual((obj["width"], obj["height"]), size)
            self.assertEqual(
                {k: v for k, v in playback.items() if k != "updated_at"},
                {"playing": False, "loop": False, "volume": 0.8, "position": 0},
            )
            self.assertGreaterEqual(playback["updated_at"], before // 1)
        self.assertEqual(image["data"], {})

    def test_upload_rejects_invalid_position(self):
        self.client.force_login(self.gm)
        for position in ("nan", "inf", "east"):
            response = self.upload(image_bytes(), "a.png", "image/png", x=position)
            self.assertEqual(response.status_code, 400)

        # A valid upload is centred on its position, scaled to world size.
        response = self.upload(
            image_bytes((2048, 1024)),
            "Map of <ruins>.html",
            "image/png",
            x="40",
            y="-5",
        )
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data["kind"], "image")
        self.assertEqual(data["name"], "Map of <ruins>")
        self.assertEqual((data["width"], data["height"]), (1024, 512))
        self.assertEqual((data["x"], data["y"]), (40 - 512, -5 - 256))
        self.assertTrue(data["url"].endswith(".png"))
        obj = TableObject.objects.get()
        self.assertEqual(str(obj.pk), data["id"])
        self.assertTrue(obj.file.name.startswith(f"table/{self.table.pk}/"))
        self.assertEqual(obj.created_by, self.gm)

        # Uploads still require the CSRF token.
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.gm)
        client.get(self.detail_url)
        token = client.cookies["csrftoken"].value

        def post(**headers):
            return client.post(
                self.upload_url,
                {"file": SimpleUploadedFile("a.png", image_bytes(), "image/png")},
                **headers,
            )

        self.assertEqual(post().status_code, 403)
        self.assertEqual(TableObject.objects.count(), 1)
        self.assertEqual(post(HTTP_X_CSRFTOKEN=token).status_code, 201)

    @override_settings(TABLE_MAX_UPLOAD_MB=0)
    def test_upload_enforces_size_limit(self):
        self.client.force_login(self.gm)
        response = self.upload(image_bytes(), "a.png", "image/png")
        self.assertEqual(response.status_code, 413)
        self.assertFalse(TableObject.objects.exists())


def create_consumer_world(test):
    """The table world with a visible, a hidden and a player's object."""
    create_table_world(test)
    test.visible = TableObject.objects.create(
        table=test.table, kind="image", name="Visible", z=1
    )
    test.hidden = TableObject.objects.create(
        table=test.table, kind="image", name="Secret", hidden=True, z=2
    )
    test.controlled = TableObject.objects.create(
        table=test.table, kind="token", name="Hero", z=3
    )
    test.controlled.controlled_by.add(test.player)


@disconnect_sockets
@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class TableConsumerOriginTests(TransactionTestCase):
    """Through the routing, which checks the origin."""

    def setUp(self):
        create_consumer_world(self)
        self.sockets = []

    async def connect(self, user, origin=b"http://testserver", language=b"en"):
        # Messages are asserted in English, whatever the default language.
        headers = [(b"accept-language", language)]
        if origin:
            headers.append((b"origin", origin))
        socket = WebsocketCommunicator(
            URLRouter(websocket_urlpatterns),
            f"/ws/table/{self.table.pk}/",
            headers=headers,
        )
        socket.scope["user"] = user
        connected, _code = await socket.connect()
        if connected:
            self.sockets.append(socket)
        return connected, socket

    async def assert_denied(self, user):
        """Accepted and closed at once with 4403, so the client sees why."""
        connected, socket = await self.connect(user)
        self.assertTrue(connected)
        self.assertEqual(
            await socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )

    async def test_strangers_and_foreign_origins_are_rejected(self):
        # The game is not public: strangers may not watch.
        for user in (AnonymousUser(), self.stranger):
            with self.subTest(user=user):
                await self.assert_denied(user)
        connected, _socket = await self.connect(self.gm, origin=b"http://evil.test")
        self.assertFalse(connected)
        connected, _socket = await self.connect(self.gm, origin=None)
        self.assertFalse(connected)


class TableConsumerTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_consumer_world(cls)

    def connect(self, user, language=b"en"):
        socket = self.sockets.open(self.table, user, language=language)
        connected, _code = socket.connect()
        return connected, socket

    def join(self, user, language=b"en"):
        connected, socket = self.connect(user, language=language)
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def get(self, obj):
        return TableObject.objects.get(pk=obj.pk)

    def unseat(self, user):
        """Take ``user``'s seat at the table, for this test only."""
        seats = self.host.seats[self.table.pk]
        self.addCleanup(seats.__setitem__, user.pk, seats.pop(user.pk))

    def assert_denied(self, user):
        """Accepted and closed at once with 4403, so the client sees why."""
        connected, socket = self.connect(user)
        self.assertTrue(connected)
        self.assertEqual(
            socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )

    def test_unknown_table_is_rejected(self):
        socket = self.sockets.open(Table(pk=999999), self.gm, language=None)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        self.assertEqual(
            socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )

    def test_state_on_connect_hides_hidden_objects_from_players(self):
        _gm, gm_state = self.join(self.gm)
        self.assertEqual(
            gm_state["me"],
            {
                "user_id": self.gm.pk,
                "is_gm": True,
                "role": "gm",
                "presence_key": f"u{self.gm.pk}",
            },
        )
        self.assertEqual(
            gm_state["table"],
            {
                "id": self.table.pk,
                "name": "Ruins",
                "settings": {
                    "background_color": "#1b1d22",
                    "cloth_image_url": None,
                    "pattern": {
                        "enabled": False,
                        "key": "cloth-patterns:linen",
                        "color": None,
                        "opacity": 0.3,
                        "scale": 1.0,
                    },
                    "grid_defaults": {
                        "size": 64,
                        "color": "#000000",
                        "opacity": 0.4,
                        "unit": "m",
                        "amount": 1,
                    },
                    "start_view": None,
                    "effect": {"kind": "none", "layer": "below", "intensity": 0.6},
                    "player_permissions": PERMISSION_DEFAULTS,
                    "cursors": True,
                    "unset": [
                        "pattern.enabled",
                        "pattern.key",
                        "pattern.color",
                        "pattern.opacity",
                        "pattern.scale",
                    ],
                },
                "ext": {},
            },
        )
        self.assertEqual(
            [obj["name"] for obj in gm_state["objects"]], ["Visible", "Secret", "Hero"]
        )

        _player, player_state = self.join(self.player)
        self.assertEqual(
            player_state["me"],
            {
                "user_id": self.player.pk,
                "is_gm": False,
                "role": "player",
                "presence_key": f"u{self.player.pk}",
            },
        )
        self.assertEqual(
            [obj["name"] for obj in player_state["objects"]], ["Visible", "Hero"]
        )
        hero = player_state["objects"][1]
        self.assertEqual(hero["id"], str(self.controlled.pk))
        self.assertEqual(hero["controlled_by"], [self.player.pk])
        self.assertEqual(
            set(hero),
            {
                "id", "kind", "name", "x", "y", "width", "height", "rotation", "z",
                "layer", "hidden", "fogged", "locked", "url", "controlled_by",
                "source", "owner", "data", "meta",
            },
        )  # fmt: skip

    def test_viewers_see_what_players_see(self):
        make_public(self)
        for user in (AnonymousUser(), self.stranger):
            with self.subTest(user=user):
                _viewer, state = self.join(user)
                me = dict(state["me"])
                self.assertTrue(me.pop("presence_key"))
                self.assertEqual(
                    me, {"user_id": user.pk, "is_gm": False, "role": "viewer"}
                )
                self.assertEqual(
                    [obj["name"] for obj in state["objects"]], ["Visible", "Hero"]
                )

    def test_viewers_receive_live_changes_but_no_hidden_objects(self):
        make_public(self)
        gm, _ = self.join(self.gm)
        viewer, _ = self.join(self.stranger)
        for obj, x in ((self.hidden, 7), (self.visible, 8)):
            gm.send_json_to(
                {"type": "object.update", "id": str(obj.pk), "patch": {"x": x}}
            )
            gm.receive_json_from()
        message = viewer.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["id"], str(self.visible.pk))
        self.assertTrue(viewer.receive_nothing())

    def test_viewers_cannot_send_anything(self):
        make_public(self)
        gm, _ = self.join(self.gm)
        viewer, _ = self.join(self.stranger)
        # A heartbeat is no change (see test_presence).
        for message_type in set(TableConsumer.handlers) - set(VIEWER_MESSAGES):
            with self.subTest(message_type=message_type):
                viewer.send_json_to(
                    {
                        "type": message_type,
                        "id": str(self.visible.pk),
                        "patch": {"x": 99},
                        "kind": "note",
                        "x": 0,
                        "y": 0,
                    }
                )
                self.assertEqual(
                    viewer.receive_json_from(),
                    {
                        "type": "error",
                        "code": "role.viewer",
                        "message": "viewers cannot change the table",
                        "id": str(self.visible.pk),
                    },
                )
        self.assertTrue(gm.receive_nothing())
        self.assertEqual((self.get(self.visible)).x, 0)
        self.assertEqual(TableObject.objects.count(), 3)

    def test_viewers_are_closed_once_the_game_is_no_longer_public(self):
        make_public(self)
        viewer, _ = self.join(self.stranger)
        make_public(self, False)
        with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0):
            viewer.send_json_to({"type": "ping", "x": 0, "y": 0})
            self.assertEqual(
                viewer.receive_json_from(),
                {
                    "type": "error",
                    "code": "role.denied",
                    "message": "not a member of this table",
                },
            )
            self.assertEqual(
                viewer.receive_output(), {"type": "websocket.close", "code": 4403}
            )
        self.assert_denied(self.stranger)

    def test_a_host_that_reads_the_table_it_gets_sees_update_game(self):
        # A host's recheck_role reads ``table.game.public_view`` as it gets it:
        # the core reads that field afresh for each check.
        make_public(self)
        viewer, _ = self.join(self.stranger)
        api.update_game(self.game, public_view=False)
        with (
            mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0),
            mock.patch.object(
                type(self.host),
                "recheck_role",
                lambda host, table, user, role: host.role_for(table, user),
            ),
        ):
            viewer.send_json_to({"type": "ping", "x": 0, "y": 0})
            self.assertEqual(viewer.receive_json_from()["code"], "role.denied")
            self.assertEqual(
                viewer.receive_output(), {"type": "websocket.close", "code": 4403}
            )

    def test_player_moves_controlled_object(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        player.send_json_to(
            {
                "type": "object.update",
                "id": str(self.controlled.pk),
                "patch": {"x": 10, "y": 20.5, "rotation": 90, "width": 50},
            }
        )
        for socket in (gm, player):
            message = socket.receive_json_from()
            self.assertEqual(message["type"], "object.upserted")
            self.assertEqual(message["object"]["x"], 10)
            self.assertEqual(message["object"]["width"], 50)
            # Who moved it, for the trail in the mover's colour and style.
            self.assertEqual(message["by"], self.player.pk)
        obj = self.get(self.controlled)
        self.assertEqual((obj.x, obj.y, obj.rotation), (10, 20.5, 90))

        # The GM moving the player's object is named as its mover, too.
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.controlled.pk),
                "patch": {"x": 30},
            }
        )
        for socket in (gm, player):
            message = socket.receive_json_from()
            self.assertEqual(message["object"]["x"], 30)
            self.assertEqual(message["by"], self.gm.pk)

    def test_player_moves_token_of_own_character(self):
        # Its owner controls it without being in controlled_by.
        TableObject.objects.filter(pk=self.visible.pk).update(
            kind="token", source=self.character.as_dict()
        )
        player, _ = self.join(self.player)
        player.send_json_to(
            {"type": "object.update", "id": str(self.visible.pk), "patch": {"x": 5}}
        )
        message = player.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual((self.get(self.visible)).x, 5)

    def test_player_may_not_move_other_objects(self):
        locked = TableObject.objects.create(table=self.table, kind="token", locked=True)
        locked.controlled_by.add(self.player)
        self.hidden.controlled_by.add(self.player)
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        for obj, message, code in (
            (self.visible, "not allowed to move this object", "role.denied"),
            (locked, "not allowed to move this object", "object.locked"),
            (self.hidden, "unknown object", "object.unknown"),
        ):
            for message_type in ("object.update", "object.preview"):
                with self.subTest(obj=obj.name, type=message_type):
                    player.send_json_to(
                        {"type": message_type, "id": str(obj.pk), "patch": {"x": 99}}
                    )
                    error = player.receive_json_from()
                    self.assertEqual(
                        error,
                        {
                            "type": "error",
                            "code": code,
                            "message": message,
                            "id": str(obj.pk),
                        },
                    )
        self.assertTrue(gm.receive_nothing())
        self.assertEqual((self.get(self.visible)).x, 0)
        self.assertEqual((self.get(locked)).x, 0)

    def test_player_may_only_change_transform_fields(self):
        player, _ = self.join(self.player)
        for patch in (
            {"name": "Renamed"},
            {"z": 10},
            {"data": {"note": "x"}},
            {"hidden": True},
            {"locked": True},
            {"layer": "map"},
            {"controlled_by": [self.other_player.pk]},
            {"x": 1, "hidden": True},
        ):
            with self.subTest(patch=patch):
                player.send_json_to(
                    {
                        "type": "object.update",
                        "id": str(self.controlled.pk),
                        "patch": patch,
                    }
                )
                error = player.receive_json_from()
                self.assertEqual(error["type"], "error")
                self.assertIn("not allowed to change", error["message"])
        obj = self.get(self.controlled)
        self.assertEqual((obj.name, obj.x, obj.hidden), ("Hero", 0, False))

    def test_invalid_patches_are_rejected(self):
        gm, _ = self.join(self.gm)
        for patch in (
            {"x": "east"},
            {"x": True},
            {"width": 0},
            {"x": 1e12},
            {"z": 1.5},
            {"layer": "sky"},
            {"hidden": "yes"},
            {"data": []},
            {"controlled_by": [self.stranger.pk]},
            {"unknown": 1},
            [],
        ):
            with self.subTest(patch=patch):
                gm.send_json_to(
                    {
                        "type": "object.update",
                        "id": str(self.visible.pk),
                        "patch": patch,
                    }
                )
                self.assertEqual((gm.receive_json_from())["type"], "error")
        gm.send_to(text_data="not json")
        self.assertEqual(
            gm.receive_json_from(),
            {"type": "error", "code": "json.invalid", "message": "invalid json"},
        )
        gm.send_json_to({"type": "object.update", "id": "nope", "patch": {}})
        self.assertEqual((gm.receive_json_from())["message"], "unknown object")
        gm.send_json_to({"type": "table.drop"})
        self.assertEqual((gm.receive_json_from())["message"], "unknown message type")

    def test_gm_updates_all_fields_and_merges_data(self):
        TableObject.objects.filter(pk=self.visible.pk).update(
            data={"grid": {"size": 50}, "border": "gold"}
        )
        gm, _ = self.join(self.gm)
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.visible.pk),
                "patch": {
                    "name": "Map",
                    "z": -4,
                    "layer": "map",
                    "locked": True,
                    "controlled_by": [self.player.pk, self.player.pk],
                    "data": {"grid": {"size": 70}},
                },
            }
        )
        obj = (gm.receive_json_from())["object"]
        self.assertEqual(obj["data"], {"grid": {"size": 70}, "border": "gold"})
        self.assertEqual(obj["controlled_by"], [self.player.pk])
        self.assertEqual((obj["name"], obj["z"], obj["layer"]), ("Map", -4, "map"))
        self.assertTrue(obj["locked"])

    def test_hiding_and_unhiding_reaches_players_as_delete_and_upsert(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        object_id = str(self.visible.pk)

        gm.send_json_to(
            {"type": "object.update", "id": object_id, "patch": {"hidden": True}}
        )
        self.assertTrue((gm.receive_json_from())["object"]["hidden"])
        self.assertEqual(
            player.receive_json_from(),
            {"type": "object.deleted", "id": object_id},
        )

        # Changes to a hidden object stay with the GM.
        gm.send_json_to({"type": "object.update", "id": object_id, "patch": {"x": 300}})
        self.assertEqual((gm.receive_json_from())["object"]["x"], 300)
        gm.send_json_to(
            {"type": "object.preview", "id": object_id, "patch": {"x": 310}}
        )
        self.assertTrue(player.receive_nothing())
        self.assertTrue(gm.receive_nothing())

        gm.send_json_to(
            {"type": "object.update", "id": object_id, "patch": {"hidden": False}}
        )
        gm.receive_json_from()
        message = player.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["x"], 300)
        self.assertFalse(message["object"]["hidden"])

    def test_preview_goes_to_others_without_persisting(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        other, _ = self.join(self.other_player)
        player.send_json_to(
            {
                "type": "object.preview",
                "id": str(self.controlled.pk),
                "patch": {"x": 7, "y": 8},
            }
        )
        expected = {
            "type": "object.preview",
            "id": str(self.controlled.pk),
            "patch": {"x": 7.0, "y": 8.0},
            "by": self.player.pk,
        }
        self.assertEqual(gm.receive_json_from(), expected)
        self.assertEqual(other.receive_json_from(), expected)
        self.assertTrue(player.receive_nothing())
        self.assertEqual((self.get(self.controlled)).x, 0)

        gm.send_json_to(
            {"type": "object.preview", "id": str(self.visible.pk), "patch": {"z": 3}}
        )
        self.assertEqual((gm.receive_json_from())["type"], "error")

    def test_gm_creates_objects_with_server_ids(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        gm.send_json_to(
            {
                "type": "object.create",
                "kind": "note",
                "x": 12,
                "y": 34,
                "data": {"text": "Hello"},
            }
        )
        created = (gm.receive_json_from())["object"]
        self.assertEqual(
            player.receive_json_from(),
            {"type": "object.upserted", "object": created},
        )
        self.assertEqual(created["kind"], "note")
        self.assertEqual(created["layer"], "objects")
        self.assertEqual(created["z"], 4)
        self.assertEqual(created["data"], {"text": "Hello"})
        obj = TableObject.objects.get(pk=created["id"])
        self.assertEqual(obj.created_by_id, self.gm.pk)

        gm.send_json_to(
            {"type": "object.create", "kind": "token", "hidden": True,
             "source": self.character.as_dict()}
        )  # fmt: skip
        token = (gm.receive_json_from())["object"]
        self.assertEqual(token["layer"], "tokens")
        self.assertEqual(token["source"], self.character.as_dict())
        self.assertTrue(player.receive_nothing())

        unknown = {**self.character.as_dict(), "id": "999999"}
        for message in (
            {"type": "object.create", "kind": "note", "id": "chosen-by-client"},
            {"type": "object.create", "kind": "image"},
            {"type": "object.create", "kind": "token", "source": unknown},
        ):
            with self.subTest(message=message):
                gm.send_json_to(message)
                self.assertEqual((gm.receive_json_from())["type"], "error")

        player.send_json_to({"type": "object.create", "kind": "note"})
        self.assertEqual(
            (player.receive_json_from())["message"],
            "only the game master may do this",
        )

    def test_delete_is_gm_only_and_hidden_deletes_stay_with_gm(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        player.send_json_to({"type": "object.delete", "id": str(self.controlled.pk)})
        self.assertEqual((player.receive_json_from())["type"], "error")

        gm.send_json_to({"type": "object.delete", "id": str(self.hidden.pk)})
        self.assertEqual(
            gm.receive_json_from(),
            {"type": "object.deleted", "id": str(self.hidden.pk)},
        )
        self.assertTrue(player.receive_nothing())

        gm.send_json_to({"type": "object.delete", "id": str(self.visible.pk)})
        for socket in (gm, player):
            self.assertEqual(
                socket.receive_json_from(),
                {"type": "object.deleted", "id": str(self.visible.pk)},
            )
        remaining = list(TableObject.objects.values_list("name", flat=True))
        self.assertEqual(remaining, ["Hero"])

    def test_upload_is_broadcast_to_connected_clients(self):
        player, _ = self.join(self.player)
        self.client.force_login(self.gm)
        with self.sockets.broadcasts():
            response = self.client.post(
                reverse("table:upload", kwargs={"pk": self.table.pk}),
                {"file": SimpleUploadedFile("a.png", image_bytes(), "image/png")},
            )
        self.assertEqual(response.status_code, 201)
        message = player.receive_json_from()
        self.assertEqual(
            message, {"type": "object.upserted", "object": response.json()}
        )

    def assert_still_serving(self, socket):
        socket.send_json_to(
            {"type": "object.update", "id": str(self.visible.pk), "patch": {"x": 1}}
        )
        message = socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")

    def test_malformed_messages_never_close_the_socket(self):
        gm, _ = self.join(self.gm)
        object_id = str(self.visible.pk)
        for text in (
            "[" * 100_000 + "]" * 100_000,
            '{"type": "object.update", "patch": '
            + '{"a":' * 50_000
            + "1"
            + "}" * 50_000
            + "}",
            "null",
            "[]",
            '"object.update"',
        ):
            with self.subTest(text=text[:40]):
                gm.send_to(text_data=text)
                self.assertEqual((gm.receive_json_from())["type"], "error")
        for message in (
            {"type": ["object.update"]},
            {"type": {"a": 1}},
            {"type": "object.update", "id": {"a": 1}, "patch": {"x": 1}},
            {"type": "object.update", "id": 12, "patch": {"x": 1}},
            {"type": "object.update", "id": None, "patch": {"x": 1}},
            {"type": "object.update", "id": object_id, "patch": {"x": 10**400}},
            {"type": "object.update", "id": object_id, "patch": {"z": 10**30}},
            {"type": "object.update", "id": object_id, "patch": {"layer": ["map"]}},
            {"type": "object.update", "id": object_id, "patch": {"layer": {"a": 1}}},
            {"type": "object.update", "id": object_id, "patch": {"name": 5}},
            {
                "type": "object.update",
                "id": object_id,
                "patch": {"controlled_by": [[1]]},
            },
            {
                "type": "object.update",
                "id": object_id,
                "patch": {"controlled_by": [10**30]},
            },
            {
                "type": "object.update",
                "id": object_id,
                "patch": {"data": {"a": [[[[[[[[[[[[[[[[[[1]]]]]]]]]]]]]]]]]]}},
            },
            {
                "type": "object.update",
                "id": object_id,
                "patch": {"data": {"text": "x" * 70_000}},
            },
            {"type": "object.create", "kind": ["note"]},
            {"type": "object.create", "kind": "token", "source": "abc"},
            {"type": "object.create", "kind": "token", "source": {"a": 1}},
            {"type": "object.create", "kind": "token", "source": True},
            {"type": "object.create", "kind": "token", "source": [1]},
            {
                "type": "object.create",
                "kind": "token",
                "source": {"provider": "fake", "kind": "character", "id": 10**30},
            },
            {
                "type": "object.create",
                "kind": "token",
                "source": {"provider": "fake", "kind": ["foe"], "id": "1"},
            },
            {"type": "object.create", "kind": "token", "character_id": 1},
            {"type": "object.preview", "id": object_id, "patch": None},
            {"type": "object.delete", "id": ["x"]},
        ):
            with self.subTest(message=str(message)[:80]):
                gm.send_json_to(message)
                error = gm.receive_json_from()
                self.assertEqual(error["type"], "error")
                if message.get("id") == object_id:
                    self.assertEqual(error["id"], object_id)
                else:
                    self.assertNotIn("id", error)
        self.assert_still_serving(gm)
        self.assertEqual((self.get(self.visible)).name, "Visible")

    def test_unexpected_errors_are_reported_not_fatal(self):
        gm, _ = self.join(self.gm)
        with (
            mock.patch(
                "taflor_server.protocol.apply_patch", side_effect=RuntimeError("boom")
            ),
            self.assertLogs("taflor_server.consumers", "ERROR"),
        ):
            gm.send_json_to(
                {"type": "object.update", "id": str(self.visible.pk), "patch": {"x": 9}}
            )
            self.assertEqual(
                gm.receive_json_from(),
                {
                    "type": "error",
                    "code": "internal.error",
                    "message": "invalid message",
                    "id": str(self.visible.pk),
                },
            )
        self.assert_still_serving(gm)

    def test_playback_changes_are_stamped_with_server_time(self):
        TableObject.objects.filter(pk=self.visible.pk).update(
            kind="media:audio", data={"title": "Drone"}
        )
        gm, state = self.join(self.gm)
        player, _ = self.join(self.player)
        self.assertLessEqual(abs(state["server_time"] - time.time() * 1000), 5000)
        before = int(time.time() * 1000)
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.visible.pk),
                "patch": {
                    "data": {
                        "playback": {
                            "playing": True,
                            "loop": True,
                            "volume": 0.5,
                            "position": 12.5,
                            "updated_at": 1,
                        }
                    }
                },
            }
        )
        for socket in (gm, player):
            data = (socket.receive_json_from())["object"]["data"]
            self.assertEqual(data["title"], "Drone")
            self.assertGreaterEqual(data["playback"]["updated_at"], before)
            self.assertEqual(data["playback"]["position"], 12.5)
        stored = (self.get(self.visible)).data["playback"]
        self.assertGreaterEqual(stored["updated_at"], before)

        for playback in (
            "play",
            {"playing": "yes"},
            {"volume": 2},
            {"volume": -0.1},
            {"position": -1},
            {"position": True},
            {"speed": 2},
        ):
            with self.subTest(playback=playback):
                gm.send_json_to(
                    {
                        "type": "object.update",
                        "id": str(self.visible.pk),
                        "patch": {"data": {"playback": playback}},
                    }
                )
                self.assertEqual((gm.receive_json_from())["type"], "error")

        # A playback without a time gets the server's too.
        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(self.visible.pk),
                "patch": {"data": {"playback": {}}},
            }
        )
        updated = (gm.receive_json_from())["object"]
        self.assertGreaterEqual(updated["data"]["playback"]["updated_at"], before)

    def create(self, socket, **fields):
        socket.send_json_to({"type": "object.create", **fields})
        return socket.receive_json_from()

    def test_token_from_player_character(self):
        gm, _ = self.join(self.gm)
        message = self.create(
            gm, kind="token", x=500, y=300, source=self.character.as_dict()
        )
        token = message["object"]
        self.assertEqual(token["name"], "Player character")
        self.assertEqual(token["layer"], "tokens")
        self.assertEqual(token["source"], self.character.as_dict())
        # Its player controls it as the source's owner, not through controlled_by.
        self.assertEqual(
            token["owner"],
            {"user_ids": [self.player.pk], "frame_user_id": self.player.pk},
        )
        self.assertEqual(token["controlled_by"], [])
        self.assertIsNone(token["url"])
        self.assertEqual((token["width"], token["height"]), (64, 64))
        self.assertEqual((token["x"], token["y"]), (468, 268))

    def test_token_from_foe_with_overrides_and_image(self):
        wolf = add_source(
            self,
            "foe",
            "Wolf",
            image_url="/media/wolf.png",
            data={"health": {"value": 4, "max": 4}},
            mirrored_keys=("health",),
        )
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        message = self.create(
            gm,
            kind="token",
            x=0,
            y=0,
            source=wolf.as_dict(),
            name="Alpha",
            hidden=True,
            data={"shape": "square"},
        )
        token = message["object"]
        self.assertEqual(token["name"], "Alpha")
        self.assertEqual(token["source"], wolf.as_dict())
        self.assertIsNone(token["owner"])
        self.assertEqual(token["controlled_by"], [])
        self.assertEqual(token["url"], "/media/wolf.png")
        self.assertEqual(token["data"]["shape"], "square")
        self.assertEqual(token["data"]["health"]["value"], 4)
        self.assertTrue(player.receive_nothing())

        # The url is derived from the source, so it also reaches the next state.
        _, state = self.join(self.gm)
        urls = {obj["id"]: obj["url"] for obj in state["objects"]}
        self.assertEqual(urls[token["id"]], "/media/wolf.png")

    def test_token_takes_grid_cell_of_map_under_drop_point(self):
        def create_maps():
            TableObject.objects.create(
                table=self.table,
                kind="image",
                layer="map",
                z=-5,
                x=0,
                y=0,
                width=1000,
                height=1000,
                data={"grid": {"enabled": True, "size": 70}},
            )
            TableObject.objects.create(
                table=self.table,
                kind="image",
                layer="map",
                z=-4,
                x=0,
                y=0,
                width=200,
                height=200,
                data={"grid": {"enabled": False, "size": 30}},
            )
            # Rotated by 90 degrees: covers x 1450..1550, y 0..400.
            TableObject.objects.create(
                table=self.table,
                kind="image",
                layer="map",
                z=-3,
                x=1300,
                y=150,
                width=400,
                height=100,
                rotation=90,
                data={"grid": {"enabled": True, "size": 40}},
            )
            # A gridded image outside the map layer does not count.
            TableObject.objects.create(
                table=self.table,
                kind="image",
                layer="objects",
                z=9,
                x=0,
                y=0,
                width=1000,
                height=1000,
                data={"grid": {"enabled": True, "size": 10}},
            )

        create_maps()
        gm, _ = self.join(self.gm)
        for (x, y), size in (
            ((500, 500), 70),
            ((100, 100), 70),
            ((1500, 350), 40),
            ((1650, 200), 64),
            ((5000, 5000), 64),
        ):
            with self.subTest(point=(x, y)):
                token = (
                    self.create(
                        gm, kind="token", x=x, y=y, source=self.character.as_dict()
                    )
                )["object"]
                self.assertEqual((token["width"], token["height"]), (size, size))
                self.assertEqual((token["x"], token["y"]), (x - size / 2, y - size / 2))

        token = (self.create(gm, kind="token", x=500, y=500, width=30, height=20))[
            "object"
        ]
        self.assertEqual((token["width"], token["height"], token["x"]), (30, 20, 485))

    def test_token_source_must_belong_to_the_game(self):
        elsewhere = self.host.provider.add(make_game(), "character", "Stranger")
        gm, _ = self.join(self.gm)
        for source in (
            elsewhere.as_dict(),
            {"provider": "fake", "kind": "foe", "id": "999999"},
            {**self.character.as_dict(), "provider": "other"},
        ):
            with self.subTest(source=source):
                message = self.create(gm, kind="token", source=source)
                self.assertEqual(message["type"], "error")
        # Only tokens link a source.
        message = self.create(gm, kind="note", source=self.character.as_dict())
        self.assertEqual(message["type"], "error")
        self.assertEqual(
            TableObject.objects.filter(kind="token").count(),
            1,
        )

    def test_player_who_left_the_table_is_disconnected(self):
        make_public(self)
        player, _ = self.join(self.player)
        self.assert_still_serving_player(player)
        self.unseat(self.player)
        # Within the check interval the cached membership is used.
        self.assert_still_serving_player(player)
        with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0):
            player.send_json_to(
                {
                    "type": "object.preview",
                    "id": str(self.controlled.pk),
                    "patch": {"x": 1},
                }
            )
            self.assertEqual(
                player.receive_json_from(),
                {
                    "type": "error",
                    "code": "role.denied",
                    "message": "not a member of this table",
                },
            )
            # Still allowed to watch: an ordinary close, the client reconnects.
            self.assertEqual(player.receive_output(), {"type": "websocket.close"})
        _viewer, state = self.join(self.player)
        self.assertEqual(state["me"]["role"], "viewer")

    def test_player_who_left_a_private_table_is_denied(self):
        player, _ = self.join(self.player)
        self.unseat(self.player)
        with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0):
            player.send_json_to({"type": "ping", "x": 0, "y": 0})
            self.assertEqual(
                (player.receive_json_from())["message"],
                "not a member of this table",
            )
            self.assertEqual(
                player.receive_output(), {"type": "websocket.close", "code": 4403}
            )
        self.assert_denied(self.player)

    def assert_still_serving_player(self, socket):
        socket.send_json_to(
            {"type": "object.update", "id": str(self.controlled.pk), "patch": {"x": 2}}
        )
        self.assertEqual((socket.receive_json_from())["type"], "object.upserted")

    def test_errors_use_the_language_of_the_socket(self):
        from django.utils import translation

        english, _ = self.join(self.gm)
        connected, german = self.connect(self.player, language=b"de-DE,de")
        self.assertTrue(connected)
        german.receive_json_from()
        with mock.patch(
            "taflor_server.consumers._",
            side_effect=lambda text: translation.get_language(),
        ):
            for socket, language in ((english, "en"), (german, "de")):
                socket.send_json_to({"type": "table.drop"})
                message = socket.receive_json_from()
                self.assertEqual(message["message"], language)

    def test_player_who_left_the_table_stops_receiving_broadcasts(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        self.unseat(self.player)
        with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0):
            for x in (5, 6):
                gm.send_json_to(
                    {
                        "type": "object.update",
                        "id": str(self.visible.pk),
                        "patch": {"x": x},
                    }
                )
                self.assertEqual((gm.receive_json_from())["object"]["x"], x)
            self.assertEqual(
                player.receive_json_from(),
                {
                    "type": "error",
                    "code": "role.denied",
                    "message": "not a member of this table",
                },
            )
            self.assertEqual((player.receive_output())["type"], "websocket.close")
            self.assertTrue(player.receive_nothing())

    def preview(self, socket, obj, **patch):
        socket.send_json_to(
            {"type": "object.preview", "id": str(obj.pk), "patch": patch}
        )

    def test_previews_are_throttled_per_object(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        # An interval no test run outlasts: under load two previews may be handled
        # more than the real 40 ms apart, and the second one then rightly passes.
        with mock.patch("taflor_server.consumers.PREVIEW_MIN_INTERVAL", 3600):
            self.preview(player, self.controlled, x=1)
            self.preview(player, self.controlled, x=2)
            self.assertEqual((gm.receive_json_from())["patch"], {"x": 1.0})
            self.assertTrue(gm.receive_nothing())
            # Other objects have their own clock.
            self.preview(gm, self.visible, x=3)
            self.preview(gm, self.hidden, x=4)
            self.assertEqual((player.receive_json_from())["patch"], {"x": 3.0})

        with mock.patch("taflor_server.consumers.PREVIEW_MIN_INTERVAL", 0):
            for x in (5, 6, 7):
                self.preview(player, self.controlled, x=x)
            for x in (5, 6, 7):
                self.assertEqual((gm.receive_json_from())["patch"], {"x": float(x)})

    def test_previews_reuse_the_permission_check(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        with (
            mock.patch("taflor_server.consumers.PREVIEW_MIN_INTERVAL", 0),
            mock.patch.object(
                TableConsumer,
                "get_object",
                autospec=True,
                side_effect=TableConsumer.get_object,
            ) as get_object,
        ):
            for x in range(5):
                self.preview(player, self.controlled, x=x)
                gm.receive_json_from()
            self.assertEqual(get_object.call_count, 1)

            # Refusals are cached too, and still answered every time.
            for _attempt in range(3):
                self.preview(player, self.visible, x=1)
                self.assertEqual((player.receive_json_from())["type"], "error")
            self.assertEqual(get_object.call_count, 2)

    def test_preview_permission_follows_changes(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        with mock.patch("taflor_server.consumers.PREVIEW_MIN_INTERVAL", 0):
            self.preview(player, self.controlled, x=1)
            gm.receive_json_from()

            gm.send_json_to(
                {
                    "type": "object.update",
                    "id": str(self.controlled.pk),
                    "patch": {"locked": True},
                }
            )
            gm.receive_json_from()
            player.receive_json_from()
            self.preview(player, self.controlled, x=2)
            self.assertEqual(
                (player.receive_json_from())["message"],
                "not allowed to move this object",
            )

            gm.send_json_to(
                {
                    "type": "object.update",
                    "id": str(self.controlled.pk),
                    "patch": {"locked": False, "hidden": True},
                }
            )
            gm.receive_json_from()
            self.assertEqual((player.receive_json_from())["type"], "object.deleted")
            self.preview(player, self.controlled, x=3)
            self.assertEqual((player.receive_json_from())["message"], "unknown object")

            gm.send_json_to(
                {
                    "type": "object.update",
                    "id": str(self.controlled.pk),
                    "patch": {"hidden": False},
                }
            )
            gm.receive_json_from()
            player.receive_json_from()
            self.preview(player, self.controlled, x=4)
            self.assertEqual((gm.receive_json_from())["patch"], {"x": 4.0})
