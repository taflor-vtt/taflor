import json
import re
from pathlib import Path

from django.test import SimpleTestCase, TestCase

from taflor_server import bundled, note_markup, protocol
from taflor_server.models import TableObject
from taflor_server.note_markup import note_html
from taflor_server.protocol import ProtocolError
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import create_table_world, plugin_ids

NOTE_STYLES_JS = (
    Path(__file__).resolve().parents[1] / "static/table/js/objects/noteStyles.js"
)


def js_keys(source, name):
    """The keys of the object literal ``export const <name> = {...}``."""
    body = re.search(rf"export const {name} = \{{(.*?)\n\}};", source, re.S).group(1)
    return tuple(re.findall(r'^  "?(\w+)"?:', body, re.M))


class NoteDataTests(SimpleTestCase):
    def test_data_must_be_an_object(self):
        with self.assertRaises(ProtocolError):
            protocol.note_data(["style"])
        for patch in (
            {"style": "papyrus"},
            {"font": "comic"},
            {"size": "xxl"},
            {"style": None},
            {"ink": "gold"},
            {"ink": None},
            {"color": "red"},
            {"color": "#fff"},
            {"color": 16777215},
            {"color": "#ffeeaa; background: url(x)"},
            {"size": 3},
            {"align": "middle"},
            {"align": None},
            {"align": ["center"]},
        ):
            with self.subTest(patch=patch), self.assertRaises(ProtocolError):
                protocol.note_data(patch)

    def test_server_lists_match_the_client(self):
        source = NOTE_STYLES_JS.read_text()
        # Papers, fonts and inks: the plugins' entries in their load order (sea-pack, a
        # client plugin, before papers), as their manifests list them, then the core's
        # text label.
        plugin = bundled.PLUGINS_DIR / "papers"
        manifest = json.loads((plugin / "table-plugin.json").read_text())
        contributes = manifest["contributes"]
        for registry, file in (
            ("notePapers", "papers.json"),
            ("noteFonts", "fonts.json"),
            ("noteInks", "inks.json"),
        ):
            with self.subTest(registry=registry):
                data = json.loads((plugin / file).read_text())
                self.assertEqual(contributes[registry]["data"], file)
                self.assertEqual(tuple(data), tuple(contributes[registry]["names"]))
                for name, entry in data.items():
                    self.assertIn("label", entry, name)
        names = {
            key: tuple(f"papers:{name}" for name in value["names"])
            for key, value in contributes.items()
        }
        sea_styles = plugin_ids("sea-pack", "notePapers")
        sea_fonts = plugin_ids("sea-pack", "noteFonts")
        self.assertEqual(
            protocol.NOTE_STYLES,
            (*sea_styles, *names["notePapers"], protocol.NOTE_LABEL),
        )
        self.assertEqual(protocol.NOTE_FONTS, (*sea_fonts, *names["noteFonts"]))
        self.assertEqual(protocol.NOTE_INKS, names["noteInks"])
        # The core registers only the label; sea-pack its papers and font.
        self.assertEqual(
            re.findall(
                r'^(?:notePapers|noteFonts)\(\)\.register\("(\w+)"', source, re.M
            ),
            [],
        )
        sea_pack = bundled.PLUGINS_DIR / "sea-pack"
        sea = json.loads((sea_pack / "table-plugin.json").read_text())["contributes"]
        self.assertEqual(
            sea_styles, tuple(f"sea-pack:{name}" for name in sea["notePapers"])
        )
        self.assertEqual(
            sea_fonts, tuple(f"sea-pack:{name}" for name in sea["noteFonts"])
        )
        entry = (sea_pack / "main.js").read_text()
        for registry in ("notePapers", "noteFonts"):
            for name in sea[registry]:
                with self.subTest(registry=registry, name=name):
                    self.assertIn(f'registry.{registry}.register("{name}", ', entry)
        # Every paper's own font is one the server knows.
        papers = json.loads((plugin / "papers.json").read_text())
        for name, paper in papers.items():
            self.assertIn(paper["font"], protocol.NOTE_FONTS, name)
        self.assertEqual(js_keys(source, "NOTE_SIZES"), protocol.NOTE_SIZES)
        self.assertEqual(js_keys(source, "NOTE_ALIGNS"), protocol.NOTE_ALIGNS)
        sizes = re.findall(
            r'^  "?(\w+)"?: \{ label: "[\w.]+", px: (\d+) \}', source, re.M
        )
        self.assertEqual({size: int(px) for size, px in sizes}, protocol.NOTE_SIZE_PX)
        # A label's own font, size and alignment, used where the note names none.
        label = re.search(
            r"^notePapers\(\)\.register\(LABEL_STYLE, \{ (.*) \}, CORE_OWNER\);$",
            source,
            re.M,
        ).group(1)
        self.assertEqual(
            dict(re.findall(r'(font|size|align): "([\w:-]+)"', label)),
            protocol.LABEL_DEFAULTS,
        )
        for patch in (
            {
                "text": "Hi",
                "style": "papers:slate",
                "font": "papers:chalk",
                "size": "xl",
            },
            {"text": "Hi", "color": "#ffeeaa"},
            {"color": None},
            {
                "text": "The Old Mill",
                "style": "label",
                "size": "4xl",
                "ink": "papers:black",
            },
            *({"align": align} for align in protocol.NOTE_ALIGNS),
        ):
            with self.subTest(patch=patch):
                self.assertEqual(protocol.note_data(patch), patch)


