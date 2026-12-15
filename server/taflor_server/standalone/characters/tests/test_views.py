"""The character pages and the mini sheet."""

import io
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.messages import get_messages
from django.core.files.uploadedfile import SimpleUploadedFile
from django.template.loader import render_to_string
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from taflor_server.models import Combat, Combatant, RollRecord, Table, TableObject
from taflor_server.standalone.characters import views
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.characters.tests.world import (
    CharactersWorld,
    on_characters_host,
)
from taflor_server.standalone.models import Membership
from taflor_server.testing.fixtures import make_object


def png(name="anna.png", size=(8, 8)):
    data = io.BytesIO()
    Image.new("RGB", size, "teal").save(data, "PNG")
    return SimpleUploadedFile(name, data.getvalue(), content_type="image/png")


class FixedDice:
    """``random.SystemRandom()`` that throws ``value`` on every die."""

    def __init__(self, value):
        self.value = value

    def randint(self, low, high):
        return self.value


def fixed_dice(value):
    return mock.patch.object(
        views.random, "SystemRandom", return_value=FixedDice(value)
    )


class PageTestCase(CharactersWorld, TestCase):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        media = override_settings(MEDIA_ROOT=self.media)
        media.enable()
        self.addCleanup(media.disable)

    def url(self, name, *args):
        return reverse(f"characters:{name}", args=[self.game.key, *args])

    def as_user(self, user):
        self.client.logout()
        self.log_in(user)

    def token(self, character, table=None, **data):
        return make_object(
            table or self.table, kind="token", source=character.ref, data=data
        )


