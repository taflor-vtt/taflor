"""Validation of plugins to install (SPEC §10.2) and their tier (§10.4):
one refusing test per rule, and the bundled and example plugins pass."""

import hashlib
import io
import json
import os
import tempfile
import time
import unicodedata
import warnings
import zipfile
from pathlib import Path
from unittest import mock

import taflor_protocol
from django.test import SimpleTestCase
from django.utils import translation

from taflor_server import bundled, manifests
from taflor_server.installs import validate
from taflor_server.installs.tests.archives import (
    DEVICE,
    MANIFEST,
    SYMLINK,
    entry,
    plugin,
    plugin_zip,
    raw_zip,
    with_flag,
    zipped,
)
from taflor_server.installs.validate import InvalidPlugin, Limits

EXAMPLES = Path(__file__).resolve().parents[4] / "docs" / "examples" / "plugins"


def example_archive(folder):
    """The release archive of the example in ``folder``, built as taflor/plugins'
    scripts/build.py builds it: the folder as ``<id>-<version>/``, without its tests and
    hidden files."""
    manifest = json.loads((folder / "table-plugin.json").read_text(encoding="utf-8"))
    top = f"{manifest['id']}-{manifest['version']}"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zipped:
        for path in sorted(folder.rglob("*")):
            relative = path.relative_to(folder)
            parts = relative.parts
            if not path.is_file() or parts[0] == "tests":
                continue
            if any(part.startswith(".") for part in parts):
                continue
            zipped.writestr(f"{top}/{relative.as_posix()}", path.read_bytes())
    return buffer.getvalue()


CLEAN_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
    'viewBox="0 0 10 10"><defs><linearGradient id="g"/></defs>'
    '<rect width="10" height="10" fill="url(#g)"/><use href="#g"/>'
    '<image href="data:image/png;base64,AAAA"/></svg>'
)


class Refusals(SimpleTestCase):
    def assert_refused(self, call, *fragments):
        with self.assertRaises(InvalidPlugin) as caught:
            call()
        text = "\n".join(caught.exception.errors)
        for fragment in fragments:
            self.assertIn(fragment, text)
        return caught.exception.errors

    def refused_zip(self, data, *fragments, limits=None):
        return self.assert_refused(
            lambda: validate.read_zip(data, limits or Limits()), *fragments
        )

    def refused_check(self, files, *fragments, **options):
        return self.assert_refused(lambda: validate.check(files, **options), *fragments)


class ArchiveTests(Refusals):
    def test_a_valid_archive(self):
        files = validate.read_zip(zipped(plugin({"data/moss.svg": CLEAN_SVG})))
        self.assertEqual(sorted(files), ["data/moss.svg", MANIFEST])

    def test_no_zip(self):
        self.refused_zip(b"PK\x03\x04 not really", "no zip file")

    def test_too_large_packed(self):
        data = zipped(plugin())
        self.refused_zip(
            data,
            "more than the 100 bytes allowed",
            limits=Limits(max_archive_bytes=100),
        )
        self.assertEqual(Limits.of(2).max_archive_bytes, 2 * 1024 * 1024)

    def test_too_large_unpacked(self):
        data = zipped(
            plugin({"a.bin": b"x" * 3000, "b.bin": b"y" * 3000}),
            compression=zipfile.ZIP_STORED,
        )
        self.refused_zip(data, "unpacks to 6", limits=Limits(max_unpacked_bytes=5000))

    def test_too_many_entries(self):
        data = raw_zip(*(entry(f"f{index}.json", b"{}") for index in range(2001)))
        self.refused_zip(data, "2001 entries, more than the 2000 allowed")

    def test_a_zip_bomb_by_ratio(self):
        data = zipped(plugin({"bomb.bin": bytes(5 * 1024 * 1024)}))
        self.assertLess(len(data), 50_000)
        self.refused_zip(data, "bomb.bin: unpacks", "more than the 100 allowed")

    def test_an_entry_larger_than_it_declares(self):
        data = bytearray(
            zipped(plugin({"a.json": "[1, 2, 3]"}), compression=zipfile.ZIP_STORED)
        )
        # Shrink the declared size of a.json in its central directory record.
        central = data.rfind(b"PK\x01\x02", 0, data.rfind(b"a.json"))
        size_at = central + 24
        size = int.from_bytes(data[size_at : size_at + 4], "little")
        data[size_at : size_at + 4] = (size - 2).to_bytes(4, "little")
        self.refused_zip(bytes(data), "a.json")

    def test_encrypted_and_other_compressions(self):
        data = with_flag(
            plugin_zip({}, entry("secret.json", b"{}")), "secret.json", 0x1
        )
        self.refused_zip(data, "secret.json: an encrypted entry")
        self.refused_zip(
            plugin_zip({}, entry("small.json", b"{}", compression=zipfile.ZIP_LZMA)),
            "compression other than stored or deflate",
        )


