# Cloth patterns: licences

The plugin's manifest and `patterns.json` are MPL-2.0, like the table client (`REUSE.toml`).

The SVG tiles in `tiles/` (`grain`, `linen`, `marble`, `planks`, `flagstones`, `cobbles`,
`hex`, `argyle`, `scales`, `damask`, `stars`, `topo`, `circuit`) were drawn for PhaseSix: from
code, with SVG paths and the noise filters built into SVG (`feTurbulence`). They use no third-party
artwork, fonts or images.

They are dedicated to the public domain under CC0 1.0 Universal
(<https://creativecommons.org/publicdomain/zero/1.0/>): copy, change and redistribute them freely,
with or without credit.

Each tile repeats seamlessly. Only its alpha channel counts: the table fills it with the pattern
colour (`clothPatterns.js`), so the white fill in the files is never seen as such.
