---
id: home
summary: What the Taflor documentation covers and how far it is.
kind: explanation
since: 0.1.0
applies_to: pre-release
---

# Taflor documentation { #home }

Taflor is a virtual tabletop for role-playing games, made to host yourself. Effects, skins, dice
and tools are plugins, and game systems are to follow. It started as the virtual table of PhaseSix
and is now a project of its own.

!!! note "Pre-release"
    Taflor is in its `0.x` releases, before 1.0. The plugin system is built and the core's own
    features run on it, and from 0.8.0 Taflor runs standalone (M1). Since 0.9.0 (M2) it installs
    plugins of your own and has management screens. Full game systems and server extensions follow
    with the milestones M3 and M4. Pages
    for parts that aren't built yet say so. The design specification describes the whole system.
    It is [SPEC.md](https://lorebase.eu/taflor/taflor/src/branch/main/SPEC.md) in the repository,
    and the section numbers (§) on these pages refer to it.

    The latest release is <!-- generated: latest-release -->, and the [changelog](changelog.md)
    lists what each release changed. The server installs with `pip install taflor-server`, on
    Python 3.14 or later with PostgreSQL 15 or later, and runs as a Django app in a host project.
    From 0.8.0 it also runs on a server of its own, from the container image
    `lorebase.eu/sven/taflor` ([Self-hosting](how-to/operations.md)). Since 0.9.0 its games have
    simple characters and NPCs, which the table offers as tokens. Full game systems come with M3.
    The protocol package is `taflor-protocol` on PyPI, and its JSON Schemas are served at
    `https://taflor.org/schemas/`. These pages follow the development version, so they may describe
    a change that comes with the next release.

## What is here { #what-is-here }

| section | for | state |
|---|---|---|
| [Getting started](tutorials/index.md) | game masters who want to run a table | [Your first table](tutorials/first-table.md) on a standalone instance, with 0.8.0 |
| [Concepts](explanation/index.md) | everyone: the words the rest of the docs use, and [how plugins fit in](explanation/plugins.md) | current |
| [Writing a plugin](how-to/plugins.md) and [testing it](how-to/testing.md) | people who write effects, skins, menus, tools or dice add-ons | current, and [installing](how-to/installing-plugins.md) since 0.9.0 |
| [Systems and dice](how-to/systems.md) | people who bring a game's dice to Taflor | dice: current; full systems with M3 |
| [Server extensions](how-to/extensions.md) | Python developers extending the server | placeholder, M4 |
| [Self-hosting](how-to/operations.md) and the [standalone image](reference/standalone.md) | admins running an instance | current (0.8.0) |
| [Releases and versioning](explanation/releases.md) | hosts and admins who pin or upgrade a release | current |
| [Changelog](changelog.md) | everyone who wants to know what a release changed | current |
| [Reference](reference/index.md) | registries, hooks, plugin API, bundled plugins | current; generated API pages with M4 |

## For agents and scripts { #for-agents }

Every page is also served as Markdown next to its HTML (`index.md` instead of `index.html`).
[`llms.txt`](/docs/llms.txt) lists all pages with a one-line summary, and
[`llms-full.txt`](/docs/llms-full.txt) has the whole documentation in one file. The search index is
static (`search/search_index.json`).
