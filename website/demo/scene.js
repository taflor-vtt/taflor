// @ts-check
/**
 * The demo table's scene (taflor.org/demo/): one game master's desk. The first view shows a note
 * that says what to try and the battlemap of an abandoned outpost, kept calm: three heroes, one
 * foe in sight and one hidden, one measure, one GM info pin, a candle and a die. Right of it, and
 * reached through the saved views, lies the travel map that led there with a letter below it.
 * Everything else the table can do, the visitor adds from the menu.
 *
 * It started as the server sandbox's scene (`taflor_server/sandbox.py`), as a static file without
 * a host: the heroes and foes are made up, tokens have no pictures, and there is no music. Every
 * object comes in the table's v2 shape (SPEC §6.5); nothing here is sent anywhere.
 */

/** @typedef {import("./table/js/types.js").ObjectData} ObjectData */
/** @typedef {import("./table/js/types.js").TokenSource} TokenSource */

export const PROVIDER = "demo";
export const GM_ID = 1;
export const PLAYER_ID = 2;

const CELL = 64;
const MAP_COLUMNS = 20;
const MAP_ROWS = 14;
const MAP_WIDTH = MAP_COLUMNS * CELL;
const MAP_HEIGHT = MAP_ROWS * CELL;
const MAP_LEFT = -MAP_WIDTH / 2;
const MAP_TOP = -MAP_HEIGHT / 2;
/** The space between the areas of the desk. */
const GAP = 40;
const VIEW_MARGIN = 24;
/** A portrait screen starts on the heroes' corner: its centre and width in cells. */
const PORTRAIT_CORNER = { at: [2.2, 7.6], width: 7.8 };
const PORTRAIT_NOTE_SHOWN = 430;
/** A phone held sideways starts on these rows (first row, count) left of this column. */
const SIDEWAYS_ROWS = [8.6, 5.6];
const SIDEWAYS_RIGHT = 9.4;
const GM_INFO_SIZE = 32;
const MARKER_SIZE = 64;
const LINE_HEIGHT = 8;
const PROP_SIZE = 24;
const DIE_SIZE = 64;
/** The fog clears this many cells around a hero. */
const FOG_RANGE = 6;

const HERO_CELLS = [[5, 11], [6, 11], [7, 11]];
const FOE_CELLS = [[10, 6], [11, 2]];
/** The last foe hides in the corner until the GM shows it. */
const HIDDEN_FOES = 1;
const TABLE_LIGHT_POINT = [7, 8.6];
const SHOT = { from: [6.5, 11.5], to: [10.5, 6.5] };
const SECRET_CELL = [12.6, 1.5];
const DIE_POINT = [6.5, 13.2];

/** The travel map right of the battlemap (`travel-map.svg`); what lies on it in fractions of it. */
const REGION_SIZE = [720, 483];
const REGION_ROUTE = [
  [0.19, 0.74], [0.27, 0.70], [0.34, 0.61], [0.41, 0.54], [0.53, 0.485],
  [0.61, 0.44], [0.665, 0.33], [0.73, 0.245], [0.80, 0.205],
];
const REGION_VILLAGE = [0.13, 0.76];
const REGION_OUTPOST = [0.83, 0.13];
const REGION_LAKE = [0.79, 0.74];

/** Token border colours by kind, as the server's defaults. */
const BORDERS = { character: "#3d8bfd", foe: "#dc3545" };

/** @param {number} column @param {number} row @returns {[number, number]} */
const point = (column, row) => [MAP_LEFT + column * CELL, MAP_TOP + row * CELL];
/** @param {number} value */
const round = (value) => Math.round(value * 100) / 100;

function regionBox() {
  return { left: MAP_LEFT + MAP_WIDTH + 60, top: MAP_TOP, width: REGION_SIZE[0], height: REGION_SIZE[1] };
}

/** @param {number[]} fraction @returns {[number, number]} */
function regionPoint(fraction) {
  const box = regionBox();
  return [box.left + fraction[0] * box.width, box.top + fraction[1] * box.height];
}

