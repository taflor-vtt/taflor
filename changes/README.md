# Changelog fragments

Every change that a user, operator, plugin author or host notices adds one fragment here, in the
same pull request. At a release, `scripts/release.sh` compiles them into `CHANGELOG.md` and removes
them.

File name: `<issue>.<type>.md`, or `+<short-name>.<type>.md` without an issue, e.g.
`+fog-of-war-brush.added.md` or `42.fixed.md`. Types, in the order the changelog lists them:

| type | for |
|---|---|
| `security` | a fixed vulnerability |
| `removed` | something that is gone |
| `deprecated` | something that will go; say since when and until when (SPEC §3.7) |
| `added` | a new feature |
| `changed` | changed behaviour, including breaking changes (say so) |
| `fixed` | a bug fix |

Write one or two sentences in Markdown for the reader of the changelog, not for the reviewer: what
changed for them, not how it was built. Changes to the protocol, `API_VERSION` or the manifest
format name the new version number.

A change a host has to check or act on when it moves to the release starts with "Hosts upgrading
from X.Y:", naming the previous minor release, and the how-to "Upgrading a host"
(`docs/integrating/upgrading.md`) explains it. A breaking change also says so: "Breaking for hosts:".

Pull requests without a user-visible change (tests, refactoring, CI) get the label
`skip-changelog` instead.
