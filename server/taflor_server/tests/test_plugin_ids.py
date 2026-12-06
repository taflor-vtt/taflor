"""Every plugin's persisted ids are ``<plugin>:<name>`` (N1, SPEC §7.11).

The bundled base plugins' too: a bare name is the core's alone (its own
entries and reserved values). Every cleaner that takes a catalogue id stores
the prefixed one as it is and refuses a bundled plugin's bare short name,
which migration 0003 renamed in stored data. No reader keeps an alias.
"""

from django.test import SimpleTestCase

from taflor_server import bundled, dice, preferences, protocol, table_settings
from taflor_server.models import TableObject, TableProp
from taflor_server.preferences import PreferencesError
from taflor_server.protocol import ProtocolError

NODES = [
    {"x": 0, "y": 0, "in": None, "out": None, "type": "corner"},
    {"x": 90, "y": 0, "in": None, "out": None, "type": "corner"},
]


def marker_style(name):
    """A marker of ``name``'s group (a bare name: of the style it shortens)."""
    groups = {
        style: group
        for group, styles in protocol.marker_styles().items()
        for style in styles
    }
    group = groups.get(name) or next(
        (group for style, group in groups.items() if style.partition(":")[2] == name),
        "position",
    )
    return protocol.marker_data({}, {"group": group, "style": name})["style"]


#: ``{registry: clean(id) -> the id the server stores}``; a refused id raises.
CLEANERS = {
    "tableEffects": table_settings.clean_effect_kind,
    "imageFrames": protocol.clean_image_frame,
    "fogStyles": lambda name: protocol.clean_fog({"style": name})["style"],
    "tokenFrames": lambda name: preferences.clean_preferences({"token_frame": name})[
        "token_frame"
    ],
    "pingStyles": lambda name: preferences.clean_preferences({"ping_style": name})[
        "ping_style"
    ],
    "cursorStyles": lambda name: preferences.clean_preferences({"cursor_style": name})[
        "cursor_style"
    ],
    "trails": lambda name: preferences.clean_preferences({"trail_style": name})[
        "trail_style"
    ],
    "diceSkins": lambda name: (
        protocol.die_data({}, {"skin": name})["skin"],
        dice.clean_preferences({"skin": name})["skin"],
    ),
    "diceEffects": lambda name: dice.clean_preferences({"effects": {"six": name}})[
        "effects"
    ]["six"],
    "pathStyles": lambda name: protocol.path_data({}, {"nodes": NODES, "style": name})[
        "style"
    ],
    "pathMotions": lambda name: protocol.path_data(
        {}, {"nodes": NODES, "motion": name}
    )["motion"],
    "pathMarkers": lambda name: (
        protocol.path_data({}, {"nodes": NODES, "start": name})["start"],
        protocol.path_data({}, {"nodes": NODES, "end": name})["end"],
    ),
    "markerStyles": marker_style,
    "notePapers": lambda name: protocol.note_data({"style": name})["style"],
    "noteFonts": lambda name: protocol.note_data({"font": name})["font"],
    "noteInks": lambda name: protocol.note_data({"ink": name})["ink"],
    "clothPatterns": lambda name: table_settings.clean_pattern_value("key", name),
}

#: The core's own entries and reserved values, bare (design-N1-ids §1.3).
CORE_VALUES = {
    "tableEffects": ("none",),
    "tokenFrames": ("classic",),
    "pingStyles": ("ripple",),
    "cursorStyles": ("arrow",),
    "trails": ("none",),
    "diceEffects": ("none",),
    "pathMotions": ("none", "own"),
    "pathMarkers": ("none",),
    "notePapers": ("label",),
    "clothPatterns": ("image",),
}


def stored(registry, name):
    """What the cleaner of ``registry`` stores for ``name``, None if refused."""
    try:
        value = CLEANERS[registry](name)
    except (ProtocolError, PreferencesError):
        return None
    return value[0] if isinstance(value, tuple) and value[0] == value[1] else value


