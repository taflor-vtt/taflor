---
id: plugin-registry
summary: "The Taflor registry of plugins, systems and server extensions: the signed index at taflor.org/registry/index.json, the catalogue format, version statuses, and the TOML entry of a listing in the registry repository."
kind: reference
since: 1.2.0
applies_to: pre-release
---

# Plugin registry { #plugin-registry }

The registry lists plugins, systems and server extensions that anyone can install from Taflor's
install dialog. It has two halves:

- the registry repository `taflor/registry` on lorebase, with one TOML file per listing, where
  the maintainers accept listings and versions
- the index that its CI builds, signs and publishes at
  `https://taflor.org/registry/index.json`, with every listed file mirrored below
  `https://taflor.org/registry/files/`

How to get a plugin listed is in [Publishing](../publishing.md#registry). This page describes the
two formats. The rules an instance follows are in SPEC §10.12.

## The index { #index }

The index is a catalogue like any other an instance reads ([Publishing](../publishing.md#catalogue)),
and validates against the JSON Schema `catalogue/v1.json` of `@taflor/protocol`, served at
`https://taflor.org/schemas/catalogue/v1.json`. Catalogues written for Taflor 1.1 stay valid: every
field below is optional unless the table says otherwise, and an instance ignores fields it doesn't
know.

| field | required | meaning |
|---|---|---|
| `catalogueVersion` | no | `1` |
| `generated` | in the official index | when the index was built, an RFC 3339 time |
| `expires` | in the official index | after this time an instance refuses the index |
| `plugins` | yes | the plugins and systems, below |
| `extensions` | no | the server extensions, below |
| `signatures` | in the official index | the signature envelope, below |

A catalogue may also be a bare list of plugins, as before version 1.

### Plugins { #plugins }

| field | required | meaning |
|---|---|---|
| `id` | yes | the plugin's id |
| `versions` | yes | its versions, below |
| `title`, `description` | no | texts by language, English required, as in the manifest |
| `kind` | no | `content`, `skin`, `client` or `system` |
| `category`, `tags`, `systems` | no | as in the manifest ([Manifest](manifest.md)) |
| `license` | no | an SPDX expression. The registry requires one |
| `icon` | no | the mirrored icon, an https URL |
| `media` | no | `{type, url, caption?}`, `type` being `screenshot`, `cover` or `video`, `url` mirrored |
| `homepage`, `source` | no | https URLs, `source` the public repository |
| `owner` | no | who may submit new versions |
| `status`, `reason`, `reasonType` | no | `listed` (the default), `deprecated` or `blocked`, the last two with a `reason`, and `blocked` with a `reasonType` ([Version statuses](#status)) |
| `tier` | no | as before version 1: the tier of the newest version |

Each version:

| field | required | meaning |
|---|---|---|
| `version` | yes | strict semver |
| `sha256` | yes | the archive's SHA-256 as hex. It wins over the manifest's |
| `manifest` | `manifest` or `download` | the https URL of the version's manifest, whose `download` names the archive |
| `download` | `manifest` or `download` | the https URL of the archive |
| `size` | no | the archive's size in bytes |
| `api` | no | the manifest's `api` range |
| `protocol` | no | the manifest's `protocol` |
| `tier` | no | `content`, `skin`, `iframe` or `module`, computed from the files. The instance computes it again |
| `status`, `reason`, `reasonType` | no | `stable` (the default), `yanked` or `blocked`, the last two with a `reason`, and `blocked` with a `reasonType` |
| `verifiedWith` | no | the Taflor version the author tested with |
| `published` | no | when the registry accepted the version |

The official index gives `download` for every version, on the mirror. It gives `manifest` too
when the version's manifest uses no field added in Taflor 1.2, so Taflor 1.1, which reads only
`manifest`, installs that version as well. A version that needs 1.2 has no `manifest`, and 1.1 leaves
it out. A blocked version has neither `manifest` nor `download`.

### Server extensions { #extensions }

An extension has the same listing fields as a plugin, minus `kind`, `tier` and `systems`, plus:

| field | required | meaning |
|---|---|---|
| `package` | yes | the Python distribution name, such as `taflor-clocks` |
| `plugin` | no | the client plugin it belongs to, as its descriptor names it |

Each version has `version`, `sha256`, `size`, `protocol`, `status`, `reason`, `verifiedWith` and
`published` as a plugin's, and:

| field | required | meaning |
|---|---|---|
| `download` | yes | the https URL of the wheel, ending in `.whl` |
| `api` | yes | the server API range of the descriptor, a PEP 440 specifier such as `>=1.1,<2` |
| `dependencies` | no | the wheel's `Requires-Dist`, as the review saw them |

The instance installs the wheel with `pip --require-hashes` and restarts
([Server extensions](../../hosting/extensions.md)).

### Version statuses { #status }

| status | what an instance does |
|---|---|
| `stable` | offers it |
| `yanked` | doesn't offer it for new installs or updates. A lock or an import that names this exact version still installs it, with a warning that shows the reason |
| `blocked` | refuses it from every source, and refuses to switch it on in more games. What happens to an installed copy depends on `reasonType` (below) |

A block always has a `reasonType`:

| `reasonType` | an installed copy |
|---|---|
| `malware` | switched off in every game at once, and never switched on again. A plugin stays installed, so its data stays. An extension is left out from the next start. The admin sees it on the management screen *Status* and the plugin list, and the audit log records it. Only the signed official index does this. A `malware` block from another catalogue only warns |
| `license`, `broken`, `other` | keeps running. The admin and the game masters of the games that use it see a warning with the reason |

A listing that is `deprecated` stays installable and shows its reason. A `blocked` listing blocks
every version.

### Signatures { #signatures }

`signatures` holds one envelope per key:

```json
"signatures": [
  {"algorithm": "ed25519", "keyId": "0123456789ABCDEF", "value": "<64 bytes as base64>"}
]
```

The signature is plain ed25519 over the index without its `signatures` member, serialised as
RFC 8785 (JCS). The official index has only ASCII keys and no floating-point numbers, so that is
JSON with sorted keys, no whitespace and UTF-8 text:

```python
import json

def canonical(index):
    data = {key: value for key, value in index.items() if key != "signatures"}
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
```

`keyId` is the key's id as minisign prints it: the 8 id bytes of the key file read as a
little-endian number, in 16 upper-case hex digits. Taflor treats it as a hint and tries every key
it trusts. The index holds no integer beyond ±(2^53 − 1), so that Python and JCS write the same
digits. Taflor ships the public keys, `10752545BCEBBCD6` (the CI's) and `74516BB28BC99427` (the
spare, kept offline), and accepts the official index only when one signature verifies, `expires` (at most 14 days after
`generated`) hasn't passed, and
`generated` isn't older than the last index it accepted. Other catalogues are not signed, and an
instance ignores their `signatures`.

## A listing in the registry repository { #entry }

Each listing is one TOML file: `plugins/<id>.toml` for a plugin or system, `extensions/<id>.toml`
for a server extension. The file name is the id. The CI reads the manifest or wheel of each
version, validates it with Taflor's install validator, and writes the index. Fields the manifest
already has, such as `title` or `license`, come from it. The TOML file gives them only where the
manifest has none.

```toml
# plugins/sea-patterns.toml
owner = "taflor"
source = "https://lorebase.eu/taflor/plugins"
manifest = "https://lorebase.eu/taflor/plugins/raw/branch/manifests/sea-patterns.json"
category = "maps"
tags = ["sea", "cloth"]
status = "listed"

[[versions]]
version = "1.1.0"
download = "https://lorebase.eu/taflor/plugins/releases/download/sea-patterns%401.1.0/sea-patterns-1.1.0.zip"
sha256 = "<the archive's SHA-256 as hex>"
size = 48213
api = "^1.0"
tier = "content"
reviewed = {by = "ci", at = 2026-12-11T07:30:00Z}

[[versions]]
version = "1.0.0"
download = "https://lorebase.eu/taflor/plugins/releases/download/sea-patterns%401.0.0/sea-patterns-1.0.0.zip"
sha256 = "<the archive's SHA-256 as hex>"
size = 47002
api = "^1.0"
tier = "content"
status = "yanked"
reason = "A broken tile. Use 1.1.0."
reviewed = {by = "sven", at = 2026-12-01T10:00:00Z}
```

| field | required | meaning |
|---|---|---|
| `owner` | yes | who may submit new versions: a lorebase account or the name the submission form recorded |
| `source` | yes | the public source repository, an https URL |
| `path` | no | the folder of the plugin or extension in `source`, for a repository with several, such as `extensions/clocks` |
| `manifest` | no | the URL the registry polls for new versions: the plugin's [newest manifest](../publishing.md#latest-manifest) |
| `category`, `tags` | no | as in the manifest, where the manifest has none |
| `title`, `description`, `license`, `icon`, `media`, `systems` | no | the same, for a manifest that lacks them |
| `status`, `reason`, `reasonType` | no | `listed` (the default), `deprecated` or `blocked`, the last two with a reason, `blocked` with a `reasonType` |

Each `[[versions]]` table:

| field | required | meaning |
|---|---|---|
| `version` | yes | the version, as in its manifest |
| `download` | yes | the author's URL of the archive or wheel. The index points to the mirror instead |
| `manifest` | no | for a plugin, the release's own manifest `<id>-<version>.json`, which the registry reads instead of the one in the archive ([Publishing](../publishing.md#release-manifest)) |
| `sha256` | yes | the hash the review saw. The mirror refuses other bytes |
| `size` | yes | in bytes, at most 20 MB |
| `api` | yes | as in the manifest or descriptor |
| `tier` | plugins | the tier the validator computed |
| `status`, `reason`, `reasonType` | no | `stable` (the default), `yanked` or `blocked`, the last two with a reason, `blocked` with a `reasonType`: `malware`, `license`, `broken` or `other` |
| `reviewed` | yes | `{by, at}`: the maintainer who accepted it, or `ci` for an automatic acceptance, and when. `at` becomes `published` in the index |

An extension's file adds `package` and, if it has one, `plugin` at the top, and `dependencies`, the
wheel's `Requires-Dist`, to each version. Extensions may live in a repository with plugins, as
Taflor's own do: `taflor/plugins` keeps them under `extensions/<id>/` and releases each as a wheel
under the tag `<package>@<version>`, because `<id>@<version>` may already name the release of the
plugin with the same id. The listing of the extension `clocks`, which the plugin `clocks` needs:

```toml
# extensions/clocks.toml
owner = "taflor"
source = "https://lorebase.eu/taflor/plugins"
path = "extensions/clocks"
package = "taflor-clocks"
plugin = "clocks"
title = { en = "Clocks", de = "Fortschrittsuhren" }
category = "tools"
tags = ["clocks", "progress"]

[[versions]]
version = "1.0.0"
download = "https://lorebase.eu/taflor/plugins/releases/download/taflor-clocks%401.0.0/taflor_clocks-1.0.0-py3-none-any.whl"
sha256 = "a58ac51a0b0e86b3ea5a7773a87186140f60f05d59a46fe2354bd652c8767e93"
size = 3962
api = ">=1.0,<2"
dependencies = ["taflor-server>=1.0.0.dev0"]
reviewed = { by = "sven", at = 2026-12-12T10:41:00Z }
```

## Mirrored files { #files }

| path | what |
|---|---|
| `files/<id>/<version>.zip` | a plugin's archive |
| `files/<id>/<version>.json` | its manifest, with `download` and `sha256` pointing to the zip above |
| `files/<id>/<version>/` | the icon and media of that version |
| `files/<id>/<wheel file name>` | an extension's wheel |

Mirrored files never change while their version is listed. The mirror deletes the files of a
version blocked as `malware`, and may delete those of a version blocked for another reason. The
entry of a blocked version stays in the index, so that instances learn of the block.

An index that can't be fetched, has expired or is refused changes nothing that is installed:
plugins and extensions keep running, and a lock or a game import still installs from the recorded
source and hash. Only browsing the registry stops, and the catalogue tab of the install dialog says
why.
