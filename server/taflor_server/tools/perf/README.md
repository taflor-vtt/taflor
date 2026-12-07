# Perf harness (T24)

The browser perf harness that gates every core and extraction step (SPEC §7.10.3 P-6, hot-path rule P-7).
It was written in the PhaseSix repo for the tasks T24, T25 and T26 (November 2026), but never
committed there: it lived in untracked folders of the PhaseSix checkout (`t24-perf/`, `t25-perf/`
and `t26-perf/`). These files are copies of those scripts as they stood at the cut point (see
`CUT_POINT.md` at the repository root), so they have no history before this commit. Measurement
results (JSON, logs, screenshots) were left behind; `report-T24.md` keeps the T24 baseline.

The tracked effects benchmark from PhaseSix stays one level up: `../effects_perf.mjs`.

| file | from | what it does |
|---|---|---|
| `ab.mjs` | S4 | the gate in one command: this checkout against a revision, Chrome and Firefox, budgets of SPEC §13.4 (see below) |
| `perf.mjs` | t24 | Chrome over CDP on the GPU through ANGLE (`--angle` or `$CHROME_ANGLE`; headless on a host without a display the default may find none, `gl-egl` or `vulkan` then do; the reports name the WebGL renderer). Phases load, idle, pan, drag, wheel, roll, cursors, census (S4 added load, roll, cursors, census). Page specs `key~effect+effect=url` switch effects off through localStorage `table.effectsOff`. `--cookies host=KEY,...` gives each host its session. `--trace` adds per-thread busy time (sum of `ThreadControllerImpl::RunTask`) |
| `ffperf.mjs` | t24 | the same in headless Firefox over WebDriver BiDi (Firefox no longer speaks CDP), phases load, idle, pan, drag, wheel. With `--xvfb` headful on a private Xvfb, with WebGL (see below) |
| `xvfb.mjs` | S5 | the private X server of `ffperf.mjs --xvfb`: Xvfb on a display number it picks itself, a random cookie in the browser's temp dir, no TCP and no socket file. Stopped with the tool, its lock file in /tmp included. Tests: `tests/js/test_perf_xvfb.mjs` |
| `csp-run.mjs` | M2-9 | the CSP violation run: this checkout served as production with `TABLE_CSP = "enforce"`, the T24 seed, the `lantern` example and a probe plugin installed and enabled (the probe's manifest names an origin for `img-src` and `connect-src`, which must be in the policy, and its code loads from there). It loads the table pages (GM, player, a visitor without a seat) and the dev harness (`dev.html` in its modes, preview among them, and `js/dev/*.html`, served with the table page's policy) in Chromium and Firefox, records `securitypolicyviolation` events from document start and counts the server's `CSP report` lines. A canary (an inline script, an image from another origin) checks that the recorder and the reports work. Exits 1 on any violation or report: `node server/taflor_server/tools/perf/csp-run.mjs [--browsers chrome,firefox] [--seconds 8] [--plugin <folder>] [--keep] [--no-canary]` |
| `check.mjs` | t24 | evaluates an awaited expression on a page after it settles, optionally with a screenshot |
| `census.mjs` | t24 | prints the running animations of each page (`getAnimations()`), grouped by target class and name, to find hidden loops (t25 has the same script on another port) |
| `static.mjs` | S4 | the front server of an A/B side with `ab.mjs --static prod` or `prod-h2`. It serves /static/ (the side's `collectstatic` dir) and /media/ from disk as nginx does: Content-Type, ETag and Last-Modified with 304, byte ranges and `nosniff`. Versioned URLs (`?v`) get `public, max-age=31536000, immutable`, the rest of /static/table/ gets `no-cache` as PhaseSix sends it. Everything else, websockets included, goes to daphne. Without `--tls` it speaks HTTP/1.1 without TLS. With `--tls` it speaks HTTP/2 over TLS only, carries websockets by extended CONNECT (RFC 8441) as an HTTP/1.1 upgrade to daphne and gives the app Host and nginx's `X-Forwarded-Proto`, `-Host` and `-For`. Tests: `tests/js/test_perf_static.mjs` |
| `loadtrace.mjs` | S5 | the analysis of perf.mjs's `loadtrace` phase: one load's trace events and CPU profile summarised per trace event, group, source and plugin. Tests: `tests/js/test_perf_loadtrace.mjs` |
| `timeline.mjs` | S5 | the preload script of the `loadtimeline` phase in perf.mjs and ffperf.mjs, and the expression that reads its events back. Tests: `tests/js/test_perf_timeline.mjs` |
| `camera.mjs` | S4 | the start view for each phase of `perf.mjs` and `ffperf.mjs`: before every phase the camera goes back to the view the page opened with and settles there (`CAMERA_HOME`), then the page gets 500 ms to render it |
| `sandbox.mjs` | S4 | the browser of each tool above, kept to itself: profile, HOME and runtime dir in one temp dir (TMPDIR too, or a short one in /tmp where Chrome's socket path would be too long), `DBUS_SESSION_BUS_ADDRESS=disabled:` and no display (except the tool's own Xvfb with `--xvfb`), so it never reaches the user's session bus, keyring or desktop; its own process group, killed before the dir is removed on exit and on SIGINT, SIGTERM and SIGHUP |
| `loadcheck.mjs` | t25 | opens the character panel under 2.5 s network latency and samples its loading line |
| `ffwin.mjs` | t26 | Firefox in a real window (hardware WebRender): `MOZ_ENABLE_WAYLAND=1`, temporary profile, chrome-scope BiDi, profiler markers |
| `ffprobe.mjs` | t26 | shows which WebRender backend and DPR headless Firefox uses with given prefs |
| `matrix-pages.txt` | t26 | the page matrix used for the T26 runs |
| `seed.py` | t25 | seeds tables with the S4 busy scene and cloth patterns, prints table ids and the GM's and player's session keys |
| `scratch_settings.py` | t25 | scratch settings for the server under test |

## The A/B gate (`ab.mjs`)

    uv sync                                    # in server/, once
    node server/taflor_server/tools/perf/ab.mjs [<rev>] [--b <rev>] [--rounds 3] [--seconds 5]
        [--loads 5] [--browsers chrome,firefox] [--phases load,idle,pan,drag,roll,cursors,census]
        [--patterns <keys>|all] [--tables <keys>] [--out report.md] [--keep] [--partial]
        [--ports <A>,<B>] [--static prod|prod-h2|debug] [--bundles auto|on|off[,...]] [--xvfb]
        [--mixed-modes]

`<rev>` defaults to the merge base with `main`. Side A is the whole `server/` tree of `<rev>`
(`git archive`: Python, templates, `static/` and the bundled plugins in `plugins/`), side B this
checkout with its uncommitted changes, or with `--b` the tree of that revision (so revisions
older than these tools can be gated; the tools come from this checkout). Both run with daphne on
one virtualenv, this checkout's or `$AB_PYTHON`, each with its own scratch database
(`taflor_ab_<pid>_a`, `taflor_ab_<pid>_b`, so runs don't collide; needs `createdb`/`dropdb` and
the `DATABASE_*` and libpq environment of the standalone settings) and media, both seeded by this
checkout's `seed.py`, so the scene is the same. A listens on 127.0.0.1, B on 127.0.0.2, on ports
the system picks: cookies are per host, not per port. Before measuring, each side must answer
its table page for the GM. Chrome is `$CHROMIUM` (default `/usr/bin/chromium`). `perf.mjs` and
`ffperf.mjs` then measure A and B alternately for `--rounds` rounds; the report compares the
medians with the budgets of the phases run and exits 1 on a failure or a missing measurement:

It measures the busy scene (seed table `scene`). `--patterns linen,marble` or `--patterns all`
seeds the scene once per cloth pattern (`scene-<key>`, seed.py's `PATTERNS`) and measures each
of those tables instead, every budget per table. A revision gets tables only for the patterns
it knows; a requested pattern it doesn't know is skipped and noted, and a table only one side
has is not measured. `--tables` names seed tables directly. Patterns and their tables go by the
pattern's name without its plugin (`linen` for `cloth-patterns:linen`).

The scene names entries and kinds as `<plugin>:<name>`, as Taflor stores them since migration
0003 (N1). Against a revision before it, seed.py writes the base plugins' entries and kinds
bare, as that revision knows them, and perf.mjs rolls with the dice effects' names it finds
there, so an A/B across N1 compares the same scene.

| phase | measure | budget |
|---|---|---|
| load | navigation to the first rendered state (objects in the store and the DOM, next frame), p50 of all cold loads; JS modules and KB reported | ≤ +10 % |
| idle | Chrome: main-thread task time per s (`Performance.getMetrics` TaskDuration) | ≤ +5 % |
| pan, drag | frame time p95, Chrome and Firefox | ≤ +10 % |
| wheel | zoom in and out around the middle (a notch every 50 ms): frame time p95, Chrome and Firefox | ≤ +10 % (the pan budget; not required for a full gate) |
| dicetab | Chrome, only when `--phases` names it: on `--loads` fresh pages per round (cache off), Settings → Dice from the click until the skin swatches in sight are drawn and the 3D picture of the current skin is rendered, p50 | reported |
| loadtrace | Chrome, only when `--phases` names it: `--loads` cold loads per round (cache off), each traced from navigation to the first rendered state with the timeline and V8's CPU profiler. Per load the gate log gets the main thread's self time per trace event and in groups (HTML, compile, module handling, evaluation, style and layout, GC, other), the profiler's samples by source (core, plugins, loader), the time under plugins' `activate()` per plugin, and when the modules arrived. It also gets the self time per JS file and per JS function as file:function:line (bundle frames through the bundles' source maps), plugin code's self time per plugin, and the time with plugin code on the stack by where the plugin was entered and by which core function, or by the browser for a module's top level. The tracer slows the page down, so compare shares, not absolute times | in the log only |
| loadtimeline | Chrome and Firefox, only when `--phases` names it: `--loads` cold loads per round, each with the preload script of `timeline.mjs`. It records, in ms since navigation start, each WebSocket made, opened and closed (with its code), each message as it arrives and when the page parses it (so held events show when `release()` hands them on), the plugin loader's crash-loop key as plugins are imported and activated, DOMContentLoaded, the load event, when the table client is set, the first object element in the document, the paint entries, gaps of more than 40 ms between animation frames, the callbacks that run 1 ms or more, as js or, over 30 ms, as long (timers, animation frames, idle callbacks, event listeners, Resize-, Mutation- and IntersectionObserver callbacks, queueMicrotask and promise reactions, only the outermost one, not module top levels, await continuations or on... handler properties) with their function, each WebGL context request with its result and length, console.warn and console.error calls, whether the table turned 3D off, the other fetches (images, media, styles, data) as they finish, the running animations at the end, and the first rendered state. Nothing in the product changes | in the log only |
| roll | Chrome: a dice tray roll with effects and a toss of a placed die, every 1.2 s in turns | reported |
| cursors | Chrome: a second session (the player) moves its pointer, the GM's page draws the ghost cursor | reported |
| census | Chrome: running animations with no end whose target is not shown (`checkVisibility`) | none that A doesn't have |

The plugin frame hook budget (≤ 0.5 ms) waits for plugin frame hooks. Without both browsers and
the phases load, idle, pan, drag and census a run is partial: the report says "partial (not a
gate result)" and it exits 2, unless `--partial` asks for such a run. A phase with fewer than 5
frames, a drag without a token or a server that died counts as a missing measurement.
SIGINT, SIGTERM (`timeout`) and SIGHUP (a dropped ssh session) stop the servers and browsers by
process group, drop the databases and remove the work dir.

`--static` says how static files are served. `prod` is the default since PERF-1 (2026-12-07), with
`--bundles on`: the page as a release serves it. `debug` was the default before and is the mode of
most gates up to 0.8.0. DEBUG is on there, daphne answers each module request through Django's
static view, the plugins run their source modules, and the bundle recomputes its asset versions
where DEBUG asks for it. A debug load takes about five times as long as a prod load of the same
revision (0.6.0 and main: about 1.1-1.2 s against 220 ms in Chrome, report-PERF-1.md), so a debug
number is never a baseline for a prod number, or the other way round.

`prod` serves them as a production host does. DEBUG is off, with a secret key made per run and
cookies without the Secure flag, as the gate speaks plain HTTP. Each side runs `collectstatic`, and
`static.mjs` sits in front of daphne on the side's port. The tools reach the client through
`#table-root.tableClient`, which the page only sets when its config's `debug` flag is on
(`settings.DEBUG`, in 0.2.0 too). So a middleware of the gate's (`ab_expose.py`) turns that flag on
in the table page's config and does nothing else. The load phase runs with the browser cache off
in every mode, so each load still fetches every module. `prod` takes the app server's cost per
request out of it. It still differs from production in two ways: it speaks HTTP/1.1 without TLS,
so there is no HTTP/2 multiplexing and Chrome opens at most 6 connections per host, and nothing is
compressed.

`prod-h2` removes the first difference and serves the same over TLS and HTTP/2 only, as production
does. The certificate is self-signed and made per run in the work dir (openssl, for 127.0.0.1 and
127.0.0.2). Only the tools' own sandboxed browsers trust it. Chrome gets that key's SPKI hash
(`perf.mjs --spki`, which passes `--ignore-certificate-errors-spki-list`), and Firefox's BiDi session
gets `acceptInsecureCerts` (`ffperf.mjs --insecure-certs`). No system or user trust store is
touched. The app runs behind the front as it would behind nginx (`TABLE_BEHIND_PROXY`, Secure
cookies). Websockets go over HTTP/2 as well (extended CONNECT), so there is no separate listener.
The report lists the protocol each browser loaded its modules over (`nextHopProtocol`), so a fall
back to HTTP/1.1 would show. Compare numbers only between runs of the same mode.

`--bundles` sets each side's `TAFLOR_PLUGIN_BUNDLES`: one value for both or `A,B`, each `auto`, `on`
or `off`. The default is `on` with `prod` and `prod-h2`, and `auto` with `debug`, which runs the
sources there. A side with the standalone host's own plugins (`standalone/characters/table_plugins`)
gets those bundled too, as a release does. When a side's mode means bundles and its revision has the
bundler (`scripts/bundle`), the gate builds them before `collectstatic`: `npm ci --ignore-scripts`
with the npm cache in the work dir, then `bundle-plugins.mjs`. Such a side then has to run every
bundle. `manage.py check` must not warn with `taflor_server.W001`, and the import map of the served
page must list `_bundle/` modules, or the run stops. A side without bundles must list none. The
report says per side which code was served. Revisions before the bundler (0.2.0, 0.3.0) always run
their sources. B from the working tree (no `--b`) is not built into, so its bundles must exist
there already.

The report's header starts with the mode: how the static files were served and whether the
plugins ran their bundles or their sources. Both sides must run in the same mode, else the run
stops before measuring: a revision before the bundler against a later one needs `--static debug`
on both. `--mixed-modes` allows different modes on purpose, to measure the mode itself, and the
header then says "mixed". To see what bundling gives, compare one revision with itself:
`--b <rev> <rev> --bundles off,on --mixed-modes`.

Headless Firefox gets no WebGL on a host without a GPU display, so the table turns its 3D layer
off there, and a gate measures Firefox without it. `--xvfb` runs Firefox headful on a private Xvfb
instead (`ffperf.mjs --xvfb`, one per tool run). There it draws WebGL in software with Mesa
llvmpipe. The run checks that the pages get a WebGL2 context, as the 3D layer needs, and stops if
they don't. The report names the renderer and says whether WebGL2 was there. The viewport stays
1280×720, and the window around it is larger. Xvfb takes only clients with the run's cookie
(`Xauthority` in the browser's temp dir) and listens on neither TCP nor a socket file. Only its lock
file `/tmp/.X<n>-lock` lies outside the temp dir, and it goes when Xvfb stops. Chrome stays
headless with `--xvfb`: it reaches the GPU through ANGLE already, and its numbers stay comparable
with earlier gates. Firefox numbers with and without `--xvfb` are not comparable.

Machine load decides whether the numbers mean anything: the report records the load average
before and after. Identical code swings by 10-50 % on a busy laptop. An A/A run (`ab.mjs HEAD`
on a clean tree) shows a machine's noise floor before a real gate. The team runs the gates on a
separate quiet host in a temporary directory (a private PostgreSQL, uv and browser caches
inside it, `--b` for both revisions). The baseline from `main` taken that way, an A/A run with
the noise floor per measure, is `report-S4-baseline.md`, next to this file.

Headless Firefox draws in software there, and in the baseline its cold load (+14 %) and pan
(−12 %) swung past their budgets on identical code. So `ab.mjs` measures a Firefox load, pan or
wheel over budget again before the verdict: load with 10 cold loads per round, pan and wheel
with twice the rounds. Only the repeat counts. Above +30 % (about twice that noise) there is no repeat: a FAIL
is a FAIL. Both harnesses swap the order of A and B every other round, so a warm-up or cache
effect favours neither side. The report shows both rows: the first one says "over, measured
again", the repeat's row has the verdict. Chrome, and Firefox idle and drag, count as measured.

Each phase starts from the view the page opened with (`camera.mjs`). Before S4's camera reset, a
phase ran from wherever the previous one had left the camera. A pan circle doesn't close exactly,
so a drag after a pan measured another part of the scene than a drag on its own: Firefox drag p95
was 84 ms against 133 ms on identical code. The phase order still matters through warm-up, as the
page keeps settling for a while after it opens. Firefox drag right after opening took 199 ms, after
5 s of idle 133 ms. Both sides run the same phases in the same order, so the A/B comparison stays
fair. Compare absolute numbers only between runs with the same `--phases`, and compare runs from
before the camera reset only with each other.

The busy scene: the sandbox scene plus a table effect (fireflies), animated paths in sight
(march, glint, sparkle), more markers, the effect marker, image frames, candles and lamp, dice,
and for GM and player their own token frame, trail, ghost cursor and ping (preferences), so the
base plugin catalogues 1-6 of SPEC §7.16 are all on it.

Old-vs-new with only static files swapped is still possible without `ab.mjs`: run a second server
whose settings put an exported copy of the old `static/` first in `STATICFILES_DIRS`;
`FileSystemFinder` wins over the app directories.

`seed.py` and `scratch_settings.py` run on the standalone settings with the stand-in host
(`taflor_server.testing.standin`, T7): the seed builds a stand-in campaign whose GM (`t24-gm`)
and player (`t24-player`) get their roles from `StandInHost`, and the old sandbox scene
(`scene.py`, taken over from PhaseSix's `sandbox.py`) with the same object mix, the heroes, pet
and foes as the campaign's records with generated token pictures, owners and health. Run
`migrate` with the scratch settings first; the seed prints a session key for the GM and one for
the player. The tables open at `/<table id>/`, not under PhaseSix's `/table/` prefix; the page
specs of the scripts need that path (`scene=http://127.0.0.1:<port>/<id>/`).
