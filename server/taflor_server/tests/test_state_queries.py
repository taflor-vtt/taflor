"""The cost of a table's state and broadcasts does not grow with its objects
(PhaseSix SW15b, G30).

A cold websocket state reads every object's controllers in one prefetch
(``TableObject.objects.for_state``), for the GM and for players. One
object's broadcast reads its controllers once for both shapes, and a
host's ``sync_source`` once for all its tokens
(``TableObject.controller_ids_of``), without keeping them on the objects.
"""

from django.core.cache import cache
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from taflor_server import api, combat, protocol, shaping
from taflor_server.host import ROLE_GM, ROLE_PLAYER
from taflor_server.models import TableObject
from taflor_server.testing.fixtures import make_object, make_table
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import fresh_host

CONTROLLERS = "table_tableobject_controlled_by"


def heads(queries, before):
    """What the queries read, against those of ``before``: short enough
    for a failure message that crosses processes."""
    from collections import Counter

    now = Counter(q["sql"][:70] for q in queries)
    then = Counter(q["sql"][:70] for q in before)
    return dict(now - then), dict(then - now)


def controller_queries(captured):
    return [q["sql"] for q in captured if CONTROLLERS in q["sql"]]


class StateQueriesTest(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.host = fresh_host()
        fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        self.table, self.game = fixture.table, fixture.game
        self.gm, self.ann = fixture["gm"], fixture["ann"]
        make_object(
            self.table,
            kind=TableObject.KIND_MAP,
            layer=TableObject.LAYER_MAP,
            width=4096,
            height=4096,
            data={"grid": {"enabled": True, "size": 64}, "fog": {"enabled": True}},
        )
        self.foe = self.host.provider.add(self.game, "foe", "Wolf")
        self.count = 0

    def add_objects(self, n):
        """``n`` more of each: a hero Ann owns and controls, a wolf in combat
        with meta, a note and GM info."""
        wolves = []
        for _ in range(n):
            self.count += 1
            hero = self.host.provider.add(
                self.game,
                "character",
                f"Hero {self.count}",
                owner_user_ids=(self.ann.pk,),
            )
            make_object(
                self.table,
                kind=TableObject.KIND_TOKEN,
                source=hero,
                controlled_by=[self.ann],
                x=self.count * 64,
                width=64,
                height=64,
            )
            wolf = make_object(
                self.table,
                kind=TableObject.KIND_TOKEN,
                source=self.foe,
                controlled_by=[self.gm],
                x=self.count * 64,
                y=640,
                width=64,
                height=64,
            )
            self.host.set_meta(wolf, everyone={"tier": 2}, gm={"notes": "hungry"})
            wolves.append(wolf)
            make_object(self.table, kind=TableObject.KIND_NOTE, data={"text": "*hi*"})
            make_object(
                self.table, kind=TableObject.KIND_GMINFO, data={"text": "secret"}
            )
        combat.join(self.table, wolves)

    def state_queries(self, user):
        """The queries of a cold state for ``user``, and its objects."""
        cache.clear()
        with CaptureQueriesContext(connection) as captured:
            socket = self.sockets.open(self.table, user)
            connected, _code = socket.connect()
            state = socket.receive_json_from()
        self.assertTrue(connected)
        self.assertEqual(state["type"], "state")
        # Gone before the next one connects, so its arrival makes no open
        # socket check its membership again (MEMBERSHIP_CHECK_SECONDS).
        socket.disconnect()
        return captured.captured_queries, state["objects"]

    def test_a_cold_state_costs_the_same_for_1_and_for_200_objects(self):
        self.add_objects(1)
        few = {user: self.state_queries(user) for user in (self.gm, self.ann)}
        self.add_objects(199)
        for user in (self.gm, self.ann):
            with self.subTest(user=user.username):
                queries, objects = self.state_queries(user)
                self.assertEqual(
                    len(queries), len(few[user][0]), heads(queries, few[user][0])
                )
                self.assertEqual(len(controller_queries(queries)), 1)
                self.assertGreater(len(objects), len(few[user][1]))
                heroes = [
                    o
                    for o in objects
                    if o["kind"] == TableObject.KIND_TOKEN and o["owner"]
                ]
                self.assertEqual(len(heroes), 200)
                self.assertTrue(
                    all(o["controlled_by"] == [self.ann.pk] for o in heroes)
                )

    def test_one_broadcast_reads_the_controllers_once_for_both_shapes(self):
        self.add_objects(1)
        wolf = TableObject.objects.get(table=self.table, source=self.foe.as_dict())
        with CaptureQueriesContext(connection) as captured:
            protocol.broadcast_upserted(wolf)
        self.assertEqual(len(controller_queries(captured.captured_queries)), 1)

    def test_a_source_sync_reads_the_controllers_once_for_all_its_tokens(self):
        self.add_objects(20)
        with CaptureQueriesContext(connection) as captured, self.sockets.broadcasts():
            changed = api.sync_source(self.foe, {"health": {"value": 3, "max": 5}})
        self.assertEqual(len(changed), 20)
        self.assertEqual(len(controller_queries(captured.captured_queries)), 1)

    def test_nothing_is_kept_on_the_objects_a_broadcast_shaped(self):
        self.add_objects(1)
        wolf = TableObject.objects.get(table=self.table, source=self.foe.as_dict())
        protocol.broadcast_upserted(wolf)
        with self.sockets.broadcasts():
            (token,) = api.sync_source(self.foe, {"health": {"value": 2, "max": 5}})
        # A host changes the controllers through another instance: the ones
        # it holds read the new ones, as before.
        api.update_object(self.table, wolf.pk, {"controlled_by": [self.ann.pk]})
        self.assertEqual(wolf.controller_ids(), [self.ann.pk])
        self.assertEqual(token.controller_ids(), [self.ann.pk])


class MetaPerRoleTest(TableSocketTestMixin, TestCase):
    """The host's ``extend_object`` is asked for the role being shaped only,
    and each role's answer has its own cache key (``shaping.meta_key``)."""

    def setUp(self):
        super().setUp()
        self.host = fresh_host()
        fixture = make_table(seats={"gm": ROLE_GM, "ann": ROLE_PLAYER})
        self.table, self.game = fixture.table, fixture.game
        self.gm, self.ann = fixture["gm"], fixture["ann"]
        foe = self.host.provider.add(self.game, "foe", "Wolf")
        self.wolves = [
            make_object(self.table, kind=TableObject.KIND_TOKEN, source=foe, x=i * 64)
            for i in range(5)
        ]
        for wolf in self.wolves:
            self.host.set_meta(wolf, everyone={"tier": 2}, gm={"notes": "hungry"})

    def cold_state(self, user):
        cache.clear()
        self.host.calls.clear()
        socket = self.join(user)
        socket.disconnect()
        return self.host.calls["extend_object"]

    def test_a_cold_state_asks_once_per_object_for_its_role(self):
        self.assertEqual(self.cold_state(self.ann), 5)
        self.assertEqual(self.cold_state(self.gm), 5)

    def test_the_other_role_asks_for_its_own_and_both_are_kept(self):
        self.cold_state(self.ann)
        self.host.calls.clear()
        self.join(self.gm).disconnect()
        self.assertEqual(self.host.calls["extend_object"], 5)
        self.host.calls.clear()
        self.join(self.ann).disconnect()
        self.join(self.gm).disconnect()
        self.assertEqual(self.host.calls["extend_object"], 0)

    def test_object_changed_forgets_both_roles(self):
        wolf = self.wolves[0]
        shaper = shaping.Shaper(self.table)
        self.assertEqual(shaper.meta(wolf, False), {"fake": {"tier": 2}})
        self.assertEqual(
            shaper.meta(wolf, True), {"fake": {"tier": 2, "notes": "hungry"}}
        )
        self.assertTrue(all(cache.get(key) for key in shaping.meta_keys(wolf.pk)))
        # The host's answer changes without telling the cache, then it says so.
        self.host.meta[wolf.pk] = ({"tier": 3}, {"notes": "fed"})
        self.assertEqual(shaper.meta(wolf, False), {"fake": {"tier": 2}})
        with self.captureOnCommitCallbacks(execute=True), self.sockets.broadcasts():
            api.object_changed(wolf)
        fresh = shaping.Shaper(self.table)
        self.assertEqual(fresh.meta(wolf, False), {"fake": {"tier": 3}})
        self.assertEqual(fresh.meta(wolf, True), {"fake": {"tier": 3, "notes": "fed"}})

    def test_shape_objects_reads_unprefetched_controllers_in_one_query(self):
        for wolf in self.wolves:
            wolf.controlled_by.set([self.ann])
        objects = list(TableObject.objects.filter(table=self.table))
        with CaptureQueriesContext(connection) as captured:
            shapes = api.shape_objects(self.table, objects, True)
        self.assertEqual(len(controller_queries(captured.captured_queries)), 1)
        self.assertTrue(
            all(shape["controlled_by"] == [self.ann.pk] for shape in shapes)
        )
        # Prefetched by for_state: its own query, no second one.
        with CaptureQueriesContext(connection) as captured:
            api.shape_objects(self.table, self.table.tableobject_set.for_state(), True)
        self.assertEqual(len(controller_queries(captured.captured_queries)), 1)
