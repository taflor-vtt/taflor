"""A game's system across lock changes (``documents.migrations``, SPEC §5.5, §8.1): the
migration runner, the rollback rule (Q11), the system that stays on, ``extends`` (Q10) and
the change of a game's system (Q9)."""

import contextlib
import threading
import time
from unittest import mock

from django.db import close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase

from taflor_server import locks
from taflor_server.documents import errors, migrations, schemas, store
from taflor_server.host import ROLE_GM
from taflor_server.installs import services
from taflor_server.installs.tests.archives import plugin
from taflor_server.models import AuditEntry, Document, DocumentMigration
from taflor_server.testing.fixtures import make_game, make_user
from taflor_server.tests.test_locks import InstallMixin

V1 = {
    "type": "object",
    "required": ["hp"],
    "properties": {"hp": {"type": "integer"}, "look": {"type": "string"}},
}
V2 = {
    "type": "object",
    "required": ["health", "notes"],
    "properties": {
        "health": {"type": "integer", "maximum": 20},
        "notes": {"type": "string"},
        "look": {"type": "string"},
        "kind": {"type": "string"},
    },
    "additionalProperties": False,
}
TO_2 = [
    {"op": "rename", "path": "/hp", "name": "health"},
    {"op": "default", "path": "/notes", "value": ""},
    {"op": "map", "path": "/look", "values": [{"from": "grim", "to": "stern"}]},
]
MOVE = {"type": "object"}


def system(
    version, schema_version, schema, migrations_=(), *, extra_types=None, **fields
):
    types = {
        "actor": {
            "hero": {
                "schema": "schemas/hero.json",
                "schemaVersion": schema_version,
                "playerCreatable": True,
            }
        },
        **(extra_types or {}),
    }
    return plugin(
        {"schemas/hero.json": schema, "schemas/move.json": MOVE},
        id=fields.pop("id", "saga"),
        version=version,
        kind="system",
        api="^1.0",
        types=types,
        **({"migrations": list(migrations_)} if migrations_ else {}),
        **fields,
    )


class SystemMixin(InstallMixin):
    def setUp(self):
        super().setUp()
        schemas.forget()
        self.addCleanup(schemas.forget)
        self.gm = make_user("saga-gm")
        self.install(system("1.0.0", 1, V1))
        self.install(
            system(
                "2.0.0",
                2,
                V2,
                [{"type": "actor", "subtype": "hero", "to": 2, "steps": TO_2}],
            )
        )
        self.game = make_game(system="saga")
        locks.enable(self.game, "saga", "1.0.0")

    def hero(self, **data):
        return store.create(
            self.game,
            self.gm,
            ROLE_GM,
            system="saga",
            type="actor",
            subtype="hero",
            name="Rook",
            data=data,
        )

    def pinned(self):
        return locks.stored(self.reload())["pins"].get("saga")

    def reload(self):
        self.game.refresh_from_db()
        return self.game

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(locks.LockRefused) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        return caught.exception.message