class PathTests(Refusals):
    def test_traversal(self):
        self.refused_zip(
            plugin_zip({}, entry("../evil.json", b"{}")), "'..' in the path"
        )
        self.refused_zip(
            plugin_zip({}, entry("data/../../evil.json", b"{}")), "'..' in the path"
        )

    def test_absolute_paths_and_drive_letters(self):
        self.refused_zip(
            plugin_zip({}, entry("/etc/evil.json", b"{}")), "an absolute path"
        )
        self.refused_zip(plugin_zip({}, entry("C:/evil.json", b"{}")), "a drive letter")

    def test_backslashes_and_control_characters(self):
        self.refused_zip(plugin_zip({}, entry("data\\evil.json", b"{}")), "a backslash")
        self.refused_zip(
            plugin_zip({}, entry("data/ev\x01il.json", b"{}")), "control character"
        )
        self.refused_zip(plugin_zip({}, entry("data/./a.json", b"{}")), "'.' part")
        self.refused_zip(
            plugin_zip({}, entry("data//a.json", b"{}")), "empty or '.' part"
        )

    def test_a_symlink_entry(self):
        self.refused_zip(
            plugin_zip({}, entry("data/link.json", b"/etc/passwd", mode=SYMLINK)),
            "a symlink",
        )

    def test_a_device_entry(self):
        self.refused_zip(
            plugin_zip({}, entry("data/tty.json", mode=DEVICE)), "a device"
        )

    def test_duplicates(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            data = plugin_zip({}, entry("a.json", b"{}"), entry("a.json", b"[]"))
        self.refused_zip(data, "a.json: in the archive 2 times")

    def test_duplicates_after_nfc(self):
        composed = unicodedata.normalize("NFC", "café.json")
        decomposed = unicodedata.normalize("NFD", "café.json")
        self.assertNotEqual(composed, decomposed)
        data = plugin_zip({}, entry(composed, b"{}"), entry(decomposed, b"[]"))
        self.refused_zip(data, "café.json: in the archive 2 times")
        files = validate.read_zip(plugin_zip({}, entry(decomposed, b"{}")))
        self.assertIn(composed, files)

    def test_case_collisions(self):
        data = plugin_zip({}, entry("Foo.svg", CLEAN_SVG), entry("foo.svg", CLEAN_SVG))
        self.refused_zip(data, "differ only in case: Foo.svg, foo.svg")
        data = plugin_zip(
            {}, entry("Img/a.svg", CLEAN_SVG), entry("img/b.svg", CLEAN_SVG)
        )
        self.refused_zip(data, "differ only in case: Img, img")

    def test_a_file_and_a_folder_of_one_name(self):
        data = plugin_zip({}, entry("data", b"x"), entry("data/a.json", b"{}"))
        self.refused_zip(data, "data: both a file and a folder")

    def test_one_top_folder_is_stripped(self):
        files = validate.read_zip(zipped(plugin({"a.json": {}}), top="moss-1.0.0"))
        self.assertEqual(sorted(files), ["a.json", MANIFEST])
        # Two top folders stay as they are: then there is no manifest at the root.
        data = raw_zip(
            entry("one/table-plugin.json", b"{}"), entry("two/a.json", b"{}")
        )
        files = validate.read_zip(data)
        self.refused_check(files, "no table-plugin.json at the plugin's root")

    def test_dotfiles_are_left_out(self):
        files = validate.read_zip(
            plugin_zip(
                {},
                entry(".gitignore", b"*"),
                entry(".github/ci.yml", b"x"),
                entry("a/.DS_Store", b"x"),
            )
        )
        self.assertEqual(sorted(files), [MANIFEST])


class FolderTests(Refusals):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.root))
        self.folder = self.root / "moss"
        (self.folder / "data").mkdir(parents=True)
        for path, content in plugin({"data/a.json": {}}).items():
            (self.folder / path).write_bytes(content)

    def test_a_folder(self):
        files = validate.read_folder(self.folder)
        self.assertEqual(sorted(files), ["data/a.json", MANIFEST])
        checked = validate.check(files, folder_name="moss")
        self.assertEqual(checked.sha256, validate.tree_sha256(files))
        self.assertFalse(checked.verified)

    def test_symlinks_hardlinks_and_devices(self):
        (self.folder / "data" / "link.json").symlink_to(self.folder / "data" / "a.json")
        os.link(self.folder / "data" / "a.json", self.root / "outside.json")
        os.mkfifo(self.folder / "data" / "pipe.json")
        self.assert_refused(
            lambda: validate.read_folder(self.folder),
            "data/link.json: a symlink",
            "data/a.json: a hardlink",
            "data/pipe.json: a device or other special file",
        )

    def test_a_linked_folder_is_refused(self):
        link = self.root / "linked"
        link.symlink_to(self.folder)
        self.assert_refused(lambda: validate.read_folder(link), "is no folder")

    def test_limits(self):
        self.assert_refused(
            lambda: validate.read_folder(self.folder, Limits(max_entries=2)),
            "more than the 2 entries",
        )
        self.assert_refused(
            lambda: validate.read_folder(self.folder, Limits(max_unpacked_bytes=10)),
            "holds more than 10 bytes",
        )

    def test_the_id_is_the_folders_name(self):
        files = validate.read_folder(self.folder)
        self.refused_check(
            files, "'moss' is not the folder's name 'lichen'", folder_name="lichen"
        )


