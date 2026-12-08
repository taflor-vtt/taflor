"""The standalone host's models (SPEC §4.1, §4.5, §2.1): constraints, the
synthesized user name of game accounts, invite digests and instance settings."""

import hashlib
import os
from contextlib import contextmanager
from datetime import timedelta
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from taflor_server.models import Game
from taflor_server.standalone.models import (
    GameAccount,
    InstanceSetting,
    Invite,
    Membership,
    game_account_user_name,
    instance_setting,
    instance_setting_env,
    instance_setting_locked,
    invite_digest,
)

User = get_user_model()


class AppTests(TestCase):
    def test_own_label_apart_from_the_core(self):
        config = apps.get_app_config("taflor_standalone")
        self.assertEqual(config.name, "taflor_server.standalone")
        self.assertEqual(
            {model.__name__ for model in config.get_models()},
            {
                "Membership",
                "Invite",
                "GameAccount",
                "InstanceSetting",
                "UserSession",
                "ExternalIdentity",
            },
        )
        # The core's models don't point at them: a host without the app
        # (only "taflor_server" installed) loses nothing.
        for model in apps.get_app_config("table").get_models():
            for field in model._meta.get_fields():
                related = getattr(field, "related_model", None)
                if related is not None and not field.auto_created:
                    self.assertNotEqual(
                        related._meta.app_label, "taflor_standalone", (model, field)
                    )


class StandaloneTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.game = Game.objects.create(key="nordlicht", name="Nordlicht")
        cls.other_game = Game.objects.create(key="suedwind", name="Südwind")
        cls.gm = User.objects.create_user("gm", password="gm-password-1")
        cls.player = User.objects.create_user("player", password="player-password-1")

    @contextmanager
    def refused(self):
        """The database refuses the write (in its own transaction, so the test
        goes on)."""
        with self.assertRaises(IntegrityError), transaction.atomic():
            yield


class MembershipTests(StandaloneTestCase):
    def test_one_membership_per_user_and_game(self):
        Membership.objects.create(game=self.game, user=self.gm, role="gm")
        Membership.objects.create(game=self.other_game, user=self.gm, role="player")
        Membership.objects.create(game=self.game, user=self.player)
        self.assertEqual(
            Membership.objects.get(game=self.game, user=self.player).role, "player"
        )
        with self.refused():
            Membership.objects.create(game=self.game, user=self.gm, role="viewer")

    def test_only_known_roles(self):
        with self.refused():
            Membership.objects.create(game=self.game, user=self.gm, role="admin")
        with self.assertRaises(ValidationError):
            Membership(game=self.game, user=self.gm, role="denied").full_clean()

    def test_a_deleted_game_or_user_takes_its_memberships(self):
        Membership.objects.create(game=self.game, user=self.player)
        self.player.delete()
        self.assertFalse(Membership.objects.exists())


class InviteTests(StandaloneTestCase):
    def test_only_the_digest_of_a_random_token_is_stored(self):
        invite, token = Invite.create(self.game, created_by=self.gm)
        # 32 random bytes, URL-safe base64 without padding.
        self.assertEqual(len(token), 43)
        self.assertRegex(token, r"^[A-Za-z0-9_-]{43}$")
        self.assertEqual(
            invite.token_digest, hashlib.sha256(token.encode()).hexdigest()
        )
        self.assertEqual(invite.token_digest, invite_digest(token))
        # The token is in no column.
        row = Invite.objects.filter(pk=invite.pk).values().get()
        self.assertNotIn(token, [str(value) for value in row.values()])
        self.assertEqual((invite.role, invite.uses), ("player", 0))
        # A second invite gets another token.
        other, other_token = Invite.create(self.game, role="viewer")
        self.assertNotEqual(token, other_token)
        self.assertEqual(other.role, "viewer")

    def test_found_by_its_token_only(self):
        invite, token = Invite.create(self.game)
        self.assertEqual(Invite.objects.for_token(token), invite)
        for wrong in (
            token[:-1],
            token + "x",
            invite.token_digest,
            "",
            None,
            42,
        ):
            with self.subTest(wrong=wrong):
                self.assertIsNone(Invite.objects.for_token(wrong))

    def test_usable_until_revoked_expired_or_used_up(self):
        now = timezone.now()
        invite, _token = Invite.create(self.game)
        self.assertTrue(invite.usable(now))

        invite.expires_at = now + timedelta(minutes=1)
        self.assertTrue(invite.usable(now))
        invite.expires_at = now
        self.assertFalse(invite.usable(now))
        invite.expires_at = None

        invite.max_uses, invite.uses = 2, 1
        self.assertTrue(invite.usable(now))
        invite.uses = 2
        self.assertFalse(invite.usable(now))
        invite.max_uses, invite.uses = None, 500
        self.assertTrue(invite.usable(now))

        invite.revoked_at = now
        self.assertFalse(invite.usable(now))

    def test_constraints(self):
        invite, _token = Invite.create(self.game, max_uses=1)
        # Never more uses than allowed, never a limit of 0.
        with self.refused():
            Invite.objects.filter(pk=invite.pk).update(uses=2)
        with self.refused():
            Invite.objects.filter(pk=invite.pk).update(max_uses=0)
        # A role an invite can't give.
        with self.refused():
            Invite.objects.filter(pk=invite.pk).update(role="gm")
        # The digest is SHA-256 hex, so a token can't be stored by mistake.
        with self.refused():
            Invite.objects.filter(pk=invite.pk).update(token_digest="x" * 43)
        # Digests are unique.
        with self.refused():
            Invite.objects.create(game=self.game, token_digest=invite.token_digest)