class RunnerTest(SystemMixin, TestCase):
    def test_a_version_change_migrates_once(self):
        first, second = self.hero(hp=7, look="grim"), self.hero(hp=3)
        with self.captureOnCommitCallbacks(execute=True):
            locks.pin(self.game, "saga", "2.0.0")
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.data, {"health": 7, "notes": "", "look": "stern"})
        self.assertEqual(second.data, {"health": 3, "notes": ""})
        self.assertEqual(
            (first.schema_version, first.revision, first.size),
            (2, 2, store.size_of(first.name, first.data)),
        )
        run = DocumentMigration.objects.get()
        self.assertEqual(
            (run.system, run.from_version, run.to_version, run.documents),
            ("saga", "1.0.0", "2.0.0", 2),
        )
        locks.pin(self.game, "saga", "2.0.0")
        first.refresh_from_db()
        self.assertEqual(first.revision, 2)
        self.assertEqual(DocumentMigration.objects.count(), 1)

    def test_the_migrated_documents_go_out(self):
        self.hero(hp=1)
        changes = []
        store.on_change(changes.append)
        self.addCleanup(store.remove_listener, changes.append)
        with self.captureOnCommitCallbacks(execute=True):
            locks.pin(self.game, "saga", "2.0.0")
        self.assertEqual(
            [(c.action, c.document.schema_version) for c in changes],
            [(store.UPSERTED, 2)],
        )

    def test_a_failing_document_refuses_the_change_and_keeps_everything(self):
        fine, broken = self.hero(hp=7), self.hero(hp=50)
        message = self.refused(
            migrations.MIGRATION, locks.pin, self.game, "saga", "2.0.0"
        )
        self.assertIn("Rook", message)
        self.assertIn("/data/health", message)
        self.assertEqual(self.pinned(), "1.0.0")
        for document, data in ((fine, {"hp": 7}), (broken, {"hp": 50})):
            document.refresh_from_db()
            self.assertEqual(
                (document.data, document.schema_version, document.revision),
                (data, 1, 1),
            )
        self.assertFalse(DocumentMigration.objects.exists())

    def test_a_document_at_the_old_version_takes_no_write_after_the_change(self):
        hero = self.hero(hp=2)
        locks.pin(self.game, "saga", "2.0.0")
        with self.assertRaises(errors.DocumentError) as raised:
            store.update(
                self.game,
                self.gm,
                ROLE_GM,
                hero.pk,
                base=1,
                operations=[{"op": "replace", "path": "/data/hp", "value": 3}],
            )
        self.assertEqual(raised.exception.code, errors.DOC_CONFLICT)
        created = self.hero(health=1, notes="")
        self.assertEqual(created.schema_version, 2)

    def test_a_rollback_below_the_documents_version_is_refused(self):
        hero = self.hero(hp=4)
        locks.pin(self.game, "saga", "2.0.0")
        message = self.refused(
            migrations.MIGRATION, locks.pin, self.game, "saga", "1.0.0"
        )
        self.assertIn("schema version 1", message)
        self.assertEqual(self.pinned(), "2.0.0")
        hero.refresh_from_db()
        self.assertEqual((hero.schema_version, hero.revision), (2, 2))

    def test_a_version_without_the_type_is_refused(self):
        self.hero(hp=4)
        self.install(
            plugin(
                {"schemas/move.json": MOVE},
                id="saga",
                version="3.0.0",
                kind="system",
                api="^1.0",
                types={
                    "item": {
                        "move": {"schema": "schemas/move.json", "schemaVersion": 1}
                    }
                },
            )
        )
        message = self.refused(
            migrations.MIGRATION, locks.pin, self.game, "saga", "3.0.0"
        )
        self.assertIn("actor/hero", message)
        self.assertEqual(self.pinned(), "1.0.0")

    def test_a_game_without_documents_changes_freely(self):
        locks.pin(self.game, "saga", "2.0.0")
        locks.pin(self.game, "saga", "1.0.0")
        self.assertEqual(self.pinned(), "1.0.0")
        self.assertFalse(DocumentMigration.objects.exists())

    def test_the_update_of_all_games_leaves_a_refusing_game_alone(self):
        self.hero(hp=50)
        other = make_game(system="saga")
        locks.enable(other, "saga", "1.0.0")
        store.create(
            other,
            self.gm,
            ROLE_GM,
            system="saga",
            type="actor",
            subtype="hero",
            name="Wren",
            data={"hp": 1},
        )
        admin = make_user("saga-admin", is_superuser=True, is_staff=True)
        moved, left = services.update_all_games("saga", "2.0.0", actor=admin)
        self.assertEqual([game.pk for game in moved], [other.pk])
        self.assertEqual(
            [(game.pk, error.code) for game, error in left],
            [(self.game.pk, migrations.MIGRATION)],
        )
        self.assertEqual(self.pinned(), "1.0.0")
        self.assertEqual(
            Document.objects.get(game=other).data, {"health": 1, "notes": ""}
        )


