"""The standalone host (SPEC §4.3, §4.5): roles from game membership, the
members, the way back, and how the table page and its socket take them."""

import importlib
import json
from unittest import mock

from django.apps import apps
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from taflor_server.host import get_host
from taflor_server.models import Table
from taflor_server.standalone.host import StandaloneHost
from taflor_server.standalone.models import GameAccount, Membership
from taflor_server.testing.fixtures import make_game, make_user
from taflor_server.testing.sockets import TableSocketTestMixin

HOST = "taflor_server.standalone.host.StandaloneHost"


GAME_BACKEND = "taflor_server.standalone.accounts.backends.GameAccountBackend"


class StandaloneWorld:
    """A game with a GM, a player, a viewer and a game account, another game
    with its own GM, and a stranger."""

    @classmethod
    def setUpTestData(cls):
        cls.game = make_game(key="nordlicht", name="Nordlicht")
        cls.table = Table.objects.create(game=cls.game, name="Harbour")
        cls.gm = make_user("gm")
        cls.player = make_user("player")
        cls.viewer = make_user("viewer")
        cls.stranger = make_user("stranger")
        cls.admin = make_user("admin", is_superuser=True, is_staff=True)
        cls.account = GameAccount.create_account(cls.game, "Anna", "a-long-password-1")
        for user, role in (
            (cls.gm, "gm"),
            (cls.player, "player"),
            (cls.viewer, "viewer"),
            (cls.account.user, "player"),
        ):
            Membership.objects.create(game=cls.game, user=user, role=role)
        cls.other_game = make_game(key="suedwind", name="Südwind")
        cls.other_gm = make_user("other-gm")
        Membership.objects.create(game=cls.other_game, user=cls.other_gm, role="gm")

    def log_in(self, user):
        """Log ``user`` in as a real login would: a game account through
        ``GameAccountBackend``. A plain ``force_login`` takes the first
        backend, which refuses game accounts (SPEC §4.1), so the session
        would be anonymous."""
        backend = GAME_BACKEND if user.pk == self.account.user_id else None
        self.client.force_login(user, backend=backend)


