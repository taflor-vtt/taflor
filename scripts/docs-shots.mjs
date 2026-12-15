// The screenshots of the user guide (docs/using/img/). scripts/docs-shots.sh starts a seeded
// standalone instance (scripts/docs_shots_seed.py) and runs this:
//
//   node scripts/docs-shots.mjs --base http://127.0.0.1:8000 --seed seed.json --out docs/using/img [name ...]
//
// The game master and the players open the table on the sea cave in headless Chromium (English,
// 1440 × 900 at 1:1, a phone at 390 × 844 at 2:1) and the script writes each picture under the name
// the pages use. Pictures of the whole window keep its size, and the others are cut around what
// they show with the same margin. Panels, dialogs and menus lie on a dark ground there, as in
// scripts/docs-ui-map.mjs, and a crop of the table cuts no object. The pages around the table are
// shown whole, 900 px wide. Names given after the options make only those pictures. The pictures
// run in order, and the later ones change the table (fog, rolls, a combat), so each one sets up
// what it needs itself.
import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

import { findChromium, launchBrowser, TIMEOUT_MS, waitConnected, watchConsole } from "../testkit/src/browser.js";

const { values: args, positionals: only } = parseArgs({
  allowPositionals: true,
  options: {
    base: { type: "string" },
    seed: { type: "string" },
    out: { type: "string" },
  },
});
if (!args.base || !args.seed || !args.out) throw new Error("usage: docs-shots.mjs --base URL --seed FILE --out FOLDER [name ...]");
const base = args.base.replace(/\/$/, "");
const seed = JSON.parse(readFileSync(args.seed, "utf8"));
mkdirSync(args.out, { recursive: true });

const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const DEMO = path.join(ROOT, "website", "demo", "img");
const DESKTOP = { width: 1440, height: 900 };
/** A window tall enough for the whole settings dialog (see `unclip`). */
const TALL = { width: 1440, height: 1200 };
const PHONE = { width: 390, height: 844 };
/** The pages around the table are shown whole, at this width. */
const PAGE = { width: 900, height: 600 };
/** The room around what a cut picture shows, CSS px. */
const MARGIN = 24;
/** The dark ground around panels and dialogs, as in scripts/docs-ui-map.mjs. */
const GROUND = "#11161d";
/** The corner radius of the holes in the ground that show the table. */
const WINDOW_RADIUS = 10;

/** @typedef {import("playwright-core").Page} Page */
/** @typedef {{x: number, y: number, width: number, height: number}} Box */
/** @typedef {Box & {radius?: number}} Hole */

/** @param {string} text */
const log = (text) => console.log(`docs-shots: ${text}`);

const browser = await launchBrowser({ browser: "chromium" });
// The pages around the table go through Chromium's software compositor: with SwiftShader, which
// the table needs for its dice, a window as tall as the game page shows lighter bands on its cards.
const { chromium } = await import(pathToFileURL(path.join(ROOT, "testkit", "node_modules", "playwright-core", "index.mjs")).href);
const pagesBrowser = await chromium.launch({ executablePath: findChromium(), headless: true, args: ["--disable-gpu"] });
/** @type {string[]} */
const consoleErrors = [];

/**
 * A page of `who` (a key of the seed's logins) on `where`, logged in through the login form, in a
 * context of its own. On the table it waits for the connection, the pictures and the fonts.
 * @param {string} who
 * @param {string} where
 * @param {{viewport?: {width: number, height: number}, scale?: number}} [options]
 */
async function open(who, where, { viewport = DESKTOP, scale = 1 } = {}) {
  const context = await (where === seed.table ? browser : pagesBrowser).newContext({ viewport, deviceScaleFactor: scale, locale: "en-GB", reducedMotion: "no-preference" });
  const watched = watchConsole(context, { label: () => who });
  const page = await context.newPage();
  page.once("close", () => consoleErrors.push(...watched.errors));
  const login = seed.logins[who];
  await page.goto(`${base}${seed.login}?next=${encodeURIComponent(where)}`);
  await page.fill("input[name=username]", login.username);
  await page.fill("input[name=password]", login.password);
  await Promise.all([page.waitForURL(base + where, { timeout: TIMEOUT_MS }), page.press("input[name=password]", "Enter")]);
  if (where === seed.table) await waitConnected(page);
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(where === seed.table ? 1500 : 300);
  return page;
}