def clock(version, schema_version, schema, migrations_=()):
    files = plugin(
        {"schemas/clock.json": schema},
        id="clock",
        version=version,
        kind="client",
        api="^1.0",
        entry="main.js",
        types={
            "plugin-state": {
                "clock": {
                    "schema": "schemas/clock.json",
                    "schemaVersion": schema_version,
                }
            }
        },
        **({"migrations": list(migrations_)} if migrations_ else {}),
    )
    files["main.js"] = b"export default {};"
    return files


class PluginStateTest(SystemMixin, TestCase):
    """A client plugin's own migrations for its ``plugin-state`` documents."""

    def setUp(self):
        super().setUp()
        self.install(
            clock(
                "1.0.0",
                1,
                {"type": "object", "properties": {"tick": {"type": "integer"}}},
            )
        )
        self.install(
            clock(
                "2.0.0",
                2,
                {
                    "type": "object",
                    "required": ["ticks"],
                    "properties": {"ticks": {"type": "integer"}},
                    "additionalProperties": False,
                },
                [
                    {
                        "type": "plugin-state",
                        "subtype": "clock",
                        "to": 2,
                        "steps": [{"op": "rename", "path": "/tick", "name": "ticks"}],
                    }
                ],
            )
        )
        locks.enable(self.game, "clock", "1.0.0")

    def state(self, **data):
        return store.create(
            self.game,
            self.gm,
            ROLE_GM,
            system="clock",
            type="plugin-state",
            subtype="clock",
            name="Doom",
            data=data,
        )

    def test_a_bump_migrates_the_plugins_own_documents(self):
        state, hero = self.state(tick=3), self.hero(hp=5)
        with self.captureOnCommitCallbacks(execute=True):
            locks.pin(self.game, "clock", "2.0.0")
        state.refresh_from_db()
        hero.refresh_from_db()
        self.assertEqual(
            (state.data, state.schema_version, state.revision), ({"ticks": 3}, 2, 2)
        )
        self.assertEqual((hero.data, hero.revision), ({"hp": 5}, 1))
        run = DocumentMigration.objects.get()
        self.assertEqual(
            (run.system, run.from_version, run.to_version, run.documents),
            ("clock", "1.0.0", "2.0.0", 1),
        )

    def test_a_rollback_below_the_documents_version_is_refused(self):
        state = self.state(tick=1)
        locks.pin(self.game, "clock", "2.0.0")
        message = self.refused(
            migrations.MIGRATION, locks.pin, self.game, "clock", "1.0.0"
        )
        self.assertIn("clock 1.0.0 has plugin-state/clock at schema version 1", message)
        self.assertEqual(locks.stored(self.reload())["pins"].get("clock"), "2.0.0")
        state.refresh_from_db()
        self.assertEqual((state.schema_version, state.revision), (2, 2))

    def test_one_change_shares_one_budget_across_its_plugins(self):
        self.state(tick=1)
        self.hero(hp=1)
        old = locks.resolve(self.reload())
        with mock.patch.object(migrations, "migrate"):
            locks.pin(self.game, "clock", "2.0.0")
            locks.pin(self.game, "saga", "2.0.0")
        new = locks.resolve(self.reload())

        def change():
            with transaction.atomic():
                migrations.check_lock_change(self.game, old, new, None, disabling=False)
                transaction.set_rollback(True)

        work = migrations.DOCUMENT_WORK + 200
        with mock.patch.object(migrations, "REQUEST_WORK", work):
            # Each plugin alone fits.
            with mock.patch.object(migrations, "shared_budget", contextlib.nullcontext):
                change()
            # Together they don't: clock goes first, and saga is refused.
            with self.assertRaises(locks.LockRefused) as caught:
                change()
        self.assertEqual(caught.exception.code, migrations.MIGRATION)
        self.assertIn("of saga", caught.exception.message)


