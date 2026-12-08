---
id: example-skin
summary: "Two skin plugins with every file: ink-cobalt adds an ink for text labels, harbour-skin a look for the whole table."
kind: reference
since: 0.11.0
applies_to: pre-release
---

# Skin: ink-cobalt and harbour-skin { #example-skin }

Both plugins bring data and CSS without code, so both are tier T1. [Skins](../skins.md) explains
the parts.

## ink-cobalt { #ink-cobalt }

`ink-cobalt` adds the ink *Cobalt* for text labels.

```text
ink-cobalt/
├── table-plugin.json
├── inks.json
├── inks.css
└── i18n/
    ├── en.json
    └── de.json
```

The manifest names the stylesheet under `styles` and the ink's data file under `contributes`:

```json
--8<-- "plugins/ink-cobalt/table-plugin.json"
```

`inks.json` names the ink and its label key:

```json
--8<-- "plugins/ink-cobalt/inks.json"
```

`inks.css` gives the ink its colour. The table writes the ink's id into `data-note-ink`, with `--`
in place of `:`:

```css
--8<-- "plugins/ink-cobalt/inks.css"
```

`i18n/en.json` and `i18n/de.json`:

```json
--8<-- "plugins/ink-cobalt/i18n/en.json"
```

```json
--8<-- "plugins/ink-cobalt/i18n/de.json"
```

## harbour-skin { #harbour-skin }

`harbour-skin` is a table skin: teal accents, dark blue-green panels, a serif heading font, and
riveted token frames and wooden planks where nobody chose otherwise.

```text
harbour-skin/
├── table-plugin.json
├── skins.json
├── harbour.css
└── i18n/
    ├── en.json
    └── de.json
```

The manifest declares one entry of the registry `skins`. It has no `styles`, because the skin's
entry names its own stylesheet, which loads only while a game uses the skin:

```json
--8<-- "plugins/harbour-skin/table-plugin.json"
```

`skins.json` sets the [skin tokens](../reference/registries.md#skin-tokens), the stylesheet and
the defaults:

```json
--8<-- "plugins/harbour-skin/skins.json"
```

`harbour.css` holds the rules the tokens can't express. Each selector begins with the table's root
while it carries this skin:

```css
--8<-- "plugins/harbour-skin/harbour.css"
```

`i18n/en.json` and `i18n/de.json`:

```json
--8<-- "plugins/harbour-skin/i18n/en.json"
```

```json
--8<-- "plugins/harbour-skin/i18n/de.json"
```

Neither plugin has tests of its own. Taflor's checks start both through the testkit
(`server/taflor_server/tests/js/test_docs_examples.mjs`), check the registered entries and that the
ink's selector matches what the table writes.
