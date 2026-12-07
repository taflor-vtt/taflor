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
change only when that interface changes. This page explains both, how a release is made, and
what a host that pins one release (PhaseSix, for example) can rely on.

Taflor is maintained alongside PhaseSix, without a support promise: issues are triaged when time
allows, and security reports go to the contact in `SECURITY.md` (§13.5).

## The product version { #product-version }

- One version, [semantic versioning](https://semver.org/) `MAJOR.MINOR.PATCH`, for the whole
  repository: the Python package `taflor-server` and the npm packages `@taflor/protocol`,
  `@taflor/client` and `@taflor/testkit` always carry the same number.
- The file `VERSION` in the repository root is the single source. `scripts/version.py` copies it
  into `taflor_server.__version__` (which the wheel reads) and into every `package.json`, and the
  checks fail when a copy disagrees.
- Between releases, main carries the next version as a development version: `0.2.0.dev0` in
  Python (PEP 440), `0.2.0-dev.0` for npm. Only a release commit carries a plain `X.Y.Z`.
- Releases are tagged with an annotated tag of the plain number, `0.1.0`, without a `v`.

Until 1.0, the first standalone release (§14.5), versions are `0.x`:

| release | content |
|---|---|
| PATCH (`0.3.1`) | bug fixes only; never breaks anything |
| MINOR (`0.4.0`) | a finished step or milestone; may contain breaking changes, which its changelog marks as such |
| `1.0.0` | the first standalone release (milestones M1-M4 done) |

From 1.0 on, the usual semver rules hold: MINOR adds and deprecates, only MAJOR removes or
breaks.

## Versions inside the product { #interface-versions }

The product version says which release you run. The interface versions say whether two pieces
built against different releases still fit together. They are independent of the product
version and of each other (§3.7):

| interface | version | who reads it | when it changes |
|---|---|---|---|
| wire protocol | `PROTOCOL_VERSION`, an integer (§6.2) | the client and the server, at every socket connection | when an old client and a new server (or the reverse) no longer work together: removed or renamed fields or messages, changed meaning. Optional additions don't raise it. Plugins never raise it |
| plugin API (`ctx`, `@taflor/api`) | `API_VERSION`, semver | client plugins, in `api: "^1.2"` of their manifest | MINOR adds, MAJOR breaks; deprecations warn with `since`/`until` for at least one minor |
| server API (`taflor_server.api`) | semver (§9.4) | server extensions and hosts, as a PEP 440 range | the same rules; anything not exported there is private |
| manifest format | `manifestVersion`, an integer | the plugin installer | when `table-plugin.json` changes incompatibly; the server accepts the current one only |
| sheet protocol | `v`, an integer in the handshake (§7.14) | sheets and the table | both sides announce the versions they support |

How they relate to the product version:

- A release carries exactly one value of each. `@taflor/protocol` exports `PROTOCOL_VERSION`
  and `API_VERSION` for that release.
- The client and the server ship in the same `taflor-server` release, so within one deployment
  they always agree on `PROTOCOL_VERSION` (§3.1). A browser tab still open on an older
  client is closed with code 4426 and reloads once (§6.2).
- When a release changes an interface version, its changelog says so and names the new value.
  A change to the protocol or an API is never hidden in a PATCH release.
- After 1.0, a MAJOR of the server or plugin API needs a MAJOR of the product. Raising
  `PROTOCOL_VERSION` or `manifestVersion` does not by itself: clients come with the server, and
  the previous manifest format stays accepted.

## Pinning a release { #pinning }

A host that embeds Taflor pins one exact release, as PhaseSix will in its `uv.lock`, from PyPI
with hashes or from the tag on lorebase (§14.4). With such a pin it can rely on this:

- **The tag doesn't move.** `X.Y.Z` always names the same commit. Its `VERSION` is `X.Y.Z`, and
  the release job builds the packages from that commit and publishes their sha256 sums.
- **Client and server match.** The static files of the client are part of the wheel, so
  `collectstatic` installs the client of the same release, and the protocol versions agree.
- **The public surface is `taflor_server.api`** (and the `TableHost` interface it implements).
  Imports from anywhere else in `taflor_server` may break in any release.
  [Host interface](../reference/host.md) lists what is stable since 0.5: it changes only as an
  announced break in a MINOR release.
- **PATCH releases are safe to take:** no change to an interface, no breaking change, no
  migration that changes existing data in a way the release before didn't expect.
- **Every other change is in the changelog**, with breaking changes marked, deprecations with
  their `since` and `until`, and new interface versions named. Upgrading means reading the
  sections between the two releases, bumping the pin, `manage.py migrate` and `collectstatic`.
  [Upgrading a host](../how-to/upgrading.md) says what to check for each minor release.
- **Migrations are append-only once released**, from the release that freezes the initial
  migration (`0001_taflor_initial`, planned for 0.2.0) on. Before that, the initial migration
  may still be regenerated, and no host should run it on data it wants to keep.
- **Development is table-first:** a change that needs both sides lands in Taflor first,
  backwards-compatible, in a release; the host then bumps its pin and adapts (§14.4).

What a pin doesn't give: before 1.0, a MINOR release may break the server API, with the changelog
saying how. Hosts take MINOR releases deliberately, not automatically.

## How a release is made { #release-process }

1. Every merged change brings a changelog fragment in `changes/` (see `changes/README.md`), or
   the pull request is labelled `skip-changelog`. CI checks that.
2. When main is ready, its tree passes the full check (`scripts/check.sh full`, the same
   checks as CI).
3. `scripts/release.sh X.Y.Z` on an up-to-date main sets `VERSION` to `X.Y.Z`, compiles the
   fragments into `CHANGELOG.md`, commits "Release X.Y.Z", creates the annotated tag `X.Y.Z` with
   the changelog section as its message, and starts the next development version
   (`X.(Y+1).0.dev0`, or a version given as the second argument). It never pushes.
4. With the maintainer's OK, `git push origin main X.Y.Z`. The tag starts the release job
   (`.forgejo/workflows/release.yml`): all checks and tests, a check that the tag equals
   `VERSION`, then the bundled plugins' bundles and the sdist and wheel
   (`scripts/build-packages.sh`, which fails unless every code plugin in them has a fresh bundle),
   the npm tarballs, the release notes and `SHA256SUMS`. Then it publishes the packages to PyPI,
   stages the npm package and makes the Forgejo release ([Publishing](#publishing)). Next to
   them it builds the standalone image from `server/Dockerfile` and pushes it to
   `lorebase.eu/sven/taflor` as `X.Y.Z` and `latest`.
5. The maintainer approves `@taflor/protocol` `X.Y.Z` under Staged Packages on npmjs.com, with
   2FA ([npm tokens](#npm-tokens)). Until then the version isn't public on npm. The job's log
   says so as well.
6. Hosts that pin Taflor hear of the release with its number, date and a short summary.

## Publishing and its secrets { #publishing }

The `publish` job of `.forgejo/workflows/release.yml` uploads what the `build` job made. 0.4.1 is
the first release it published, because 0.4.0's release job failed before publishing. The job
needs these Forgejo secrets on the repository:

| secret | what it is | scope |
|---|---|---|
| `PYPI_TOKEN_PROTOCOL` | a PyPI API token | the project `taflor-protocol` only |
| `PYPI_TOKEN_SERVER` | a PyPI API token | the project `taflor-server` only |
| `NPM_TOKEN` | an npm granular access token without 2FA bypass, expires on 6 March 2027 ([npm tokens](#npm-tokens)) | read and write (publish and stage) for the `@taflor` packages |
| `RELEASE_TOKEN` | a Forgejo access token (Forgejo refuses secret names that start with `FORGEJO_`) | `write:repository`, limited to this repository |
| `REGISTRY_TOKEN` | a lorebase.eu access token of the user `sven`, shared by the `image` job and `website.yml`. Without it the `image` job builds the image and doesn't push it | `write:package` |

Each secret reaches only the step that uses it, and the runner masks secrets in the log. The
PyPI and npm tokens come through the step's environment, so they are in no script file and on no
command line. `RELEASE_TOKEN` is an input of the Forgejo release action, which writes it into its
step script in the runner's temp folder and passes it to curl as an argument. Neither reaches
the log, and the action runs without `verbose`, which would trace its API calls with the token.

Every action the release job uses is pinned by commit SHA, with its release in a comment
(`checkout@11d5960… # v4.4.0`). The publish job hands tokens to steps that run after these
actions, so a moved tag or branch upstream must not change what runs there. A pin is updated by
hand: look up the release's commit with
`git ls-remote --tags https://code.forgejo.org/actions/<name>` and replace both. The website job,
which gets `REGISTRY_TOKEN`, is pinned the same way.

What the job publishes:

- PyPI: `taflor-protocol` and `taflor-server`. The names `taflor`, `taflor-protocol` and
  `taflor-server` are registered (0.1.0 placeholders), so each token can be limited to one
  project: a leaked server token can't publish a protocol package. The job doesn't publish
  `taflor`. Its 0.1.0 holds the name and requires `taflor-server>=0.1.0`, so `pip install taflor`
  installs the newest `taflor-server` next to it.
- npm: `@taflor/protocol`, public, with its licence text. `@taflor/testkit` stays private (the
  `private` flag in `testkit/package.json`) until the table client is a package of its own: the kit
  imports the client's modules from this repository, and its tarball doesn't carry them. The build
  job packs it outside `dist/`, so it is neither published nor on the Forgejo release.
  `@taflor/client` doesn't exist yet. The packages point to the repository on lorebase
  (https://lorebase.eu/taflor/taflor): `repository`, `homepage` and `bugs` in `package.json`,
  `[project.urls]` in the `pyproject.toml` files.

The job publishes in a fixed order, and every step can run again:

1. **PyPI:** `taflor-protocol` first, because `taflor-server` requires it, then `taflor-server`.
   Both uploads use `--check-url https://pypi.org/simple/`, so uv skips files that are on PyPI
   already. When the server upload fails, re-running the job uploads only the server.
2. **npm:** each tarball is staged ([npm tokens](#npm-tokens)). A version that is on npm or
   staged already is skipped.
3. **Forgejo release:** the release with the notes, the files and `SHA256SUMS` is created, or
   deleted and created again on a re-run. The tag stays as it is.

A fresh build of `taflor-server` makes files with other hashes (setuptools writes the build
time into them), and PyPI refuses a second file under a name it has. So the build job first
fetches every file PyPI has for the version and puts it into `dist/` in place of its own build,
after checking it against PyPI's sha256. The package checks, the Forgejo release and
`SHA256SUMS` then carry exactly what is on PyPI, and a re-run of one job or of the whole
workflow finishes what the first run left.

### Finishing a release { #finish-release }

When the release job of a tag failed for a reason that is fixed in the workflow on main, the
tag's own workflow can't be run again with the fix. Start the release workflow by hand instead,
on main, with the tag as input: in the repository on lorebase, Actions, `release.yml`, "Run
workflow", `tag` set to `X.Y.Z`. The run uses main's `release.yml`, but every job checks out the
tag and builds, checks and publishes its code, as the tag push would have. Each job first
refuses a `tag` that isn't of the form `X.Y.Z`, and the checkout fails on a tag that doesn't
exist. The checks job then compares the checked-out commit with the tag's. What the first run
published stays and is skipped, as above.

### npm tokens, staging and approval { #npm-tokens }

The job doesn't publish to npm directly. It stages the version with `npm stage publish`, and the
maintainer approves it with 2FA. This follows from npm's rules for tokens
([access tokens](https://docs.npmjs.com/about-access-tokens/),
[staged publishing](https://docs.npmjs.com/staged-publishing),
[trusted publishing](https://docs.npmjs.com/trusted-publishers/), as of December 2026):

- npm accepts only granular access tokens. A token without 2FA bypass can't `npm publish` from
  CI, because npm would ask for a 2FA code. Tokens with 2FA bypass can no longer be made for
  this account, and npm plans to take direct publishing from those too (target January 2027).
- Every token type can stage. A staged version is on the registry but not public, and nobody
  can install it. It becomes public when a maintainer approves it, with 2FA, on npmjs.com or
  with `npm stage approve <stage-id>`. npm refuses to stage or publish a version that is staged
  already.
- Trusted publishing (OIDC), npm's way to publish from CI without a token, supports GitHub
  Actions, GitLab CI/CD and CircleCI on their hosted runners. Forgejo is not among them.

`NPM_TOKEN` is a granular token with "Read and write (publish and stage)" on the `@taflor`
packages and no 2FA bypass. It works for staging as it is. A "stage only" token would work as
well and can't publish at all. `npm stage` needs npm 11.15 or newer, so the job installs a pinned
npm before it stages.

After each release:

1. Open npmjs.com, Staged Packages, and check that `@taflor/protocol` `X.Y.Z` is there, staged
   by the token from the release job. The job's log names it.
2. Approve it, with 2FA. Only then can `npm install @taflor/protocol@X.Y.Z` find it.
3. A version that shouldn't go out is rejected there instead. To stage it again, re-run the
   publish job.

The token expires on 6 March 2027. A release after that fails at the npm step. To renew it
before then:

1. On npmjs.com, Access Tokens, generate a new granular access token: read and write (publish
   and stage) for the `@taflor` packages, no 2FA bypass, a new expiry date.
2. In the repository on lorebase, Settings, Actions, Secrets, replace the value of `NPM_TOKEN`.
3. Delete the old token on npmjs.com, and put the new expiry date into this page.

A release whose npm step failed on an expired token is finished by renewing the token and
re-running the publish job, or [by hand with the tag](#finish-release). PyPI and the Forgejo
release skip or replace what the first run did.
