"""The consumer's recheck looks up the session a logged-in user's socket came
with (``consumers.socket_session_key``): an ended session (a logout elsewhere,
"end all sessions" in the management UI) closes the socket with 4403 at the
next throttled recheck. Not for signed-cookie sessions, which keep nothing on
the server, nor for visitors without an account."""

from importlib import import_module
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase, override_settings

from taflor_server import api, consumers
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world

RECHECK_NOW = mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 0)
PING = {"type": "ping", "x": 0, "y": 0}


def session_of(user):
    """A stored session of ``user``, as the login writes it."""
    session = import_module(settings.SESSION_ENGINE).SessionStore()
    session["_auth_user_id"] = str(user.pk)
    session.create()
    return session


class SessionCheckTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)

    def join_with(self, user, session):
        socket = self.sockets.open(self.table, user, b"en")
        socket.scope["session"] = session
        connected, _code = socket.connect()
        self.assertTrue(connected)
        self.assertEqual(socket.receive_json_from()["type"], "state")
        return socket

    def test_an_ended_session_closes_the_socket_at_the_next_recheck(self):
        session = session_of(self.player)
        socket = self.join_with(self.player, session)
        with RECHECK_NOW:
            socket.send_json_to(PING)
            self.assertTrue(socket.receive_nothing(), "the session is there")
            session.delete()
            # Not before the recheck: throttled, nothing per message.
            with mock.patch("taflor_server.consumers.MEMBERSHIP_CHECK_SECONDS", 60):
                socket.consumer.membership_checked_at = float("inf")
                socket.send_json_to(PING)
                self.assertTrue(socket.receive_nothing())
            socket.consumer.membership_checked_at = 0
            socket.send_json_to(PING)
            self.assertEqual(
                socket.receive_json_from(),
                {
                    "type": "error",
                    "code": "role.denied",
                    "message": "your session has ended, please log in again",
                },
            )
            self.assertEqual(
                socket.receive_output(), {"type": "websocket.close", "code": 4403}
            )
            # Removed: nothing more goes through.
            socket.send_json_to(PING)
            self.assertTrue(socket.receive_nothing())

    def test_one_session_lookup_per_recheck_and_none_between(self):
        socket = self.join_with(self.gm, session_of(self.gm))
        with mock.patch.object(
            consumers, "session_exists", wraps=consumers.session_exists
        ) as looked_up:
            with RECHECK_NOW:
                socket.send_json_to(PING)
            self.assertEqual(looked_up.call_count, 1)
            for _ in range(5):
                socket.send_json_to(PING)
            self.assertEqual(looked_up.call_count, 1, "throttled")
        socket.receive_all()

    def test_another_users_ended_session_changes_nothing(self):
        mine = self.join_with(self.player, session_of(self.player))
        session_of(self.other_player).delete()
        with RECHECK_NOW:
            mine.send_json_to(PING)
            self.assertTrue(mine.receive_nothing())

    @override_settings(SESSION_ENGINE=consumers.SIGNED_COOKIE_SESSIONS)
    def test_signed_cookie_sessions_are_not_looked_up(self):
        store = import_module(consumers.SIGNED_COOKIE_SESSIONS).SessionStore()
        store["_auth_user_id"] = str(self.player.pk)
        store.save()
        socket = self.join_with(self.player, store)
        self.assertIsNone(socket.consumer.session_key)
        with (
            RECHECK_NOW,
            mock.patch.object(consumers, "session_exists") as looked_up,
        ):
            socket.send_json_to(PING)
            self.assertTrue(socket.receive_nothing())
        looked_up.assert_not_called()

    def test_anonymous_viewers_have_no_session_to_check(self):
        api.update_game(self.game, public_view=True)
        session = import_module(settings.SESSION_ENGINE).SessionStore()
        session.create()
        viewer = self.join_with(AnonymousUser(), session)
        self.assertIsNone(viewer.consumer.session_key)
        session.delete()
        with (
            RECHECK_NOW,
            mock.patch.object(consumers, "session_exists") as looked_up,
        ):
            viewer.send_json_to(PING)
        looked_up.assert_not_called()
        self.assertNotIn(
            {"type": "websocket.close", "code": 4403},
            [viewer.receive_output() for _ in range(len(viewer.output))],
        )

    def test_a_socket_without_a_session_is_rechecked_as_before(self):
        socket = self.join_with(self.player, None)
        self.assertIsNone(socket.consumer.session_key)
        with (
            RECHECK_NOW,
            mock.patch.object(consumers, "session_exists") as looked_up,
        ):
            socket.send_json_to(PING)
            self.assertTrue(socket.receive_nothing())
        looked_up.assert_not_called()
