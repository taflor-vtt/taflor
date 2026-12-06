// The bundled plugin sea-pack through @taflor/testkit (SPEC §7.15, D18). Every entry is
// `sea-pack:<name>`, like every plugin's, with the core's labels and its catalogues' Performance
// switches. A bare name is the core's, not its entry. Its stylesheet styles every entry under the
// class or data attribute the core writes through cssId (`sea-pack--<name>`).
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { assertOwnNamespace, assertRegisteredAsDeclared, manifestProblems, mountPlugin, readManifest } from "../../../../../testkit/index.js";

await import("../../../tests/js/dom.mjs");
// The path motions watch the page's visibility.
Object.assign(document.documentElement, { classList: { toggle() {} } });
const dir = fileURLToPath(new URL("..", import.meta.url));
const manifest = readManifest(dir);
// Bundled, and mounted like the base plugins.
const plugin = { ...manifest, bundled: true };
const { registries } = await import("../../../static/table/js/plugins/registry.js");
const { OFFLINE_PLUGIN_IDS } = await import("../../../static/table/js/plugins/offline.js");
const { SEA } = await import("../effects.js");
const { IMAGE_FRAMES_SEA } = await import("../imageFrames.js");
const { SEA_BUILDERS } = await import("../tokenFrames.js");
const { SEA_SKINS } = await import("../diceSkins.js");
const { SEA_EFFECTS } = await import("../diceEffects.js");
const { SEA_PINGS } = await import("../pings.js");
const { SEA_CURSORS } = await import("../cursors.js");
const { MOTIONS, STYLES } = await import("../paths.js");
const { STAMPS } = await import("../pathStamps.js");
const { pathStyle, pathStyleIds } = await import("../../../static/table/js/objects/pathStyles.js");
const { motionFits } = await import("../../../static/table/js/objects/pathMotions.js");
const { renderPathExtras } = await import("../../../static/table/js/objects/pathExtras.js");
const { pathStyleSwatch } = await import("../../../static/table/js/objects/pathSwatch.js");
const { markerStyleIds, resolveMarkerStyle } = await import("../../../static/table/js/objects/markerStyles.js");
const { effectArt } = await import("../../../static/table/js/objects/effectArt.js");
const { EFFECTS, POSITIONS } = await import("../markers.js");
const { sharedTiles } = await import("../../../tests/js/fog_tiles.mjs");
const { sharedTile } = await import("../main.js");
const FOG_STYLES = { seachart: (await import("../fog/seachart.js")).default, deepwater: (await import("../fog/deepwater.js")).default };

/** The registries sea-pack contributes to, with what the core's labels are named. */
const LABELS = {
  tableEffects: "effect",
  imageFrames: "imageFrame",
  fogStyles: "fog.style",
  tokenFrames: "frame",
  diceSkins: "dice.skin",
  diceEffects: "dice.effect",
  notePapers: "note.style",
  noteFonts: "note.font",
  pingStyles: "ping.style",
  cursorStyles: "cursor.style",
  trails: "trail",
  pathStyles: "path.style",
  pathMotions: "path.motion",
  pathMarkers: "path.marker",
  markerStyles: "marker.style",
};

test("the manifest is valid, declares every entry its modules bring, and is on in every game", () => {
  assert.deepEqual(manifestProblems(manifest, { dir }), []);
  assert.equal(manifest.kind, "client");
  assert.deepEqual(manifest.styles, ["sea-pack.css"]);
  const contributes = manifest.contributes;
  assert.deepEqual(contributes.tableEffects, Object.keys(SEA));
  assert.deepEqual(contributes.imageFrames, IMAGE_FRAMES_SEA.map((frame) => frame.name));
  assert.deepEqual(contributes.tokenFrames, Object.keys(SEA_BUILDERS));
  assert.deepEqual(contributes.diceSkins, Object.keys(SEA_SKINS));
  assert.deepEqual(contributes.diceEffects, Object.keys(SEA_EFFECTS));
  assert.deepEqual(contributes.pingStyles, Object.keys(SEA_PINGS));
  assert.deepEqual(contributes.cursorStyles, Object.keys(SEA_CURSORS));
  assert.deepEqual(contributes.trails, ["wake"]);
  assert.deepEqual(contributes.pathStyles, Object.keys(STYLES));
  assert.deepEqual(contributes.pathMotions, Object.keys(MOTIONS));
  assert.deepEqual(contributes.pathMarkers, ["anchor"]);
  assert.deepEqual(contributes.groups, ["dice-seafaring", "path-sea"]);
  // The offline pages load it, as the server's page config does.
  assert.ok(OFFLINE_PLUGIN_IDS.includes("sea-pack"));
});

