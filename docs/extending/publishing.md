---
id: publishing
summary: "Publishing a plugin: the release archive, versions that never change, one repository per plugin or a monorepo with <id>@<version> tags, the release manifest and a fixed URL for the newest one, a catalogue of several plugins, how hashes make an install verified, and getting listed in the Taflor registry: the form, the requirements, the review of new versions, yanking and blocking."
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

## Repositories and releases { #repositories }

A plugin lives in a repository of its own, or shares one with other plugins:

- One plugin in a repository: tag each release with its version, such as `1.2.0`.
- Several plugins in one repository, a monorepo: one folder per plugin, and tags
  `<id>@<version>`, such as `lantern@0.2.0`. Each tag releases one plugin, and a plugin's next
  version doesn't wait for the others. The GitHub source takes the latest release of a
  repository when no tag is given, which in a monorepo may be another plugin's, so a monorepo's
  plugins install best by their manifest URL or from a catalogue.

Either way, a release carries the archive and two files next to it:

| file | holds |
|---|---|
| `<id>-<version>.zip` | the release archive ([The release archive](#archive)) |
| `<id>-<version>.zip.sha256` | the archive's SHA-256, for a download by hand |
| `<id>-<version>.json` | the release manifest (below) |

### The release manifest { #release-manifest }

The manifest inside the archive can't name the archive's hash. The release manifest is the
manifest of that version plus `download`, the URL of the zip asset, and `sha256`, the zip's
hash. Its URL installs exactly that version and never changes, and a registry entry may name it
as a version's `manifest` ([Plugin registry](reference/plugin-registry.md#entry)).

### The newest manifest { #latest-manifest }

Update checks and the registry need a URL that stays the same and always gives the newest
release manifest. Publish it as `<id>.json`, with the content of the newest `<id>-<version>.json`,
wherever a fixed URL can serve it: a branch of the repository, a Pages site or any web server.
Write it in the release job after the release exists, so the URL never names an archive that
isn't there yet. Leave a pre-release such as `1.1.0-beta.1` out of it: the registry polls this
URL and would take the pre-release as the new version. The `table-plugin.json` on the main branch
can't take this role: it has no `download` and no `sha256`, and its version changes before the
release.

### Taflor's own plugins { #taflor-plugins }

The monorepo [taflor/plugins](https://lorebase.eu/taflor/plugins) follows this pattern, and its
scripts can be copied:

- Each plugin is a folder of its own under `plugins`. Its
  [build script](https://lorebase.eu/taflor/plugins/src/branch/main/scripts/build.py) builds the
  zips reproducibly, so the same files give the same bytes on every machine, and its
  [checks](https://lorebase.eu/taflor/plugins/src/branch/main/scripts/check.sh) refuse a change to
  a released plugin that keeps its version.
- A tag `<id>@<version>` starts the
  [release workflow](https://lorebase.eu/taflor/plugins/src/branch/main/.forgejo/workflows/release.yml).
  It checks the tag against the plugin's manifest, builds and validates the zip, and makes the
  release with the three files.
- Then it writes `<id>.json` to the branch `manifests`, so the newest manifest of `lantern` is
  always at `https://lorebase.eu/taflor/plugins/raw/branch/manifests/lantern.json`. The plugins'
  registry listings name these URLs. A pre-release tag gets its release, but `<id>.json` keeps
  the release before it.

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
old archives where they are. The fixed URL is [the newest manifest](#latest-manifest), and
`manifest` in each [release manifest](#release-manifest) may name it.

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

Each release in [taflor/plugins](https://lorebase.eu/taflor/plugins/releases) carries
`<id>-<version>.zip.sha256` next to the archive ([Examples](examples/index.md)).

## The Taflor registry { #registry }

The registry is Taflor's own catalogue at `https://taflor.org/registry/index.json`, signed by the
project, and new instances list it in the install dialog. It lists plugins, systems and server
extensions from any forge. The registry mirrors every version it accepts, so the archive users
install stays the same when a release upstream is deleted or a tag moves.

### Getting listed { #listing }

Suggest a plugin, a system or a server extension with the form at
[taflor.org/registry/submit/](https://taflor.org/registry/submit/). It takes the URL of a release
manifest, of a release zip or of a server extension's wheel, the kind, a mail address and a note
for the reviewer. The form mails a link to confirm the submission. After that the registry
fetches the release and checks it, and a maintainer reviews every new listing. The decision comes
by mail, a rejection with its reason, and the confirmation link shows the status meanwhile. 30
days after the decision the registry deletes the address and the note.

Someone with a lorebase account may open a pull request on `taflor/registry` instead, with the
listing's TOML file ([Plugin registry](reference/plugin-registry.md#entry)). For a plugin that
will get updates, the listing's `manifest` is the URL of [the newest manifest](#latest-manifest).

A listing needs:

- a public source repository, on any forge
- a licence as an SPDX expression in the manifest's `license`, naming the licences of all its
  files: a system that ships the MPL-2.0 `taflor-sheet.js` next to its own CC0 files says
  `CC0-1.0 AND MPL-2.0`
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

Once a plugin is listed, the registry reads its listing's `manifest` URL every hour. A version the
listing doesn't have goes through the checks. A manifest that names no archive yet, or an archive
that isn't there yet, is read again the next hour, so a version bumped before its release does no
harm. What happens after the checks depends on what the version can do:

| version | goes live |
|---|---|
| content, skin or iframe (T0 to T2) of a listed plugin | with the next index, after the automatic checks: the install validator, the hash, the size and the licence |
| a module plugin (T3), or one whose tier rose to T3 | after a maintainer has read the code and accepted it |
| a server extension | after a maintainer's review, which also checks the list of dependencies |

Only a version from the listing's own manifest URL goes live by itself. A new version sent through
the form always waits for a maintainer, since the form can't tell whether it comes from the
listing's owner. Server extensions have no manifest URL, so their new versions come through the
form or a pull request. Nothing reaches an instance by itself either: the admin or the game master
still installs or updates, and sees what changed.

### Yanking and blocking { #yanking }

To take back a version of yours, have it yanked: open a pull request on `taflor/registry` that
sets the version's `status = "yanked"` with a `reason`, or ask the maintainers in an issue there.
A yanked version is no longer offered for new installs and updates, and games that pin it keep
working ([Version statuses](reference/plugin-registry.md#status)). Deleting the release on your
forge doesn't do this: the registry mirrors every version it accepts and keeps serving the copy.
A listing you no longer maintain can be marked `deprecated` with a reason. It stays installable
and shows the reason.

Blocking is the maintainers' takedown, with a reason type: `malware`, `license`, `broken` or
`other`. Instances refuse a blocked version. For malware they also switch it off in every game
where it is installed, and for the other reasons they warn the admins who have it. A security hole
in a plugin of yours goes to security@taflor.org, not to a public issue, and the maintainers
decide with you whether a yank is enough.
