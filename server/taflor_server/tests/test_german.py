"""The German catalogue (``locale/de``): the texts a German table shows, and the catalogue itself.

The first tests come back from PhaseSix's table app, where they ran against the project's
catalogue; they were dropped at the cut until taflor_server had its own (report-T5).
"""

import contextlib
import gettext
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from taflor_server.labels import table_labels
from taflor_server.models import UserPrefs
from taflor_server.permissions import REFUSALS
from taflor_server.testing.fixtures import make_user
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.test_labels import english_labels
from taflor_server.tests.utils import create_table_world

PACKAGE = Path(__file__).resolve().parent.parent
LOCALE = PACKAGE / "locale"
PO = LOCALE / "de" / "LC_MESSAGES" / "django.po"
MO = PO.with_suffix(".mo")
# What makemessages leaves out, as the catalogue was made:
# makemessages -l de --no-obsolete --ignore 'tests/*' --ignore 'testing/tests/*'
#   --ignore 'tools/*' --ignore 'static/*'
# shutil.ignore_patterns matches names, so "tests" covers testing/tests too; "locale" leaves the
# catalogue itself behind, makemessages writes a fresh one.
NOT_SCANNED = ("tests", "tools", "static", "locale")


def read_po(path):
    """The entries of a .po file as ``{key: translation}``, keyed like ``GNUTranslations``
    does: ``msgid`` or ``context\\x04msgid``, plural forms as ``(key, n)``. Fuzzy entries are
    left out, as msgfmt leaves them out of the .mo; so is the header."""
    entries = {}
    for block in path.read_text(encoding="utf-8").split("\n\n"):
        lines = block.strip().splitlines()
        if any(line.startswith("#,") and "fuzzy" in line for line in lines):
            continue
        fields, current = {}, None
        for line in lines:
            if line.startswith("#"):
                continue
            match = re.match(
                r'^(msgctxt|msgid_plural|msgid|msgstr(?:\[\d+\])?) "(.*)"$', line
            )
            if match:
                current = match[1]
                fields[current] = match[2]
            elif line.startswith('"') and current:
                fields[current] += line[1:-1]
        if not fields.get("msgid"):
            continue

        def text(value):
            return value.encode("latin-1", "backslashreplace").decode("unicode_escape")

        key = text(fields["msgid"])
        if "msgctxt" in fields:
            key = f"{text(fields['msgctxt'])}\x04{key}"
        if "msgid_plural" in fields:
            for name, value in fields.items():
                plural = re.fullmatch(r"msgstr\[(\d+)\]", name)
                if plural:
                    entries[key, int(plural[1])] = text(value)
        else:
            entries[key] = text(fields["msgstr"])
    return entries


class GermanTextTests(SimpleTestCase):
    def test_labels_are_german(self):
        with translation.override("de"):
            labels = table_labels()
        self.assertEqual(labels["table.aria"], "Spieltisch")
        self.assertEqual(labels["status.open"], "Verbunden")
        self.assertEqual(labels["map.title"], "Kampfkarte")
        self.assertEqual(labels["diceLog.roll"], "Wurf")
        self.assertEqual(labels["initiative.roll"], "Würfeln")
        self.assertEqual(labels["marker.style.light"], "Licht")
        self.assertEqual(labels["dice.skin.light"], "Hell")
        self.assertEqual(
            labels["upload.unsupported"], "Nicht unterstützter Dateityp: {type}"
        )

    def test_every_label_has_a_german_translation(self):
        english = english_labels()
        with translation.override("de"):
            labels = table_labels()
        same = {key for key, text in labels.items() if text == english[key]}
        # Words that are the same in German.
        self.assertEqual(
            same,
            {
                "status.offline",
                "media.pause",
                "media.seek",
                "inspector.name",
                "combat.initiative",
                "dice.skin.obsidian",
                "dice.skin.bronze",
                "dice.skin.jade",
                "dice.skin.frost",
                "dice.skin.molten",
                "note.style.tablet",
                "perm.prop.text",
                "perm.ping",
                "looks.ping",
                "frame.neon",
                "dice.skin.amethyst",
                "cursor.title",
                "dice.skin.cloisonne",
                "dice.skin.kintsugi",
                "ping.style.portal",
                "imageFrame.neon",
                "imageFrame.frost",
                "imageFrame.vignette",
                "presence.ms",
                "fog.style.frost",
                "marker.group.position",
                "marker.style.banner",
                "marker.style.frost",
                "marker.style.portal",
                "gminfo.fieldText",
                "gminfo.icon.info",
                "gminfo.icon.person",
                # "Name" and "Text" are German words too.
                "upload.name",
                # "{label} in {library}": only names.
                "upload.keepAsIn",
                "note.labelTitle",
                "add.label",
                # German says "Token" too (das Token, die Tokens).
                "selection.tokens",
                "layer.tokens",
                "tokens.open",
                "perm.tokens",
                # A library's own word for an entry, times how many objects it adds.
                "library.kindCount",
            },
        )

    def test_refusals_read_naturally_in_german(self):
        with translation.override("de"):
            self.assertEqual(
                str(REFUSALS["note", "style"]),
                "Spieler dürfen den Stil einer Notiz nicht ändern.",
            )
            self.assertEqual(
                str(REFUSALS["paths:path", "markers"]),
                "Spieler dürfen die Anfangs- und Endmarkierung eines Pfads nicht "
                "ändern.",
            )


