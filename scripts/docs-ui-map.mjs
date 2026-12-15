// The screenshots of "What changes where" (docs/extending/ui-map.md), and the tables of two
// tutorials: clocks-table.png (first-server-extension.md) and sea-patterns-waves.png
// (first-plugin.md). scripts/docs-ui-map.sh starts a seeded standalone instance
// (scripts/docs_ui_map_seed.py) and runs this:
//
//   node scripts/docs-ui-map.mjs --base http://127.0.0.1:8000 --seed seed.json --out docs/extending/img
//
// The game master opens each part of the table in headless Chromium (1280 × 800, English; lower
// or higher for the pickers and the settings), the script puts numbered badges on the elements the
// page's tables describe, and writes ui-map-<name>.png. A picture of panels or menus shows them on
// the table's dark ground: whatever lies behind them on the table is covered, so nothing shows cut
// off at the picture's edge. The numbers here and the rows of the page's tables go together: a
// badge added or moved here needs its row there.
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";

import { launchBrowser, TIMEOUT_MS, waitConnected, watchConsole } from "../testkit/src/browser.js";

const { values: args } = parseArgs({
  options: {
    base: { type: "string" },
    seed: { type: "string" },
    out: { type: "string" },
  },
});
if (!args.base || !args.seed || !args.out) throw new Error("usage: docs-ui-map.mjs --base URL --seed FILE --out FOLDER");
const base = args.base.replace(/\/$/, "");
/** @type {{login: string, username: string, password: string, table: string, system_table: string, battlemap: string, token: string, note: string, pin: string, fire: string, path: string, die: string, wreckers_table: string, wreckers_map: string, clock: string}} */
const seed = JSON.parse(readFileSync(args.seed, "utf8"));
mkdirSync(args.out, { recursive: true });

const VIEWPORT = { width: 1280, height: 800 };
/** The dark ground of the pictures of panels and menus, and between the parts of a picture. */
const GROUND = "#11161d";
/** The room around the pictures of the tutorials, CSS px. */
const TUTORIAL_MARGIN = 28;
/**
 * The picture of the sea patterns: this much cloth between the battlemap and the settings, CSS px,
 * and on its left the battlemap's open sea right of the boat, from this of its 20 columns on.
 */
const CLOTH_SHOWN = 220;
const SEA_FROM = 18.4;
/** The window for the pickers, whose drawers run from the top bar to the bottom bar. */
const PICKERS_VIEWPORT = { width: 1280, height: 600 };
/** A badge's radius and the room around what a picture shows, CSS px. */
const RADIUS = 13;
const MARGIN = 14;
const LINE_SHORT = 4;

/** @typedef {import("playwright-core").Page} Page */
/** @typedef {{x: number, y: number, width: number, height: number, radius?: number}} Box */
/**
 * A badge: its number, the box it marks and the side it sits on, outside the box with a line to
 * it ("left", "right", "top", "bottom"), or "on" the box's top left corner without a line.
 * @typedef {{n: number, box: Box, side: "left" | "right" | "top" | "bottom" | "on", gap?: number, along?: number}} Badge
 */

/** @param {string} text */
const log = (text) => console.log(`ui-map: ${text}`);

/**
 * The box of the first element `selector` finds on `page`.
 * @param {Page} page
 * @param {string} selector
 * @returns {Promise<Box>}
 */
async function box(page, selector) {
  return located(page.locator(selector).first(), selector);
}

/**
 * The box of `locator` with the radius of its corners.
 * @param {import("playwright-core").Locator} locator
 * @param {string} what  for the error
 * @returns {Promise<Box>}
 */
async function located(locator, what) {
  const found = await locator.boundingBox({ timeout: TIMEOUT_MS });
  if (!found) throw new Error(`${what} has no box`);
  const radius = await locator.evaluate((element) => parseFloat(getComputedStyle(element).borderTopLeftRadius) || 0);
  return { ...found, radius };
}

/**
 * The centre of a badge and the point its line goes to.
 * @param {Badge} badge
 */
