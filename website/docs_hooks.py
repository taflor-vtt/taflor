"""MkDocs hooks of the Taflor docs (website/mkdocs.yml ``hooks``): what the docs say about the
repository comes from the repository, so it cannot drift.

- ``<!-- generated: bundled-plugins -->`` becomes the table of the bundled plugins, read from
  their manifests (``server/taflor_server/plugins/*/table-plugin.json``), as the server's
  ``bundled.plugin_ids()`` finds them (``tests/test_docs_generated.py`` holds the two together).
- ``<!-- generated: hooks -->`` becomes the client hook catalogue, read from
  ``protocol/data/hooks.json``.
- ``<!-- generated: changelog -->`` becomes the release notes of ``CHANGELOG.md`` (everything
  after towncrier's start marker), and ``<!-- generated: latest-release -->`` the newest release's
  heading, e.g. ``0.3.0 (2026-12-06)``.
- A page with ``<!-- checked: registries -->`` has a table whose first column names every
  registry of the manifest schema (``contributes``) once, and whose "data file" column says
  "yes" for exactly the registries a data file may fill (``manifests.DATA_REGISTRIES``). The
  build fails when they differ.
- A page with ``<!-- checked: manifest -->`` has a table whose first column names every top-level
  field of the manifest schema once, and whose "required" column says "yes" for exactly the
  fields the schema requires. The build fails when they differ.

Standard library only: the website build runs without the server's packages.
"""

import ast
import json
import re
from pathlib import Path

try:
    from mkdocs.exceptions import PluginError
except ImportError:  # the server's tests read the tables without mkdocs
    PluginError = ValueError

ROOT = Path(__file__).resolve().parent.parent
PLUGINS = ROOT / "server" / "taflor_server" / "plugins"
MANIFEST_SCHEMA = ROOT / "protocol" / "schemas" / "manifest" / "v2.json"
HOOK_CATALOGUE = ROOT / "protocol" / "data" / "hooks.json"
MANIFESTS_PY = ROOT / "server" / "taflor_server" / "manifests.py"
CHANGELOG = ROOT / "CHANGELOG.md"

#: The line in CHANGELOG.md after which towncrier writes the release notes.
RELEASE_NOTES_START = "<!-- towncrier release notes start -->"
#: A release's heading in CHANGELOG.md: ``## 0.3.0 (2026-12-06)``.
RELEASE_HEADING = re.compile(
    r"^## (\d+\.\d+\.\d+) \((\d{4}-\d{2}-\d{2})\)$", re.MULTILINE
)

#: The tier of each plugin kind (SPEC §7.2, §10.4); a system without in-page code is T2.
TIERS = {"content": "T0", "skin": "T1", "client": "T3", "system": "T2/T3"}


def bundled_manifests():
    """The bundled plugins' manifests, by id: every folder of ``plugins/`` with one."""
    manifests = {}
    for path in sorted(PLUGINS.glob("*/table-plugin.json")):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifests[manifest["id"]] = manifest
    return manifests


def registry_names():
    """The registries a manifest's ``contributes`` may name, in the schema's order."""
    schema = json.loads(MANIFEST_SCHEMA.read_text(encoding="utf-8"))
    return list(schema["$defs"]["contributes"]["properties"])


def data_registries():
    """``manifests.DATA_REGISTRIES``, read from the source (the server is not importable here)."""
    tree = ast.parse(MANIFESTS_PY.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "DATA_REGISTRIES"
            for target in node.targets
        ):
            call = node.value
            return set(ast.literal_eval(call.args[0]))
    raise PluginError("manifests.py has no DATA_REGISTRIES")


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def bundled_table():
    lines = [
        "| plugin | kind (tier) | contributes | what it brings |",
        "|---|---|---|---|",
    ]
    for plugin_id, manifest in bundled_manifests().items():
        contributes = manifest.get("contributes", {})
        names = []
        for registry, contribution in contributes.items():
            if registry == "objectKinds":
                names.append(
                    "objectKinds: " + ", ".join(f"`{kind}`" for kind in contribution)
                )
            else:
                names.append(f"`{registry}`")
        description = (
            manifest.get("description", {}).get("en") or manifest["title"]["en"]
        )
        kind = manifest["kind"]
        lines.append(
            f"| `{plugin_id}` | {kind} ({TIERS[kind]}) | {_cell(', '.join(names)) or '-'} "
            f"| {_cell(description)} |"
        )
    return "\n".join(lines)


def hooks_table():
    catalogue = json.loads(HOOK_CATALOGUE.read_text(encoding="utf-8"))["hooks"]
    lines = [
        "| hook | role | since | what |",
        "|---|---|---|---|",
    ]
    for hook in catalogue:
        notes = []
        if hook.get("called") is False:
            notes.append("not called by the core yet")
        if "via" in hook:
            notes.append(f"through `{hook['via']}`")
        note = f" ({'; '.join(notes)})" if notes else ""
        lines.append(
            f"| `{hook['name']}` | {hook['role']} | {hook['since']} "
            f"| {_cell(hook['description'])}{note} |"
        )
    return "\n".join(lines)


