"""The public surface of the server API as JSON, for scripts/api_surface.py.

Runs in server/'s environment (``uv run python ../scripts/api_surface_server.py``) and prints
``{"version": API_VERSION, "entries": {key: {"text", "params"}}}``: every name in the
``__all__`` of ``taflor_server.api`` (SPEC §9.4), with the public names of the modules it
exports (``registry``, ``docs``, ``hooks``, ...), and the host interface of
``taflor_server.host`` that a host implements (docs/extending/reference/host.md). Functions and
methods carry their signature, with the parameters as ``params`` so that the gate can tell a new
optional parameter from a breaking change. Constants carry their value.
"""

import ast
import dataclasses
import enum
import inspect
import json
import os
import re
import sys
import types

import annotationlib

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "taflor_server.testing.settings")

import django  # noqa: E402

django.setup()

from taflor_server import api, host  # noqa: E402

ADDRESS = re.compile(r" at 0x[0-9a-f]+")
SIMPLE = (str, int, float, bool, type(None), bytes)

entries = {}


def clean(text):
    return ADDRESS.sub("", text)


def value_text(value):
    if isinstance(value, enum.Enum):
        return f"{type(value).__qualname__}.{value.name} = {value.value!r}"
    if isinstance(value, SIMPLE):
        return repr(value)
    if isinstance(value, (tuple, list, frozenset, set, dict)):
        try:
            if isinstance(value, (frozenset, set)):
                return f"{type(value).__name__}({sorted(value, key=repr)!r})"
            return clean(repr(value))
        except Exception:  # an unorderable set: its type is enough
            pass
    return f"<{type(value).__module__}.{type(value).__qualname__}>"


def signature(callable_):
    try:
        sig = inspect.signature(
            callable_, annotation_format=annotationlib.Format.STRING
        )
    except (TypeError, ValueError):
        return None, None
    params = [
        [
            name,
            param.kind.name,
            param.default is not inspect.Parameter.empty,
            clean(str(param)),
        ]
        for name, param in sig.parameters.items()
    ]
    return clean(str(sig)), params


def add(key, text, params=None):
    entries[key] = {"text": text, "params": params}


def ours(obj):
    return (getattr(obj, "__module__", "") or "").startswith("taflor_server")


def add_function(key, function):
    text, params = signature(function)
    prefix = "async def" if inspect.iscoroutinefunction(function) else "def"
    add(key, f"{prefix} {key.rsplit('.', 1)[-1]}{text or '(...)'}", params)


def add_class(key, cls):
    bases = ", ".join(
        f"{base.__module__}.{base.__qualname__}"
        for base in cls.__bases__
        if base is not object
    )
    add(key, f"class {cls.__qualname__}({bases})")
    fields = getattr(cls, "__dataclass_fields__", {})
    annotations = annotationlib.get_annotations(cls, format=annotationlib.Format.STRING)
    for name, field in fields.items():
        if name.startswith("_"):
            continue
        has_default = (
            field.default is not dataclasses.MISSING
            or field.default_factory is not dataclasses.MISSING
        )
        annotation = annotations.get(name, "")
        add(
            f"{key}.{name}",
            f"{name}: {annotation}",
            [[name, "FIELD", has_default, annotation]],
        )
    for name, annotation in annotations.items():
        if name.startswith("_") or name in fields:
            continue
        add(f"{key}.{name}", f"{name}: {annotation}")
    # typing.Protocol puts an ``__init__`` of its own on every protocol class.
    protocol = getattr(cls, "_is_protocol", False)
    for name, member in vars(cls).items():
        if name.startswith("_") and name not in ("__init__", "__call__"):
            continue
        if name in fields or name in annotations:
            continue
        if isinstance(member, (staticmethod, classmethod)):
            add_function(f"{key}.{name}", member.__func__)
        elif inspect.isfunction(member):
            if name == "__init__" and (fields or protocol):
                continue  # the dataclass's own (its fields say it all), or the protocol's
            add_function(f"{key}.{name}", member)
        elif isinstance(member, property):
            add(f"{key}.{name}", f"property {name}")
        elif inspect.isclass(member):
            add_class(f"{key}.{name}", member)
        else:
            add(f"{key}.{name}", f"{name} = {value_text(member)}")


def add_instance(key, value):
    """An object of a class of the core (a registry): its type and its public methods."""
    cls = type(value)
    add(key, f"<{cls.__module__}.{cls.__qualname__}>")
    for name in dir(cls):
        if name.startswith("_"):
            continue
        member = inspect.getattr_static(cls, name)
        if inspect.isfunction(member):
            add_function(f"{key}.{name}", member)
        elif isinstance(member, property):
            add(f"{key}.{name}", f"property {name}")


def defined_names(module):
    """The public names a module without ``__all__`` defines itself, from its source."""
    tree = ast.parse(inspect.getsource(module))
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names += [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return [n for n in names if not n.startswith("_") and n != "logger"]


def add_name(key, value):
    if isinstance(value, types.ModuleType):
        add_module(key, value)
    elif inspect.isclass(value):
        add_class(key, value)
    elif inspect.isfunction(value) or inspect.isbuiltin(value):
        add_function(key, value)
    elif ours(type(value)):
        add_instance(key, value)
    else:
        add(key, f"{key.rsplit('.', 1)[-1]} = {value_text(value)}")


def add_module(key, module):
    names = getattr(module, "__all__", None)
    if names is None:
        names = defined_names(module)
    add(key, f"module {module.__name__}")
    for name in sorted(names):
        add_name(f"{key}.{name}", getattr(module, name))


for name in sorted(api.__all__):
    add_name(name, getattr(api, name))

# The host interface (``taflor_server.host``): the classes it defines, which a host implements
# or receives.
for name in defined_names(host):
    value = getattr(host, name)
    if inspect.isclass(value) and value.__module__ == host.__name__:
        add_class(f"host.{name}", value)

json.dump(
    # The server API has a version since 0.13.0; the releases before count as 0.0.0.
    {
        "version": getattr(api, "API_VERSION", "0.0.0"),
        "entries": dict(sorted(entries.items())),
    },
    sys.stdout,
    indent=1,
)
sys.stdout.write("\n")