function place({ box: { x, y, width, height }, side, gap = 10, along = 0.5 }) {
  const d = gap + RADIUS;
  // The line stops short of the box, so it doesn't touch the first letter of a heading.
  const s = LINE_SHORT;
  switch (side) {
    case "left":
      return { cx: x - d, cy: y + height * along, tx: x - s, ty: y + height * along };
    case "right":
      return { cx: x + width + d, cy: y + height * along, tx: x + width + s, ty: y + height * along };
    case "top":
      return { cx: x + width * along, cy: y - d, tx: x + width * along, ty: y - s };
    case "bottom":
      return { cx: x + width * along, cy: y + height + d, tx: x + width * along, ty: y + height + s };
    default:
      return { cx: x + RADIUS * 0.4, cy: y + RADIUS * 0.4, tx: null, ty: null };
  }
}

/**
 * Draws `badges` over the page, above everything: yellow discs with a dark rim and number, so
 * they read on the dark table and on the light sheets alike.
 * @param {Page} page
 * @param {Badge[]} badges
 */
async function drawBadges(page, badges) {
  const placed = badges.map((badge) => ({ n: badge.n, ...place(badge) }));
  await page.evaluate(
    ({ placed, radius }) => {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.id = "ui-map-badges";
      svg.setAttribute("width", String(innerWidth));
      svg.setAttribute("height", String(innerHeight));
      svg.style.cssText = "position:fixed;inset:0;z-index:2147483647;pointer-events:none;overflow:visible";
      const add = (/** @type {string} */ name, /** @type {Record<string, string | number>} */ attributes, text = "") => {
        const element = document.createElementNS("http://www.w3.org/2000/svg", name);
        for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
        element.textContent = text;
        svg.append(element);
      };
      for (const { cx, cy, tx, ty } of placed) {
        if (tx === null) continue;
        add("line", { x1: cx, y1: cy, x2: tx, y2: ty, stroke: "#111", "stroke-width": 5, "stroke-linecap": "round" });
        add("line", { x1: cx, y1: cy, x2: tx, y2: ty, stroke: "#ffd400", "stroke-width": 2.5, "stroke-linecap": "round" });
      }
      for (const { n, cx, cy } of placed) {
        add("circle", { cx, cy, r: radius, fill: "#ffd400", stroke: "#111", "stroke-width": 2.5 });
        add("text", { x: cx, y: cy + 5, "text-anchor": "middle", "font-family": "Noto Sans, DejaVu Sans, sans-serif", "font-size": 15, "font-weight": 700, fill: "#111" }, String(n));
      }
      document.body.append(svg);
    },
    { placed, radius: RADIUS },
  );
  return placed;
}

/** @param {Page} page */
const clearBadges = (page) => page.evaluate(() => document.getElementById("ui-map-badges")?.remove());

/**
 * Covers the page with the dark ground but for the boxes `shown`, under the badges.
 * @param {Page} page
 * @param {Box[]} shown
 */
async function drawGround(page, shown) {
  await page.evaluate(
    ({ shown, ground }) => {
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.id = "ui-map-ground";
      svg.setAttribute("width", String(innerWidth));
      svg.setAttribute("height", String(innerHeight));
      svg.style.cssText = "position:fixed;inset:0;z-index:2147483646;pointer-events:none";
      // The whole page, and a hole with the box's rounded corners for each box shown.
      const hole = ({ x, y, width, height, radius = 0 }) => {
        const r = Math.min(radius, width / 2, height / 2);
        return `M${x + r} ${y}H${x + width - r}A${r} ${r} 0 0 1 ${x + width} ${y + r}V${y + height - r}A${r} ${r} 0 0 1 ${x + width - r} ${y + height}H${x + r}A${r} ${r} 0 0 1 ${x} ${y + height - r}V${y + r}A${r} ${r} 0 0 1 ${x + r} ${y}Z`;
      };
      const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", `M0 0H${innerWidth}V${innerHeight}H0Z${shown.map(hole).join("")}`);
      path.setAttribute("fill", ground);
      path.setAttribute("fill-rule", "evenodd");
      svg.append(path);
      document.body.append(svg);
    },
    { shown, ground: GROUND },
  );
}

/**
 * A screenshot of the boxes in `around` and of the badges, as PNG bytes. With `around` empty, the
 * whole viewport. Around the boxes lies the dark ground, unless `table` keeps the table there. The
 * picture ends at `bottom` at the latest.
 * @param {Page} page
 * @param {Badge[]} badges
 * @param {Box[]} around
 * @param {{table?: boolean, bottom?: number}} [options]
 */