class RequestCapTest(SystemMixin, TestCase):
    """A run in a request stops at ``REQUEST_WORK``, with the CLI command that does it;
    the CLI has no limit."""

    def test_refused_by_count_and_bytes_before_it_reads_a_document(self):
        for _ in range(3):
            self.hero(hp=2, look="a long look")
        with (
            mock.patch.object(migrations, "REQUEST_WORK", 3 * migrations.DOCUMENT_WORK),
            mock.patch.object(migrations, "apply_step") as apply,
        ):
            message = self.refused(
                migrations.MIGRATION, locks.pin, self.game, "saga", "2.0.0"
            )
        apply.assert_not_called()
        self.assertIn("Migrating 3 documents of saga takes longer", message)
        self.assertIn(
            f"taflor plugin update saga --version 2.0.0 --game {self.game.key}", message
        )
        self.assertEqual(self.pinned(), "1.0.0")
        self.assertFalse(Document.objects.filter(schema_version=2).exists())

    def test_refused_by_the_validation_steps_it_takes(self):
        self.hero(hp=2)
        self.hero(hp=3)
        with (
            mock.patch.object(migrations, "DOCUMENT_WORK", 0),
            mock.patch.object(migrations, "BYTES_PER_WORK", 10**9),
            mock.patch.object(migrations, "STEP_WORK", 0),
            mock.patch.object(migrations, "REQUEST_WORK", 12),
        ):
            message = self.refused(
                migrations.MIGRATION, locks.pin, self.game, "saga", "2.0.0"
            )
        self.assertIn("takes longer than a page may hold the game", message)
        self.assertEqual(self.pinned(), "1.0.0")

    def many_steps(self, game=None):
        """saga 3.0.0: the steps to 2, then 64 that change nothing."""
        self.install(
            system(
                "3.0.0",
                3,
                V2,
                [
                    {"type": "actor", "subtype": "hero", "to": 2, "steps": TO_2},
                    {
                        "type": "actor",
                        "subtype": "hero",
                        "to": 3,
                        "steps": [{"op": "delete", "path": "/gone"}] * 64,
                    },
                ],
            ),
            game=game,
        )

    def test_refused_by_the_migration_steps_before_it_reads_a_document(self):
        self.many_steps()
        for _ in range(5):
            self.hero(hp=2)
        # Count, bytes and validation fit, the 5 x 67 steps don't.
        work = 5 * migrations.DOCUMENT_WORK + 500
        with (
            mock.patch.object(migrations, "REQUEST_WORK", work),
            mock.patch.object(migrations, "apply_step") as apply,
        ):
            message = self.refused(
                migrations.MIGRATION, locks.pin, self.game, "saga", "3.0.0"
            )
        apply.assert_not_called()
        self.assertIn("Migrating 5 documents of saga takes longer", message)
        self.assertEqual(self.pinned(), "1.0.0")
        with (
            mock.patch.object(migrations, "REQUEST_WORK", work),
            mock.patch.object(migrations, "STEP_WORK", 0),
        ):
            locks.pin(self.game, "saga", "3.0.0")
        self.assertEqual(
            set(Document.objects.values_list("schema_version", flat=True)), {3}
        )

    def test_the_cli_runs_a_version_the_game_uploaded(self):
        """A GM's upload: both versions are installed in the game's namespace only."""
        import io

        from django.core.management import call_command

        game = make_game(system="tale")
        self.install(system("1.0.0", 1, V1, id="tale"), game=game)
        self.install(
            system(
                "2.0.0",
                2,
                V2,
                [{"type": "actor", "subtype": "hero", "to": 2, "steps": TO_2}],
                id="tale",
            ),
            game=game,
        )
        locks.enable(game, "tale", "1.0.0")
        store.create(
            game,
            self.gm,
            ROLE_GM,
            system="tale",
            type="actor",
            subtype="hero",
            name="Wren",
            data={"hp": 1},
        )
        with mock.patch.object(migrations, "REQUEST_WORK", 1):
            message = self.refused(
                migrations.MIGRATION, locks.pin, game, "tale", "2.0.0"
            )
            command = f"taflor plugin update tale --version 2.0.0 --game {game.key}"
            self.assertIn(command, message)
            out = io.StringIO()
            call_command(*command.split()[1:], stdout=out)
        self.assertIn("tale 2.0.0 is installed already.", out.getvalue())
        self.assertIn(f"The game {game.key} uses tale 2.0.0 now.", out.getvalue())
        self.assertEqual(Document.objects.get(system="tale").schema_version, 2)

    def test_the_cli_has_no_limit(self):
        import io

        from django.core.management import call_command

        self.hero(hp=2)
        with mock.patch.object(migrations, "REQUEST_WORK", 1):
            self.refused(migrations.MIGRATION, locks.pin, self.game, "saga", "2.0.0")
            out = io.StringIO()
            call_command(
                "plugin",
                "update",
                "saga",
                "--version",
                "2.0.0",
                "--game",
                self.game.key,
                stdout=out,
            )
        self.assertIn(f"The game {self.game.key} uses saga 2.0.0 now.", out.getvalue())
        self.assertEqual(Document.objects.get().schema_version, 2)

    def test_the_games_of_an_update_of_all_share_one_budget(self):
        self.hero(hp=2)
        other = make_game(system="saga")
        locks.enable(other, "saga", "1.0.0")
        store.create(
            other,
            self.gm,
            ROLE_GM,
            system="saga",
            type="actor",
            subtype="hero",
            name="Wren",
            data={"hp": 1},
        )
        admin = make_user("saga-admin", is_superuser=True, is_staff=True)
        with mock.patch.object(
            migrations, "REQUEST_WORK", migrations.DOCUMENT_WORK + 200
        ):
            moved, left = services.update_all_games("saga", "2.0.0", actor=admin)
        self.assertEqual([game.pk for game in moved], [self.game.pk])
        self.assertEqual([game.pk for game, _error in left], [other.pk])
        self.assertIn("taflor plugin update saga", left[0][1].message)


