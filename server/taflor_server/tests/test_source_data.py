"""A source's initial ``data`` is built only when a token is created or
copied (``TokenSourceProvider.initial_data``, since 0.7.1), never for a
table's state, and the record cache lives ``TABLE_SOURCE_CACHE_SECONDS``.

A host whose ``SourceRecord.data`` reads its database (a character's skills
and gear) paid for it on every cold ``resolve``: a 217-object table's state
took over 900 queries. With ``initial_data`` that cost moves to creation."""

from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings

from taflor_server import api, shaping
from taflor_server.models import TableObject
from taflor_server.protocol import ProtocolError
from taflor_server.testing.fixtures import make_object
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.tests.utils import add_source, create_table_world, has_message

SOURCES = 20
TOKENS_PER_SOURCE = 10


class LazySourceDataTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        create_table_world(self)
        provider = self.host.provider
        self.refs = [
            add_source(
                self,
                "foe",
                f"Ghoul {index}",
                data={"health": [5, 5], "notes": f"costly {index}"},
                mirrored_keys=("health",),
            )
            for index in range(SOURCES)
        ]
        # The provider builds its data only in initial_data, and counts.
        self.built = []
        self.resolved = []
        resolve = provider.resolve

        def counted_resolve(table, ref):
            self.resolved.append(ref)
            return resolve(table, ref)

        def initial_data(table, ref):
            self.built.append(ref)
            return dict(provider.sources[ref].data)

        self.enterContext(mock.patch.object(provider, "resolve", counted_resolve))
        self.enterContext(
            mock.patch.object(provider, "initial_data", initial_data, create=True)
        )

    def test_a_cold_state_of_200_sourced_tokens_builds_no_data(self):
        for index in range(SOURCES * TOKENS_PER_SOURCE):
            make_object(
                self.table,
                kind=TableObject.KIND_TOKEN,
                source=self.refs[index % SOURCES].as_dict(),
                x=index * 10,
            )
        cache.clear()
        self.resolved.clear()
        socket = self.join(self.gm)
        self.assertEqual(self.built, [])
        # One resolve per source, not per token.
        self.assertEqual(set(self.resolved), set(self.refs))
        self.assertEqual(len(self.resolved), SOURCES)
        # The player's state too, and a second GM from the cache: no resolve.
        self.join(self.player)
        self.resolved.clear()
        self.join(self.gm)
        self.assertEqual((self.built, self.resolved), ([], []))
        socket.disconnect()

    def test_creating_a_token_builds_its_data_once(self):
        gm = self.join(self.gm)
        gm.send_json_to(
            {
                "type": "object.create",
                "kind": "token",
                "x": 0,
                "y": 0,
                "source": self.refs[0].as_dict(),
                "request": "c1",
            }
        )
        receive_until(gm, has_message("object.upserted"))
        token = TableObject.objects.get(kind=TableObject.KIND_TOKEN)
        self.assertEqual(token.data, {"health": [5, 5], "notes": "costly 0"})
        self.assertEqual(self.built, [self.refs[0]])
        # A copy takes the source's mirrored keys as they are now.
        self.host.provider.sources[self.refs[0]].data["health"] = [2, 5]
        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(token.pk)],
                "x": 100,
                "y": 0,
                "request": "d1",
            }
        )
        receive_until(gm, has_message("object.duplicated"))
        copy = TableObject.objects.exclude(pk=token.pk).get(kind=TableObject.KIND_TOKEN)
        self.assertEqual(copy.data, {"health": [2, 5], "notes": "costly 0"})
        self.assertEqual(self.built, [self.refs[0], self.refs[0]])

    def test_a_source_gone_since_its_record_was_cached_is_refused_cleanly(self):
        token = make_object(
            self.table, kind=TableObject.KIND_TOKEN, source=self.refs[0].as_dict()
        )
        gm = self.join(self.gm)
        # The host deleted the source; the record is still in the cache.
        del self.host.provider.sources[self.refs[0]]
        gm.send_json_to(
            {
                "type": "object.duplicate",
                "ids": [str(token.pk)],
                "x": 100,
                "y": 0,
                "request": "d1",
            }
        )
        (error,) = [
            m for m in receive_until(gm, has_message("error")) if m["type"] == "error"
        ]
        self.assertEqual(
            (error["code"], error["message"], error["request"]),
            ("payload.invalid", "unknown token source", "d1"),
        )
        self.assertEqual(TableObject.objects.count(), 1)
        # The socket stays open.
        gm.send_json_to({"type": "presence.ping"})
        self.assertNotEqual(gm.receive_output()["type"], "websocket.close")
        with self.assertRaises(ProtocolError) as refused:
            api.create_object(
                self.table,
                None,
                api.KIND_TOKEN,
                {"x": 0, "y": 0, "source": self.refs[0].as_dict()},
            )
        self.assertEqual(str(refused.exception), "unknown token source")

    def test_the_api_creates_with_initial_data_too(self):
        with self.captureOnCommitCallbacks(execute=True):
            token = api.create_object(
                self.table,
                None,
                api.KIND_TOKEN,
                {"x": 0, "y": 0, "source": self.refs[3].as_dict()},
            )
        self.assertEqual(token.data["notes"], "costly 3")
        self.assertEqual(self.built, [self.refs[3]])


class RecordDataTests(TestCase):
    """A provider without ``initial_data`` works as before: the record's
    ``data`` seeds a new token."""

    def setUp(self):
        create_table_world(self)

    def test_without_the_hook_the_records_data_seeds_the_token(self):
        ref = add_source(
            self,
            "foe",
            "Wolf",
            data={"health": [7, 7], "notes": "not mirrored"},
            mirrored_keys=("health",),
        )
        self.assertFalse(hasattr(self.host.provider, "initial_data"))
        with self.captureOnCommitCallbacks(execute=True):
            token = api.create_object(
                self.table,
                None,
                api.KIND_TOKEN,
                {"x": 0, "y": 0, "source": ref.as_dict()},
            )
        # FakeProvider's record carries the mirrored keys only.
        self.assertEqual(token.data, {"health": [7, 7]})


class CacheSecondsTests(TestCase):
    def setUp(self):
        create_table_world(self)
        self.ref = add_source(self, "foe", "Wolf")

    def timeouts(self):
        cache.clear()
        with mock.patch.object(shaping.cache, "set", wraps=shaping.cache.set) as put:
            shaping.Shaper(self.table).record(self.ref)
            shaping.Shaper(self.table).policies()
        return {call.args[2] for call in put.call_args_list}

    def test_the_record_cache_lives_the_setting_300_seconds_by_default(self):
        self.assertEqual(self.timeouts(), {300})
        with override_settings(TABLE_SOURCE_CACHE_SECONDS=45):
            self.assertEqual(self.timeouts(), {45})