test("its entries register under sea-pack:, with the core's labels and switches, and go when it stops", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assertRegisteredAsDeclared(registries, plugin);
    assertOwnNamespace({ registries, calls: mounted.sync.calls }, plugin);
    for (const [registry, prefix] of Object.entries(LABELS)) {
      for (const name of manifest.contributes[registry]) {
        const id = `sea-pack:${name}`;
        assert.equal(registries.registry(registry).owner(id), "sea-pack", id);
        assert.equal(registries.registry(registry).get(id).label, `${prefix}.${name}`, id);
      }
    }
    // No Performance switch of its own: the catalogues' switches pause its entries.
    assert.deepEqual(manifest.performance ?? [], []);
    assert.equal(registries.registry("tableEffects").get("sea-pack:seagulls").perfKey, "table-effect");
    assert.equal(registries.registry("tokenFrames").get("sea-pack:helm").perfKey, "token-frames");
    for (const { name, animated } of IMAGE_FRAMES_SEA) {
      assert.equal(registries.registry("imageFrames").get(`sea-pack:${name}`).perfKey, animated ? "image-frames" : undefined, name);
    }
    // The dice entries share one group, after the dice-skins plugin's families; papers name
    // their font by its full id, sea-pack's own or the papers plugin's.
    assert.equal(registries.groups.get("sea-pack:dice-seafaring").label, "dice.family.seafaring");
    for (const registry of ["diceSkins", "diceEffects"]) {
      for (const entry of registries.registry(registry).list().filter((item) => item.owner === "sea-pack")) {
        assert.equal(entry.def.group, "sea-pack:dice-seafaring", entry.id);
      }
    }
    // The path styles have a group of their own, after the paths plugin's.
    assert.equal(registries.groups.get("sea-pack:path-sea").label, "path.group.sea");
    for (const name of manifest.contributes.pathStyles) assert.equal(pathStyle(`sea-pack:${name}`).group, "sea-pack:path-sea", name);
    assert.deepEqual(pathStyleIds(), manifest.contributes.pathStyles.map((name) => `sea-pack:${name}`));
    assert.equal(registries.registry("notePapers").get("sea-pack:wanted").font, "sea-pack:pirate");
    assert.equal(registries.registry("notePapers").get("sea-pack:logbook").font, "papers:oldprint");
  } finally {
    await mounted.unmount();
  }
  for (const registry of Object.keys(LABELS)) {
    assert.deepEqual(registries.registry(registry).list().filter((entry) => entry.owner === "sea-pack"), [], registry);
  }
});

test("a bare name is the core's: no registry reads one as its entry, the older scrimshaw neither", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    for (const [registry, names] of Object.entries(manifest.contributes)) {
      const target = registries.registry(registry);
      for (const name of names) {
        assert.equal(target.has(`sea-pack:${name}`), true, `${registry} ${name}`);
        assert.equal(target.get(name), undefined, `${registry} ${name}`);
      }
    }
    assert.equal(registries.registry("diceSkins").get("scrimshaw"), undefined);
  } finally {
    await mounted.unmount();
  }
  assert.equal(registries.registry("imageFrames").get("sea-pack:porthole"), undefined);
});

test("every path style draws, still and with its motions, and the anchor at both ends", async () => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    for (const name of manifest.contributes.pathStyles) {
      const id = `sea-pack:${name}`;
      for (const motion of ["none", "own", ...manifest.contributes.pathMotions.map((motion) => `sea-pack:${motion}`)]) {
        if (!motionFits(pathStyle(id), motion)) continue;
        const svg = pathStyleSwatch(id, { seed: "test", data: { motion } });
        assert.ok(svg.children[0].children.length > 0, `${id} (${motion}) draws nothing`);
      }
    }
    // On a plain line (the paths plugin is not mounted here): one anchor at each end.
    const svg = pathStyleSwatch("gone", { seed: "test", data: { start: "sea-pack:anchor", end: "sea-pack:anchor" }, render: renderPathExtras });
    const uses = (/** @type {any} */ node) => (node.tagName === "USE" ? 1 : 0) + node.children.reduce((sum, child) => sum + uses(child), 0);
    assert.equal(uses(svg), 2);
  } finally {
    await mounted.unmount();
  }
  // Every stamp its styles and marker name is its own artwork.
  const source = readFileSync(join(dir, "paths.js"), "utf8");
  const named = new Set([...source.matchAll(/name: "([a-zA-Z]+)"/g)].map((match) => match[1]));
  assert.deepEqual([...named].sort(), Object.keys(STAMPS).sort());
});