async function shot(page, badges, around, { table = false, bottom: end = Infinity } = {}) {
  if (around.length && !table) await drawGround(page, around);
  const placed = await drawBadges(page, badges);
  let clip;
  if (around.length) {
    const xs = [...around.flatMap((b) => [b.x, b.x + b.width]), ...placed.flatMap((p) => [p.cx - RADIUS, p.cx + RADIUS])];
    const ys = [...around.flatMap((b) => [b.y, b.y + b.height]), ...placed.flatMap((p) => [p.cy - RADIUS, p.cy + RADIUS])];
    const left = Math.max(0, Math.floor(Math.min(...xs) - MARGIN));
    const top = Math.max(0, Math.floor(Math.min(...ys) - MARGIN));
    const size = page.viewportSize() ?? VIEWPORT;
    const right = Math.min(size.width, Math.ceil(Math.max(...xs) + MARGIN));
    const bottom = Math.min(size.height, end, Math.ceil(Math.max(...ys) + MARGIN));
    clip = { x: left, y: top, width: right - left, height: bottom - top };
  }
  const png = await page.screenshot({ clip, animations: "disabled", caret: "hide" });
  await clearBadges(page);
  await page.evaluate(() => document.getElementById("ui-map-ground")?.remove());
  return png;
}

/**
 * Puts the pictures `parts` side by side on the table's dark ground and writes them as `name`.
 * @param {import("playwright-core").BrowserContext} context
 * @param {string} name  the file's name
 * @param {Buffer[]} parts
 */
async function save(context, name, parts) {
  const file = path.join(args.out, name);
  if (parts.length === 1) {
    const { writeFileSync } = await import("node:fs");
    writeFileSync(file, parts[0]);
  } else {
    const page = await context.newPage();
    const images = parts.map((part) => `<img src="data:image/png;base64,${part.toString("base64")}">`).join("");
    await page.setContent(`<body style="margin:0;background:${GROUND}"><div id="row" style="display:inline-flex;align-items:flex-start;gap:24px;padding:0">${images}</div></body>`);
    await page.locator("#row").screenshot({ path: file });
    await page.close();
  }
  log(`wrote ${file}`);
}

/**
 * The box of a table object.
 * @param {Page} page
 * @param {string} id
 */
const object = (page, id) => box(page, `[data-object-id="${id}"]`);

/**
 * Closes whatever is open: menus, dialogs, the selection.
 * @param {Page} page
 */
async function calm(page) {
  for (let i = 0; i < 3; i += 1) await page.keyboard.press("Escape");
  await page.mouse.move(VIEWPORT.width / 2, 4);
  await page.waitForTimeout(400);
}

/**
 * A right click on `point` and the menu it opens.
 * @param {Page} page
 * @param {{x: number, y: number}} point
 */
async function contextMenu(page, point) {
  await page.mouse.click(point.x, point.y, { button: "right" });
  const menu = page.locator(".table-context-menu, [role=menu]:visible").first();
  await menu.waitFor({ timeout: TIMEOUT_MS });
  // The menu opens with its first entry focused, and under the pointer: neither shows as
  // highlighted in the picture.
  await page.evaluate(() => /** @type {HTMLElement | null} */ (document.activeElement)?.blur());
  await page.mouse.move(4, VIEWPORT.height / 2);
  await page.waitForTimeout(300);
  return menu;
}

/**
 * The box of the menu item or button named `name`.
 * @param {Page} page
 * @param {string} role
 * @param {string | RegExp} name
 */
async function named(page, role, name) {
  const found = await page.getByRole(/** @type {any} */ (role), { name, exact: typeof name === "string" }).first().boundingBox({ timeout: TIMEOUT_MS });
  if (!found) throw new Error(`no ${role} ${name}`);
  return found;
}

/**
 * Moves the table `x` px right and `y` px down, as Shift and the mouse wheel do, with the pointer
 * at the window's left edge, over the table.
 * @param {Page} page
 * @param {number} x
 * @param {number} y
 */
async function pan(page, x, y) {
  const height = page.viewportSize()?.height ?? VIEWPORT.height;
  await page.mouse.move(4, height / 2);
  await page.keyboard.down("Shift");
  // The table takes at most 200 px per wheel event.
  const steps = Math.ceil(Math.max(Math.abs(x), Math.abs(y)) / 150);
  for (let step = 0; step < steps; step += 1) await page.mouse.wheel(-x / steps, -y / steps);
  await page.keyboard.up("Shift");
  await page.waitForTimeout(600);
}

/**
 * `b` with `by` more room on every side.
 * @param {Box} b
 * @param {number} by
 * @returns {Box}
 */
