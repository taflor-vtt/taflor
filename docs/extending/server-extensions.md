---
id: server-extensions
summary: "Extending the Taflor server with a Django app: the package, the descriptor, the registries, commands and relays for its plugin, enablement per game, URLs, models and the listener hooks."
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Server extensions { #server-extensions }

A server extension is an ordinary Django app, installed from pip, a git URL or a local path. It runs
with the server's full rights, talks to the core only through `taflor_server.api` and its
registries, and needs a restart to activate. What a host implements and calls, and which of it is
stable, is on [Host interface](reference/host.md). §9 of the [design
specification](https://lorebase.eu/taflor/taflor/src/branch/main/SPEC.md) describes the extension
descriptor, the hooks and the versioned server API.

[Your first server extension](first-server-extension.md) builds a complete one step by step:
progress clocks as an object kind with two commands, and the client plugin that draws them.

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
dependencies = ["taflor-server>=1.0.0.dev0"]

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
every game. `urls` is a URL module, mounted at `x/<id>/` below the table's URLs. The server
refuses unknown fields, and extras go in fields named `x-<name>`.

The server checks every descriptor at startup. A descriptor with a mistake, or an id that a bundled
plugin or another extension has, makes the extension *failed*. An `api` range without the server's
version, or a `protocol` list without its protocol, makes it *incompatible*. Such an extension
stays off: its URLs aren't mounted and no table lists it. The server still starts, logs a warning
and shows the reason on the management screen *Status*. Django has loaded the app all the same,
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
  is removed again, the management screen *Status* shows the reason, and the server keeps running.
- An `extension` that names no installed extension raises `LookupError` at startup, so a typo
  shows at once.
- An extension with a `plugin` counts only in the games that use the plugin: its object kinds,
  shapes, data-key policies and providers apply only there. A dice system belongs to a plugin of
  kind `system` and rolls in the games of that system. Elsewhere its objects are kept and sent
  unchanged, like those of a plugin that is off.

## Messages { #messages }

An extension and its plugin talk through namespaced messages `x.<id>.<name>`, where `<id>` is the
extension's id or the plugin its descriptor names. The plugin sends them with
[`ctx.messages`](reference/plugin-api.md#messages), the extension registers them with
`registry.messages`:

```python
registry.messages.register(
    "x.clocks.tick",
    tick,
    roles=["gm"],
    schema=TICK_SCHEMA,
    rate="10/s",
    extension="clocks",
)
```

Before a message reaches the extension, the server checks that the extension is on for the
table's game, that the sender's role is one of `roles`, that the socket stays within `rate` (10 a
second without one) and that the payload is at most 64 KiB and valid against `schema`. `schema` is
a JSON Schema as a dict, or the path of a file in the app's folder.

A message has one of two modes:

- `command` (the default): `handler(message)` is the authority. It gets the message's `type`,
  `payload`, `table`, `user` and `role`, and runs in one database transaction. It changes the table
  through the [operations](reference/server-api.md#operations) of `api`, which send each change to
  every open table, and returns a reply for the sender (JSON, at most 64 KiB) or None. It refuses
  with `api.ProtocolError(text, code="x.<id>.<reason>")`, and the transaction rolls back what it
  changed.
- `relay`: no handler. The server passes the message on to `to`, which is `all` (the sender too),
  `gm` or `others`, and keeps nothing.

The operations act as the game master and check no role, so `roles` and the handler decide who may
do what. `api.get_object` returns hidden objects too: a handler that players may call treats an
object with `hidden_from_players` as unknown, as the socket does.

## Enabled per game { #per-game }

An extension without `plugin` in its descriptor is on in every game. One with `plugin` is on
exactly in the games that have that plugin on. Its object kinds, shapes, data-key policies and
messages exist only there, and a message to it from another game is refused with
`plugin.disabled`. Its URLs are mounted for the whole server all the same.

The plugin names its extension in its manifest's `requires`, with `"type": "server-extension"`
([Manifest](reference/manifest.md)). A game can switch the plugin on only when the extension is
active on the server and its version is in the range. Otherwise the game's page says, for example,
"clocks needs the server extension clocks."

## URLs and views { #urls }

The module that `urls` names is mounted at `x/<id>/` below the server's URLs, on a standalone
instance at `/x/<id>/`. Its views are ordinary Django views. They run outside a table's socket, so
a view that changes a table checks the user first with `api.require_gm(table, user)` or the host's
roles ([Server API](reference/server-api.md#operations)).

## Models and migrations { #models }

An extension may have models and migrations like any Django app. On a standalone instance the
start after the install applies its migrations, and removing the extension can undo them after a
backup ([Server extensions](../hosting/extensions.md#remove) in the hosting part). Name your
tables after the app, as Django does by default, so they don't clash with the core's.

## Listener hooks { #hooks }

The core sends Django signals once a change has committed: a table created or deleted, an object
created, changed or deleted, a roll recorded and more. Connect receivers in `ready()`. The signals
come from every game, also from the games where an extension with `plugin` is off, so its receivers
ask `api.extension_enabled` first:

```python
@receiver(api.hooks.object_changed)
def count_moves(sender, obj, table_id, fields, **kwargs):
    if not api.extension_enabled(obj.table, "pbta"):
        return
    ...
```

[Server API](reference/server-api.md#hooks) lists them with their arguments.

## Installing and updating { #installing }

An instance admin installs an extension from a package index or a tagged git repository on the
management screen *Server extensions*, and the operator with `taflor extension install`, which also
takes a folder ([Server extensions](../hosting/extensions.md) in the hosting part). A new version is
a new install of the same app, and both take effect at the next restart. Publish each version
once and never change it: the instance's lock pins the version and the wheel's hash.
