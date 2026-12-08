"""The server and the protocol package (taflor-protocol, SPEC §6.10) agree."""

import re
from pathlib import Path

import taflor_protocol
from django.test import SimpleTestCase

import taflor_server
from taflor_server import capabilities, combat, host, protocol, uploads


class ProtocolPackageTests(SimpleTestCase):
    def test_same_release(self):
        # server/pyproject.toml pins taflor-protocol to the product version.
        self.assertEqual(taflor_protocol.__version__, taflor_server.__version__)

    def test_same_wire_protocol(self):
        self.assertEqual(taflor_protocol.PROTOCOL_VERSION, protocol.PROTOCOL_VERSION)

    def test_capabilities_come_from_the_catalogue(self):
        self.assertEqual(set(host.CAPABILITIES), set(taflor_protocol.capabilities()))

    def test_schemas_validate(self):
        # The runtime extra brings jsonschema: the server can validate messages.
        check = taflor_protocol.validator("protocol/v3/client-message.json")
        self.assertTrue(check.is_valid({"type": "ping", "x": 10, "y": 20}))
        self.assertFalse(check.is_valid({"type": "no.such"}))

    def test_error_codes_are_the_protocols(self):
        # SPEC §6.3: the server's codes are the list in error.json.
        listed = taflor_protocol.schema("protocol/v3/error.json")["properties"]["code"]
        self.assertEqual(protocol.ERROR_CODES, set(listed["examples"]))
        self.assertIn(capabilities.MISSING, protocol.ERROR_CODES)
        self.assertIn(combat.MANUAL, protocol.ERROR_CODES)
        self.assertIn(uploads.UPLOAD_INVALID, protocol.ERROR_CODES)
        self.assertIn(uploads.UPLOAD_TOO_LARGE, protocol.ERROR_CODES)

    def test_every_refusal_names_a_known_code(self):
        # A code written out where a refusal is raised or sent, instead of a
        # constant, is still one of the list, or a plugin's x.<id>.<reason>
        # (the test extension's command refusals).
        package = Path(taflor_server.__file__).parent
        pattern = re.compile(r"""\bcode=["']([^"']+)["']""")
        plugin_code = taflor_protocol.schema("common/v1.json")["$defs"]["errorCode"][
            "pattern"
        ]
        for path in package.rglob("*.py"):
            if "tests" in path.parts:
                continue
            for code in pattern.findall(path.read_text()):
                with self.subTest(path=path.name, code=code):
                    if code.startswith("x."):
                        self.assertRegex(code, plugin_code)
                    else:
                        self.assertIn(code, protocol.ERROR_CODES)