class FileTypeTests(Refusals):
    def test_python_is_refused(self):
        self.refused_check(
            plugin({"hook.py": "import os"}), "hook.py: Python files are refused"
        )

    def test_unknown_types_are_refused(self):
        self.refused_check(
            plugin({"tool.exe": b"MZ", "LICENSE": "MIT"}),
            "tool.exe: no file type",
            "LICENSE: no file type",
        )

    def test_html_outside_frames(self):
        self.refused_check(
            plugin({"page.html": "<p>"}),
            "page.html: an html file outside the frames directory",
        )

    def test_css_makes_a_skin(self):
        checked = validate.check(plugin({"look.css": "a{}"}))
        self.assertEqual(checked.tier, "skin")

    def test_code_outside_frames_makes_a_module(self):
        checked = validate.check(plugin({"stray.js": "export {}"}))
        self.assertEqual(checked.tier, "module")
        self.refused_check(
            plugin({"stray.js": "export {}"}),
            "this instance doesn't allow module plugins (tier T3)",
            allow_tiers=("content", "skin", "iframe"),
        )

    def test_a_frame_page_makes_an_iframe_plugin(self):
        files = plugin(
            {
                "frames/sheet.html": "<p>",
                "frames/sheet.js": "1",
                "frames/sheet.css": "a{}",
            },
            kind="client",
            api="^1.0",
            frames="frames/",
            sheets=[{"kind": "character", "url": "frames/sheet.html?ref={ref}"}],
        )
        self.assertEqual(validate.check(files).tier, "iframe")
        files["frames/sheet.js.map"] = b"{}"
        self.refused_check(
            files,
            "frames/sheet.js.map: no file type a iframe plugin may have in its frames directory",
        )

    def test_maps_only_for_modules(self):
        self.refused_check(
            plugin({"a.map": "{}"}), "a.map: no file type a content plugin may have"
        )
        files = plugin(
            {"main.js": "export default {}", "main.js.map": "{}"},
            kind="client",
            api="^1.0",
            entry="main.js",
        )
        self.assertEqual(validate.check(files).tier, "module")


class TierTests(SimpleTestCase):
    def test_the_highest_rule_wins(self):
        def tier(files=None, **fields):
            data = plugin(files, **fields)
            return validate.tier_of(validate._manifest(data), data)

        self.assertEqual(tier({"a.json": {}}), "content")
        self.assertEqual(tier({"a.css": ""}), "skin")
        self.assertEqual(tier({}, kind="skin", styles=["a.css"]), "skin")
        self.assertEqual(
            tier({"frames/a.png": b""}, kind="client", api="^1.0", frames="frames/"),
            "iframe",
        )
        self.assertEqual(
            tier(
                {"a.css": "", "frames/x.html": "", "b.mjs": ""},
                kind="client",
                api="^1.0",
                frames="frames",
            ),
            "module",
        )
        self.assertEqual(tier({}, kind="client", api="^1.0", entry="main.js"), "module")


