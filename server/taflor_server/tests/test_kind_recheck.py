"""The stored objects of a plugin's kinds checked again when the plugin's version in a game
changes (SPEC §7.7, ``kind_recheck``): marked ``unfit`` and kept when they fail, cleared when
they fit again, within the lock change's budget."""

import io
import json
from unittest import mock

from django.core.management import call_command
from django.test import TestCase

from taflor_server import hooks, kind_recheck, locks, operations
from taflor_server.documents import migrations
from taflor_server.locks import LockRefused
from taflor_server.models import Game, TableObject
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.test_copy_paste import replied
from taflor_server.tests.test_locks import InstallMixin
from taflor_server.tests.test_plugin_kinds import LAMP, lamp
from taflor_server.tests.utils import create_table_world

#: Version 2.0.0 of ``glow``: a lamp glows at most 1 and has a colour by default.
STRICT = {
    "type": "object",
    "properties": {
        "glow": {"type": "number", "minimum": 0, "maximum": 1},
        "colour": {"type": "string"},
    },
}


def strict_lamp():
    files = lamp(version="2.0.0", defaults={"data": {"colour": "amber"}})
    files["kinds/lamp.json"] = json.dumps(STRICT).encode()
    return files


class RecheckTests(InstallMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.install(lamp())
        self.install(strict_lamp())
        locks.enable(self.game, "glow", "1.0.0")
        self.bright = self.lamp({"glow": 2})
        self.dim = self.lamp({"glow": 1})
        self.sent = []
        self.enterContext(
            mock.patch(
                "taflor_server.protocol.broadcast_upserted",
                side_effect=lambda obj, **kwargs: self.sent.append(obj.pk),
            )
        )

    def lamp(self, data, **fields):
        return TableObject.objects.create(
            table=self.table, kind=LAMP, x=0, y=0, data=data, **fields
        )

    def game_now(self):
        return Game.objects.get(pk=self.game.pk)

    def stored(self, obj):
        obj.refresh_from_db()
        return obj.unfit, obj.data

    def test_an_update_to_a_stricter_schema_marks_what_doesnt_fit(self):
        with self.captureOnCommitCallbacks(execute=True):
            locks.pin(self.game_now(), "glow", "2.0.0")
        self.assertEqual(self.stored(self.bright), (True, {"glow": 2}))
        # What fits gets the new version's default data, as a new lamp would.
        self.assertEqual(self.stored(self.dim), (False, {"glow": 1, "colour": "amber"}))
        self.assertEqual(sorted(self.sent), sorted([self.bright.pk, self.dim.pk]))
        self.assertEqual(kind_recheck.unfit_counts(self.game), {"glow": 1})
        self.assertIs(self.bright.as_dict()["unfit"], True)
        self.assertNotIn("unfit", self.dim.as_dict())

        # The rollback takes it again.
        self.sent.clear()
        with self.captureOnCommitCallbacks(execute=True):
            locks.pin(self.game_now(), "glow", "1.0.0")
        self.assertEqual(self.stored(self.bright), (False, {"glow": 2}))
        self.assertEqual(self.sent, [self.bright.pk], "only what changed goes out")
        self.assertEqual(kind_recheck.unfit_counts(self.game), {})

    def test_a_rewrite_of_the_data_is_an_object_change(self):
        # The listener hook (§9.3): the lamp that got the new default changed, the one only
        # marked unfit didn't.
        heard = []

        def listen(sender, obj, fields, **kwargs):
            heard.append((obj.pk, fields))

        hooks.object_changed.connect(listen, weak=False)
        self.addCleanup(hooks.object_changed.disconnect, listen)
        with self.captureOnCommitCallbacks(execute=True):
            locks.pin(self.game_now(), "glow", "2.0.0")
        self.assertEqual(heard, [(self.dim.pk, ["unfit", "data", "modified_at"])])

    def test_objects_kept_while_off_are_checked_when_it_comes_back(self):
        locks.disable(self.game_now(), "glow")
        # Changed while the plugin was off: no kind checked it.
        TableObject.objects.filter(pk=self.dim.pk).update(data={"glow": "lots"})
        TableObject.objects.filter(pk=self.bright.pk).update(layer="map")
        locks.enable(self.game_now(), "glow", "1.0.0")
        self.assertEqual(self.stored(self.dim), (True, {"glow": "lots"}))
        self.assertTrue(self.stored(self.bright)[0], "not on the kind's layer")
        self.assertEqual(kind_recheck.unfit_counts(self.game), {"glow": 2})
        # Off again, the marks stay, and nothing else is checked.
        locks.disable(self.game_now(), "glow")
        self.assertEqual(kind_recheck.unfit_counts(self.game), {"glow": 2})

    def test_an_imported_placeholder_is_checked_when_the_plugin_comes_on(self):
        locks.disable(self.game_now(), "glow")
        # An import stores such objects marked (``importer._kept_unfit``).
        placeholder = self.lamp({"glow": 0.5}, unfit=True)
        broken = self.lamp({"glow": -3}, unfit=True)
        with self.captureOnCommitCallbacks(execute=True):
            locks.enable(self.game_now(), "glow", "2.0.0")
        self.assertEqual(
            self.stored(placeholder), (False, {"glow": 0.5, "colour": "amber"})
        )
        self.assertEqual(self.stored(broken), (True, {"glow": -3}))
        self.assertIn(placeholder.pk, self.sent)
        self.assertNotIn(broken.pk, self.sent, "already marked, unchanged")

    def test_other_plugins_and_other_games_are_left_alone(self):
        from taflor_server.testing.fixtures import make_table

        elsewhere = make_table(seats={"gm-elsewhere": "gm"}, host=self.host)
        locks.enable(elsewhere.game, "glow", "1.0.0")
        theirs = TableObject.objects.create(
            table=elsewhere.table, kind=LAMP, x=0, y=0, data={"glow": 2}
        )
        note = TableObject.objects.create(
            table=self.table, kind="note", x=0, y=0, data={"text": "x"}
        )
        locks.pin(self.game_now(), "glow", "2.0.0")
        self.assertEqual(self.stored(theirs), (False, {"glow": 2}))
        self.assertFalse(self.stored(note)[0])

    def test_a_change_that_fits_clears_the_mark(self):
        locks.pin(self.game_now(), "glow", "2.0.0")
        with locks.using(locks.resolve(self.game_now())):
            # Moving it doesn't touch the data: it stays marked.
            operations.update_object(self.table, self.bright.pk, {"x": 50}, by=self.gm)
            self.assertTrue(self.stored(self.bright)[0])
            operations.update_object(
                self.table, self.bright.pk, {"data": {"glow": 1}}, by=self.gm
            )
        self.assertEqual(self.stored(self.bright), (False, {"glow": 1}))

    def test_a_game_past_the_budget_is_the_clis(self):
        with mock.patch.object(migrations, "REQUEST_WORK", 500):
            with self.assertRaises(LockRefused) as caught:
                locks.pin(self.game_now(), "glow", "2.0.0")
        self.assertEqual(caught.exception.code, migrations.MIGRATION)
        self.assertIn(
            f"taflor plugin enable glow --version 2.0.0 --game {self.game.key}",
            caught.exception.message,
        )
        self.assertEqual(locks.stored(self.game_now())["pins"], {"glow": "1.0.0"})
        self.assertFalse(self.stored(self.bright)[0], "nothing changed")
        with mock.patch.object(migrations, "REQUEST_WORK", 500):
            with migrations.unbounded():
                locks.pin(self.game_now(), "glow", "2.0.0")
        self.assertTrue(self.stored(self.bright)[0])

    def test_data_too_large_to_check_doesnt_fit(self):
        deep = {"glow": 0, "list": [[i] for i in range(40_000)]}
        TableObject.objects.filter(pk=self.dim.pk).update(data=deep)
        with migrations.unbounded():
            locks.pin(self.game_now(), "glow", "2.0.0")
        self.assertTrue(self.stored(self.dim)[0])


class CopyTests(InstallMixin, TableSocketTestMixin, TestCase):
    """A copy of an unfit object is unfit too (review M3-18)."""

    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.install(lamp())
        self.install(strict_lamp())
        locks.enable(self.game, "glow", "1.0.0")
        self.bright = TableObject.objects.create(
            table=self.table, kind=LAMP, x=0, y=0, data={"glow": 2}
        )
        locks.pin(Game.objects.get(pk=self.game.pk), "glow", "2.0.0")
        self.bright.refresh_from_db()

    def test_a_duplicate_stays_unfit(self):
        socket = self.join(self.gm)
        socket.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(self.bright.pk)],
                "x": 0,
                "y": 0,
                "request": "r",
            }
        )
        messages = receive_until(socket, replied)
        upserted = [m for m in messages if m["type"] == "object.upserted"]
        self.assertEqual(len(upserted), 1, messages)
        self.assertIs(upserted[0]["object"]["unfit"], True)
        copy = TableObject.objects.get(pk=upserted[0]["object"]["id"])
        self.assertEqual((copy.unfit, copy.data), (True, {"glow": 2}))

    def test_a_cloned_table_keeps_the_mark_or_checks_it_in_another_game(self):
        from taflor_server import api
        from taflor_server.testing.fixtures import make_table

        clone = api.clone_table(self.table, self.game)
        self.assertEqual(
            list(clone.tableobject_set.values_list("unfit", "data")),
            [(True, {"glow": 2})],
        )
        # Another game checks it against its own version of the plugin.
        older = make_table(seats={"gm-older": "gm"}, host=self.host).game
        locks.enable(older, "glow", "1.0.0")
        newer = make_table(seats={"gm-newer": "gm"}, host=self.host).game
        locks.enable(newer, "glow", "2.0.0")
        without = make_table(seats={"gm-without": "gm"}, host=self.host).game
        for game, expected in (
            (older, (False, {"glow": 2})),
            (newer, (True, {"glow": 2})),
            (without, (True, {"glow": 2})),
        ):
            with self.subTest(game=game.key):
                copied = api.clone_table(self.table, game)
                self.assertEqual(
                    list(copied.tableobject_set.values_list("unfit", "data")),
                    [expected],
                )
        fits = TableObject.objects.create(
            table=self.table, kind=LAMP, x=0, y=0, data={"glow": 1}
        )
        copied = api.clone_table(self.table, newer)
        self.assertEqual(
            copied.tableobject_set.get(name=fits.name, unfit=False).data,
            {"glow": 1, "colour": "amber"},
            "the default data filled in, as a version change does",
        )