@on_characters_host
class PermissionTests(PageTestCase):
    """Section 7's table, row by row."""

    def names(self, response):
        context = response.context
        return [
            item["character"].name
            for group in ("mine", "party", "npcs")
            for item in context[group]
        ]

    def test_the_list(self):
        self.as_user(self.gm)
        self.assertEqual(
            self.names(self.client.get(self.url("list"))), ["Anna", "Bert", "Goblin"]
        )
        for user in (self.player, self.account.user):
            with self.subTest(user=user):
                self.as_user(user)
                response = self.client.get(self.url("list"))
                self.assertEqual(sorted(self.names(response)), ["Anna", "Bert"])
                self.assertNotContains(response, "Goblin")
        for user in (self.viewer, self.stranger, self.other_gm):
            with self.subTest(user=user):
                self.as_user(user)
                self.assertEqual(self.client.get(self.url("list")).status_code, 404)

    def test_the_groups(self):
        self.as_user(self.gm)
        response = self.client.get(self.url("list"))
        groups = {
            group: [item["character"].name for item in response.context[group]]
            for group in ("mine", "party", "npcs")
        }
        self.assertEqual(
            groups, {"mine": [], "party": ["Anna", "Bert"], "npcs": ["Goblin"]}
        )
        self.as_user(self.player)
        response = self.client.get(self.url("list"))
        groups = {
            group: [item["character"].name for item in response.context[group]]
            for group in ("mine", "party", "npcs")
        }
        self.assertEqual(groups, {"mine": ["Anna"], "party": ["Bert"], "npcs": []})

    def test_a_player_sees_the_health_of_their_own_only(self):
        Character.objects.filter(pk=self.bert.pk).update(condition="Prone")
        self.as_user(self.player)
        response = self.client.get(self.url("list"))
        self.assertContains(response, 'class="taflor-meter"', count=1)
        self.assertNotContains(response, "Prone")

    def test_a_player_links_only_their_own(self):
        self.as_user(self.player)
        response = self.client.get(self.url("list"))
        self.assertContains(response, self.url("sheet", self.anna.pk))
        self.assertNotContains(response, self.url("sheet", self.bert.pk))
        self.assertNotContains(response, self.url("edit", self.bert.pk))

    def test_anonymous_visitors_log_in_on_the_games_page(self):
        response = self.client.get(self.url("list"))
        self.assertRedirects(
            response,
            reverse("accounts:login", kwargs={"game": self.game.key})
            + "?next="
            + self.url("list"),
            fetch_redirect_response=False,
        )

    def pages(self, character):
        return [
            ("get", self.url("edit", character.pk)),
            ("get", self.url("delete", character.pk)),
            ("get", self.url("sheet", character.pk)),
            ("post", self.url("edit", character.pk)),
            ("post", self.url("delete", character.pk)),
            ("post", self.url("sheet_health", character.pk)),
            ("post", self.url("sheet_condition", character.pk)),
            ("post", self.url("sheet_roll", character.pk)),
        ]

    def test_who_may_not_open_a_characters_pages(self):
        refused = [
            (self.player, self.goblin),
            (self.player, self.bert),
            (self.account.user, self.anna),
            (self.viewer, self.anna),
            (self.stranger, self.anna),
            (self.other_gm, self.goblin),
        ]
        for user, character in refused:
            self.as_user(user)
            for method, url in self.pages(character):
                with self.subTest(user=user, url=url, method=method):
                    response = getattr(self.client, method)(
                        url, {"step": "+1", "roll": "d20", "name": "X"}
                    )
                    self.assertEqual(response.status_code, 404)
        self.assertEqual(
            list(Character.objects.order_by("pk").values_list("name", "health")),
            [("Anna", 10), ("Bert", 4), ("Goblin", 10), ("Kraken", 10)],
        )

    def test_who_may(self):
        allowed = [
            (self.gm, self.anna),
            (self.gm, self.goblin),
            (self.player, self.anna),
            (self.account.user, self.bert),
        ]
        for user, character in allowed:
            self.as_user(user)
            for name in ("edit", "delete", "sheet"):
                with self.subTest(user=user, page=name):
                    response = self.client.get(self.url(name, character.pk))
                    self.assertEqual(response.status_code, 200)

    def test_viewers_and_strangers_create_nothing(self):
        for user in (self.viewer, self.stranger):
            with self.subTest(user=user):
                self.as_user(user)
                self.assertEqual(self.client.get(self.url("new")).status_code, 404)
                response = self.client.post(self.url("new"), {"name": "X"})
                self.assertEqual(response.status_code, 404)
        self.assertFalse(Character.objects.filter(name="X").exists())

    def test_only_the_sheet_may_be_framed(self):
        self.as_user(self.player)
        sheet = self.client.get(self.url("sheet", self.anna.pk))
        self.assertEqual(sheet["X-Frame-Options"], "SAMEORIGIN")
        for name, args in (("list", ()), ("edit", (self.anna.pk,))):
            with self.subTest(page=name):
                response = self.client.get(self.url(name, *args))
                self.assertEqual(response["X-Frame-Options"], "DENY")

    def test_the_game_page_links_the_list_for_gm_and_players(self):
        page = reverse("games:game", args=[self.game.key])
        for user, shown in (
            (self.gm, True),
            (self.player, True),
            (self.account.user, True),
            (self.viewer, False),
        ):
            with self.subTest(user=user):
                self.as_user(user)
                response = self.client.get(page)
                if shown:
                    self.assertContains(response, f'href="{self.url("list")}"')
                else:
                    self.assertNotContains(response, self.url("list"))


