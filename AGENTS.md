# AGENTS.md

Notes for coding agents working on Taflor. `README.md` is the overview, `SPEC.md` the specification,
`RELEASING.md` the release process and `docs/` the documentation.

## Repositories

Taflor spans three repositories on lorebase.eu. They are checked out side by side:

| repository | local checkout | what it holds |
|---|---|---|
| `taflor/taflor` | `taflor/` (this one) | the server library, the table client, the protocol and its schemas, the bundled plugins, the docs and the website taflor.org |
| `taflor/registry` | `../taflor-registry/` | the plugin and system registry: one TOML entry per listed plugin or server extension, the CI that checks, mirrors and signs `index.json`, and the submission service (`service/`) |
| `taflor/plugins` | `../taflor-plugins/` | the first-party plugins and systems, one folder per plugin, released one by one with tags `<id>@<version>` |

All three belong to the same work. A change to the catalogue schema, the manifest schema or the
install validator in this repository can break the registry's CI or the plugins' builds, so check
the other two when you touch `protocol/schemas/catalogue/`, `protocol/schemas/manifest/`,
`server/taflor_server/installs/` or SPEC §10.12 (the registry). The registry and the plugins pin a
released `taflor-server` for validation, so they follow a Taflor release, not Taflor's main.

## Rules for every repository

- Every commit is signed off (`git commit -s`). CI checks the DCO.
- Run the checks of what you changed before you hand work over: `claude-herdr check` here,
  `scripts/check.sh` in `taflor-plugins` and in `taflor-registry`.
- Nothing is pushed, tagged or released without the maintainer's OK.
- English texts follow British spelling. Schemas under `protocol/schemas` are public API: change
  them only by addition, or publish a new version next to the old one.
