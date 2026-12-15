# Asset inventory

Every bundled third-party asset (fonts, icons, libraries, patterns, sounds, images) with its
source and licence (SPEC §3.1). An asset without a known source is replaced or removed
before the first public release.

This is a stub. It starts with the assets whose status was decided at the cut. The remaining
bundled assets still need entries.

## Entries

| file | source | licence |
|---|---|---|
| `server/taflor_server/static/table/sandbox/yavonian-folk-music.mp3` | Frank Kröner ("Yavonian Folk Music", credited as "efka" in the sandbox) | CC0 1.0 (`LICENSES/CC0-1.0.txt`) |
| `server/taflor_server/static/taflor_manage/vendor/htmx-2.0.11.min.js` | htmx 2.0.11 from the npm package `htmx.org` (`dist/htmx.min.js`, unmodified), for the management screens | 0BSD, `LICENSE-htmx.txt` next to it |

## Website

The product page and the docs site (`website/`) serve two fonts of their own. Both come from the
fontsource npm packages, latin subset, variable woff2. The licence texts sit next to them.

| file | source | licence |
|---|---|---|
| `website/src/assets/fonts/familjen-grotesk.woff2` | Familjen Grotesk by Familjen STHLM, via `@fontsource-variable/familjen-grotesk` 5.3.0 (`familjen-grotesk-latin-wght-normal.woff2`) | SIL OFL 1.1, `OFL-familjen-grotesk.txt` |
| `website/src/assets/fonts/source-serif-4.woff2`, `source-serif-4-italic.woff2` | Source Serif 4 by Adobe, via `@fontsource-variable/source-serif-4` 5.3.1 (`source-serif-4-latin-opsz-normal.woff2`, `-italic.woff2`) | SIL OFL 1.1, `OFL-source-serif-4.txt` |

To check: the copyright line in fontsource's copy of the Source Serif 4 licence reads "Google Inc."
instead of naming Adobe. Replace `OFL-source-serif-4.txt` with the licence file of Adobe's
upstream repository before the first public release.

## Design system

The server's own pages (standalone pages, setup wizard, management screens) share the design
system in `server/taflor_server/static/taflor_ui/`. Its fonts are copies of the website's files
above, with the same licence texts next to them:

| file | source | licence |
|---|---|---|
| `server/taflor_server/static/taflor_ui/fonts/familjen-grotesk.woff2` | copy of `website/src/assets/fonts/familjen-grotesk.woff2` | SIL OFL 1.1, `OFL-familjen-grotesk.txt` |
| `server/taflor_server/static/taflor_ui/fonts/source-serif-4.woff2` | copy of `website/src/assets/fonts/source-serif-4.woff2` (upright only) | SIL OFL 1.1, `OFL-source-serif-4.txt` |

The "to check" note on the Source Serif 4 licence above applies to this copy as well.

Its images are AI-generated: made on our own hardware in ComfyUI with FLUX.3 [klein] (FLUX 3
Image Klein) by Black Forest Labs, from our own prompts (no reference images), then cropped,
scaled and saved as WebP. Workflow `flux3_klein_t2i.json`: diffusion model
`flux3-image-klein-int8-convrot.safetensors`, text encoder `qwen3vl_4b_int8_convrot.safetensors`,
VAE `flux2-vae.safetensors`, 16 steps, cfg 1. Black Forest Labs claims no rights in what the
model makes (section 2.d of its FLUX Kommunity License v1.0), and Sven Bröckling dedicates the
images to the public domain under CC0 1.0. The same holds for the demo table's artwork below.