// ---- Text -----------------------------------------------------------------------------------

/** @param {string} text */
function escape(text) {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

/** @param {string} text  escaped */
function inline(text) {
  return text.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\*(.+?)\*/g, "<em>$1</em>");
}

/**
 * A note's Markdown as the server renders it (`note_markup.note_html`), for the little the
 * scene's own texts use: paragraphs, line breaks, `-` lists, bold and italic.
 * @param {string} text
 */
export function noteHtml(text) {
  return text
    .split(/\n{2,}/)
    .map((block) => {
      const lines = escape(block).split("\n");
      if (lines.every((line) => line.startsWith("- "))) {
        return `<ul>\n${lines.map((line) => `<li>${inline(line.slice(2))}</li>`).join("\n")}\n</ul>`;
      }
      return `<p>${lines.map(inline).join("<br>\n")}</p>`;
    })
    .join("\n");
}

const TRY_TEXT = `**Try this**

- Drag a hero. The fog of war clears where the heroes go.
- Measure: press **M** or the ruler button, then drag.
- **Roll dice** in the bar above.
- Right-click a token (on a phone: hold it) to start a combat round.
- **Add** in the bar below puts notes, paths, dice and more on the table.
- The round pin is GM info, and the dimmed rat is hidden. Switch to **Player** to see what your players see.
- **Saved views** in the bar below jumps to the travel map.

Everything stays in your browser.`;

const PLAYER_TEXT = `**You are a player now**

- Drag a hero. The fog of war clears where the heroes go.
- What the game master hid is gone: a foe, the GM info, whatever lies in the fog.
- Measure: press **M** or the ruler button, then drag.
- **Roll dice** in the bar above.
- Hold the mouse button or your finger on a spot: everyone at the table sees the ping.
- **Saved views** in the bar below jumps to the travel map.

Everything stays in your browser.`;

const LETTER_TEXT = `To whoever takes the job,

follow the old road through the forest and over the stone bridge. The outpost stands on the hill beyond. We lost three men there, and none of them to the cold.

Do not go in after dusk.

*Halric, warden*`;

const SECRET_TEXT = `**Only you see this.** GM info holds what your players must not know: secrets, background, what happens next. Click a pin to read it, double-click it to edit it.

The rat in this corner is hidden too: right-click it and choose **Show to players** when it appears.`;

// ---- Objects --------------------------------------------------------------------------------

/**
 * A complete object in the v2 shape.
 * @param {string} id @param {string} kind @param {string} name
 * @param {number} x @param {number} y @param {number} width @param {number} height @param {number} z
 * @param {Partial<ObjectData>} [fields]
 * @returns {ObjectData}
 */
function object(id, kind, name, x, y, width, height, z, fields = {}) {
  return /** @type {ObjectData} */ ({
    id,
    kind,
    name,
    x: round(x),
    y: round(y),
    width: round(width),
    height: round(height),
    rotation: 0,
    z,
    layer: "objects",
    hidden: false,
    locked: false,
    url: null,
    controlled_by: [],
    source: null,
    owner: null,
    data: {},
    ...fields,
  });
}

/** @param {string} id @param {string} name @param {string} text @param {number[]} box @param {number} z @param {Record<string, any>} [look] @param {number} [rotation] */
function note(id, name, text, box, z, look = {}, rotation = 0) {
  const [x, y, width, height] = box;
  return object(id, "note", name, x, y, width, height, z, { rotation, data: { text, ...look }, html: noteHtml(text) });
}

/** @param {string} id @param {string} name @param {string} text @param {number[]} at @param {number} z @param {string} icon */
function gmInfo(id, name, text, at, z, icon) {
  return object(id, "gminfo:gminfo", name, at[0] - GM_INFO_SIZE / 2, at[1] - GM_INFO_SIZE / 2, GM_INFO_SIZE, GM_INFO_SIZE, z, {
    hidden: true,
    data: { text, icon, section: false },
    html: noteHtml(text),
  });
}

