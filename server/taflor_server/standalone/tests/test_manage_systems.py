"""The game's system and documents on the Games screen, and the Systems screen (SPEC §8.1,
§11.1, Q9, Q12), on the standalone host: who may see and change what, with an audit row for
every change."""

from django.urls import reverse

from taflor_server import locks
from taflor_server.documents import access, migrations, store
from taflor_server.documents.tests.test_migrations import TO_2, V1, V2, system
from taflor_server.host import ROLE_GM
from taflor_server.models import AuditEntry, Document, DocumentAccess, Game
from taflor_server.standalone.tests.test_manage_games import GamesTestCase

SYSTEMS = reverse("manage:systems")


def game_page(game):
    return reverse("manage_game:index", args=[game.key])


def system_url(game):
    return reverse("manage_game:system", args=[game.key])


def documents_url(game):
    return reverse("manage_game:documents", args=[game.key])


def access_url(game, document):
    return reverse("manage_game:document_access", args=[game.key, document.pk])


class SystemsTestCase(GamesTestCase):
    def setUp(self):
        super().setUp()
        self.install(system("1.0.0", 1, V1))
        self.install(
            system(
                "2.0.0",
                2,
                V2,
                [{"type": "actor", "subtype": "hero", "to": 2, "steps": TO_2}],
            )
        )

    def use_saga(self, game):
        Game.objects.filter(pk=game.pk).update(system="saga")
        game.refresh_from_db()
        locks.enable(game, "saga", "1.0.0")

    def hero(self, game, name="Rook", **data):
        return store.create(
            game,
            self.gm,
            ROLE_GM,
            system="saga",
            type="actor",
            subtype="hero",
            name=name,
            data=data or {"hp": 3},
        )

    def saga_on(self, game):
        return migrations.system_plugin(locks.resolve(game), "saga") is not None