/**
 * Lets the settings dialog grow with its tab: it stops at 820 px and scrolls, and the pictures
 * show a tab whole.
 * @param {Page} page
 */
async function unclip(page) {
  await page.addStyleTag({ content: ".table-settings__dialog { max-height: none !important; }" });
}

/**
 * A page of a visitor who isn't logged in, on `where`.
 * @param {string} where
 */
async function visit(where) {
  const context = await pagesBrowser.newContext({ viewport: PAGE, locale: "en-GB" });
  const watched = watchConsole(context, { label: () => "visitor" });
  const page = await context.newPage();
  page.once("close", () => consoleErrors.push(...watched.errors));
  await page.goto(base + where);
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready);
  // Without the focus ring of a field that takes the focus on load.
  await page.evaluate(() => /** @type {HTMLElement | null} */ (document.activeElement)?.blur());
  await page.waitForTimeout(300);
  return page;
}

/** @param {Page} page */
async function close(page) {
  await page.context().close();
}

/**
 * The mouse off everything, where it hovers nothing: the empty strip at the top of the window.
 * @param {Page} page
 */
async function park(page) {
  const { width } = page.viewportSize() ?? DESKTOP;
  await page.mouse.move(width / 2, 2);
  await page.waitForTimeout(300);
}

/**
 * Closes whatever is open: menus, dialogs, the selection.
 * @param {Page} page
 */
async function calm(page) {
  for (let i = 0; i < 3; i += 1) await page.keyboard.press("Escape");
  await park(page);
  await page.waitForTimeout(300);
}

/**
 * The box of the first visible element `selector` finds.
 * @param {Page} page
 * @param {string} selector
 * @returns {Promise<Box>}
 */
async function box(page, selector) {
  const found = await page.locator(selector).locator("visible=true").first().boundingBox({ timeout: TIMEOUT_MS });
  if (!found) throw new Error(`${selector} has no box`);
  return found;
}

/** @param {Page} page @param {string} id  the box of a table object */
const object = (page, id) => box(page, `[data-object-id="${id}"]`);

/** @param {Box} b */
const centre = (b) => ({ x: b.x + b.width / 2, y: b.y + b.height / 2 });

/** @param {Box} b @param {number} by  `b` grown by `by` on every side */
const grow = (b, by) => ({ x: b.x - by, y: b.y - by, width: b.width + 2 * by, height: b.height + 2 * by });

/** @param {...Box} boxes  their union */
function union(...boxes) {
  const left = Math.min(...boxes.map((b) => b.x));
  const top = Math.min(...boxes.map((b) => b.y));
  const right = Math.max(...boxes.map((b) => b.x + b.width));
  const bottom = Math.max(...boxes.map((b) => b.y + b.height));
  return { x: left, y: top, width: right - left, height: bottom - top };
}

/**
 * Writes the picture `name`: the whole window, or with `around` the union of those boxes and
 * `margin` around it, inside the window.
 * @param {Page} page
 * @param {string} name
 * @param {Box[]} [around]
 * @param {number} [margin]
 */
async function shoot(page, name, around = [], margin = MARGIN) {
  const view = page.viewportSize() ?? DESKTOP;
  let clip;
  if (around.length) {
    const all = union(...around);
    const left = Math.max(0, Math.floor(all.x - margin));
    const top = Math.max(0, Math.floor(all.y - margin));
    const right = Math.min(view.width, Math.ceil(all.x + all.width + margin));
    const bottom = Math.min(view.height, Math.ceil(all.y + all.height + margin));
    clip = { x: left, y: top, width: right - left, height: bottom - top };
  }
  const file = path.join(args.out, name);
  writeFileSync(file, await page.screenshot({ clip, animations: "disabled", caret: "hide" }));
  log(`wrote ${file}`);
}

/**
 * The box of the first visible element `selector` finds, with its corner radius.
 * @param {Page} page
 * @param {string} selector
 * @returns {Promise<Hole>}
 */
