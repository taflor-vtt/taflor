"""Documents on the table's socket (SPEC §6.6): subscriptions, reads, writes and the
fan-out of changes to the sockets of every table of the game, per reader's level."""

import uuid
from collections import deque
from unittest import mock

from asgiref.sync import async_to_sync
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from taflor_server import protocol
from taflor_server.documents import access, errors, fanout, socket, store
from taflor_server.documents.tests.helpers import (
    GM,
    PLAYER,
    VIEWER,
    DocumentsMixin,
    character,
)
from taflor_server.host import DEFAULT_CAPABILITIES
from taflor_server.locks import Lock
from taflor_server.testing.fixtures import make_table
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import fresh_host

DOCS = set(DEFAULT_CAPABILITIES) | {"rolls", "docs"}


class DocSocketTestCase(DocumentsMixin, TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_people()

    def setUp(self):
        super().setUp()
        self.host = fresh_host()
        self.table = self.docs_table()
        self.requests = iter(range(1, 10_000))
        self.locks[self.other_game.pk] = Lock(
            members=self.lock_with("pbta", "clocks").members, game_pk=self.other_game.pk
        )

    def create(self, *args, **kwargs):
        """A document the test writes, as a view would: its broadcast is delivered."""
        with self.sockets.broadcasts():
            return super().create(*args, **kwargs)

    def set_access(self, *args, **kwargs):
        with self.sockets.broadcasts():
            return super().set_access(*args, **kwargs)

    def docs_table(self, game=None, docs=True):
        fixture = make_table(
            game=game or self.game,
            seats={
                self.gm: GM,
                self.alice: PLAYER,
                self.bob: PLAYER,
                self.viewer: VIEWER,
            },
        )
        if docs:
            self.host.capabilities[fixture.table.pk] = DOCS
        return fixture.table

    def ask(self, socket, message):
        """Send ``message`` with a new ``request`` and return the answer to it."""
        request = f"r{next(self.requests)}"
        socket.send_json_to({**message, "request": request})
        for answer in socket.receive_all():
            if answer.get("request") == request:
                return answer
        raise AssertionError(f"no answer to {message['type']}")

    def subscribe(self, socket, **query):
        return self.ask(socket, {"type": "doc.subscribe", "query": query})

    def pushed(self, socket):
        """The ``doc.*`` messages a socket got that answer no request of its own."""
        return [
            message
            for message in socket.receive_all()
            if message["type"].startswith("doc.") and "request" not in message
        ]


class SubscribeTest(DocSocketTestCase):
    def test_each_reader_gets_their_level_and_shape(self):
        sheet = self.create(data=character(look="scarred"))
        self.set_access(self.gm, GM, sheet.pk, users={self.alice.pk: access.LIMITED})
        hidden = self.create(name="Hidden")
        for user, expected in (
            (self.gm, {str(sheet.pk): 3, str(hidden.pk): 3}),
            (self.alice, {str(sheet.pk): 1}),
            (self.bob, {}),
            (self.viewer, {}),
        ):
            with self.subTest(user=user.username):
                answer = self.subscribe(self.join(user), system="pbta")
                self.assertEqual(answer["type"], "doc.subscribed")
                self.assertIsNone(answer["cursor"])
                got = {doc["id"]: doc["access"] for doc in answer["docs"]}
                self.assertEqual(got, expected)
        alice = self.subscribe(self.join(self.alice), ids=[str(sheet.pk)])
        self.assertEqual(alice["docs"][0]["data"], {"look": "scarred"})

    def test_the_characters_drawers_query(self):
        """The table's "Characters" drawer asks for the system's actors
        (``CharactersDrawer.js``): the store's levels decide who sees which."""
        wren = self.create(name="Wren", user=self.alice, role=PLAYER)
        dremmer = self.create(name="Dremmer", user=self.bob, role=PLAYER)
        shared = self.create(name="Shared")
        self.set_access(self.gm, GM, shared.pk, users={self.alice.pk: access.LIMITED})
        npc = self.create(name="Raider", subtype="npc", data={})
        self.create(name="Rope", type="item", subtype="move", data={})
        self.create(name="Move", parent=wren.pk, type="item", subtype="move", data={})
        query = {"system": "pbta", "type": "actor"}
        for user, expected in (
            (
                self.gm,
                {wren.pk: 3, dremmer.pk: 3, shared.pk: 3, npc.pk: 3},
            ),
            (self.alice, {wren.pk: 3, shared.pk: 1}),
            (self.bob, {dremmer.pk: 3}),
            (self.viewer, {}),
        ):
            with self.subTest(user=user.username):
                answer = self.subscribe(self.join(user), **query)
                top = {
                    doc["id"]: doc["access"]
                    for doc in answer["docs"]
                    if doc["parent"] is None
                }
                self.assertEqual(
                    top, {str(pk): level for pk, level in expected.items()}
                )

    def test_a_viewer_reads_only_their_own_row(self):
        sheet = self.create()
        self.set_access(self.gm, GM, sheet.pk, default_access=access.OWNER)
        vera = self.join(self.viewer)
        self.assertEqual(self.subscribe(vera)["docs"], [])
        self.set_access(self.gm, GM, sheet.pk, users={self.viewer.pk: access.OWNER})
        docs = self.subscribe(vera)["docs"]
        self.assertEqual([(d["id"], d["access"]) for d in docs], [(str(sheet.pk), 2)])

    def test_a_cut_answer_goes_on_with_its_cursor(self):
        created = [self.create(name=f"N{i}") for i in range(5)]
        gm = self.join(self.gm)
        with mock.patch.object(socket, "PAGE", 2):
            first = self.ask(gm, {"type": "doc.subscribe", "query": {}})
            ids = [d["id"] for d in first["docs"]]
            request, cursor = first["request"], first["cursor"]
            while cursor:
                gm.send_json_to(
                    {
                        "type": "doc.subscribe",
                        "request": request,
                        "query": {},
                        "cursor": cursor,
                    }
                )
                page = gm.receive_json_from()
                self.assertEqual(page["request"], request)
                ids += [d["id"] for d in page["docs"]]
                cursor = page["cursor"]
        self.assertEqual(ids, sorted(str(d.pk) for d in created))
        self.assertEqual(len(gm.consumer.docs.subscriptions), 1)

    def test_a_cursor_needs_its_open_subscription(self):
        gm = self.join(self.gm)
        answer = self.ask(
            gm,
            {"type": "doc.subscribe", "query": {}, "cursor": str(uuid.uuid4())},
        )
        self.assertEqual(answer["code"], protocol.PAYLOAD_INVALID)
        first = self.subscribe(gm, type="actor")
        gm.send_json_to(
            {
                "type": "doc.subscribe",
                "request": first["request"],
                "query": {"type": "item"},
                "cursor": str(uuid.uuid4()),
            }
        )
        self.assertEqual(gm.receive_json_from()["code"], protocol.PAYLOAD_INVALID)

    def test_at_most_twenty_subscriptions(self):
        gm = self.join(self.gm)
        gm.consumer.docs.read_times = deque(maxlen=100)
        self.enterContext(mock.patch.object(socket, "READ_LIMIT", 100))
        for _ in range(socket.MAX_SUBSCRIPTIONS):
            self.assertEqual(self.subscribe(gm)["type"], "doc.subscribed")
        self.assertEqual(self.subscribe(gm)["code"], protocol.PAYLOAD_INVALID)
        gm.send_json_to({"type": "doc.unsubscribe", "request": "r1"})
        self.assertEqual(self.subscribe(gm)["type"], "doc.subscribed")

    def test_missing_unreadable_and_foreign_ids_answer_alike(self):
        hidden = self.create()
        foreign = self.create(game=self.other_game)
        alice = self.join(self.alice)
        answers = set()
        for document_id in (str(uuid.uuid4()), str(hidden.pk), str(foreign.pk)):
            got = self.ask(alice, {"type": "doc.get", "id": document_id})
            answers.add((got["type"], got["code"], got["message"]))
            listed = self.subscribe(alice, ids=[document_id])
            self.assertEqual(listed["docs"], [])
        self.assertEqual(len(answers), 1, answers)
        self.assertEqual(answers.pop()[1], protocol.OBJECT_UNKNOWN)

    def test_get_answers_with_the_reader_shape(self):
        sheet = self.create(data=character(look="pale"))
        self.set_access(self.gm, GM, sheet.pk, default_access=access.LIMITED)
        got = self.ask(self.join(self.bob), {"type": "doc.get", "id": str(sheet.pk)})
        self.assertEqual(got["type"], "doc.got")
        self.assertEqual(
            (got["doc"]["access"], got["doc"]["data"]), (1, {"look": "pale"})
        )


class BoundedReadsTest(DocSocketTestCase):
    def test_reads_are_rate_limited_together(self):
        # A standing clock: slow reads under load mustn't leave the window.
        self.enterContext(mock.patch.object(socket, "clock", return_value=100.0))
        sheet = self.create()
        gm = self.join(self.gm)
        codes = []
        for i in range(socket.READ_LIMIT + 1):
            if i % 2:
                answer = self.subscribe(gm)
            else:
                answer = self.ask(gm, {"type": "doc.get", "id": str(sheet.pk)})
            codes.append(answer.get("code"))
        self.assertEqual(codes, [None] * socket.READ_LIMIT + [protocol.RATE_LIMITED])
        gm.consumer.docs.read_times.clear()
        self.assertEqual(self.subscribe(gm)["type"], "doc.subscribed")

    def test_further_pages_have_a_limit_of_their_own(self):
        self.enterContext(mock.patch.object(socket, "clock", return_value=100.0))
        self.enterContext(mock.patch.object(socket, "PAGE_BYTES", 10))
        for i in range(3):
            self.create(name=f"N{i}")
        gm = self.join(self.gm)
        first = self.subscribe(gm)
        further = {
            "type": "doc.subscribe",
            "request": first["request"],
            "query": {},
            "cursor": first["cursor"],
        }
        codes = []
        for _ in range(socket.PAGE_LIMIT + 1):
            gm.send_json_to(further)
            codes.append(gm.receive_json_from().get("code"))
        self.assertEqual(codes, [None] * socket.PAGE_LIMIT + [protocol.RATE_LIMITED])
        # They take nothing from the other reads, and the other way round.
        self.assertEqual(self.subscribe(gm)["type"], "doc.subscribed")

    def test_a_list_of_the_old_page_size_stays_within_the_limits(self):
        """What one page of 4 MiB held comes in pages of 256 KiB without a refusal."""
        self.assertGreaterEqual(
            socket.PAGE_LIMIT * socket.PAGE_BYTES, socket.READ_LIMIT * store.PAGE_BYTES
        )

    def test_a_page_is_cut_by_bytes_and_goes_on_with_its_cursor(self):
        notes = "n" * 30_000
        created = [
            self.create(name=f"N{i}", data=character(notes=notes)) for i in range(5)
        ]
        gm = self.join(self.gm)
        with mock.patch.object(socket, "PAGE_BYTES", 2 * created[0].size + 10):
            first = self.subscribe(gm)
            ids = [d["id"] for d in first["docs"]]
            self.assertEqual(len(ids), 2)
            cursor = first["cursor"]
            while cursor:
                gm.send_json_to(
                    {
                        "type": "doc.subscribe",
                        "request": first["request"],
                        "query": {},
                        "cursor": cursor,
                    }
                )
                page = gm.receive_json_from()
                self.assertLessEqual(len(page["docs"]), 2)
                ids += [d["id"] for d in page["docs"]]
                cursor = page["cursor"]
        self.assertEqual(ids, sorted(str(d.pk) for d in created))

    def test_a_document_larger_than_a_page_still_comes(self):
        sheet = self.create(data=character(notes="n" * 5000))
        with mock.patch.object(socket, "PAGE_BYTES", 10):
            answer = self.subscribe(self.join(self.gm))
        self.assertEqual([d["id"] for d in answer["docs"]], [str(sheet.pk)])
        self.assertIsNone(answer["cursor"])


class LateEventsTest(DocSocketTestCase):
    """Upserts that arrive after a newer change of their document are dropped."""

    def send_late(self, event):
        async_to_sync(self.sockets.layer.group_send)(fanout.group(self.game.pk), event)
        self.sockets.deliver()

    def test_an_access_change_gives_new_revisions(self):
        sheet = self.create()
        child = self.create(type="item", subtype="move", data={}, parent=sheet.pk)
        change = self.set_access(self.gm, GM, sheet.pk, default_access=access.OBSERVER)
        self.assertEqual(change.document.revision, 2)
        child.refresh_from_db()
        self.assertEqual(child.revision, 2)
        answer = self.ask(
            self.join(self.gm),
            {
                "type": "doc.update",
                "id": str(sheet.pk),
                "base": 1,
                "patch": [{"op": "replace", "path": "/data/harm", "value": 1}],
            },
        )
        self.assertEqual((answer["code"], answer["revision"]), (errors.DOC_CONFLICT, 2))

    def test_an_upsert_shaped_before_a_revocation_is_dropped(self):
        sheet = self.create(data=character(notes="secret"))
        self.set_access(self.gm, GM, sheet.pk, default_access=access.OBSERVER)
        alice = self.join(self.alice)
        self.subscribe(alice)
        sheet.refresh_from_db()
        late = fanout.upsert_event(sheet)
        self.set_access(self.gm, GM, sheet.pk, default_access=access.NONE)
        self.assertEqual(
            self.pushed(alice), [{"type": "doc.deleted", "id": str(sheet.pk)}]
        )
        self.send_late(late)
        self.assertEqual(self.pushed(alice), [])

    def test_an_upsert_after_a_delete_is_dropped(self):
        sheet = self.create()
        gm = self.join(self.gm)
        self.subscribe(gm)
        late = fanout.upsert_event(sheet)
        self.ask(self.join(self.gm), {"type": "doc.delete", "id": str(sheet.pk)})
        self.assertEqual([m["type"] for m in self.pushed(gm)], ["doc.deleted"])
        self.send_late(late)
        self.assertEqual(self.pushed(gm), [])

    def test_a_repeated_or_older_upsert_is_dropped_and_a_newer_one_passes(self):
        sheet = self.create()
        gm = self.join(self.gm)
        self.subscribe(gm)
        old = fanout.upsert_event(sheet)
        self.ask(
            self.join(self.gm),
            {
                "type": "doc.update",
                "id": str(sheet.pk),
                "base": 1,
                "patch": [{"op": "replace", "path": "/data/harm", "value": 1}],
            },
        )
        self.assertEqual([m["doc"]["revision"] for m in self.pushed(gm)], [2])
        self.send_late(old)
        self.assertEqual(self.pushed(gm), [])
        sheet.refresh_from_db()
        self.send_late(fanout.upsert_event(sheet))
        self.assertEqual(self.pushed(gm), [])

    def test_seen_revisions_are_bounded(self):
        live = self.join(self.gm).consumer.docs
        with mock.patch.object(socket, "SEEN_MAX", 3):
            for i in range(5):
                live.note(f"d{i}", 1)
        self.assertEqual(list(live.seen), ["d2", "d3", "d4"])


class WriteTest(DocSocketTestCase):
    def test_the_writer_gets_its_answer_once_and_others_the_change(self):
        gm, alice = self.join(self.gm), self.join(self.alice)
        self.subscribe(gm, system="pbta")
        self.subscribe(alice, system="pbta")
        created = self.ask(
            alice,
            {
                "type": "doc.create",
                "doc": {
                    "system": "pbta",
                    "type": "actor",
                    "subtype": "character",
                    "name": "Rook",
                    "data": character(),
                },
            },
        )
        self.assertEqual(created["type"], "doc.upserted")
        self.assertEqual(created["doc"]["access"], 3)
        self.assertEqual(self.pushed(alice), [])
        [seen] = self.pushed(gm)
        self.assertEqual(seen["doc"], created["doc"])
        updated = self.ask(
            alice,
            {
                "type": "doc.update",
                "id": created["doc"]["id"],
                "base": 1,
                "patch": [{"op": "replace", "path": "/data/harm", "value": 2}],
            },
        )
        self.assertEqual(updated["doc"]["revision"], 2)
        self.assertEqual(self.pushed(alice), [])
        self.assertEqual([m["doc"]["revision"] for m in self.pushed(gm)], [2])

    def test_a_stale_base_is_a_conflict_with_the_revision(self):
        sheet = self.create()
        gm, other = self.join(self.gm), self.join(self.gm)
        patch = [{"op": "replace", "path": "/data/harm", "value": 1}]
        message = {"type": "doc.update", "id": str(sheet.pk), "base": 1, "patch": patch}
        first, second = self.ask(gm, message), self.ask(other, message)
        self.assertEqual(first["type"], "doc.upserted")
        self.assertEqual(second["code"], errors.DOC_CONFLICT)
        self.assertEqual(second["revision"], 2)

    def test_an_invalid_write_names_the_path(self):
        sheet = self.create()
        patch = [{"op": "replace", "path": "/data/harm", "value": 9}]
        answer = self.ask(
            self.join(self.gm),
            {"type": "doc.update", "id": str(sheet.pk), "base": 1, "patch": patch},
        )
        self.assertEqual(answer["code"], errors.DOC_INVALID)
        self.assertEqual(answer["path"], "/data/harm")

    def test_a_viewer_reads_but_never_writes(self):
        sheet = self.create()
        self.set_access(self.gm, GM, sheet.pk, users={self.viewer.pk: access.OWNER})
        vera = self.join(self.viewer)
        self.assertEqual(self.subscribe(vera)["type"], "doc.subscribed")
        for message in (
            {"type": "doc.delete", "id": str(sheet.pk)},
            {"type": "doc.update", "id": str(sheet.pk), "base": 0, "patch": []},
            {"type": "doc.access", "id": str(sheet.pk), "default_access": 1},
            {
                "type": "doc.create",
                "doc": {"system": "pbta", "type": "actor", "name": "X", "data": {}},
            },
        ):
            with self.subTest(message["type"]):
                answer = self.ask(vera, message)
                self.assertEqual(answer["code"], protocol.ROLE_VIEWER)

    def test_updates_are_rate_limited(self):
        clock = self.enterContext(
            mock.patch.object(socket, "clock", return_value=100.0)
        )
        sheet = self.create()
        gm = self.join(self.gm)
        codes = []
        for base in range(socket.UPDATE_LIMIT + 1):
            answer = self.ask(
                gm,
                {
                    "type": "doc.update",
                    "id": str(sheet.pk),
                    "base": base + 1,
                    "patch": [
                        {"op": "replace", "path": "/data/harm", "value": base % 6}
                    ],
                },
            )
            codes.append(answer.get("code"))
        self.assertEqual(codes, [None] * socket.UPDATE_LIMIT + [protocol.RATE_LIMITED])
        # A window later the socket may write again.
        clock.return_value = 100.0 + socket.UPDATE_WINDOW
        sheet.refresh_from_db()
        answer = self.ask(
            gm,
            {
                "type": "doc.update",
                "id": str(sheet.pk),
                "base": sheet.revision,
                "patch": [{"op": "replace", "path": "/data/harm", "value": 1}],
            },
        )
        self.assertEqual(answer["type"], "doc.upserted", answer)

    def test_the_gm_sets_access_on_the_socket(self):
        sheet = self.create()
        alice = self.join(self.alice)
        self.subscribe(alice)
        answer = self.ask(
            self.join(self.gm),
            {
                "type": "doc.access",
                "id": str(sheet.pk),
                "users": {str(self.alice.pk): access.OBSERVER},
            },
        )
        self.assertEqual(answer["type"], "doc.upserted")
        [seen] = self.pushed(alice)
        self.assertEqual(seen["doc"]["access"], access.OBSERVER)
        refused = self.ask(
            alice, {"type": "doc.access", "id": str(sheet.pk), "default_access": 3}
        )
        self.assertEqual(refused["code"], errors.DOC_FORBIDDEN)
        stranger = self.ask(
            self.join(self.gm),
            {"type": "doc.access", "id": str(sheet.pk), "owner": 999_999},
        )
        self.assertEqual(stranger["code"], protocol.PAYLOAD_INVALID)

    def test_delete_reaches_those_who_had_the_document(self):
        sheet = self.create()
        child = self.create(type="item", subtype="move", data={}, parent=sheet.pk)
        self.set_access(self.gm, GM, sheet.pk, default_access=access.OBSERVER)
        alice, bob = self.join(self.alice), self.join(self.bob)
        self.subscribe(alice)
        self.subscribe(bob, type="item")
        self.subscribe(self.join(self.viewer))
        answer = self.ask(
            self.join(self.gm), {"type": "doc.delete", "id": str(sheet.pk)}
        )
        self.assertEqual((answer["type"], answer["id"]), ("doc.deleted", str(sheet.pk)))
        self.assertEqual(
            sorted(m["id"] for m in self.pushed(alice)),
            sorted([str(sheet.pk), str(child.pk)]),
        )
        self.assertEqual([m["id"] for m in self.pushed(bob)], [str(child.pk)])


class FanOutTest(DocSocketTestCase):
    def test_other_tables_of_the_game_and_no_other_game(self):
        second = self.docs_table()
        foreign = self.docs_table(game=self.other_game)
        here, there = self.join(self.gm, second), self.join(self.gm, foreign)
        self.subscribe(here)
        self.subscribe(there)
        self.create(name="Shared")
        [seen] = self.pushed(here)
        self.assertEqual(seen["doc"]["name"], "Shared")
        self.assertEqual(self.pushed(there), [])

    def test_only_matching_subscriptions_get_changes(self):
        gm = self.join(self.gm)
        self.subscribe(gm, type="item")
        self.create()
        self.assertEqual(self.pushed(gm), [])
        self.create(type="item", subtype="move", data={})
        self.assertEqual(len(self.pushed(gm)), 1)
        gm.send_json_to({"type": "doc.unsubscribe", "request": "r1"})
        self.create(type="item", subtype="move", data={})
        self.assertEqual(self.pushed(gm), [])

    def test_a_player_never_gets_above_their_level(self):
        sheet = self.create(data=character(look="grim", notes="secret"))
        self.set_access(
            self.gm,
            GM,
            sheet.pk,
            default_access=access.LIMITED,
            users={self.bob.pk: access.OBSERVER},
        )
        sockets = {
            user: self.join(user)
            for user in (self.alice, self.bob, self.viewer, self.gm)
        }
        for live in sockets.values():
            self.subscribe(live)
        self.ask(
            self.join(self.gm),
            {
                "type": "doc.update",
                "id": str(sheet.pk),
                "base": 2,
                "patch": [{"op": "replace", "path": "/data/notes", "value": "more"}],
            },
        )
        got = {}
        for user, live in sockets.items():
            got[user.username] = [
                (m["doc"]["access"], sorted(m["doc"]["data"]))
                for m in self.pushed(live)
            ]
        full = sorted(character(look="grim", notes="more"))
        self.assertEqual(
            got,
            {
                "alice": [(1, ["look"])],
                "bob": [(2, full)],
                "vera": [],
                "doc-gm": [(3, full)],
            },
        )

    def test_a_lowered_default_access_deletes_or_lowers(self):
        sheet = self.create(data=character(look="grim"))
        self.set_access(self.gm, GM, sheet.pk, default_access=access.OBSERVER)
        alice, bob = self.join(self.alice), self.join(self.bob)
        self.subscribe(alice)
        self.subscribe(bob)
        self.set_access(
            self.gm,
            GM,
            sheet.pk,
            default_access=access.NONE,
            users={self.bob.pk: access.LIMITED},
        )
        self.assertEqual(
            self.pushed(alice), [{"type": "doc.deleted", "id": str(sheet.pk)}]
        )
        [lowered] = self.pushed(bob)
        self.assertEqual(lowered["doc"]["access"], access.LIMITED)
        self.assertEqual(lowered["doc"]["data"], {"look": "grim"})

    def test_a_removed_row_and_a_new_owner(self):
        sheet = self.create()
        child = self.create(type="item", subtype="move", data={}, parent=sheet.pk)
        self.set_access(self.gm, GM, sheet.pk, users={self.alice.pk: access.OBSERVER})
        alice, bob = self.join(self.alice), self.join(self.bob)
        self.subscribe(alice)
        self.subscribe(bob)
        self.set_access(self.gm, GM, sheet.pk, owner=self.bob.pk)
        self.assertEqual(self.pushed(alice), [])
        self.assertEqual(
            sorted((m["doc"]["id"], m["doc"]["access"]) for m in self.pushed(bob)),
            sorted([(str(sheet.pk), 3), (str(child.pk), 3)]),
        )
        self.set_access(self.gm, GM, sheet.pk, users={self.alice.pk: access.NONE})
        self.assertEqual(
            sorted(m["id"] for m in self.pushed(alice)),
            sorted([str(sheet.pk), str(child.pk)]),
        )

    def test_a_new_query_for_a_request_forgets_what_it_no_longer_covers(self):
        sheet = self.create()
        self.set_access(self.gm, GM, sheet.pk, default_access=access.OBSERVER)
        alice = self.join(self.alice)
        request = self.subscribe(alice, type="actor")["request"]
        self.assertIn(str(sheet.pk), alice.consumer.docs.known)
        alice.send_json_to(
            {"type": "doc.subscribe", "request": request, "query": {"type": "item"}}
        )
        alice.receive_all()
        self.assertEqual(alice.consumer.docs.known, {})
        self.set_access(self.gm, GM, sheet.pk, default_access=access.NONE)
        self.assertEqual(self.pushed(alice), [])

    def test_a_document_never_sent_is_never_deleted(self):
        sheet = self.create()
        alice = self.join(self.alice)
        self.subscribe(alice)
        self.set_access(self.gm, GM, sheet.pk, default_access=access.OBSERVER)
        self.assertEqual(len(self.pushed(alice)), 1)
        self.set_access(self.gm, GM, sheet.pk, default_access=access.NONE)
        self.assertEqual(len(self.pushed(alice)), 1)
        self.set_access(self.gm, GM, sheet.pk, default_access=access.NONE)
        self.assertEqual(self.pushed(alice), [])

    def test_a_socket_that_left_the_table_gets_nothing(self):
        alice = self.join(self.alice)
        self.subscribe(alice)
        self.host.seats[self.table.pk].pop(self.alice.pk)
        alice.consumer.membership_checked_at = float("-inf")
        sheet = self.create()
        self.set_access(self.gm, GM, sheet.pk, default_access=access.OBSERVER)
        sent = []
        while alice.output:
            sent.append(alice.output.popleft())
        texts = [m.get("text", "") for m in sent]
        self.assertFalse(any("doc.upserted" in text for text in texts), texts)
        self.assertEqual(sent[-1], {"type": "websocket.close", "code": 4403})


class CapabilityTest(DocSocketTestCase):
    def test_a_table_without_docs_refuses_every_doc_message(self):
        table = self.docs_table(docs=False)
        gm = self.join(self.gm, table)
        for name in socket.HANDLERS:
            with self.subTest(name):
                answer = self.ask(gm, {"type": name, "id": str(uuid.uuid4())})
                self.assertEqual(answer["code"], protocol.CAPABILITY_MISSING)
        self.create()
        self.assertEqual(self.pushed(gm), [])

    def test_a_table_without_docs_costs_nothing_on_connect(self):
        table = self.docs_table(docs=False)
        layer = self.sockets.layer
        with CaptureQueriesContext(connection) as plain:
            self.join(self.gm, table)
        with CaptureQueriesContext(connection) as with_docs:
            self.join(self.gm, self.table)
        self.assertFalse(any("table_document" in q["sql"] for q in plain))
        self.assertEqual(len(plain), len(with_docs))
        groups = {name for name, channels in layer.groups.items() if channels}
        self.assertEqual(
            {name for name in groups if name.endswith("-docs")},
            {fanout.group(self.game.pk)},
        )
        self.assertEqual(len(layer.groups[fanout.group(self.game.pk)]), 1)

    def test_a_socket_leaves_the_group_when_it_closes(self):
        gm = self.join(self.gm)
        gm.disconnect()
        self.assertEqual(self.sockets.layer.groups[fanout.group(self.game.pk)], [])


class CoalescerTest(TestCase):
    def test_at_most_one_broadcast_per_interval_with_the_latest(self):
        a, b = str(uuid.uuid4()), str(uuid.uuid4())
        now = [0.0]
        scheduled = []
        coalescer = fanout.Coalescer(
            interval=0.25,
            clock=lambda: now[0],
            schedule=lambda delay, function: scheduled.append((delay, function)),
        )
        self.assertTrue(coalescer.offer(a))
        now[0] = 0.1
        self.assertFalse(coalescer.offer(a))
        self.assertFalse(coalescer.offer(a))
        self.assertTrue(coalescer.offer(b))
        self.assertEqual([round(delay, 3) for delay, _f in scheduled], [0.15])
        now[0] = 0.25
        with mock.patch.object(fanout, "_send") as send:
            scheduled[0][1]()
        send.assert_not_called()  # a is no document: nothing to send
        now[0] = 0.3
        self.assertFalse(coalescer.offer(a))
        now[0] = 0.6
        self.assertTrue(coalescer.offer(a))


class HeldBackTest(DocSocketTestCase):
    def test_updates_within_the_interval_arrive_once_with_the_latest(self):
        scheduled = []
        coalescer = fanout.Coalescer(
            interval=0.25,
            clock=lambda: 0.0 if not scheduled else 0.1,
            schedule=lambda delay, function: scheduled.append(function),
        )
        sheet = self.create()
        writer, reader = self.join(self.gm), self.join(self.gm)
        self.subscribe(reader)
        with mock.patch.object(fanout, "coalescer", coalescer):
            for base in range(3):
                answer = self.ask(
                    writer,
                    {
                        "type": "doc.update",
                        "id": str(sheet.pk),
                        "base": base + 1,
                        "patch": [
                            {"op": "replace", "path": "/data/harm", "value": base + 1}
                        ],
                    },
                )
                self.assertEqual(answer["doc"]["revision"], base + 2)
            self.assertEqual([m["doc"]["revision"] for m in self.pushed(reader)], [2])
            self.assertEqual(len(scheduled), 1)
            scheduled[0]()
            self.sockets.deliver()
        self.assertEqual([m["doc"]["revision"] for m in self.pushed(reader)], [4])
        # The writer subscribed to nothing: its answers were all it needed.
        self.assertEqual(self.pushed(writer), [])
