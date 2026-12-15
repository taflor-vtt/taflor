// The screenshots of "What changes where" (docs/extending/ui-map.md). scripts/docs-ui-map.sh starts
// a seeded standalone instance (scripts/docs_ui_map_seed.py) and runs this:
//
//   node scripts/docs-ui-map.mjs --base http://127.0.0.1:8000 --seed seed.json --out docs/extending/img
//
// The game master opens each part of the table in headless Chromium (1280 × 800, English), the
// script puts numbered badges on the elements the page's tables describe, and writes
// ui-map-<name>.png. The numbers here and the rows of the page's tables go together: a badge added
// or moved here needs its row there.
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
/** @type {{login: string, username: string, password: string, table: string, system_table: string, battlemap: string, token: string, note: string, pin: string, fire: string, path: string, die: string}} */
const seed = JSON.parse(readFileSync(args.seed, "utf8"));
mkdirSync(args.out, { recursive: true });

const VIEWPORT = { width: 1280, height: 800 };
/** A badge's radius and the room around what a picture shows, CSS px. */
const RADIUS = 13;
const MARGIN = 14;
const LINE_SHORT = 4;

/** @typedef {import("playwright-core").Page} Page */
/** @typedef {{x: number, y: number, width: number, height: number}} Box */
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
  const found = await page.locator(selector).first().boundingBox({ timeout: TIMEOUT_MS });
  if (!found) throw new Error(`${selector} has no box`);
  return found;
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
 * A screenshot of the boxes in `around` and of the badges, as PNG bytes. With `around` empty, the
 * whole viewport.
 * @param {Page} page
 * @param {Badge[]} badges
 * @param {Box[]} around
 */
async function shot(page, badges, around) {
  const placed = await drawBadges(page, badges);
  let clip;
  if (around.length) {
    const xs = [...around.flatMap((b) => [b.x, b.x + b.width]), ...placed.flatMap((p) => [p.cx - RADIUS, p.cx + RADIUS])];
    const ys = [...around.flatMap((b) => [b.y, b.y + b.height]), ...placed.flatMap((p) => [p.cy - RADIUS, p.cy + RADIUS])];
    const left = Math.max(0, Math.floor(Math.min(...xs) - MARGIN));
    const top = Math.max(0, Math.floor(Math.min(...ys) - MARGIN));
    const right = Math.min(VIEWPORT.width, Math.ceil(Math.max(...xs) + MARGIN));
    const bottom = Math.min(VIEWPORT.height, Math.ceil(Math.max(...ys) + MARGIN));
    clip = { x: left, y: top, width: right - left, height: bottom - top };
  }
  const png = await page.screenshot({ clip, animations: "disabled", caret: "hide" });
  await clearBadges(page);
  return png;
}

/**
 * Puts the pictures `parts` side by side on the table's dark ground and writes them as `name`.
 * @param {import("playwright-core").BrowserContext} context
 * @param {string} name
 * @param {Buffer[]} parts
 */
