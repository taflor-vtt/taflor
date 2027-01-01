"""Data-key policies (SPEC §5.3) and objects of unavailable kinds (§5.2)."""

from django.test import SimpleTestCase, TestCase

from taflor_server import data_policies, operations, protocol, registry
from taflor_server.host import DataKeyPolicy
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import add_extension, create_table_world


def declared(kind):
    return {policy.key for policy in data_policies.CORE_POLICIES if policy.kind == kind}


class CorePolicyTests(SimpleTestCase):
    def test_the_core_hides_nothing_from_players(self):
        # ``data_policies.for_shaping`` leaves the core's policies out.
        for policy in data_policies.CORE_POLICIES:
            with self.subTest(kind=policy.kind, key=policy.key):
                self.assertEqual(policy.visible_to, "all")
                self.assertIsNone(policy.hidden_by)

    def test_every_core_kind_and_validated_key_is_declared(self):
        kinds = {policy.kind for policy in data_policies.CORE_POLICIES}
        self.assertEqual(kinds, {*TableObject.CORE_KINDS, *TableObject.BUNDLED_KINDS})
        self.assertLessEqual(set(protocol.PATH_DATA_KEYS), declared("paths:path"))
        self.assertLessEqual(set(protocol.DIE_KEYS), declared("dice:die"))
        self.assertLessEqual(set(protocol.GMINFO_DEFAULTS), declared("gminfo:gminfo"))
        self.assertLessEqual(
            set(protocol.MEASURE_DEFAULTS), declared("measure:measure")
        )
        keys = [(policy.kind, policy.key) for policy in data_policies.CORE_POLICIES]
        self.assertEqual(len(keys), len(set(keys)))

    def test_guarded_keys_name_existing_switches(self):
        from taflor_server import permissions

        for policy in data_policies.CORE_POLICIES:
            if not policy.writable_by.startswith("player-permission:"):
                continue
            switch = policy.writable_by.removeprefix("player-permission:")
            kind, _dot, prop = switch.partition(".")
            with self.subTest(policy=policy):
                self.assertEqual(kind, policy.kind)
                self.assertIn(policy.key, permissions.PROPERTIES[kind][prop])

    def test_extensions_register_policies(self):
        add_extension(self, "pbta")
        policy = DataKeyPolicy("token", "mood", visible_to="gm")
        registry.data_policies.register(policy, extension="pbta")
        self.assertEqual(data_policies.for_writes([], {"pbta"})[0], policy)
        self.assertEqual(data_policies.for_shaping([], {"pbta"}), [policy])
        # Only the extensions enabled for the table's game count.
        self.assertEqual(data_policies.for_shaping([], set()), [])
        self.assertNotIn(policy, data_policies.for_writes([], set()))


class EnforcementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def setUp(self):
        self.note = TableObject.objects.create(
            table=self.table, kind="note", data={"text": "hi"}
        )

    def update(self, data, as_gm=True):
        return operations.update_object(
            self.table, self.note.pk, {"data": data}, as_gm=as_gm
        )

    def test_keys_without_a_policy_are_refused(self):
        for data in ({"mood": "ok"}, {"text": "x", "grid": {}}):
            with self.subTest(data=data):
                with self.assertRaises(ProtocolError) as refused:
                    self.update(data)
                self.assertEqual(refused.exception.code, protocol.PAYLOAD_INVALID)
        self.note.refresh_from_db()
        self.assertEqual(self.note.data, {"text": "hi"})

    def test_ext_holds_each_plugins_own_keys(self):
        self.update({"ext": {"sticky-notes": {"pinned": True}}})
        self.update({"ext": {"dice-log": {"rolls": [1, 2]}}})
        self.note.refresh_from_db()
        self.assertEqual(
            self.note.data["ext"],
            {"sticky-notes": {"pinned": True}, "dice-log": {"rolls": [1, 2]}},
        )
        # None removes one plugin's part.
        self.update({"ext": {"sticky-notes": None}})
        self.note.refresh_from_db()
        self.assertEqual(self.note.data["ext"], {"dice-log": {"rolls": [1, 2]}})
        for ext in ([1], {"Not An Id": {}}, {"x": {}}, {"dice-log": [1, 2]}, "text"):
            with self.subTest(ext=ext):
                with self.assertRaises(ProtocolError) as refused:
                    self.update({"ext": ext})
                self.assertEqual(refused.exception.code, protocol.PAYLOAD_INVALID)

    def test_texts_the_database_cannot_store_are_refused(self):
        texts = ("a\x00b", "\ud83d", "\udc00x")
        for text in texts:
            for patch in (
                {"name": text},
                {"data": {"text": text}},
                {"data": {"ext": {"sticky-notes": {"a": [text]}}}},
                {"data": {"ext": {"sticky-notes": {text: 1}}}},
            ):
                with self.subTest(patch=ascii(patch)):
                    with self.assertRaises(ProtocolError) as refused:
                        operations.update_object(self.table, self.note.pk, patch)
                    self.assertEqual(refused.exception.code, protocol.PAYLOAD_INVALID)
                    with self.assertRaises(ProtocolError) as refused:
                        operations.create_object(self.table, self.gm, "note", patch)
                    self.assertEqual(refused.exception.code, protocol.PAYLOAD_INVALID)
        # A whole pair is one character, and an escaped backslash is no escape.
        self.update({"text": "\U0001f600 \\u0000"})
        self.note.refresh_from_db()
        self.assertEqual(self.note.data["text"], "\U0001f600 \\u0000")

    def test_a_registered_policy_allows_its_key(self):
        add_extension(self, "pbta")
        registry.data_policies.register(DataKeyPolicy("note", "mood"), extension="pbta")
        self.update({"mood": "ok"})
        self.note.refresh_from_db()
        self.assertEqual(self.note.data["mood"], "ok")


class UnavailableKindTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.orphan = TableObject.objects.create(
            table=cls.table, kind="gone:clock", name="Clock", data={"ticks": 3}
        )

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        self.assertTrue(socket.connect()[0])
        return socket, socket.receive_json_from()

    def error(self, socket, message):
        socket.send_json_to(message)
        received = receive_until(socket, lambda ms: ms and ms[-1]["type"] == "error")
        return received[-1]

    def test_objects_of_unknown_kinds_are_kept_sent_and_not_changed(self):
        gm, state = self.join(self.gm)
        sent = next(obj for obj in state["objects"] if obj["id"] == str(self.orphan.pk))
        self.assertEqual((sent["kind"], sent["data"]), ("gone:clock", {"ticks": 3}))
        orphan = str(self.orphan.pk)
        for message in (
            {"type": "object.update", "id": orphan, "patch": {"x": 5}},
            {"type": "object.preview", "id": orphan, "patch": {"x": 5}},
            {
                "type": "object.duplicate",
                "ids": [orphan],
                "x": 0,
                "y": 0,
                "request": "copy",
            },
            {"type": "object.create", "kind": "gone:clock", "x": 0, "y": 0},
        ):
            with self.subTest(message=message["type"]):
                error = self.error(gm, message)
                self.assertEqual(error.get("code"), protocol.KIND_UNAVAILABLE, error)
        self.orphan.refresh_from_db()
        self.assertEqual(self.orphan.x, 0)
        # The GM can still remove it.
        gm.send_json_to({"type": "object.delete", "id": orphan})
        receive_until(gm, lambda ms: ms and ms[-1]["type"] == "object.deleted")
        self.assertFalse(TableObject.objects.filter(pk=self.orphan.pk).exists())

    def test_registered_kinds_are_available(self):
        self.assertFalse(protocol.kind_available("gone:clock"))
        add_extension(self, "gone")
        registry.object_kinds.register("gone:clock", schema={}, extension="gone")
        self.assertTrue(protocol.kind_available("gone:clock"))

    def test_the_gm_creates_objects_of_registered_kinds(self):
        gm, _ = self.join(self.gm)
        player, _ = self.join(self.player)
        message = {"type": "object.create", "kind": "pbta:clock", "x": 5, "y": 5}
        self.assertEqual(self.error(gm, message)["code"], protocol.KIND_UNAVAILABLE)

        add_extension(self, "pbta")
        # Its data keys follow its schema, as for a plugin's kind (§7.7).
        registry.object_kinds.register(
            "pbta:clock",
            schema={"properties": {"segments": {"type": "integer"}}},
            extension="pbta",
        )
        gm.send_json_to({**message, "data": {"segments": 4}})
        received = receive_until(
            gm, lambda ms: ms and ms[-1]["type"] == "object.upserted"
        )
        created = received[-1]["object"]
        self.assertEqual(
            (created["kind"], created["data"]), ("pbta:clock", {"segments": 4})
        )
        obj = TableObject.objects.get(pk=created["id"])
        self.assertEqual((obj.x, obj.y), (5, 5))
        # Players don't, unless they edit everything.
        self.assertEqual(self.error(player, message)["code"], protocol.ROLE_DENIED)