class ManifestTests(Refusals):
    def test_only_table_plugin_json(self):
        files = {"plugin.json": plugin()[MANIFEST]}
        self.refused_check(files, "no table-plugin.json")

    def test_not_json(self):
        self.refused_check({MANIFEST: b"{nope"}, "table-plugin.json is no JSON")

    def test_schema_errors(self):
        self.refused_check(plugin(colour="green"), "unknown field 'colour'")
        code = {"kind": "client", "api": "^1.0", "entry": "main.js"}
        validate.check(
            plugin({"main.js": ""}, **code, contributes={"tokenFrames": ["porthole"]})
        )
        # check_manifest names the field, though its oneOf picks the object branch to explain.
        self.refused_check(
            plugin(
                {"main.js": ""},
                **code,
                contributes={"tokenFrames": ["porthole", "Bad.Name"]},
            ),
            "contributes.tokenFrames in table-plugin.json",
        )
        self.refused_check(plugin(id="core"), "reserved for the core")

    def test_api_and_protocol_supported(self):
        self.refused_check(
            plugin({"main.js": ""}, kind="client", api="^2.0", entry="main.js"),
            "doesn't take this server's plugin API 1.2.0",
        )
        self.refused_check(
            plugin({"main.js": ""}, kind="client", api="~>1.0", entry="main.js"),
            "api in table-plugin.json",
        )
        self.refused_check(plugin(protocol=[1, 2]), "lacks this server's protocol 3")

    def test_build_metadata_is_refused(self):
        self.refused_check(plugin(version="1.0.0+b"), "'1.0.0+b' has build metadata")

    def test_requirement_ranges_must_parse(self):
        self.refused_check(
            plugin(requires=[{"id": "dice", "version": "~>1.0"}]),
            "requires[0].version in table-plugin.json: '~>1.0' is no version range",
        )

    def test_named_files_must_exist_with_their_type(self):
        files = plugin(
            {"look.txt": "a{}", "frames/page.html": "<p>"},
            kind="client",
            api="^1.0",
            entry="missing.js",
            styles=["look.txt"],
            frames="frames/",
            labels={"en": "i18n/en.json"},
        )
        self.refused_check(
            files,
            "entry in table-plugin.json: 'missing.js' is no file of the plugin",
            "styles[0] in table-plugin.json: 'look.txt' is no css file",
            "labels.en in table-plugin.json: 'i18n/en.json' is no file of the plugin",
        )

    def test_one_sheet_per_kind(self):
        """The table registers one sheet per kind and refuses the plugin over a
        second one, so the install says it first."""

        def system(*sheets):
            return plugin(
                {"frames/a.html": "", "frames/b.html": ""},
                kind="system",
                api="^1.0",
                frames="frames/",
                sheets=[{"kind": kind, "url": url} for kind, url in sheets],
            )

        actor, item = ("actor", "frames/a.html"), ("item", "frames/a.html")
        self.assertEqual(validate.check(system(actor, item)).kind, "system")
        self.refused_check(
            system(actor, item, ("actor", "frames/b.html")),
            "sheets[2].kind in table-plugin.json: 'actor' has a sheet already "
            "(sheets[0])",
        )
        # The same page twice is no better.
        self.refused_check(system(actor, actor), "sheets[1].kind")

    def test_sheets_need_frames(self):
        sheet = [{"kind": "character", "url": "sheet.html"}]
        self.refused_check(
            plugin({"sheet.js": ""}, kind="client", api="^1.0", sheets=sheet),
            "sheets need a frames directory",
        )
        self.refused_check(
            plugin(
                {"frames/a.html": "", "sheet.html": ""},
                kind="client",
                api="^1.0",
                frames="frames/",
                sheets=sheet,
            ),
            "sheets[0].url in table-plugin.json: 'sheet.html' must be inside the frames directory",
        )

    def test_one_reading_of_frames(self):
        """``frames_prefix`` is the reading validation and serving share."""
        for value in ("frames", "frames/", "./frames/.", "frames/./", "/frames//"):
            with self.subTest(value=value):
                self.assertEqual(validate.frames_prefix({"frames": value}), "frames/")
        self.assertEqual(validate.frames_prefix({"frames": "ui/frames/"}), "ui/frames/")
        for value in (
            "",
            ".",
            "./",
            "/",
            "..",
            "../frames",
            "frames ",
            " frames",
            "a /b",
        ):
            with self.subTest(value=value):
                self.assertIsNone(validate.frames_prefix({"frames": value}))
        self.assertIsNone(validate.frames_prefix({}))

    def test_frames_spelled_differently_is_the_same_directory(self):
        files = {"frames/sheet.html": "<p>", "frames/sheet.js": "1"}
        sheets = [{"kind": "character", "url": "frames/sheet.html"}]
        for value in ("frames/./", "./frames/."):
            with self.subTest(value=value):
                checked = validate.check(
                    plugin(
                        files, kind="client", api="^1.0", frames=value, sheets=sheets
                    )
                )
                self.assertEqual(checked.tier, "iframe")

    def test_frames_with_a_space_is_refused(self):
        self.refused_check(
            plugin(
                {"frames/sheet.html": "<p>", "frames/sheet.js": "1"},
                kind="client",
                api="^1.0",
                frames="frames ",
                sheets=[{"kind": "character", "url": "frames/sheet.html"}],
            ),
            "sheets need a frames directory",
        )

    def test_csp_needs_its_tier(self):
        # A skin with csp: the schema refuses it already.
        self.refused_check(
            plugin(
                {"a.css": ""}, kind="skin", csp={"img-src": ["https://img.example"]}
            ),
            "csp",
        )
        frame_plugin = {
            "files": {"frames/sheet.html": "<p>"},
            "kind": "client",
            "api": "^1.0",
            "frames": "frames/",
            "sheets": [{"kind": "character", "url": "frames/sheet.html"}],
        }
        files = plugin(
            frame_plugin["files"],
            **{k: v for k, v in frame_plugin.items() if k != "files"},
            csp={"frame-src": ["https://sheets.example"]},
        )
        self.assertEqual(validate.check(files).tier, "iframe")
        files = plugin(
            frame_plugin["files"],
            **{k: v for k, v in frame_plugin.items() if k != "files"},
            csp={"connect-src": ["https://api.example"]},
        )
        self.refused_check(files, "are for T3 only")

    def test_the_csp_check_by_computed_tier(self):
        # The schema can't see the files: a manifest it accepts still needs the tier.
        problems = validate._csp_problems(
            {"csp": {"img-src": ["https://x.example"]}}, "skin"
        )
        self.assertEqual(
            problems,
            [
                "csp in table-plugin.json: a skin plugin (tier T1) may name no CSP origins"
            ],
        )


