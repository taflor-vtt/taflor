"""The schemas are valid 2020-12, every fixture validates as expected, and the conformance
scenarios are well formed. Run: uv run python -m unittest discover -s tests (in protocol/)."""

import copy
import json
import re
import time
import unittest
import uuid
from pathlib import Path

import taflor_protocol as tp
from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def fixtures():
    for path in sorted((HERE / "fixtures").glob("*.json")):
        for entry in json.loads(path.read_text(encoding="utf-8")):
            yield path.name, entry


def id_check(name):
    """A validator for one def of common/v1.json."""
    from referencing import Registry, Resource

    registry = Registry().with_resources(
        (uri, Resource.from_contents(contents))
        for uri, contents in tp.load_schemas().items()
    )
    return Draft202012Validator(
        {"$ref": f"{tp.BASE_URI}common/v1.json#/$defs/{name}"}, registry=registry
    )


def has_root(schema):
    return any(
        key in schema
        for key in ("type", "required", "properties", "allOf", "oneOf", "anyOf", "$ref")
    )


def patterns(node):
    """Every ``pattern`` below ``node``."""
    if isinstance(node, dict):
        if isinstance(node.get("pattern"), str):
            yield node["pattern"]
        for value in node.values():
            yield from patterns(value)
    elif isinstance(node, list):
        for value in node:
            yield from patterns(value)


#: The schemas an install checks a plugin against (SPEC §10.2).
INSTALL_SCHEMAS = ("common/v1.json", "manifest/v2.json", "content/", "dice/")
END = "$(?![\\s\\S])"


def install_patterns():
    for uri, schema in tp.load_schemas().items():
        if uri.removeprefix(tp.BASE_URI).startswith(INSTALL_SCHEMAS):
            for pattern in patterns(schema):
                yield uri, pattern