class GameAccountTests(StandaloneTestCase):
    def test_the_synthesized_user(self):
        account = GameAccount.create_account(
            self.game, "Anna", "a-long-password-1", created_by=self.gm
        )
        user = account.user
        self.assertEqual(user.username, f"ga+{self.game.pk}+Anna")
        self.assertEqual(user.username, game_account_user_name(self.game.pk, "Anna"))
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertTrue(user.check_password("a-long-password-1"))
        self.assertEqual(user.game_account, account)
        self.assertEqual(account.created_by, self.gm)
        # Valid for Django too: the synthesized name passes its validators.
        user.full_clean()

    def test_unique_per_game_case_ignored(self):
        GameAccount.create_account(self.game, "anna", "a-long-password-1")
        for taken in ("anna", "Anna", "ANNA"):
            with self.subTest(taken=taken), self.assertRaises(ValidationError):
                GameAccount.create_account(self.game, taken, "a-long-password-1")
        # Another game may have its own Anna.
        GameAccount.create_account(self.other_game, "Anna", "a-long-password-1")
        self.assertEqual(GameAccount.objects.filter(username__iexact="anna").count(), 2)
        self.assertEqual(User.objects.filter(username__startswith="ga+").count(), 2)
        # The database holds the rule too.
        with self.refused():
            GameAccount.objects.create(
                user=User.objects.create_user("x"), game=self.game, username="ANNA"
            )

    def test_names_are_normalized_like_django_usernames(self):
        # NFKC: the long s is an s, the ligature two letters. So "ſam" is
        # "sam", which the game has, whatever case or order.
        sam = GameAccount.create_account(self.game, "sam", "a-long-password-1")
        for look_alike in ("ſam", "SAM", "ſAM"):
            with self.subTest(look_alike=look_alike):
                with self.assertRaises(ValidationError):
                    GameAccount.create_account(
                        self.game, look_alike, "a-long-password-1"
                    )
                # The lookup finds exactly the account the constraint keeps.
                self.assertEqual(GameAccount.objects.of(self.game, look_alike), sam)
        first = GameAccount.create_account(self.other_game, "ſam", "a-long-password-1")
        self.assertEqual(first.username, "sam")
        self.assertEqual(first.user.username, f"ga+{self.other_game.pk}+sam")
        self.assertEqual(GameAccount.objects.of(self.other_game, "sam"), first)
        fia = GameAccount.create_account(self.game, "ﬁa", "a-long-password-1")
        self.assertEqual(fia.username, "fia")
        self.assertEqual(GameAccount.objects.of(self.game, "FIA"), fia)
        self.assertIsNone(GameAccount.objects.of(self.game, None))
        self.assertEqual(GameAccount.objects.count(), 3)

    def test_the_lookup_folds_with_lower_like_the_constraint(self):
        # The two lower-case sigmas: UPPER makes both "ΣAM", LOWER keeps them
        # apart. The constraint allows both, so the lookup must not mix them
        # up (``__iexact`` compares UPPER and would).
        sigma = GameAccount.create_account(self.game, "σam", "a-long-password-1")
        final = GameAccount.create_account(self.game, "ςam", "a-long-password-1")
        self.assertEqual(GameAccount.objects.of(self.game, "σam"), sigma)
        self.assertEqual(GameAccount.objects.of(self.game, "ςam"), final)
        self.assertEqual(GameAccount.objects.of(self.game, "ΣAM"), sigma)

    def test_a_taken_synthesized_name_is_a_validation_error(self):
        # An instance account an admin named like a game account.
        User.objects.create_user(f"ga+{self.game.pk}+bob")
        with self.assertRaises(ValidationError) as caught:
            GameAccount.create_account(self.game, "bob", "a-long-password-1")
        self.assertIn("username", caught.exception.message_dict)
        self.assertFalse(GameAccount.objects.exists())

        # Taken between the checks and the insert: the database refuses, and
        # that is a ValidationError too, with nothing left behind.
        GameAccount.create_account(self.game, "anna", "a-long-password-1")
        users = User.objects.count()
        with (
            mock.patch.object(GameAccount, "full_clean"),
            self.assertRaises(ValidationError),
        ):
            GameAccount.create_account(self.game, "ANNA", "a-long-password-1")
        self.assertEqual(User.objects.count(), users)
        self.assertEqual(GameAccount.objects.count(), 1)

    def test_found_by_game_and_name(self):
        account = GameAccount.create_account(self.game, "Anna", "a-long-password-1")
        self.assertEqual(GameAccount.objects.of(self.game, "anna"), account)
        self.assertIsNone(GameAccount.objects.of(self.other_game, "Anna"))
        self.assertIsNone(GameAccount.objects.of(self.game, "Bert"))

    def test_username_rules(self):
        longest = "a" * 64
        account = GameAccount.create_account(self.game, longest, "a-long-password-1")
        self.assertLessEqual(len(account.user.username), 150)
        for name in ("Jörg.d@+-_", "x"):
            with self.subTest(name=name):
                GameAccount.create_account(self.game, name, "a-long-password-1")
        for bad in ("a" * 65, "", "two words", "semi;colon", "slash/", "tab\t"):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                GameAccount.create_account(self.game, bad, "a-long-password-1")
        # Nothing was created for the refused names.
        self.assertEqual(GameAccount.objects.count(), 3)
        self.assertEqual(User.objects.filter(username__startswith="ga+").count(), 3)
        with self.refused():
            GameAccount.objects.create(
                user=User.objects.create_user("y"), game=self.game, username=""
            )

    def test_a_deleted_user_or_game_takes_the_account(self):
        account = GameAccount.create_account(self.game, "Anna", "a-long-password-1")
        account.user.delete()
        self.assertFalse(GameAccount.objects.exists())
        GameAccount.create_account(self.game, "Bert", "a-long-password-1")
        self.game.delete()
        self.assertFalse(GameAccount.objects.exists())


