"""Invites (SPEC §4.5): a GM creates, lists and revokes them on the game
page, and ``i/<token>/`` lets its follower join by logging in or with a new
game account."""

import re
from datetime import UTC, datetime, timedelta

from django.core.cache import cache
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from taflor_server.standalone.invites.views import InviteGone, join
from taflor_server.standalone.models import (
    GameAccount,
    InstanceSetting,
    Invite,
    Membership,
    invite_digest,
)
from taflor_server.standalone.tests.test_host import (
    GAME_BACKEND,
    HOST,
    StandaloneWorld,
)
from taflor_server.templatetags.taflor_text import one_full_stop
from taflor_server.testing.fixtures import make_user

PASSWORD = "a-long-password-1"
LINK = re.compile(r"http://testserver/i/([A-Za-z0-9_-]{43})/")


def follow_url(token):
    return reverse("invites:follow", args=[token])


@override_settings(TABLE_HOST=HOST)
class InviteTestCase(StandaloneWorld, TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def invite(self, **fields):
        fields.setdefault("created_by", self.gm)
        return Invite.create(self.game, **fields)

    def create_through_page(self, **data):
        data = {"role": "player", "expires": "7", "max_uses": "", **data}
        response = self.client.post(
            reverse("games:invite_create", args=["nordlicht"]), data
        )
        self.assertEqual(response.status_code, 200)
        # The page with the link stays out of caches and the browser's history.
        self.assertIn("no-store", response["Cache-Control"])
        (token,) = LINK.findall(response.content.decode())
        return token

    def members(self, game=None):
        return Membership.objects.filter(game=game or self.game)


class ManageTests(InviteTestCase):
    def test_a_gm_creates_lists_and_revokes_invites(self):
        self.log_in(self.gm)
        token = self.create_through_page(role="viewer", max_uses="3")
        invite = Invite.objects.get()
        # Only the digest is stored, and the link is on the answer page only.
        self.assertEqual(invite.token_digest, invite_digest(token))
        self.assertEqual(
            (invite.role, invite.max_uses, invite.created_by), ("viewer", 3, self.gm)
        )
        self.assertAlmostEqual(
            invite.expires_at,
            timezone.now() + timedelta(days=7),
            delta=timedelta(minutes=1),
        )
        page = self.client.get(reverse("games:game", args=["nordlicht"]))
        self.assertNotContains(page, token)
        self.assertContains(page, "0 of 3")
        self.assertContains(
            page, reverse("games:invite_revoke", args=["nordlicht", invite.pk])
        )
        # No end, no limit.
        self.create_through_page(expires="")
        self.assertIsNone(Invite.objects.latest("created_at").expires_at)
        response = self.client.post(
            reverse("games:invite_revoke", args=["nordlicht", invite.pk])
        )
        self.assertRedirects(response, "/g/nordlicht/", fetch_redirect_response=False)
        invite.refresh_from_db()
        self.assertIsNotNone(invite.revoked_at)
        self.assertNotContains(
            self.client.get("/g/nordlicht/"),
            reverse("games:invite_revoke", args=["nordlicht", invite.pk]),
        )

    def test_a_bad_form_creates_nothing(self):
        self.log_in(self.gm)
        for data in ({"role": "gm"}, {"max_uses": "0"}, {"expires": "365"}):
            with self.subTest(data=data):
                response = self.client.post(
                    reverse("games:invite_create", args=["nordlicht"]),
                    {"role": "player", "expires": "7", **data},
                )
                self.assertRedirects(
                    response, "/g/nordlicht/", fetch_redirect_response=False
                )
        self.assertFalse(Invite.objects.exists())

    def test_only_the_games_gms(self):
        invite, _token = self.invite()
        create = reverse("games:invite_create", args=["nordlicht"])
        revoke = reverse("games:invite_revoke", args=["nordlicht", invite.pk])
        for user, status in [
            (self.player, 403),
            (self.viewer, 403),
            (self.account.user, 403),
            (self.stranger, 404),
            (self.other_gm, 404),
            (self.admin, 404),
        ]:
            with self.subTest(user=user):
                self.log_in(user)
                self.assertEqual(
                    self.client.post(create, {"role": "player"}).status_code, status
                )
                self.assertEqual(self.client.post(revoke).status_code, status)
        self.client.logout()
        self.assertEqual(self.client.post(create).status_code, 302)
        # An invite of another game isn't this game's to revoke.
        other, _token = Invite.create(self.other_game)
        self.log_in(self.gm)
        response = self.client.post(
            reverse("games:invite_revoke", args=["nordlicht", other.pk])
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Invite.objects.count(), 2)
        self.assertFalse(Invite.objects.exclude(revoked_at=None).exists())
        # Members see no invites.
        self.log_in(self.player)
        self.assertNotContains(self.client.get("/g/nordlicht/"), "Create invite link")

    def test_in_german(self):
        self.log_in(self.gm)
        self.invite(max_uses=2)
        response = self.client.get("/g/nordlicht/", HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(response, "Einladungen")
        self.assertContains(response, "0 von 2")


class FollowTests(InviteTestCase):
    def test_states_that_no_longer_work_look_the_same(self):
        now = timezone.now()
        pages = {}
        for state, fields in [
            ("expired", {"expires_at": now - timedelta(seconds=1)}),
            ("revoked", {}),
            ("used up", {"max_uses": 1}),
        ]:
            invite, token = self.invite(**fields)
            if state == "revoked":
                Invite.objects.filter(pk=invite.pk).update(revoked_at=now)
            if state == "used up":
                Invite.objects.filter(pk=invite.pk).update(uses=1)
            pages[state] = self.client.get(follow_url(token))
        pages["unknown"] = self.client.get(follow_url("x" * 43))
        for state, response in pages.items():
            with self.subTest(state=state):
                self.assertContains(
                    response, "This invite no longer works", status_code=404
                )
                self.assertNotContains(response, "Nordlicht", status_code=404)
                self.assertEqual(response.content, pages["unknown"].content)

    def test_a_logged_in_user_joins_once(self):
        invite, token = self.invite(max_uses=5)
        self.log_in(self.stranger)
        page = self.client.get(follow_url(token))
        self.assertContains(page, "Nordlicht")
        self.assertContains(page, "Join Nordlicht")
        self.assertFalse(self.members().filter(user=self.stranger).exists())
        response = self.client.post(follow_url(token))
        self.assertRedirects(response, "/g/nordlicht/", fetch_redirect_response=False)
        self.assertEqual(self.members().get(user=self.stranger).role, "player")
        # Again: still one membership, no second use.
        for method in (self.client.get, self.client.post):
            response = method(follow_url(token))
            self.assertRedirects(
                response, "/g/nordlicht/", fetch_redirect_response=False
            )
        self.assertEqual(self.members().filter(user=self.stranger).count(), 1)
        invite.refresh_from_db()
        self.assertEqual(invite.uses, 1)

    def test_a_member_keeps_their_role(self):
        invite, token = self.invite(role="viewer")
        self.log_in(self.gm)
        self.client.post(follow_url(token))
        self.assertEqual(self.members().get(user=self.gm).role, "gm")
        invite.refresh_from_db()
        self.assertEqual(invite.uses, 0)

    def test_a_new_game_account(self):
        invite, token = self.invite(role="viewer")
        page = self.client.get(follow_url(token))
        self.assertContains(page, "Create a game account")
        self.assertContains(page, f"/accounts/login/?next=%2Fi%2F{token}%2F")
        self.assertContains(page, f"/g/nordlicht/login/?next=%2Fi%2F{token}%2F")
        response = self.client.post(
            follow_url(token),
            {"username": "Cara", "password1": PASSWORD, "password2": PASSWORD},
        )
        self.assertRedirects(response, "/g/nordlicht/", fetch_redirect_response=False)
        account = GameAccount.objects.get(game=self.game, username="Cara")
        self.assertEqual(account.created_by, self.gm)
        self.assertEqual(self.members().get(user=account.user).role, "viewer")
        self.assertEqual(int(self.client.session["_auth_user_id"]), account.user_id)
        self.assertEqual(self.client.session["_auth_user_backend"], GAME_BACKEND)
        invite.refresh_from_db()
        self.assertEqual(invite.uses, 1)
        # The game page greets them as it greets a site account that joins.
        self.assertContains(self.client.get("/g/nordlicht/"), "You joined Nordlicht.")

    def test_a_refused_game_account_leaves_nothing(self):
        invite, token = self.invite()
        for data, field in [
            (
                {"username": "Cara", "password1": "short", "password2": "short"},
                "password1",
            ),
            (
                {"username": "anna", "password1": PASSWORD, "password2": PASSWORD},
                "username",
            ),
            (
                {"username": "Ca ra", "password1": PASSWORD, "password2": PASSWORD},
                "username",
            ),
            (
                {"username": "Cara", "password1": PASSWORD, "password2": "other"},
                "password2",
            ),
        ]:
            with self.subTest(data=data):
                response = self.client.post(follow_url(token), data)
                self.assertEqual(response.status_code, 200)
                self.assertIn(field, response.context["form"].errors)
        self.assertEqual(GameAccount.objects.count(), 1)  # anna
        self.assertNotIn("_auth_user_id", self.client.session)
        invite.refresh_from_db()
        self.assertEqual(invite.uses, 0)

    def test_without_game_accounts_only_the_login(self):
        InstanceSetting.objects.create(key="auth.methods", value=["password"])
        invite, token = self.invite()
        page = self.client.get(follow_url(token))
        self.assertNotContains(page, "Create a game account")
        self.client.post(
            follow_url(token),
            {"username": "Cara", "password1": PASSWORD, "password2": PASSWORD},
        )
        self.assertFalse(GameAccount.objects.filter(username="Cara").exists())

    def test_a_game_account_of_another_game_is_told_to_log_out(self):
        other = GameAccount.create_account(self.other_game, "Dora", PASSWORD)
        _invite, token = self.invite()
        self.log_in_game_account(other)
        page = self.client.get(follow_url(token))
        self.assertContains(page, "Log out to accept this invite")
        self.client.post(follow_url(token))
        self.assertFalse(self.members().filter(user=other.user).exists())
        # This game's own game account is a member already.
        self.log_in(self.account.user)
        response = self.client.get(follow_url(token))
        self.assertRedirects(response, "/g/nordlicht/", fetch_redirect_response=False)

    def test_a_removed_game_account_of_this_game_is_told_it_cant_rejoin(self):
        _invite, token = self.invite()
        self.members().filter(user=self.account.user).delete()
        self.log_in_game_account(self.account)
        page = self.client.get(follow_url(token))
        self.assertContains(
            page, "Your game account is no longer a member of Nordlicht"
        )
        self.assertNotContains(page, "a game account of another game")
        self.client.post(follow_url(token))
        self.assertFalse(self.members().filter(user=self.account.user).exists())

    def log_in_game_account(self, account):
        self.client.force_login(account.user, backend=GAME_BACKEND)

    def test_the_last_use_goes_to_one_follower(self):
        invite, token = self.invite(max_uses=1)
        first, second = make_user("first"), make_user("second")
        join(invite.pk, first)
        with self.assertRaises(InviteGone):
            join(invite.pk, second)
        # The page was shown while it still worked; the join comes too late.
        self.log_in(second)
        response = self.client.post(follow_url(token))
        self.assertContains(response, "This invite no longer works", status_code=404)
        invite.refresh_from_db()
        self.assertEqual(invite.uses, 1)
        self.assertFalse(self.members().filter(user=second).exists())

    def test_in_german(self):
        _invite, token = self.invite()
        response = self.client.get(follow_url(token), HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(response, "Spielkonto anlegen")
        response = self.client.get(follow_url("x" * 43), HTTP_ACCEPT_LANGUAGE="de")
        self.assertContains(
            response, "Diese Einladung gilt nicht mehr", status_code=404
        )


class TwoPlayersJoinTests(InviteTestCase):
    """End to end: the GM invites, one player logs in, another creates a
    game account, and both play."""

    def test_two_players_join(self):
        bert = make_user("bert")
        bert.set_password(PASSWORD)
        bert.save()
        self.log_in(self.gm)
        token = self.create_through_page(max_uses="2")
        self.client.logout()

        # Bert has an account of the instance: log in, come back, join.
        page = self.client.get(follow_url(token))
        login = re.search(
            r'href="(/accounts/login/\?next=[^"]+)"', page.content.decode()
        )[1]
        response = self.client.post(
            login.replace("&amp;", "&"), {"username": "bert", "password": PASSWORD}
        )
        self.assertRedirects(response, follow_url(token), fetch_redirect_response=False)
        self.assertContains(self.client.get(follow_url(token)), "Join Nordlicht")
        response = self.client.post(follow_url(token), follow=True)
        self.assertRedirects(response, "/g/nordlicht/")
        self.assertContains(response, "You joined Nordlicht.")
        self.assertContains(response, self.table.name)
        self.client.post("/accounts/logout/")

        # Cara gets a game account.
        response = self.client.post(
            follow_url(token),
            {"username": "Cara", "password1": PASSWORD, "password2": PASSWORD},
            follow=True,
        )
        self.assertRedirects(response, "/g/nordlicht/")
        self.assertContains(response, self.table.name)
        cara = GameAccount.objects.get(username="Cara").user
        # Both play: the host gives them the player's role at the table.
        from taflor_server.host import get_host

        host = get_host()
        self.assertEqual(host.role_for(self.table, bert), "player")
        self.assertEqual(host.role_for(self.table, cara), "player")
        self.assertEqual(
            self.client.get(reverse("table:detail", args=[self.table.pk])).status_code,
            200,
        )
        self.client.post("/accounts/logout/")

        # The link is used up.
        self.assertContains(
            self.client.get(follow_url(token)), "no longer works", status_code=404
        )
        self.log_in(self.gm)
        self.assertContains(self.client.get("/g/nordlicht/"), "Cara")
        self.assertContains(self.client.get("/g/nordlicht/"), "bert")


class InviteTermsTests(SimpleTestCase):
    """The sentence with the invite's end has one full stop, also where the time ends on one."""

    def terms(self, lang, end, role="player"):
        class Stub:
            expires_at = end

        Stub.role = role

        with translation.override(lang), timezone.override("UTC"):
            text = render_to_string(
                "taflor_standalone/invite_terms.html", {"invite": Stub()}
            )
        return " ".join(text.split())

    def test_the_terms_in_each_language_with_its_date_format(self):
        afternoon = datetime(2026, 12, 15, 16, 58, tzinfo=UTC)
        self.assertEqual(
            self.terms("en", afternoon),
            "Who follows it joins as a player. It works until 15/12/2026 16:58.",
        )
        self.assertTrue(
            self.terms("en", afternoon, role="viewer").startswith(
                "Who follows it joins as a viewer."
            )
        )
        self.assertTrue(
            self.terms("de", afternoon, role="viewer").startswith(
                "Über den Link tritt man als Zuschauer bei."
            )
        )
        self.assertTrue(
            self.terms("de", afternoon).endswith("Er gilt bis 15.12.2026 16:58.")
        )

    def test_the_filter_keeps_an_ellipsis_and_other_endings(self):
        self.assertEqual(one_full_stop("until 4 p.m.."), "until 4 p.m.")
        self.assertEqual(one_full_stop("until 4 p.m..\n"), "until 4 p.m.\n")
        self.assertEqual(one_full_stop("and so on..."), "and so on...")
        self.assertEqual(one_full_stop("until 16:58."), "until 16:58.")
        self.assertEqual(one_full_stop(""), "")