/**
 * A measured line from world point `from` to `to`. It starts at the left centre of its box, which
 * turns around its centre.
 * @param {string} id @param {string} name @param {string} color @param {number} z
 * @param {number[]} from @param {number[]} to
 */
function measureLine(id, name, color, z, from, to) {
  const length = Math.hypot(to[0] - from[0], to[1] - from[1]);
  const angle = round((Math.atan2(to[1] - from[1], to[0] - from[0]) * 180) / Math.PI);
  const centreX = (from[0] + to[0]) / 2;
  const centreY = (from[1] + to[1]) / 2;
  return object(id, "measure:measure", name, centreX - length / 2, centreY - LINE_HEIGHT / 2, length, LINE_HEIGHT, z, {
    rotation: angle,
    data: { shape: "line", color },
  });
}

/**
 * A path through world `points`, smooth with the pen tool's automatic handles, nodes local to
 * its box (`objects/pathData.js`).
 * @param {string} id @param {string} name @param {number[][]} points @param {number} z
 * @param {Record<string, any>} data
 */
function path(id, name, points, z, data) {
  const pad = 8;
  const left = Math.min(...points.map((p) => p[0])) - pad;
  const top = Math.min(...points.map((p) => p[1])) - pad;
  const width = Math.max(...points.map((p) => p[0])) + pad - left;
  const height = Math.max(...points.map((p) => p[1])) + pad - top;
  const nodes = points.map(([x, y], index) => {
    const before = points[index - 1];
    const after = points[index + 1];
    let handleIn = null;
    let handleOut = null;
    if (before && after) {
      const dx = (after[0] - before[0]) / 6;
      const dy = (after[1] - before[1]) / 6;
      handleIn = [round(-dx), round(-dy)];
      handleOut = [round(dx), round(dy)];
    }
    return { x: round(x - left), y: round(y - top), in: handleIn, out: handleOut, type: "smooth" };
  });
  return object(id, "paths:path", name, left, top, width, height, z, { data: { nodes, closed: false, ...data } });
}

/** A place on the travel map that the saved views list. @param {string} id @param {string} name @param {number[]} at @param {number} z @param {string} style */
function placeMarker(id, name, at, z, style) {
  return object(id, "markers:marker", name, at[0] - MARKER_SIZE / 2, at[1] - MARKER_SIZE / 2, MARKER_SIZE, MARKER_SIZE, z, {
    created_by_id: GM_ID,
    data: { group: "position", style, navigation: true },
  });
}

/** @param {string} id @param {number[]} at  in cells @param {number} z @param {number} sides @param {string} skin @param {number} value */
function die(id, at, z, sides, skin, value) {
  const [x, y] = point(at[0], at[1]);
  return object(id, "dice:die", "", x - DIE_SIZE / 2, y - DIE_SIZE / 2, DIE_SIZE, DIE_SIZE, z, {
    data: { sides, value, skin },
  });
}

/** @param {string} id @param {string} name @param {string} prop @param {number[]} at  in cells @param {number} z */
function prop(id, name, prop, at, z) {
  const [x, y] = point(at[0], at[1]);
  return object(id, "prop", name, x - PROP_SIZE / 2, y - PROP_SIZE / 2, PROP_SIZE, PROP_SIZE, z, { data: { prop } });
}

/**
 * A token of a source on a cell.
 * @param {TokenSource & {health: {value: number, max: number}}} source @param {number[]} cell @param {number} z @param {boolean} [hidden]
 */
function token(source, cell, z, hidden = false) {
  const [x, y] = point(cell[0], cell[1]);
  const owned = source.owner_user_id !== null;
  return object(`demo-token-${source.kind}-${source.id}`, "token", source.name, x, y, CELL, CELL, z, {
    layer: "tokens",
    hidden,
    controlled_by: owned ? [PLAYER_ID] : [],
    source: { provider: PROVIDER, kind: source.kind, id: String(source.id) },
    owner: owned ? { user_ids: [PLAYER_ID], frame_user_id: PLAYER_ID } : null,
    data: {
      border: { color: BORDERS[/** @type {keyof typeof BORDERS} */ (source.kind)], width: 3 },
      shape: "round",
      health: { ...source.health },
    },
  });
}

