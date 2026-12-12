# Releasing Taflor

How a release of Taflor is made and published, for the maintainer. What a release means for
those who install or pin it (the product version, the interface versions, pinning) is in the
documentation: [Versioning](https://taflor.org/docs/integrating/versioning/).

## How a release is made

1. Every merged change brings a changelog fragment in `changes/` (see `changes/README.md`), or
   the pull request is labelled `skip-changelog`. CI checks that.
2. When main is ready, its tree passes the full check (`scripts/check.sh full`, the same
   checks as CI).
3. `scripts/release.sh X.Y.Z` on an up-to-date main first runs the API surface check and stops
   if it refuses the release ([API surface](#api-surface)). It then sets `VERSION` to `X.Y.Z`,
   writes the release's surface as the new baseline, compiles the
   fragments into `CHANGELOG.md`, commits "Release X.Y.Z", creates the annotated tag `X.Y.Z` with
   the changelog section as its message, and starts the next development version
   (`X.(Y+1).0.dev0`, or a version given as the second argument). It never pushes. The release
   commit also sets the install examples in `docs/` to `X.Y.Z`: the image tag, the compose file of
   the tag and the package version, the upgrade example included. `scripts/docs_pins.py` holds
   the list of these pins, and the quick checks fail when a page drops one or two disagree.
4. With the maintainer's OK, `git push origin main X.Y.Z`. The tag starts the release job
   (`.forgejo/workflows/release.yml`): all checks and tests, a check that the tag equals
   `VERSION`, then the bundled plugins' bundles and the sdist and wheel
   (`scripts/build-packages.sh`, which fails unless every code plugin in them has a fresh bundle),
   the release notes and `SHA256SUMS`. Then it publishes the packages to PyPI and makes the
   Forgejo release ([Publishing](#publishing-and-its-secrets)). Next to them it builds the standalone image from
   `server/Dockerfile` and pushes it to `lorebase.eu/sven/taflor` as `X.Y.Z` and `latest`.
5. Hosts that pin Taflor hear of the release with its number, date and a short summary.

## API surface

From 1.0 on, semver promises the public API (SPEC §13.4, [Versioning](https://taflor.org/docs/integrating/versioning/)).
`scripts/api_surface.py check` compares it with the surface of the last release in
`api-surface/baseline.json`. It runs in the CI job `api-surface` and in the `surface` unit of
`scripts/check.sh`. The surface has five parts:

| part | what it holds | version |
|---|---|---|
| `plugin-api` | the exports of `@taflor/api` and every declaration they reference, as the `.d.ts` that tsc generates (`scripts/types/plugin-surface.mjs`) | `API_VERSION` of `@taflor/api` |
| `hooks` | the client hooks, `protocol/data/hooks.json` | `API_VERSION` of `@taflor/api` |
| `server-api` | `taflor_server.api.__all__`, the modules it exports (`registry`, `docs`, `hooks`, ...) and the classes of `taflor_server.host`, with their signatures (`scripts/api_surface_server.py`) | `taflor_server.api.API_VERSION` |
| `server-hooks` | the server hooks, `protocol/data/server-hooks.json` | `taflor_server.api.API_VERSION` |
| `schemas` | the JSON Schemas under `protocol/schemas` | their path (`v1`, `v2`) |

Descriptions, titles and comments don't count. The exports that `@taflor/api` marks experimental
(`effects`, `frames`, `pings`, `kinds`, `paths`, `TableObject`, and typedefs whose description
says so) are listed but never checked: they may change within API 1.x.

Each change is either an addition or a break:

- An addition is a new name, a new parameter with a default, or a new property, definition,
  `enum` value or `oneOf`/`anyOf` alternative in a schema or hook. A new `if`/`then` branch in an
  `allOf`, for a condition no branch had before, also counts: that is how the message schemas add
  a message type. So does a schema that gets a later version (`content/v2/x.json` next to
  `content/v1/x.json`): the old version may then change or go.
- Everything else is a break: a removal, a renamed or reordered parameter, a changed default or
  annotation, a new required field, a new constraint, any other change to a declaration of the
  plugin API.

A new `enum` value or `oneOf`/`anyOf` alternative in a schema the server sends (in
`protocol/schemas/protocol/v3`, `server-message.json` and `server/`) passes as an addition, but a
client that switches over the values may not know what to do with it. Reviewers check that every
client reading it ignores what it doesn't know, or treat the change as a break.

The check refuses:

- an addition, unless the interface's `API_VERSION` has a new MINOR (or MAJOR) against the
  baseline.
- a break, unless the interface's `API_VERSION` has a new MAJOR and Taflor's version a new MAJOR
  too. The interface versions are independent of each other, so a break of the plugin API needs
  no new MAJOR of the server API.
- a break of a published schema. Publish its next version next to it instead.
- any change on a patch line, where the version's MAJOR.MINOR equals the baseline's. A PATCH
  release changes no interface.
- additions without an `added` changelog fragment, and breaks without a `removed` or `changed`
  one.

The rules hold once the baseline is a 1.x release. Before that the check prints what it would
refuse and passes, so 0.x releases may still break the API as the [Versioning](https://taflor.org/docs/integrating/versioning/) page allows.

The check can't judge every change: a TypeScript declaration that gained an optional property is
"changed" to it, and so is a breaking one. When a reviewer finds a change it calls a break
compatible, they add it to `api-surface/reviewed.toml` with the digest the check printed and a
reason. The check then counts it as an addition. If the entry changes again, the digest no longer
matches and it needs a new review.

### Updating the baseline

`scripts/release.sh` does it: after `scripts/version.py set X.Y.Z` it runs
`scripts/api_surface.py update X.Y.Z`, which writes the release's surface to
`api-surface/baseline.json` and empties `reviewed.toml`. Both go into the release commit, so the
tag carries the surface it promises and the next check compares with it. The update needs Node
with `scripts/types`' packages (`npm ci`, release.sh runs it) and `server/`'s uv environment.

To make a baseline by hand, for example of an older release, run the dump on a copy of its tree and
set `release` yourself. 0.12.2's baseline was made this way:

```sh
git archive 0.12.2 | tar -x -C /tmp/taflor-0.12.2
(cd /tmp/taflor-0.12.2/server && uv sync --frozen)
scripts/api_surface.py dump --root /tmp/taflor-0.12.2 > /tmp/surface.json
```

`"release": "0.12.2"` then goes into the JSON before it replaces `api-surface/baseline.json`.

## Publishing and its secrets

The `publish` job of `.forgejo/workflows/release.yml` uploads what the `build` job made. 0.4.1 is
the first release it published, because 0.4.0's release job failed before publishing. The job
needs these Forgejo secrets on the repository:

| secret | what it is | scope |
|---|---|---|
| `PYPI_TOKEN_PROTOCOL` | a PyPI API token | the project `taflor-protocol` only |
| `PYPI_TOKEN_SERVER` | a PyPI API token | the project `taflor-server` only |
| `RELEASE_TOKEN` | a Forgejo access token (Forgejo refuses secret names that start with `FORGEJO_`) | `write:repository`, limited to this repository |
| `REGISTRY_TOKEN` | a lorebase.eu access token of the user `sven`, shared by the `image` job and `website.yml`. Without it the `image` job builds the image and doesn't push it | `write:package` |

Each secret reaches only the step that uses it, and the runner masks secrets in the log. The
PyPI tokens come through the step's environment, so they are in no script file and on no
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
- Nothing to npm ([npm](#npm)).

The packages point to the repository on lorebase (https://lorebase.eu/taflor/taflor):
`[project.urls]` in the `pyproject.toml` files.

The job publishes in a fixed order, and every step can run again:

1. **PyPI:** `taflor-protocol` first, because `taflor-server` requires it, then `taflor-server`.
   Both uploads use `--check-url https://pypi.org/simple/`, so uv skips files that are on PyPI
   already. When the server upload fails, re-running the job uploads only the server.
2. **Forgejo release:** the release with the notes, the files and `SHA256SUMS` is created, or
   deleted and created again on a re-run. The tag stays as it is.

A fresh build of `taflor-server` makes files with other hashes (setuptools writes the build
time into them), and PyPI refuses a second file under a name it has. So the build job first
fetches every file PyPI has for the version and puts it into `dist/` in place of its own build,
after checking it against PyPI's sha256. The package checks, the Forgejo release and
`SHA256SUMS` then carry exactly what is on PyPI, and a re-run of one job or of the whole
workflow finishes what the first run left.

### Finishing a release

When the release job of a tag failed for a reason that is fixed in the workflow on main, the
tag's own workflow can't be run again with the fix. Start the release workflow by hand instead,
on main, with the tag as input: in the repository on lorebase, Actions, `release.yml`, "Run
workflow", `tag` set to `X.Y.Z`. The run uses main's `release.yml`, but every job checks out the
tag and builds, checks and publishes its code, as the tag push would have. Each job first
refuses a `tag` that isn't of the form `X.Y.Z`, and the checkout fails on a tag that doesn't
exist. The checks job then compares the checked-out commit with the tag's. What the first run
published stays and is skipped, as above.

## The example plugins

A release carries no plugins. The example plugins of the docs, `docs/examples/plugins/`, are
released one by one in [taflor/plugins](https://lorebase.eu/taflor/plugins), with tags
`<id>@<version>`, and the docs link those releases. The two copies have to stay in step: a change
to an example here needs a new version of that plugin, the same change in taflor/plugins and a
release there, and the docs' links name the new version. A change that alters no file of the
archive (only its tests) needs no new version.

The example server extension `docs/examples/extensions/clocks` works the same way. Its copy in
taflor/plugins is `extensions/clocks`, with the same files, and its releases are wheels with tags
`<package>@<version>`, such as `taflor-clocks@1.0.0`. Its version is `version` in its
pyproject.toml and in the descriptor in `apps.py`. After its release, the registry's listing
`extensions/clocks.toml` gets the new version with the wheel's sha256 and size, and the docs'
links name it (`docs/extending/first-server-extension.md` and the example in
`docs/extending/reference/plugin-registry.md`).

## npm

Taflor publishes nothing to npm from 0.8.0 on (decided on 7 December 2026). Milestone M4 decides
again whether the testkit, the protocol package and perhaps the client go to npm (§14.5):

- `protocol/package.json` and `testkit/package.json` are `"private": true`, so `npm publish`
  refuses them. The repository still uses them: the client's and the testkit's tests read the
  protocol package from the checkout, and `scripts/version.py` keeps their version.
- The `@taflor` scope stays reserved on npm. The versions of `@taflor/protocol` published up to
  0.7 stay there as they are, neither unpublished nor deprecated, and no new ones follow.
- The JSON Schemas are served at their `$id`, `https://taflor.org/schemas/<path>`, by the website
  image (`website/Dockerfile`), with CORS open, so editors and validators can fetch them. A
  plugin manifest that names `https://taflor.org/schemas/manifest/v2.json` in `$schema` gets
  completion in the editor.
- A plugin author who works in JavaScript only runs Taflor from its container image
  (`lorebase.eu/sven/taflor`) and tests against that.
- The repository secret `NPM_TOKEN` is no longer read by any workflow. The maintainer can delete
  it on lorebase and revoke the token on npmjs.com.

If M4 brings npm back, it comes as one step: the client as a package of its own, the testkit on
top of it, and staged publishing in the release job. The release job of 0.7.1 has the staging
steps (`git show 0.7.1:.forgejo/workflows/release.yml`), and that version of this page has npm's
rules for tokens from CI.
