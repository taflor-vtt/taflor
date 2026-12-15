// @ts-check
/**
 * The demo table's scene (taflor.org/demo/): one game master's desk for a small made-up
 * adventure. On stormy nights someone hangs a lantern on the cliffs above the fishing village of
 * Kesterby, and ships run onto the rocks below. The first view shows a note that says what to try
 * and the battlemap of the wreckers' sea cave, kept calm: three heroes on the jetty, one wrecker
 * by the lantern and one foe hidden in the tunnel, one measure, one GM info pin and a die. Right of
 * it, and reached through the saved views, three pictures show the way down to the cave, joined
 * by an animated path, with two more GM info pins. Everything else the table can do, the visitor
 * adds from the menu.
 *
 * The artwork is AI-generated (`img/PROMPTS.md`) and CC0, so another host can build the same
 * table with its own characters: it copies `img/` and this file and changes the sources
 * (`PROVIDER`, `heroes()`, `foes()`) and, for other artwork, the cells under "The adventure".
 * Every object comes in the table's v2 shape (SPEC §6.5); nothing here is sent anywhere.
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
const MAP_RIGHT = MAP_LEFT + MAP_WIDTH;
const MAP_BOTTOM = MAP_TOP + MAP_HEIGHT;
/** The space between the note and the battlemap. */
const GAP = 40;
const VIEW_MARGIN = 24;
/**
 * A portrait screen starts on the heroes, the wrecker and the tunnel: the top left corner and
 * width in cells.
 */
const PORTRAIT_CORNER = { at: [4.4, 4.6], width: 9.9 };
const PORTRAIT_NOTE_SHOWN = 430;
/** A phone held sideways starts on these rows (first row, count) left of this column. */
const SIDEWAYS_ROWS = [4.6, 3.8];
const SIDEWAYS_RIGHT = 15.3;
const GM_INFO_SIZE = 32;
const LINE_HEIGHT = 8;
const DIE_SIZE = 64;
/** The fog clears this many cells around a hero. */
const FOG_RANGE = 6;

// ---- The adventure ----------------------------------------------------------------------------
// Where things lie on the battlemap (img/sea-cave.webp, 96 px of the image to a cell), in cells.

const HERO_CELLS = [[11, 7], [12, 7], [13, 7]];
/** The wrecker by the lantern, then Maud in the tunnel. */
const FOE_CELLS = [[7, 5], [5, 11]];
/** The last foe hides in the tunnel until the GM shows it. */
const HIDDEN_FOES = 1;
const SHOT = { from: [11.5, 7.5], to: [7.5, 5.5] };
const TUNNEL_PIN = [7.2, 10];
const DIE_POINT = [8.9, 8];
/**
 * The path ends where the jetty meets the edge of the battlemap, in cells. It stays off the map:
 * a path in unexplored fog would never reach the players.
 */
const ROUTE_END = [20.25, 7.1];

/** The pictures right of the battlemap, top to bottom, with a gap and the path's lane beside them. */
const PICTURE = { width: 420, height: 280, gap: 28, aside: 200 };
/** The last picture lines up with the jetty: the path leaves it straight for the cave. */
const LAST_PICTURE_ROW = 7.1;
/** The line under the battlemap that says where the artwork comes from. */
const CREDIT_HEIGHT = 28;

/** Token border colours by kind, as the server's defaults. */
const BORDERS = { character: "#3d8bfd", foe: "#dc3545" };

/** @param {number} column @param {number} row @returns {[number, number]} */
const point = (column, row) => [MAP_LEFT + column * CELL, MAP_TOP + row * CELL];
/** @param {number} value */
const round = (value) => Math.round(value * 100) / 100;

