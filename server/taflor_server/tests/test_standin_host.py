"""The stand-in host through the core: roles, capabilities, members, page config, ``meta``,
the starting layout, the roll log, sheets and the master plot's clone into a campaign.

Ported from PhaseSix's campaign and master-table tests and ``test_character_panel``,
``test_detail_config`` (cut point 5150f653), against the interfaces that replace them
(§5.8, §12.2): what PhaseSix's ``Campaign``/``Plot`` decided is now ``StandInHost``'s.
"""

import json

from django.test import TestCase
from django.urls import reverse
from taflor_protocol import validator

from taflor_server import operations, shaping
from taflor_server.host import (
    DEFAULT_CAPABILITIES,
    ROLE_DENIED,
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    get_host,
)
from taflor_server.models import Table, TableObject
from taflor_server.testing.fixtures import make_object, make_user
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.testing.standin import host as standin_host
from taflor_server.testing.standin.fixtures import (
    build_master_world,
    build_plot_table_world,
    campaign_game,
    create_table_world,
    standin,
)
from taflor_server.testing.standin.models import (
    Campaign,
    Character,
    Foe,
    Handout,
    Plot,
    Roll,
    TokenLink,
)

PAGE_CONFIG = validator("page-config/v1.json")


def token(test, record, **fields):
    return make_object(
        test.table,
        kind=TableObject.KIND_TOKEN,
        source=standin_host.ref_of(record),
        **fields,
    )


@standin
class RoleTests(TestCase):
    def setUp(self):
        create_table_world(self)
        build_master_world(self)
        self.host = get_host()

    def test_the_host_is_the_stand_in(self):
        self.assertIsInstance(self.host, standin_host.StandInHost)
        self.assertEqual(self.host.id, "standin")

    def test_campaign_roles(self):
        for user, role in (
            (self.gm, ROLE_GM),
            (self.player, ROLE_PLAYER),
            (self.other_player, ROLE_PLAYER),
            (self.stranger, ROLE_DENIED),
            (self.staff, ROLE_DENIED),
            (None, ROLE_DENIED),
        ):
            with self.subTest(user=user):
                self.assertEqual(self.host.role_for(self.table, user), role)

    def test_anyone_may_watch_a_public_campaign(self):
        from django.contrib.auth.models import AnonymousUser

        self.campaign.public = True
        self.campaign.save()
        self.assertEqual(self.host.role_for(self.table, self.stranger), ROLE_VIEWER)
        self.assertEqual(self.host.role_for(self.table, AnonymousUser()), ROLE_VIEWER)
        self.assertEqual(self.host.role_for(self.table, self.player), ROLE_PLAYER)

    def test_a_player_without_a_character_left_is_no_player(self):
        self.other_character.player = None
        self.other_character.save()
        self.assertEqual(self.host.role_for(self.table, self.other_player), ROLE_DENIED)

    def test_master_tables_are_their_editors_and_staffs_without_players(self):
        for user, role in (
            (self.editor, ROLE_GM),
            (self.staff, ROLE_GM),
            (self.gm, ROLE_DENIED),
            (self.player, ROLE_DENIED),
            (None, ROLE_DENIED),
        ):
            with self.subTest(user=user):
                self.assertEqual(self.host.role_for(self.master_table, user), role)
        self.assertEqual(self.host.gm_user_ids(self.master_table), [self.editor.pk])

    def test_a_table_of_a_game_without_scope_lets_nobody_in(self):
        from taflor_server.testing.fixtures import make_game

        table = Table.objects.create(game=make_game(), name="Loose")
        self.assertEqual(self.host.role_for(table, self.staff), ROLE_DENIED)
        self.assertEqual(self.host.members(table), [])

    def test_members_are_the_gm_and_the_players(self):
        self.assertEqual(
            [(m.user_id, m.name, m.role) for m in self.host.members(self.table)],
            [
                (self.gm.pk, "gm", ROLE_GM),
                (self.player.pk, "player", ROLE_PLAYER),
                (self.other_player.pk, "other_player", ROLE_PLAYER),
            ],
        )
        self.assertEqual(self.host.gm_user_ids(self.table), [self.gm.pk])


@standin
class CapabilityTests(TestCase):
    def setUp(self):
        create_table_world(self)
        build_master_world(self)

    def test_campaign_tables_offer_everything_with_a_roll_log(self):
        self.assertEqual(
            get_host().table_capabilities(self.table),
            set(DEFAULT_CAPABILITIES) | {"rolls"},
        )

    def test_master_tables_drop_players_combat_and_view_pull(self):
        capabilities = get_host().table_capabilities(self.master_table)
        self.assertEqual(
            capabilities, set(DEFAULT_CAPABILITIES) - {"players", "combat", "view-pull"}
        )
        self.assertIsNone(get_host().roll_log(self.master_table))


