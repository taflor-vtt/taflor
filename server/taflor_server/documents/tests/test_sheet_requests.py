"""What a system's sheet asks of the server through the table page (SPEC §7.14, the cap
``docs``, ``sheets/systemDocs.js``): the messages of its list, get, update and create, from
the socket of whoever has it open. The server treats them like that person's own, so a
sheet is worth no more than its viewer, and what it may not have answers like what isn't
there."""

import uuid
from unittest import mock

from taflor_server import protocol
from taflor_server.documents import access, errors, socket
from taflor_server.documents.tests.helpers import GM, PLAYER
from taflor_server.documents.tests.test_socket import DocSocketTestCase
from taflor_server.models import Document, Game

PATCH = [{"op": "add", "path": "/data/notes", "value": "x"}]


class SheetRequestsTest(DocSocketTestCase):
    def setUp(self):
        super().setUp()
        self.own = self.create(name="Own", user=self.alice, role=PLAYER)
        self.shared = self.create(name="Shared")
        self.set_access(
            self.gm,
            GM,
            self.shared.pk,
            users={
                self.alice.pk: access.OBSERVER,
                self.bob.pk: access.LIMITED,
                self.viewer.pk: access.OBSERVER,
            },
        )
        self.hidden = self.create(name="Hidden")
        self.foreign = self.create(name="Foreign", game=self.other_game)

    def bare(self, answer, asked=None):
        """An answer without what only repeats the question: its ``request``, and in an
        error the ``id`` that was asked for."""
        if answer["type"] == "error" and "id" in answer:
            self.assertEqual(answer["id"], asked)
            answer = {**answer, "id": "<asked>"}
        return {key: value for key, value in answer.items() if key != "request"}

    def get(self, sock, document):
        message = {"type": "doc.get", "id": str(document)}
        return self.bare(self.ask(sock, message), str(document))

    def update(self, sock, document, base=1):
        message = {
            "type": "doc.update",
            "id": str(document),
            "base": base,
            "patch": PATCH,
        }
        return self.bare(self.ask(sock, message), str(document))

    def make(self, sock, **fields):
        doc = {
            "system": "pbta",
            "type": "actor",
            "subtype": "character",
            "name": "New",
            "data": {"stats": {}, "harm": 0},
            **fields,
        }
        return self.bare(self.ask(sock, {"type": "doc.create", "doc": doc}))

    def listed(self, sock, **query):
        answer = self.subscribe(sock, system="pbta", type="actor", **query)
        return {doc["name"]: doc["access"] for doc in answer["docs"]}

    def test_each_viewer_gets_what_they_may_have(self):
        for user, names, shared, created in (
            (self.gm, {"Own": 3, "Shared": 3, "Hidden": 3}, None, None),
            (self.alice, {"Own": 3, "Shared": 2}, errors.DOC_FORBIDDEN, None),
            (self.bob, {"Shared": 1}, errors.DOC_FORBIDDEN, None),
            (
                self.viewer,
                {"Shared": 2},
                protocol.ROLE_VIEWER,
                protocol.ROLE_VIEWER,
            ),
        ):
            with self.subTest(user=user.username):
                sock = self.join(user)
                self.assertEqual(self.listed(sock, subtype="character"), names)
                self.shared.refresh_from_db()
                changed = self.update(sock, self.shared.pk, self.shared.revision)
                self.assertEqual(changed.get("code"), shared)
                made = self.make(sock)
                self.assertEqual(made.get("code"), created)
                Document.objects.filter(name="New").delete()
        # Only the GM creates what the system doesn't give to players.
        npc = {"subtype": "npc", "data": {}}
        self.assertEqual(self.make(self.join(self.gm), **npc)["type"], "doc.upserted")
        refused = self.make(self.join(self.alice), **npc)
        self.assertEqual(refused["code"], errors.DOC_FORBIDDEN)

    def test_a_players_new_document_is_their_own_and_nobody_elses(self):
        made = self.make(self.join(self.alice))["doc"]
        self.assertEqual(made["access"], access.OWNER)
        stored = Document.objects.get(pk=made["id"])
        self.assertEqual((stored.owner, stored.default_access), (self.alice, 0))
        self.assertEqual(
            self.get(self.join(self.bob), made["id"])["code"], protocol.OBJECT_UNKNOWN
        )

    def test_missing_unreadable_and_foreign_have_the_same_whole_answer(self):
        ids = (uuid.uuid4(), self.hidden.pk, self.foreign.pk)
        for user in (self.alice, self.bob):
            sock = self.join(user)
            for name, request in {
                "get": self.get,
                "update": self.update,
                "update, stale": lambda sock, pk: self.update(sock, pk, 9),
                "create in it": lambda sock, pk: self.make(
                    sock, type="item", subtype="move", data={}, parent=str(pk)
                ),
                "list by id": lambda sock, pk: self.bare(
                    self.subscribe(sock, system="pbta", type="actor", ids=[str(pk)])
                ),
                "list by parent": lambda sock, pk: self.bare(
                    self.subscribe(sock, system="pbta", type="item", parent=str(pk))
                ),
            }.items():
                with self.subTest(user=user.username, request=name):
                    answers = [request(sock, pk) for pk in ids]
                    self.assertEqual(answers[0], answers[1])
                    self.assertEqual(answers[0], answers[2])
                    if name.startswith("list"):
                        self.assertEqual(answers[0]["docs"], [])
                    else:
                        self.assertEqual(answers[0]["code"], protocol.OBJECT_UNKNOWN)
        # The game master reads every document of their game, and none of another.
        gm = self.join(self.gm)
        self.assertEqual(self.get(gm, self.foreign.pk), self.get(gm, uuid.uuid4()))

    def test_a_right_taken_away_ends_everything_at_once(self):
        sock = self.join(self.alice)
        self.assertIn("Shared", self.listed(sock))
        self.assertEqual(self.get(sock, self.shared.pk)["type"], "doc.got")
        self.set_access(self.gm, GM, self.shared.pk, users={self.alice.pk: 0})
        self.assertEqual(
            self.pushed(sock), [{"type": "doc.deleted", "id": str(self.shared.pk)}]
        )
        missing = self.get(sock, uuid.uuid4())
        self.assertEqual(self.get(sock, self.shared.pk), missing)
        self.assertEqual(self.update(sock, self.shared.pk), missing)
        self.assertNotIn("Shared", self.listed(sock))
        # What happens to it now is no news for them.
        self.update(self.join(self.gm), self.shared.pk, base=3)
        self.assertEqual(self.pushed(sock), [])
        # An owner who loses their document, too.
        self.set_access(self.gm, GM, self.own.pk, owner=self.bob.pk)
        self.own.refresh_from_db()
        self.assertEqual(self.update(sock, self.own.pk, self.own.revision), missing)

    def test_a_game_that_changed_its_system_takes_nothing_for_the_old_one(self):
        """A game changes its system only without documents of the old one
        (``services.set_system``): what is left to refuse is a new one."""
        sock = self.join(self.gm)
        Document.objects.filter(game=self.game).delete()
        self.assertEqual(self.make(sock)["type"], "doc.upserted")
        Document.objects.filter(game=self.game).delete()
        Game.objects.filter(pk=self.game.pk).update(system="other")
        self.assertEqual(self.make(sock)["code"], errors.DOC_INVALID)
        self.assertFalse(Document.objects.filter(game=self.game).exists())
        self.assertEqual(self.listed(sock), {})

    def test_new_documents_are_rate_limited(self):
        clock = self.enterContext(
            mock.patch.object(socket, "clock", return_value=100.0)
        )
        sock = self.join(self.gm)
        codes = [
            self.make(sock).get("code") for _unused in range(socket.CREATE_LIMIT + 1)
        ]
        self.assertEqual(codes, [None] * socket.CREATE_LIMIT + [protocol.RATE_LIMITED])
        # Reads and updates have limits of their own.
        self.assertEqual(self.get(sock, self.own.pk)["type"], "doc.got")
        self.assertEqual(self.update(sock, self.own.pk)["type"], "doc.upserted")
        clock.return_value = 100.0 + socket.CREATE_WINDOW
        self.assertEqual(self.make(sock)["type"], "doc.upserted")
