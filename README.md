# Taflor

A self-hosted, plugin-based virtual tabletop for role-playing games: a shared table with maps,
tokens, fog of war, dice and notes in the browser. Taflor runs standalone or inside a host
application; [PhaseSix](https://phasesix.org) is the first host.

Taflor is in development: the core was taken over from PhaseSix's virtual table and is being
made independent of it. There is no release yet. The design is in [SPEC.md](SPEC.md), the
documentation at [taflor.org/docs](https://taflor.org/docs/).

## Layout

| path | what |
|---|---|
| `server/` | `taflor-server`: the Django app `taflor_server`, the standalone project and the table client (`server/README.md` has the development setup) |
| `website/` | taflor.org: product page and documentation site |
| `docs/` | the documentation sources |
| `scripts/` | checks (`check.sh`), versions (`version.py`), releases (`release.sh`) |
| `changes/` | changelog fragments for the next release |

## Support

Taflor is maintained alongside PhaseSix, **without a support promise**. Issues are welcome and
are triaged when time allows. Report security problems by e-mail as described in
[SECURITY.md](SECURITY.md), not in issues.

Releases, versions and what a host that pins one can rely on: `docs/explanation/releases.md`.
Changes: [CHANGELOG.md](CHANGELOG.md).

## Licence

The server is GPL-3.0-or-later; the table client, the protocol schemas and the test kit are
MPL-2.0, so plugins may use any licence. Bundled third-party assets keep their own licences
(`REUSE.toml`, `LICENSES/`, `docs/assets.md`). Contributions are accepted under the Developer
Certificate of Origin: sign off your commits (`git commit -s`).
