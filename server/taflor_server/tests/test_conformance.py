"""The conformance scenarios (SPEC §13.2, protocol/conformance/v3) against
the real server, one test each, and the runner's own matcher."""

import unittest

import taflor_protocol
from django.test import SimpleTestCase, TestCase

from taflor_server.testing.conformance import (
    ScenarioError,
    match,
    run_scenario,
    substitute,
)
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import fresh_host

#: Scenarios this server doesn't pass yet: ``{"capability/scenario": reason}``.
#: They run as expected failures, so one that starts passing fails the suite
#: until it is taken off this list.
KNOWN_FAILURES = {}

SCENARIOS = {
    f"{scenario['capability']}/{scenario['scenario']}": scenario
    for _path, scenario in taflor_protocol.scenarios()
}


class ConformanceTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.host = fresh_host()

    def play(self, name):
        run_scenario(self.sockets, SCENARIOS[name], name)


def _scenario_test(name):
    def test(self):
        self.play(name)

    test.__doc__ = f"{name}: {SCENARIOS[name]['title']}"
    if name in KNOWN_FAILURES:
        test = unittest.expectedFailure(test)
    return test


for _name in SCENARIOS:
    setattr(
        ConformanceTests,
        "test_" + _name.replace("/", "__").replace("-", "_"),
        _scenario_test(_name),
    )


class RunnerTests(TableSocketTestMixin, TestCase):
    """The runner fails a scenario the server doesn't keep."""

    def setUp(self):
        super().setUp()
        self.host = fresh_host()

    def scenario(self, steps, **fixture):
        return {
            "scenario": "probe",
            "title": "probe",
            "capability": "core",
            "protocol": 3,
            "fixture": {
                "seats": {"gm": {"role": "gm"}, "alice": {"role": "player"}},
                **fixture,
            },
            "steps": steps,
        }

    def test_there_are_scenarios(self):
        self.assertGreaterEqual(len(SCENARIOS), 8)
        for name in KNOWN_FAILURES:
            self.assertIn(name, SCENARIOS)

    def test_a_missing_message_fails(self):
        steps = [
            {
                "expect": {
                    "to": "alice",
                    "message": {"type": "state", "me": {"is_gm": True}},
                }
            }
        ]
        with self.assertRaisesMessage(AssertionError, "alice got no message matching"):
            run_scenario(self.sockets, self.scenario(steps))

    def test_a_message_that_must_never_arrive_fails(self):
        objects = [{"ref": "mira", "kind": "token", "x": 0, "y": 0}]
        steps = [
            {
                "send": {
                    "from": "gm",
                    "message": {
                        "type": "object.update",
                        "id": "@mira",
                        "patch": {"x": 5},
                    },
                }
            },
            {"never": {"to": "alice", "message": {"type": "object.upserted"}}},
        ]
        with self.assertRaisesMessage(AssertionError, "must never arrive"):
            run_scenario(self.sockets, self.scenario(steps, objects=objects))

    def test_never_looks_from_the_last_send(self):
        objects = [{"ref": "mira", "kind": "token", "x": 0, "y": 0}]
        update = {"type": "object.update", "id": "@mira", "patch": {"x": 5}}
        steps = [
            {"send": {"from": "gm", "message": update}},
            {"expect": {"to": "all", "message": {"type": "object.upserted"}}},
            {"send": {"from": "gm", "message": {**update, "id": "@=nope"}}},
        ]
        # A pattern in a send is the scenario's bug.
        with self.assertRaises(ScenarioError):
            run_scenario(self.sockets, self.scenario(steps, objects=objects))
        steps[2] = {
            "send": {"from": "alice", "message": {"type": "cursor", "x": 1, "y": 1}}
        }
        steps.append({"never": {"to": "alice", "message": {"type": "object.upserted"}}})
        run_scenario(self.sockets, self.scenario(steps, objects=objects))

    def test_closes(self):
        seats = {
            "gm": {"role": "gm"},
            "old": {"role": "player", "protocol": 1},
            "nobody": {"role": "denied"},
        }
        steps = [
            # all: the seats at the table, not those closed while connecting.
            {"expect": {"to": "all", "message": {"type": "state"}}},
            {"never": {"to": ["old", "nobody"], "message": {"type": "state"}}},
            {"expectClose": {"to": "old", "code": 4426}},
            {"expectClose": {"to": "nobody", "code": 4403}},
        ]
        run_scenario(self.sockets, self.scenario(steps, seats=seats))
        for step, failure in (
            (
                {"expectClose": {"to": "old", "code": 4403}},
                "closed with 4426, not 4403",
            ),
            ({"expectClose": {"to": "gm", "code": 4426}}, "gm was not closed"),
        ):
            with (
                self.subTest(step=step),
                self.assertRaisesMessage(AssertionError, failure),
            ):
                run_scenario(self.sockets, self.scenario([step], seats=seats))

    def test_never_resolves_refs_bound_before_it(self):
        steps = [
            {
                "never": {
                    "to": "gm",
                    "message": {"type": "object.created", "id": "@clue"},
                }
            },
            {
                "send": {
                    "from": "gm",
                    "message": {
                        "type": "object.create",
                        "request": "c",
                        "kind": "note",
                        "x": 0,
                        "y": 0,
                    },
                }
            },
            {
                "expect": {
                    "to": "gm",
                    "message": {"type": "object.created", "id": "@=clue"},
                }
            },
        ]
        with self.assertRaisesMessage(ScenarioError, "@clue"):
            run_scenario(self.sockets, self.scenario(steps))

    def test_a_binding_must_not_reuse_a_seat_or_object_ref(self):
        objects = [{"ref": "mira", "kind": "token", "x": 0, "y": 0}]
        # Up front, whether a message ever comes: in an expect and in a never.
        for step in (
            {
                "expect": {
                    "to": "gm",
                    "message": {"type": "state", "me": {"user_id": "@=alice"}},
                }
            },
            {"never": {"to": "gm", "message": {"type": "x", "id": "@=mira"}}},
        ):
            with (
                self.subTest(step=step),
                self.assertRaisesMessage(
                    ScenarioError, "must not reuse a seat or object ref"
                ),
            ):
                run_scenario(self.sockets, self.scenario([step], objects=objects))

    def test_a_send_must_be_a_client_message(self):
        steps = [
            {"send": {"from": "gm", "message": {"type": "object.update", "id": 7}}}
        ]
        with self.assertRaisesMessage(ScenarioError, "no client message"):
            run_scenario(self.sockets, self.scenario(steps))