const grown = (b, by) => ({ x: b.x - by, y: b.y - by, width: b.width + 2 * by, height: b.height + 2 * by });

/**
 * Fits the window's height to the open settings dialog, which is at most 86 % of the window high
 * and scrolls its tab beyond that: the dialog then ends just below the group headed `last`, or
 * with its tab's end without `last`. So no picture of it shows a group cut off at its bottom.
 * @param {Page} page
 * @param {string} [last]
 */
async function fitSettings(page, last) {
  const height = await page.evaluate((last) => {
    const dialog = /** @type {HTMLElement} */ (document.getElementById("table-settings"));
    // The dialog's whole height, measured without its highest.
    const style = document.createElement("style");
    style.textContent = "#table-settings { max-height: none !important; }";
    document.head.append(style);
    const { top, bottom } = dialog.getBoundingClientRect();
    let end = bottom;
    if (last) {
      const pane = dialog.querySelector(".table-settings__pane:not([hidden])");
      let group = [...(pane?.querySelectorAll("*") ?? [])].find((element) => element.childElementCount === 0 && element.textContent?.trim() === last);
      if (!group) throw new Error(`no group ${last} in the settings`);
      while (group.parentElement && group.parentElement !== pane) group = group.parentElement;
      // Below the group, above the line that starts the next.
      end = group.getBoundingClientRect().bottom + 4 + parseFloat(getComputedStyle(dialog).borderBottomWidth);
    }
    style.remove();
    return Math.ceil((end - top) / 0.86) + 1;
  }, last);
  await page.setViewportSize({ width: VIEWPORT.width, height });
  await page.waitForTimeout(600);
}

/** @param {...Box} boxes  their union */
function union(...boxes) {
  const left = Math.min(...boxes.map((b) => b.x));
  const top = Math.min(...boxes.map((b) => b.y));
  const right = Math.max(...boxes.map((b) => b.x + b.width));
  const bottom = Math.max(...boxes.map((b) => b.y + b.height));
  return { x: left, y: top, width: right - left, height: bottom - top };
}

const browser = await launchBrowser({ browser: "chromium" });
const context = await browser.newContext({ viewport: VIEWPORT, locale: "en-GB", reducedMotion: "no-preference" });
const watched = watchConsole(context, { label: () => "gm" });

/**
 * The game master's page on the table at `tablePath`, logged in through the login form.
 * @param {string} tablePath
 */
async function open(tablePath) {
  const page = await context.newPage();
  await page.goto(`${base}${seed.login}?next=${encodeURIComponent(tablePath)}`);
  if (await page.locator("input[name=username]").count()) {
    await page.fill("input[name=username]", seed.username);
    await page.fill("input[name=password]", seed.password);
    await Promise.all([page.waitForURL(base + tablePath, { timeout: TIMEOUT_MS }), page.press("input[name=password]", "Enter")]);
  }
  await waitConnected(page);
  // The pictures, fonts and the first frames of the effects.
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(1500);
  return page;
}

