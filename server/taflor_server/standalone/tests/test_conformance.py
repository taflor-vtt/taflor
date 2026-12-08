"""The conformance scenarios (SPEC §13.2) on the standalone host: seats are
memberships of the table's game, and a game that isn't public denies
everyone else. The same scenarios run on the test host in
``taflor_server.tests.test_conformance``."""

import unittest

import taflor_protocol
from django.test import TestCase, override_settings

from taflor_server.host import get_host
from taflor_server.standalone.host import StandaloneHost
from taflor_server.standalone.models import Membership
from taflor_server.testing.conformance import run_scenario
from taflor_server.testing.sockets import TableSocketTestMixin

HOST = "taflor_server.standalone.host.StandaloneHost"

SCENARIOS = {
    f"{scenario['capability']}/{scenario['scenario']}": scenario
    for _path, scenario in taflor_protocol.scenarios()
}

#: Scenarios the standalone host doesn't pass yet: ``{"capability/scenario":
#: reason}``. They run as expected failures, so one that starts passing fails
#: the suite until it is taken off this list.
KNOWN_FAILURES = {}


def seat(table, user, role):
    """Give ``user`` ``role`` at ``table``: a membership of its game."""
    Membership.objects.create(game=table.game, user=user, role=role)


@override_settings(TABLE_HOST=HOST)
class StandaloneConformanceTests(TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.assertIsInstance(get_host(), StandaloneHost)

    def play(self, name):
        run_scenario(self.sockets, SCENARIOS[name], name, seat=seat)


def _scenario_test(name):
    def test(self):
        self.play(name)

    test.__doc__ = f"{name}: {SCENARIOS[name]['title']}"
    if name in KNOWN_FAILURES:
        test = unittest.expectedFailure(test)
    return test


for _name in SCENARIOS:
    setattr(
        StandaloneConformanceTests,
        "test_" + _name.replace("/", "__").replace("-", "_"),
        _scenario_test(_name),
    )


@override_settings(TABLE_HOST=HOST)
class StandaloneFixtureTests(TableSocketTestMixin, TestCase):
    """Documents on the standalone host: the conformance system is the
    game's, and a member reads a document by their access."""

    def test_the_conformance_system_gives_docs(self):
        scenario = {
            "scenario": "probe",
            "title": "probe",
            "capability": "docs",
            "protocol": 3,
            "fixture": {
                "seats": {"gm": {"role": "gm"}, "alice": {"role": "player"}},
                "system": "conformance",
                "documents": [
                    {
                        "ref": "rook",
                        "type": "actor",
                        "subtype": "character",
                        "name": "Rook",
                        "owner": "@alice",
                    }
                ],
            },
            "steps": [
                {
                    "expect": {
                        "to": "all",
                        "message": {
                            "type": "state",
                            "capabilities": {"@contains": ["docs"]},
                        },
                    }
                },
                {
                    "send": {
                        "from": "alice",
                        "message": {"type": "doc.get", "request": "r1", "id": "@rook"},
                    }
                },
                {
                    "expect": {
                        "to": "alice",
                        "message": {"type": "doc.got", "doc": {"name": "Rook"}},
                    }
                },
            ],
        }
        run_scenario(self.sockets, scenario, seat=seat)
