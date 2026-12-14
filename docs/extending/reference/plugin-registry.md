---
id: plugin-registry
summary: "The Taflor registry of plugins and systems: the index at taflor.org/registry/index.json that the registry service writes, the catalogue format, version statuses and the optional signature."
kind: reference
since: 1.2.0
applies_to: pre-release
---

# Plugin registry { #plugin-registry }

The registry lists plugins and systems that anyone can install from Taflor's install dialog. A
service on taflor.org runs it: it takes the submissions, keeps the listings and their versions in
its database, and writes the index `https://taflor.org/registry/index.json` after every decision
of a maintainer. Its code is the folder `registry/` of the Taflor repository.

How to get a plugin listed is in [Publishing](../publishing.md#registry). This page describes the
index. The rules an instance follows are in SPEC §10.12.

## The index { #index }

The index is a catalogue like any other an instance reads ([Publishing](../publishing.md#catalogue)),
and validates against the JSON Schema `catalogue/v1.json` of `@taflor/protocol`, served at
`https://taflor.org/schemas/catalogue/v1.json`. Catalogues written for Taflor 1.1 stay valid: every
field below is optional unless the table says otherwise, and an instance ignores fields it doesn't
know.

| field | required | meaning |
|---|---|---|
| `catalogueVersion` | no | `1` |
| `generated` | no | when the index was built, an RFC 3339 time |
| `expires` | no | for a signed index: after this time an instance refuses it |
| `plugins` | yes | the plugins and systems, below |
| `extensions` | no | server extensions ([below](#extensions)). Taflor doesn't read them |
| `signatures` | no | the signature envelope ([below](#signatures)) |

A catalogue may also be a bare list of plugins, as before version 1. The official index has no
`extensions` and no `signatures`.

### Plugins { #plugins }

| field | required | meaning |
|---|---|---|
| `id` | yes | the plugin's id |
| `versions` | yes | its versions, below |
| `title`, `description` | no | texts by language, English required, as in the manifest |
| `kind` | no | `content`, `skin`, `client` or `system` |
| `category`, `tags`, `systems` | no | as in the manifest ([Manifest](manifest.md)) |
| `license` | no | an SPDX expression. The registry requires one |
| `icon` | no | an https URL of the listing's icon. The official index has none |
| `media` | no | `{type, url, caption?}`, `type` being `screenshot`, `cover` or `video`. The official index has none |
| `homepage`, `source` | no | https URLs, `source` the public repository |
| `owner` | no | the listing's owner, as the maintainer recorded it on accepting the listing |
| `status`, `reason`, `reasonType` | no | `listed` (the default), `deprecated` or `blocked`, the last two with a `reason`, and `blocked` with a `reasonType` ([Version statuses](#status)). The official index sets statuses on versions only |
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

Each version in the official index has `download`, the author's URL of the archive, `sha256` and
`size` as the registry computed them when it checked the version, `api`, `tier`, `status` and
`published`, and `reason` and `reasonType` where its status has them. It has no `manifest`, so
Taflor 1.1, which reads only `manifest`, installs nothing from it. A blocked version has no
`download`, while a yanked one keeps it. An instance downloads the archive from the author's host
and refuses it when its hash isn't `sha256`.

An index with one plugin, whose older version its author had yanked:

```json
{
  "catalogueVersion": 1,
  "generated": "2026-12-14T09:00:00Z",
  "plugins": [
    {
      "id": "sea-patterns",
      "kind": "content",
      "title": {"en": "Sea patterns", "de": "Seemuster"},
      "description": {"en": "Cloth patterns of the sea for tables and maps."},
      "category": "maps",
      "tags": ["sea", "cloth"],
      "license": "CC0-1.0",
      "source": "https://lorebase.eu/taflor/plugins",
      "owner": "taflor",
      "versions": [
        {
          "version": "1.1.0",
          "download": "https://lorebase.eu/taflor/plugins/releases/download/sea-patterns%401.1.0/sea-patterns-1.1.0.zip",
          "sha256": "<the archive's SHA-256 as hex>",
          "size": 48213,
          "api": "^1.0",
          "tier": "content",
          "status": "stable",
          "published": "2026-12-11T07:30:00Z"
        },
        {
          "version": "1.0.0",
          "download": "https://lorebase.eu/taflor/plugins/releases/download/sea-patterns%401.0.0/sea-patterns-1.0.0.zip",
          "sha256": "<the archive's SHA-256 as hex>",
          "size": 47002,
          "api": "^1.0",
          "tier": "content",
          "status": "yanked",
          "reason": "A broken tile. Use 1.1.0.",
          "published": "2026-12-01T10:00:00Z"
        }
      ]
    }
  ]
}
```

### Server extensions { #extensions }

`catalogue/v1.json` also describes server extensions under `extensions`: a Python package per
listing and a wheel per version. Taflor doesn't read them, and the registry lists none. A server
extension installs from a `pip:` or `git+` source ([Server extensions](../../hosting/extensions.md)).

### Version statuses { #status }

| status | what an instance does |
|---|---|
| `stable` | offers it |
| `yanked` | doesn't offer it for new installs or updates. A lock or an import that names this exact version still installs it, with a warning that shows the reason |
| `blocked` | refuses it from every source, and refuses to switch it on in more games |

A block always has a `reasonType`: `malware`, `license`, `broken` or `other`. Whatever the
reason, an installed copy keeps running. The admin and the game masters of the games that use it
see a warning with the reason. Taflor switches nothing off by itself: the admin switches the
plugin off in every game or uninstalls it.

In a catalogue that sets them, a listing that is `deprecated` stays installable and shows its
reason, and a `blocked` listing blocks every version. A maintainer of the registry can lift a
yank or a block, and the next index shows the version as `stable` again.

### Signatures { #signatures }

The official index isn't signed for now, and Taflor ships no key of the registry, so it reads the
index unsigned over https like any other catalogue. An instance that lists the registry's public
keys in the setting `TABLE_REGISTRY_KEYS` requires a signature. `signatures` holds one envelope
per key:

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
digits. An instance that trusts a key accepts the official index only when one signature
verifies, `expires` (at most 14 days after `generated`) hasn't passed, and `generated` isn't
older than the last index it accepted. It ignores the `signatures` of other catalogues.

## When the index is out of reach { #unreachable }

An index that can't be fetched, has expired or is refused changes nothing that is installed:
plugins keep running, and a lock or a game import still installs from the recorded
source and hash. Only browsing the registry stops, and the catalogue tab of the install dialog says
why.
