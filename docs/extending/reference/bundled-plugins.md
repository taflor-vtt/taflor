---
id: bundled-plugins
summary: The plugins bundled with Taflor, with their kind, tier and what they contribute, generated from their manifests.
kind: reference
since: 0.3.0
applies_to: pre-release
---

# Bundled plugins { #bundled-plugins }

These plugins ship with Taflor in `server/taflor_server/plugins/` and are on for every table.
They are written with the same registries and `ctx` as any other plugin, and their ids are
`<plugin>:<name>` like any plugin's (`token-frames:crystal`, the kind `markers:marker`). Only
bundled plugins may use the core-only object kind fields. Each folder is a worked example, with
its tests in `tests/`.

The table is generated from their manifests when the docs are built, and a test holds it to the
server's list (`bundled.plugin_ids()`), so it always matches the release.

<!-- generated: bundled-plugins -->

`?safe` (GM only) starts a table with the bundled plugins alone, `?safe=all` without any.

`sea-pack`, the seafaring content of 15 catalogues in one plugin, is the reference for plugins
that contribute to several registries.
