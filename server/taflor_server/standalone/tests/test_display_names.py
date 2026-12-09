"""A game account's name where people see it (SPEC §4.1, UX-2): its own username at its
game's tables, with the game's name in the audit log, and never the synthesized ``ga+`` name."""

import importlib

from django.apps import apps
from django.test import TestCase, override_settings

from taflor_server import presence
from taflor_server.host import display_name
from taflor_server.installs import audit
from taflor_server.models import AuditEntry, Table
from taflor_server.standalone.tests.test_host import HOST, StandaloneWorld

migration = importlib.import_module(
    "taflor_server.standalone.migrations.0006_audit_game_account_names"
)


@override_settings(TABLE_HOST=HOST)
class DisplayNameTests(StandaloneWorld, TestCase):
    def test_at_its_own_games_table_the_username(self):
        self.assertEqual(display_name(self.account.user, self.table), "Anna")

    def test_elsewhere_with_the_games_name(self):
        other = Table.objects.create(game=self.other_game, name="Bay")
        self.assertEqual(display_name(self.account.user, other), "Anna (Nordlicht)")
        self.assertEqual(display_name(self.account.user), "Anna (Nordlicht)")

    def test_an_instance_account_keeps_its_username(self):
        self.assertEqual(display_name(self.player), "player")
        self.assertEqual(display_name(self.player, self.table), "player")

    def test_the_audit_log_keeps_the_readable_name(self):
        entry = audit.record("login", actor=self.account.user, game=self.game)
        self.assertEqual(entry.actor_name, "Anna (Nordlicht)")
        # It stays after the account is gone.
        self.account.user.delete()
        entry.refresh_from_db()
        self.assertEqual((entry.actor, entry.actor_name), (None, "Anna (Nordlicht)"))

    def test_the_presence_entry_takes_the_given_name(self):
        entry = presence.entry_for(self.account.user, "player", "Anna")
        self.assertEqual(entry["name"], "Anna")

    def test_the_migration_renames_old_rows(self):
        synthesized = self.account.user.get_username()
        kept = AuditEntry.objects.create(
            action="login", actor=self.account.user, actor_name=synthesized
        )
        gone = AuditEntry.objects.create(
            action="login", actor=None, actor_name=f"ga+{self.game.pk}+Bert"
        )
        gone_game = AuditEntry.objects.create(
            action="login", actor=None, actor_name="ga+999999+Cleo"
        )
        # An instance account an admin named so keeps its real name.
        odd = AuditEntry.objects.create(
            action="login", actor=self.stranger, actor_name="ga+1+x"
        )
        migration.readable_names(apps, None)
        names = dict(
            AuditEntry.objects.filter(
                pk__in=[kept.pk, gone.pk, gone_game.pk, odd.pk]
            ).values_list("pk", "actor_name")
        )
        self.assertEqual(
            [names[kept.pk], names[gone.pk], names[gone_game.pk], names[odd.pk]],
            ["Anna (Nordlicht)", "Bert (Nordlicht)", "Cleo (game 999999)", "ga+1+x"],
        )
