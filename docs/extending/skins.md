---
id: skins
summary: "Writing a skin plugin: stylesheets and fonts, new inks, papers, fonts and trails, a look for the whole table with skin tokens and defaults, and the colours of the dice effects."
kind: how-to
since: 0.11.0
applies_to: pre-release
---

# Skins { #skins }

A [skin](../glossary.md#skin) plugin brings CSS and fonts, and data files like a [content
plugin](content-plugins.md). It has no JavaScript. That makes it tier T1: its CSS can restyle the
whole table, which includes hiding parts of it or imitating them, so an instance lets game
masters install skins only where its admin allows it.

A skin does two kinds of things. It adds entries whose look is CSS, such as an ink for text
labels. And it can set the look of the whole table, as a table skin that a game chooses.

## Stylesheets { #styles }

The manifest lists the plugin's stylesheets under `styles`. Every table of a game that has the
plugin on loads them:

```json
--8<-- "plugins/ink-cobalt/table-plugin.json"
```

A skin may not declare `entry`, `sheets`, `frames` or `csp`. The install refuses such a manifest,
and the table page refuses a skin with an `entry`.

Where the table shows an entry of a registry, it writes the entry's id into a data attribute, with
`--` in place of the `:` of the stored id. The ink `ink-cobalt:cobalt` is
`data-note-ink="ink-cobalt--cobalt"` in the page. Select that value in your CSS.

## Inks, papers, fonts and trails { #note-looks }

`ink-cobalt` adds one ink for text labels. Its data file names the ink:

```json
--8<-- "plugins/ink-cobalt/inks.json"
```

Its stylesheet gives the ink its colour, on the text label and on its tile in the inspector:

```css
--8<-- "plugins/ink-cobalt/inks.css"
```

The other registries with a look in CSS work the same way:

| registry | the table sets | on |
|---|---|---|
| `noteInks` | `data-note-ink` | `.table-note` and `.table-inspector__ink` |
| `notePapers` | `data-note-style` | `.table-note` |
| `noteFonts` | `data-note-font` | `.table-note` |
| `trails` | the class `.table-token-trail--<plugin>--<name>` | each mark of the trail |

A paper's entry may name the font it starts with (`"font": "papers:hand"`), a trail's entry its
spacing, lifetime and scatter ([Registries](reference/registries.md)). The bundled `papers` and
`trails` plugins are the largest examples, in `server/taflor_server/plugins/`.

A font comes as a WOFF2 file in the plugin with an `@font-face` rule in the stylesheet. A
`url()` in a stylesheet is relative to the stylesheet. An installed plugin's files are served
under a path with its version, so a new version of the plugin gets new URLs and no browser keeps
the old font:

```css
@font-face {
  font-family: "Harbour Hand";
  src: url("fonts/harbour-hand.woff2") format("woff2");
  font-display: swap;
}

.table-note[data-note-font="harbour-skin--hand"] {
  font-family: "Harbour Hand", cursive;
}
```

## A look for the whole table { #table-skins }

A table skin is an entry of the `skins` registry:

```json
--8<-- "plugins/harbour-skin/skins.json"
```

- `tokens` sets the core's custom properties: colours, sizes and the heading font. A skin may set
  only these, and each value has to match its type exactly, or the plugin fails to start. [Skin
  tokens](reference/registries.md#skin-tokens) lists them.
- `stylesheet` is a CSS file of the plugin with the skin's own rules.
- `defaults` names a token frame and a cloth pattern by their full ids. They apply where nobody
  chose: the frame on the tokens of members who chose no frame, the pattern on a table whose
  pattern was never set. A choice someone made wins.

The game master chooses the skin on the game's page ([Managing a
game](../using/managing-a-game.md#skin)), from the skins of the plugins the game has on. On a
[host](../glossary.md#host) the host names it in the page config, as `host.theme.skin`.

While the skin is on, the table's root carries `data-skin="harbour-skin--harbour"`. Begin the
selectors in the skin's stylesheet with it:

```css
--8<-- "plugins/harbour-skin/harbour.css"
```

The attribute keeps the rules off tables with another skin. It also gives them more weight than a
rule of the same shape from another plugin, whose stylesheet may load after the skin's. Select
`.table-root[data-skin=…]` and not `[data-skin=…]` alone: the dice cards and the dice panel carry a
`data-skin` of their own, for the dice skins.

A skin that registers late applies when it arrives, and one whose plugin stops is taken off. A skin
id that no plugin registers leaves the table in the core's look, with one warning in the browser's
console.

## Dice colours { #dice-colours }

The dice effects take their colours from custom properties on the dice layer, one per event:
`--dice-one`, `--dice-six`, `--dice-explode`, `--dice-crit` and `--dice-megacrit`. A skin's
stylesheet may set them. Write each as `#rrggbb`: the effects read the value as one opaque colour,
and a translucent colour or any other value falls back to the event's own colour.

## Complete examples { #examples }

[Skin](examples/skin.md) in the examples shows every file of `ink-cobalt` and `harbour-skin`.