async function save(context, name, parts) {
  const file = path.join(args.out, `ui-map-${name}.png`);
  if (parts.length === 1) {
    const { writeFileSync } = await import("node:fs");
    writeFileSync(file, parts[0]);
  } else {
    const page = await context.newPage();
    const images = parts.map((part) => `<img src="data:image/png;base64,${part.toString("base64")}">`).join("");
    await page.setContent(`<body style="margin:0;background:#11161d"><div id="row" style="display:inline-flex;align-items:flex-start;gap:24px;padding:0">${images}</div></body>`);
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
    await save(context, "table", [
      await shot(
        page,
        [
          { n: 1, box: await box(page, ".table-back-links"), side: "bottom" },
          { n: 2, box: { x: 50, y: VIEWPORT.height / 2, width: 1, height: 1 }, side: "on" },
          { n: 3, box: { x: map.x + map.width * 0.03, y: map.y + map.height * 0.6, width: 1, height: 1 }, side: "on" },
          { n: 4, box: await object(page, seed.token), side: "left", gap: 16 },
          { n: 5, box: await object(page, seed.note), side: "top", along: 0.2 },
          { n: 6, box: await object(page, seed.pin), side: "right" },
          { n: 7, box: await object(page, seed.fire), side: "left", gap: 4 },
          { n: 8, box: await object(page, seed.path), side: "left", along: 0.95, gap: 4 },
          { n: 9, box: await object(page, seed.die), side: "bottom", gap: 4 },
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
    await save(context, "bar", [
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
    const tableMenu = await emptyMenu.boundingBox();
    if (!tableMenu) throw new Error("the table's context menu has no box");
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
    const dieMenu = await (await contextMenu(page, { x: die.x + die.width / 2, y: die.y + die.height / 2 })).boundingBox();
    if (!dieMenu) throw new Error("the die's context menu has no box");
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
    await save(context, "context-menus", [first, second]);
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
    await save(context, "inspector", [left, right, third]);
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
    await page.waitForTimeout(600);
    const looks = await shot(
      page,
      [await text(6, "Colour", "left"), await text(7, "Token frame"), await text(8, "Cursor"), await text(9, "Ping"), await text(10, "Movement trail")],
      [await area()],
    );
    await page.getByRole("tab", { name: "Table" }).click();
    await page.waitForTimeout(400);
    await dialog.getByLabel("Show a pattern").check();
    await page.waitForTimeout(1200);
    // The tab scrolls: just far enough that the effect's field shows.
    await dialog
      .getByText("Effect", { exact: true })
      .locator("visible=true")
      .first()
      .evaluate((label) => {
        let scroller = label.parentElement;
        while (scroller && scroller.scrollHeight <= scroller.clientHeight) scroller = scroller.parentElement;
        if (!scroller) return;
        const below = label.getBoundingClientRect().bottom + 16 - scroller.getBoundingClientRect().bottom;
        if (below > 0) scroller.scrollTop += below;
      });
    await page.waitForTimeout(300);
    const table = await shot(page, [await text(11, "Table cloth"), await text(12, "Pattern"), await text(13, "Animated effect")], [await area()]);
    await save(context, "settings", [dice, looks, table]);
    await calm(page);
  }

  // --- the pickers -------------------------------------------------------------------------------
  {
    await page.click(".table-hud__add");
    await page.getByRole("menuitem", { name: "Tokens" }).click();
    const drawer = page.locator(".table-token-picker:not(.table-prop-picker)").first();
    await drawer.waitFor({ timeout: TIMEOUT_MS });
    await page.waitForTimeout(900);
    const picker = await drawer.boundingBox();
    if (!picker) throw new Error("the token picker has no box");
    const inPicker = async (/** @type {number} */ n, /** @type {string} */ selector, /** @type {Badge["side"]} */ side = "right") => /** @type {Badge} */ ({ n, box: await box(page, `.table-token-picker:not(.table-prop-picker) ${selector}`), side, gap: 6 });
    const tokens = await shot(
      page,
      [await inPicker(1, ".table-token-picker__filter"), await inPicker(2, ".table-token-picker__group", "right"), { ...(await inPicker(3, ".table-token-picker__row:last-child .table-picker-badges", "bottom")), along: 0.3 }],
      [{ ...picker, height: Math.min(picker.height, 420) }],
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
    const objects = await shot(page, [{ n: 5, box: await named(page, "button", /Candle/), side: "on" }], [{ ...props, height: Math.min(props.height, 240) }]);
    await save(context, "pickers", [tokens, markers, objects]);
    await calm(page);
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
    await page.waitForTimeout(1400);
    const logBox = await box(page, ".table-dice-log");
    const first = await box(page, ".table-dice-log__list > *");
    const die = await object(page, seed.die);
    await save(context, "dice", [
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
    await save(context, "add-menu", [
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
    const token = await box(system, '[data-object-id] .table-token, [data-object-id]');
    await save(context, "system", [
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
} finally {
  await browser.close();
}
if (watched.errors.length) log(`console errors:\n${watched.errors.join("\n")}`);
