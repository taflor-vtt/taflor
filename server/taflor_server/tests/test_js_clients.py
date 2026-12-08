"""Every ``.mjs`` client test below this directory, run with node.

New scripts are picked up automatically: ``test_*.mjs`` files use ``node:test`` and run
under ``node --test``, ``*_client.mjs`` scripts assert on their own and exit non-zero on
failure. Every other ``.mjs`` must be a known helper module (``HELPERS``). A failure shows
node's stderr. Without node the tests are skipped.
"""

import json
import shutil
import subprocess
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

from taflor_server import convert, host, permissions, preferences, protocol
from taflor_server.models import TableObject
from taflor_server.protocol import GMINFO_ICONS, GMINFO_SIZE, MARKER_STYLES

NODE = shutil.which("node")
TESTS = Path(__file__).parent
MODULES = sorted(TESTS.rglob("*.mjs"))
# Imported by the scripts, never run on their own.
HELPERS = {
    "js/fakes.mjs",
    "js/dom.mjs",
    "js/markers_plugin.mjs",
    "js/bundled.mjs",
    "js/fog_tiles.mjs",
}


def is_script(path):
    return path.name.startswith("test_") or path.name.endswith("_client.mjs")


# Need protocol/'s or the testkit's node packages (yaml, ajv), which scripts/check.sh's client
# unit installs (npm ci in protocol/ and testkit/): run there, not from the Django suite. The
# fixture plugins' tests use the testkit like every plugin's.
CLIENT_UNIT_ONLY = {
    "js/test_conformance_offline.mjs",
    "fixtures/plugins/fixture-base/tests/test_main.mjs",
}
SCRIPTS = [
    path
    for path in MODULES
    if is_script(path) and str(path.relative_to(TESTS)) not in CLIENT_UNIT_ONLY
]
# The texts whose note height gminfo_client.mjs prints (keep the two lists equal).
NOTE_HEIGHT_TEXTS = (
    "",
    "x\n",
    "a" * 100,
    "one\ntwo\n\nthree\n",
    "a\r\nb\u2028c" + "y" * 300,
    "line\n" * 10,
)
# Scripts whose stdout must match a server constant: name -> expected JSON value.
EXPECTED_STDOUT = {
    # The trails a user may choose: the server stores only these.
    "token_motion_client.mjs": lambda: {
        "trailStyles": sorted(preferences.TRAIL_STYLES),
        "defaultTrailStyle": preferences.DEFAULT_TRAIL_STYLE,
    },
    # What the consumer and the table's JavaScript speak, and the close code
    # for a client of another version.
    "protocol_version_client.mjs": lambda: {
        "protocolVersion": protocol.PROTOCOL_VERSION,
        "closeCode": protocol.CLOSE_PROTOCOL,
    },
    # The codes the client matches errors on, what the offline table offers
    # (the default host's capabilities) and the defaults it creates with (a
    # player's new note, measure and path; dice have their own).
    "error_codes_client.mjs": lambda: {
        "codes": sorted(protocol.ERROR_CODES),
        "offlineCapabilities": sorted(host.DEFAULT_CAPABILITIES),
        "refusals": {
            f"{kind}.{prop or ''}": str(text)
            for (kind, prop), text in permissions.REFUSALS.items()
        },
        "createDataDefaults": {
            kind: data
            for kind, data in permissions.CREATE_DEFAULTS.items()
            if kind != permissions.DIE
        },
        "tokenDefaults": protocol.CREATE_DEFAULTS[TableObject.KIND_TOKEN],
    },
    "marker_client.mjs": lambda: {
        group: list(styles) for group, styles in MARKER_STYLES.items()
    },
    "gminfo_client.mjs": lambda: {
        # The plugin's display flag follows the server's rule (D17).
        "gmOnly": TableObject(kind=TableObject.KIND_GMINFO).hidden_from_players,
        "gmOnlyKinds": [TableObject.KIND_GMINFO],
        "size": GMINFO_SIZE,
        "icons": list(GMINFO_ICONS),
        "anchorOffset": convert.ANCHOR_OFFSET,
        "maxConvert": convert.MAX_CONVERT,
        "maxText": protocol.GMINFO_MAX_TEXT,
        "maxName": TableObject._meta.get_field("name").max_length,
        "maxCoordinate": protocol.MAX_COORDINATE,
        "noteWidth": convert.NOTE_WIDTH,
        "noteHeights": list(convert.NOTE_HEIGHTS),
        "noteLineCharacters": convert.NOTE_LINE_CHARACTERS,
        "noteLineHeight": convert.NOTE_LINE_HEIGHT,
        "noteHeightOf": [convert.note_height(text) for text in NOTE_HEIGHT_TEXTS],
    },
}


@skipUnless(NODE, "node is not installed")
class JsClientTests(SimpleTestCase):
    def test_every_client_script_passes(self):
        self.assertTrue(SCRIPTS, "no .mjs client tests found")
        for script in SCRIPTS:
            name = str(script.relative_to(TESTS))
            with self.subTest(script=name):
                command = [NODE, str(script)]
                if script.name.startswith("test_"):
                    command.insert(1, "--test")
                result = subprocess.run(
                    command, capture_output=True, text=True, timeout=60
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    f"{name} failed:\n{result.stderr or result.stdout}",
                )
                if expected := EXPECTED_STDOUT.get(name):
                    self.assertEqual(json.loads(result.stdout), expected())

    def test_every_module_is_a_script_or_a_known_helper(self):
        helpers = {
            str(path.relative_to(TESTS)) for path in MODULES if not is_script(path)
        }
        self.assertEqual(
            helpers, HELPERS, "name client tests *_client.mjs or test_*.mjs"
        )
        names = {str(script.relative_to(TESTS)) for script in SCRIPTS}
        self.assertLessEqual(
            CLIENT_UNIT_ONLY, {str(path.relative_to(TESTS)) for path in MODULES}
        )
        self.assertLessEqual(set(EXPECTED_STDOUT), names)