class NoteHtmlTests(SimpleTestCase):
    def test_markdown_is_rendered_without_scripts_or_images(self):
        self.assertEqual(
            note_html("## Clue\n**bold** and *slanted*\nnext line\n\n- one\n- two"),
            "<h2>Clue</h2>\n<p><strong>bold</strong> and <em>slanted</em><br>\n"
            "next line</p>\n<ul>\n<li>one</li>\n<li>two</li>\n</ul>",
        )
        for text in (None, "", "  \n ", 42, ["**x**"], {"a": 1}):
            with self.subTest(text=text):
                self.assertEqual(note_html(text), "")

        html = note_html(
            "<script>alert(1)</script><b onclick='x()' style='color: red'>Hi</b>"
            "<iframe src='https://example.com'></iframe>"
            '![map](https://example.com/map.png) <img src="x.png">'
        )
        for snippet in ("<script", "<iframe", "onclick", "style", "<img", "example"):
            with self.subTest(snippet=snippet):
                self.assertNotIn(snippet, html)
        self.assertIn("<b>Hi</b>", html)

        html = note_html(
            "[map](https://example.com/map) [evil](javascript:alert(1)) "
            '<a href="JaVaScRiPt:alert(1)">evil</a>'
        )
        self.assertIn(
            '<a target="_blank" rel="noopener noreferrer" '
            'href="https://example.com/map">map</a>',
            html,
        )
        self.assertNotIn("javascript", html.lower())

    def test_links_to_paths_stay_and_to_other_hosts_without_scheme_go(self):
        html = note_html(
            "[Tilda](/worlds/sea/wiki/tilda/) [mail](mailto:gm@example.org) "
            "[evil](//evil.example/x) [evil](/\\evil.example/x) "
            '<a href=" //evil.example">evil</a> <a href="/\t/evil.example">evil</a> '
            "[evil](javascript:alert(1))"
        )
        self.assertIn(
            '<a target="_blank" rel="noopener noreferrer" '
            'href="/worlds/sea/wiki/tilda/">Tilda</a>',
            html,
        )
        self.assertIn('href="mailto:gm@example.org"', html)
        self.assertEqual(html.count("href="), 2)
        self.assertNotIn("javascript", html)
        # The dropped links keep their text.
        self.assertEqual(html.count(">evil</a>"), 5)

    def test_character_references_cannot_hide_another_host_or_scheme(self):
        # Bleach hands the attribute over as written: the check reads the references the
        # way the browser does.
        for href in (
            "&#47;&#47;evil.example",
            "&#x2F;&#x2f;evil.example",
            "&#X2F;&#47;evil.example",
            "&sol;&sol;evil.example",
            "&#92;&#92;evil.example",
            "&bsol;&bsol;evil.example",
            "/&#92;evil.example",
            "&#47;&bsol;evil.example",
            "&#106;avascript:alert(1)",
            "&#x6A;&#x61;vascript:alert(1)",
            "javascript&colon;alert(1)",
            "java&#9;script:alert(1)",
            "jav&#x0A;ascript:alert(1)",
            "&#32;javascript:alert(1)",
            "data&#58;text/html,x",
            "vbscript:x",
        ):
            for text in (f"[a]({href})", f'<a href="{href}">a</a>'):
                with self.subTest(text=text):
                    self.assertNotIn("href", note_html(text))
        # "&#0;" is no character reference: the href stays the literal path "&#0;//...".
        self.assertIn(
            'href="&amp;#0;//evil.example"', note_html("[a](&#0;//evil.example)")
        )
        # Paths, fragments and the allowed schemes stay, references read or not.
        for href in (
            "/worlds/sea/wiki/tilda/",
            "&#47;worlds/sea/wiki/tilda/",
            "#top",
            "wiki/tilda",
            "HTTPS://example.org/",
            "mailto:gm@example.org",
        ):
            with self.subTest(href=href):
                self.assertIn("href=", note_html(f"[a]({href})"))

        note_markup._cached_render.cache_clear()
        note_html("*short*")
        note_html("*long*" + " word" * note_markup.CACHED_CHARACTERS)
        self.assertEqual(note_markup._cached_render.cache_info().currsize, 1)
        self.assertEqual(
            note_html("*long*" + " word" * note_markup.CACHED_CHARACTERS)[:22],
            "<p><em>long</em> word ",
        )


class NoteLookConsumerTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        create_table_world(cls)
        cls.note = TableObject.objects.create(
            table=cls.table, kind="note", name="Clue", data={"text": "Hi"}
        )

    def note_data(self):
        note = TableObject.objects.get(pk=self.note.pk)
        return note.data

    def test_gm_changes_a_notes_look(self):
        socket = self.join(self.gm)

        socket.send_json_to(
            {
                "type": "object.update",
                "id": str(self.note.pk),
                "patch": {
                    "data": {
                        "style": "papers:parchment",
                        "font": "papers:serif",
                        "size": "l",
                        "align": "center",
                    }
                },
            }
        )

        message = socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        expected = {
            "text": "Hi",
            "style": "papers:parchment",
            "font": "papers:serif",
            "size": "l",
            "align": "center",
        }
        self.assertEqual(message["object"]["data"], expected)
        self.assertEqual(self.note_data(), expected)

    def test_html_cannot_be_written(self):
        socket = self.join(self.gm)

        socket.send_json_to(
            {
                "type": "object.update",
                "id": str(self.note.pk),
                "patch": {"html": "<script>alert(1)</script>"},
            }
        )

        self.assertEqual((socket.receive_json_from())["type"], "error")

    def test_unknown_look_is_refused(self):
        socket = self.join(self.gm)

        socket.send_json_to(
            {
                "type": "object.update",
                "id": str(self.note.pk),
                "patch": {"data": {"font": "wingdings"}},
            }
        )

        message = socket.receive_json_from()
        self.assertEqual(message["type"], "error")
        self.assertEqual(self.note_data(), {"text": "Hi"})

    def test_new_note_may_bring_its_look(self):
        socket = self.join(self.gm)

        socket.send_json_to(
            {
                "type": "object.create",
                "kind": "note",
                "x": 0,
                "y": 0,
                "data": {"text": "", "style": "papers:hologram"},
            }
        )

        message = socket.receive_json_from()
        self.assertEqual(message["type"], "object.upserted")
        self.assertEqual(message["object"]["data"]["style"], "papers:hologram")

    def test_new_note_with_unknown_look_is_refused(self):
        socket = self.join(self.gm)

        socket.send_json_to(
            {"type": "object.create", "kind": "note", "data": {"size": "huge"}}
        )

        message = socket.receive_json_from()
        self.assertEqual(message["type"], "error")
        count = TableObject.objects.filter(kind="note").count()
        self.assertEqual(count, 1)
