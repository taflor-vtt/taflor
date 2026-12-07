// @ts-check
/** Demo content for dev.html: inline SVG artwork plus, when present, media files in dev-media/ (DEV_MEDIA). */
import { AUDIO_KIND, GMINFO_KIND, MEASURE_KIND, VIDEO_KIND } from "../objects/kindIds.js";

/** @typedef {import("../types.js").ObjectData} ObjectData */
/** @typedef {import("../types.js").TokenSource} TokenSource */

/** The token source provider of the harness's campaign: the client never relies on its name. */
export const DEMO_PROVIDER = "demo";

/** @param {string} svg */
function svgUrl(svg) {
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

/** A small dungeon battlemap with a 64px grid. */
function battlemap() {
  const cell = 64;
  const rooms = [
    [1, 1, 6, 5],
    [9, 2, 5, 4],
    [3, 8, 8, 5],
    [6, 5, 2, 3],
    [12, 6, 2, 4],
  ];
  const floor = rooms
    .map(([x, y, w, h]) => `<rect x="${x * cell}" y="${y * cell}" width="${w * cell}" height="${h * cell}"/>`)
    .join("");
  const width = 16 * cell;
  const height = 14 * cell;
  return svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">
  <defs>
    <pattern id="g" width="${cell}" height="${cell}" patternUnits="userSpaceOnUse">
      <path d="M${cell} 0H0V${cell}" fill="none" stroke="#000" stroke-opacity=".28"/>
    </pattern>
    <radialGradient id="l" cx="50%" cy="50%" r="60%">
      <stop offset="0" stop-color="#ffcf8a" stop-opacity=".22"/><stop offset="1" stop-color="#000" stop-opacity=".25"/>
    </radialGradient>
    <filter id="n"><feTurbulence baseFrequency=".9" numOctaves="2" seed="4"/><feColorMatrix values="0 0 0 0 .5 0 0 0 0 .45 0 0 0 0 .4 0 0 0 .18 0"/><feComposite in2="SourceGraphic" operator="in"/></filter>
  </defs>
  <rect width="100%" height="100%" fill="#1b1a19"/>
  <g fill="#6d655b" stroke="#2a2420" stroke-width="10">${floor}</g>
  <g fill="#6d655b">${floor}</g>
  <rect width="100%" height="100%" fill="#6d655b" filter="url(#n)"/>
  <rect width="100%" height="100%" fill="url(#g)"/>
  <rect width="100%" height="100%" fill="url(#l)"/>
  <circle cx="${7 * cell}" cy="${10.5 * cell}" r="26" fill="#2b5d7a" stroke="#1d3c4f" stroke-width="6"/>
  <rect x="${10 * cell}" y="${3 * cell}" width="${cell * 2}" height="${cell}" fill="#4a3424" stroke="#2a1d14" stroke-width="4"/>
</svg>`);
}

/**
 * A round portrait-ish token.
 * @param {string} hue
 * @param {string} glyph
 */
function portrait(hue, glyph) {
  return svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256">
  <defs><radialGradient id="b" cx="40%" cy="35%"><stop offset="0" stop-color="${hue}"/><stop offset="1" stop-color="#111"/></radialGradient></defs>
  <rect width="256" height="256" fill="url(#b)"/>
  <text x="128" y="160" font-size="120" text-anchor="middle" fill="#fff" fill-opacity=".85" font-family="serif">${glyph}</text>
</svg>`);
}