class BatchedUpsertTest(SystemMixin, TestCase):
    def test_one_pass_with_the_access_of_each(self):
        from taflor_server.documents import fanout
        from taflor_server.models import DocumentAccess

        first, second = self.hero(hp=1), self.hero(hp=2)
        player = make_user("saga-player")
        DocumentAccess.objects.create(document=second, user=player, level=2)
        child = Document.objects.create(
            game=self.game,
            system="saga",
            type="actor",
            subtype="hero",
            name="Shadow",
            parent=second,
            data={"hp": 1},
            size=10,
            schema_version=1,
            revision=1,
        )
        self.assertEqual(
            fanout.access_of_many([first, second, child]),
            {d.pk: fanout.access_of(d) for d in (first, second, child)},
        )
        child.delete()
        with (
            mock.patch.object(fanout, "_send_many") as send,
            self.captureOnCommitCallbacks(execute=True),
        ):
            locks.pin(self.game, "saga", "2.0.0")
        send.assert_called_once()
        events = dict(
            (event["id"], (game_id, event)) for game_id, event in send.call_args[0][0]
        )
        self.assertEqual(set(events), {str(first.pk), str(second.pk)})
        game_id, event = events[str(second.pk)]
        self.assertEqual(game_id, self.game.pk)
        self.assertEqual(
            (event["revision"], event["access"]["rows"]), (2, {str(player.pk): 2})
        )

    def test_a_parent_deleted_since_loses_only_its_child(self):
        from taflor_server.documents import fanout

        first, parent = self.hero(hp=1), self.hero(hp=2)
        child = Document.objects.create(
            game=self.game,
            system="saga",
            type="actor",
            subtype="hero",
            name="Shadow",
            parent=parent,
            data={"hp": 1},
            size=10,
            schema_version=1,
            revision=1,
        )
        parent.delete()
        with mock.patch.object(fanout, "_send_many") as send:
            fanout.broadcast_many(
                [store.Change(store.UPSERTED, document) for document in (first, child)]
            )
        self.assertEqual(
            [event["id"] for _game_id, event in send.call_args[0][0]], [str(first.pk)]
        )