class NewlineTests(Refusals):
    def test_an_id_or_version_ending_in_a_newline(self):
        # Python's '$' matches before a final newline: a look-alike record and a
        # folder whose name ends in one (review N073).
        for field, value in (("id", "moss\n"), ("version", "1.0.0\n")):
            with self.subTest(field):
                self.refused_check(
                    plugin(**{field: value}), f"{field} in table-plugin.json"
                )


class DataTests(Refusals):
    def test_a_long_stylesheet_is_refused_fast(self):
        # Backtracking on '.css?' repeated held the server for minutes (review).
        skin = {"dusk": {"label": "Dusk", "stylesheet": "a" + ".css?" * 40000 + " "}}
        started = time.perf_counter()
        self.refused_check(
            plugin(
                {"skins.json": skin},
                kind="skin",
                contributes={"skins": {"data": "skins.json"}},
            ),
            "dusk.stylesheet in the skins data 'skins.json'",
        )
        self.assertLess(time.perf_counter() - started, 2)

    def test_a_stylesheet_is_a_file_of_the_plugin(self):
        # In a data file the loader takes only a path inside the plugin, and an
        # install leaves out dot folders.
        for stylesheet in (
            "https://cdn.example/skin.css",
            "skin.css?v=1",
            "/skin.css",
            "../skin.css",
            ".hidden/skin.css",
            "a//skin.css",
            "x" * 497 + ".css",
        ):
            with self.subTest(stylesheet[:40]):
                skin = {"dusk": {"label": "Dusk", "stylesheet": stylesheet}}
                self.refused_check(
                    plugin(
                        {"skins.json": skin},
                        kind="skin",
                        contributes={"skins": {"data": "skins.json"}},
                    ),
                    "dusk.stylesheet in the skins data 'skins.json'",
                )

    def test_numbers_json_parse_refuses(self):
        for text in (
            '{"steps": {"spacing": NaN}}',
            '{"steps": {"spacing": Infinity}}',
            '{"steps": {"spacing": 1e400}}',
            '{"steps": {"spacing": 1%s}}' % ("0" * 400),
        ):
            with self.subTest(text[:40]):
                self.refused_check(
                    plugin(
                        {"trails.json": text},
                        contributes={"trails": {"data": "trails.json"}},
                    ),
                    "the trails data 'trails.json': no JSON",
                )
        self.refused_check(plugin({"notes.json": "[-Infinity]"}), "notes.json: no JSON")
        self.assertEqual(
            validate.read_json(b'{"a": 1e308, "b": -2, "c": 0.5}'),
            {"a": 1e308, "b": -2, "c": 0.5},
        )

    def test_contributed_data(self):
        self.refused_check(
            plugin({"inks.json": [1]}, contributes={"noteInks": {"data": "inks.json"}}),
            "the noteInks data 'inks.json': no JSON object",
        )
        self.refused_check(
            plugin(
                {"inks.json": {"Blue Ink": {}}},
                contributes={"noteInks": {"data": "inks.json"}},
            ),
            "['Blue Ink'] are no short names",
        )
        self.refused_check(
            plugin(
                {"inks.json": {"blue": {}, "red": {}}},
                contributes={"noteInks": {"names": ["blue"], "data": "inks.json"}},
            ),
            "names ['red'] it doesn't declare",
        )

    def test_every_data_registry_has_a_schema(self):
        schemas = sorted(
            path.stem for path in taflor_protocol.schema_dir().glob("content/v1/*.json")
        )
        self.assertEqual(schemas, sorted(manifests.DATA_REGISTRIES))

    def test_defs_match_their_registrys_schema(self):
        # One malformed def per registry; the protocol's fixtures have the rest.
        pin = {"group": "marker-position", "motion": "sway", "parts": [["mk", "M0 0Z"]]}
        cases = {
            "markerStyles": (
                {
                    "pin": pin,
                    "rune": {
                        "group": "marker-effect",
                        "drawing": ["svg", {}, [["script", {}]]],
                    },
                },
                "rune.drawing[2][0][0] in the markerStyles data 'defs.json': 'script' is not one of",
            ),
            "notePapers": (
                {"plain": {"label": "Plain", "size": "huge"}},
                "plain.size in the notePapers data 'defs.json': 'huge' is not one of",
            ),
            "noteFonts": (
                {"hand": {"label": "Hand", "family": "url(x)"}},
                "unknown field 'hand.family' in the noteFonts data 'defs.json'",
            ),
            "noteInks": (
                {"red": {}},
                "red in the noteInks data 'defs.json': 'label' is a required property",
            ),
            "clothPatterns": (
                {
                    "linen": {
                        "label": "Linen",
                        "tile": "t.svg",
                        "size": [8],
                        "detail": 8,
                    }
                },
                "linen.size in the clothPatterns data 'defs.json': [8] is too short",
            ),
            "trails": (
                {
                    "steps": {
                        "label": "Steps",
                        "spacing": 0,
                        "lifetime": 900,
                        "scatter": 0,
                    }
                },
                "steps.spacing in the trails data 'defs.json': 0 is less than or equal",
            ),
            "skins": (
                {
                    "dusk": {
                        "label": "Dusk",
                        "tokens": {"--table-accent": "red;x:url(y)"},
                    }
                },
                "dusk.tokens.--table-accent in the skins data 'defs.json': "
                "'red;x:url(y)' is not valid: A colour: '#rrggbb' or '#rrggbbaa'.",
            ),
        }
        for registry, (data, line) in cases.items():
            with self.subTest(registry):
                kind = "skin" if registry == "skins" else "content"
                self.refused_check(
                    plugin(
                        {"defs.json": data, "t.svg": CLEAN_SVG},
                        kind=kind,
                        contributes={registry: {"data": "defs.json"}},
                    ),
                    line,
                )

    def test_a_marker_style_rule_names_itself(self):
        self.refused_check(
            plugin(
                {"styles.json": {"pin": {"group": "marker-position"}}},
                contributes={"markerStyles": {"data": "styles.json"}},
            ),
            "pin in the markerStyles data 'styles.json': 'motion' is a required "
            "property (a position style needs a motion and parts)",
        )

    def test_a_long_value_is_cut_in_the_message(self):
        errors = self.refused_check(
            plugin(
                {"trails.json": {"steps": {"label": "x" * 5000, "spacing": "far"}}},
                contributes={"trails": {"data": "trails.json"}},
            ),
            "steps.spacing in the trails data 'trails.json': 'far' is not of type 'number'",
        )
        self.assertLess(max(len(line) for line in errors), 400)

    def test_a_name_ending_in_a_newline_is_no_short_name(self):
        self.refused_check(
            plugin(
                {"inks.json": {"red\n": {"label": "Red"}}},
                contributes={"noteInks": {"data": "inks.json"}},
            ),
            "['red\\n'] are no short names",
        )

    def test_schemas_must_be_json_schemas(self):
        kinds = {"crate": {"dataSchema": "crate.json"}}
        self.refused_check(
            plugin(
                {"main.js": "", "crate.json": {"type": 5}},
                kind="client",
                api="^1.0",
                entry="main.js",
                contributes={"objectKinds": kinds},
            ),
            "the dataSchema of crate 'crate.json': no JSON Schema",
        )

    def test_labels_are_flat_texts(self):
        self.refused_check(
            plugin({"en.json": {"a": {"b": "c"}}}, labels={"en": "en.json"}),
            "the en labels 'en.json': no flat JSON object of texts",
        )

    def test_every_json_file_is_json(self):
        self.refused_check(plugin({"notes.json": "{oops"}), "notes.json: no JSON")