class MatcherTests(SimpleTestCase):
    refs = {"alice": 7, "mira": "m-1"}

    def matches(self, pattern, value, bound=None):
        return match(pattern, value, self.refs, bound) is not None

    def test_objects_match_partially_arrays_fully(self):
        self.assertTrue(self.matches({"a": 1}, {"a": 1, "b": 2}))
        self.assertFalse(self.matches({"a": 1, "c": 3}, {"a": 1}))
        self.assertTrue(self.matches([1, {"a": 2}], [1, {"a": 2, "b": 3}]))
        self.assertFalse(self.matches([1], [1, 2]))
        self.assertTrue(self.matches({}, {"x": 1}))

    def test_scalars(self):
        self.assertTrue(self.matches(1, 1.0))
        self.assertFalse(self.matches(1, True))
        self.assertFalse(self.matches(False, 0))
        self.assertFalse(self.matches("1", 1))
        self.assertTrue(self.matches(None, None))

    def test_specials(self):
        self.assertTrue(self.matches({"by": "@alice"}, {"by": 7}))
        self.assertFalse(self.matches({"by": "@alice"}, {"by": 8}))
        self.assertTrue(self.matches({"x": "@*"}, {"x": None}))
        self.assertFalse(self.matches({"x": "@*"}, {}))
        self.assertTrue(self.matches({"x": "@absent"}, {}))
        self.assertFalse(self.matches({"x": "@absent"}, {"x": None}))
        self.assertTrue(self.matches("@@text", "@text"))
        self.assertEqual(
            match({"id": "@=new"}, {"id": "n-9"}, self.refs), {"new": "n-9"}
        )
        self.assertTrue(self.matches("@new", "n-9", {"new": "n-9"}))
        with self.assertRaises(ScenarioError):
            self.matches("@nobody", 1)
        with self.assertRaisesMessage(ScenarioError, "@=alice"):
            self.matches({"by": "@=alice"}, {"by": 7})
        with self.assertRaises(ScenarioError):
            self.matches(["@absent"], [1])

    def test_array_operators(self):
        items = [{"id": "a"}, {"id": "m-1", "hidden": True}]
        self.assertTrue(self.matches({"@contains": [{"id": "@mira"}]}, items))
        self.assertTrue(
            self.matches({"@contains": [{"id": "@*"}, {"hidden": True}]}, items)
        )
        self.assertFalse(
            self.matches({"@contains": [{"hidden": True}, {"hidden": True}]}, items)
        )
        self.assertFalse(self.matches({"@excludes": [{"id": "@mira"}]}, items))
        self.assertTrue(
            self.matches(
                {"@contains": [{"id": "a"}], "@excludes": [{"id": "z"}]}, items
            )
        )
        self.assertFalse(self.matches({"@contains": []}, "not a list"))
        with self.assertRaises(ScenarioError):
            self.matches({"@has": []}, [])

    def test_substitute(self):
        self.assertEqual(
            substitute({"id": "@mira", "to": ["@alice"], "t": "@@x"}, self.refs, {}),
            {"id": "m-1", "to": [7], "t": "@x"},
        )
        for pattern in ("@*", "@=x", "@absent"):
            with self.subTest(pattern=pattern), self.assertRaises(ScenarioError):
                substitute({"id": pattern}, self.refs, {})


