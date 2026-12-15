---
id: releases
summary: How Taflor is versioned and released, how the product version relates to the protocol, API and manifest versions, and what a host that pins a version can rely on.
kind: explanation
since: 0.1.0
applies_to: pre-release
---

# Releases and versioning { #releases }

Taflor has one product version for everything it publishes. The interfaces inside it (the wire
protocol, the plugin API, the server API, the manifest format) carry versions of their own, which
change only when that interface changes. This page explains both, and what a host that pins one
release (PhaseSix, for example) can rely on.

Taflor is maintained alongside PhaseSix, without a support promise: issues are triaged when time
allows, and security reports go to the contact in `SECURITY.md` (§13.5).

## The product version { #product-version }

- One version, [semantic versioning](https://semver.org/) `MAJOR.MINOR.PATCH`, for the whole
  repository: the Python packages `taflor-server` and `taflor-protocol` and the JavaScript
  packages `@taflor/protocol`, `@taflor/client` and `@taflor/testkit` always carry the same
  number. The JavaScript packages aren't published from 0.8.0 on
  ([npm](https://lorebase.eu/taflor/taflor/src/branch/main/RELEASING.md#npm)), and they keep the
  number anyway, so no copy drifts.
- The file `VERSION` in the repository root is the single source. `scripts/version.py` copies it
  into `taflor_server.__version__` (which the wheel reads) and into every `package.json`, and the
  checks fail when a copy disagrees.
- Between releases, main carries the next version as a development version: `1.6.0.dev0` in
  Python (PEP 440), `1.6.0-dev.0` in the `package.json` files. Only a release commit carries a
  plain `X.Y.Z`.
- Each release gets an annotated tag of the plain number, `1.5.0`, without a `v`.

From 1.0.0 on, the first standalone release (§14.5), releases follow semver: PATCH only fixes,
MINOR adds and deprecates, and MAJOR removes. A MINOR release may also break what a host relies
on, but only as an announced break: its changelog marks the change as breaking, in an entry that
starts with "Hosts upgrading from X.Y:", and [Upgrading a host](upgrading.md) says what to do.
The releases before 1.0.0 were `0.x`:

| release | content |
|---|---|
| PATCH (`0.12.1`) | bug fixes only, never breaking anything |
| MINOR (`0.9.0`) | a finished step or milestone. It could contain breaking changes, which its changelog marked as such |
| `1.0.0` | the first standalone release (milestones M1-M4 done) |

## Versions inside the product { #interface-versions }

The product version says which release you run. The interface versions say whether two pieces
built against different releases still fit together. They are independent of the product
version and of each other (§3.7):

| interface | version | who reads it | when it changes |
|---|---|---|---|
| wire protocol | `PROTOCOL_VERSION`, an integer (§6.2) | the client and the server, at every socket connection | when an old client and a new server (or the reverse) no longer work together: removed or renamed fields or messages, changed meaning. Optional additions don't raise it. Plugins never raise it |
| plugin API (`ctx`, `@taflor/api`) | `API_VERSION`, semver | client plugins, in `api: "^1.2"` of their manifest | MINOR adds, MAJOR breaks. Deprecations warn with `since`/`until` for at least one minor |
| server API (`taflor_server.api`) | semver (§9.4) | server extensions and hosts, as a PEP 440 range | the same rules. Anything not exported there is private |
| manifest format | `manifestVersion`, an integer | the plugin installer | when `table-plugin.json` changes incompatibly. The server accepts the current one only |
| sheet protocol | `v`, an integer in the handshake (§7.14) | sheets and the table | both sides announce the versions they support |

How they relate to the product version:

- A release carries exactly one value of each. `@taflor/protocol` exports `PROTOCOL_VERSION`
  and `API_VERSION` for that release.
- The client and the server ship in the same `taflor-server` release, so within one deployment
  they always agree on `PROTOCOL_VERSION` (§3.1). The server closes the socket of a browser tab
  still open on an older client with code 4426, and the tab reloads once (§6.2).
- When a release changes an interface version, its changelog says so and names the new value.
  A change to the protocol or an API is never hidden in a PATCH release.
- A MAJOR of the server or plugin API needs a MAJOR of the product. Raising
  `PROTOCOL_VERSION` or `manifestVersion` does not by itself: clients come with the server, and
  the previous manifest format stays accepted.
- CI holds the public surface to these rules. It compares it with the last release: the plugin
  API's declarations, the client and server hook catalogues, the JSON Schemas and
  `taflor_server.api` with the host interface. An addition without a new MINOR, a break without
  a new MAJOR, or either without its changelog entry fails the check. An announced break in a
  MINOR release ([The product version](#product-version)) therefore changes behaviour, settings
  or screens, as 1.5 did with the official registry, never a name or signature of that surface
  outside the parts marked experimental.

## Pinning a release { #pinning }

A host that embeds Taflor pins one exact release, as PhaseSix does in its `uv.lock`, from PyPI
with hashes or from the tag on lorebase (§14.4). With such a pin it can rely on this:

- The tag doesn't move: `X.Y.Z` always names the same commit. Its `VERSION` is `X.Y.Z`, and
  the release job builds the packages from that commit and publishes their sha256 sums.
- Client and server match: the static files of the client are part of the wheel, so
  `collectstatic` installs the client of the same release, and the protocol versions agree.
- The public surface is `taflor_server.api` (and the `TableHost` interface it implements).
  Imports from anywhere else in `taflor_server` may break in any release.
  [Host interface](../extending/reference/host.md) lists what is stable since 0.5. It changes only
  as an announced break ([The product version](#product-version)).
- PATCH releases are safe to take: no change to an interface, no breaking change, no
  migration that changes existing data in a way the release before didn't expect.
- Every other change is in the changelog, with breaking changes marked, deprecations with
  their `since` and `until`, and new interface versions named. Upgrading means reading the
  sections between the two releases, bumping the pin, `manage.py migrate` and `collectstatic`.
  [Upgrading a host](upgrading.md) says what to check for each minor release.
- Released migrations are append-only: a release adds migrations and never changes one that
  an earlier release shipped, `0001_taflor_initial` included.
- Development is table-first: a change that needs both sides lands in Taflor first,
  backwards-compatible, in a release. The host then bumps its pin and adapts (§14.4).

What a pin doesn't give is a MINOR release without announced breaks: 1.3 changed a game's
management screens, and 1.5 the official registry. Hosts take MINOR releases deliberately, not
automatically.