class GermanDicePreferencesTests(TestCase):
    def test_errors_are_translated(self):
        self.client.force_login(make_user("roller"))
        with translation.override("de"):
            response = self.client.post(
                reverse("table:dice_prefs"),
                json.dumps({"skin": "plutonium"}),
                content_type="application/json",
                headers={"accept-language": "de"},
            )
            self.assertEqual(str(UserPrefs._meta.verbose_name), "Benutzereinstellungen")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json(),
            {"error": "Unbekanntes Würfeldesign.", "code": "payload.invalid"},
        )


class GermanSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)

    def test_combat_errors_are_translated(self):
        socket = self.join(self.gm, language=b"de")
        socket.send_json_to({"type": "combat.next"})
        error = socket.receive_json_from()
        self.assertEqual(error["type"], "error")
        self.assertEqual(error["message"], "Es läuft kein Kampf")


class CatalogueTests(SimpleTestCase):
    def test_every_message_is_translated(self):
        entries = read_po(PO)
        self.assertGreater(len(entries), 1000)
        untranslated = sorted(str(key) for key, text in entries.items() if not text)
        self.assertEqual(untranslated, [])
        fuzzy = PO.read_text(encoding="utf-8").count("#, fuzzy")
        self.assertEqual(fuzzy, 0, "fuzzy entries are left out of the .mo")

    def test_the_compiled_catalogue_matches_its_source(self):
        """django.mo is committed (the wheel ships it, nothing compiles it at install):
        it has to be ``msgfmt django.po`` of the current .po."""
        with MO.open("rb") as file:
            compiled = gettext.GNUTranslations(file)._catalog
        compiled = {key: text for key, text in compiled.items() if key != ""}
        self.assertEqual(compiled, read_po(PO), "run msgfmt -o django.mo django.po")

    def test_the_catalogue_has_the_messages_of_the_code(self):
        """makemessages over a copy of the package finds the catalogue's messages: none
        missing, none left over from strings the code no longer has."""
        if not shutil.which("xgettext"):
            # CI installs gettext (.forgejo/workflows/ci.yml), so there the check must run.
            if os.environ.get("CI"):
                self.fail(
                    "makemessages needs GNU gettext (xgettext), and CI must have it"
                )
            self.skipTest("makemessages needs GNU gettext (xgettext)")
        ignore = shutil.ignore_patterns("__pycache__", *NOT_SCANNED)
        with tempfile.TemporaryDirectory() as directory:
            copy = Path(directory) / "taflor_server"
            shutil.copytree(PACKAGE, copy, ignore=ignore)
            (copy / "locale").mkdir()
            with contextlib.chdir(copy):
                call_command(
                    "makemessages", locale=["de"], no_obsolete=True, verbosity=0
                )
            found = read_po_ids(copy / "locale" / "de" / "LC_MESSAGES" / "django.po")
        catalogue = read_po_ids(PO)
        hint = "run makemessages -l de --no-obsolete in server/taflor_server"
        self.assertEqual(sorted(found - catalogue, key=str), [], f"missing: {hint}")
        self.assertEqual(sorted(catalogue - found, key=str), [], f"stale: {hint}")


def read_po_ids(path):
    """The message keys of a .po file, translated or not (``read_po`` keys, plurals once)."""
    ids = set()
    for block in path.read_text(encoding="utf-8").split("\n\n"):
        fields, current = {}, None
        for line in block.splitlines():
            match = re.match(r'^(msgctxt|msgid) "(.*)"$', line)
            if match:
                current = match[1]
                fields[current] = match[2]
            elif line.startswith('"') and current:
                fields[current] += line[1:-1]
            else:
                current = None
        if fields.get("msgid"):
            ids.add((fields.get("msgctxt"), fields["msgid"]))
    return ids
