---
id: first-plugin
summary: "A first plugin from an empty folder to a table: two cloth patterns as a content plugin, packed as a zip, installed into a game and changed again."
kind: tutorial
since: 0.11.0
applies_to: pre-release
---

# Your first plugin { #first-plugin }

This tutorial builds `sea-patterns`, a [content plugin](../glossary.md#plugin-kind) with two
patterns for the table cloth, and puts it on a [table](../glossary.md#table). It needs no code and
no build step: a manifest, a data file, two pictures and their names. The finished plugin is in the
repository under `docs/examples/plugins/sea-patterns/`.

You need a Taflor instance where you are the [game master](../glossary.md#game-master) of a game,
for example one [on your own computer](../hosting/docker.md#local), a text editor and `zip`.

## The folder { #folder }

```text
sea-patterns/
├── table-plugin.json   the manifest
├── patterns.json       the two patterns
├── tiles/
│   ├── waves.svg
│   └── dots.svg
└── i18n/
    ├── en.json         the names in English
    └── de.json         and in German
```

The folder's name is the plugin's id. An id has 2 to 32 characters, lower case letters, digits and
`-`, and starts with a letter or digit. `core` is taken by Taflor itself.

## The manifest { #manifest }

Every plugin has a manifest named `table-plugin.json` at the top of its folder:

```json
--8<-- "plugins/sea-patterns/table-plugin.json"
```

`manifestVersion`, `id`, `version`, `kind` and `title` are required, and `title` needs an English
text. `version` is a version number like `1.0.0`. `kind` is `content`, because the plugin brings
data and pictures only. `contributes` says what the plugin adds: here two entries for the
[registry](../glossary.md#registry) `clothPatterns`, the catalogue of cloth patterns, with their
definitions in `patterns.json`. `labels` names one file of texts per language.

The `$schema` line is optional. An editor that reads JSON Schemas, such as VS Code or a JetBrains
IDE, then completes the fields and marks mistakes while you type. [Manifest](reference/manifest.md)
lists every field.

## The patterns { #patterns }

```json
--8<-- "plugins/sea-patterns/patterns.json"
```

The keys `waves` and `dots` are the short names from the manifest. The table stores a pattern as
`<plugin>:<name>`, so a table that uses the waves stores `sea-patterns:waves`. Each entry has:

- `label`: the key of its name in the plugin's texts
- `tile`: the picture that repeats, a path inside the plugin
- `size`: the tile's width and height in table pixels at 100 % zoom
- `detail`: the size of the pattern's features in table pixels. The pattern fades out when the
  table is zoomed out so far that they would blur.

Installing the plugin checks the file against the registry's schema and refuses an entry with a
missing or unknown field, with a line that names the entry and the field.

## The tiles { #tiles }

A tile is an SVG that repeats without a visible seam. It draws in white with transparency, and
the table colours it with the colour the game master picks under *Pattern*:

```svg
--8<-- "plugins/sea-patterns/tiles/waves.svg"
```

The wave starts and ends at the same height on the tile's left and right edge, so the tiles join.
Taflor refuses an SVG with scripts, event handlers, external references or a DOCTYPE.

## The names { #labels }

`i18n/en.json`:

```json
--8<-- "plugins/sea-patterns/i18n/en.json"
```

`i18n/de.json` has the same keys with the German names. A table shows the names in the language
of the page, and in English where a language is missing.

## Installing it in a game { #install }

Pack the folder as a zip, in the folder above it:

```sh
zip -r sea-patterns.zip sea-patterns -x 'sea-patterns/tests/*'
```

The `-x` keeps a `tests/` folder out of the zip, as the finished example has one ([Testing a
plugin](testing.md)). Test modules are code, and a plugin with code is no longer a content plugin,
so a game master couldn't install it.

At a table of your game, open *Settings*, tab *Table*, and click *Plugins and skin of this game*.
On the game's page, click *Install a plugin into this game*, choose the zip and click *Fetch and
check*. The review shows the tier *T0 content* and, under *Contributes*, `clothPatterns` with
the two names. Click *Install*, then switch the plugin on in the section *Plugins* ([Managing a
game](../using/managing-a-game.md#plugins)).

On a standalone instance the admin can do the same from the command line:

```sh
taflor plugin install sea-patterns.zip --game <game key>
taflor plugin enable sea-patterns --game <game key>
```

Reload the table. Under *Settings*, tab *Table*, the section *Pattern* now offers *Waves* and
*Dots* after the bundled patterns.

![The table cloth with the Waves pattern, and Waves and Dots at the end of the pattern list](img/sea-patterns-waves.png)

If the install refuses the plugin, it lists every problem, one line each, with the file and the
field. Fix them and install again.

## Changing it { #changes }

An installed version can't be replaced by other files: Taflor refuses a second
`sea-patterns 1.0.0` that differs from the first. Raise `version` in the manifest, pack the zip
again and install it. The game keeps the old version until its game master moves it to the new
one on the game's page.

While you work on a plugin, a development link saves these steps. On an instance that runs with
`DEBUG`, the admin links the folder once:

```sh
taflor plugin link /path/to/sea-patterns
```

The instance then serves the plugin straight from the folder, as version `0.0.0-dev+<time>`, and
the browser doesn't cache its files. The command prints that version. The link belongs to the
instance, and your game still uses the zip you installed into it. Switch that off and the linked
version on:

```sh
taflor plugin disable sea-patterns --game <game key>
taflor plugin enable sea-patterns --version <version> --game <game key>
```

From then on a reload of the table shows each change. After a change to the manifest, link it
again and enable the new version the same way.

## Next steps { #next }

- [Content plugins](content-plugins.md) lists every catalogue a content plugin can fill.
- [Skins](skins.md) adds CSS: new inks for text and a look for the whole table.
- [Client plugins](plugins.md) adds JavaScript: effects, menu entries and tools.
- [Testing a plugin](testing.md) checks a plugin without a browser.
  `sea-patterns/tests/test_sea_patterns.mjs` is such a test.
- [Publishing a plugin](publishing.md) offers it to other instances.