async function panel(page, selector) {
  const element = page.locator(selector).locator("visible=true").first();
  const found = await box(page, selector);
  const radius = await element.evaluate((node) => parseFloat(getComputedStyle(node).borderTopLeftRadius) || 0);
  return { ...found, radius };
}

/**
 * Writes the picture `name` of the boxes `shown` on the dark ground: it covers the page but for a
 * hole with rounded corners for each box, so that nothing cut off shows around them. Unless
 * `table` keeps it, the table empties first: its objects but those in `keep`, the 3D dice, the
 * links at its top left and the cloth go, so that nothing shows through a panel's translucent
 * background and the table is the colour of the ground.
 * @param {Page} page
 * @param {string} name
 * @param {Hole[]} shown
 * @param {{table?: boolean, keep?: string[]}} [options]
 */
async function shootOnGround(page, name, shown, { table = false, keep = [] } = {}) {
  if (!table) {
    const kept = keep.map((id) => `:not([data-object-id="${id}"])`).join("");
    await page.addStyleTag({
      content: `[data-object-id]${kept}, .table-props, .table-back-links, .table-back-link, .table-dots, .table-cloth, .table-cloth-pattern { visibility: hidden !important; }
        .table-viewport { background: ${GROUND} !important; }`,
    });
    await page.waitForTimeout(300);
  }
  await page.evaluate(
    ({ shown, ground }) => {
      const ns = "http://www.w3.org/2000/svg";
      const make = (/** @type {string} */ tag, /** @type {Record<string, string | number>} */ attributes) => {
        const element = document.createElementNS(ns, tag);
        for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, String(value));
        return element;
      };
      const svg = make("svg", { width: innerWidth, height: innerHeight });
      svg.id = "docs-shots-ground";
      svg.style.cssText = "position:fixed;inset:0;z-index:2147483646;pointer-events:none";
      // A mask, not holes cut into one path: boxes that overlap stay open.
      const mask = make("mask", { id: "docs-shots-holes", maskUnits: "userSpaceOnUse" });
      mask.append(make("rect", { x: 0, y: 0, width: innerWidth, height: innerHeight, fill: "white" }));
      for (const { x, y, width, height, radius = 0 } of shown) {
        const r = Math.min(radius, width / 2, height / 2);
        mask.append(make("rect", { x, y, width, height, rx: r, ry: r, fill: "black" }));
      }
      const defs = make("defs", {});
      defs.append(mask);
      svg.append(defs, make("rect", { x: 0, y: 0, width: innerWidth, height: innerHeight, fill: ground, mask: "url(#docs-shots-holes)" }));
      document.body.append(svg);
    },
    { shown, ground: GROUND },
  );
  await shoot(page, name, shown);
  await page.evaluate(() => document.getElementById("docs-shots-ground")?.remove());
}

/**
 * The boxes of the objects on the table by id, each with everything the object draws (name,
 * badges, a line's label).
 * @param {Page} page
 * @returns {Promise<Record<string, Box>>}
 */
async function drawnBoxes(page) {
  return page.evaluate(() => {
    /** @type {Record<string, {x: number, y: number, width: number, height: number}>} */
    const found = {};
    for (const element of document.querySelectorAll("[data-object-id]")) {
      if (!(element instanceof HTMLElement)) continue;
      let left = Infinity;
      let top = Infinity;
      let right = -Infinity;
      let bottom = -Infinity;
      for (const part of [element, ...element.querySelectorAll("*")]) {
        const rect = part.getBoundingClientRect();
        const style = getComputedStyle(part);
        if (!rect.width || !rect.height || style.display === "none" || style.visibility === "hidden") continue;
        left = Math.min(left, rect.left);
        top = Math.min(top, rect.top);
        right = Math.max(right, rect.right);
        bottom = Math.max(bottom, rect.bottom);
      }
      if (left < right) found[element.dataset.objectId ?? ""] = { x: left, y: top, width: right - left, height: bottom - top };
    }
    return found;
  });
}

/**
 * The box of the selected token `id`: what it draws and the buttons beside it.
 * @param {Page} page
 * @param {string} id
 * @returns {Promise<Box>}
 */