class Schemas(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(tp.PROTOCOL_VERSION, 3)
        self.assertRegex(tp.API_VERSION, r"^\d+\.\d+\.\d+$")
        package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        constants = (ROOT / "version.js").read_text(encoding="utf-8")
        self.assertIn(f"PROTOCOL_VERSION = {tp.PROTOCOL_VERSION};", constants)
        self.assertIn(f'API_VERSION = "{tp.API_VERSION}";', constants)
        self.assertEqual(package["license"], "MPL-2.0")

    def test_metaschema_and_ids(self):
        for path in sorted(tp.schema_dir().rglob("*.json")):
            with self.subTest(path=path.name):
                schema = json.loads(path.read_text(encoding="utf-8"))
                Draft202012Validator.check_schema(schema)
                self.assertEqual(
                    schema["$schema"], "https://json-schema.org/draft/2020-12/schema"
                )
                # $id is the file's place below BASE_URI: stable, and versioned by its folder.
                rel = path.relative_to(tp.schema_dir()).as_posix()
                self.assertEqual(schema["$id"], tp.BASE_URI + rel)
                self.assertRegex(rel, r"(^|/)v\d+(/|\.json$)")

    def test_every_ref_resolves(self):
        # Fragments too: a $ref to a def that no longer exists fails here.
        from referencing import Registry, Resource

        known = tp.load_schemas()
        resolver = (
            Registry()
            .with_resources(
                (uri, Resource.from_contents(contents))
                for uri, contents in known.items()
            )
            .resolver()
        )
        for uri, schema in known.items():
            for ref in re.findall(r'"\$ref": "([^"]+)"', json.dumps(schema)):
                target = ref.split("#")[0]
                if target and target.startswith("https://"):
                    self.assertIn(target, known, f"{uri}: {ref}")
                    with self.subTest(schema=uri, ref=ref):
                        resolver.lookup(ref)

    def test_one_version_of_each(self):
        # The package carries the current protocol and manifest only: older ones stay in the
        # releases that had them (protocol 2 and manifestVersion 1 in 0.4.x).
        folders = sorted(p.name for p in (tp.schema_dir() / "protocol").iterdir())
        self.assertEqual(folders, [f"v{tp.PROTOCOL_VERSION}"])
        scenarios = sorted(p.name for p in tp.conformance_dir().glob("v*"))
        self.assertEqual(scenarios, [f"v{tp.PROTOCOL_VERSION}"])
        formats = sorted(p.name for p in (tp.schema_dir() / "conformance").iterdir())
        self.assertEqual(formats, [f"v{tp.PROTOCOL_VERSION}"])
        manifests = sorted(
            p.name for p in (tp.schema_dir() / "manifest").glob("*.json")
        )
        self.assertEqual(manifests, ["v2.json"])
        common = tp.schema("common/v1.json")["$defs"]
        self.assertNotIn("persistedId", common)
        self.assertNotIn("pluginKindId", common)

    def test_install_patterns_end_at_the_end(self):
        # Python's '$' also matches before a final newline, so 'lantern\n' would
        # pass the server's check and fail the browser's.
        for uri, pattern in install_patterns():
            if pattern.endswith("$") or pattern.endswith(END):
                with self.subTest(schema=uri, pattern=pattern):
                    self.assertTrue(pattern.endswith(END))
                    self.assertNotIn(END + "(?!", pattern)
        for name, value in (
            ("pluginId", "lantern"),
            ("shortName", "pin"),
            ("entryId", "markers:pin"),
            ("semver", "1.0.0"),
        ):
            with self.subTest(name):
                self.assertTrue(id_check(name).is_valid(value))
                self.assertFalse(id_check(name).is_valid(value + "\n"))

    def test_install_patterns_take_linear_time(self):
        # A plugin's files reach these patterns at install: backtracking that grows
        # with the length would hold the server (Python's re keeps the GIL).
        pieces = [
            "a",
            "0",
            ".",
            "a.",
            ".css?",
            ".css",
            "-",
            "/",
            "a/",
            "../",
            " ",
            ", ",
            "1.",
            "a-",
            "#",
            ":",
            "x.a",
            "--a",
            "1, ",
            "0px",
            '"a"',
            "\\",
            "M0 ",
        ]
        for uri, pattern in install_patterns():
            compiled = re.compile(pattern)
            for piece in pieces:
                for tail in ("", "!", "\n", ".css "):
                    text = "a" + piece * (20000 // len(piece)) + tail
                    started = time.perf_counter()
                    compiled.search(text)
                    took = time.perf_counter() - started
                    with self.subTest(
                        schema=uri, pattern=pattern[:60], piece=piece, tail=tail
                    ):
                        self.assertLess(took, 0.25)

    def test_entry_and_kind_ids(self):
        # SPEC §3.6, §7.7: a plugin's entry and kind are '<plugin>:<name>', a bare name is the core's.
        entry, kind = id_check("entryId"), id_check("kindId")
        for value in ("dice-skins:light", "sea-pack:handout-card", "markers:marker"):
            with self.subTest(value=value):
                self.assertTrue(entry.is_valid(value))
                self.assertTrue(kind.is_valid(value))
        for value in ("token", "image", "map", "note", "prop"):
            with self.subTest(value=value):
                self.assertFalse(entry.is_valid(value))
                self.assertTrue(kind.is_valid(value))
        for value in (
            "sea-pack.handout-card",
            "a:b:c",
            "x:marker",
            ":marker",
            "markers:",
            "Markers:marker",
            "markers:Marker",
            "markers:" + "m" * 33,
            "",
        ):
            with self.subTest(value=value):
                self.assertFalse(entry.is_valid(value))
                self.assertFalse(kind.is_valid(value))

    def test_fixtures(self):
        covered = {}
        for name, entry in fixtures():
            validator = tp.validator(entry["schema"])
            covered.setdefault(entry["schema"], [0, 0])
            for index, data in enumerate(entry["valid"]):
                with self.subTest(file=name, schema=entry["schema"], valid=index):
                    errors = [
                        f"{e.json_path}: {e.message}"
                        for e in validator.iter_errors(data)
                    ]
                    self.assertEqual(errors, [])
                covered[entry["schema"]][0] += 1
            for case in entry["invalid"]:
                with self.subTest(
                    file=name, schema=entry["schema"], invalid=case["why"]
                ):
                    self.assertFalse(validator.is_valid(case["data"]))
                covered[entry["schema"]][1] += 1
        for uri, schema in tp.load_schemas().items():
            if not has_root(schema):
                continue  # $defs only
            name = uri.removeprefix(tp.BASE_URI)
            if name.endswith("-message.json"):
                continue  # covered through the message fixtures below
            with self.subTest(schema=name):
                valid, invalid = covered.get(name, (0, 0))
                self.assertGreater(valid, 0, "no valid fixture")
                self.assertGreater(invalid, 0, "no invalid fixture")

    def test_export_documents_part_is_capped(self):
        # SPEC §11.4: a documents part holds at most 5,000 documents. Built here, not
        # written out as a fixture, so the repository doesn't carry 1.5 MB of copies.
        document = {
            "id": "6f1c9a2b-1d3e-4f5a-9b6c-7d8e9f0a1b03",
            "system": "pbta-lite",
            "type": "actor",
            "subtype": "character",
            "schema_version": 1,
            "name": "Mira",
            "data": {},
            "parent": None,
            "image": None,
            "default_access": 1,
        }
        check = tp.validator("export/v1/documents.json")
        self.assertTrue(check.is_valid({"documents": [document] * 5000}))
        self.assertFalse(check.is_valid({"documents": [document] * 5001}))

    def test_dispatchers_agree_with_message_schemas(self):
        for _name, entry in fixtures():
            schema = entry["schema"]
            for direction in ("client", "server"):
                if schema.startswith(f"protocol/v3/{direction}/") or (
                    direction == "server"
                    and schema in ("protocol/v3/state.json", "protocol/v3/error.json")
                ):
                    dispatcher = tp.validator(f"protocol/v3/{direction}-message.json")
                    for data in entry["valid"]:
                        self.assertTrue(dispatcher.is_valid(data), f"{schema}: {data}")
                    for case in entry["invalid"]:
                        if case["data"].get("type") == entry["valid"][0]["type"]:
                            self.assertFalse(
                                dispatcher.is_valid(case["data"]),
                                f"{schema}: {case['why']}",
                            )
        client = tp.validator("protocol/v3/client-message.json")
        self.assertFalse(
            client.is_valid({"type": "object.upserted", "object": {}})
        )  # wrong direction
        self.assertFalse(client.is_valid({"type": "no.such"}))
        # A namespaced message: its envelope, any payload.
        self.assertTrue(
            client.is_valid({"type": "x.sea-pack.gull-cry", "payload": [1]})
        )
        self.assertFalse(
            client.is_valid({"type": "x.sea-pack.gull-cry", "anything": [1]})
        )
        server = tp.validator("protocol/v3/server-message.json")
        self.assertTrue(
            server.is_valid({"type": "x.sea-pack.gull-cry", "payload": None, "by": 3})
        )
        self.assertFalse(server.is_valid({"type": "x.sea-pack.gull-cry", "by": 3}))

    def test_dispatcher_lists_every_message(self):
        for direction in ("client", "server"):
            listed = set(
                tp.schema(f"protocol/v3/{direction}-message.json")["properties"][
                    "type"
                ]["anyOf"][0]["enum"]
            )
            files = {
                p.stem
                for p in (tp.schema_dir() / "protocol/v3" / direction).glob("*.json")
            }
            if direction == "server":
                files |= {"state", "error"}
            self.assertEqual(listed, files)

    def test_section_6_6_catalogue_is_complete(self):
        client = (
            "object.create object.update object.preview object.delete object.duplicate object.convert "
            "die.set die.roll tokens.gather ping presence.ping view.pull showcase.show showcase.hide "
            "table.update saved_views.set fog.reset battlemap.remove ruler cursor cursor.leave "
            "combat.add combat.remove combat.roll combat.set_initiative combat.begin combat.next "
            "combat.prev combat.activate combat.end plugin.error roll table.ext "
            "doc.subscribe doc.unsubscribe doc.get doc.create doc.update doc.delete doc.access"
        ).split()
        server = (
            "state protocol error object.upserted object.deleted object.preview object.created "
            "object.duplicated object.converted tokens.gathered presence presence.pong cursor "
            "cursor.leave ping plugins.changed ruler view.pull showcase table.updated saved_views.updated looks "
            "combat dice.rolled doc.subscribed doc.got doc.upserted doc.deleted message.done"
        ).split()
        for direction, types in (("client", client), ("server", server)):
            listed = tp.schema(f"protocol/v3/{direction}-message.json")["properties"][
                "type"
            ]["anyOf"][0]["enum"]
            self.assertEqual(sorted(listed), sorted(types))

    def test_capability_catalogue(self):
        data = json.loads(
            (ROOT / "data" / "capabilities.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            data["$schema"],
            f"{tp.BASE_URI}protocol/v{tp.PROTOCOL_VERSION}/capabilities.json",
        )
        tp.validator(f"protocol/v{tp.PROTOCOL_VERSION}/capabilities.json").validate(
            data
        )
        names = [entry["name"] for entry in data["capabilities"]]
        self.assertEqual(
            names,
            [
                "core",
                "players",
                "fog",
                "combat",
                "dice",
                "paths",
                "gminfo",
                "presence",
                "cursors",
                "view-pull",
                "docs",
                "rolls",
            ],
        )
        types = set(
            tp.schema("protocol/v3/client-message.json")["properties"]["type"]["anyOf"][
                0
            ]["enum"]
        )
        types |= set(
            tp.schema("protocol/v3/server-message.json")["properties"]["type"]["anyOf"][
                0
            ]["enum"]
        )
        for entry in data["capabilities"]:
            for gate in entry["gates"]:
                with self.subTest(capability=entry["name"], gate=gate):
                    if gate.endswith("*"):
                        self.assertTrue(any(t.startswith(gate[:-1]) for t in types))
                    else:
                        self.assertIn(gate, types)
        self.assertEqual(set(tp.capabilities()), set(names))
        # The core's kinds bare, the base plugins' as '<plugin>:<name>' (SPEC §7.7).
        core_kinds = set(
            "image map token note prop media:audio media:video measure:measure "
            "paths:path markers:marker gminfo:gminfo dice:die".split()
        )
        for entry in data["capabilities"]:
            self.assertLessEqual(set(entry.get("kinds", [])), core_kinds, entry["name"])
        # The table itself, player seats and the roll log gate no message (SPEC §6.4).
        for name in ("core", "players", "rolls"):
            self.assertEqual(tp.capabilities()[name]["gates"], [], name)

    def test_the_plugin_id_core_is_reserved(self):
        validator = tp.validator("manifest/v2.json")
        manifest = {
            "manifestVersion": 2,
            "id": "core",
            "version": "1.0.0",
            "kind": "content",
            "title": {"en": "Core"},
        }
        self.assertFalse(validator.is_valid(manifest))
        self.assertTrue(validator.is_valid({**manifest, "id": "core-dice"}))

    def test_content_and_skin_plugins_run_no_code(self):
        # SPEC §7.2, §10.4: content is data (T0), a skin CSS, fonts and data (T1).
        validator = tp.validator("manifest/v2.json")
        skin = {
            "manifestVersion": 2,
            "id": "cobalt",
            "version": "1.0.0",
            "kind": "skin",
            "title": {"en": "Cobalt"},
            "styles": ["cobalt.css"],
        }
        self.assertTrue(validator.is_valid(skin))
        for field, value in (
            ("entry", "main.js"),
            ("sheets", [{"kind": "foe", "url": "frames/foe.html"}]),
            ("frames", "frames/"),
            ("csp", {"frame-src": ["https://example.org"]}),
        ):
            with self.subTest(field=field):
                self.assertFalse(validator.is_valid({**skin, field: value}))
        self.assertFalse(validator.is_valid({**skin, "kind": "content"}))
        self.assertTrue(
            validator.is_valid(
                {**skin, "kind": "client", "api": "^1.0", "entry": "a.js"}
            )
        )

    def test_permission_catalogue(self):
        data = json.loads(
            (ROOT / "data" / "permissions.json").read_text(encoding="utf-8")
        )
        tp.validator("manifest/permissions/v1.json").validate(data)
        names = [entry["name"] for entry in data["permissions"]]
        self.assertEqual(len(names), len(set(names)))
        manifest = tp.schema("manifest/v2.json")
        listed = manifest["properties"]["permissions"]["items"]["properties"]["name"]
        self.assertEqual(listed["enum"], names)

    def test_server_hook_catalogue(self):
        # SPEC §9.3: server-hooks.json, valid, one entry per name.
        data = json.loads(
            (ROOT / "data" / "server-hooks.json").read_text(encoding="utf-8")
        )
        tp.validator("hooks/server/v1.json").validate(data)
        names = [entry["name"] for entry in data["hooks"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(list(tp.server_hooks()), names)

    def test_hook_catalogue(self):
        # SPEC §7.10.2: hooks.json, valid, one entry per name, payload schemas that resolve.
        from referencing import Registry, Resource

        data = json.loads((ROOT / "data" / "hooks.json").read_text(encoding="utf-8"))
        tp.validator("manifest/hooks/v1.json").validate(data)
        names = [entry["name"] for entry in data["hooks"]]
        self.assertEqual(len(names), len(set(names)))
        registry = Registry().with_resources(
            (uri, Resource.from_contents(contents))
            for uri, contents in tp.load_schemas().items()
        )
        resolver = registry.resolver()
        for entry in data["hooks"]:
            self.assertFalse(entry["perFrame"], entry["name"])
            # A family (name.*) is reached through another ctx member.
            self.assertEqual(
                entry["name"].endswith(".*"), "via" in entry, entry["name"]
            )
            for key in ("payload", "context", "returns"):
                if key not in entry:
                    continue
                Draft202012Validator.check_schema(entry[key])
                for ref in _refs(entry[key]):
                    with self.subTest(hook=entry["name"], ref=ref):
                        resolver.lookup(ref)


SPECIAL = {"@*", "@absent"}


def scenario_refs(scenario):
    refs = set(scenario["fixture"]["seats"])
    refs |= {obj["ref"] for obj in scenario["fixture"].get("objects", [])}
    refs |= {doc["ref"] for doc in scenario["fixture"].get("documents", [])}
    return refs


def walk(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from walk(key)
            yield from walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk(item)
    else:
        yield value


REPO = ROOT.parent
HEX = "0123456789abcdef" * 4


def doc_blocks(path, language):
    """The fenced ``language`` blocks of a docs page, in order."""
    text = (REPO / "docs" / path).read_text(encoding="utf-8")
    return re.findall(rf"```{language}\n(.*?)```", text, re.DOTALL)


def placeholders_filled(text):
    """A docs example with its hash placeholders replaced by a valid hash."""
    return re.sub(r"<the [^>]*SHA-256 as hex>", HEX, text)


class Catalogue(unittest.TestCase):
    """The catalogue schema (SPEC §10.12) and the manifest fields the registry reads."""

    def test_bundled_and_example_manifests_validate(self):
        validator = tp.validator("manifest/v2.json")
        paths = sorted(
            [
                *(REPO / "server" / "taflor_server" / "plugins").glob(
                    "*/table-plugin.json"
                ),
                *(REPO / "docs" / "examples" / "plugins").glob("*/table-plugin.json"),
            ]
        )
        self.assertGreater(len(paths), 20)
        for path in paths:
            with self.subTest(manifest=str(path.relative_to(REPO))):
                manifest = json.loads(path.read_text(encoding="utf-8"))
                errors = [
                    f"{e.json_path}: {e.message}"
                    for e in validator.iter_errors(manifest)
                ]
                self.assertEqual(errors, [])

    def test_the_documented_catalogue_validates(self):
        # docs/extending/publishing.md shows the catalogue format of Taflor 1.1, which stays valid.
        blocks = [
            b for b in doc_blocks("extending/publishing.md", "json") if '"plugins"' in b
        ]
        self.assertTrue(blocks)
        validator = tp.validator("catalogue/v1.json")
        for block in blocks:
            index = json.loads(placeholders_filled(block))
            errors = [
                f"{e.json_path}: {e.message}" for e in validator.iter_errors(index)
            ]
            self.assertEqual(errors, [])

    def test_the_documented_signature_envelope_has_the_schema_fields(self):
        signature = tp.schema("catalogue/v1.json")["$defs"]["signature"]
        block = next(
            b
            for b in doc_blocks("extending/reference/plugin-registry.md", "json")
            if '"signatures"' in b
        )
        envelope = json.loads("{" + block + "}")["signatures"][0]
        self.assertEqual(set(envelope), set(signature["required"]))

    def test_the_documented_official_index_validates(self):
        # The official index of docs/extending/reference/plugin-registry.md: the author's download
        # per version, unsigned, no manifest, pictures or extensions (SPEC §10.12).
        blocks = [
            b
            for b in doc_blocks("extending/reference/plugin-registry.md", "json")
            if '"plugins"' in b
        ]
        self.assertEqual(len(blocks), 1)
        index = json.loads(placeholders_filled(blocks[0]))
        validator = tp.validator("catalogue/v1.json")
        errors = [f"{e.json_path}: {e.message}" for e in validator.iter_errors(index)]
        self.assertEqual(errors, [])
        written = {"version", "download", "sha256", "size", "api", "tier", "published"}
        self.assertFalse({"extensions", "signatures", "expires"} & set(index))
        for plugin in index["plugins"]:
            self.assertFalse({"icon", "media", "status"} & set(plugin))
            for version in plugin["versions"]:
                self.assertNotIn("manifest", version)
                self.assertTrue(written <= set(version))
                if version.get("status") in ("yanked", "blocked"):
                    self.assertIn("reason", version)

    def test_catalogue_enums_follow_the_manifest(self):
        catalogue = tp.schema("catalogue/v1.json")["$defs"]
        manifest = tp.schema("manifest/v2.json")
        self.assertEqual(
            catalogue["plugin"]["properties"]["kind"]["enum"],
            manifest["properties"]["kind"]["enum"],
        )
        self.assertEqual(
            catalogue["listing"]["properties"]["media"]["items"]["properties"]["type"][
                "enum"
            ],
            manifest["$defs"]["mediaItem"]["properties"]["type"]["enum"],
        )


class Scenarios(unittest.TestCase):
    def test_the_conformance_system_is_a_plugin(self):
        # The system of the scenarios' documents: a manifest of manifestVersion 2, and the
        # schemas it names are there.
        folder = tp.conformance_system_dir()
        manifest = json.loads((folder / "table-plugin.json").read_text())
        errors = [
            f"{e.json_path}: {e.message}"
            for e in tp.validator("manifest/v2.json").iter_errors(manifest)
        ]
        self.assertEqual(errors, [])
        self.assertEqual(manifest["kind"], "system")
        for subtypes in manifest["types"].values():
            for entry in subtypes.values():
                self.assertTrue((folder / entry["schema"]).is_file(), entry["schema"])
        # The value of the fixture's system.
        fixture = tp.schema("conformance/v3/scenario.json")["$defs"]["fixture"]
        self.assertEqual(fixture["properties"]["system"]["const"], manifest["id"])

    def scenarios(self):
        files = sorted(tp.conformance_dir().glob("v*/*/*.yaml"))
        self.assertGreaterEqual(len(files), 3)
        loaded = tp.scenarios()
        self.assertEqual([path for path, _scenario in loaded], files)
        yield from loaded

    def test_scenarios(self):
        schema = tp.validator("conformance/v3/scenario.json")
        client = tp.validator("protocol/v3/client-message.json")
        server_types = set(
            tp.schema("protocol/v3/server-message.json")["properties"]["type"]["anyOf"][
                0
            ]["enum"]
        )
        catalogue = set(tp.capabilities())
        for path, scenario in self.scenarios():
            with self.subTest(scenario=path.name):
                errors = [
                    f"{e.json_path}: {e.message}" for e in schema.iter_errors(scenario)
                ]
                self.assertEqual(errors, [])
                self.assertEqual(path.stem, scenario["scenario"])
                self.assertEqual(path.parent.name, scenario["capability"])
                self.assertEqual(path.parent.parent.name, f"v{scenario['protocol']}")
                self.assertIn(scenario["capability"], catalogue)
                seats = scenario["fixture"]["seats"]
                known = scenario_refs(scenario)
                bound = set()
                values = {}
                for ref in seats:
                    values[ref] = 1000 + len(values)
                fixture = scenario["fixture"]
                for obj in [*fixture.get("objects", []), *fixture.get("documents", [])]:
                    values[obj["ref"]] = str(uuid.uuid5(uuid.NAMESPACE_URL, obj["ref"]))
                objects = {obj["ref"] for obj in fixture.get("objects", [])}
                documents = [doc["ref"] for doc in fixture.get("documents", [])]
                for index, doc in enumerate(fixture.get("documents", [])):
                    if "owner" in doc:
                        self.assertIn(doc["owner"][1:], seats, f"{doc['ref']}.owner")
                    for seat in doc.get("access", {}):
                        self.assertIn(seat, seats, f"{doc['ref']}.access")
                    if "parent" in doc:
                        self.assertIn(doc["parent"][1:], documents[:index], "parent")
                combat = fixture.get("combat", {})
                for token in [
                    *(entry["token"] for entry in combat.get("combatants", [])),
                    *([combat["active"]] if "active" in combat else []),
                ]:
                    self.assertIn(token[1:], objects, f"combat: {token}")
                for obj in scenario["fixture"].get("objects", []):
                    for value in walk(obj):
                        if (
                            isinstance(value, str)
                            and value.startswith("@")
                            and not value.startswith("@@")
                        ):
                            self.assertIn(value[1:], seats, f"fixture ref {value}")
                for index, step in enumerate(scenario["steps"]):
                    ((kind, body),) = step.items()
                    targets = body.get("to", body.get("from"))
                    targets = targets if isinstance(targets, list) else [targets]
                    for target in targets:
                        if target != "all" or kind == "send":
                            self.assertIn(
                                target, seats, f"step {index}: unknown seat {target}"
                            )
                    if kind == "expectClose":
                        continue
                    for value in walk(body["message"]):
                        if not (
                            isinstance(value, str) and value.startswith("@")
                        ) or value.startswith("@@"):
                            continue
                        if value in SPECIAL or value in ("@contains", "@excludes"):
                            continue
                        if value.startswith("@="):
                            known.add(value[2:])
                            bound.add(value[2:])
                            values[value[2:]] = str(
                                uuid.uuid5(uuid.NAMESPACE_URL, value)
                            )
                            self.assertNotEqual(kind, "send", "a send cannot bind")
                            continue
                        self.assertIn(
                            value[1:], known, f"step {index}: unknown ref {value}"
                        )
                    if kind == "send":
                        message = substitute(body["message"], values)
                        # A bound value's type shows only in a run (a revision, an
                        # id): the runners check those sends with the real value.
                        unknown = set(bound_paths(body["message"], bound))
                        errors = [
                            f"{e.json_path}: {e.message}"
                            for e in client.iter_errors(message)
                            if e.json_path not in unknown
                        ]
                        self.assertEqual(errors, [], f"step {index}")
                    elif not body["message"]["type"].startswith("x."):
                        # A namespaced type is the plugin's, outside the list.
                        self.assertIn(
                            body["message"]["type"], server_types, f"step {index}"
                        )


def bound_paths(value, bound, path="$"):
    """The JSON paths of ``value`` that a bound name fills."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from bound_paths(item, bound, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from bound_paths(item, bound, f"{path}[{index}]")
    elif isinstance(value, str) and value.startswith("@") and value[1:] in bound:
        yield path


def substitute(value, values):
    if isinstance(value, dict):
        return {key: substitute(item, values) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item, values) for item in value]
    if isinstance(value, str) and value.startswith("@@"):
        return value[1:]
    if isinstance(value, str) and value.startswith("@"):
        return values[value[1:]]
    return copy.deepcopy(value)


if __name__ == "__main__":
    unittest.main()


def _refs(value):
    """Every ``$ref`` in a schema."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "$ref":
                yield item
            else:
                yield from _refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _refs(item)
