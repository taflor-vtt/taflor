"""The server's listener hooks (SPEC §9.3, ``api.hooks``): sent after the commit, with the
arguments of the catalogue ``server-hooks.json``, robust against a failing receiver."""

from pathlib import Path
from types import SimpleNamespace

import taflor_protocol
from django.test import TestCase

from taflor_server import api, dice, hooks
from taflor_server.documents import store
from taflor_server.host import RollResult
from taflor_server.models import Table, TableObject
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world


class Heard:
    """A receiver that keeps what each signal sent, connected for one test."""

    def __init__(self, test, *signals):
        self.calls = []
        for signal in signals:
            signal.connect(self, weak=False)
            test.addCleanup(signal.disconnect, self)

    def __call__(self, sender, signal, **kwargs):
        self.calls.append((hooks._name(signal), sender, kwargs))

    def names(self):
        return [name for name, _sender, _kwargs in self.calls]


class CatalogueTests(TestCase):
    def test_the_catalogue_lists_every_hook(self):
        self.assertEqual(list(taflor_protocol.server_hooks()), list(hooks.ALL))
        self.assertIn("hooks", api.__all__)
        self.assertIs(api.hooks, hooks)

    def test_the_reference_lists_every_hook(self):
        page = (
            Path(__file__).resolve().parents[3]
            / "docs/extending/reference/server-api.md"
        )
        text = page.read_text(encoding="utf-8")
        for name in hooks.ALL:
            with self.subTest(hook=name):
                self.assertIn(f"| `{name}` |", text)

    def test_the_document_store_listens(self):
        self.assertIn(hooks._store_changed, store._listeners)


class HookTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def check_arguments(self, heard):
        """Each call has the catalogue's arguments and sender."""
        catalogue = taflor_protocol.server_hooks()
        for name, sender, kwargs in heard.calls:
            with self.subTest(hook=name):
                self.assertEqual(set(kwargs), set(catalogue[name]["arguments"]))
                expected = catalogue[name].get("sender")
                self.assertEqual(getattr(sender, "__name__", sender), expected)

    def test_tables(self):
        heard = Heard(self, hooks.table_created, hooks.table_deleted)
        with self.captureOnCommitCallbacks(execute=True):
            table = api.create_table(self.game, "Cellar", self.gm)
            self.assertEqual(heard.calls, [])
        with self.captureOnCommitCallbacks(execute=True):
            table_id = table.pk
            table.delete()
        self.assertEqual(heard.names(), ["table_created", "table_deleted"])
        self.assertEqual(
            heard.calls[1][2], {"table_id": table_id, "game_id": self.game.pk}
        )
        self.check_arguments(heard)

    def test_objects(self):
        heard = Heard(
            self, hooks.object_created, hooks.object_changed, hooks.object_deleted
        )
        with self.captureOnCommitCallbacks(execute=True):
            note = api.create_object(
                self.table, self.gm, api.KIND_NOTE, {"x": 0, "y": 0}
            )
        with self.captureOnCommitCallbacks(execute=True):
            api.update_object(self.table, note.pk, {"x": 40})
        with self.captureOnCommitCallbacks(execute=True):
            api.delete_object(self.table, note)
        self.assertEqual(
            heard.names(), ["object_created", "object_changed", "object_deleted"]
        )
        # A save of every field names none.
        self.assertIsNone(heard.calls[1][2]["fields"])
        self.assertEqual(heard.calls[1][2]["obj"].x, 40)
        self.assertEqual(heard.calls[2][2]["kind"], "note")
        self.check_arguments(heard)

    def test_many_objects_send_one_each(self):
        heard = Heard(self, hooks.object_created)
        with self.captureOnCommitCallbacks(execute=True):
            api.create_objects(
                self.table,
                [
                    {"kind": api.KIND_NOTE, "x": 0, "y": 0},
                    {"kind": api.KIND_NOTE, "x": 300, "y": 0},
                ],
            )
        self.assertEqual(heard.names(), ["object_created", "object_created"])

    def test_derived_fields_send_nothing(self):
        note = TableObject.objects.create(table=self.table, kind="note")
        heard = Heard(self, hooks.object_changed)
        with self.captureOnCommitCallbacks(execute=True):
            note.fogged = True
            note.save(update_fields=["fogged", "modified_at"])
            hooks.objects_changed([note], ["unfit", "modified_at"])
        self.assertEqual(heard.calls, [])

    def test_combat_and_rolls(self):
        heard = Heard(self, hooks.combat_changed, hooks.roll_recorded)
        token = api.create_object(
            self.table,
            self.gm,
            api.KIND_TOKEN,
            {"x": 0, "y": 0, "source": self.character.as_dict()},
        )
        with self.captureOnCommitCallbacks(execute=True):
            api.add_combatant(self.table, token.pk)
        result = RollResult(expression="1d20", dice=[], total=17)
        message = {"type": "dice.rolled", "expression": "1d20", "total": 17}
        with self.captureOnCommitCallbacks(execute=True):
            dice.record_roll(self.table, self.gm, None, result, message)
        self.assertEqual(heard.names(), ["combat_changed", "roll_recorded"])
        self.check_arguments(heard)

    def test_documents(self):
        heard = Heard(self, hooks.doc_changed)
        change = store.Change(store.DELETED, SimpleNamespace(pk=1), deleted=[1, 2])
        hooks._store_changed(change)
        self.assertEqual(
            heard.calls[0][2],
            {"document": change.document, "action": "deleted", "deleted": [1, 2]},
        )

    def test_a_failing_receiver_is_logged_and_the_others_run(self):
        def broken(sender, **kwargs):
            raise RuntimeError("boom")

        hooks.table_created.connect(broken, weak=False)
        self.addCleanup(hooks.table_created.disconnect, broken)
        heard = Heard(self, hooks.table_created)
        with (
            self.assertLogs("taflor_server.hooks", "ERROR") as logs,
            self.captureOnCommitCallbacks(execute=True),
        ):
            api.create_table(self.game, "Attic", self.gm)
        self.assertEqual(heard.names(), ["table_created"])
        self.assertIn("broken", logs.output[0])

    def test_nothing_is_queued_without_receivers(self):
        self.assertFalse(hooks.object_changed.has_listeners(TableObject))
        with self.captureOnCommitCallbacks() as callbacks:
            Table.objects.filter(pk=self.table.pk).first().save()
            api.create_object(self.table, self.gm, api.KIND_NOTE, {"x": 0, "y": 0})
        self.assertFalse(
            any("hooks" in getattr(c, "__module__", "") for c in callbacks)
        )


class MemberJoinedTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_the_first_socket_of_a_user(self):
        heard = Heard(self, hooks.member_joined)
        self.join(self.gm)
        self.join(self.gm)
        self.join(self.player)
        self.assertEqual(
            [kwargs["user"] for _name, _sender, kwargs in heard.calls],
            [self.gm, self.player],
        )
