"""``UserPrefs`` (SPEC §5.1, OD-9): namespaced keys per user, in the instance
scope and per game."""

from django.db import IntegrityError, transaction
from django.test import TestCase

from taflor_server import dice, preferences
from taflor_server.models import UserPrefs
from taflor_server.testing.fixtures import make_game, make_user


class UserPrefsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = make_user("prefs-user")
        cls.other = make_user("prefs-other")
        cls.game = make_game(key="prefs-game")

    def test_a_game_overrides_the_instance_key_by_key(self):
        preferences.set_user_prefs(
            self.user,
            {"token-frames.frame": "token-frames:vine", "pings.style": "pings:heart"},
        )
        preferences.set_user_prefs(
            self.user, {"pings.style": "pings:bell"}, game=self.game
        )
        self.assertEqual(
            preferences.user_prefs(self.user),
            {"token-frames.frame": "token-frames:vine", "pings.style": "pings:heart"},
        )
        self.assertEqual(
            preferences.user_prefs(self.user, self.game),
            {"token-frames.frame": "token-frames:vine", "pings.style": "pings:bell"},
        )
        self.assertEqual(
            preferences.user_prefs_of([self.user.pk, self.other.pk], self.game.pk),
            {
                self.user.pk: {
                    "token-frames.frame": "token-frames:vine",
                    "pings.style": "pings:bell",
                }
            },
        )
        self.assertEqual(UserPrefs.objects.count(), 2)

    def test_none_removes_a_key_and_only_changes_count(self):
        self.assertEqual(
            preferences.set_user_prefs(self.user, {"trails.style": "sea-pack:wake"}),
            ["trails.style"],
        )
        self.assertEqual(
            preferences.set_user_prefs(self.user, {"trails.style": "sea-pack:wake"}), []
        )
        self.assertEqual(
            preferences.set_user_prefs(
                self.user, {"trails.style": None, "cursors.style": None}
            ),
            ["trails.style"],
        )
        self.assertEqual(preferences.user_prefs(self.user), {})

    def test_keys_are_namespaced_and_size_is_limited(self):
        for key in ("frame", "Token.frame", "token-frames.", "a.b", "x" * 40 + ".k", 7):
            with self.subTest(key=key):
                with self.assertRaises(preferences.PreferencesError):
                    preferences.set_user_prefs(self.user, {key: 1})
        with self.assertRaises(preferences.PreferencesError):
            preferences.set_user_prefs(self.user, ["token-frames.frame"])
        with self.assertRaises(preferences.PreferencesError):
            preferences.set_user_prefs(
                self.user, {"notes.text": "x" * preferences.MAX_VALUES_BYTES}
            )
        self.assertEqual(preferences.user_prefs(self.user), {})

    def test_anonymous_users_have_none(self):
        from django.contrib.auth.models import AnonymousUser

        for user in (None, AnonymousUser()):
            with self.subTest(user=user):
                self.assertEqual(preferences.user_prefs(user), {})

    def test_one_row_per_scope_and_values_are_an_object(self):
        UserPrefs.objects.create(user=self.user)
        UserPrefs.objects.create(user=self.user, game=self.game)
        for game in (None, self.game):
            with self.subTest(game=game):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    UserPrefs.objects.create(user=self.user, game=game)
        for values in ([], "text", 3):
            with self.subTest(values=values):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    UserPrefs.objects.create(user=self.other, values=values)

    def test_the_core_preferences_use_their_keys(self):
        preferences.save_preferences(
            self.user,
            {
                "token_frame": "token-frames:vine",
                "color": "#AABBCC",
                "trail_style": "sea-pack:wake",
            },
        )
        dice.save_preferences(
            self.user,
            {"skin": "dice-skins:dark", "effects": {"one": "dice-effects:shake"}},
        )
        dice.save_preferences(self.user, {"effects": {"six": "dice-effects:burst"}})
        self.assertEqual(
            UserPrefs.objects.get(user=self.user, game=None).values,
            {
                "token-frames.frame": "token-frames:vine",
                "core.color": "#aabbcc",
                "trails.style": "sea-pack:wake",
                "dice-skins.skin": "dice-skins:dark",
                "dice-effects.effects": {
                    "one": "dice-effects:shake",
                    "six": "dice-effects:burst",
                },
            },
        )
        # Blank is the automatic colour: no stored key.
        preferences.save_preferences(self.user, {"color": ""})
        self.assertNotIn("core.color", preferences.user_prefs(self.user))
        self.assertEqual(
            set(preferences.CORE_KEYS),
            {
                *preferences.FIELDS,
                *dice.PREFERENCE_FIELDS,
            },
        )