// ---- Sources --------------------------------------------------------------------------------

/** How the demo's sources roll initiative (`InitiativeSpec`): the `standard` dice system rolls it. */
const INITIATIVE = { expression: "2d6" };

/** @returns {(TokenSource & {health: {value: number, max: number}})[]} */
function heroes() {
  return ["Arin Vale", "Mara Quill", "Tobin Ash"].map((name, index) => ({
    provider: PROVIDER,
    kind: "character",
    id: index + 1,
    name,
    image_url: null,
    owner_user_id: PLAYER_ID,
    health: { value: 8, max: 8 },
    initiative: INITIATIVE,
  }));
}

/** @returns {(TokenSource & {health: {value: number, max: number}})[]} */
function foes() {
  return /** @type {[string, number][]} */ ([["Ghoul", 9], ["Giant rat", 4]]).map(([name, health], index) => ({
    provider: PROVIDER,
    kind: "foe",
    group: "plot_foe",
    id: 101 + index,
    name,
    image_url: null,
    owner_user_id: null,
    health: { value: health, max: health },
    initiative: INITIATIVE,
  }));
}

/** The 3D props the scene uses (procedural, no model files). */
export function props() {
  return [
    {
      identifier: "candle",
      name: "Candle",
      model_url: null,
      procedural: "props-basic:candle",
      preview_url: null,
      size: 0.12,
      light: { color: "#ffb35c", radius: 3, intensity: 1, flicker: true },
      credit: null,
    },
  ];
}

// ---- The scene ------------------------------------------------------------------------------

function battlemapObjects() {
  return [
    object("demo-map", "map", "Abandoned outpost", MAP_LEFT, MAP_TOP, MAP_WIDTH, MAP_HEIGHT, 0, {
      layer: "map",
      locked: true,
      url: "table/sandbox/battlemap.jpg",
      data: {
        grid: { enabled: true, size: CELL, offsetX: 0, offsetY: 0, color: "#000000", opacity: 0.3, unit: "m", amount: 1, snap: true },
        fog: { enabled: true, range: FOG_RANGE, style: "fog-styles:fog" },
      },
    }),
    gmInfo("demo-gminfo-secret", "What waits in the corner", SECRET_TEXT, point(SECRET_CELL[0], SECRET_CELL[1]), 2, "secret"),
    measureLine("demo-measure-shot", "Bow shot", "#5fb3d9", 4, point(SHOT.from[0], SHOT.from[1]), point(SHOT.to[0], SHOT.to[1])),
    prop("demo-table-light", "Candle", "candle", TABLE_LIGHT_POINT, 6),
    die("demo-die", DIE_POINT, 8, 20, "dice-skins:bronze", 17),
  ];
}

function roadObjects() {
  const { left, top, width, height } = regionBox();
  return [
    object("demo-region", "image", "The road to the outpost", left, top, width, height, 1, {
      locked: true,
      url: "travel-map.svg",
      data: { imageFrame: "image-frames:wood" },
    }),
    path("demo-path-route", "Route", REGION_ROUTE.map(regionPoint), 5, {
      style: "paths:route",
      start: "paths:dot",
      end: "paths:arrow",
      label: "Two days on foot",
      label_side: "above",
    }),
    placeMarker("demo-marker-village", "The village", regionPoint(REGION_VILLAGE), 7, "markers:waypoint"),
    note("demo-label-lake", "Mirror Lake", "Mirror Lake", [...regionPoint(REGION_LAKE).map((v, i) => v - [140, 24][i]), 280, 48], 6, {
      style: "label",
      align: "center",
      size: "xl",
    }),
    placeMarker("demo-marker-outpost", "The outpost", regionPoint(REGION_OUTPOST), 7, "markers:banner"),
    note("demo-note-letter", "The warden's letter", LETTER_TEXT, [left + 4, top + height + GAP + 4, 320, 366], 2, { style: "papers:letter" }, -2),
  ];
}

