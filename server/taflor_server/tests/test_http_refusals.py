"""The refusals of the table page's JSON endpoints (SPEC §6.9): every one is
``{"error", "code"}`` with a code of the protocol's set and its HTTP status."""

import json
import uuid

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from taflor_server import protocol
from taflor_server.host import ROLE_GM, ROLE_PLAYER, ROLE_VIEWER
from taflor_server.models import TableObject
from taflor_server.testing.fixtures import make_table, make_user
from taflor_server.tests.utils import fresh_host


class HttpRefusalTests(TestCase):
    def setUp(self):
        self.host = fresh_host()
        fixture = make_table(
            seats={"gm": ROLE_GM, "ann": ROLE_PLAYER, "vic": ROLE_VIEWER}
        )
        self.table = fixture.table
        self.gm, self.ann, self.vic = fixture["gm"], fixture["ann"], fixture["vic"]
        self.stranger = make_user("stranger")

    def url(self, name, **kwargs):
        if name not in ("dice_prefs", "prefs"):
            kwargs.setdefault("pk", self.table.pk)
        return reverse(f"table:{name}", kwargs=kwargs)

    def assert_refusal(self, response, status, code):
        self.assertEqual(response.status_code, status, response.content)
        body = response.json()
        self.assertEqual(set(body), {"error", "code"}, body)
        self.assertEqual(body["code"], code, body)
        self.assertIn(code, protocol.ERROR_CODES)
        self.assertIsInstance(body["error"], str)
        self.assertTrue(body["error"])

    def as_user(self, user):
        if user is None:
            self.client.logout()
        else:
            self.client.force_login(user)
        return self.client

    def test_roles(self):
        portrait = {"object_id": uuid.uuid4()}
        gm_only = ("sources", "props", "upload", "cloth")
        members = ("dice_log", "portrait")
        for name in gm_only + members:
            method = "post" if name in ("upload", "cloth") else "get"
            kwargs = portrait if name == "portrait" else {}
            cases = [
                (self.stranger, protocol.ROLE_DENIED),
                (None, protocol.ROLE_DENIED),
            ]
            if name in gm_only:
                cases += [
                    (self.ann, protocol.ROLE_DENIED),
                    (self.vic, protocol.ROLE_VIEWER),
                ]
            for user, code in cases:
                with self.subTest(view=name, user=user and user.username):
                    client = self.as_user(user)
                    response = getattr(client, method)(self.url(name, **kwargs))
                    self.assert_refusal(response, 403, code)

    def test_unknown_tables_methods_and_objects(self):
        self.as_user(self.gm)
        missing = self.table.pk + 1000
        for name in ("dice_log", "sources", "props", "upload", "cloth"):
            method = "post" if name in ("upload", "cloth") else "get"
            with self.subTest(view=name):
                response = getattr(self.client, method)(self.url(name, pk=missing))
                self.assert_refusal(response, 404, protocol.OBJECT_UNKNOWN)
        for name, method in (
            ("dice_log", "post"),
            ("sources", "delete"),
            ("upload", "get"),
            ("dice_prefs", "put"),
            ("prefs", "delete"),
        ):
            with self.subTest(view=name, method=method):
                response = getattr(self.client, method)(self.url(name))
                self.assert_refusal(response, 405, protocol.TYPE_UNKNOWN)
        response = self.client.get(self.url("portrait", object_id=uuid.uuid4()))
        self.assert_refusal(response, 404, protocol.OBJECT_UNKNOWN)

    def test_a_hidden_token_is_unknown_to_players(self):
        token = TableObject.objects.create(
            table=self.table,
            kind=TableObject.KIND_TOKEN,
            hidden=True,
            source={"provider": "fake", "kind": "character", "id": "c1"},
        )
        url = self.url("portrait", object_id=token.pk)
        self.as_user(self.ann)
        hidden = self.client.get(url)
        unknown = self.client.get(self.url("portrait", object_id=uuid.uuid4()))
        self.assert_refusal(hidden, 404, protocol.OBJECT_UNKNOWN)
        self.assertEqual(hidden.json(), unknown.json())

    def test_the_dice_log(self):
        self.as_user(self.ann)
        response = self.client.get(self.url("dice_log"), {"cursor": "x" * 201})
        self.assert_refusal(response, 400, protocol.PAYLOAD_INVALID)
        self.host.rolls = None
        response = self.client.get(self.url("dice_log"))
        self.assert_refusal(response, 404, protocol.CAPABILITY_MISSING)

    def test_preferences(self):
        for name in ("dice_prefs", "prefs"):
            with self.subTest(view=name):
                self.client.logout()
                self.assert_refusal(
                    self.client.get(self.url(name)), 403, protocol.ROLE_DENIED
                )
                self.as_user(self.ann)
                for raw, code in (
                    ("{nope", protocol.JSON_INVALID),
                    ("[" * 100_000, protocol.JSON_INVALID),
                    ("[]", protocol.PAYLOAD_INVALID),
                    ("null", protocol.PAYLOAD_INVALID),
                    (
                        json.dumps({"skin": "nope", "frame": 3}),
                        protocol.PAYLOAD_INVALID,
                    ),
                ):
                    with self.subTest(view=name, raw=raw[:20]):
                        response = self.client.post(
                            self.url(name), raw, content_type="application/json"
                        )
                        self.assert_refusal(response, 400, code)

    @override_settings(TABLE_MAX_UPLOAD_MB=1)
    def test_uploads(self):
        self.as_user(self.gm)
        upload, cloth = self.url("upload"), self.url("cloth")
        for url in (upload, cloth):
            with self.subTest(url=url):
                self.assert_refusal(
                    self.client.post(url, {}), 400, protocol.PAYLOAD_INVALID
                )
                big = SimpleUploadedFile(
                    "big.png", b"\0" * (1024 * 1024 + 1), "image/png"
                )
                self.assert_refusal(
                    self.client.post(url, {"file": big}),
                    413,
                    protocol.PAYLOAD_TOO_LARGE,
                )
                broken = SimpleUploadedFile("a.png", b"not an image", "image/png")
                self.assert_refusal(
                    self.client.post(url, {"file": broken}),
                    400,
                    protocol.PAYLOAD_INVALID,
                )
        text = SimpleUploadedFile("a.txt", b"text", "text/plain")
        self.assert_refusal(
            self.client.post(cloth, {"file": text}), 400, protocol.PAYLOAD_INVALID
        )
        image = SimpleUploadedFile("a.png", b"\0", "image/png")
        self.assert_refusal(
            self.client.post(upload, {"file": image, "x": "nan"}),
            400,
            protocol.PAYLOAD_INVALID,
        )
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())
