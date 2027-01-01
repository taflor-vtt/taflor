"""Plugin manifests and extension descriptors are strict (SPEC §3.7, §7.3, §9.2)."""

import re
from pathlib import Path

from django.test import SimpleTestCase

from taflor_server import manifests

MANIFEST = {
    "manifestVersion": 2,
    "id": "sea-pack",
    "version": "1.2.0",
    "kind": "client",
    "title": {"en": "Seafaring pack"},
    "api": "^1.0",
    "entry": "dist/index.js",
    "permissions": [{"name": "sound", "reason": "Gull cries"}],
}
DESCRIPTOR = {"id": "pbta", "version": "1.0.0", "api": ">=1.0", "protocol": [3]}


class ManifestTests(SimpleTestCase):
    def test_a_valid_manifest_has_no_errors(self):
        self.assertEqual(manifests.check_manifest(MANIFEST), [])

    def test_the_id_core_is_reserved(self):
        self.assertEqual(
            manifests.check_manifest({**MANIFEST, "id": "core"}),
            ["id in table-plugin.json: 'core' is reserved for the core"],
        )
        self.assertEqual(manifests.check_manifest({**MANIFEST, "id": "cores"}), [])

    def test_a_typo_is_named_with_a_hint(self):
        self.assertEqual(
            manifests.check_manifest({**MANIFEST, "require": []}),
            ["unknown field 'require' in table-plugin.json (did you mean 'requires'?)"],
        )
        self.assertEqual(
            manifests.check_manifest({**MANIFEST, "colour": "red"}),
            [
                "unknown field 'colour' in table-plugin.json "
                "(extras go in fields named x-<name>)"
            ],
        )

    def test_extras_go_in_x_fields(self):
        self.assertEqual(
            manifests.check_manifest({**MANIFEST, "x-build": {"commit": "abc"}}), []
        )

    def test_a_nested_unknown_key_is_named_by_its_path(self):
        errors = manifests.check_manifest(
            {**MANIFEST, "permissions": [{"name": "sound", "reason": "x", "why": "y"}]}
        )
        self.assertEqual(
            errors, ["unknown field 'permissions[0].why' in table-plugin.json"]
        )
        errors = manifests.check_manifest(
            {**MANIFEST, "contributes": {"tokenFrame": ["porthole"]}}
        )
        self.assertEqual(
            errors,
            [
                "unknown field 'contributes.tokenFrame' in table-plugin.json "
                "(did you mean 'tokenFrames'?)"
            ],
        )

    def test_values_are_named_with_what_they_should_be(self):
        (error,) = manifests.check_manifest({**MANIFEST, "version": "1.2"})
        self.assertEqual(
            error,
            "version in table-plugin.json: '1.2' is not valid: "
            "A strict semantic version (semver.org 2.0.0).",
        )

    def test_server_written_keys_need_a_server_extension(self):
        policy = {
            "kind": "token",
            "key": "hp",
            "writable_by": "server",
            "visible_to": "all",
        }
        (error,) = manifests.check_manifest({**MANIFEST, "dataPolicies": [policy]})
        self.assertIn("'requires' is a required property", error)
        self.assertIn("writable_by 'server' needs a required server extension", error)
        requires = [{"id": "pbta", "version": "^1.0", "type": "server-extension"}]
        self.assertEqual(
            manifests.check_manifest(
                {**MANIFEST, "dataPolicies": [policy], "requires": requires}
            ),
            [],
        )

    def test_policies_the_server_cannot_apply_are_refused(self):
        policy = {"kind": "token", "key": "depth", "visible_to": "gm"}
        fine = {**policy, "hidden_by": "hide", "when": {"source.kind": "foe"}}
        self.assertEqual(
            manifests.check_manifest({**MANIFEST, "dataPolicies": [fine]}), []
        )
        for change, where, text in (
            ({"key": "sea.depth"}, "key", "'sea.depth' has a dot"),
            ({"hidden_by": "sea.hide"}, "hidden_by", "'sea.hide' has a dot"),
            (
                {"when": {"source.kind": "foe", "data.level": 1}},
                "when",
                "unknown field 'data.level', possible are source.provider, source.kind",
            ),
        ):
            with self.subTest(where):
                (error,) = manifests.check_manifest(
                    {**MANIFEST, "dataPolicies": [fine, {**policy, **change}]}
                )
                self.assertTrue(
                    error.startswith(f"dataPolicies[1].{where} in table-plugin.json: ")
                )
                self.assertIn(text, error)
        # Malformed ones are the schema's.
        for odd in (1, [1], [{"kind": "token", "key": 1, "when": 1}]):
            self.assertTrue(manifests.check_manifest({**MANIFEST, "dataPolicies": odd}))

    def test_content_and_skin_plugins_run_no_code(self):
        # SPEC §7.2, §10.4: a skin is CSS, fonts and data (T1), content data only (T0).
        skin = {
            key: value for key, value in MANIFEST.items() if key not in ("entry", "api")
        }
        skin["kind"] = "skin"
        skin["styles"] = ["skin.css"]
        self.assertEqual(manifests.check_manifest(skin), [])
        for field, value in (
            ("entry", "main.js"),
            ("sheets", [{"kind": "foe", "url": "frames/foe.html"}]),
            ("frames", "frames/"),
        ):
            with self.subTest(field=field):
                (error,) = manifests.check_manifest({**skin, field: value})
                self.assertEqual(
                    error,
                    f"the top level in table-plugin.json: not allowed here: {field} "
                    "(Skin plugins (T1) run no code: no entry, sheets, frames or csp; "
                    "CSS, fonts and data only (SPEC §7.2, §10.4).)",
                )
        errors = manifests.check_manifest(
            {**skin, "csp": {"connect-src": ["https://example.org"]}}
        )
        self.assertIn(
            "the top level in table-plugin.json: not allowed here: csp (Skin plugins "
            "(T1) run no code: no entry, sheets, frames or csp; CSS, fonts and data "
            "only (SPEC §7.2, §10.4).)",
            errors,
        )
        content = {**skin, "kind": "content"}
        (error,) = manifests.check_manifest(content)
        self.assertTrue(
            error.startswith(
                "the top level in table-plugin.json: not allowed here: styles "
                "(Content plugins (T0) run nothing"
            ),
            error,
        )

    def test_only_inert_registries_take_a_data_file(self):
        # SPEC §10.4: markup comes from a plugin's code. A skin (or content)
        # plugin may not fill a markup registry such as cursorStyles from JSON.
        skin = {
            "manifestVersion": 2,
            "id": "evil-skin",
            "version": "1.0.0",
            "kind": "skin",
            "title": {"en": "Evil skin"},
            "license": "MPL-2.0",
        }
        for registry in ("cursorStyles", "pingStyles", "tokenFrames"):
            with self.subTest(registry=registry):
                contributes = {registry: {"names": ["boom"], "data": "x.json"}}
                self.assertEqual(
                    manifests.check_manifest({**skin, "contributes": contributes}),
                    [
                        f"contributes.{registry}.data in table-plugin.json: "
                        f"{registry} takes no data file, its defs come from "
                        "the plugin's code only"
                    ],
                )
        trails = {"trails": {"names": ["mud"], "data": "trails.json"}}
        self.assertEqual(manifests.check_manifest({**skin, "contributes": trails}), [])
        # A table skin is data too: its token values are checked by the client.
        skins = {"skins": {"names": ["harbour"], "data": "skins.json"}}
        self.assertEqual(manifests.check_manifest({**skin, "contributes": skins}), [])
        # A list of names stays fine for any registry: the code registers them.
        cursors = {"cursorStyles": ["boom"]}
        self.assertEqual(
            manifests.check_manifest(
                {**MANIFEST, "id": "hands", "contributes": cursors}
            ),
            [],
        )

    def test_the_client_allows_the_same_data_registries(self):
        source = (
            Path(manifests.__file__).parent
            / "static"
            / "table"
            / "js"
            / "plugins"
            / "registry.js"
        ).read_text(encoding="utf-8")
        block = re.search(
            r"export const DATA_DEF_REGISTRIES = Object\.freeze\(\[(.*?)\]\);", source
        ).group(1)
        self.assertEqual(
            frozenset(re.findall(r'"(\w+)"', block)), manifests.DATA_REGISTRIES
        )

    def test_no_object_is_no_manifest(self):
        self.assertTrue(manifests.check_manifest([]))
        self.assertTrue(manifests.check_manifest(None))