class SvgTests(Refusals):
    def lint(self, body, root='<svg xmlns="http://www.w3.org/2000/svg">'):
        return validate.svg_problems(f"{root}{body}</svg>".encode())

    def test_a_clean_svg(self):
        self.assertEqual(validate.svg_problems(CLEAN_SVG.encode()), [])
        self.assertEqual(
            validate.check(plugin({"moss.svg": CLEAN_SVG})).tier, "content"
        )

    def test_refused_content(self):
        cases = {
            "<script>alert(1)</script>": "a <script> element",
            "<foreignObject><p/></foreignObject>": "a <foreignObject> element",
            "<style>rect{}</style>": "a <style> element",
            '<rect onload="x()"/>': "an event handler attribute onload",
            '<a href="javascript:alert(1)"/>': "a javascript: URL",
            '<a href=" jav&#x09;ascript:x"/>': "a javascript: URL",
            '<image href="https://evil.example/x.png"/>': "a reference outside the file",
            '<use href="other.svg#a"/>': "a reference outside the file",
            '<rect fill="url(https://evil.example/#a)"/>': "a reference outside the file",
            "<rect style=\"fill: url('//evil.example/a')\"/>": "a reference outside the file",
        }
        for body, problem in cases.items():
            self.assertTrue(any(problem in line for line in self.lint(body)), body)
        xlink = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
        self.assertIn(
            "reference outside the file",
            self.lint('<use xlink:href="x.svg#a"/>', xlink)[0],
        )

    def test_doctype_entities_and_instructions(self):
        bomb = b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]><svg>&a;</svg>'
        self.assertEqual(
            validate.svg_problems(bomb), ["a DOCTYPE or entity declaration"]
        )
        sheet = b'<?xml version="1.0"?><?xml-stylesheet href="https://evil.example/a.css"?><svg xmlns="http://www.w3.org/2000/svg"/>'
        self.assertIn("processing instruction", validate.svg_problems(sheet)[0])
        self.assertIn("not <svg>", validate.svg_problems(b"<html/>")[0])
        self.assertIn("no well-formed XML", validate.svg_problems(b"<svg>")[0])

    def test_an_svg_in_a_plugin_is_linted(self):
        self.refused_check(
            plugin(
                {
                    "img/bad.svg": '<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>'
                }
            ),
            "img/bad.svg: a <script> element",
        )


