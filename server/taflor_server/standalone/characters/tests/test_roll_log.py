"""The standalone hosts keep their rolls in the core's log (SPEC §8.5)."""

from django.test import TestCase

from taflor_server import api, rolls
from taflor_server.standalone.characters.host import CharactersHost
from taflor_server.standalone.characters.tests.world import CharactersWorld
from taflor_server.standalone.host import StandaloneHost


class RollLogTests(CharactersWorld, TestCase):
    def test_the_standalone_hosts_keep_the_core_log(self):
        for host in (StandaloneHost(), CharactersHost()):
            with self.subTest(host=type(host).__name__):
                self.assertIs(host.roll_log(self.table), rolls.record_log())
                self.assertIs(host.roll_log(self.table), api.rolls.record_log())
                self.assertIn("rolls", host.table_capabilities(self.table))