@on_characters_host
class CreateEditDeleteTests(PageTestCase):
    def test_a_player_creates_their_own(self):
        self.as_user(self.player)
        response = self.client.get(self.url("new"))
        self.assertNotIn("owner", response.context["form"].fields)
        response = self.client.post(
            self.url("new"),
            {
                "name": "  Cora ",
                "health_max": 14,
                "initiative_bonus": 3,
                # Not on the player's form: ignored.
                "owner": self.account.user.pk,
                "image": png(),
            },
        )
        self.assertRedirects(response, self.url("list"))
        cora = Character.objects.get(name="Cora")
        self.assertEqual(
            (cora.owner, cora.health, cora.health_max, cora.initiative_bonus),
            (self.player, 14, 14, 3),
        )
        self.assertRegex(cora.image.name, r"^characters/[0-9a-f]{32}/anna\.png$")
        self.assertTrue((Path(self.media) / cora.image.name).exists())

    def test_the_gm_creates_npcs_and_characters_for_players(self):
        self.as_user(self.gm)
        choices = self.client.get(self.url("new")).context["form"].fields["owner"]
        self.assertEqual(
            sorted(user.pk for user in choices.queryset),
            sorted([self.player.pk, self.account.user.pk]),
        )
        self.client.post(
            self.url("new"), {"name": "Troll", "health_max": 30, "initiative_bonus": 0}
        )
        self.assertTrue(Character.objects.get(name="Troll").is_npc)
        self.client.post(
            self.url("new"),
            {
                "name": "Ede",
                "health_max": 8,
                "initiative_bonus": 1,
                "owner": self.account.user.pk,
            },
        )
        self.assertEqual(Character.objects.get(name="Ede").owner, self.account.user)
        response = self.client.post(
            self.url("new"),
            {
                "name": "Fritz",
                "health_max": 8,
                "initiative_bonus": 1,
                "owner": self.viewer.pk,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("owner", response.context["form"].errors)
        self.assertFalse(Character.objects.filter(name="Fritz").exists())

    def test_invalid_input_is_refused(self):
        self.as_user(self.player)
        for values in (
            {"name": "  ", "health_max": 8, "initiative_bonus": 0},
            {"name": "A", "health_max": 0, "initiative_bonus": 0},
            {"name": "A", "health_max": 8, "initiative_bonus": 21},
            {
                "name": "A",
                "health_max": 8,
                "initiative_bonus": 0,
                "image": SimpleUploadedFile("a.png", b"<svg/>", "image/png"),
            },
            {
                "name": "A",
                "health_max": 8,
                "initiative_bonus": 0,
                "image": SimpleUploadedFile("a.svg", b"<svg/>", "image/svg+xml"),
            },
        ):
            with self.subTest(values=values):
                response = self.client.post(self.url("new"), values)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.context["form"].errors)
        self.assertEqual(Character.objects.filter(game=self.game).count(), 3)
        self.assertEqual(list(Path(self.media).rglob("*.*")), [])

    def test_a_failed_create_leaves_no_picture(self):
        self.as_user(self.gm)
        with (
            mock.patch(
                "taflor_server.standalone.characters.rules.sync.forget_npcs",
                side_effect=RuntimeError,
            ),
            self.assertRaises(RuntimeError),
        ):
            self.client.post(
                self.url("new"),
                {
                    "name": "Troll",
                    "health_max": 8,
                    "initiative_bonus": 0,
                    "image": png(),
                },
            )
        self.assertFalse(Character.objects.filter(name="Troll").exists())
        self.assertEqual(list(Path(self.media).rglob("*.*")), [])

    def test_a_picture_over_the_upload_limit_is_refused(self):
        self.as_user(self.player)
        with mock.patch("taflor_server.api.max_upload_bytes", return_value=10):
            response = self.client.post(
                self.url("new"),
                {"name": "A", "health_max": 8, "initiative_bonus": 0, "image": png()},
            )
        self.assertIn("image", response.context["form"].errors)

    def test_editing_sends_the_tokens_again(self):
        token = self.token(self.anna, health={"value": 10, "max": 10})
        self.as_user(self.player)
        with mock.patch("taflor_server.api.object_changed") as changed:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    self.url("edit", self.anna.pk),
                    {
                        "name": "Anna B.",
                        "health_max": 6,
                        "initiative_bonus": 2,
                        "owner": "",
                    },
                )
        self.assertRedirects(response, self.url("list"))
        self.anna.refresh_from_db()
        # The player's form has no owner: an empty one doesn't make an NPC.
        self.assertEqual(
            (self.anna.name, self.anna.owner, self.anna.health, self.anna.health_max),
            ("Anna B.", self.player, 6, 6),
        )
        self.assertEqual([c.args[0].pk for c in changed.call_args_list], [token.pk])
        token.refresh_from_db()
        self.assertEqual(token.data["health"], {"value": 6, "max": 6})
        self.assertEqual(token.name, "Anna B.")

    def test_a_renamed_npc_renames_its_tokens_and_keeps_their_numbers(self):
        tokens = [self.token(self.goblin) for _number in range(3)]
        for token, name in zip(tokens, ("Goblin 1", "Goblin 2", "Sneaky"), strict=True):
            TableObject.objects.filter(pk=token.pk).update(name=name)
        self.as_user(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                self.url("edit", self.goblin.pk),
                {"name": "Orc", "health_max": 10, "initiative_bonus": 0, "owner": ""},
            )
        self.assertEqual(
            [TableObject.objects.get(pk=token.pk).name for token in tokens],
            ["Orc 1", "Orc 2", "Orc"],
        )

    def test_only_values_changed_syncs_only_the_values(self):
        self.token(self.anna)
        self.as_user(self.player)
        with (
            mock.patch("taflor_server.api.object_changed") as changed,
            mock.patch("taflor_server.api.sync_source") as synced,
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.client.post(
                self.url("edit", self.anna.pk),
                {"name": "Anna", "health_max": 10, "initiative_bonus": 4},
            )
        changed.assert_not_called()
        synced.assert_not_called()

    def test_the_gm_gives_an_npc_to_a_player(self):
        token = self.token(self.goblin)
        self.as_user(self.gm)
        with mock.patch("taflor_server.api.object_changed") as changed:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(
                    self.url("edit", self.goblin.pk),
                    {
                        "name": "Goblin",
                        "health_max": 10,
                        "initiative_bonus": 0,
                        "owner": self.player.pk,
                    },
                )
        self.goblin.refresh_from_db()
        self.assertEqual(self.goblin.owner, self.player)
        self.assertEqual([c.args[0].pk for c in changed.call_args_list], [token.pk])

    def test_a_new_picture_replaces_the_old_file(self):
        self.as_user(self.player)
        values = {"name": "Anna", "health_max": 10, "initiative_bonus": 2}
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url("edit", self.anna.pk), {**values, "image": png()})
        self.anna.refresh_from_db()
        first = Path(self.media) / self.anna.image.name
        self.assertTrue(first.exists())
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                self.url("edit", self.anna.pk), {**values, "image": png("b.png")}
            )
        self.anna.refresh_from_db()
        self.assertFalse(first.exists())
        self.assertTrue((Path(self.media) / self.anna.image.name).exists())

    def test_the_box_removes_the_picture(self):
        self.as_user(self.player)
        values = {"name": "Anna", "health_max": 10, "initiative_bonus": 2}
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url("edit", self.anna.pk), {**values, "image": png()})
        self.anna.refresh_from_db()
        stored = Path(self.media) / self.anna.image.name
        page = self.client.get(self.url("edit", self.anna.pk))
        self.assertContains(page, 'name="image-clear"')
        self.assertContains(page, "Remove the picture")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                self.url("edit", self.anna.pk), {**values, "image-clear": "on"}
            )
        self.anna.refresh_from_db()
        self.assertEqual(self.anna.image.name, "")
        self.assertFalse(stored.exists())

    def test_deleting_unlinks_the_tokens_and_the_picture(self):
        self.as_user(self.player)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                self.url("edit", self.anna.pk),
                {
                    "name": "Anna",
                    "health_max": 10,
                    "initiative_bonus": 2,
                    "image": png(),
                },
            )
        self.anna.refresh_from_db()
        picture = Path(self.media) / self.anna.image.name
        token = self.token(self.anna, health={"value": 10, "max": 10})
        response = self.client.get(self.url("delete", self.anna.pk))
        self.assertContains(response, "Delete Anna?")
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(self.url("delete", self.anna.pk))
        self.assertRedirects(response, self.url("list"))
        self.assertFalse(Character.objects.filter(pk=self.anna.pk).exists())
        self.assertFalse(picture.exists())
        token.refresh_from_db()
        self.assertIsNone(token.source)
        self.assertEqual(token.data["health"], {"value": 10, "max": 10})