def release_notes():
    """The release notes of ``CHANGELOG.md``, newest first, without the file's own introduction."""
    text = CHANGELOG.read_text(encoding="utf-8")
    _, start, notes = text.partition(RELEASE_NOTES_START)
    if not start:
        raise PluginError(f"CHANGELOG.md has no {RELEASE_NOTES_START!r}")
    if not RELEASE_HEADING.search(notes):
        raise PluginError("CHANGELOG.md has no release heading '## X.Y.Z (YYYY-MM-DD)'")
    return notes.strip()


def latest_release():
    """``(version, date)`` of the newest release in ``CHANGELOG.md``."""
    match = RELEASE_HEADING.search(release_notes())
    return match.group(1), match.group(2)


def latest_release_heading():
    version, date = latest_release()
    return f"{version} ({date})"


#: A cell boundary: a pipe that is not escaped (a backslash-pipe stays inside its cell).
CELL = re.compile(r"(?<!\\)\|")


def _cells(line):
    return [cell.strip() for cell in CELL.split(line.strip())[1:-1]]


ROW = re.compile(r"^\|\s*`([A-Za-z]+)`\s*\|(.*)\|\s*$")


def check_registries(markdown, page):
    """The registry table of ``page`` against the schema and the data-file allowlist."""
    header = next(
        (line for line in markdown.splitlines() if line.startswith("| registry |")),
        None,
    )
    if header is None:
        raise PluginError(f"{page}: no table starting with '| registry |'")
    columns = _cells(header)
    data_column = columns.index("data file")
    listed, with_data = [], set()
    for line in markdown.splitlines():
        match = ROW.match(line)
        if not match:
            continue
        cells = _cells(line)
        if len(cells) != len(columns):
            raise PluginError(f"{page}: {len(cells)} cells, not {len(columns)}: {line}")
        listed.append(match.group(1))
        if cells[data_column] == "yes":
            with_data.add(match.group(1))
    expected = registry_names()
    if sorted(listed) != sorted(expected):
        missing = sorted(set(expected) - set(listed))
        extra = sorted(set(listed) - set(expected))
        raise PluginError(f"{page}: registries missing {missing}, unknown {extra}")
    if with_data != data_registries():
        raise PluginError(
            f"{page}: 'data file' says yes for {sorted(with_data)}, "
            f"manifests.DATA_REGISTRIES is {sorted(data_registries())}"
        )


FIELD_ROW = re.compile(r"^\|\s*`([$A-Za-z0-9]+)`\s*\|(.*)\|\s*$")


def check_manifest_fields(markdown, page):
    """The manifest field table of ``page`` against the manifest schema."""
    header = next(
        (line for line in markdown.splitlines() if line.startswith("| field |")),
        None,
    )
    if header is None:
        raise PluginError(f"{page}: no table starting with '| field |'")
    columns = _cells(header)
    required_column = columns.index("required")
    listed, required = [], set()
    for line in markdown.splitlines():
        match = FIELD_ROW.match(line)
        if not match:
            continue
        cells = _cells(line)
        if len(cells) != len(columns):
            raise PluginError(f"{page}: {len(cells)} cells, not {len(columns)}: {line}")
        listed.append(match.group(1))
        if cells[required_column] == "yes":
            required.add(match.group(1))
    schema = json.loads(MANIFEST_SCHEMA.read_text(encoding="utf-8"))
    expected = list(schema["properties"])
    if sorted(listed) != sorted(expected):
        missing = sorted(set(expected) - set(listed))
        extra = sorted(set(listed) - set(expected))
        raise PluginError(f"{page}: manifest fields missing {missing}, unknown {extra}")
    if required != set(schema["required"]):
        raise PluginError(
            f"{page}: 'required' says yes for {sorted(required)}, "
            f"the schema requires {sorted(schema['required'])}"
        )


GENERATED = {
    "<!-- generated: bundled-plugins -->": bundled_table,
    "<!-- generated: hooks -->": hooks_table,
    "<!-- generated: changelog -->": release_notes,
    "<!-- generated: latest-release -->": latest_release_heading,
}


def on_page_markdown(markdown, page, **kwargs):
    for marker, make in GENERATED.items():
        if marker in markdown:
            markdown = markdown.replace(marker, make())
    if "<!-- checked: registries -->" in markdown:
        check_registries(markdown, page.file.src_uri)
    if "<!-- checked: manifest -->" in markdown:
        check_manifest_fields(markdown, page.file.src_uri)
    return markdown