class SystemStaysOnTest(SystemMixin, TestCase):
    def test_the_games_system_can_not_be_switched_off(self):
        self.refused(migrations.SYSTEM, locks.disable, self.game, "saga")
        self.assertEqual(self.pinned(), "1.0.0")

    def test_another_system_plugin_can(self):
        self.install(system("1.0.0", 1, V1, id="rival"))
        locks.enable(self.game, "rival", "1.0.0")
        locks.disable(self.game, "rival")

    def test_a_host_system_is_never_read(self):
        """PhaseSix's state: ``system="phasesix"`` and an enabled client plugin of that id.
        Each plugin's own ``plugin-state`` documents are migrated, nothing else."""
        self.install(plugin(id="phasesix", version="1.0.0", kind="client", api="^1.0"))
        for value in ("phasesix", "own-host-system", ""):
            with self.subTest(system=value):
                game = make_game(system=value)
                with (
                    mock.patch.object(migrations, "migrate") as migrate,
                    mock.patch.object(schemas, "entry") as entry,
                ):
                    if value == "phasesix":
                        locks.enable(game, "phasesix", "1.0.0")
                        locks.disable(game, "phasesix")
                    locks.enable(game, "saga", "1.0.0")
                    locks.pin(game, "saga", "2.0.0")
                self.assertEqual(
                    {call.kwargs["types"] for call in migrate.call_args_list},
                    {(schemas.PLUGIN_STATE,)},
                )
                entry.assert_not_called()
                game.refresh_from_db()
                self.assertEqual(game.system, value)


class ExtendsTest(SystemMixin, TestCase):
    def test_the_target_must_be_installed_at_its_range(self):
        self.install(
            system(
                "1.0.0", 1, V1, id="saga-ext", extends={"id": "saga", "version": "^3"}
            )
        )
        self.install(
            system(
                "1.1.0", 1, V1, id="saga-ext", extends={"id": "saga", "version": "^2"}
            )
        )
        message = self.refused(
            migrations.EXTENDS, locks.enable, self.game, "saga-ext", "1.0.0"
        )
        self.assertIn("saga ^3", message)
        locks.enable(self.game, "saga-ext", "1.1.0")


class SetSystemTest(SystemMixin, TestCase):
    def test_refused_while_the_game_has_documents_of_its_system(self):
        self.hero(hp=1)
        self.hero(hp=2)
        with self.assertRaises(services.Refused) as raised:
            services.set_system(self.game, "standard", actor=self.gm_admin())
        self.assertEqual(raised.exception.code, "documents")
        self.assertIn("2 documents", raised.exception.message)
        self.assertEqual(self.reload().system, "saga")

    def gm_admin(self):
        return make_user("root", is_superuser=True, is_staff=True)

    def test_changed_without_documents_with_an_audit_row(self):
        admin = self.gm_admin()
        services.set_system(self.game, "standard", actor=admin)
        self.assertEqual(self.reload().system, "standard")
        entry = AuditEntry.objects.get(action=services.GAME_SYSTEM)
        self.assertEqual(entry.detail, {"from": "saga", "to": "standard"})
        # The old system may go now.
        locks.disable(self.game, "saga")

    def test_a_system_plugin_that_is_off_is_switched_on(self):
        game = make_game(system="")
        services.set_system(game, "saga", actor=self.gm_admin())
        game.refresh_from_db()
        self.assertEqual(game.system, "saga")
        self.assertIsNotNone(migrations.system_plugin(locks.resolve(game), "saga"))

    def test_a_stranger_may_not(self):
        with self.assertRaises(services.Refused) as raised:
            services.set_system(self.game, "standard", actor=make_user("nobody"))
        self.assertEqual(raised.exception.code, "permission")