@override_settings(TABLE_HOST=HOST)
class StandaloneHostTests(StandaloneWorld, TestCase):
    def setUp(self):
        self.host = get_host()

    def test_the_standalone_default_builds_on_it(self):
        from django.utils.module_loading import import_string

        from taflor_server.standalone import settings

        # The default is the characters host, a StandaloneHost.
        self.assertEqual(
            settings.TABLE_HOST,
            "taflor_server.standalone.characters.host.CharactersHost",
        )
        self.assertTrue(issubclass(import_string(settings.TABLE_HOST), StandaloneHost))
        self.assertIsInstance(self.host, StandaloneHost)

    def test_docs_only_for_a_system_that_declares_types(self):
        from taflor_server.documents.tests.helpers import CLOCKS, PBTA, member
        from taflor_server.locks import Lock

        def capabilities(system, *manifests):
            self.game.system = system
            lock = Lock(
                members=[member(manifest, None) for manifest in manifests],
                game_pk=self.game.pk,
            )
            with mock.patch("taflor_server.locks.resolve", return_value=lock):
                return self.host.table_capabilities(self.table)

        self.assertIn("docs", capabilities("pbta", PBTA, CLOCKS))
        # Only plugin state, a system that isn't in the lock, no system at all.
        state_only = {**PBTA, "types": {"plugin-state": PBTA["types"]["plugin-state"]}}
        self.assertNotIn("docs", capabilities("pbta", state_only))
        self.assertNotIn("docs", capabilities("pbta", CLOCKS))
        self.assertNotIn("docs", capabilities("clocks", CLOCKS))
        self.assertNotIn("docs", capabilities("", PBTA))

    def test_the_characters_drawer_in_a_game_whose_system_has_actors(self):
        from taflor_server.documents.tests.helpers import CLOCKS, PBTA, member
        from taflor_server.locks import Lock

        request = RequestFactory().get("/")
        request.user = self.player

        def host_part(*manifests):
            self.game.system = "pbta"
            lock = Lock(
                members=[member(manifest, None) for manifest in manifests],
                game_pk=self.game.pk,
            )
            with mock.patch("taflor_server.locks.resolve", return_value=lock):
                return self.host.page_config(request, self.table)["host"]

        self.assertEqual(
            host_part(PBTA, CLOCKS),
            {"dice": {"roller": True}, "docs": {"characters": True}},
        )
        # Documents without actors, or none at all: no drawer.
        items_only = {**PBTA, "types": {"item": PBTA["types"]["item"]}}
        self.assertEqual(host_part(items_only), {"dice": {"roller": True}})
        self.assertEqual(host_part(CLOCKS), {"dice": {"roller": True}})

    def test_roles_come_from_membership(self):
        for user, role in (
            (self.gm, "gm"),
            (self.player, "player"),
            (self.viewer, "viewer"),
            (self.account.user, "player"),
            (self.stranger, "denied"),
            # An instance admin leads only the games they belong to.
            (self.admin, "denied"),
            (self.other_gm, "denied"),
            (AnonymousUser(), "denied"),
            (None, "denied"),
        ):
            with self.subTest(user=user):
                self.assertEqual(self.host.role_for(self.table, user), role)
                self.assertEqual(
                    self.host.recheck_role(self.table, user, "player"), role
                )

    def test_a_public_game_lets_anyone_watch(self):
        self.game.public_view = True
        self.game.save()
        table = Table.objects.get(pk=self.table.pk)
        for user in (self.stranger, self.other_gm, AnonymousUser()):
            with self.subTest(user=user):
                self.assertEqual(self.host.role_for(table, user), "viewer")
        # Members keep their own role.
        self.assertEqual(self.host.role_for(table, self.player), "player")

    def test_gms_and_members(self):
        second = make_user("second-gm")
        Membership.objects.create(game=self.game, user=second, role="gm")
        self.assertEqual(self.host.gm_user_ids(self.table), [self.gm.pk, second.pk])
        members = self.host.members(self.table)
        self.assertEqual(
            [(m.user_id, m.name, m.role) for m in members],
            [
                (self.gm.pk, "gm", "gm"),
                (second.pk, "second-gm", "gm"),
                # A game account is shown by its own name, not ga+<pk>+Anna.
                (self.account.user_id, "Anna", "player"),
                (self.player.pk, "player", "player"),
                (self.viewer.pk, "viewer", "viewer"),
            ],
        )
        other = Table.objects.create(game=self.other_game, name="Other")
        self.assertEqual(
            [m.user_id for m in self.host.members(other)], [self.other_gm.pk]
        )

    def test_the_way_back(self):
        request = RequestFactory().get("/")
        request.user = self.player
        self.assertEqual(
            self.host.page_config(request, self.table),
            {
                "identity": {"backUrl": "/g/nordlicht/", "backLabel": "Nordlicht"},
                # The dice log's roll field is on for members.
                "host": {"dice": {"roller": True}},
            },
        )
        denied = self.host.denied_links(request, self.table)
        self.assertEqual(denied["backUrl"], "/")
        self.assertNotIn("Nordlicht", json.dumps(denied))
        # A visitor of a public game may not see its page: back to their own
        # games, or nowhere when anonymous.
        self.game.public_view = True
        self.game.save()
        request.user = self.stranger
        self.assertEqual(
            self.host.page_config(request, self.table), {"identity": denied}
        )
        request.user = AnonymousUser()
        self.assertEqual(self.host.page_config(request, self.table), {})

    def test_the_table_page(self):
        url = reverse("table:detail", args=[self.table.pk])
        for user, status in (
            (self.gm, 200),
            (self.player, 200),
            (self.viewer, 200),
            (self.stranger, 403),
            (self.admin, 403),
        ):
            with self.subTest(user=user):
                self.client.force_login(user)
                self.assertEqual(self.client.get(url).status_code, status)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_superusers_lead_the_games_from_before_the_standalone_host(self):
        migration = importlib.import_module(
            "taflor_server.standalone.migrations."
            "0002_superusers_lead_games_without_members"
        )
        orphan = make_game(key="old", name="Old")
        migration.superusers_lead_games_without_members(apps, None)
        self.assertEqual(
            list(Membership.objects.filter(game=orphan).values_list("user_id", "role")),
            [(self.admin.pk, "gm")],
        )
        # Games with members are left as they are.
        self.assertFalse(
            Membership.objects.filter(user=self.admin).exclude(game=orphan)
        )


CHARACTERS_HOST = "taflor_server.standalone.characters.host.CharactersHost"


class EmptyHintsTests(StandaloneWorld, TestCase):
    """``empty_hints``: how the GM fills the empty pickers, a plain word for the players."""

    def hints(self, user, role):
        request = RequestFactory().get("/")
        request.user = user
        return get_host().empty_hints(request, self.table, role)

    def links(self, hint):
        return [link["url"] for link in hint.get("links", [])]

    @override_settings(TABLE_HOST=CHARACTERS_HOST)
    def test_the_gm_is_sent_to_the_characters_and_the_games_settings(self):
        characters = reverse("characters:list", args=[self.game.key])
        hints = self.hints(self.gm, "gm")
        self.assertEqual(
            self.links(hints["tokens"]),
            [characters, reverse("manage_game:index", args=[self.game.key])],
        )
        self.assertEqual(hints["tokenKinds"], {"character": hints["tokens"]})
        self.assertEqual(self.links(hints["libraries"]["characters"]), [characters])
        # 3D objects come from the props library, which only an instance admin opens.
        self.assertEqual(self.links(hints["props"]), [])
        self.assertIn("administrator", hints["props"]["text"])

    @override_settings(TABLE_HOST=CHARACTERS_HOST)
    def test_an_admin_gets_the_plugins_and_the_3d_objects(self):
        hints = self.hints(self.admin, "gm")
        self.assertEqual(self.links(hints["tokens"])[-1], reverse("manage:plugins"))
        self.assertEqual(
            self.links(hints["props"]),
            [reverse("manage:props")],
        )

    @override_settings(TABLE_HOST=CHARACTERS_HOST)
    def test_players_get_no_links(self):
        hints = self.hints(self.player, "player")
        self.assertEqual(set(hints), {"tokens", "tokenKinds", "libraries"})
        for hint in (hints["tokens"], hints["libraries"]["characters"]):
            self.assertNotIn("links", hint)

    @override_settings(TABLE_HOST=HOST)
    def test_without_characters_only_the_3d_objects(self):
        self.assertEqual(set(self.hints(self.gm, "gm")), {"props"})
        self.assertEqual(self.hints(self.player, "player"), {})

    @override_settings(TABLE_HOST=CHARACTERS_HOST)
    def test_the_gms_table_page_carries_them(self):
        self.client.force_login(self.gm)
        response = self.client.get(reverse("table:detail", args=[self.table.pk]))
        config = json.loads(
            response.content.decode()
            .split('<script id="table-config" type="application/json">')[1]
            .split("</script>")[0]
        )
        self.assertEqual(
            set(config["host"]["hints"]), {"tokens", "tokenKinds", "libraries", "props"}
        )