class HashTests(Refusals):
    def test_verified_unverified_and_refused(self):
        data = zipped(plugin())
        digest = hashlib.sha256(data).hexdigest()
        files = validate.read_zip(data)
        checked = validate.check(files, archive_sha256=digest)
        self.assertEqual((checked.sha256, checked.verified), (digest, False))
        checked = validate.check(
            files, archive_sha256=digest, expected_sha256=digest.upper()
        )
        self.assertTrue(checked.verified)
        self.refused_check(
            files,
            f"the sha256 is {digest}, not the {'0' * 64}",
            archive_sha256=digest,
            expected_sha256="0" * 64,
        )

    def test_immutability_per_namespace(self):
        files = plugin()
        digest = validate.tree_sha256(files)
        asked = []

        def installed(plugin_id, version):
            asked.append((plugin_id, version))
            return "f" * 64

        self.refused_check(
            files,
            "moss@1.0.0 is installed already with other bytes",
            installed_sha256=installed,
        )
        self.assertEqual(asked, [("moss", "1.0.0")])
        # The same bytes again, or nothing installed yet: fine.
        validate.check(files, installed_sha256=lambda *_: digest)
        validate.check(files, installed_sha256=lambda *_: None)


class ModuleTests(SimpleTestCase):
    def test_the_entry_graph_and_its_warning(self):
        modules = {
            f"lib/m{index}.js": f'import "./m{index + 1}.js";' for index in range(11)
        }
        modules["lib/m11.js"] = 'import api from "@taflor/api";\nexport default {};'
        files = plugin(
            {"main.js": 'import "./lib/m0.js";\nimport "../outside.js";', **modules},
            kind="client",
            api="^1.0",
            entry="main.js",
        )
        checked = validate.check(files)
        self.assertEqual(checked.modules[:2], ("main.js", "lib/m0.js"))
        self.assertEqual(len(checked.modules), 13)
        self.assertIn("the entry loads 13 modules, more than 10", checked.warnings[0])
        small = plugin(
            {"main.js": 'import "./a.js";', "a.js": ""},
            kind="client",
            api="^1.0",
            entry="main.js",
        )
        self.assertEqual(validate.check(small).warnings, ())