class StepsTest(TestCase):
    def apply(self, data, *steps):
        for step in steps:
            data = migrations.apply_step(data, step)
        return data

    def test_each_step(self):
        data = {"a": {"b": 1}, "list": [1, 2], "x": "old"}
        self.assertEqual(
            self.apply(
                data,
                {"op": "rename", "path": "/a/b", "name": "c"},
                {"op": "move", "from": "/x", "path": "/new/place"},
                {"op": "delete", "path": "/list/0"},
                {"op": "default", "path": "/a/d", "value": [1]},
                {"op": "default", "path": "/a/c", "value": 9},
                {
                    "op": "map",
                    "path": "/a/c",
                    "values": [{"from": True, "to": 0}, {"from": 1, "to": 2}],
                },
            ),
            {"a": {"c": 2, "d": [1]}, "list": [2], "new": {"place": "old"}},
        )

    def test_a_missing_place_does_nothing(self):
        data = {"a": 1}
        for step in (
            {"op": "rename", "path": "/b", "name": "c"},
            {"op": "move", "from": "/b", "path": "/c"},
            {"op": "delete", "path": "/b/c"},
            {"op": "map", "path": "/b", "values": [{"from": None, "to": 1}]},
        ):
            self.assertEqual(migrations.apply_step(data, step), {"a": 1})

    def test_a_way_through_no_object_fails(self):
        for step in (
            {"op": "default", "path": "/a/b", "value": 1},
            {"op": "move", "from": "/c", "path": "/a/b"},
            {"op": "default", "path": "/list/5", "value": 1},
            {"op": "move", "from": "/c", "path": "/c/d"},
            {"op": "jump", "path": "/a"},
        ):
            with self.subTest(step=step), self.assertRaises(migrations.StepFailed):
                migrations.apply_step({"a": 1, "c": {}, "list": []}, step)


class RaceTest(SystemMixin, TransactionTestCase):
    """A ``doc.update`` and a ``doc.create`` racing the runner wait for the game's row and
    are never stored at the old version."""

    def test_racing_update_and_create(self):
        hero = self.hero(hp=5)
        holding, release = threading.Event(), threading.Event()
        original = migrations.apply_step

        def slow_step(data, step):
            holding.set()
            release.wait(10)
            return original(data, step)

        results = {}

        def run(name, call):
            try:
                results[name] = call()
            except Exception as error:  # noqa: BLE001 - the outcome is the test's
                results[name] = error
            finally:
                close_old_connections()
                connection.close()

        def update():
            return store.update(
                self.game,
                self.gm,
                ROLE_GM,
                hero.pk,
                base=1,
                operations=[{"op": "replace", "path": "/data/hp", "value": 6}],
            )

        def create():
            return self.hero(health=2, notes="")

        with mock.patch.object(migrations, "apply_step", side_effect=slow_step):
            runner = threading.Thread(
                target=run,
                args=("pin", lambda: locks.pin(self.game, "saga", "2.0.0")),
            )
            runner.start()
            self.assertTrue(holding.wait(10))
            racers = [
                threading.Thread(target=run, args=("update", update)),
                threading.Thread(target=run, args=("create", create)),
            ]
            for racer in racers:
                racer.start()
            time.sleep(0.3)
            self.assertNotIn("update", results)  # waiting for the game's row
            release.set()
            runner.join(10)
            for racer in racers:
                racer.join(10)
        self.assertNotIsInstance(results["pin"], Exception, results["pin"])
        self.assertIsInstance(results["update"], errors.DocumentError)
        self.assertEqual(results["update"].code, errors.DOC_CONFLICT)
        self.assertEqual(results["create"].schema_version, 2)
        hero.refresh_from_db()
        self.assertEqual(
            (hero.data, hero.schema_version), ({"health": 5, "notes": ""}, 2)
        )
        retried = store.update(
            self.game,
            self.gm,
            ROLE_GM,
            hero.pk,
            base=hero.revision,
            operations=[{"op": "replace", "path": "/data/health", "value": 6}],
        )
        self.assertEqual(retried.data["health"], 6)
        self.assertFalse(
            Document.objects.filter(game=self.game, schema_version=1).exists()
        )