/**
 * The demo scene for the GM or, with `asPlayer`, a player, and the views it opens with:
 * `landscape`, `portrait` and `small_landscape` are the world boxes the camera fits first, `*_objects`
 * move objects for that layout.
 * @param {boolean} asPlayer
 */
export function scene(asPlayer) {
  const heroList = heroes();
  const foeList = foes();
  // The player's list is shorter than the game master's.
  const noteSize = asPlayer ? [360, 410] : [360, 440];
  const noteLeft = MAP_LEFT - GAP - noteSize[0];
  const objects = battlemapObjects();
  objects.splice(1, 0, note("demo-note-try", "Try this", asPlayer ? PLAYER_TEXT : TRY_TEXT, [noteLeft, MAP_TOP, ...noteSize], 1));
  objects.push(...roadObjects());
  let z = 10;
  heroList.forEach((hero, index) => objects.push(token(hero, HERO_CELLS[index], z++)));
  const visible = foeList.length - HIDDEN_FOES;
  foeList.forEach((foe, index) => objects.push(token(foe, FOE_CELLS[index], z++, index >= visible)));

  const top = MAP_TOP;
  const bottom = MAP_TOP + MAP_HEIGHT;
  const right = MAP_LEFT + MAP_WIDTH;
  const [cornerLeft, cornerTop] = point(PORTRAIT_CORNER.at[0], PORTRAIT_CORNER.at[1]);
  const cornerWidth = PORTRAIT_CORNER.width * CELL;
  const portraitNote = { x: cornerLeft + (cornerWidth - noteSize[0]) / 2, y: bottom + 16 };
  const sidewaysTop = point(0, SIDEWAYS_ROWS[0])[1];
  const sidewaysHeight = SIDEWAYS_ROWS[1] * CELL;
  const sidewaysRight = point(SIDEWAYS_RIGHT, 0)[0];
  const views = {
    landscape: {
      x: (noteLeft + right) / 2,
      y: (top + bottom) / 2,
      width: right - noteLeft + 2 * VIEW_MARGIN,
      height: bottom - top + 2 * VIEW_MARGIN,
    },
    portrait: {
      x: cornerLeft + cornerWidth / 2,
      y: (cornerTop + portraitNote.y + PORTRAIT_NOTE_SHOWN) / 2,
      width: cornerWidth,
      height: portraitNote.y + PORTRAIT_NOTE_SHOWN - cornerTop,
    },
    portrait_objects: { "demo-note-try": portraitNote },
    small_landscape: {
      x: (noteLeft - VIEW_MARGIN + sidewaysRight) / 2,
      y: sidewaysTop + sidewaysHeight / 2,
      width: sidewaysRight - noteLeft + VIEW_MARGIN,
      height: sidewaysHeight,
    },
    small_landscape_objects: { "demo-note-try": { x: noteLeft, y: sidewaysTop + 12 } },
  };
  const road = regionBox();
  const savedViews = [
    { id: "demo-view-battlemap", name: "Battlemap", x: 0, y: 0, scale: 0.8 },
    { id: "demo-view-road", name: "Travel map", x: road.left + road.width / 2, y: road.top + road.height / 2 + 228, scale: 0.8 },
  ];
  // Like the server: players never receive hidden objects nor GM info. What lies in unexplored
  // fog stays: the page is the server here and hands it out when a hero explores it.
  const shown = asPlayer ? objects.filter((item) => !item.hidden && item.kind !== "gminfo:gminfo") : objects;
  return {
    objects: shown,
    views,
    savedViews,
    sources: [...heroList, ...foeList],
    players: [{ user_id: PLAYER_ID, name: `Player (${heroList.map((hero) => hero.name).join(", ")})` }],
  };
}