@override_settings(TABLE_HOST=HOST)
class StandaloneSocketTests(StandaloneWorld, TableSocketTestMixin, TestCase):
    def test_members_play_with_their_role(self):
        for user, role in (
            (self.gm, "gm"),
            (self.player, "player"),
            (self.viewer, "viewer"),
        ):
            with self.subTest(user=user):
                socket = self.sockets.open(self.table, user)
                self.assertTrue(socket.connect()[0])
                state = socket.receive_json_from()
                self.assertEqual(state["me"]["role"], role)
                socket.disconnect()

    def test_strangers_are_refused(self):
        for user in (self.stranger, self.other_gm, self.admin):
            with self.subTest(user=user):
                socket = self.sockets.open(self.table, user, language=None)
                self.assertTrue(socket.connect()[0])
                self.assertEqual(
                    socket.receive_output(),
                    {"type": "websocket.close", "code": 4403},
                )
                socket.disconnect()

    def gm_removes(self, user):
        self.client.force_login(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("games:remove_member", args=["nordlicht", user.pk])
            )
        self.assertEqual(response.status_code, 302)

    def ping_after_check(self, socket):
        with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0):
            socket.send_json_to({"type": "ping", "x": 0, "y": 0})
            return socket.receive_json_from()

    def test_a_removed_gm_loses_the_table_at_the_next_check(self):
        # SPEC §4.3: the role is checked again while connected, a GM's too.
        second = make_user("second-gm")
        Membership.objects.create(game=self.game, user=second, role="gm")
        socket = self.join(second)
        # Still a GM: served after the check.
        with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0):
            socket.send_json_to({"type": "table.update", "patch": {"name": "Pier"}})
            self.assertEqual(socket.receive_json_from()["type"], "table.updated")
        self.gm_removes(second)
        socket.receive_all()
        self.assertEqual(
            self.ping_after_check(socket),
            {
                "type": "error",
                "code": "role.denied",
                "message": "not a member of this table",
            },
        )
        self.assertEqual(
            socket.receive_output(), {"type": "websocket.close", "code": 4403}
        )
        self.assertEqual(Table.objects.get(pk=self.table.pk).name, "Pier")

    def test_a_gm_who_plays_now_reconnects_as_a_player(self):
        second = make_user("second-gm")
        Membership.objects.create(game=self.game, user=second, role="gm")
        socket = self.join(second)
        Membership.objects.filter(user=second).update(role="player")
        with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0):
            socket.send_json_to({"type": "ping", "x": 0, "y": 0})
            # An ordinary close and no "not a member" error: the client
            # reconnects, now as a player.
            self.assertEqual(socket.receive_output(), {"type": "websocket.close"})
        self.assertTrue(socket.receive_nothing())
        again = self.sockets.open(self.table, second)
        self.assertTrue(again.connect()[0])
        self.assertEqual(again.receive_json_from()["me"]["role"], "player")

    def test_a_removed_member_is_closed_at_the_next_check(self):
        player = self.join(self.player)
        self.client.force_login(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("games:remove_member", args=["nordlicht", self.player.pk])
            )
        self.assertEqual(response.status_code, 302)
        # The members changed: fresh looks, without the removed player.
        looks = [m for m in player.receive_all() if m["type"] == "looks"]
        self.assertEqual(len(looks), 1)
        self.assertNotIn(str(self.player.pk), looks[0]["looks"]["frames"])
        with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0):
            player.send_json_to({"type": "ping", "x": 0, "y": 0})
            self.assertEqual(
                player.receive_json_from(),
                {
                    "type": "error",
                    "code": "role.denied",
                    "message": "not a member of this table",
                },
            )
            self.assertEqual(
                player.receive_output(), {"type": "websocket.close", "code": 4403}
            )