async function selectedToken(page, id) {
  const buttons = await page.evaluate(() =>
    [...document.querySelectorAll(".table-token-transform-toggle, .table-token-portrait-action")]
      .map((element) => element.getBoundingClientRect())
      .filter((rect) => rect.width && rect.height)
      .map(({ x, y, width, height }) => ({ x, y, width, height })),
  );
  return union((await drawnBoxes(page))[id], ...buttons);
}

/**
 * `region` grown until no object on the table crosses its edge: each one it touches lies inside
 * whole, with everything the object draws, and 8 px of room. The battlemap and the pictures don't
 * count.
 * @param {Page} page
 * @param {Box} region
 * @returns {Promise<Box>}
 */
async function uncut(page, region) {
  const skip = [seed.battlemap, ...seed.pictures];
  const boxes = Object.entries(await drawnBoxes(page))
    .filter(([id]) => !skip.includes(id))
    .map(([, b]) => grow(b, 8));
  const touches = (/** @type {Box} */ a, /** @type {Box} */ b) =>
    a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  const holds = (/** @type {Box} */ a, /** @type {Box} */ b) =>
    b.x >= a.x && b.y >= a.y && b.x + b.width <= a.x + a.width && b.y + b.height <= a.y + a.height;
  let grown = region;
  for (let changed = true; changed; ) {
    changed = false;
    for (const b of boxes) {
      if (touches(grown, b) && !holds(grown, b)) {
        grown = union(grown, b);
        changed = true;
      }
    }
  }
  return grown;
}

/**
 * Takes the focus off whatever has it: a button the focus went back to shows as highlighted.
 * @param {Page} page
 */
async function blur(page) {
  await page.evaluate(() => /** @type {HTMLElement | null} */ (document.activeElement)?.blur());
}

/**
 * Moves the view by `dx`, `dy` screen pixels, as a drag with the middle button does.
 * @param {Page} page
 * @param {number} dx
 * @param {number} dy
 */
async function pan(page, dx, dy) {
  const { width, height } = page.viewportSize() ?? DESKTOP;
  const from = { x: width / 2, y: height / 2 };
  await page.mouse.move(from.x, from.y);
  await page.mouse.down({ button: "middle" });
  for (let step = 1; step <= 10; step += 1) {
    await page.mouse.move(from.x + (dx * step) / 10, from.y + (dy * step) / 10);
  }
  await page.mouse.up({ button: "middle" });
  await page.waitForTimeout(500);
}

/**
 * Writes the picture `name` of the whole page, as long as it is.
 * @param {Page} page
 * @param {string} name
 */
async function shootPage(page, name) {
  // A window as tall as the page: Chromium's full-page screenshots draw the cards' blurred
  // backgrounds in pieces.
  const view = page.viewportSize() ?? PAGE;
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  if (height > view.height) {
    await page.setViewportSize({ width: view.width, height });
    await page.waitForTimeout(600);
  }
  await shoot(page, name);
}

let fought = false;

/**
 * The combat and the rolls on the sheets (scripts/docs_shots_rolls.py), once: from here on the
 * game master's table shows the combat tracker.
 */
function fight() {
  if (fought) return;
  const python = process.env.DOCS_SHOTS_PYTHON;
  if (!python) throw new Error("DOCS_SHOTS_PYTHON is not set: run scripts/docs-shots.sh");
  execFileSync(python, [path.join(ROOT, "scripts", "docs_shots_rolls.py")], { cwd: path.join(ROOT, "server"), stdio: "inherit" });
  fought = true;
}

/**
 * Ends the combat if one runs.
 * @param {Page} page
 */
async function endCombat(page) {
  if (!(await page.locator(".table-combat:visible").count())) return;
  await page.locator(".table-combat").getByRole("button", { name: /end/i }).click();
  await page.waitForTimeout(800);
}

/**
 * Opens the Add menu and returns it.
 * @param {Page} page
 */
async function addMenu(page) {
  await page.click(".table-hud__add");
  const menu = page.locator("#table-add-menu");
  await menu.waitFor({ timeout: TIMEOUT_MS });
  await page.waitForTimeout(400);
  return menu;
}

/**
 * The pictures in the order they are made: name and how.
 * @type {[string, () => Promise<void>][]}
 */