class ShippedPluginTests(SimpleTestCase):
    """Taflor's own plugins pass, with the tier their contents give."""

    KIND_TIERS = {
        "content": "content",
        "skin": "skin",
        "client": "module",
        "system": "module",
    }

    def test_every_bundled_plugin(self):
        folders = [
            folder
            for folder in sorted(bundled.PLUGINS_DIR.iterdir())
            if (folder / MANIFEST).is_file()
        ]
        self.assertGreater(len(folders), 20)
        for folder in folders:
            with self.subTest(folder.name):
                # As served: without tests/, like the packages.
                files = dict(bundled.source_files(folder))
                checked = validate.check(files, folder_name=folder.name)
                # A system plugin without code (standard: dice as data) is
                # content by its files (§10.4).
                expected = self.KIND_TIERS[checked.kind]
                if checked.kind == "system" and not checked.manifest.get("entry"):
                    expected = "content"
                self.assertEqual(checked.tier, expected)

    def test_the_host_and_fixture_plugins(self):
        # Data files of every registry kind outside the bundled set: a skin, a
        # host's cloth pattern, and the standalone characters plugin.
        root = Path(bundled.__file__).resolve().parent
        folders = [
            root / "standalone/characters/table_plugins/standalone-characters",
            root / "tests/fixtures/plugins/fixture-skin",
            root / "tests/fixtures/plugins/fixture-content",
            root / "tests/fixtures/host-plugins/host-cloth",
        ]
        for folder in folders:
            with self.subTest(folder.name):
                files = dict(bundled.source_files(folder))
                validate.check(files, folder_name=folder.name)

    def test_the_examples_as_archives(self):
        # The examples as their releases in taflor/plugins ship them, checked as an install
        # checks them.
        expected = {
            # The client half of the server extension example: code, so T3.
            "clocks": "module",
            "harbour-skin": "skin",
            "ink-cobalt": "skin",
            "lantern": "module",
            "map-places": "module",
            "pbta-moves": "module",
            # A system whose only code is its sheet page: T2. Its archive leaves its tests out,
            # which would be module code outside the frames (T3).
            "pbta-system": "iframe",
            # Patterns and their tiles only, no code: T0.
            "sea-patterns": "content",
        }
        folders = sorted(path.parent for path in EXAMPLES.glob("*/table-plugin.json"))
        self.assertEqual(sorted(folder.name for folder in folders), sorted(expected))
        for folder in folders:
            with self.subTest(folder.name):
                data = example_archive(folder)
                files = validate.read_zip(data)
                self.assertFalse([path for path in files if path.startswith("tests/")])
                checked = validate.check(
                    files, archive_sha256=hashlib.sha256(data).hexdigest()
                )
                self.assertEqual(
                    (checked.id, checked.tier), (folder.name, expected[folder.name])
                )


class LimitAndLanguageTests(Refusals):
    """review-N073: a data file's size is capped before it is parsed, and a refusal keeps
    the first ``MAX_ERRORS`` lines. M2-10: every line is in the active language."""

    def notes(self, data):
        return plugin(
            {"inks.json": data}, contributes={"noteInks": {"data": "inks.json"}}
        )

    def test_a_large_data_file_is_refused_before_it_is_parsed(self):
        big = b'{"red": {"label": "' + b"x" * validate.MAX_DATA_FILE_BYTES + b'"}}'
        with mock.patch.object(validate, "read_json", wraps=validate.read_json) as read:
            errors = self.refused_check(
                self.notes(big),
                "the noteInks data 'inks.json': ",
                "more than the 1.0 MB a data file may have",
            )
        self.assertEqual(len(errors), 1)
        self.assertNotIn(mock.call(big), read.call_args_list)

    def test_thousands_of_bad_defs_give_fifty_lines_and_a_count(self):
        errors = self.refused_check(
            self.notes({f"ink-{n}": {} for n in range(400)}), "and 350 more"
        )
        self.assertEqual(len(errors), validate.MAX_ERRORS + 1)
        self.assertEqual(errors[-1], "and 350 more")

    def test_the_lines_are_in_the_active_language(self):
        with translation.override("de"):
            self.refused_zip(
                b"PK\x03\x04 not really", "das Archiv ist keine Zip-Datei ("
            )
            self.refused_check(
                plugin({"a.py": "print()"}),
                "a.py: Python-Dateien werden abgelehnt",
            )
            self.refused_check(
                plugin(colour="red"),
                "unbekanntes Feld 'colour' in table-plugin.json",
            )
            errors = self.refused_check(self.notes({f"ink-{n}": {} for n in range(60)}))
            # JSON Schema's own words stay English inside the German frame.
            self.assertIn(
                "ink-0 in noteInks-Daten 'inks.json': 'label' is a required property",
                errors,
            )
            self.assertEqual(errors[-1], "und 10 weitere")
