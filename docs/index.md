---
id: home
summary: What Taflor is, the four parts of its documentation and who each part is for.
kind: explanation
since: 0.1.0
applies_to: pre-release
---

# Taflor documentation { #home }

Taflor is a virtual tabletop for role-playing games that you host yourself. A group meets at a
shared table in the browser, with maps, tokens, dice, notes and a game master who decides what the
players see. Dice, effects, skins, tools and game systems come as plugins.

Taflor is in development and has not reached 1.0. The latest release is
<!-- generated: latest-release -->, and the [changelog](changelog.md) lists what each release
changed. These pages follow the development version, so they can describe a change that comes
with the next release. Pages about parts that aren't built yet say so.

## The four parts { #parts }

| part | for | covers |
|---|---|---|
| [Using Taflor](using/index.md) | game masters and players | joining a game, the table, tokens, dice, maps, fog of war, notes and the game's settings |
| [Hosting Taflor](hosting/index.md) | people who run an instance | requirements, installing with or without Docker, configuration, users, plugins, backups and upgrades |
| [Extending Taflor](extending/index.md) | plugin and system authors | writing plugins, skins and systems, testing and publishing them, and the reference of every interface |
| [Integrating Taflor](integrating/index.md) | Django developers | adding Taflor to an existing Django project and connecting it to the project's users, characters and rules |

Each page can be read on its own. Terms with a dotted underline show a short definition when you
point at them, and the [glossary](glossary.md) explains every term with a link to its page.

## For agents and scripts { #for-agents }

Every page is also served as Markdown next to its HTML (`index.md` instead of `index.html`).
[`llms.txt`](/docs/llms.txt) lists all pages with a one-line summary, and
[`llms-full.txt`](/docs/llms-full.txt) has the whole documentation in one file. The search index is
static (`search/search_index.json`).