try {
  const page = await open(seed.table);

  // --- the table as a whole -------------------------------------------------------------------
  {
    const map = await object(page, seed.battlemap);
    await save(context, "ui-map-table.png", [
      await shot(
        page,
        [
          { n: 1, box: await box(page, ".table-back-links"), side: "bottom" },
          { n: 2, box: { x: 50, y: VIEWPORT.height / 2, width: 1, height: 1 }, side: "on" },
          { n: 3, box: { x: map.x + map.width * 0.03, y: map.y + map.height * 0.6, width: 1, height: 1 }, side: "on" },
          { n: 4, box: await object(page, seed.token), side: "left", gap: 16 },
          { n: 5, box: await object(page, seed.note), side: "top", along: 0.2 },
          { n: 6, box: await object(page, seed.pin), side: "right" },
          { n: 7, box: await object(page, seed.fire), side: "bottom", gap: 4 },
          // The path's bend, on the left of its box.
          { n: 8, box: await object(page, seed.path), side: "left", along: 0.63, gap: 4 },
          { n: 9, box: await object(page, seed.die), side: "left", gap: 4 },
          { n: 10, box: await box(page, ".table-hud__bar"), side: "left" },
        ],
        [],
      ),
    ]);
  }

  // --- the bar at the bottom -------------------------------------------------------------------
  {
    const bar = await box(page, ".table-hud__bar");
    const at = async (/** @type {string} */ selector) => box(page, `.table-hud__bar ${selector}`);
    const top = (/** @type {number} */ n, /** @type {Box} */ b) => /** @type {Badge} */ ({ n, box: b, side: "top", gap: 8 });
    await save(context, "ui-map-bar.png", [
      await shot(
        page,
        [
          top(1, await at(".table-hud__status")),
          top(2, await at(".table-hud__presence")),
          top(3, await at(".table-hud__add")),
          top(4, await at(".table-hud__settings")),
          top(5, await at(".table-hud__dice-log")),
          top(6, await at(".table-hud__selection-mode")),
          top(7, await at('[data-mount="lantern:lantern"]')),
          top(8, await at('[data-mount="measure:ruler"]')),
          top(9, await at(".table-hud__gm-search")),
          top(10, await at(".table-hud__views")),
          top(11, union(await at(".table-hud__zoom"), await named(page, "button", /zoom out/i), await named(page, "button", /zoom in/i))),
        ],
        [bar],
      ),
    ]);
  }

  // --- the context menus -----------------------------------------------------------------------
  {
    const emptyMenu = await contextMenu(page, { x: VIEWPORT.width - 100, y: 150 });
    const tableMenu = await located(emptyMenu, "the table's context menu");
    const item = (/** @type {number} */ n, /** @type {string} */ name) => named(page, "menuitem", name).then((b) => /** @type {Badge} */ ({ n, box: b, side: "left", gap: 6 }));
    const first = await shot(
      page,
      [
        await item(1, "Place a marker here…"),
        await item(2, "Add a note here"),
        await item(3, "Gather party tokens here"),
        await item(4, "Light a lantern here"),
      ],
      [tableMenu],
    );
    await calm(page);
    const die = await object(page, seed.die);
    const dieMenu = await located(await contextMenu(page, { x: die.x + die.width / 2, y: die.y + die.height / 2 }), "the die's context menu");
    // The right click opened the die's inspector beside it, which would show through the menu.
    const inspector = (/** @type {string} */ visibility) =>
      page.evaluate((visibility) => {
        for (const panel of document.querySelectorAll(".table-inspector")) /** @type {HTMLElement} */ (panel).style.visibility = visibility;
      }, visibility);
    await inspector("hidden");
    await page.waitForTimeout(300);
    const second = await shot(
      page,
      [
        await item(5, "Roll"),
        await item(6, "Place a marker here…"),
        await item(7, "Hide from players"),
        await item(8, "Bring to front"),
        await item(9, "Bring players' view here"),
        await item(10, "Delete"),
      ],
      [dieMenu],
    );
    await inspector("");
    await save(context, "ui-map-context-menus.png", [first, second]);
    await calm(page);
  }

  // --- the inspector -----------------------------------------------------------------------------
  {
    const map = await object(page, seed.battlemap);
    await page.mouse.click(map.x + map.width * 0.05, map.y + map.height * 0.6);
    await page.locator(".table-inspector").first().waitFor({ timeout: TIMEOUT_MS });
    await page.waitForTimeout(600);
    const panel = await box(page, ".table-map-panel");
    const inspector = await box(page, ".table-inspector");
    const label = async (/** @type {number} */ n, /** @type {string} */ text, /** @type {Badge["side"]} */ side = "left") => {
      const found = await page.locator(".table-inspector, .table-map-panel").getByText(text, { exact: true }).locator("visible=true").first().boundingBox();
      if (!found) throw new Error(`no ${text} in the panels`);
      return /** @type {Badge} */ ({ n, box: found, side, gap: 4 });
    };
    const left = await shot(page, [{ n: 1, box: panel, side: "right", along: 0.06 }, await label(2, "Fog look", "right")], [panel]);
    const right = await shot(
      page,
      [
        { n: 3, box: inspector, side: "left", along: 0.04 },
        await label(4, "Controlled by"),
        await label(5, "Animated effect"),
        await label(6, "Frame"),
      ],
      [inspector],
    );
    await calm(page);
    const die = await object(page, seed.die);
    await page.mouse.click(die.x + die.width / 2, die.y + die.height / 2);
    await page.waitForTimeout(600);
    const dieInspector = await box(page, ".table-inspector");
    const dice = await box(page, ".table-inspector__dice");
    const third = await shot(page, [{ n: 7, box: dice, side: "left", along: 0.1 }], [dieInspector]);
    await save(context, "ui-map-inspector.png", [left, right, third]);
    await calm(page);
  }

  // --- the settings ------------------------------------------------------------------------------
  {
    await page.click(".table-hud__settings");
    const dialog = page.locator("#table-settings");
    await dialog.waitFor({ timeout: TIMEOUT_MS });
    await page.waitForTimeout(800);
    const tab = (/** @type {string} */ name) => named(page, "tab", name);
    const text = async (/** @type {number} */ n, /** @type {string} */ what, /** @type {Badge["side"]} */ side = "left") => {
      const found = await dialog.getByText(what, { exact: true }).locator("visible=true").first().boundingBox();
      if (!found) throw new Error(`no ${what} in the settings`);
      return /** @type {Badge} */ ({ n, box: found, side, gap: 4 });
    };
    const area = async () => box(page, "#table-settings");
    await fitSettings(page);
    const dice = await shot(
      page,
      [
        { n: 1, box: union(await tab("Dice"), await tab("Performance")), side: "left" },
        { n: 2, box: await tab("Players"), side: "right" },
        { n: 3, box: await tab("Performance"), side: "right" },
        await text(4, "Dice skin"),
        await text(5, "Effects"),
      ],
      [await area()],
    );
    await page.getByRole("tab", { name: "Appearance" }).click();
    await fitSettings(page);
    const looks = await shot(
      page,
      [await text(6, "Colour", "left"), await text(7, "Token frame"), await text(8, "Cursor"), await text(9, "Ping"), await text(10, "Movement trail")],
      [await area()],
    );
    await page.getByRole("tab", { name: "Table" }).click();
    await page.waitForTimeout(400);
    await dialog.getByLabel("Show a pattern").check();
    await page.waitForTimeout(1200);
    // The tab goes on below its animated effect.
    await fitSettings(page, "Animated effect");
    const table = await shot(page, [await text(11, "Table cloth"), await text(12, "Pattern"), await text(13, "Animated effect")], [await area()]);
    await save(context, "ui-map-settings.png", [dice, looks, table]);
    await calm(page);
    await page.setViewportSize(VIEWPORT);
    await page.waitForTimeout(600);
  }

  // --- the pickers -------------------------------------------------------------------------------
  {
    // A lower window: the drawers reach from the top bar to the bottom bar, and so they end not far
    // below what they show.
    await page.setViewportSize(PICKERS_VIEWPORT);
    await page.waitForTimeout(600);
    await page.click(".table-hud__add");
    await page.getByRole("menuitem", { name: "Tokens" }).click();
    const drawer = page.locator(".table-token-picker:not(.table-prop-picker)").first();
    await drawer.waitFor({ timeout: TIMEOUT_MS });
    await page.waitForTimeout(900);
    const picker = await located(drawer, "the token picker");
    const inPicker = async (/** @type {number} */ n, /** @type {string} */ selector, /** @type {Badge["side"]} */ side = "right") => /** @type {Badge} */ ({ n, box: await box(page, `.table-token-picker:not(.table-prop-picker) ${selector}`), side, gap: 6 });
    const tokens = await shot(
      page,
      [await inPicker(1, ".table-token-picker__filter"), await inPicker(2, ".table-token-picker__group", "right"), { ...(await inPicker(3, ".table-token-picker__row:last-child .table-picker-badges", "bottom")), along: 0.3 }],
      [picker],
    );
    await calm(page);
    await page.click(".table-hud__add");
    await page.getByRole("menuitem", { name: "Marker…" }).click();
    await page.getByRole("button", { name: "Position" }).click();
    await page.waitForTimeout(700);
    const markerDialog = await box(page, ".table-marker-picker__dialog");
    const markers = await shot(page, [{ n: 4, box: await named(page, "button", "Pin"), side: "on" }], [markerDialog]);
    await calm(page);
    await page.click(".table-hud__add");
    await page.getByRole("menuitem", { name: "Objects" }).click();
    await page.waitForTimeout(900);
    const props = await box(page, ".table-prop-picker");
    const objects = await shot(page, [{ n: 5, box: await named(page, "button", /Candle/), side: "on" }], [props]);
    await save(context, "ui-map-pickers.png", [tokens, markers, objects]);
    await calm(page);
    await page.setViewportSize(VIEWPORT);
    await page.waitForTimeout(600);
  }

  // --- dice --------------------------------------------------------------------------------------
  {
    await page.click(".table-hud__dice-log");
    const field = page.getByPlaceholder("2d6+1 Attack");
    await field.waitFor({ timeout: TIMEOUT_MS });
    await field.fill("1d20 Perception");
    await field.press("Enter");
    await page.waitForTimeout(2500);
    await field.fill("2d6+1 Attack");
    await field.press("Enter");
    // The field without the ring of its focus.
    await field.blur();
    await page.waitForTimeout(1400);
    // The table moves down until the battlemap reaches under the bar: the picture, which ends at
    // the bar, then shows the battlemap to its bottom edge without the battlemap's own edge.
    const bar = await box(page, ".table-hud__bar");
    const mapBottom = async () => {
      const map = await object(page, seed.battlemap);
      return map.y + map.height;
    };
    await pan(page, 0, bar.y + 8 - (await mapBottom()));
    if ((await mapBottom()) < bar.y) throw new Error("the battlemap doesn't reach the bar");
    const logBox = await box(page, ".table-dice-log");
    const first = await box(page, ".table-dice-log__list > *");
    const die = await object(page, seed.die);
    await save(context, "ui-map-dice.png", [
      await shot(
        page,
        [
          { n: 1, box: die, side: "left", gap: 6 },
          { n: 2, box: first, side: "left", gap: 6 },
          { n: 3, box: await box(page, ".table-dice-roller__chips:not([hidden]) .table-dice-roller__chip"), side: "left", gap: 6 },
          { n: 4, box: await box(page, ".table-dice-roller__input"), side: "left", gap: 6 },
          { n: 5, box: await box(page, ".table-dice-roller__help-button"), side: "top", gap: 6 },
        ],
        [logBox, die],
        // The die lies on the sea by the boat, and the picture shows the table around them, down to
        // the bar below the log.
        { table: true, bottom: bar.y },
      ),
    ]);
    await calm(page);
  }
  await page.close();

  // --- a system's characters and sheets ----------------------------------------------------------
  {
    const system = await open(seed.system_table);

    // The Add menu, here with the system's "New …" entries.
    await system.click(".table-hud__add");
    const addMenu = system.locator("#table-add-menu");
    await addMenu.waitFor({ timeout: TIMEOUT_MS });
    await system.waitForTimeout(400);
    const entry = async (/** @type {number} */ n, /** @type {string} */ id) => /** @type {Badge} */ ({ n, box: await box(system, `#table-add-menu [data-entry="${id}"]`), side: "left", gap: 6 });
    await save(context, "ui-map-add-menu.png", [
      await shot(
        system,
        [
          await entry(1, "tokens"),
          await entry(2, "props"),
          await entry(3, "dice:dice"),
          await entry(4, "media"),
          { n: 5, box: union(await box(system, '#table-add-menu [data-entry="note"]'), await box(system, '#table-add-menu [data-entry="label"]')), side: "left", gap: 6 },
          await entry(6, "gminfo:gminfo"),
          await entry(7, "markers:marker"),
          await entry(8, "measure:measure"),
          await entry(9, "paths:path"),
          await entry(10, "library"),
          { n: 11, box: await box(system, '#table-add-menu [data-entry^="doc:"]'), side: "left", gap: 6 },
        ],
        [await box(system, "#table-add-menu")],
      ),
    ]);
    await calm(system);
    await system.locator("[data-table-characters]").click();
    await system.getByRole("button", { name: "New Character" }).click();
    const sheet = system.frameLocator("iframe").first();
    await sheet.locator("#name").waitFor({ timeout: TIMEOUT_MS });
    await sheet.locator("#name").fill("Rook");
    await sheet.locator("#name").press("Tab");
    await sheet.locator("#look-input").fill("Scarred harbour pilot");
    await sheet.locator("#look-input").press("Tab");
    await sheet.locator("#stat-inputs input").first().fill("2");
    await sheet.locator("#stat-inputs input").first().press("Tab");
    await system.waitForTimeout(800);
    await sheet.locator("#mode").click();
    await sheet.locator("#stats button").first().waitFor({ timeout: TIMEOUT_MS });
    await system.locator(".table-characters__place").first().click();
    await system.waitForTimeout(1200);
    // Opened again from the drawer, the sheet's panel has the character's new name as its title.
    await system.locator(".table-characters__row .table-token-picker__item").first().click();
    await sheet.locator("#stats button").first().waitFor({ timeout: TIMEOUT_MS });
    await system.click(".table-hud__dice-log");
    await sheet.locator("#stats button").first().click();
    // The dice land and the result card shows for a few seconds.
    await system.locator(".dice-card").first().waitFor({ timeout: TIMEOUT_MS });
    await system.waitForTimeout(2000);
    // The card lies under the dice, wherever they landed: moved left of the dice log where it
    // would cover it, with room for the log's badge between them.
    await system.evaluate((room) => {
      const card = document.querySelector(".dice-card");
      const log = document.querySelector(".table-dice-log");
      if (!(card instanceof HTMLElement) || !log) return;
      const over = card.getBoundingClientRect().right - (log.getBoundingClientRect().left - room);
      if (over > 0) card.style.translate = `${-over}px 0`;
    }, 2 * RADIUS + 24);
    const token = await box(system, "[data-object-id] .table-token");
    await save(context, "ui-map-system.png", [
      await shot(
        system,
        [
          { n: 1, box: await box(system, "[data-table-characters]"), side: "bottom" },
          { n: 2, box: await box(system, ".table-characters__create"), side: "right" },
          { n: 3, box: await box(system, ".table-characters__place"), side: "right" },
          { n: 4, box: await box(system, "iframe"), side: "left", along: 0.3 },
          { n: 5, box: await named(system, "button", "Access"), side: "bottom" },
          { n: 6, box: token, side: "left", gap: 8 },
          { n: 7, box: await box(system, ".table-dice-log__list > *"), side: "left", gap: 6 },
          { n: 8, box: await box(system, ".table-dice-roller__chip.is-named"), side: "left", gap: 6 },
          { n: 9, box: await box(system, ".dice-card"), side: "top", gap: 6, along: 0.15 },
        ],
        [],
      ),
    ]);
  }

  // --- the tutorials: a clock and the sea patterns ---------------------------------------------
  {
    const wreckers = await open(seed.wreckers_table);

    // The clock's context menu, with the clock and the sea cave around them.
    const clock = await object(wreckers, seed.clock);
    // A right click low on the clock: the menu opens below it and covers none of its segments.
    const clockMenu = await located(await contextMenu(wreckers, { x: clock.x + clock.width / 2, y: clock.y + clock.height - 3 }), "the clock's context menu");
    await wreckers.waitForTimeout(400);
    // The room around the clock takes in the selection's handles, which the right click put there.
    await save(context, "clocks-table.png", [await shot(wreckers, [], [grown(clock, TUTORIAL_MARGIN), grown(clockMenu, TUTORIAL_MARGIN)], { table: true })]);
    await calm(wreckers);

    // The pattern Waves on the table cloth, and the settings down to the group Pattern. The sea
    // cave moves left, so that the cloth shows between its edge and the settings, which open on
    // the right.
    await wreckers.click(".table-hud__settings");
    const dialog = wreckers.locator("#table-settings");
    await dialog.waitFor({ timeout: TIMEOUT_MS });
    await wreckers.getByRole("tab", { name: "Table" }).click();
    await wreckers.waitForTimeout(400);
    await dialog.getByLabel("Show a pattern").check();
    await dialog.getByText("Waves", { exact: true }).click();
    await wreckers.waitForTimeout(600);
    await fitSettings(wreckers, "Pattern");
    const settingsLeft = (await box(wreckers, "#table-settings")).x;
    await calm(wreckers);
    const map = await object(wreckers, seed.wreckers_map);
    await pan(wreckers, settingsLeft - CLOTH_SHOWN - (map.x + map.width), 0);
    const height = wreckers.viewportSize()?.height ?? VIEWPORT.height;
    const sea = (map.width * (20 - SEA_FROM)) / 20;
    await wreckers.click(".table-hud__settings");
    await dialog.waitFor({ timeout: TIMEOUT_MS });
    await wreckers.getByRole("tab", { name: "Table" }).click();
    await wreckers.mouse.move(4, height / 2);
    await wreckers.waitForTimeout(1500);
    const settings = await box(wreckers, "#table-settings");
    const shown = { x: settings.x - CLOTH_SHOWN - sea, y: settings.y, width: settings.width + CLOTH_SHOWN + sea, height: settings.height };
    // On the dark ground like the panels: the bar under the settings stays out of the picture.
    await save(context, "sea-patterns-waves.png", [await shot(wreckers, [], [shown])]);
    await calm(wreckers);
    await wreckers.close();
  }
} finally {
  await browser.close();
}
if (watched.errors.length) log(`console errors:\n${watched.errors.join("\n")}`);