class DroppedKindTests(InstallMixin, TestCase):
    def test_a_kind_the_new_version_drops_loses_the_mark(self):
        create_table_world(self)
        self.install(lamp())
        self.install(strict_lamp())
        files = lamp(version="3.0.0")
        files["table-plugin.json"] = json.dumps(
            {**json.loads(files["table-plugin.json"]), "contributes": {}}
        ).encode()
        self.install(files)
        locks.enable(self.game, "glow", "1.0.0")
        bright = TableObject.objects.create(
            table=self.table, kind=LAMP, x=0, y=0, data={"glow": 2}
        )
        locks.pin(Game.objects.get(pk=self.game.pk), "glow", "2.0.0")
        bright.refresh_from_db()
        self.assertTrue(bright.unfit)
        locks.pin(Game.objects.get(pk=self.game.pk), "glow", "3.0.0")
        bright.refresh_from_db()
        self.assertFalse(bright.unfit, "a fallback as an unavailable kind")
        self.assertEqual(kind_recheck.unfit_counts(self.game), {})


class RecheckCommandTests(InstallMixin, TestCase):
    def test_it_checks_the_games_that_use_the_plugin(self):
        create_table_world(self)
        self.install(lamp())
        self.install(strict_lamp())
        locks.enable(self.game, "glow", "2.0.0")
        # Stored while the version was another, as a version forced in taflor.toml leaves it.
        bright = TableObject.objects.create(
            table=self.table, kind=LAMP, x=0, y=0, data={"glow": 2}
        )
        out = io.StringIO()
        call_command("plugin", "recheck", "glow", stdout=out)
        self.assertIn(
            f"{self.game.key}: 1 objects of glow@2.0.0 checked, 1", out.getvalue()
        )
        bright.refresh_from_db()
        self.assertTrue(bright.unfit)
        out = io.StringIO()
        call_command("plugin", "recheck", "moss", stdout=out)
        self.assertIn("No game uses moss.", out.getvalue())
