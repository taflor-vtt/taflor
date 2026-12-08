---
id: publishing
summary: "Publishing a plugin: the release archive, versions that never change, a GitHub release, a manifest URL for updates, a catalogue of several plugins, and how hashes make an install verified."
kind: how-to
since: 0.11.0
applies_to: pre-release
---

# Publishing a plugin { #publishing }

An instance admin installs plugins from a zip file, a GitHub repository, the URL of a manifest or a
catalogue, as far as the instance's install policy allows each source ([Installing
plugins](../hosting/plugins.md)). A game master installs content and skins into their own game the
same way. This page is about preparing a plugin for those sources.

## The release archive { #archive }

A release is a zip of the plugin's folder. `table-plugin.json` lies at the top of the archive, or
inside one folder that holds everything, which the install strips:

```sh
zip -r sea-patterns-1.0.0.zip sea-patterns -x 'sea-patterns/tests/*'
```

- Leave the tests out. JavaScript outside the `frames` folder makes a plugin T3, and admins would
  have to trust code they don't need.
- Files and folders whose names start with a dot, such as `.gitignore` or `.github/`, are left out
  at install, but still count against the limits.
- A client plugin ships its code bundled into one module per entry ([Shipping one
  module](plugins.md#bundling)).
- The archive may have at most 2,000 entries and 200 MB unpacked, and no entry may be compressed
  more than 100 times. The instance's `plugins.max_archive_mb`, 50 MB by default, caps the archive
  itself.
- Symlinks, absolute paths, `..`, backslashes and names that collide when case is ignored are
  refused.

[Testing a plugin](testing.md) runs the same checks of the manifest and the files that the install
runs, before you publish.

## Versions { #versions }

An instance keeps every installed version and refuses a second archive of the same `id` and
`version` with other bytes. Each change to a published plugin needs a new version number. Use
semver: a new minor version for new entries or features, a new major one when something a game
relies on goes away or changes its meaning. Games stay on their version until their game master or
an admin moves them, and a system's documents migrate only then ([Migrations](systems.md#migrations)).

A plugin keeps its `id` for good. Tables store what it contributes as `<id>:<name>`, so a new id
is a new plugin, and the tables lose what they used of the old one.

## Sources { #sources }

| source | what the admin gives | updates |
|---|---|---|
| zip | the archive, uploaded | none: the admin uploads the next version |
| GitHub | `owner/repo` or `owner/repo@tag` | the newest release |
| manifest URL | the URL of the plugin's manifest | the version the manifest names |
| catalogue | a plugin from a catalogue the instance lists | the newest version in the catalogue |

### GitHub { #github }

For `owner/repo@tag`, Taflor takes the release of that tag, without a tag the latest release. From
the release it takes the first `.zip` asset that holds a `table-plugin.json`, trying at most three,
and otherwise the source archive of the tag's commit. Attach the release archive to the release, so
the install gets the plugin without its tests and sources.

### Manifest URL { #manifest-url }

Publish the newest manifest at a fixed URL, with three fields for updates:

```json
"manifest": "https://example.org/sea-patterns/table-plugin.json",
"download": "https://example.org/sea-patterns/sea-patterns-1.1.0.zip",
"sha256": "<the archive's SHA-256 as hex>"
```

Taflor reads the manifest at the URL, downloads `download` and checks it against `sha256`. For an
update check it reads the URL again. Replace the manifest at the URL with each release, and keep the
old archives where they are.

### Catalogue { #catalogue }

A catalogue lists several plugins in one JSON file. An admin adds its URL to `plugins.catalogs` in
`taflor.toml` ([Settings](../hosting/settings-reference.md)) and then picks plugins from it:

```json
{
  "plugins": [
    {
      "id": "sea-patterns",
      "versions": [
        {
          "version": "1.0.0",
          "manifest": "https://example.org/sea-patterns/1.0.0/table-plugin.json",
          "sha256": "<the archive's SHA-256 as hex>",
          "api": "^1.0",
          "tier": "content"
        }
      ]
    }
  ]
}
```

Each version needs `version`, an `https` URL of its manifest, whose `download` points at the
archive, and the archive's hash. The catalogue leaves out entries without them. `api` and `tier`
are shown to the admin before the install, which computes the tier again from the files.

## Hashes { #hashes }

An install is verified when a manifest or a catalogue gave the archive's SHA-256 and the download
matched it. A zip upload, or a GitHub release without a hash, is trusted on first use: the instance
records the hash it saw and refuses other bytes for that version later. The review screen shows
which of the two applies.

```sh
sha256sum sea-patterns-1.0.0.zip
```

Taflor's own releases list the example plugins' archives with their hashes in `SHA256SUMS`
([Examples](examples/index.md)).