class InstanceSettingTests(TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in list(os.environ):
            if key.startswith("TAFLOR_"):
                del os.environ[key]

    def test_env_then_database_then_default(self):
        self.assertEqual(instance_setting("instance.name", "Taflor"), "Taflor")
        self.assertIsNone(instance_setting("instance.name"))

        InstanceSetting.objects.create(key="instance.name", value="Nordlicht")
        InstanceSetting.objects.create(key="auth.methods", value=["password"])
        self.assertEqual(instance_setting("instance.name", "Taflor"), "Nordlicht")
        self.assertEqual(instance_setting("auth.methods"), ["password"])
        self.assertFalse(instance_setting_locked("instance.name"))

        # Env wins: JSON where it parses, else the text.
        self.assertEqual(instance_setting_env("instance.name"), "TAFLOR_INSTANCE_NAME")
        os.environ["TAFLOR_INSTANCE_NAME"] = "Südwind"
        os.environ["TAFLOR_AUTH_METHODS"] = '["password", "game-account"]'
        self.assertEqual(instance_setting("instance.name"), "Südwind")
        self.assertEqual(instance_setting("auth.methods"), ["password", "game-account"])
        self.assertTrue(instance_setting_locked("instance.name"))

        # An empty variable sets nothing.
        os.environ["TAFLOR_INSTANCE_NAME"] = ""
        self.assertEqual(instance_setting("instance.name"), "Nordlicht")
        self.assertFalse(instance_setting_locked("instance.name"))

    def test_env_by_the_keys_type(self):
        # Text stays text, a list is JSON or comma-separated.
        os.environ["TAFLOR_INSTANCE_NAME"] = "2026"
        self.assertEqual(instance_setting("instance.name"), "2026")
        os.environ["TAFLOR_AUTH_METHODS"] = "password, game-account"
        self.assertEqual(instance_setting("auth.methods"), ["password", "game-account"])
        with self.assertLogs("taflor_server.standalone.operator", "WARNING"):
            os.environ["TAFLOR_AUTH_METHODS"] = '["password", 3]'
            self.assertIsNone(instance_setting("auth.methods"))
            self.assertFalse(instance_setting_locked("auth.methods"))

    def test_only_known_keys_read_env(self):
        # TAFLOR_PLUGIN_BUNDLES is a setting of the process, no instance setting.
        os.environ["TAFLOR_PLUGIN_BUNDLES"] = "off"
        os.environ["TAFLOR_SETUP_COMPLETED_AT"] = "2026-12-06"
        self.assertEqual(instance_setting("plugin.bundles", "auto"), "auto")
        self.assertIsNone(instance_setting("setup.completed_at"))
        self.assertFalse(instance_setting_locked("setup.completed_at"))

    def test_a_stored_null_is_a_value(self):
        InstanceSetting.objects.create(key="setup.completed_at", value=None)
        self.assertIsNone(instance_setting("setup.completed_at", "default"))

    def test_keys_are_dotted(self):
        InstanceSetting.objects.create(key="setup.completed_at", value="2026-12-06")
        for bad in ("name", "Instance.name", "instance.", ".name", "instance name.x"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    InstanceSetting(key=bad, value=1).full_clean()
                with transaction.atomic(), self.assertRaises(IntegrityError):
                    InstanceSetting.objects.create(key=bad, value=1)