/** The box of the `index`th picture. @param {number} index */
function pictureBox(index) {
  const last = point(0, LAST_PICTURE_ROW)[1] - PICTURE.height / 2;
  return {
    left: MAP_RIGHT + PICTURE.aside,
    top: last - (PICTURES.length - 1 - index) * (PICTURE.height + PICTURE.gap),
    width: PICTURE.width,
    height: PICTURE.height,
  };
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

const STORY = "*On stormy nights someone hangs a lantern on the cliffs above Kesterby, and ships steer for it onto the rocks. The heroes have climbed down to the sea cave below to find out who.*";

const TRY_TEXT = `**Try this**

${STORY}

- Drag a hero. The fog of war clears where the heroes go.
- Measure: press **M** or the ruler button, then drag.
- **Roll dice** in the bar above.
- Right-click a token (on a phone: hold it) to start a combat round.
- **Add** in the bar below puts notes, paths, dice and more on the table.
- The round pins are GM info, and the dimmed foe is hidden. Switch to **Player** to see what your players see.
- **Saved views** in the bar below jumps to the way down to the cave.

Everything stays in your browser.`;

const PLAYER_TEXT = `**You are a player now**

${STORY}

- Drag a hero. The fog of war clears where the heroes go.
- What the game master hid is gone: a foe, the GM info, whatever lies in the fog.
- Measure: press **M** or the ruler button, then drag.
- **Roll dice** in the bar above.
- Hold the mouse button or your finger on a spot: everyone at the table sees the ping.
- **Saved views** in the bar below jumps to the way down to the cave.

Everything stays in your browser.`;

const TUNNEL_TEXT = `Maud Garrow waits in the tunnel with a loaded crossbow. When a hero picks up the lantern on the hatch cover, she shoots and runs up the tunnel to the clifftop.

**Only you see this pin.** Her token is hidden too: right-click it and choose **Show to players** when she steps out. Double-click a pin to edit it.`;

const LANTERN_TEXT = `Maud, the widow of Kesterby's old harbour master, hangs it there. Ships take it for the harbour light and steer onto the rocks below. Last week it was the *Grey Heron*, and what is left of her lies in the cave.`;

const VILLAGE_TEXT = `Bram the cooper buys the wreckers' barrels and paints over the ships' marks. If the heroes bring Maud back, the village pays them 30 silver, and Bram leaves for Saltby before dawn.`;

const CREDIT_TEXT = "Artwork: AI-generated with FLUX.3 [klein], CC0 1.0 by Sven Bröckling";

/**
 * The pictures of the way down, in the order the path visits them, and the GM info pinned to
 * some of them.
 * @type {{id: string, name: string, url: string, pin?: {name: string, text: string, icon: string}}[]}
 */
const PICTURES = [
  { id: "kesterby", name: "Kesterby", url: "img/kesterby.webp", pin: { name: "What happens next", text: VILLAGE_TEXT, icon: "person" } },
  { id: "false-light", name: "The lantern on the cliff", url: "img/false-light.webp", pin: { name: "Who hangs the lantern", text: LANTERN_TEXT, icon: "secret" } },
  { id: "cave-mouth", name: "The stair to the cave", url: "img/cave-mouth.webp" },
];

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

/** @param {string} id @param {string} name @param {string} text @param {number[]} box @param {number} z @param {Record<string, any>} [look] */
function note(id, name, text, box, z, look = {}) {
  const [x, y, width, height] = box;
  return object(id, "note", name, x, y, width, height, z, { data: { text, ...look }, html: noteHtml(text) });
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

/** @param {string} id @param {number[]} at  in cells @param {number} z @param {number} sides @param {string} skin @param {number} value */
function die(id, at, z, sides, skin, value) {
  const [x, y] = point(at[0], at[1]);
  return object(id, "dice:die", "", x - DIE_SIZE / 2, y - DIE_SIZE / 2, DIE_SIZE, DIE_SIZE, z, {
    data: { sides, value, skin },
  });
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
  return /** @type {[string, number][]} */ ([["Wrecker", 6], ["Maud Garrow", 9]]).map(([name, health], index) => ({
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

// ---- The scene ------------------------------------------------------------------------------

function battlemapObjects() {
  return [
    object("demo-map", "map", "The wreckers' cave", MAP_LEFT, MAP_TOP, MAP_WIDTH, MAP_HEIGHT, 0, {
      layer: "map",
      locked: true,
      url: "img/sea-cave.webp",
      data: {
        grid: { enabled: true, size: CELL, offsetX: 0, offsetY: 0, color: "#000000", opacity: 0.3, unit: "m", amount: 1, snap: true },
        fog: { enabled: true, range: FOG_RANGE, style: "fog-styles:fog" },
      },
    }),
    gmInfo("demo-gminfo-tunnel", "Maud in the tunnel", TUNNEL_TEXT, point(TUNNEL_PIN[0], TUNNEL_PIN[1]), 2, "danger"),
    measureLine("demo-measure-shot", "Bow shot", "#5fb3d9", 4, point(SHOT.from[0], SHOT.from[1]), point(SHOT.to[0], SHOT.to[1])),
    die("demo-die", DIE_POINT, 8, 20, "dice-skins:bronze", 17),
    note("demo-note-credit", "Artwork", CREDIT_TEXT, [MAP_LEFT, MAP_BOTTOM + 6, MAP_WIDTH, CREDIT_HEIGHT], 1, {
      style: "label",
      font: "papers:default",
      size: "s",
      align: "left",
    }),
  ];
}

/** The pictures right of the battlemap, their GM info and the path from the village to the cave. */
function wayObjects() {
  const objects = [];
  const boxes = PICTURES.map((_, index) => pictureBox(index));
  PICTURES.forEach((picture, index) => {
    const { left, top, width, height } = boxes[index];
    objects.push(object(`demo-picture-${picture.id}`, "image", picture.name, left, top, width, height, 1, {
      locked: true,
      url: picture.url,
      data: { imageFrame: "image-frames:wood" },
    }));
    if (picture.pin) {
      objects.push(gmInfo(`demo-gminfo-${picture.id}`, picture.pin.name, picture.pin.text, [left + width - 28, top + 28], 3, picture.pin.icon));
    }
  });
  // Down the lane beside the pictures, touching each, then straight left onto the jetty.
  const beside = boxes[0].left - 30;
  const bend = boxes[0].left - 130;
  const points = [];
  boxes.forEach((box, index) => {
    points.push([beside, box.top + box.height / 2]);
    if (index < boxes.length - 1) points.push([bend, box.top + box.height + PICTURE.gap / 2]);
  });
  points.push(point(ROUTE_END[0], ROUTE_END[1]));
  objects.push(path("demo-path-way", "The way down", points, 5, {
    style: "paths:boots",
    color: "#d9b98c",
    width: 9,
    motion: "paths:march",
  }));
  return objects;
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
  // The note grows until its whole text shows, in any language and font: this is its least height.
  const noteSize = [360, 440];
  const noteLeft = MAP_LEFT - GAP - noteSize[0];
  const objects = battlemapObjects();
  objects.splice(1, 0, note("demo-note-try", "Try this", asPlayer ? PLAYER_TEXT : TRY_TEXT, [noteLeft, MAP_TOP, ...noteSize], 1));
  objects.push(...wayObjects());
  let z = 10;
  heroList.forEach((hero, index) => objects.push(token(hero, HERO_CELLS[index], z++)));
  const visible = foeList.length - HIDDEN_FOES;
  foeList.forEach((foe, index) => objects.push(token(foe, FOE_CELLS[index], z++, index >= visible)));

  const top = MAP_TOP;
  const bottom = MAP_BOTTOM + CREDIT_HEIGHT;
  const right = MAP_RIGHT;
  const [cornerLeft, cornerTop] = point(PORTRAIT_CORNER.at[0], PORTRAIT_CORNER.at[1]);
  const cornerWidth = PORTRAIT_CORNER.width * CELL;
  const portraitNote = { x: cornerLeft + (cornerWidth - noteSize[0]) / 2, y: bottom + 16 };
  const sidewaysTop = point(0, SIDEWAYS_ROWS[0])[1];
  const sidewaysHeight = SIDEWAYS_ROWS[1] * CELL;
  const sidewaysRight = point(SIDEWAYS_RIGHT, 0)[0];
  // Notes stay off the battlemap: one in unexplored fog would never reach the players.
  const sidewaysNote = { x: noteLeft, y: sidewaysTop + 12 };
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
    portrait_objects: { "demo-note-try": portraitNote, "demo-note-credit": { x: cornerLeft + 12, y: MAP_BOTTOM + 6 } },
    small_landscape: {
      x: (sidewaysNote.x - VIEW_MARGIN + sidewaysRight) / 2,
      y: sidewaysTop + sidewaysHeight / 2,
      width: sidewaysRight - sidewaysNote.x + VIEW_MARGIN,
      height: sidewaysHeight,
    },
    small_landscape_objects: { "demo-note-try": sidewaysNote },
  };
  const first = pictureBox(0);
  const last = pictureBox(PICTURES.length - 1);
  const savedViews = [
    { id: "demo-view-battlemap", name: "Battlemap", x: 0, y: 0, scale: 0.8 },
    { id: "demo-view-way", name: "The way down", x: first.left + first.width / 2 - 120, y: (first.top + last.top + last.height) / 2, scale: 0.8 },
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
