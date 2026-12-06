# T24 report: sandbox lag and cloth pattern performance

Commit `c2478b8c` on a PhaseSix work branch, based on PhaseSix's main `ef830e04`. The numbers, harness and screenshots were kept outside the repository.

## Cause
The sandbox code path is not the problem. `SandboxSync` extends `OfflineSync` and has no polling, socket fallback, debug overlay or timers. The cost comes from the **demo scene**: a normal table seeded with the same objects (`seed.py`: battlemap with fog style "fog", 3 candles, notes, tokens) costs exactly the same. Typical normal tables lack both effects that run all the time in the scene:

1. **Three flickering candles** (`PropLayer`, the main cost):
   - While a flickering light is on screen, the full-viewport three.js canvas is rendered **every frame** (60/s), with antialiasing, at 3840×2160 on DPR 2.
   - Each frame also set the light pools' inline `opacity`. With `transition: opacity 0.35s` on `.table-prop-light`, that restarted 3 transitions every frame (the census showed 3 running "opacity" animations).
   - Side effect of the inline opacity: a hidden flickering candle's pool lost its 0.45 "hidden" opacity.
2. **Drifting fog-of-war layers** (style "fog"): already stepped at 12/s. That design stays; it costs about 90 ms/s of GPU-thread time at idle.

## Fix (`PropLayer.js`, `table.css`, README)
- The flicker changes in steps: `FLICKER_STEPS_PER_SECOND = 12`, like the fog's `STEPS_PER_SECOND`, on a grid of the page clock.
  - Between steps the loop sleeps on a timer and draws nothing: 12 renders/s instead of 60 (checked through `propLayer.renders`).
  - Stop and resume are unchanged: the prop-lights switch, reduce effects, a hidden page or off screen stop the loop, and switching back on resumes it (checked).
- The pool's flicker is now the opacity of its glow (`::before`, `--light-flicker`), not the pool's own opacity:
  - No transitions restart any more (0 running animations, was 3).
  - The hidden-prop fade and the 0.45 now also apply to flickering lights.
  - The screenshots before and after look the same (`sandbox-old.png`, `sandbox-new.png`).

## Numbers
Headless Chrome with the real GPU, 1920×1080 @ 2, 3 rounds, median. Old = main's table static (2nd server), new = this branch, measured alternately. Busy time is per thread, from the trace's top-level tasks. Frame times were already ~16.7 ms on this fast GPU, so CPU and GPU time show the difference.

| page | phase | fps | p95 ms | main thread task ms/s | GPU thread busy ms/s | renderer main busy ms/s |
|---|---|---|---|---|---|---|
| sandbox old | idle | 59.7 | 16.7 | 334 | 373 | 160 |
| **sandbox new** | idle | 60.0 | 16.7 | **112** | **163** | **77** |
| sandbox old | pan | 58.8 | 16.8 (max 50) | 429 | 375 | 293 |
| **sandbox new** | pan | 60.0 | 16.7 (max 16.8) | **190** | 383 | **135** |
| sandbox old | drag | 55.8 | 16.8 | 586 | | |
| **sandbox new** | drag | 57.8 | 16.8 | **446** | | |
| normal table, same scene, new | idle | 60.0 | 16.7 | 222 | 254 | 115 |
| normal table, same scene, new | pan | 59.8 | 16.8 | 255 | 411 | 167 |
| normal table, no candles/fog motion | idle | 60.1 | 16.7 | 107 | 2 | 90 |
| normal table, no candles/fog motion | pan | 60.0 | 16.8 | 207 | 339 | 147 |

(Drag: recheck run, `drag-recheck.md`. The first run had one noisy outlier.)

- The new sandbox is on par with a normal table:
  - Idle main thread 112 vs 107 ms/s on a table without effect motion.
  - Pan 190 vs 207 ms/s.
  - The remaining 163 ms/s of GPU time at idle are the 12/s steps of fog and candles.
- Software renderers (SwiftShader, Firefox headless with software WebRender) saturate on any changed frame of this 1920 scene (~120–170 ms per frame):
  - Old and new sandbox both run at 5–8 fps idle there.
  - With both effects off they reach 60.
  - The step cap can't show a gain there; only switching the effects off does (`ablate-swiftshader.md`, `ff-ablate.md`).

## Cloth pattern: not reproducible
Same scene, prop lights and fog motion off, real-GPU Chrome DPR 2 (`pattern-gpu-dpr2.md`, `pattern-image.md`):
- Patterns tested: none, linen, grain, marble, planks, hex, and an uploaded cloth image.
- idle 60 fps each, pan 60 fps, wheel zoom 43–49 fps each (no pattern: 48). GPU and main-thread time are within noise.
- Headless Firefox (`ff-ablate.md`): idle 60 fps with every pattern; pan 11 fps with a pattern vs 7 without (noise of software rendering).

I found no pattern cost to fix. Proposal: ask the user for browser, display DPR and the pattern key. A quick check is the Performance tab's "Cloth pattern" switch. If it helps there, measure on that machine.

## Found on the way (not fixed, outside the sandbox)
- On every normal table, the character panel's loading bar runs its `table-panel-loading` animation without end.
  - It does so even while the panel is closed (visibility hidden) and the bar is invisible (`.table-character-panel__loading::before`, `table.css` ~8509).
  - It costs about 45 ms/s of main-thread time at idle: renderer busy 89 → 45 ms/s when it is stopped (`ab5.md`).
  - Proposed fix: animate only under `.table-character-panel.is-loading`.

## Checks
- `manage.py test --keepdb --parallel 12 apps.table` on Postgres: `Ran 487 tests ... OK`.
- `npx -p typescript@5.6.3 tsc -p apps/table/static/table` reports 75 errors, none in PropLayer.js; the rest were not touched.
- stylelint on table.css is clean.
- `claude-herdr check` was not run: the project has no check hook.

## Harness (t24-perf/)
- `seed.py` builds normal tables with the sandbox scene and patterns; `scratch_settings*.py` (8124 = branch, 8125 = main's table static via STATICFILES_DIRS).
- `perf.mjs`: Chrome CDP; idle/pan/drag/wheel; `~effect` variants via `table.effectsOff`; `--trace` adds per-thread busy time.
- `ffperf.mjs`: Firefox over WebDriver BiDi.
- `check.mjs`, `census.mjs`: evaluation and animation census.
