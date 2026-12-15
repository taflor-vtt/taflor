---
id: first-server-extension
summary: "A first server extension: progress clocks as an object kind with two commands on the server and a client plugin that draws them, installed on a standalone instance and used at a table."
kind: tutorial
since: 1.0.0
applies_to: pre-release
---

# Your first server extension { #first-server-extension }

This tutorial builds `clocks`, progress clocks for the table. A clock is a circle of 4, 6 or 8
segments, and the [game master](../glossary.md#game-master) fills one segment after the other, for
example while the guards search the harbour. The players see each segment fill, but they can't
change a clock.

The work has two halves. A [server extension](../glossary.md#server-extension), the Python package
`taflor-clocks` with the Django app `clocks_table`, adds the object kind `clocks:clock` and two
commands that create and fill clocks. A [client plugin](plugins.md), `clocks`, draws the clocks
and puts the commands into the context menus. The plugin can't do it alone: a plugin can't create
or change objects in plugin API 1.0, so it asks its extension through
[messages](reference/plugin-api.md#messages). The finished example is in the repository under
`docs/examples/extensions/clocks/` and `docs/examples/plugins/clocks/`.

You need a standalone instance where you are the instance admin and the game master of a game, for
example one [on your own computer](../hosting/docker.md#local), a text editor and `zip`. Read
[Your first plugin](first-plugin.md) first if you haven't written a plugin yet.

## The two folders { #folders }

```text
extensions/clocks/              the server extension
├── pyproject.toml              the package
└── clocks_table/               the Django app
    ├── __init__.py
    ├── apps.py                 the descriptor, and what the app registers
    ├── clocks.py               the clock kind and the two commands
    └── clock.schema.json       what a clock's data may hold

plugins/clocks/                 the client plugin
├── table-plugin.json           the manifest
├── main.js                     draws the clocks, adds the menu entries
├── data/clock.schema.json      the same schema as the extension's
├── i18n/en.json, i18n/de.json  the texts
└── tests/test_clocks.mjs       its tests
```

The extension's id and the plugin's id are both `clocks`. Extensions and plugins share one
namespace of ids, and an extension may take the id of the plugin it belongs to.

## The package { #package }

`pyproject.toml`:

```toml
--8<-- "extensions/clocks/pyproject.toml"
```

`dependencies` names the Taflor versions the extension works with. Taflor's own packages are
already on the server, so the install leaves them out, and a range they don't fit refuses the
install. The entry point in the group `taflor.extensions` names the Django app, so the install
knows what to load. `[build-system]` names setuptools, which builds the wheel, and
`package-data` takes the schema file into it.

## The descriptor { #descriptor }

`clocks_table/apps.py`:

```python
--8<-- "extensions/clocks/clocks_table/apps.py"
```

`table_extension` is the [descriptor](server-extensions.md#descriptor). `api` is the range of the
[server API](reference/server-api.md#version) the extension uses, `protocol` the table protocol
versions it works with. `plugin` ties the extension to the plugin `clocks`: it is on exactly in the
games that have that plugin on, and its kind and its commands exist only there.

`ready()` registers the extension's parts in the [registries](server-extensions.md#registries) of
`api.registry`, each with `extension="clocks"`. It imports `taflor_server.api` and `clocks.py`
inside the method: Django imports `apps.py` before the models are ready, and `api` needs them.

## The clock kind { #kind }

`clocks_table/clocks.py`:

```python
--8<-- "extensions/clocks/clocks_table/clocks.py"
```

`KIND` is `<plugin>:<name>`, the same name the plugin gives its kind. Its server half registered
here takes the place of the manifest's entry on the server. `SPEC` has the same fields as the
manifest, without `dataSchema`: the size, the default data and what players may change, which is
nothing. `SCHEMA` comes from `clock.schema.json`:

```json
--8<-- "extensions/clocks/clocks_table/clock.schema.json"
```

The server checks the data of every new or changed clock against it. `clean` adds a rule a schema
can't express: a clock never has more segments filled than it has segments. It runs on every
change of a clock, whoever makes it, and refuses with a `ProtocolError`. Its code starts with
`x.clocks.`, as every error code of the extension does.

## The commands { #commands }

`add` and `tick` in `clocks.py` are the handlers of the two messages `x.clocks.add` and
`x.clocks.tick`. `ready()` registers them as commands: the server checks the sender's role
(`roles=["gm"]`), the rate and the payload against its schema, then runs the handler in one
database transaction. A handler gets a `message` with `payload`, `table`, `user` and `role`. It
changes the table through the [operations](reference/server-api.md#operations) of `api`, which
send the change to every open table, and it returns a reply for the sender.

`add` creates a clock centred where the game master clicked. `tick` fills one segment (`by` 1) or
clears one (`by` -1), and refuses with `x.clocks.full` or `x.clocks.empty` when there is none left
to fill or clear. A refusal rolls back what the handler changed. `tick` reads the clock, adds to
it and writes it back, so it takes the table's lock first (`api.table_lock`): two game masters who
tick at once then wait for each other, and neither tick is lost.

These commands are for the game master only, who sees every object. `api.get_object` gives hidden
objects too, so a command for players refuses an object with `hidden_from_players` as
`object.unknown` ([Messages](server-extensions.md#messages)).

## The plugin { #plugin }

`table-plugin.json`:

```json
--8<-- "plugins/clocks/table-plugin.json"
```

`contributes.objectKinds` declares the kind `clock` as [Object kinds](object-kinds.md) describes,
with the same fields as `SPEC` and the same schema file: the browser reads the kind from the
manifest, the server from the extension. `requires` names the server extension, so a game can
switch the plugin on only when the server has `clocks` 1.x. `permissions` tells the instance admin
at the install that the plugin sends messages.

`main.js`:

```js
--8<-- "plugins/clocks/main.js"
```

`Clock` draws a clock as SVG, a path per segment. The kind's `menu` gives the game master two
entries on a clock, and `ctx.ui.contextMenu` adds three to the empty table's menu, one per size.
Each entry sends a command with `ctx.messages.send`, which puts the plugin's id in front of the
name: `send("tick", …)` sends `x.clocks.tick`. The plugin doesn't redraw anything itself. The
server changes the clock, the change reaches every table, and the table renders the clock again.
A refusal rejects the promise with the refusal's code, which the plugin shows as a notice.

`i18n/en.json`:

```json
--8<-- "plugins/clocks/i18n/en.json"
```

## Installing the extension { #install-extension }

On the server, as the user the instance runs as, install the extension from its folder:

```sh
taflor extension install path:/path/to/clocks
```

It prints `Installed taflor-clocks 1.0.0 as clocks_table.` Taflor builds a wheel from the folder
and installs it with its dependencies into the extensions' environment ([Server
extensions](../hosting/extensions.md#install) in the hosting part). With Docker, copy the folder
into the container first, for example with `docker compose cp clocks taflor:/tmp/clocks`, and run
the command with `docker compose exec taflor` in front, with `path:/tmp/clocks`.

The extension loads at the next start. Every management screen now shows the banner "Restart
required", whose button *Restart now* restarts the server ([Restarting](../hosting/extensions.md#restart)).
Afterwards *Server extensions* in the management interface lists `clocks_table` as `active`.

Once you publish the package, on PyPI or as a tagged git repository, an instance admin installs it
on that screen without a shell, with a source such as `pip:taflor-clocks==1.0.0` or
`git+https://codeberg.org/you/taflor-clocks@v1.0.0`.

The finished example is released in [taflor/plugins](https://lorebase.eu/taflor/plugins) as the
wheel [`taflor_clocks-1.0.0-py3-none-any.whl`](https://lorebase.eu/taflor/plugins/releases/download/taflor-clocks%401.0.0/taflor_clocks-1.0.0-py3-none-any.whl),
under the tag `taflor-clocks@1.0.0`. The registry lists no server extensions. To try the example
without building it, check out that tag of the repository on the server and install its folder
`extensions/clocks`, for example with
`taflor extension install path:/srv/taflor-plugins/extensions/clocks`
([Installing an extension](../hosting/extensions.md#install)).

![The screen Server extensions with clocks_table 1.0.0 active](img/clocks-extension-screen.png)

## Installing the plugin { #install-plugin }

Pack the plugin as a zip, in the folder above it, install it on the instance and switch it on in
your game:

```sh
zip -r clocks.zip clocks -x 'clocks/tests/*'
taflor plugin install clocks.zip --trust-code
taflor plugin enable clocks --game <game key>
```

A plugin with code goes onto the whole instance, so the instance admin installs it, here or under
*Manage > Plugins > Install a plugin* ([Installing plugins](../hosting/plugins.md)). The review
shows the tier *T3 module* and lists the requirement and the permission. The code runs in the
table page with the rights of everyone who opens it, and `--trust-code` says that you trust it. Then the game master
switches it on in the section *Plugins* of the game's page ([Managing a
game](../using/managing-a-game.md#plugins)). A game can switch it on only while the server runs
the extension `clocks` 1.x. Otherwise Taflor refuses with "clocks needs the server extension
clocks."

The registry lists the finished plugin too, released as
[`clocks-1.0.0.zip`](https://lorebase.eu/taflor/plugins/releases/download/clocks%401.0.0/clocks-1.0.0.zip). An instance admin installs it
from the registry under *Manage > Plugins > Install a plugin* ([The
registry](../hosting/plugins.md#registry)) instead of the zip you packed.

## At the table { #table }

Reload the table. As the game master, right-click an empty spot of the table and choose *Add a
clock with 6 segments*. Right-click the clock and choose *Fill a segment*: the first segment turns
red, at your table and at your players'. *Clear a segment* takes it back. Players see the clocks
and every change, and their context menu has no clock entries.

![A clock with three of six segments filled, and its context menu with Fill a segment and Clear a segment](img/clocks-table.png)

## Changing it { #changes }

A change to the plugin works as in [Your first plugin](first-plugin.md#changes): a new version or
a development link.

A change to the extension's Python code takes effect at the next start. Install the folder again
with the same command and restart. While you work on it, you can skip the reinstall: install the
package into Taflor's own Python environment in editable mode, `uv pip install -e /path/to/clocks`,
and name the app in the [operator file](../glossary.md#operator-file) `taflor.toml`, under
`[extensions] enabled = ["clocks_table"]`. Each restart of `taflor serve` then loads the folder as
it is.

## Next steps { #next }

- [Server extensions](server-extensions.md) has the descriptor, the registries, messages, models
  and the rules for extensions with a plugin.
- [Server API](reference/server-api.md) lists the operations and registries of `taflor_server.api`.
- [Server extensions](../hosting/extensions.md) in the hosting part covers installing, updating
  and removing extensions on an instance.
- [Testing a plugin](testing.md) checks the plugin's half. `clocks/tests/test_clocks.mjs` is such
  a test.
