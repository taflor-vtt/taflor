# Taflor

A self-hosted, plugin-based virtual tabletop for role-playing games: a shared table with maps,
tokens, fog of war, dice and notes in the browser. Taflor runs standalone or inside a host
application. [PhaseSix](https://phasesix.org) is to be its first host.

The core was taken over from PhaseSix's virtual table and made independent of it. 1.0 is the
first standalone release: Taflor runs on a server of its own, from the container image
`lorebase.eu/sven/taflor` ([Self-hosting](https://taflor.org/docs/hosting/)), or as Django apps in
a host project. Effects, skins, dice, tools and game systems are plugins. A system plugin brings
document types, sheets in sandboxed frames and declarative dice. Server extensions add object
kinds, commands, login methods and listeners to the server, and players can log in through OpenID
Connect. What 1.0 leaves for 1.x is in SPEC §14.5.

1.1 makes the standalone server a product of its own. Its start page shows your games as cards
with covers and, for the administrator, the server's state. Each game has one page with its
tables, characters, members, invites and settings. The dice log takes the whole notation of the
`standard` system, such as `4d6kh3` or `6d10>=8`. The management screens cover plugins, systems,
users, server extensions, security, the audit log and a library of 3D objects, which no longer
needs Django's admin. An instance can also start set up from environment variables and secret
files, without the setup wizard, and the hosting docs show that for Docker Compose, Docker Swarm,
Kubernetes and a local network.

The releases are listed in [CHANGELOG.md](CHANGELOG.md). Their packages are on PyPI
(`taflor-server`, `taflor-protocol`), and the JSON Schemas are served at
[taflor.org/schemas](https://taflor.org/schemas/manifest/v2.json). The design is in
[SPEC.md](SPEC.md), the documentation at [taflor.org/docs](https://taflor.org/docs/).

## Layout

| path | what |
|---|---|
| `server/` | `taflor-server`: the Django app `taflor_server`, the standalone project and the table client (`server/README.md` has the development setup) |
| `website/` | taflor.org: product page and documentation site |
| `docs/` | the documentation sources |
| `scripts/` | checks (`check.sh`), versions (`version.py`), releases (`release.sh`) |
| `changes/` | changelog fragments for the next release |

## Support

Taflor is maintained alongside PhaseSix, **without a support promise**. The repository is
https://lorebase.eu/taflor/taflor: issues and changes go there and are triaged when time allows.
https://github.com/taflor-vtt/taflor is a read-only mirror. Report security problems by e-mail as
described in [SECURITY.md](SECURITY.md), not in issues.

Releases, versions and what a host that pins one can rely on: `docs/integrating/versioning.md`.
How a release is made: [RELEASING.md](RELEASING.md).
Changes: [CHANGELOG.md](CHANGELOG.md).

## Licence

The server is GPL-3.0-or-later; the table client, the protocol schemas and the test kit are
MPL-2.0, so plugins may use any licence. Bundled third-party assets keep their own licences
(`REUSE.toml`, `LICENSES/`, `docs/assets.md`). Contributions are accepted under the Developer
Certificate of Origin: sign off your commits (`git commit -s`).