class PluginIdTests(SimpleTestCase):
    def test_every_persisted_id_is_prefixed(self):
        for plugin in bundled._bundle.plugins:
            self.assertEqual(plugin.persisted_id("name"), f"{plugin.id}:name")
        for registry in CLEANERS:
            for name in bundled.ids(registry):
                with self.subTest(registry=registry, id=name):
                    self.assertRegex(
                        name, r"^[a-z0-9][a-z0-9-]{1,31}:[a-z0-9][a-z0-9-]*$"
                    )

    def test_every_cleaner_stores_a_prefixed_id_as_it_is(self):
        for registry in CLEANERS:
            for name in bundled.ids(registry):
                with self.subTest(registry=registry, id=name):
                    self.assertEqual(stored(registry, name), name)

    def test_no_cleaner_takes_a_base_plugins_bare_name(self):
        for registry in CLEANERS:
            core = CORE_VALUES.get(registry, ())
            for name in bundled.ids(registry):
                short = name.partition(":")[2]
                if short in core:
                    continue
                with self.subTest(registry=registry, id=short):
                    self.assertNotEqual(stored(registry, short), short)

    def test_the_core_values_stay_bare(self):
        for registry, names in CORE_VALUES.items():
            for name in names:
                with self.subTest(registry=registry, id=name):
                    self.assertEqual(stored(registry, name), name)

    def test_the_old_sea_ids_and_aliases_are_gone(self):
        # 0002 and 0003 renamed what was stored; nothing reads the old ids.
        self.assertIsNone(stored("tableEffects", "ocean_storm"))
        self.assertIsNone(stored("tableEffects", "ocean-storm"))
        self.assertEqual(
            stored("tableEffects", "effects-water:ocean-storm"),
            "effects-water:ocean-storm",
        )
        self.assertIsNone(stored("diceSkins", "scrimshaw"))
        self.assertIsNone(stored("diceSkins", "seaglass"))
        self.assertIsNone(stored("imageFrames", "porthole"))

    def test_the_kinds_are_prefixed_and_the_models(self):
        kinds = bundled.kinds()
        self.assertEqual(set(kinds), set(TableObject.BUNDLED_KINDS))
        for kind, spec in kinds.items():
            self.assertEqual(kind.partition(":")[0], spec["plugin"])
        self.assertEqual(
            TableObject.CORE_KINDS, ("image", "map", "token", "note", "prop")
        )
        self.assertFalse(set(TableObject.CORE_KINDS) & set(kinds))

    def test_a_bare_base_kind_is_unavailable(self):
        for kind in ("marker", "path", "die", "measure", "gminfo", "audio", "video"):
            with self.subTest(kind=kind):
                self.assertFalse(protocol.kind_available(kind))
                self.assertFalse(protocol.kind_creatable(kind))
        for kind in TableObject.BUNDLED_KINDS:
            with self.subTest(kind=kind):
                self.assertTrue(protocol.kind_available(kind))

    def test_a_server_extensions_kind_takes_a_colon(self):
        with self.assertRaises(ValueError):
            protocol.register_object_kind("ext.thing")
        with self.assertRaises(ValueError):
            protocol.register_object_kind("thing")

    def test_the_defaults_are_known_ids(self):
        self.assertIn(dice.DEFAULT_SKIN, dice.SKINS)
        for name in dice.DEFAULT_EFFECTS.values():
            self.assertIn(name, dice.EFFECTS)
        self.assertIn(preferences.DEFAULT_TRAIL_STYLE, preferences.TRAIL_STYLES)
        self.assertIn(
            table_settings.PATTERN_DEFAULTS["key"], table_settings.pattern_keys()
        )
        self.assertIn(protocol.DEFAULT_FOG_STYLE, protocol.fog_styles())
        self.assertIn(
            protocol.PATH_DEFAULTS["style"], protocol.path_styles.path_styles()
        )
        self.assertIn(protocol.LABEL_DEFAULTS["font"], protocol.note_fonts())
        for value, _label in TableProp.PROCEDURAL_CHOICES:
            self.assertIn(value, bundled.ids("props"))

    def test_the_page_config_names_no_namespaced_plugin(self):
        for entry in bundled.page_entries():
            self.assertNotIn("namespaced", entry)
