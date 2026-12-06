# S4 baseline: the T24 gate, main against itself

The baseline of S4 (SPEC §13.4, D20), taken 2026-12-05 on the gate host, a quiet desktop.
It's an A/A run: `ab.mjs` with A and B both main at `6378397`. That gives the absolute numbers
of the busy scene, and the noise floor of each measure on that host.

Command (the team's remote gate script, `remote-gate.sh 6378397 6378397`, tools at `2a5dba9`). Everything ran in a
temporary directory on the host: a private PostgreSQL, a uv virtualenv from main's `uv.lock`,
headless Chrome with ANGLE `gl-egl` and headless Firefox.

What it shows:

- Chrome is steady. Every budgeted measure of identical code came out within ±1.1 %, well
  inside its budget: load p50, idle task time, pan and drag p95. The census is clean. Roll and
  cursors task time move by about ±6 %; they have no budget.
- Firefox is not, for the cold load and for pan. Identical code came out +14.3 % on load and
  −12.0 % on pan p95. The single loads range from 430 ms to 1000 ms on both sides, so a median
  of 15 doesn't hold +10 %. Firefox headless drew without WebGL (software WebRender), at
  ~134 ms idle frame p95. Before a Firefox load or pan FAIL counts, the gate should be repeated,
  or run with more loads (`--loads 10`) and rounds. Drag and idle were steady.

## The report (A/A: the FAIL is Firefox load noise, see above)

- A: `6378397` (Merge S4-B5 part 1: @taflor/testkit first cut (without mountPlugin))
- B: `6378397` (Merge S4-B5 part 1: @taflor/testkit first cut (without mountPlugin))
- Tools (ab.mjs, perf.mjs, ffperf.mjs, seed.py): `2a5dba9`
- Phases: load, idle, pan, drag, roll, cursors, census
- Scene: the S4 busy scene (seed.py) on the stand-in host, GM view, 1920×1080 @1 (Chrome), 1280×720 (Firefox, headless); 3 rounds, A and B alternating, medians; 5 s per phase, 5 cold loads per round
- Google Chrome 158.0.8127.107, Mozilla Firefox 161.0.1, node v26.13.1, 24 CPUs (12th Gen Intel(R) Core(TM) i9-12900), the gate host
- Chrome WebGL renderer: ANGLE (Intel, Mesa Intel(R) UHD Graphics 770 (ADL-S GT1), OpenGL ES 3.2) (ANGLE gl-egl)
- Firefox WebGL renderer: no WebGL
- Load average before: 0.5, 0.5, 0.4; after: 1.8, 1.5, 1.0

| browser | phase | measure | A | B | change | budget | result |
|---|---|---|---|---|---|---|---|
| Chrome | load | p50 ms to first rendered state | 800.1 | 791.5 | -1.1 % | ≤ +10 % | pass |
| Chrome | load | JS modules | 175 | 175 | +0.0 % | – | info |
| Chrome | load | JS KB | 3088 | 3088 | +0.0 % | – | info |
| Chrome | idle | main-thread task ms/s | 217.1 | 215.9 | -0.6 % | ≤ +5 % | pass |
| Chrome | idle | frame p95 ms | 16.8 | 16.7 | -0.6 % | – | info |
| Chrome | pan | frame p95 ms | 16.7 | 16.7 | +0.0 % | ≤ +10 % | pass |
| Chrome | drag | frame p95 ms | 16.7 | 16.7 | +0.0 % | ≤ +10 % | pass |
| Chrome | roll | frame p95 ms | 16.8 | 16.8 | +0.0 % | – | info |
| Chrome | roll | main-thread task ms/s | 372 | 393 | +5.6 % | – | info |
| Chrome | cursors | frame p95 ms | 33.4 | 33.4 | +0.0 % | – | info |
| Chrome | cursors | main-thread task ms/s | 294 | 276 | -6.4 % | – | info |
| Firefox | load | p50 ms to first rendered state | 621.1 | 709.7 | +14.3 % | ≤ +10 % | **FAIL** |
| Firefox | load | JS modules | 175 | 175 | +0.0 % | – | info |
| Firefox | load | JS KB | 3088 | 3088 | +0.0 % | – | info |
| Firefox | idle | frame p95 ms | 134.0 | 133.1 | -0.6 % | – | info |
| Firefox | pan | frame p95 ms | 133.1 | 117.1 | -12.0 % | ≤ +10 % | pass |
| Firefox | drag | frame p95 ms | 83.7 | 83.7 | +0.0 % | ≤ +10 % | pass |
| Chrome | census | endless hidden animations | 0 | 0 | none new | none new | pass |

The per-frame hook budget (≤ 0.5 ms per plugin) is not measured yet: there are no plugin frame hooks.
