"""Taflor's protocol package: versions, the JSON Schemas and the conformance scenarios.

The schemas are the normative definition of the wire protocol, the plugin manifest and the sheet
protocol (SPEC §6.1, §6.10). This module only locates and loads them; validating needs the
optional ``jsonschema`` package (see :func:`validator`).
"""

import json
from functools import cache
from pathlib import Path

__all__ = [
    "API_VERSION",
    "__version__",
    "BASE_URI",
    "PROTOCOL_VERSION",
    "capabilities",
    "conformance_dir",
    "conformance_system_dir",
    "load_schemas",
    "scenarios",
    "schema",
    "schema_dir",
    "validator",
]

#: The product version (scripts/version.py keeps it equal to VERSION in the repository root).
__version__ = "0.13.0.dev0"

#: The wire protocol version (SPEC §6.2). Version 2 was Taflor's first. Version 3 names every
#: plugin's registry entries and object kinds ``<plugin>:<name>`` (SPEC §3.6, §7.7).
PROTOCOL_VERSION = 3

#: The plugin API version (SPEC §3.7). Pre-release: no API has been published yet.
API_VERSION = "1.0.0"

#: Every schema's ``$id`` starts with this.
BASE_URI = "https://taflor.org/schemas/"


def _root(name):
    # Installed wheel: the folders sit inside the package. Source checkout: next to it.
    here = Path(__file__).resolve().parent
    for candidate in (here / name, here.parent / name):
        if candidate.is_dir():
            return candidate
    raise FileNotFoundError(f"taflor_protocol: folder {name!r} not found")


def schema_dir():
    return _root("schemas")


def conformance_dir():
    return _root("conformance")


def conformance_system_dir():
    """The folder of the ``conformance`` system plugin, which the scenarios' documents belong
    to (conformance/FORMAT.md, Fixture)."""
    return conformance_dir() / "system"


@cache
def load_schemas():
    """All schemas, keyed by ``$id``."""
    schemas = {}
    for path in sorted(schema_dir().rglob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        schemas[data["$id"]] = data
    return schemas


def schema(name):
    """One schema by ``$id`` or by its path below BASE_URI, e.g. ``"manifest/v2.json"``."""
    schemas = load_schemas()
    return schemas[name if name in schemas else BASE_URI + name]


def scenarios(version=PROTOCOL_VERSION):
    """The conformance scenarios of protocol ``version`` (SPEC §13.2) as ``(path, scenario)``,
    sorted by capability and name. Reading YAML needs ``pyyaml``: install
    ``taflor-protocol[scenarios]``."""
    import yaml

    folder = conformance_dir() / f"v{version}"
    return [
        (path, yaml.safe_load(path.read_text(encoding="utf-8")))
        for path in sorted(folder.glob("*/*.yaml"))
    ]


@cache
def server_hooks():
    """The server hook catalogue (SPEC §9.3), ``data/server-hooks.json``, keyed by name."""
    data = json.loads((_root("data") / "server-hooks.json").read_text(encoding="utf-8"))
    return {entry["name"]: entry for entry in data["hooks"]}


@cache
def capabilities():
    """The capability catalogue (SPEC §6.4) as a dict keyed by capability name."""
    data = json.loads((_root("data") / "capabilities.json").read_text(encoding="utf-8"))
    return {entry["name"]: entry for entry in data["capabilities"]}


def validator(name):
    """A ``jsonschema`` validator for one schema, with every other schema resolvable by ``$ref``."""
    from jsonschema import Draft202012Validator
    from referencing import Registry, Resource

    registry = Registry().with_resources(
        (uri, Resource.from_contents(contents))
        for uri, contents in load_schemas().items()
    )
    return Draft202012Validator(
        schema(name),
        registry=registry,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