| file | what | licence |
|---|---|---|
| `server/taflor_server/static/taflor_ui/img/hall.webp` | the lamplit hall behind the top of every page | CC0 1.0 by Sven Bröckling (`LICENSES/CC0-1.0.txt`) |
| `server/taflor_server/static/taflor_ui/img/covers/*.webp` | eight default game covers (cyberpunk, fantasy, horror, sci-fi, sea, steampunk, western, wilderness) | CC0 1.0 by Sven Bröckling (`LICENSES/CC0-1.0.txt`) |
| `server/taflor_server/static/taflor_ui/img/empty.webp` | a board under a candle, for empty states | CC0 1.0 by Sven Bröckling (`LICENSES/CC0-1.0.txt`) |
| `docs/using/img/games-*.webp`, `joining-*.webp`, `docs/hosting/img/*.webp` | screenshots of the pages, which show the hall and the covers (the ones in `docs/using/img/` made by `scripts/docs-shots.sh`) | CC-BY-4.0 (the docs' licence, the images in them are CC0) |

The icons (`server/taflor_server/templates/taflor_ui/icons.html`) are our own drawings under the
REUSE.toml default, GPL-3.0-or-later.

## Note fonts

The `papers` plugin (`server/taflor_server/plugins/papers/fonts/`) bundles four fonts that the
table used to load from the PhaseSix theme (D14): the Google Fonts latin subsets of the same fonts,
weight 400, woff2, fetched on 2026-12-05 from the Google Fonts CSS API
(`https://fonts.googleapis.com/css2?family=<Family>:wght@400`, the `/* latin */` face). Their
licence texts come from `https://raw.githubusercontent.com/google/fonts/main/ofl/<name>/OFL.txt`.

| file | source | licence |
|---|---|---|
| `playfair-display-latin.woff2` | Playfair Display by Claus Eggers Sørensen, Google Fonts `playfairdisplay/v40`, font version 1.203 | SIL OFL 1.1 with Reserved Font Name "Playfair Display", `PlayfairDisplay-OFL.txt` |
| `metamorphous-latin.woff2` | Metamorphous by Sorkin Type, Google Fonts `metamorphous/v22`, font version 1.001 | SIL OFL 1.1 with Reserved Font Name "Metamorphous", `Metamorphous-OFL.txt` |
| `noto-sans-latin.woff2` | Noto Sans by the Noto Project Authors, Google Fonts `notosans/v42`, font version 2.015 | SIL OFL 1.1, `NotoSans-OFL.txt` |
| `oxanium-latin.woff2` | Oxanium by Severin Meyer, Google Fonts `oxanium/v21`, font version 2.000 | SIL OFL 1.1, `Oxanium-OFL.txt` |

The latin subset is a modified version in the strict reading of the OFL, and two of the fonts
carry a Reserved Font Name. The sea-pack plugin ships Pirata One (RFN "Pirata") the same way, and
the CSS names them "Table Playfair", "Table MetaMorphous" and so on, not by the reserved names.

## Demo table

The demo table at `/demo/` (`website/demo/`) uses the table client's fonts (the note fonts above)
and cloth patterns listed below under "Still to inventory", and a battlemap and three pictures of
its own. It has no
music and no token pictures.

Its battlemap and pictures are AI-generated in the same way as the design system's images above,
with the same workflow. `website/demo/img/PROMPTS.md` holds the prompts and seeds, and the table
names the model next to them.

| file | source | licence |
|---|---|---|
| `website/demo/img/sea-cave.webp`, `kesterby.webp`, `false-light.webp`, `cave-mouth.webp` | AI-generated with FLUX.3 [klein] (`img/PROMPTS.md`) | CC0 1.0 by Sven Bröckling (`LICENSES/CC0-1.0.txt`) |
| `server/taflor_server/static/table/sandbox/battlemap.svg`, `battlemap.jpg` | Sven Bröckling (the JPG is the SVG's 2× raster), the server sandbox's battlemap | CC0 1.0 (`LICENSES/CC0-1.0.txt`) |
| `website/src/assets/table-1122.webp`, `table-1122.jpg`, `table-2244.webp` | screenshots of the demo table (own work: its battlemap above, the table client's fonts and cloth patterns) | GPL-3.0-or-later (REUSE.toml default) |
| `docs/extending/img/ui-map-*.png`, `clocks-table.png`, `sea-patterns-waves.png` | screenshots of the table on the demo's battlemap `sea-cave.webp`, taken by `scripts/docs-ui-map.sh` | CC-BY-4.0 (the docs' licence, the battlemap in them is CC0) |
| `docs/using/img/*.png` | screenshots of the table on the demo's battlemap and pictures, made by `scripts/docs-shots.sh`, whose seed draws the characters' pictures (an initial in Source Serif 4 on a coloured ground) | CC-BY-4.0 (the docs' licence, the images in them are CC0) |

## Removed at the cut

These files had no known source. They were left out of the imported history (see
`CUT_POINT.md`) and need a replacement of known source:

| file | used by | stand-in until replaced |
|---|---|---|
| `server/taflor_server/static/table/sandbox/region.jpg` (1800 × 1208, travel map) | the sandbox scene (`sandbox.py`, `REGION_IMAGE`) | `sandbox/region-placeholder.svg` |
| `server/taflor_server/static/table/dev-media/drone.ogg` (audio) | `dev.html` audio demo object (`js/dev/demoObjects.js`, `DEV_MEDIA.audio`) | none, the object is skipped |
| `server/taflor_server/static/table/dev-media/scene.webm` (video) | `dev.html` video demo object (`DEV_MEDIA.video`) | none, the object is skipped |

## Still to inventory

Assets that carry source and licence notes next to them but are not listed here yet: the other
fonts in `plugins/papers/fonts/` and Pirata One in `plugins/sea-pack/fonts/` (OFL / Apache licence
files), the cloth pattern tiles in `plugins/cloth-patterns/tiles/`
(`plugins/cloth-patterns/LICENSE.md`, CC0), the vendored three.js and cannon-es in
`static/table/js/vendor/` (`README.md`, MIT) and `static/table/dev-media/crate.glb` (CC0,
`dev-media/README.md`).