/** A ruin map with its own drawn 50px grid (offset 20/10), for trying "fit grid". */
function ruins() {
  const lines = [];
  for (let x = 20; x < 600; x += 50) lines.push(`M${x} 0V400`);
  for (let y = 10; y < 400; y += 50) lines.push(`M0 ${y}H600`);
  return svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="600" height="400">
  <rect width="600" height="400" fill="#4b5a3c"/>
  <path d="M70 60h230v130H170v120H70z" fill="#8a8170" stroke="#3b3528" stroke-width="8"/>
  <path d="M370 110h160v210H370z" fill="#8a8170" stroke="#3b3528" stroke-width="8"/>
  <path d="${lines.join("")}" stroke="#1d2216" stroke-opacity=".55" stroke-width="2"/>
</svg>`);
}

// The audio and video demo objects. Their files (dev-media/drone.ogg, dev-media/scene.webm) were
// left out at the cut because their source is unknown (docs/assets.md). Put freely licensed
// files into dev-media/ and name them here to get both objects back.
/** @type {{audio: string | null, video: string | null}} */
const DEV_MEDIA = { audio: null, video: null };

/** Campaign characters, NPCs and foes, as the server's sources endpoint returns them. */
/** @returns {TokenSource[]} */
export function demoSources() {
  return /** @type {TokenSource[]} */ ([
    { provider: DEMO_PROVIDER, kind: "character", id: 11, name: "Sir Aldric", image_url: portrait("#6b2b2b", "A"), owner_user_id: 2, health: { value: 9, max: 12 } },
    { provider: DEMO_PROVIDER, kind: "character", id: 12, name: "Wren Holloway", image_url: portrait("#2b6b4f", "R"), owner_user_id: 3, health: { value: 4, max: 10 } },
    { provider: DEMO_PROVIDER, kind: "pet", id: 31, name: "Ashen Hound", image_url: portrait("#3b5b7a", "H"), owner_user_id: 2, health: { value: 6, max: 8 } },
    { provider: DEMO_PROVIDER, kind: "pet", id: 32, name: "Pip", image_url: null, owner_user_id: 3, health: { value: 3, max: 3 } },
    { provider: DEMO_PROVIDER, kind: "character", group: "npc", id: 21, name: "Brother Edrin", image_url: portrait("#5b4a7a", "E"), owner_user_id: null, health: null },
    { provider: DEMO_PROVIDER, kind: "character", group: "npc", id: 22, name: "The Ferryman", image_url: null, owner_user_id: null, health: null },
    { provider: DEMO_PROVIDER, kind: "foe", group: "plot_foe", id: 5, name: "Crypt Ghoul", image_url: portrait("#3a4a2a", "G"), owner_user_id: null, health: { value: 14, max: 14 }, badges: [{ label: "Bruiser" }, { label: "Tier 2", title: "Tier 2 of 4", meter: { value: 2, max: 4 } }] },
    { provider: DEMO_PROVIDER, kind: "foe", group: "plot_foe", id: 6, name: "Bone Rat", image_url: null, owner_user_id: null, health: { value: 2, max: 6 }, badges: [{ label: "Horde" }, { label: "Tier 1", title: "Tier 1 of 4", meter: { value: 1, max: 4 } }] },
  ]);
}

/**
 * The v2 link of a demo token to its source (SPEC §6.5): `source`, and its owner when a player
 * owns it (a character's player owns its pets too and their tokens wear that player's frame).
 * @param {string} kind
 * @param {number} id
 * @param {number | null} [ownerId]
 * @returns {Pick<ObjectData, "source" | "owner">}
 */
export function demoLink(kind, id, ownerId = null) {
  return {
    source: { provider: DEMO_PROVIDER, kind, id: String(id) },
    owner: ownerId == null ? null : { user_ids: [ownerId], frame_user_id: ownerId },
  };
}

/** @returns {Partial<ObjectData>[]} */
export function demoObjects() {
  return [
    {
      kind: "map",
      name: "Crypt",
      layer: "map",
      locked: true,
      url: battlemap(),
      x: -512,
      y: -448,
      width: 1024,
      height: 896,
      z: 0,
      data: { grid: { enabled: true, size: 64, offsetX: 0, offsetY: 0, color: "#000000", opacity: 0.35 } },
    },
    { kind: "image", name: "Ruins", url: ruins(), x: -512, y: 520, width: 600, height: 400, z: 0 },
    ...(DEV_MEDIA.audio ? [{ kind: AUDIO_KIND, name: "Crypt ambience", url: DEV_MEDIA.audio, x: 600, y: 160, width: 320, height: 112, z: 6, data: { playback: STOPPED } }] : []),
    ...(DEV_MEDIA.video ? [{ kind: VIDEO_KIND, name: "Vision", url: DEV_MEDIA.video, x: 600, y: 330, width: 384, height: 218, z: 7, data: { playback: { ...STOPPED, loop: false } } }] : []),
    { kind: "image", name: "The Warden", url: portrait("#7a4b2b", "W"), x: 600, y: -380, width: 220, height: 220, rotation: -6, z: 1 },
    { kind: "image", name: "Ashen Hound", url: portrait("#3b5b7a", "H"), x: 640, y: -90, width: 160, height: 160, rotation: 4, z: 2, controlled_by: [2] },
    {
      kind: "note",
      name: "Clue",
      x: -880,
      y: -300,
      width: 260,
      height: 200,
      rotation: -3,
      z: 3,
      data: { text: "The bell in the north hall rings only when someone lies.\n\n(double click to edit)" },
    },
    { kind: "note", name: "Secret", hidden: true, x: -860, y: 0, width: 220, height: 140, rotation: 2, z: 4, data: { text: "GM only: the warden is the bell." } },
    {
      id: "token-aldric",
      kind: "token",
      name: "Sir Aldric",
      layer: "tokens",
      url: portrait("#6b2b2b", "A"),
      x: 128,
      y: 128,
      width: 64,
      height: 64,
      z: 5,
      ...demoLink("character", 11, 2),
      controlled_by: [2],
      data: { border: { color: "#c9a227", width: 4 }, shape: "round", health: { value: 9, max: 12 } },
    },
    // The rest of the party and their foes, for the combat tracker (`?combat=` in dev.js).
    demoToken("token-wren", "Wren Holloway", portrait("#2b6b4f", "R"), 192, 128, { ...demoLink("character", 12, 3), controlled_by: [3] }, "#3fa36b", { value: 4, max: 10 }),
    demoToken("token-edrin", "Brother Edrin", portrait("#5b4a7a", "E"), 64, 192, demoLink("character", 21), "#9b7fd1"),
    demoToken("token-ghoul-1", "Crypt Ghoul", portrait("#3a4a2a", "G"), 256, -64, demoLink("foe", 5), "#c0453a", { value: 14, max: 14 }),
    demoToken("token-ghoul-2", "Crypt Ghoul", portrait("#3a4a2a", "G"), 320, -128, demoLink("foe", 5), "#c0453a", { value: 9, max: 14 }),
    demoToken("token-rat", "Bone Rat", null, 0, -128, { ...demoLink("foe", 6), hidden: true }, "#8a8a8a", { value: 2, max: 6 }),
    // 3D props on the crypt (1 m cells of 64 px): a candle and a lamp give light, the crate is a
    // textured glTF model; the last names a prop the library no longer has.
    { id: "prop-candle", kind: "prop", name: "Candle", layer: "objects", x: -172, y: -108, width: 24, height: 24, z: 6, data: { prop: "candle" } },
    { id: "prop-lamp", kind: "prop", name: "Electric lamp", layer: "objects", x: 52, y: -212, width: 24, height: 24, z: 6, data: { prop: "electric-lamp" } },
    { id: "prop-crate", kind: "prop", name: "Crate", layer: "objects", x: -352, y: 160, width: 64, height: 64, rotation: 15, z: 6, data: { prop: "crate" } },
    { id: "prop-gone", kind: "prop", name: "Old lantern", layer: "objects", x: 700, y: 600, width: 64, height: 64, z: 6, data: { prop: "old-lantern" } },
    // Measures: a visible circle and a cone only the GM sees.
    { kind: MEASURE_KIND, name: "Bell's reach", layer: "objects", x: -328, y: 122, width: 256, height: 256, z: 9, data: { shape: "circle", color: "#5fb3d9" } },
    {
      kind: MEASURE_KIND,
      name: "Ghoul's breath",
      layer: "objects",
      hidden: true,
      x: 172,
      y: -300,
      width: 256,
      height: 256,
      rotation: 90,
      z: 10,
      data: { shape: "cone", color: "#e0675a", angle: 60 },
    },
    { kind: "lantern", name: "Unknown kind", x: 300, y: 260, width: 96, height: 96, z: 8 },
    // GM info: only who sees hidden content gets it (the GM, `?locked`, `?preview`).
    {
      kind: GMINFO_KIND,
      name: "The warden's secret",
      layer: "objects",
      hidden: true,
      x: 484,
      y: -416,
      width: 32,
      height: 32,
      z: 11,
      data: { text: "The warden **is** the bell.", icon: "secret", section: false },
    },
  ];
}

/**
 * A 64px token on the crypt's grid.
 * @param {string} id
 * @param {string} name
 * @param {string | null} url
 * @param {number} x
 * @param {number} y
 * @param {Partial<ObjectData>} props
 * @param {string} color  border colour
 * @param {{value: number, max: number}} [health]
 * @returns {Partial<ObjectData>}
 */
function demoToken(id, name, url, x, y, props, color, health) {
  return {
    id,
    kind: "token",
    name,
    layer: "tokens",
    url,
    x,
    y,
    width: 64,
    height: 64,
    z: 5,
    ...props,
    data: { border: { color, width: 4 }, shape: "round", ...(health ? { health } : {}) },
  };
}

/**
 * Running combats for `?combat=collect` (initiative half in), `order` (round 2, Sir Aldric's
 * turn) and `gm` (round 3, the hidden rat's turn: players see the GM's turn).
 * @param {string | null} which
 * @returns {import("../OfflineCombat.js").CombatSeed | null}
 */
export function demoCombat(which) {
  /** @param {(number | null)[]} values */
  const entries = (values) =>
    ["token-aldric", "token-wren", "token-edrin", "token-ghoul-1", "token-ghoul-2", "token-rat"].map((token_id, index) => ({
      token_id,
      initiative: values[index],
    }));
  if (which === "collect") return { combatants: entries([null, 11, null, 9, null, 7]) };
  if (which === "order") return { round: 2, started: true, active: "token-aldric", combatants: entries([14, 11, 8, 9, 12, 7]) };
  if (which === "gm") return { round: 3, started: true, active: "token-rat", combatants: entries([14, 11, 8, 9, 12, 7]) };
  return null;
}

/**
 * The demo library: the two seeded props and a textured glTF crate made for the harness (CC0),
 * which carries a credit.
 * @returns {import("../types.js").PropDef[]}
 */
export function demoProps() {
  return [
    {
      identifier: "candle",
      name: "Candle",
      model_url: null,
      procedural: "candle",
      preview_url: null,
      size: 0.12,
      light: { color: "#ffb35c", radius: 3, intensity: 1, flicker: true },
      credit: null,
    },
    {
      identifier: "electric-lamp",
      name: "Electric lamp",
      model_url: null,
      procedural: "lamp",
      preview_url: null,
      size: 0.35,
      light: { color: "#e9f1ff", radius: 6, intensity: 1.2, flicker: false },
      credit: null,
    },
    {
      identifier: "crate",
      name: "Crate",
      model_url: new URL("../../dev-media/crate.glb", import.meta.url).href,
      procedural: null,
      preview_url: null,
      size: 1,
      light: null,
      credit: {
        author: "Phase Six table harness",
        author_url: "",
        source: "Generated for the dev harness",
        source_url: "",
        license: "CC0 1.0",
        license_url: "https://creativecommons.org/publicdomain/zero/1.0/",
      },
    },
  ];
}
