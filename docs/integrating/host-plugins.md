---
id: host-plugins
summary: Shipping a host's own table plugins (system plugin, skins, panels) with TABLE_HOST_PLUGIN_DIRS, bundled like Taflor's base plugins, served by the same finder, on for every table, no id taken twice.
kind: how-to
since: 0.6.0
applies_to: pre-release
---

# Shipping a host's own plugins { #host-plugins }

A host that runs Taflor inside its own site (preconfigured mode) usually brings plugins of its
own: a system plugin with its dice hooks and overlays, a skin for each of its settings, panels.
They ship with the host's code, not as installs, so they are bundled plugins like Taflor's base
plugins (SPEC §2.3, §2.5).

## The setting { #setting }

List the directories that hold the host's plugins in the Django settings:

```python
TABLE_HOST_PLUGIN_DIRS = [BASE_DIR / "platform_table" / "table_plugins"]
```

Each folder in such a directory is one plugin, with its `table-plugin.json`, as in
[Client plugins](../extending/plugins.md#folder). The folder name is the plugin's `id`. Folders
whose name starts with `_` or `.` are skipped.

The server reads Taflor's bundled plugins and the host's together when it starts, and from then on
they are one set:

- Every manifest gets the same checks: manifest version 2, a `protocol` list (if there is one)
  that names the server's version, data files and `dataSchema` files inside the plugin.
- They are ordered together (`requires` and `loadAfter` first, then the kind, then the id), so a
  host plugin may require one of Taflor's, `dice` for example.
- Their ids are stored as `<plugin>:<name>`, mount entries and tools included, as every plugin's.
  A bare id is the core's.
- All of them are on in every game until its lock switches them off (the game's page in the
  management screens), except those the operator's policy requires.
- The client trusts them as it trusts Taflor's: kind hooks such as `attach`, and the core's labels
  as a fallback for their own.

## What stops the server { #errors }

The server refuses to start, with one line per problem, when:

- a directory in `TABLE_HOST_PLUGIN_DIRS` doesn't exist, or the setting is not a list
- a host plugin has the id of one of Taflor's bundled plugins, or two host plugins share an id.
  Pick ids that name the host, such as `platform` and `skin-platform`.
- a manifest fails a check, or a plugin requires one that is in neither set.

## Secrets on objects { #secrets }

A plugin can keep data on objects that only the game master gets, with
[`dataPolicies`](../extending/reference/manifest.md#data-policies) in its manifest. A host has to know
four things about them:

- An entry with `when` covers only tokens with that source. `api.source_removed(ref)` takes the
  source from the tokens, so the entry no longer applies and the players receive the key with the
  same message. A secret shouldn't depend on `when` alone.
- The host and the server extensions may keep data under their own ids in `data.ext`, and players
  get it. If a plugin has the same id, such as `platform`, everything under it goes to the game
  master only while the game doesn't load the plugin, the host's own data included. This also
  holds after the plugin was uninstalled, with or without its data, until the game loads it
  again. So give a plugin another id than the host and the extensions if they keep data on
  objects.
- A plugin in `TABLE_HOST_PLUGIN_DIRS` is never installed or uninstalled. Once its directory is
  gone, the server doesn't know the plugin any more. If it had the host's or an extension's id, players
  get what it left on objects. Delete secrets before you take out such a plugin.
- The server remembers removed plugins per instance, and per game for a game's own install. A game
  imported on another instance, or a table cloned into another game, goes by what is known there. If the
  plugin shared its id with the host or an extension and was never installed there, players get its
  data. Install the plugin there before the import or the clone. It doesn't have to be switched on,
  and its data stays with the game master even if you remove it again afterwards.

## Marker styles { #marker-styles }

A host plugin's marker styles need a data file that names the group of each one
([Marker styles need a data file](../extending/reference/registries.md#marker-groups)). The server
starts without it, but it refuses markers of these styles, and `manage.py check` reports
`taflor_server.W002` with the plugin and the names.

## Serving { #serving }

The host already lists `taflor_server.bundled.BundledPluginsFinder` in `STATICFILES_FINDERS`. It
serves the host's plugins too, under `table/plugins/<id>/`, and `collectstatic` copies them with
Taflor's. The page config's `plugins`, the import map and the preloads list them like the others.
Another plugin imports a host plugin's entry as `@plugin/<id>/<entry>`.

To show a host skin, the host's `page_config` names it in `host.theme.skin`, by its id
(`skin-platform:harbour`).

## Bundles { #bundles }

Without `DEBUG`, a code plugin runs its bundle in `_bundle/` when the bundle is fresh, and its
source modules otherwise, with the check warning `taflor_server.W001`. Build the bundles of the
host's plugins with Taflor's bundler, from a checkout of the Taflor version the host pins:

```sh
npm ci --ignore-scripts --prefix scripts/bundle
node scripts/bundle/bundle-plugins.mjs --plugins /path/to/platform_table/table_plugins
```

The bundler writes `_bundle/` into each code plugin's folder. Its imports of Taflor's plugin
entries (`@plugin/dice/main.js`) stay external, as between Taflor's own plugins. A source changed
after the build makes the bundle stale, and the server runs the sources again until the next
build. `--check` fails unless every `_bundle/` equals a fresh build, which suits a CI job.