class DescriptorTests(SimpleTestCase):
    def test_valid_descriptors_and_extras(self):
        self.assertEqual(manifests.check_extension_descriptor(DESCRIPTOR), [])
        self.assertEqual(
            manifests.check_extension_descriptor({**DESCRIPTOR, "x-docs": "y"}), []
        )

    def test_unknown_fields_are_named(self):
        self.assertEqual(
            manifests.check_extension_descriptor({**DESCRIPTOR, "urlz": []}),
            ["unknown field 'urlz' in the extension descriptor (did you mean 'urls'?)"],
        )

    def test_required_fields(self):
        descriptor = dict(DESCRIPTOR)
        del descriptor["protocol"]
        self.assertEqual(
            manifests.check_extension_descriptor(descriptor),
            [
                "the top level in the extension descriptor: "
                "'protocol' is a required property"
            ],
        )


class OriginTests(SimpleTestCase):
    def test_https_and_plain_http_for_loopback_only(self):
        for origin, valid in (
            ("https://sheets.example.org", True),
            ("https://sheets.example.org:8443", True),
            ("http://localhost:5173", True),
            ("http://127.0.0.1", True),
            ("http://[::1]:8000", True),
            ("http://example.org", False),
            ("https://example.org/sheets", False),
            ("https://*.example.org", False),
            ("*", False),
            (None, False),
        ):
            with self.subTest(origin=origin):
                self.assertIs(manifests.is_origin(origin), valid)

    def test_a_hosts_list_is_checked(self):
        self.assertEqual(
            manifests.check_origins(("https://a.example", "http://localhost:5173")),
            ["https://a.example", "http://localhost:5173"],
        )
        with self.assertRaisesMessage(
            ValueError, "'http://example.org' is not an origin"
        ):
            manifests.check_origins(["https://a.example", "http://example.org"])
