---
id: server-extensions
summary: Extending the Taflor server with Django apps. Placeholder until milestone M4.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Server extensions { #server-extensions }

!!! note "Not complete yet"
    Server extensions arrive with milestone M4, together with the "first server extension"
    tutorial. So far the server reads and checks their descriptors, mounts their URLs, has the
    registries and the listener hooks, and a standalone instance installs them with `taflor
    extension`. Messages and the management screen follow.

A server extension is an ordinary Django app, installed from pip, a Git URL or a local path. It runs
with the server's full rights, talks to the core only through `taflor_server.api` and its
registries, and needs a restart to activate. What a host implements and calls, and which of it is
stable, is on [Host interface](reference/host.md). §9 of the [design
specification](https://lorebase.eu/taflor/taflor/src/branch/main/SPEC.md) describes the extension
descriptor, the hooks and the versioned server API.

## Packaging { #packaging }

An extension is a Python package with a `pyproject.toml`. A standalone instance installs it with
`taflor extension install` from the package index, a git tag or a folder
([Server extensions](../hosting/extensions.md) in the hosting part). The package names its Django
app in the entry-point group `taflor.extensions`, so the install knows what to put into
`INSTALLED_APPS`:

```toml
[project]
name = "pbta-table"
version = "1.2.0"
dependencies = ["taflor-server>=0.13.0.dev0"]

[project.entry-points."taflor.extensions"]
pbta = "pbta_table"
```

The install builds a wheel from a git or folder source with `uv build`, so any build backend
works. It installs the extension's dependencies only as wheels, never from source, and leaves out
those that Taflor's own packages already satisfy. A dependency on another version of one of them,
such as `Django<6`, refuses the install. A pure-Python extension with few dependencies installs
everywhere. One with compiled code of its own needs wheels on the package index or a derived image.

## The descriptor and its check { #descriptor }

An extension's `AppConfig` carries the descriptor `table_extension`:

```python
class PbtaConfig(AppConfig):
    name = "pbta_table"
    table_extension = {
        "id": "pbta",
        "version": "1.2.0",
        "api": ">=1.0,<2",
        "protocol": [3],
        "plugin": "pbta",
        "urls": "pbta_table.urls",
    }
```

`id`, `version`, `api` and `protocol` are required. `id` shares one namespace with the plugin ids.
`api` is a PEP 440 range of the [server API's version](reference/server-api.md#version), and
`protocol` lists the table protocol versions the extension works with. `plugin` names the plugin it
belongs to: the extension is then on in exactly the games that use that plugin, and otherwise in
every game. `urls` is a URL module, mounted at `x/<id>/` below the table's URLs. Unknown fields are
refused, and extras go in fields named `x-<name>`.

The server checks every descriptor at startup. A descriptor with a mistake, or an id that a bundled
plugin or another extension has, makes the extension *failed*. An `api` range without the server's
version, or a `protocol` list without its protocol, makes it *incompatible*. Such an extension
stays off: its URLs aren't mounted and no table lists it. The server still starts, logs a warning
and shows the reason on the management screens' dashboard. Django has loaded the app all the same,
since it is in `INSTALLED_APPS`.

## The registries { #registries }

An extension adds to the core through the registries of `api.registry`, in its `AppConfig.ready`.
Each call names the extension with `extension`, its descriptor's `id`:

```python
from django.apps import AppConfig


class PbtaConfig(AppConfig):
    name = "pbta_table"
    table_extension = {...}

    def ready(self):
        from taflor_server import api

        registry = api.registry
        registry.object_kinds.register(
            "pbta:clock",
            {"defaults": {"width": 64, "height": 64, "data": {"segments": 4, "filled": 0}}},
            schema=CLOCK_SCHEMA,
            clean=clean_clock,
            extension="pbta",
        )
        registry.data_policies.register(
            registry.DataKeyPolicy("pbta:clock", "secret", writable_by="gm", visible_to="gm"),
            extension="pbta",
        )
        registry.object_shape.register(clock_meta, extension="pbta")
```

[Server API](reference/server-api.md#registry) lists what each registry takes. The rules are the
same for all of them:

- An extension that isn't active registers nothing. Its `ready()` runs all the same, and the
  registries leave out what it registers and log it.
- An entry belongs to the extension that registers it. A name the core or another extension has
  already is a conflict, and so is a name outside the extension's own: object kinds are
  `<id>:<name>`, capabilities `<id>.<name>`, where `<id>` is the extension's id or the plugin its
  descriptor names. A conflict fails the extension that registers it. Everything it registered
  goes again, the dashboard shows the reason, and the server keeps running.
- An `extension` that names no installed extension raises `LookupError` at startup, so a typo
  shows at once.
- An extension with a `plugin` counts only in the games that use the plugin: its object kinds,
  shapes, data-key policies and providers apply only there. A dice system belongs to a plugin of
  kind `system` and rolls in the games of that system. Elsewhere its objects are kept and sent
  unchanged, like those of a plugin that is off.

