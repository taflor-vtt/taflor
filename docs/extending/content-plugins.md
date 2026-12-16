---
id: content-plugins
summary: "Plugins that bring only data and pictures: the catalogues a data file can fill, cloth patterns and marker styles, labels, the files a content plugin may contain and the checks at install."
kind: how-to
since: 0.11.0
applies_to: pre-release
---

# Content plugins { #content-plugins }

A content plugin adds entries to the table's catalogues from JSON files and pictures. It has no
code and no CSS, so it is the lowest [tier](../glossary.md#tier), T0, and by default a [game
master](../glossary.md#game-master) may install it into their own game. [Your first
plugin](first-plugin.md) builds one step by step. This page covers what a content plugin can
contain.

## Data files { #data-files }

A data file is a JSON object of entries by short name. The manifest names it per
[registry](../glossary.md#registry) under `contributes`, together with the names it holds:

```json
"contributes": {
  "clothPatterns": {"names": ["waves", "dots"], "data": "patterns.json"}
}
```

The file may hold no names that `names` doesn't list. The table
stores an entry as `<plugin>:<name>`. Seven registries take data files, because Taflor uses their
entries only as text, numbers, ids and file paths:

| registry | what an entry is | needs CSS |
|---|---|---|
| `clothPatterns` | a pattern for the table cloth | no |
| `markerStyles` | the look of a map marker | no |
| `noteInks` | an ink for notes and text labels | yes |
| `notePapers` | a paper for notes | yes |
| `noteFonts` | a font for notes | yes |
| `trails` | the marks a moving token leaves | yes |
| `skins` | a look for the whole table | its own kind |

Inks, papers, fonts and trails get their look from a stylesheet, which a content plugin can't
bring. They belong in a [skin](skins.md), which may carry data files as well. Every other registry
takes its entries from JavaScript, in a [client plugin](plugins.md).

Each registry's data file has a JSON Schema, `content/v1/<registry>.json` in `@taflor/protocol`.
[Registries](reference/registries.md) lists the fields of every registry.

## Cloth patterns { #cloth-patterns }

A pattern repeats a tile over the table cloth:

```json
--8<-- "plugins/sea-patterns/patterns.json"
```

- `tile`: an SVG that repeats without a seam, drawn in white with transparency. The table fills
  its shapes with the pattern colour the game master picks and keeps their transparency.
- `size`: the tile's width and height in table pixels at 100 % zoom.
- `detail`: the size of the pattern's features in table pixels, such as one board or one hexagon.
  The pattern fades out when the table is zoomed out so far that they would blur.
- `noise`: for a tile that draws noise with SVG filters (`feTurbulence`). Up to this many screen
  pixels the tile stays an SVG, above it the table draws it as a bitmap, because some browsers
  draw such filters slowly at large sizes. The bundled patterns use 256 or 512.

A game's tables can use the patterns of the plugins the game has switched on. The server refuses
a pattern that none of them registers.

## Marker styles { #marker-styles }

A marker style is a position marker (a pin, a flag) or an effect marker (fire, smoke) in the
marker picker. `group` decides which, `order` the place in the picker.

A position style draws SVG paths in a 64 × 64 box and moves with a `motion`, `bob`, `sway` or
`breathe`:

```json
{
  "buoy": {
    "label": "marker.buoy",
    "group": "marker-position",
    "order": 50,
    "motion": "bob",
    "parts": [
      ["mk-d mk-o", "M20 40h24l-4 12h-16Z"],
      ["mk-m", "M24 18h16v22h-16Z"],
      ["mk-l mk-soft", "M26 20h4v18h-4Z"]
    ]
  }
}
```

Each part is `[classes, path data]` or `[classes, path data, transform]`. The classes colour the
part from the marker's colour:

| class | fill |
|---|---|
| `mk-m` | the marker colour |
| `mk-l` | a lighter shade |
| `mk-d`, `mk-dd` | a darker and a much darker shade |
| `mk-s` | a white shine |
| `mk-metal`, `mk-metal-d` | light and dark metal |
| `mk-gold`, `mk-ink` | gold, near-black ink |
| `mk-bone`, `mk-bone-d` | bone, tinted with the marker colour |

`mk-soft` makes a part translucent, `mk-o` adds a dark outline, `mk-outline` draws the outline
only, and `mk-rim` a light rim.

An effect style is made of `layers`, `[name, count]` each, and an optional `drawing`, a tree of SVG
elements `[tag, attributes, children]` above them. The layers get their look and animation from CSS
on `.table-effect--<plugin>--<name>`, so an effect style needs a stylesheet and belongs in a
[skin](skins.md). A drawing may use `svg`, `g`, `path`, `circle`, `ellipse`, `line`, `polygon`,
`polyline` and `rect` with their geometry attributes, `class` and `transform`, and has at most 600
elements.

## Labels { #labels }

An entry's `label` is a key in the plugin's own texts, or a plain text. The manifest names one flat
JSON file per language:

```json
"labels": {"en": "i18n/en.json", "de": "i18n/de.json"}
```

The table looks a key up in the language of the page, then in English, and shows the key itself
when neither has it. Give English for every key.

## Files { #files }

A content plugin may contain JSON, SVG, PNG, WebP, JPEG, AVIF, WOFF2, glTF (`.glb`, `.gltf`,
`.bin`), Ogg, MP3, WebM, Markdown and plain text files. Any other file type makes the install
fail, and a CSS file makes the plugin a skin. Files and folders whose names begin with a dot are
left out.

The install refuses:

- a data file over 1 MB, or one that doesn't match its registry's schema
- an SVG with scripts, event handlers, `javascript:` URLs, references to other files, a DOCTYPE or
  processing instructions
- a path the manifest names that is not a file of the plugin
- an archive larger than the instance allows (`plugins.max_archive_mb`, 50 MB by default), over
  200 MB unpacked or with more than 2,000 files

Each refusal is one line with the file, the entry and the field.

### Who can read the files { #public }

The files of a plugin that is installed for the whole instance can be read without a login by
everybody who knows their address, `/plugins/<id>/<version>/<path>`. A plugin installed into one
game is served only to those who may open a table of that game. Content that isn't meant for the
public therefore belongs in a plugin for one game. The sheets of the game's system can still read
it ([Content packs](reference/sheet-protocol.md#content)).

## A complete example { #example }

[Content plugin](examples/content.md) in the examples shows every file of `sea-patterns`.
