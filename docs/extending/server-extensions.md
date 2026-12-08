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
    tutorial. So far the server reads and checks their descriptors and mounts their URLs. The
    registries, the installs and the management screen follow.

A server extension is an ordinary Django app, installed from pip, a Git URL or a local path. It runs
with the server's full rights, talks to the core only through `taflor_server.api` and its
registries, and needs a restart to activate. What a host implements and calls, and which of it is
stable, is on [Host interface](reference/host.md). §9 of the [design
specification](https://lorebase.eu/taflor/taflor/src/branch/main/SPEC.md) describes the extension
descriptor, the hooks and the versioned server API.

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