class GameSystemTests(SystemsTestCase):
    def test_the_gm_picks_an_installed_system(self):
        self.log_in(self.gm)
        response = self.client.get(game_page(self.game))
        choices = dict(response.context["system_form"].fields["system"].choices)
        self.assertIn("saga", choices)
        self.assertIn("standard", choices)
        response = self.client.post(system_url(self.game), {"system": "saga"})
        self.assertRedirects(response, game_page(self.game) + "?saved=system")
        self.game.refresh_from_db()
        self.assertEqual(self.game.system, "saga")
        self.assertTrue(self.saga_on(self.game))
        row = AuditEntry.objects.get(action="game.system")
        self.assertEqual(
            (row.game, row.actor, row.detail["to"]), (self.game, self.gm, "saga")
        )

    def test_refused_with_the_count_while_documents_exist(self):
        self.use_saga(self.game)
        self.hero(self.game)
        self.log_in(self.gm)
        response = self.client.post(system_url(self.game), {"system": "standard"})
        self.assertContains(response, "1 document of saga", status_code=409)
        self.assertEqual(Game.objects.get(pk=self.game.pk).system, "saga")
        self.assertFalse(AuditEntry.objects.filter(action="game.system").exists())

    def test_a_host_value_shows_as_it_is_and_stays(self):
        Game.objects.filter(pk=self.game.pk).update(system="phasesix")
        self.log_in(self.gm)
        response = self.client.get(game_page(self.game))
        self.assertContains(response, "reads nothing from it")
        self.assertEqual(response.context["system_form"].initial["system"], "phasesix")
        self.assertIn(
            "phasesix", dict(response.context["system_form"].fields["system"].choices)
        )
        # A lock change leaves it alone.
        self.change(self.game, "enable", "saga", "1.0.0")
        self.assertEqual(Game.objects.get(pk=self.game.pk).system, "phasesix")

    def test_a_gm_can_not_change_another_games_system_or_documents(self):
        self.use_saga(self.other_game)
        document = self.hero(self.other_game)
        self.log_in(self.gm)
        for url, data in (
            (system_url(self.other_game), {"system": "standard"}),
            (
                access_url(self.other_game, document),
                {f"{document.pk}-default_access": 3},
            ),
        ):
            self.assertEqual(self.client.post(url, data).status_code, 404)
        self.assertEqual(
            self.client.get(documents_url(self.other_game)).status_code, 404
        )
        self.assertEqual(Game.objects.get(pk=self.other_game.pk).system, "saga")
        document.refresh_from_db()
        self.assertEqual(document.default_access, 0)
        self.assertFalse(AuditEntry.objects.filter(game=self.other_game).exists())

    def test_players_are_refused(self):
        self.log_in(self.player)
        self.assertEqual(
            self.client.post(system_url(self.game), {"system": "saga"}).status_code, 403
        )
        self.assertEqual(self.client.get(documents_url(self.game)).status_code, 403)
        self.assertEqual(self.client.get(SYSTEMS).status_code, 403)

    def test_an_unknown_system_is_no_choice(self):
        self.log_in(self.gm)
        response = self.client.post(system_url(self.game), {"system": "nowhere"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Game.objects.get(pk=self.game.pk).system, "")


class DocumentsListTests(SystemsTestCase):
    def setUp(self):
        super().setUp()
        self.use_saga(self.game)
        self.document = self.hero(self.game)

    def form(self, **levels):
        prefix = str(self.document.pk)
        data = {
            f"{prefix}-level_{user.pk}": levels.get(user.username, 0)
            for user in (self.gm, self.player, self.viewer, self.account.user)
        }
        return prefix, data

    def test_the_gm_sets_owner_and_access_with_an_audit_row(self):
        self.log_in(self.gm)
        response = self.client.get(documents_url(self.game))
        self.assertContains(response, "Rook")
        prefix, data = self.form(viewer=2)
        response = self.client.post(
            access_url(self.game, self.document),
            {
                **data,
                f"{prefix}-owner": self.player.pk,
                f"{prefix}-default_access": 1,
            },
        )
        self.assertRedirects(response, documents_url(self.game) + "?saved=access")
        self.document.refresh_from_db()
        self.assertEqual(
            (self.document.owner_id, self.document.default_access),
            (self.player.pk, 1),
        )
        self.assertEqual(
            DocumentAccess.objects.get(document=self.document, user=self.viewer).level,
            2,
        )
        row = AuditEntry.objects.get(action="document.access")
        self.assertEqual((row.game, row.actor), (self.game, self.gm))
        self.assertEqual(row.detail["default_access"], [0, 1])
        self.assertEqual(row.detail["users"][str(self.viewer.pk)], [0, 2])
        self.assertEqual(access.level(self.document, self.player, "player"), 3)

    def test_the_change_and_its_audit_row_commit_together(self):
        from unittest import mock

        self.log_in(self.gm)
        prefix, data = self.form()
        with (
            mock.patch(
                "taflor_server.manage.games.views.audit.record",
                side_effect=RuntimeError("audit down"),
            ),
            self.assertRaises(RuntimeError),
        ):
            self.client.post(
                access_url(self.game, self.document),
                {**data, f"{prefix}-owner": "", f"{prefix}-default_access": 2},
            )
        self.document.refresh_from_db()
        self.assertEqual(self.document.default_access, 0)

    def test_a_stranger_as_owner_is_no_choice(self):
        self.log_in(self.gm)
        prefix, data = self.form()
        response = self.client.post(
            access_url(self.game, self.document),
            {
                **data,
                f"{prefix}-owner": self.stranger.pk,
                f"{prefix}-default_access": 0,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.document.refresh_from_db()
        self.assertIsNone(self.document.owner_id)
        self.assertFalse(AuditEntry.objects.filter(action="document.access").exists())

    def test_a_document_of_another_game_answers_404(self):
        self.use_saga(self.other_game)
        other = self.hero(self.other_game, name="Wren")
        self.log_in(self.admin)
        response = self.client.post(
            access_url(self.game, other), {f"{other.pk}-default_access": 3}
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Document.objects.get(pk=other.pk).default_access, 0)


class SystemsScreenTests(SystemsTestCase):
    def test_systems_games_and_migration_status(self):
        self.use_saga(self.game)
        self.hero(self.game)
        locks.pin(self.game, "saga", "2.0.0")
        self.log_in(self.gm)
        response = self.client.get(SYSTEMS)
        installed = response.context["installed"]
        self.assertEqual(
            [
                (row["id"], row["scope"])
                for row in installed
                if row["scope"] == "bundled"
            ],
            [("standard", "bundled")],
        )
        installed = [row for row in installed if row["scope"] != "bundled"]
        self.assertEqual(
            [(row["id"], row["version"]) for row in installed],
            [("saga", "1.0.0"), ("saga", "2.0.0")],
        )
        self.assertEqual(installed[1]["types"], [("actor", "hero", 2)])
        rows = response.context["games"]
        self.assertEqual([row["game"].pk for row in rows], [self.game.pk])
        self.assertEqual(
            (rows[0]["version"], rows[0]["of_system"], rows[0]["behind"]),
            ("2.0.0", 1, 0),
        )
        self.assertEqual(rows[0]["last"].to_version, "2.0.0")
        self.assertContains(response, "up to date")
        self.assertEqual(self.client.post(SYSTEMS).status_code, 405)

    def test_the_admin_sees_every_game_and_a_host_system(self):
        Game.objects.filter(pk=self.other_game.pk).update(system="phasesix")
        self.log_in(self.admin)
        rows = {
            row["game"].pk: row for row in self.client.get(SYSTEMS).context["games"]
        }
        self.assertEqual(set(rows), {self.game.pk, self.other_game.pk})
        self.assertEqual(
            (rows[self.other_game.pk]["system"], rows[self.other_game.pk]["version"]),
            ("phasesix", None),
        )

    def test_in_german(self):
        self.log_in(self.admin)
        response = self.client.get(SYSTEMS, HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(response, "Installierte Systeme")


class NewGameSystemTests(SystemsTestCase):
    def test_standard_by_default_or_an_installed_system(self):
        self.log_in(self.stranger)
        response = self.client.get(reverse("games:new_game"))
        self.assertEqual(response.context["form"]["system"].value(), "standard")
        self.client.post(reverse("games:new_game"), {"name": "Ostwind"})
        self.assertEqual(Game.objects.get(name="Ostwind").system, "standard")
        self.client.post(
            reverse("games:new_game"), {"name": "Westwind", "system": "saga"}
        )
        game = Game.objects.get(name="Westwind")
        self.assertEqual(game.system, "saga")
        self.assertTrue(self.saga_on(game))
