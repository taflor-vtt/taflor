"""The stand-in's token sources through the core: the picker, references, footprints,
mirrored keys, write-back, policies, portraits and the records' changes and deletions.

Ported from PhaseSix's ``test_sources``, ``test_civic_tokens``, ``test_pet_panel``,
``test_foe_panel`` and the character signals (cut point 5150f653), as far as they test
Taflor interfaces (§5.3, §5.4, §8.4): ``TokenSourceProvider``, ``api.sync_source``,
``api.source_removed``, ``api.object_changed``. The panels themselves are PhaseSix pages.
"""

from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from taflor_server import api, shaping
from taflor_server.models import TableObject
from taflor_server.testing.fixtures import make_object
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.testing.standin import host as standin_host
from taflor_server.testing.standin.fixtures import (
    build_master_world,
    create_table_world,
    standin,
)
from taflor_server.testing.standin.models import Campaign, Character, Foe


def ref(record):
    return standin_host.ref_of(record).as_dict()


class SourcesTestMixin:
    def setUp(self):
        super().setUp()
        create_table_world(self)

    def token(self, record, **fields):
        return make_object(
            self.table, kind=TableObject.KIND_TOKEN, source=ref(record), **fields
        )


@standin
class PickerTests(SourcesTestMixin, TestCase):
    def picker(self, user=None, **params):
        self.client.force_login(user or self.gm)
        response = self.client.get(
            reverse("table:sources", kwargs={"pk": self.table.pk}), params
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_the_picker_offers_six_kinds_whose_references_are_the_models(self):
        listing = self.picker()
        self.assertEqual(
            [(k["kind"], k["group"]) for k in listing["kinds"]],
            [
                ("character", "people"),
                ("npc", "people"),
                ("pet", "people"),
                ("vehicle", "things"),
                ("plot_foe", "foes"),
                ("world_foe", "foes"),
            ],
        )
        self.assertEqual(
            [f["id"] for f in listing["kinds"][4]["filters"]], ["role", "tier"]
        )
        entries = {
            entry["name"]: (entry["group"], entry["kind"])
            for entry in listing["sources"]
        }
        self.assertEqual(
            entries,
            {
                "Mira": ("character", "character"),
                "Tor": ("character", "character"),
                "Innkeeper": ("npc", "character"),
                "Pip": ("pet", "pet"),
                "Cart": ("vehicle", "vehicle"),
                "Wolf": ("plot_foe", "foe"),
                "Sea serpent": ("world_foe", "foe"),
            },
        )
        wolf = next(e for e in listing["sources"] if e["name"] == "Wolf")
        line = ("provider", "kind", "id", "role", "tier", "badges", "health")
        # The role and the tier as badges (since 0.8.0), not the deprecated fields.
        self.assertEqual(
            {k: wolf[k] for k in line},
            {
                **ref(self.foe),
                "role": None,
                "tier": None,
                "badges": [
                    {"label": "Skirmisher", "title": "", "meter": None},
                    {
                        "label": "Tier 2",
                        "title": "Tier 2 of 4",
                        "meter": {"value": 2, "max": 4},
                    },
                ],
                "health": {"value": self.foe.health, "max": self.foe.health},
            },
        )
        pip = next(e for e in listing["sources"] if e["name"] == "Pip")
        self.assertEqual(pip["detail"], self.pet.owner.name)

    def test_foe_badges_in_german(self):
        # The host translates its badges; the core only draws them.
        with translation.override("de"):
            line = standin_host.StandInTokens._line(self.foe)
        tier = line["badges"][1]
        self.assertEqual((tier.label, tier.title), ("Stufe 2", "Stufe 2 von 4"))

    def test_kinds_queries_and_filters_narrow_the_list(self):
        def names(**params):
            return sorted(e["name"] for e in self.picker(**params)["sources"])

        self.assertEqual(names(kind="npc"), ["Innkeeper"])
        self.assertEqual(names(q="WOL"), ["Wolf"])
        self.assertEqual(names(kind="plot_foe", **{"filter.tier": "3"}), [])
        self.assertEqual(
            names(kind="world_foe", **{"filter.tier": "3"}), ["Sea serpent"]
        )
        self.assertEqual(names(kind="world_foe", **{"filter.role": "skirmisher"}), [])
        # A tier that is no plain number filters nothing: "²" passes
        # str.isdigit but not int(), a long one overflows the column.
        for tier in ("²", "x", "9" * 30):
            with self.subTest(tier=tier):
                self.assertEqual(
                    names(kind="world_foe", **{"filter.tier": tier}), ["Sea serpent"]
                )
        tokens = standin_host.StandInTokens()
        for pk in ("²", "1" * 30):
            with self.subTest(pk=pk), self.assertRaises(LookupError):
                tokens.resolve(
                    self.table,
                    standin_host.SourceRef(standin_host.PROVIDER_ID, "foe", pk),
                )

    def test_master_plots_offer_no_player_kinds(self):
        build_master_world(self)
        self.table = self.master_table
        listing = self.picker(self.editor)
        self.assertEqual(
            [k["kind"] for k in listing["kinds"]], ["npc", "plot_foe", "world_foe"]
        )
        self.assertEqual(
            sorted(e["name"] for e in listing["sources"]), ["Guard", "Smuggler"]
        )

    def test_only_the_gm_opens_the_picker(self):
        for user in (self.player, self.stranger):
            self.client.force_login(user)
            response = self.client.get(
                reverse("table:sources", kwargs={"pk": self.table.pk})
            )
            self.assertEqual(response.status_code, 403)


@standin
class RecordTests(SourcesTestMixin, TestCase):
    def test_a_player_characters_record(self):
        record = standin_host.StandInTokens().resolve(
            self.table, standin_host.ref_of(self.character)
        )
        self.assertEqual(record.name, "Mira")
        self.assertEqual(record.image_url, "/media/mira.png")
        self.assertEqual(
            record.data, {"health": {"value": 8, "max": 10}, "status_effects": []}
        )
        self.assertEqual(record.mirrored_keys, ("health", "status_effects"))
        self.assertEqual(
            record.owner(),
            {"user_ids": [self.player.pk], "frame_user_id": self.player.pk},
        )
        self.assertEqual(
            (record.initiative.expression, record.initiative.tiebreak),
            ("1d6+2", (3, 1)),
        )

    def test_civic_standing_is_mirrored_where_the_setting_has_one(self):
        self.character.civic = 3
        self.character.save()
        record = standin_host.StandInTokens().resolve(
            self.table, standin_host.ref_of(self.character)
        )
        self.assertEqual(record.data["civic"], 3)
        self.assertIn("civic", record.mirrored_keys)

    def test_pets_and_vehicles_belong_to_their_characters_player(self):
        tokens = standin_host.StandInTokens()
        pet = tokens.resolve(self.table, standin_host.ref_of(self.pet))
        vehicle = tokens.resolve(self.table, standin_host.ref_of(self.vehicle))
        self.assertEqual(pet.owner_user_ids, (self.player.pk,))
        self.assertEqual(vehicle.owner_user_ids, (self.other_player.pk,))
        self.assertEqual(vehicle.footprint, (2, 3))
        self.assertEqual(pet.mirrored_keys, ("health",))
        # They explore nothing for the player: only characters reveal fog.
        character = tokens.resolve(self.table, standin_host.ref_of(self.character))
        self.assertTrue(character.reveals_fog)
        self.assertFalse(pet.reveals_fog)
        self.assertFalse(vehicle.reveals_fog)

    def test_foes_own_their_tokens_health(self):
        record = standin_host.StandInTokens().resolve(
            self.table, standin_host.ref_of(self.foe)
        )
        self.assertEqual(record.data, {"health": {"value": 7, "max": 7}})
        self.assertEqual(record.mirrored_keys, ())
        self.assertIsNone(record.owner())

    def test_sources_of_other_campaigns_are_unknown(self):
        other = Campaign.objects.create(name="Other", gm=self.player)
        stranger = Character.objects.create(name="Far", campaign=other)
        foreign_foe = Foe.objects.create(name="Far foe")
        tokens = standin_host.StandInTokens()
        for source in (
            standin_host.ref_of(stranger),
            standin_host.ref_of(foreign_foe),
            standin_host.SourceRef("standin", "foe", "nan"),
            standin_host.SourceRef("standin", "dragon", "1"),
            standin_host.SourceRef("other", "foe", str(self.foe.pk)),
        ):
            with self.subTest(source=source):
                with self.assertRaises(LookupError):
                    tokens.resolve(self.table, source)


@standin
class TokenTests(SourcesTestMixin, TableSocketTestMixin, TestCase):
    def receive(self, socket, kind="object.upserted"):
        return [m for m in socket.receive_all() if m["type"] == kind]

    def test_a_vehicle_token_covers_its_footprint(self):
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            gm.send_json_to(
                {
                    "type": "object.create",
                    "kind": "token",
                    "source": ref(self.vehicle),
                    "x": 0,
                    "y": 0,
                }
            )
        (message,) = self.receive(gm)
        self.assertEqual(
            (message["object"]["width"], message["object"]["height"]), (128, 192)
        )
        self.assertEqual(message["object"]["name"], "Cart")
        self.assertEqual(
            message["object"]["owner"],
            {"user_ids": [self.other_player.pk], "frame_user_id": self.other_player.pk},
        )

    def test_players_move_their_own_characters_tokens(self):
        mira, tor = self.token(self.character), self.token(self.other_character)
        player = self.join(self.player)
        with self.captureOnCommitCallbacks(execute=True):
            player.send_json_to(
                {"type": "object.update", "id": str(mira.pk), "patch": {"x": 64}}
            )
            player.send_json_to(
                {"type": "object.update", "id": str(tor.pk), "patch": {"x": 64}}
            )
        errors = self.receive(player, "error")
        self.assertEqual(len(errors), 1)
        mira.refresh_from_db()
        tor.refresh_from_db()
        self.assertEqual((mira.x, tor.x), (64, 0))

    def test_health_changes_on_the_character_sync_its_tokens(self):
        mira = self.token(self.character, data={"health": {"value": 8, "max": 10}})
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            self.character.health = 3
            self.character.status_effects = ["poisoned"]
            self.character.save()
        (message,) = self.receive(gm)
        self.assertEqual(message["object"]["data"]["health"], {"value": 3, "max": 10})
        mira.refresh_from_db()
        self.assertEqual(mira.data["status_effects"], ["poisoned"])

    def test_a_pet_token_writes_its_health_back_to_the_pet(self):
        pip = self.token(self.pet, data={"health": {"value": 4, "max": 5}})
        other_pip = self.token(self.pet, data={"health": {"value": 4, "max": 5}})
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            gm.send_json_to(
                {
                    "type": "object.update",
                    "id": str(pip.pk),
                    "patch": {"data": {"health": {"value": 2, "max": 99}}},
                }
            )
        self.assertEqual(self.receive(gm, "error"), [])
        self.pet.refresh_from_db()
        self.assertEqual(self.pet.health, 2)
        for token in (pip, other_pip):
            token.refresh_from_db()
            self.assertEqual(token.data["health"], {"value": 2, "max": 5})

    def test_a_characters_health_is_its_sheets_alone(self):
        mira = self.token(self.character, data={"health": {"value": 8, "max": 10}})
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            gm.send_json_to(
                {
                    "type": "object.update",
                    "id": str(mira.pk),
                    "patch": {"data": {"health": {"value": 1, "max": 10}}},
                }
            )
        self.character.refresh_from_db()
        mira.refresh_from_db()
        self.assertEqual(self.character.health, 8)
        self.assertEqual(mira.data["health"], {"value": 8, "max": 10})

    def test_the_gm_wounds_and_heals_only_the_foe_token(self):
        wolf = self.token(self.foe, data={"health": {"value": 7, "max": 7}})
        other_wolf = self.token(self.foe, data={"health": {"value": 7, "max": 7}})
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            gm.send_json_to(
                {
                    "type": "object.update",
                    "id": str(wolf.pk),
                    "patch": {"data": {"health": {"value": 2, "max": 7}}},
                }
            )
        wolf.refresh_from_db()
        other_wolf.refresh_from_db()
        self.foe.refresh_from_db()
        self.assertEqual(wolf.data["health"]["value"], 2)
        self.assertEqual(other_wolf.data["health"]["value"], 7)
        self.assertEqual(self.foe.health, 7)

    def test_no_client_patch_writes_the_spent_protection(self):
        wolf = self.token(self.foe, data={"protection_used": 1})
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            gm.send_json_to(
                {
                    "type": "object.update",
                    "id": str(wolf.pk),
                    "patch": {"data": {"protection_used": 0}},
                }
            )
        wolf.refresh_from_db()
        self.assertEqual(wolf.data["protection_used"], 1)
        # Players never see it on a foe.
        self.assertNotIn("protection_used", shaping.shape(wolf, False)["data"])
        self.assertEqual(shaping.shape(wolf, True)["data"]["protection_used"], 1)

    def test_no_client_creates_a_token_with_the_spent_protection(self):
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            gm.send_json_to(
                {
                    "type": "object.create",
                    "kind": "token",
                    "source": ref(self.foe),
                    "x": 0,
                    "y": 0,
                    "data": {"protection_used": 3},
                }
            )
        (message,) = self.receive(gm)
        wolf = TableObject.objects.get(pk=message["object"]["id"])
        self.assertNotIn("protection_used", wolf.data)

    def test_the_host_writes_the_spent_protection_through_api(self):
        wolf = self.token(self.foe, data={"protection_used": 1})
        with self.captureOnCommitCallbacks(execute=True):
            api.update_object(self.table, wolf.pk, {"data": {"protection_used": 2}})
            created = api.create_object(
                self.table,
                None,
                api.KIND_TOKEN,
                {
                    "source": ref(self.foe),
                    "x": 0,
                    "y": 0,
                    "data": {"protection_used": 1},
                },
            )
        wolf.refresh_from_db()
        created.refresh_from_db()
        self.assertEqual(
            (wolf.data["protection_used"], created.data["protection_used"]), (2, 1)
        )

    def test_the_gm_hides_status_effects_and_civic_standing_from_players(self):
        self.character.status_effects = ["blessed"]
        self.character.civic = 2
        self.character.save()
        mira = self.token(
            self.character,
            data={"status_effects": ["blessed"], "civic": 2, "hide_status": True},
        )
        player = shaping.shape(mira, False)["data"]
        self.assertNotIn("status_effects", player)
        self.assertEqual(player["civic"], 2)
        mira.data["hide_civic"] = True
        mira.save()
        shaping.forget_object(mira)
        self.assertNotIn("civic", shaping.shape(mira, False)["data"])
        self.assertEqual(shaping.shape(mira, True)["data"]["civic"], 2)

    def test_a_renamed_record_sends_its_tokens_again(self):
        wolf = self.token(self.foe)
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            self.foe.name = "Dire wolf"
            self.foe.token_image = "/media/dire.png"
            self.foe.save()
        (message,) = self.receive(gm)
        self.assertEqual(message["object"]["id"], str(wolf.pk))
        self.assertEqual(message["object"]["url"], "/media/dire.png")

    def test_a_deleted_record_unlinks_its_tokens_which_keep_their_data(self):
        pip = self.token(self.pet, data={"health": {"value": 4, "max": 5}})
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            self.pet.delete()
        pip.refresh_from_db()
        self.assertIsNone(pip.source)
        self.assertEqual(pip.data["health"], {"value": 4, "max": 5})
        (message,) = self.receive(gm)
        self.assertIsNone(message["object"]["source"])

    def test_a_character_handed_to_another_player_moves_its_tokens_control(self):
        mira = self.token(self.character)
        self.assertEqual(
            shaping.shape(mira, True)["owner"]["user_ids"], [self.player.pk]
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.character.player = self.other_player
            self.character.save()
        self.assertEqual(
            shaping.shape(mira, True)["owner"]["user_ids"], [self.other_player.pk]
        )


@standin
class PortraitTests(SourcesTestMixin, TestCase):
    def portrait(self, user, token):
        self.client.force_login(user)
        url = reverse(
            "table:portrait", kwargs={"pk": self.table.pk, "object_id": token.pk}
        )
        return self.client.get(url)

    def test_my_characters_whole_portrait_is_mine_and_the_gms_when_private(self):
        self.character.private_portrait = True
        self.character.save()
        mira = self.token(self.character)
        for user, url in (
            (self.player, "/media/mira-portrait.png"),
            (self.gm, "/media/mira-portrait.png"),
            (self.other_player, None),
        ):
            with self.subTest(user=user.username):
                self.assertEqual(self.portrait(user, mira).json()["image_url"], url)

    def test_a_public_portrait_is_everyones_at_the_table(self):
        mira = self.token(self.character)
        self.assertEqual(
            self.portrait(self.other_player, mira).json()["image_url"],
            "/media/mira-portrait.png",
        )
        make_public_campaign(self)
        self.assertEqual(
            self.portrait(self.stranger, mira).json()["image_url"],
            "/media/mira-portrait.png",
        )

    def test_without_a_portrait_the_token_picture(self):
        wolf = self.token(self.foe)
        self.foe.token_image = "/media/wolf.png"
        self.foe.save()
        self.assertEqual(
            self.portrait(self.gm, wolf).json()["image_url"], "/media/wolf.png"
        )

    def test_anonymous_and_strangers_are_refused(self):
        mira = self.token(self.character)
        self.assertEqual(self.portrait(self.stranger, mira).status_code, 403)
        self.client.logout()
        url = reverse(
            "table:portrait", kwargs={"pk": self.table.pk, "object_id": mira.pk}
        )
        self.assertEqual(self.client.get(url).status_code, 403)


def make_public_campaign(test):
    test.campaign.public = True
    test.campaign.save()
