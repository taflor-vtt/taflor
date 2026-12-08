"""The document store over HTTP (SPEC §6.9): ``/api/v2/tables/<id>/docs/…``."""

import json
import shutil
import tempfile
import uuid
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from taflor_protocol import validator

from taflor_server import protocol
from taflor_server.documents import access, errors, store
from taflor_server.documents.tests.helpers import (
    GM,
    PLAYER,
    VIEWER,
    DocumentsMixin,
    character,
)
from taflor_server.host import DEFAULT_CAPABILITIES
from taflor_server.locks import Lock
from taflor_server.testing.fixtures import make_table, make_user
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import fresh_host, image_bytes

PAGE = validator("protocol/v3/docs-page.json")
ACCESS = validator("protocol/v3/doc-access.json")
DOC = validator("protocol/v3/server/doc.got.json")


class DocViewsTest(DocumentsMixin, TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_people()
        cls.stranger = make_user("stranger")

    def setUp(self):
        super().setUp()
        self.host = fresh_host()
        self.table = make_table(
            game=self.game,
            seats={
                self.gm: GM,
                self.alice: PLAYER,
                self.bob: PLAYER,
                self.viewer: VIEWER,
            },
        ).table
        self.host.capabilities[self.table.pk] = set(DEFAULT_CAPABILITIES) | {"docs"}
        self.locks[self.other_game.pk] = Lock(
            members=self.lock_with("pbta", "clocks").members, game_pk=self.other_game.pk
        )

    def url(self, *parts, table=None):
        path = "".join(f"{part}/" for part in parts)
        return f"/api/v2/tables/{(table or self.table).pk}/docs/{path}"

    def as_user(self, user, csrf=False):
        client = Client(enforce_csrf_checks=csrf)
        client.force_login(user)
        return client

    def assertDoc(self, response, status=200):
        self.assertEqual(response.status_code, status, response.content)
        body = response.json()
        errors_ = list(
            DOC.iter_errors({"type": "doc.got", "request": "r", "doc": body})
        )
        self.assertEqual(errors_, [])
        return body

    def assertRefusal(self, response, code, status):
        self.assertEqual(response.status_code, status, response.content)
        body = response.json()
        self.assertEqual(body["code"], code, body)
        return body

    def test_list_create_read_patch_delete(self):
        gm = self.as_user(self.gm)
        created = self.assertDoc(
            gm.post(
                self.url(),
                {
                    "system": "pbta",
                    "type": "actor",
                    "subtype": "character",
                    "name": "Rook",
                    "data": character(),
                },
                content_type="application/json",
            ),
            201,
        )
        doc_id = created["id"]
        page = gm.get(self.url(), {"type": "actor"}).json()
        self.assertEqual(list(PAGE.iter_errors(page)), [])
        self.assertEqual([d["id"] for d in page["docs"]], [doc_id])
        self.assertIsNone(page["cursor"])
        self.assertEqual(gm.get(self.url(), {"type": "item"}).json()["docs"], [])
        self.assertDoc(gm.get(self.url(doc_id)))
        patch = [{"op": "replace", "path": "/data/harm", "value": 3}]
        changed = self.assertDoc(
            gm.patch(
                self.url(doc_id),
                json.dumps(patch),
                content_type="application/json",
                headers={"If-Match": '"1"'},
            )
        )
        self.assertEqual((changed["revision"], changed["data"]["harm"]), (2, 3))
        stale = gm.patch(
            self.url(doc_id),
            json.dumps(patch),
            content_type="application/json",
            headers={"If-Match": "1"},
        )
        self.assertEqual(
            self.assertRefusal(stale, errors.DOC_CONFLICT, 409)["revision"], 2
        )
        self.assertEqual(gm.delete(self.url(doc_id)).status_code, 204)
        self.assertRefusal(gm.get(self.url(doc_id)), protocol.OBJECT_UNKNOWN, 404)

    def test_a_list_page_is_cut_by_bytes(self):
        created = [
            self.create(name=f"N{i}", data=character(notes="n" * 20_000))
            for i in range(3)
        ]
        gm = self.as_user(self.gm)
        ids, cursor = [], None
        with mock.patch.object(store, "PAGE_BYTES", created[0].size + 10):
            while True:
                page = gm.get(self.url(), {"cursor": cursor} if cursor else {}).json()
                self.assertEqual(list(PAGE.iter_errors(page)), [])
                self.assertEqual(len(page["docs"]), 1)
                ids += [d["id"] for d in page["docs"]]
                cursor = page["cursor"]
                if cursor is None:
                    break
        self.assertEqual(ids, sorted(str(d.pk) for d in created))

    def test_a_patch_needs_if_match(self):
        sheet = self.create()
        response = self.as_user(self.gm).patch(
            self.url(sheet.pk), "[]", content_type="application/json"
        )
        self.assertRefusal(response, protocol.PAYLOAD_INVALID, 400)

    def test_an_invalid_write_names_the_path(self):
        sheet = self.create()
        response = self.as_user(self.gm).patch(
            self.url(sheet.pk),
            json.dumps([{"op": "replace", "path": "/data/harm", "value": 9}]),
            content_type="application/json",
            headers={"If-Match": "1"},
        )
        body = self.assertRefusal(response, errors.DOC_INVALID, 400)
        self.assertEqual(body["path"], "/data/harm")

    def test_readers_get_their_level_and_nothing_more(self):
        sheet = self.create(data=character(look="grim"))
        self.set_access(self.gm, GM, sheet.pk, users={self.alice.pk: access.LIMITED})
        alice, bob = self.as_user(self.alice), self.as_user(self.bob)
        got = self.assertDoc(alice.get(self.url(sheet.pk)))
        self.assertEqual((got["access"], got["data"]), (1, {"look": "grim"}))
        self.assertEqual(
            [d["data"] for d in alice.get(self.url()).json()["docs"]],
            [{"look": "grim"}],
        )
        self.assertEqual(bob.get(self.url()).json()["docs"], [])
        vera = self.as_user(self.viewer)
        self.assertEqual(vera.get(self.url()).json()["docs"], [])

    def test_missing_unreadable_and_foreign_ids_answer_alike(self):
        hidden = self.create()
        foreign = self.create(game=self.other_game)
        alice = self.as_user(self.alice)
        bodies = []
        for document_id in (uuid.uuid4(), hidden.pk, foreign.pk):
            for response in (
                alice.get(self.url(document_id)),
                alice.delete(self.url(document_id)),
                alice.patch(
                    self.url(document_id),
                    "[]",
                    content_type="application/json",
                    headers={"If-Match": "1"},
                ),
            ):
                bodies.append((response.status_code, response.content))
        self.assertEqual(len(set(bodies)), 1, bodies)
        self.assertEqual(bodies[0][0], 404)

    def test_a_viewer_and_a_stranger_cannot_write(self):
        sheet = self.create()
        self.set_access(self.gm, GM, sheet.pk, users={self.viewer.pk: access.OWNER})
        vera = self.as_user(self.viewer)
        self.assertRefusal(vera.delete(self.url(sheet.pk)), protocol.ROLE_VIEWER, 403)
        # An access change too, as on the socket.
        self.assertRefusal(
            vera.post(
                self.url(sheet.pk, "access"),
                {"default_access": 2},
                content_type="application/json",
            ),
            protocol.ROLE_VIEWER,
            403,
        )
        self.assertRefusal(
            vera.post(self.url(), {}, content_type="application/json"),
            protocol.PAYLOAD_INVALID,
            400,
        )
        stranger = self.as_user(self.stranger)
        self.assertRefusal(stranger.get(self.url()), protocol.ROLE_DENIED, 403)

    def test_access_is_the_gms(self):
        sheet = self.create()
        gm, alice = self.as_user(self.gm), self.as_user(self.alice)
        self.assertRefusal(
            alice.get(self.url(sheet.pk, "access")), errors.DOC_FORBIDDEN, 403
        )
        self.assertRefusal(
            alice.get(self.url(uuid.uuid4(), "access")), errors.DOC_FORBIDDEN, 403
        )
        changed = self.assertDoc(
            gm.post(
                self.url(sheet.pk, "access"),
                {"default_access": 1, "users": {str(self.bob.pk): 2}},
                content_type="application/json",
            )
        )
        self.assertEqual(changed["access"], 3)
        body = gm.get(self.url(sheet.pk, "access")).json()
        self.assertEqual(list(ACCESS.iter_errors(body)), [])
        self.assertEqual(body["users"], [{"user_id": self.bob.pk, "level": 2}])
        self.assertEqual(body["default_access"], 1)
        self.assertEqual(
            {m["user_id"] for m in body["members"]},
            {u.pk for u in (self.gm, self.alice, self.bob, self.viewer)},
        )
        child = self.create(type="item", subtype="move", data={}, parent=sheet.pk)
        self.assertRefusal(
            gm.get(self.url(child.pk, "access")), errors.DOC_INVALID, 400
        )
        self.assertRefusal(
            gm.post(
                self.url(sheet.pk, "access"),
                {"owner": self.stranger.pk},
                content_type="application/json",
            ),
            protocol.PAYLOAD_INVALID,
            400,
        )

    def test_a_write_reaches_the_sockets(self):
        live = self.sockets.open(self.table, self.gm)
        live.connect()
        live.receive_json_from()
        live.send_json_to({"type": "doc.subscribe", "request": "s", "query": {}})
        live.receive_json_from()
        with self.sockets.broadcasts():
            response = self.as_user(self.alice).post(
                self.url(),
                {
                    "system": "pbta",
                    "type": "actor",
                    "subtype": "character",
                    "name": "Wren",
                    "data": character(),
                },
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 201)
        pushed = live.receive_json_from()
        self.assertEqual(
            (pushed["type"], pushed["doc"]["name"]), ("doc.upserted", "Wren")
        )

    def test_session_writes_need_the_csrf_token(self):
        sheet = self.create()
        client = self.as_user(self.gm, csrf=True)
        self.assertEqual(client.delete(self.url(sheet.pk)).status_code, 403)
        self.assertEqual(client.get(self.url(sheet.pk)).status_code, 200)

    def test_a_table_without_docs(self):
        self.host.capabilities[self.table.pk] = set(DEFAULT_CAPABILITIES)
        self.assertRefusal(
            self.as_user(self.gm).get(self.url()), protocol.CAPABILITY_MISSING, 404
        )

    def test_pictures(self):
        media = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, media, True)
        self.enterContext(override_settings(MEDIA_ROOT=str(media)))
        sheet = self.create(self.alice, PLAYER)
        alice = self.as_user(self.alice)
        upload = SimpleUploadedFile("rook.png", image_bytes(), "image/png")
        with_picture = self.assertDoc(
            alice.post(self.url(sheet.pk, "image"), {"file": upload})
        )
        self.assertTrue(with_picture["image_url"])
        self.assertRefusal(
            alice.post(self.url(sheet.pk, "image"), {}), protocol.PAYLOAD_INVALID, 400
        )
        without = self.assertDoc(alice.delete(self.url(sheet.pk, "image")))
        self.assertIsNone(without["image_url"])