GRID = {"enabled": True, "size": 50, "offsetX": 0, "offsetY": 0}


class FixtureTests(TableSocketTestMixin, TestCase):
    """The fixture's explored fog, documents and combat, as the seats see them."""

    def setUp(self):
        super().setUp()
        self.host = fresh_host()

    def play(self, steps, **fixture):
        scenario = {
            "scenario": "probe",
            "title": "probe",
            "capability": "core",
            "protocol": 3,
            "fixture": {
                "seats": {
                    "gm": {"role": "gm"},
                    "alice": {"role": "player"},
                    "bob": {"role": "player"},
                },
                **fixture,
            },
            "steps": steps,
        }
        run_scenario(self.sockets, scenario)

    def fog_map(self, explored):
        return {
            "ref": "cave",
            "kind": "map",
            "layer": "map",
            "x": 0,
            "y": 0,
            "width": 1000,
            "height": 1000,
            "data": {"grid": GRID, "fog": {"enabled": True}},
            "explored": explored,
        }

    def test_explored_areas_decide_what_players_get(self):
        objects = [
            self.fog_map([{"x": 100, "y": 100, "radius": 200}]),
            {
                "ref": "near",
                "kind": "token",
                "x": 50,
                "y": 50,
                "width": 50,
                "height": 50,
            },
            {
                "ref": "far",
                "kind": "token",
                "x": 800,
                "y": 800,
                "width": 50,
                "height": 50,
            },
        ]
        both = [{"id": "@near"}, {"id": "@far"}]
        self.play(
            [
                {
                    "expect": {
                        "to": "gm",
                        "message": {"type": "state", "objects": {"@contains": both}},
                    }
                },
                {
                    "expect": {
                        "to": "alice",
                        "message": {
                            "type": "state",
                            "objects": {
                                "@contains": [{"id": "@near"}],
                                "@excludes": [{"id": "@far"}],
                            },
                        },
                    }
                },
            ],
            objects=objects,
        )

    def test_all_explored_hides_nothing(self):
        objects = [
            self.fog_map("all"),
            {
                "ref": "far",
                "kind": "token",
                "x": 800,
                "y": 800,
                "width": 50,
                "height": 50,
            },
        ]
        self.play(
            [
                {
                    "expect": {
                        "to": "alice",
                        "message": {
                            "type": "state",
                            "objects": {"@contains": [{"id": "@far"}]},
                        },
                    }
                }
            ],
            objects=objects,
        )

    def test_only_a_map_has_explored_fog(self):
        objects = [{"ref": "far", "kind": "token", "explored": "all"}]
        with self.assertRaisesMessage(ScenarioError, "only a map-layer object"):
            self.play(
                [{"expect": {"to": "gm", "message": {"type": "state"}}}],
                objects=objects,
            )

    def test_documents_with_their_access(self):
        documents = [
            {
                "ref": "rook",
                "type": "actor",
                "subtype": "character",
                "name": "Rook",
                "data": {"look": "scarred", "notes": "owes the guild"},
                "owner": "@alice",
                "access": {"bob": 1},
            },
            {
                "ref": "rope",
                "type": "item",
                "subtype": "gear",
                "name": "Rope",
                "parent": "@rook",
            },
        ]
        get = {"type": "doc.get", "request": "r1", "id": "@rook"}
        self.play(
            [
                {
                    "expect": {
                        "to": "all",
                        "message": {
                            "type": "state",
                            "capabilities": {"@contains": ["docs"]},
                        },
                    }
                },
                {"send": {"from": "alice", "message": get}},
                {
                    "expect": {
                        "to": "alice",
                        "message": {
                            "type": "doc.got",
                            "doc": {
                                "id": "@rook",
                                "system": "conformance",
                                "name": "Rook",
                                "data": {
                                    "health": {"value": 10, "max": 10},
                                    "look": "scarred",
                                    "notes": "owes the guild",
                                },
                            },
                        },
                    }
                },
                # A limited reader gets the look only.
                {"send": {"from": "bob", "message": get}},
                {
                    "expect": {
                        "to": "bob",
                        "message": {
                            "type": "doc.got",
                            "doc": {
                                "id": "@rook",
                                "data": {"look": "scarred", "notes": "@absent"},
                            },
                        },
                    }
                },
                # The embedded document has its parent's access.
                {
                    "send": {
                        "from": "alice",
                        "message": {**get, "request": "r2", "id": "@rope"},
                    }
                },
                {
                    "expect": {
                        "to": "alice",
                        "message": {
                            "type": "doc.got",
                            "doc": {"id": "@rope", "name": "Rope"},
                        },
                    }
                },
            ],
            system="conformance",
            documents=documents,
        )

    def test_a_document_the_store_refuses_is_the_scenarios_error(self):
        documents = [
            {
                "ref": "rook",
                "type": "actor",
                "subtype": "character",
                "name": "Rook",
                "data": {"health": 3},
            }
        ]
        with self.assertRaisesMessage(ScenarioError, "document rook"):
            self.play(
                [{"expect": {"to": "gm", "message": {"type": "state"}}}],
                system="conformance",
                documents=documents,
            )

    def test_access_goes_only_to_members_of_the_table(self):
        # A seat without a seat at the table is no member: the store refuses
        # their level, as it would refuse a real game's GM.
        documents = [
            {
                "ref": "rook",
                "type": "actor",
                "subtype": "character",
                "name": "Rook",
                "access": {"stranger": 2},
            }
        ]
        with self.assertRaisesMessage(ScenarioError, "document rook"):
            self.play(
                [{"expect": {"to": "gm", "message": {"type": "state"}}}],
                seats={"gm": {"role": "gm"}, "stranger": {"role": "denied"}},
                system="conformance",
                documents=documents,
            )

    def test_documents_need_the_system(self):
        documents = [
            {"ref": "rook", "type": "actor", "subtype": "character", "name": "Rook"}
        ]
        with self.assertRaisesMessage(ScenarioError, "system"):
            self.play(
                [{"expect": {"to": "gm", "message": {"type": "state"}}}],
                documents=documents,
            )

    def test_a_combat_in_its_order(self):
        objects = [
            {"ref": "wolf", "kind": "token", "x": 0, "y": 0},
            {"ref": "mira", "kind": "token", "x": 200, "y": 0},
            {"ref": "late", "kind": "token", "x": 400, "y": 0},
        ]
        combat = {
            "round": 2,
            "started": True,
            "active": "@mira",
            "combatants": [
                {"token": "@late"},
                {"token": "@wolf", "initiative": 12},
                {"token": "@mira", "initiative": 12},
            ],
        }
        self.play(
            [
                {
                    "expect": {
                        "to": "all",
                        "message": {
                            "type": "state",
                            "combat": {
                                "round": 2,
                                "started": True,
                                "active": "@mira",
                                # Equal initiatives in the fixture's order, unrolled last.
                                "combatants": [
                                    {"token_id": "@wolf", "initiative": 12},
                                    {"token_id": "@mira", "initiative": 12},
                                    {
                                        "token_id": "@late",
                                        "initiative": None,
                                        "rolled": False,
                                    },
                                ],
                            },
                        },
                    }
                }
            ],
            objects=objects,
            combat=combat,
        )

    def test_a_combatant_is_a_token_of_the_fixture(self):
        objects = [{"ref": "note", "kind": "note"}]
        for combat, error in (
            ({"combatants": [{"token": "@note"}]}, "is no token"),
            ({"combatants": [{"token": "@ghost"}]}, "is no fixture object"),
        ):
            with self.subTest(error), self.assertRaisesMessage(ScenarioError, error):
                self.play(
                    [{"expect": {"to": "gm", "message": {"type": "state"}}}],
                    objects=objects,
                    combat=combat,
                )
