---
id: publishing
summary: "Publishing a plugin: the release archive, versions that never change, a GitHub release, a manifest URL for updates, a catalogue of several plugins, how hashes make an install verified, and getting listed in the Taflor registry."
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

A release can also carry a manifest of its own, for exactly that version. The manifest inside the
archive can't name the archive's hash, so attach a second file to the release, `<id>-<version>.json`
next to `<id>-<version>.zip`: the manifest of that version plus `download`, the URL of the zip
asset, and `sha256`, the zip's hash. `manifest` in it may name the fixed URL of the newest
manifest, for update checks. The URL of the attached file installs that one version and never
changes, and a registry entry may name it as a version's `manifest`
([Plugin registry](reference/plugin-registry.md#entry)). A repository with several plugins tags
each release `<id>@<version>`.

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

The format is the JSON Schema `catalogue/v1.json`, served at
`https://taflor.org/schemas/catalogue/v1.json`. It also has a plugin's `title`, `description`,
`kind`, `category`, `tags` and `license`, a version's `size` and `status`, and server extensions.
[Plugin registry](reference/plugin-registry.md#index) lists every field.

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

## The Taflor registry { #registry }

The registry is Taflor's own catalogue at `https://taflor.org/registry/index.json`, signed by the
project, and new instances list it in the install dialog. It lists plugins, systems and server
extensions from any forge. The registry mirrors every version it accepts, so the archive users
install stays the same when a release upstream is deleted or a tag moves.

### Getting listed { #listing }

Submit a plugin with the form on taflor.org: the URL of its manifest or of its release archive, a
contact address and a note. Someone with a lorebase account may open a pull request on
`taflor/registry` instead, with the listing's TOML file ([Plugin
registry](reference/plugin-registry.md#entry)). A maintainer reviews every new listing.

A listing needs:

- a public source repository, on any forge
- a licence as an SPDX expression in the manifest's `license`
- the licence's text in the archive, as `LICENSE.md`, `LICENSE.txt` or `LICENSES/<spdx-id>.txt`,
  where the licence demands that it ships with the work, as MIT, BSD, MPL and GPL do. CC0 and the
  like need none. Taflor refuses a file without a suffix, such as a bare `LICENSE`
- the rights to every asset in it. Art and rule text of a commercial game need the publisher's
  permission or its community licence (ORC, a CC-BY SRD and the like), and whole pages of a
  rulebook are never allowed
- an English `title` and `description`. German is welcome
- a clean install on the current Taflor release: the registry runs Taflor's own install validator
- no minified code without its source, no tracking, and no requests to third parties unless the
  manifest's `csp` names them and the description says why
- at most 20 MB per version

The manifest fields `icon`, `media`, `category`, `tags`, `systems`, `languages`, `bugs`,
`changelog`, `readme`, `source` and `compatibility` fill the listing ([Manifest](reference/manifest.md)).
Taflor accepts them from 1.2 on, and Taflor 1.1 refuses a manifest that has them. A plugin that
should still install on 1.1 leaves them out and gives `category`, `tags` and the like in its
registry entry instead.

### New versions { #registry-versions }

The registry polls the listing's manifest URL, or takes a new version from the form. What happens
next depends on what the version can do:

| version | goes live |
|---|---|
| content, skin or iframe (T0 to T2) of a listed plugin | with the next index, after the automatic checks: the install validator, the hash, the size and the licence |
| a module plugin (T3), or one whose tier rose to T3 | after a maintainer has read the code and accepted it |
| a server extension | after a maintainer's review, which also checks the list of dependencies |

Only the listing's owner submits new versions. Nothing reaches an instance by itself: the admin or
the game master still installs or updates, and sees what changed.

A version can be taken back. `yanked`, with a reason, keeps it from new installs and updates, while
games that pin it keep working. The maintainers set `blocked` to take a version down: instances
then refuse it. For malware they also switch it off in every game where it is installed, and for a
licence violation or a broken version they warn the admins who have it. Ask the maintainers to yank a
version of yours.