const SHOTS = [
  // The pages around the table first: a visit to the table changes when the game was played.
  [
    "games-your-games.webp",
    async () => {
      const page = await open("gm", seed.home, { viewport: PAGE });
      await park(page);
      await shootPage(page, "games-your-games.webp");
      await close(page);
    },
  ],
  [
    "games-cover-dialog.webp",
    async () => {
      const page = await open("gm", seed.home, { viewport: PAGE });
      await page.getByRole("button", { name: /cover/i }).first().click();
      await page.getByRole("dialog").first().waitFor({ timeout: TIMEOUT_MS });
      await park(page);
      await page.waitForTimeout(800);
      await shoot(page, "games-cover-dialog.webp");
      await close(page);
    },
  ],
  [
    "games-game-page.webp",
    async () => {
      const page = await open("gm", seed.game, { viewport: PAGE });
      await park(page);
      await shootPage(page, "games-game-page.webp");
      await close(page);
    },
  ],
  [
    "joining-invite.webp",
    async () => {
      const page = await visit(seed.invite);
      await shootPage(page, "joining-invite.webp");
      await close(page);
    },
  ],
  [
    "joining-game-login.webp",
    async () => {
      const page = await visit(seed.game_login);
      await shootPage(page, "joining-game-login.webp");
      await close(page);
    },
  ],
  [
    "table-overview.png",
    async () => {
      const page = await open("gm", seed.table);
      await park(page);
      await shoot(page, "table-overview.png");
      await close(page);
    },
  ],
  [
    "table-add-menu.png",
    async () => {
      const page = await open("gm", seed.table);
      await addMenu(page);
      await park(page);
      await shootOnGround(page, "table-add-menu.png", [await panel(page, "#table-add-menu"), await panel(page, ".table-hud__bar")]);
      await close(page);
    },
  ],
  [
    "table-context-menu.png",
    async () => {
      const page = await open("gm", seed.table);
      // One step closer in, so that the token is a little larger.
      const near = await object(page, seed.wrecker);
      await page.mouse.move(centre(near).x, centre(near).y);
      await page.mouse.wheel(0, -200);
      await page.waitForTimeout(1000);
      const token = await object(page, seed.wrecker);
      await page.mouse.click(token.x + token.width * 0.2, centre(token).y, { button: "right" });
      const menu = page.locator(".table-context-menu, [role=menu]:visible").first();
      await menu.waitFor({ timeout: TIMEOUT_MS });
      // The menu opens with its first entry focused and under the pointer: neither shows.
      await blur(page);
      await page.mouse.move(4, DESKTOP.height / 2);
      await page.waitForTimeout(400);
      // The wrecker alone on the table, with its name, and the menu.
      const menuBox = await menu.boundingBox();
      if (!menuBox) throw new Error("the context menu has no box");
      const radius = await menu.evaluate((node) => parseFloat(getComputedStyle(node).borderTopLeftRadius) || 0);
      const selected = await selectedToken(page, seed.wrecker);
      await shootOnGround(page, "table-context-menu.png", [{ ...menuBox, radius }, grow(selected, 16)], { keep: [seed.wrecker] });
      await close(page);
    },
  ],
  [
    "table-inspector.png",
    async () => {
      const page = await open("gm", seed.table);
      const token = await object(page, seed.wrecker);
      await page.mouse.click(centre(token).x, centre(token).y);
      await page.locator(".table-inspector").first().waitFor({ timeout: TIMEOUT_MS });
      // The wrecker alone on the table, with its buttons, moved up to the inspector.
      const inspector = await panel(page, ".table-inspector");
      const before = await selectedToken(page, seed.wrecker);
      await pan(page, inspector.x - 120 - (before.x + before.width), 0);
      await park(page);
      await page.waitForTimeout(600);
      const selected = await selectedToken(page, seed.wrecker);
      await shootOnGround(page, "table-inspector.png", [await panel(page, ".table-inspector"), grow(selected, 16)], { keep: [seed.wrecker] });
      await close(page);
    },
  ],
  [
    "table-settings.png",
    async () => {
      const page = await open("gm", seed.table, { viewport: TALL });
      await page.click(".table-hud__settings");
      await page.locator("#table-settings").waitFor({ timeout: TIMEOUT_MS });
      await page.getByRole("tab", { name: "Table" }).click();
      await unclip(page);
      await park(page);
      await page.waitForTimeout(600);
      await shootOnGround(page, "table-settings.png", [await panel(page, ".table-settings__dialog")]);
      await close(page);
    },
  ],
  [
    "dice-settings.png",
    async () => {
      const page = await open("gm", seed.table, { viewport: TALL });
      await page.click(".table-hud__settings");
      await page.locator("#table-settings").waitFor({ timeout: TIMEOUT_MS });
      await page.getByRole("tab", { name: "Dice" }).click();
      await unclip(page);
      await park(page);
      await page.waitForTimeout(1200);
      await shootOnGround(page, "dice-settings.png", [await panel(page, ".table-settings__dialog")]);
      await close(page);
    },
  ],
  [
    "dice-bag.png",
    async () => {
      const page = await open("gm", seed.table);
      await addMenu(page);
      await page.getByRole("menuitem", { name: "Dice" }).click();
      await park(page);
      await page.waitForTimeout(1500);
      // The focus goes back to Add when the menu closes. Add stays marked while the bag is open
      // (DiceBag), as it is while the Add menu is.
      await blur(page);
      await page.waitForTimeout(300);
      await shootOnGround(page, "dice-bag.png", [await panel(page, "#table-dice-bag"), await panel(page, ".table-hud__bar")]);
      await close(page);
    },
  ],
  [
    "tokens-picker.png",
    async () => {
      // The drawer reaches from the top to the bottom of the window: in a lower one it ends below
      // the list.
      const page = await open("gm", seed.table, { viewport: { width: 1440, height: 700 } });
      await addMenu(page);
      await page.getByRole("menuitem", { name: "Tokens" }).click();
      const picker = ".table-token-picker:not(.table-prop-picker)";
      await page.locator(picker).first().waitFor({ timeout: TIMEOUT_MS });
      await blur(page);
      await park(page);
      await page.waitForTimeout(900);
      await shootOnGround(page, "tokens-picker.png", [await panel(page, picker)]);
      await close(page);
    },
  ],
  [
    "measuring-markers.png",
    async () => {
      const page = await open("gm", seed.table);
      await addMenu(page);
      await page.getByRole("menuitem", { name: "Marker…" }).click();
      await page.getByRole("button", { name: "Position" }).click();
      await park(page);
      await page.waitForTimeout(900);
      await shootOnGround(page, "measuring-markers.png", [await panel(page, ".table-marker-picker__dialog")]);
      await close(page);
    },
  ],
  [
    "images-library.png",
    async () => {
      // The dialog is four fifths of the window high, and three NPCs fill one row.
      const page = await open("gm", seed.table, { viewport: { width: 1440, height: 480 } });
      await addMenu(page);
      await page.getByRole("menuitem", { name: "From the library" }).click();
      await page.locator(".table-library-picker__dialog").waitFor({ timeout: TIMEOUT_MS });
      await park(page);
      await page.waitForTimeout(1200);
      await blur(page);
      await shootOnGround(page, "images-library.png", [await panel(page, ".table-library-picker__dialog")]);
      await close(page);
    },
  ],
  [
    "images-upload.png",
    async () => {
      const page = await open("gm", seed.table);
      await addMenu(page);
      const [chooser] = await Promise.all([
        page.waitForEvent("filechooser", { timeout: TIMEOUT_MS }),
        page.getByRole("menuitem", { name: "Image, audio or video…" }).click(),
      ]);
      await chooser.setFiles(path.join(DEMO, "false-light.webp"));
      const dialog = page.locator(".table-file-dialog__box:visible").first();
      await dialog.waitFor({ timeout: TIMEOUT_MS });
      await dialog.locator("input[type=text], input:not([type])").first().evaluate((input) => input.blur());
      await park(page);
      await page.waitForTimeout(900);
      await shootOnGround(page, "images-upload.png", [await panel(page, ".table-file-dialog__box")]);
      await close(page);
    },
  ],
  [
    "moving-saved-views.png",
    async () => {
      const page = await open("gm", seed.table);
      await page.click(".table-hud__views");
      await page.locator(".table-views").first().waitFor({ timeout: TIMEOUT_MS });
      await park(page);
      await page.waitForTimeout(600);
      await shootOnGround(page, "moving-saved-views.png", [await panel(page, ".table-views"), await panel(page, ".table-hud__bar")]);
      await close(page);
    },
  ],
  [
    "notes-note.png",
    async () => {
      const page = await open("gm", seed.table);
      await pan(page, 640, 150);
      const note = await object(page, seed.note);
      await page.mouse.click(note.x + note.width * 0.8, note.y + note.height * 0.85);
      await page.locator(".table-inspector").first().waitFor({ timeout: TIMEOUT_MS });
      await park(page);
      await page.waitForTimeout(600);
      // The note with its selection frame and handles (the rotation handle stands well above the
      // note), alone on the table, and the inspector beside it.
      const handles = await page.evaluate(() =>
        [...document.querySelectorAll(".table-selection, .table-handle")]
          .map((element) => element.getBoundingClientRect())
          .filter((rect) => rect.width && rect.height)
          .map(({ x, y, width, height }) => ({ x, y, width, height })),
      );
      const around = grow(union(note, ...handles), 24);
      await shootOnGround(page, "notes-note.png", [around, await panel(page, ".table-inspector")], { keep: [seed.note] });
      await close(page);
    },
  ],
  [
    "notes-gminfo-card.png",
    async () => {
      const page = await open("gm", seed.table);
      await pan(page, 0, -260);
      const pin = await object(page, seed.gminfo);
      await page.mouse.click(centre(pin).x, centre(pin).y);
      await page.locator(".table-gminfo-card").first().waitFor({ timeout: TIMEOUT_MS });
      await park(page);
      await page.waitForTimeout(600);
      await shoot(page, "notes-gminfo-card.png", [await box(page, ".table-gminfo-card"), grow(pin, 8)]);
      await close(page);
    },
  ],
  [
    "measuring-path-bar.png",
    async () => {
      const page = await open("gm", seed.table);
      const route = await object(page, seed.path);
      await page.mouse.click(route.x + route.width * seed.path_point[0], route.y + route.height * seed.path_point[1]);
      await page.locator(".table-path-bar").first().waitFor({ timeout: TIMEOUT_MS });
      await park(page);
      await page.waitForTimeout(600);
      // The path in a window of the table, with the tokens and the ruler near its end. The bar
      // floats just below the path, and the window ends above it.
      const bar = await panel(page, ".table-path-bar");
      const around = await uncut(page, grow(route, 30));
      around.height = Math.min(around.y + around.height, bar.y - 6) - around.y;
      await shootOnGround(page, "measuring-path-bar.png", [{ ...around, radius: WINDOW_RADIUS }, bar], { table: true });
      await close(page);
    },
  ],
  [
    "measuring-ruler.png",
    async () => {
      const page = await open("gm", seed.table);
      // On the open sea south of the boat, four cells right and three down: five cells, 7.5 m. The
      // view moves up first, so that the bar stays clear of it.
      await pan(page, 0, -150);
      const map = await object(page, seed.battlemap);
      const cell = map.width / 20;
      const at = (/** @type {number} */ column, /** @type {number} */ row) => ({ x: map.x + column * cell, y: map.y + row * cell });
      const from = at(15.5, 10.5);
      const to = at(19.5, 13.5);
      await page.keyboard.press("m");
      await page.mouse.move(from.x, from.y);
      await page.mouse.down();
      for (let step = 1; step <= 12; step += 1) {
        await page.mouse.move(from.x + ((to.x - from.x) * step) / 12, from.y + ((to.y - from.y) * step) / 12);
        await page.waitForTimeout(30);
      }
      await page.waitForTimeout(500);
      const around = await uncut(page, grow(union(grow({ ...from, width: 0, height: 0 }, 40), grow({ ...to, width: 0, height: 0 }, 70)), MARGIN));
      await shoot(page, "measuring-ruler.png", [around], 0);
      await page.mouse.up();
      await close(page);
    },
  ],
  [
    "characters-sheet.png",
    async () => {
      const page = await open("mira", seed.table);
      await page.click(".table-character-badge");
      await page.locator(".table-character-panel iframe").first().waitFor({ timeout: TIMEOUT_MS });
      await page.waitForLoadState("networkidle");
      await park(page);
      await page.waitForTimeout(1200);
      await shoot(page, "characters-sheet.png");
      await close(page);
    },
  ],
  [
    "characters-list.png",
    async () => {
      const page = await open("gm", seed.characters, { viewport: PAGE });
      await park(page);
      await shootPage(page, "characters-list.png");
      await close(page);
    },
  ],
  [
    "phone-table.png",
    async () => {
      const page = await open("mira", seed.table, { viewport: PHONE, scale: 2 });
      // The phone shows the middle of the start view. The wrecker and the heroes, with their
      // names, move into it, a little smaller: a wheel's step of `delta` zooms by e^(-delta·0.0018).
      const party = async () => union(...(await Promise.all([seed.wrecker, ...seed.heroes].map((id) => object(page, id)))));
      let span = grow(await party(), 40);
      const fit = Math.min(1, (PHONE.width - 32) / span.width);
      if (fit < 1) {
        await page.mouse.move(centre(span).x, centre(span).y);
        await page.mouse.wheel(0, Math.log(fit) / -0.0018);
        await page.waitForTimeout(800);
      }
      span = grow(await party(), 40);
      await pan(page, PHONE.width / 2 - centre(span).x, 0);
      await park(page);
      await shoot(page, "phone-table.png");
      await close(page);
    },
  ],
  [
    "combat-tracker.png",
    async () => {
      fight();
      const page = await open("gm", seed.table);
      await page.locator(".table-combat:visible").first().waitFor({ timeout: TIMEOUT_MS });
      await calm(page);
      await page.waitForTimeout(1000);
      const tracker = await box(page, ".table-combat");
      await shoot(page, "combat-tracker.png", [{ ...tracker, height: tracker.height + 200 }]);
      await close(page);
    },
  ],
  [
    "dice-log.png",
    async () => {
      fight();
      const page = await open("gm", seed.table);
      await page.click(".table-hud__dice-log");
      await page.locator(".table-dice-log").first().waitFor({ timeout: TIMEOUT_MS });
      await park(page);
      await page.waitForTimeout(800);
      await shootOnGround(page, "dice-log.png", [await panel(page, ".table-dice-log"), await panel(page, ".table-hud__bar")]);
      await close(page);
    },
  ],
  [
    "battlemaps-panel.png",
    async () => {
      const page = await open("gm", seed.table);
      await endCombat(page);
      const map = await object(page, seed.battlemap);
      await page.mouse.click(map.x + map.width * 0.3, map.y + map.height * 0.45);
      const mapPanel = page.locator(".table-map-panel").first();
      await mapPanel.waitFor({ timeout: TIMEOUT_MS });
      const fog = mapPanel.getByLabel("Fog of war");
      if (!(await fog.isChecked())) await fog.check();
      await park(page);
      await page.waitForTimeout(1500);
      await shootOnGround(page, "battlemaps-panel.png", [await panel(page, ".table-map-panel")]);
      await close(page);
    },
  ],
  [
    "fog-gm.png",
    async () => {
      const page = await open("gm", seed.table);
      await park(page);
      await shoot(page, "fog-gm.png");
      await close(page);
    },
  ],
  [
    "fog-player.png",
    async () => {
      const page = await open("mira", seed.table);
      await park(page);
      await shoot(page, "fog-player.png");
      await close(page);
    },
  ],
];

const wanted = new Set(only.map((name) => name.replace(/\.(png|webp)$/, "")));
const unknown = [...wanted].filter((name) => !SHOTS.some(([file]) => file.replace(/\.(png|webp)$/, "") === name));
if (unknown.length) throw new Error(`no such pictures: ${unknown.join(", ")}`);
try {
  for (const [file, make] of SHOTS) {
    if (wanted.size && !wanted.has(file.replace(/\.(png|webp)$/, ""))) continue;
    await make();
  }
} finally {
  await browser.close();
  await pagesBrowser.close();
}
if (consoleErrors.length) log(`console errors:\n${consoleErrors.join("\n")}`);