@standin
class MasterTableSocketTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        build_master_world(self)

    def test_master_tables_refuse_combat_and_view_pull(self):
        socket = self.sockets.open(self.master_table, self.editor)
        self.assertTrue(socket.connect()[0])
        state = socket.receive_json_from()
        self.assertNotIn("combat", state["capabilities"])
        for message in (
            {"type": "combat.add", "token_ids": []},
            {"type": "view.pull", "view": {}},
        ):
            with self.subTest(message=message["type"]):
                socket.send_json_to(message)
                self.assertEqual(
                    socket.receive_json_from()["message"],
                    "this table does not offer this",
                )


@standin
class PageConfigTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.url = reverse("table:detail", kwargs={"pk": self.table.pk})

    def config(self, user):
        self.client.force_login(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.context["config"]

    def test_the_page_names_the_hosts_meta_key_and_its_back_link(self):
        config = self.config(self.gm)
        PAGE_CONFIG.validate(json.loads(json.dumps(config)))
        self.assertEqual(config["host_id"], "standin")
        self.assertEqual(
            config["identity"]["backUrl"], f"/campaigns/{self.campaign.pk}/"
        )
        self.assertEqual(config["identity"]["backLabel"], "Harbour campaign")
        self.assertIn("rolls", config["host"])
        self.assertEqual(
            [
                m["userId"]
                for m in config["identity"]["members"]
                if m["role"] == "player"
            ],
            [self.player.pk, self.other_player.pk],
        )
        # Every provider the stand-in has: tokens, libraries (the GM's), the roll log, and
        # the dice, whose roll field the stand-in leaves off.
        self.assertFalse(config["host"]["dice"]["roller"])
        self.assertEqual(
            sorted(config["host"]),
            [
                "dice",
                "files",
                "i18n",
                "library",
                "manage",
                "prefs",
                "props",
                "rolls",
                "theme",
                "tokens",
            ],
        )
        player = self.config(self.player)
        PAGE_CONFIG.validate(json.loads(json.dumps(player)))
        self.assertNotIn("library", player["host"])
        self.assertEqual(player["identity"]["backLabel"], "Harbour campaign")

    def test_strangers_get_the_refusal(self):
        self.client.force_login(self.stranger)
        response = self.client.get(self.url)
        self.assertEqual(response.context["role"], ROLE_DENIED)
        PAGE_CONFIG.validate(json.loads(json.dumps(response.context["config"])))


@standin
class MetaTests(TestCase):
    def setUp(self):
        build_plot_table_world(self)

    def test_foe_tokens_carry_role_and_tier_under_the_hosts_key(self):
        wolf = token(self, self.foe)
        for for_gm in (True, False):
            self.assertEqual(
                shaping.shape(wolf, for_gm)["meta"],
                {"standin": {"foe": {"role": "skirmisher", "tier": 2}}},
            )

    def test_a_changed_tier_reaches_the_shape(self):
        wolf = token(self, self.foe)
        shaping.shape(wolf, True)
        self.foe.tier = 3
        self.foe.save()
        self.assertEqual(shaping.shape(wolf, True)["meta"]["standin"]["foe"]["tier"], 3)

    def test_plot_items_are_the_gms(self):
        image = make_object(self.table, kind=TableObject.KIND_IMAGE)
        TokenLink.objects.create(table_object=image, handout=self.handout)
        item = {
            "kind": "handout",
            "id": self.handout.pk,
            "name": "Letter",
            "plot_id": self.plot.pk,
        }
        self.assertEqual(
            shaping.shape(image, True)["meta"], {"standin": {"plot_item": item}}
        )
        self.assertEqual(shaping.shape(image, False)["meta"], {})


@standin
class TableCreatedTests(TestCase):
    def setUp(self):
        create_table_world(self)
        build_master_world(self)

    def test_a_campaign_table_starts_with_a_welcome_note(self):
        table = operations.create_table(self.game, "Second", self.gm)
        (note,) = TableObject.objects.filter(table=table)
        self.assertEqual((note.kind, note.name), ("note", "Harbour campaign"))
        self.assertEqual(note.created_by, self.gm)

    def test_a_master_table_starts_empty(self):
        table = operations.create_table(self.master_game, "Second", self.editor)
        self.assertFalse(TableObject.objects.filter(table=table).exists())


@standin
class RollLogTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        self.mira = token(self, self.character, controlled_by=[])

    def test_initiative_rolls_are_logged_and_listed_per_reader(self):
        socket = self.join(self.player)
        with self.captureOnCommitCallbacks(execute=True):
            socket.send_json_to(
                {"type": "combat.add", "token_ids": [str(self.mira.pk)]}
            )
            socket.send_json_to(
                {"type": "combat.roll", "token_ids": [str(self.mira.pk)]}
            )
        rolled = [m for m in socket.receive_all() if m["type"] == "dice.rolled"]
        self.assertEqual(len(rolled), 1)
        # Mira rolls 1d6+2 (her initiative bonus).
        self.assertEqual(rolled[0]["roll_string"], "1d6+2")
        (roll,) = Roll.objects.all()
        self.assertEqual(roll.actor, standin_host.ref_of(self.character).as_dict())
        self.assertEqual(
            (roll.user, roll.campaign, roll.expression),
            (self.player, self.campaign, "1d6+2"),
        )
        # The log entry is the roll's: one roll_id, live and in the history.
        log = get_host().roll_log(self.table)
        (entry,) = log.history(self.game, self.gm, None, 10)["records"]
        self.assertEqual(
            (entry["roll_id"], entry["at"], entry["header"], entry["total"]),
            (
                rolled[0]["roll_id"],
                rolled[0]["at"],
                rolled[0]["header"],
                rolled[0]["total"],
            ),
        )
        Roll.objects.create(
            campaign=self.campaign,
            user=self.gm,
            expression="1d6",
            total=3,
            visibility="gm",
        )
        url = reverse("table:dice_log", kwargs={"pk": self.table.pk})
        for user, count in ((self.gm, 2), (self.player, 1), (self.other_player, 1)):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                records = self.client.get(url).json()["records"]
                self.assertEqual(len(records), count)

    def test_history_pages(self):
        log = get_host().roll_log(self.table)
        for number in range(5):
            Roll.objects.create(campaign=self.campaign, expression=f"{number + 1}d6")
        page = log.history(self.game, self.gm, None, 3)
        self.assertEqual(len(page["records"]), 3)
        self.assertEqual(page["cursor"], "3")
        rest = log.history(self.game, self.gm, page["cursor"], 3)
        self.assertEqual((len(rest["records"]), rest["cursor"]), (2, None))
        json.dumps(rest)
        # Rolls kept before their log entry read as entries too, newest first.
        self.assertEqual(
            [r["roll_string"] for r in page["records"] + rest["records"]],
            ["5d6", "4d6", "3d6", "2d6", "1d6"],
        )
        oldest = rest["records"][-1]
        self.assertEqual(
            (oldest["roll_id"], oldest["header"], oldest["dice"], oldest["classes"]),
            (f"standin-{Roll.objects.last().pk}", "", [], []),
        )

    def test_rolls_from_before_log_entries_name_no_roller_or_actor(self):
        # Whether an old roll's token was hidden is unknown: its entry names
        # nobody, for the GM and for the players alike (SPEC §8.5).
        from taflor_server import dice

        foe = {"provider": "standin", "kind": "foe", "id": "9"}
        old = Roll.objects.create(
            campaign=self.campaign, expression="1d20", total=17, actor=foe
        )
        for user in (self.gm, self.player):
            with self.subTest(user=user.username):
                (entry,) = [
                    e
                    for e in dice.roll_history(self.table, user)["records"]
                    if e["roll_id"] == f"standin-{old.pk}"
                ]
                self.assertEqual((entry["roller"], entry["actor"]), (None, None))
                self.assertEqual(entry["total"], 17)


@standin
class SheetTests(TestCase):
    """PhaseSix's character, foe, pet and vehicle panels are its own pages; the core
    asks the host's ``SheetProvider`` which one a reference opens, and for whom."""

    def setUp(self):
        create_table_world(self)
        self.sheets = get_host().sheet_provider(self.table)

    def url(self, user, record):
        return self.sheets.sheet_url(self.table, user, standin_host.ref_of(record))

    def test_the_gm_opens_every_sheet_of_the_scope(self):
        for record in (
            self.character,
            self.pet,
            self.vehicle,
            self.npc,
            self.foe,
            self.world_foe,
        ):
            with self.subTest(record=record.name):
                ref = standin_host.ref_of(record)
                self.assertEqual(
                    self.url(self.gm, record), f"/standin/sheets/{ref.kind}/{ref.id}/"
                )

    def test_players_open_their_own_characters_pets_and_vehicles_only(self):
        self.assertIsNotNone(self.url(self.player, self.character))
        self.assertIsNotNone(self.url(self.player, self.pet))
        self.assertIsNotNone(self.url(self.other_player, self.vehicle))
        for user, record in (
            (self.player, self.other_character),
            (self.player, self.vehicle),
            (self.player, self.foe),
            (self.player, self.npc),
            (self.stranger, self.character),
            (None, self.character),
        ):
            with self.subTest(user=user, record=record.name):
                self.assertIsNone(self.url(user, record))

    def test_foreign_sources_open_nothing(self):
        other = Campaign.objects.create(name="Other", gm=make_user("other_gm"))
        stranger = Character.objects.create(
            name="Far", campaign=other, player=self.stranger
        )
        self.assertIsNone(self.url(self.gm, stranger))
        self.assertEqual(self.sheets.allowed_origins(self.table), [])


@standin
class CloneTests(TestCase):
    """A campaign adopts a master plot: its tables are copied into the campaign's game with
    the plot's sources remapped to the copies (``api.clone_table``)."""

    def setUp(self):
        create_table_world(self)
        build_master_world(self)
        table = self.master_table
        self.npc_token = make_object(
            table, kind="token", source=standin_host.ref_of(self.master_npc)
        )
        self.foe_token = make_object(
            table, kind="token", source=standin_host.ref_of(self.master_foe)
        )
        self.world_token = make_object(
            table, kind="token", source=standin_host.ref_of(self.world_foe)
        )
        self.pc_token = make_object(
            table, kind="token", source=standin_host.ref_of(self.character)
        )
        self.image = make_object(table, kind="image", name="Poster")
        handout = Handout.objects.create(plot=self.master, name="Poster")
        TokenLink.objects.create(table_object=self.image, handout=handout)

    def test_the_tables_are_copied_with_the_sources_of_the_copies(self):
        plot, (clone,) = standin_host.clone_plot_tables(
            self.master, self.campaign, self.game, self.gm
        )
        self.assertEqual(
            (plot.campaign, plot.cloned_from), (self.campaign, self.master)
        )
        self.assertEqual(clone.game, self.game)
        npc_copy = Character.objects.get(plot=plot, name="Smuggler")
        foe_copy = Foe.objects.get(plot=plot, name="Guard")
        tokens = TableObject.objects.filter(table=clone, kind="token")
        self.assertEqual(
            {(obj.source["kind"], obj.source["id"]) for obj in tokens},
            {
                ("character", str(npc_copy.pk)),
                ("foe", str(foe_copy.pk)),
                ("foe", str(self.world_foe.pk)),
            },
        )
        # Kept plot items stay linked on the copy.
        copy = TableObject.objects.get(table=clone, kind="image")
        self.assertEqual(copy.standin_link.handout.name, "Poster")
        # The master's own table is unchanged.
        self.assertEqual(TableObject.objects.filter(table=self.master_table).count(), 5)

    def test_the_copy_reads_its_sources_in_the_campaign(self):
        _plot, (clone,) = standin_host.clone_plot_tables(
            self.master, self.campaign, self.game
        )
        # Every copied token's source resolves in the campaign's scope.
        host = get_host()
        names = sorted(
            host.resolve(clone, obj.source_ref).name
            for obj in TableObject.objects.filter(table=clone, kind="token")
        )
        self.assertEqual(names, ["Guard", "Sea serpent", "Smuggler"])
        # The master's own sources don't: the campaign cannot reach the master plot.
        with self.assertRaises(LookupError):
            host.resolve(clone, standin_host.ref_of(self.master_foe))


@standin
class MembersChangedTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)

    def test_a_new_player_character_sends_fresh_looks(self):
        socket = self.join(self.gm)
        newcomer = make_user("newcomer")
        with self.captureOnCommitCallbacks(execute=True):
            Character.objects.create(
                name="Ada", campaign=self.campaign, player=newcomer
            )
        looks = [m for m in socket.receive_all() if m["type"] == "looks"]
        self.assertEqual(len(looks), 1)
        self.assertEqual(get_host().role_for(self.table, newcomer), ROLE_PLAYER)

    def test_a_second_campaign_game_is_its_own(self):
        other = Campaign.objects.create(name="Other", gm=self.player)
        table = Table.objects.create(game=campaign_game(other), name="Other")
        self.assertEqual(get_host().role_for(table, self.player), ROLE_GM)
        self.assertEqual(get_host().role_for(table, self.gm), ROLE_DENIED)
        self.assertFalse(Plot.objects.filter(campaign=other).exists())