@on_characters_host
class SheetTests(PageTestCase):
    def setUp(self):
        super().setUp()
        self.cellar = Table.objects.create(game=self.game, name="Cellar")
        self.here = self.token(self.anna, health={"value": 10, "max": 10})
        self.there = self.token(self.anna, self.cellar, health={"value": 10, "max": 10})
        self.as_user(self.player)

    def post(self, name, data, character=None):
        character = character or self.anna
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.url(name, character.pk), data)

    def test_the_sheet(self):
        response = self.client.get(self.url("sheet", self.anna.pk))
        self.assertContains(response, "10 / 10")
        self.assertContains(response, "Initiative bonus +2")
        self.assertContains(response, 'data-panel-refresh="taflor-character-refresh"')
        self.assertContains(response, "table/js/panel_embed")
        self.assertContains(response, "taflor_characters/sheet.js")
        self.assertContains(response, 'value="initiative"')
        self.assertContains(response, "Roll 1d20+2")

    def test_health_goes_to_every_token(self):
        response = self.post("sheet_health", {"step": "-1"})
        self.assertRedirects(response, self.url("sheet", self.anna.pk))
        self.anna.refresh_from_db()
        self.assertEqual(self.anna.health, 9)
        for token in (self.here, self.there):
            token.refresh_from_db()
            self.assertEqual(token.data["health"], {"value": 9, "max": 10})
        self.post("sheet_health", {"step": "+1"})
        self.post("sheet_health", {"step": "+1"})
        self.anna.refresh_from_db()
        self.assertEqual(self.anna.health, 10)

    def test_health_stays_at_zero(self):
        Character.objects.filter(pk=self.anna.pk).update(health=0)
        self.post("sheet_health", {"step": "-1"})
        self.assertEqual(Character.objects.get(pk=self.anna.pk).health, 0)

    def test_a_bad_step_is_refused(self):
        for step in ("", "-5", "x"):
            with self.subTest(step=step):
                response = self.post("sheet_health", {"step": step})
                self.assertEqual(response.status_code, 400)
        self.assertEqual(
            self.client.get(self.url("sheet_health", self.anna.pk)).status_code, 405
        )

    def test_a_failing_sync_after_the_commit_keeps_the_saved_change(self):
        with (
            mock.patch("taflor_server.api.sync_source", side_effect=RuntimeError),
            self.assertLogs("django", "ERROR"),
        ):
            response = self.post("sheet_health", {"step": "-1"})
        self.assertRedirects(response, self.url("sheet", self.anna.pk))
        self.assertEqual(Character.objects.get(pk=self.anna.pk).health, 9)
        # The tokens catch up with the next change.
        self.post("sheet_health", {"step": "-1"})
        self.here.refresh_from_db()
        self.assertEqual(self.here.data["health"], {"value": 8, "max": 10})

    def test_the_condition_goes_to_every_token_and_comes_off(self):
        self.post("sheet_condition", {"condition": "  Prone "})
        for token in (self.here, self.there):
            token.refresh_from_db()
            self.assertEqual(token.data["condition"], "Prone")
        self.post("sheet_condition", {"condition": ""})
        self.assertEqual(Character.objects.get(pk=self.anna.pk).condition, "")
        for token in (self.here, self.there):
            token.refresh_from_db()
            self.assertNotIn("condition", token.data)
        response = self.post("sheet_condition", {"condition": "x" * 41})
        self.assertEqual(response.status_code, 400)

    def test_a_roll_reaches_the_roll_log_once(self):
        with fixed_dice(20):
            response = self.post("sheet_roll", {"roll": "d20"})
        self.assertRedirects(
            response,
            self.url("sheet", self.anna.pk),
            fetch_redirect_response=False,
        )
        (roll,) = RollRecord.objects.filter(game=self.game)
        self.assertEqual(roll.user, self.player)
        self.assertEqual(roll.entry["total"], 22)
        self.assertEqual(roll.entry["classes"], ["crit"])
        # The dice log names the character and the roll, not "GM" and "Roll".
        self.assertEqual(
            (roll.entry["roller"], roll.entry["header"]), (self.anna.name, "d20 roll")
        )
        self.assertEqual(list(get_messages(response.wsgi_request)), [])
        # The sheet shows the roll once.
        sheet = self.client.get(self.url("sheet", self.anna.pk))
        self.assertEqual(
            sheet.context["last_roll"],
            {
                "pk": self.anna.pk,
                "label": "1d20+2",
                "total": 22,
                "dice": [{"value": 20, "dropped": False}],
                "more": False,
                "mark": "crit",
            },
        )
        self.assertContains(sheet, "taflor-roll--crit")
        again = self.client.get(self.url("sheet", self.anna.pk))
        self.assertIsNone(again.context["last_roll"])

    def test_the_last_roll_shows_on_its_own_sheet_only(self):
        self.as_user(self.gm)
        with fixed_dice(4):
            self.post("sheet_roll", {"roll": "d20"})
        response = self.client.get(self.url("sheet", self.goblin.pk))
        self.assertIsNone(response.context["last_roll"])

    def test_a_typed_roll(self):
        with fixed_dice(6):
            response = self.post(
                "sheet_roll", {"roll": "typed", "expression": " 4d6kh3+1 "}
            )
        self.assertRedirects(
            response,
            self.url("sheet", self.anna.pk),
            fetch_redirect_response=False,
        )
        (roll,) = RollRecord.objects.filter(game=self.game)
        self.assertEqual(roll.entry["total"], 19)
        self.assertEqual(
            (roll.entry["roller"], roll.entry["header"]), (self.anna.name, "Roll")
        )
        last = self.client.get(self.url("sheet", self.anna.pk)).context["last_roll"]
        self.assertEqual(
            (
                last["label"],
                last["total"],
                [die["dropped"] for die in last["dice"]],
                last["mark"],
            ),
            ("4d6kh3+1", 19, [False, False, False, True], ""),
        )

    def test_a_typed_roll_the_dice_dont_take(self):
        for expression in ("", "fireball", "1d1", "1000d6", "1d6" * 100):
            with self.subTest(expression=expression[:20]):
                response = self.post(
                    "sheet_roll", {"roll": "typed", "expression": expression}
                )
                self.assertRedirects(response, self.url("sheet", self.anna.pk))
                (message,) = get_messages(response.wsgi_request)
                self.assertIn("isn't a roll", str(message))
        self.assertFalse(RollRecord.objects.exists())

    def test_the_error_of_a_long_typed_roll_repeats_its_start_only(self):
        for expression in ("x" * 300, "1d6+" * 60):
            with self.subTest(length=len(expression)):
                response = self.post(
                    "sheet_roll", {"roll": "typed", "expression": expression}
                )
                message = str(list(get_messages(response.wsgi_request))[-1])
                self.assertIn("isn't a roll", message)
                self.assertLess(len(message), 120)
        self.assertFalse(RollRecord.objects.exists())

    def test_a_typed_roll_follows_the_d20(self):
        self.set_manual_rolls("initiative")
        with fixed_dice(2):
            response = self.post("sheet_roll", {"roll": "typed", "expression": "1d6"})
        self.assertEqual(response.status_code, 302)
        self.set_manual_rolls("all")
        response = self.post("sheet_roll", {"roll": "typed", "expression": "1d6"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(RollRecord.objects.count(), 1)

    def test_initiative_fills_an_empty_one_and_keeps_one_there(self):
        empty = Combatant.objects.create(
            combat=Combat.objects.create(table=self.table), token=self.here
        )
        rolled = Combatant.objects.create(
            combat=Combat.objects.create(table=self.cellar),
            token=self.there,
            initiative=5,
        )
        outside = self.token(
            self.anna, Table.objects.create(game=self.game, name="Yard")
        )
        with fixed_dice(11):
            self.post("sheet_roll", {"roll": "initiative"})
        empty.refresh_from_db()
        rolled.refresh_from_db()
        self.assertEqual((empty.initiative, rolled.initiative), (13, 5))
        self.assertFalse(Combatant.objects.filter(token=outside).exists())
        (roll,) = RollRecord.objects.filter(game=self.game)
        self.assertEqual(roll.entry["total"], 13)
        self.assertEqual(
            (roll.entry["roller"], roll.entry["header"], roll.entry["description"]),
            (self.anna.name, "Initiative", "Initiative (1d20+2)"),
        )

    def test_a_bad_roll_is_refused(self):
        response = self.post("sheet_roll", {"roll": "3d6"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(RollRecord.objects.exists())

    def set_manual_rolls(self, value):
        self.game.settings = {"manual_rolls": value}
        self.game.save(update_fields=["settings"])

    def test_real_dice_for_initiative(self):
        self.set_manual_rolls("initiative")
        response = self.client.get(self.url("sheet", self.anna.pk))
        self.assertNotContains(response, 'value="initiative"')
        self.assertContains(response, 'value="d20"')
        self.assertEqual(
            self.post("sheet_roll", {"roll": "initiative"}).status_code, 403
        )
        with fixed_dice(3):
            self.assertEqual(self.post("sheet_roll", {"roll": "d20"}).status_code, 302)
        self.assertEqual(RollRecord.objects.count(), 1)

    def test_real_dice_for_everything(self):
        self.set_manual_rolls("all")
        response = self.client.get(self.url("sheet", self.anna.pk))
        self.assertNotContains(response, 'name="roll"')
        for roll in ("initiative", "d20"):
            self.assertEqual(self.post("sheet_roll", {"roll": roll}).status_code, 403)
        self.assertFalse(RollRecord.objects.exists())

    def test_the_rule_comes_through_the_hosts_seam(self):
        with mock.patch(
            "taflor_server.standalone.characters.host.CharactersHost.manual_rolls",
            return_value="all",
        ) as asked:
            response = self.client.get(self.url("sheet", self.anna.pk))
        self.assertNotContains(response, 'name="roll"')
        (table,) = asked.call_args.args
        self.assertEqual(table, self.cellar)

    def test_a_game_without_tables_rolls_nothing(self):
        TableObject.objects.filter(table__game=self.game).delete()
        Table.objects.filter(game=self.game).delete()
        response = self.client.get(self.url("sheet", self.anna.pk))
        self.assertNotContains(response, 'name="roll"')
        self.assertEqual(self.post("sheet_roll", {"roll": "d20"}).status_code, 403)


@on_characters_host
class DashboardCardTests(PageTestCase):
    def context(self, user):
        return views.dashboard_context(
            Membership.objects.get(game=self.game, user=user)
        )

    def names(self, context):
        return [item["character"].name for item in context["characters"]["items"]]

    def test_a_viewer_has_no_card(self):
        self.assertIsNone(self.context(self.viewer))

    def test_the_gm_sees_player_characters_then_npcs(self):
        context = self.context(self.gm)
        self.assertEqual(self.names(context), ["Anna", "Bert", "Goblin"])
        self.assertEqual(
            {key: context["characters"][key] for key in ("count", "more", "npcs")},
            {"count": 3, "more": 0, "npcs": 1},
        )

    def test_a_player_sees_their_own_first(self):
        self.assertEqual(self.names(self.context(self.account.user)), ["Bert", "Anna"])

    def test_the_card_shows_the_first_four(self):
        for index in range(4):
            Character.objects.create(game=self.game, name=f"Rat {index}")
        context = self.context(self.gm)
        self.assertEqual(len(context["characters"]["items"]), 4)
        self.assertEqual(context["characters"]["more"], 3)

    def test_the_card(self):
        html = render_to_string(
            "taflor_characters/dashboard_card.html",
            {"game": self.game, **self.context(self.player)},
        )
        self.assertIn('id="characters"', html)
        self.assertIn("taflor_characters/characters.css", html)
        self.assertIn(self.url("sheet", self.anna.pk), html)
        self.assertNotIn(self.url("sheet", self.bert.pk), html)
        self.assertIn(self.url("new"), html)
        # Only the player's own character shows its health.
        self.assertEqual(html.count('class="taflor-meter"'), 1)