test("its marker styles join the core's groups after the markers plugin's, and draw", async () => {
  assert.deepEqual(manifest.contributes.markerStyles, [...Object.keys(POSITIONS), ...Object.keys(EFFECTS)]);
  // The art is a template the core clones for each marker.
  const proto = Object.getPrototypeOf(document.createElement("div"));
  proto.cloneNode ??= function () {
    return this;
  };
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  try {
    assert.deepEqual(markerStyleIds("position"), ["sea-pack:anchor", "sea-pack:jollyroger"]);
    assert.deepEqual(markerStyleIds("effect"), ["sea-pack:whirlpool", "sea-pack:seaspray"]);
    assert.deepEqual(resolveMarkerStyle("position", "sea-pack:jollyroger"), { group: "position", style: "sea-pack:jollyroger" });
    assert.deepEqual(resolveMarkerStyle("effect", "sea-pack:anchor"), { group: "effect", style: "sea-pack:whirlpool" }, "per group");
    // A bare name is the core's: the group's first (the markers plugin is not mounted here).
    assert.deepEqual(resolveMarkerStyle("position", "jollyroger"), { group: "position", style: "sea-pack:anchor" });
    // The core writes the id into the class through cssId.
    const art = effectArt("sea-pack:whirlpool");
    assert.equal(art.className, "table-effect table-effect--sea-pack--whirlpool");
    assert.equal(art.children.filter((child) => child.tagName === "SPAN").length, 2);
  } finally {
    await mounted.unmount();
  }
  assert.deepEqual(markerStyleIds("effect"), []);
});

test("its stylesheet styles every entry as the core writes its id (cssId) and loads only its own font", () => {
  const css = readFileSync(join(dir, "sea-pack.css"), "utf8");
  /** @param {RegExp} pattern @param {string} name */
  const has = (pattern, name) => assert.ok(pattern.test(css), `${name}: ${pattern}`);
  for (const name of manifest.contributes.tokenFrames) has(new RegExp(`\\.table-token\\[data-frame="sea-pack--${name}"\\] \\{`), name);
  for (const name of manifest.contributes.imageFrames) has(new RegExp(`\\.if-sea-pack--${name}[\\s.{]`), name);
  for (const name of manifest.contributes.notePapers) has(new RegExp(`data-note-style="sea-pack--${name}"`), name);
  for (const name of manifest.contributes.noteFonts) has(new RegExp(`data-note-font="sea-pack--${name}"`), name);
  for (const name of manifest.contributes.trails) has(new RegExp(`\\.table-token-trail--sea-pack--${name} \\{`), name);
  for (const name of ["anchor", "cannonball", "spyglass"]) has(new RegExp(`\\.table-ping--sea-pack--${name} `), name);
  for (const name of Object.keys(EFFECTS)) has(new RegExp(`\\.table-effect--sea-pack--${name} \\.table-effect__`), name);
  assert.ok(!/\.table-effect--(?!sea-pack--)/.test(css), "no bare effect class");
  assert.ok(!css.includes("\\:"), "no escaped colons");
  // The cursors' own parts: the hook's steel and the spyglass's glint (not the core's any more).
  const cursors = readFileSync(join(dir, "cursors.js"), "utf8");
  for (const name of ["c-steel", "table-cursor__glint"]) {
    assert.match(cursors, new RegExp(`class="[^"]*\\b${name}\\b`), name);
    assert.match(css, new RegExp(`\\.${name} \\{`), name);
  }
  assert.match(css, /@keyframes table-cursor-glint \{/);
  // The path motions' animations, by the names their stamps and lines play.
  for (const name of ["bob", "bob-line", "tide", "gust"]) assert.match(css, new RegExp(`\\.table-path-anim--${name} \\{\\n  animation-name: table-path-${name};`), name);
  assert.ok(!/\.table-(?:ping|token-trail)--(?!sea-pack--)/.test(css), "no bare sea class is left");
  // No bare sea id is left in a selector, and no raw one with its colon.
  assert.ok(!/data-(?:frame|note-style|note-font)="(?!sea-pack--)/.test(css), "no bare or raw id in a data attribute");
  const files = [...css.matchAll(/url\("?(fonts\/[\w.-]+\.woff2)\?v=[0-9a-f]{12}"?\)/g)].map((match) => match[1]);
  assert.deepEqual(files, ["fonts/pirata-one-latin.woff2"]);
  assert.ok(existsSync(join(dir, files[0])));
  assert.ok(existsSync(join(dir, "fonts", "PirataOne-OFL.txt")));
  assert.doesNotMatch(css, /url\("?(\/|\.\.|https?:)/, "the CSS loads only its own files");
});

test("a fog layer's tile its base painted too is that tile, generated once; one of another size isn't", async (t) => {
  const mounted = await mountPlugin(manifest, { dir, bundled: true, registries });
  t.after(() => mounted.unmount());
  const registered = Object.fromEntries(Object.keys(FOG_STYLES).map((name) => [name, registries.registry("fogStyles").get(`sea-pack:${name}`)]));
  assert.deepEqual(await sharedTiles(registered, FOG_STYLES), ["deepwater-swell-1"]);
  // The key's tile is 256 px: a layer asking for 128 draws its own instead of a scaled copy.
  const drawn = [];
  const layer = sharedTile({ ...FOG_STYLES.deepwater.layers[0], size: 128, draw: (ctx, size) => drawn.push(size) });
  const target = { drawImage: () => assert.fail("no copy of a tile of another size") };
  layer.draw(/** @type {any} */ (target), 128);
  assert.deepEqual(drawn, [128]);
});
