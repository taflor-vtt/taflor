// The browser smoke (SPEC §13.4, G9): a running standalone instance in a real browser, with a game
// master, a player and a viewer at one table. scripts/browser-smoke.sh starts the instance, seeds
// it (scripts/browser_smoke_seed.py) and runs this:
//
//   node scripts/browser-smoke.mjs --base http://127.0.0.1:8000 --seed seed.json [--browser firefox]
//
// The GM adds a note through the context menu, writes in it, drags it and hides it from the
// players. The player and the viewer see it come, move and go, and the viewer can't change it.
// The player's connection drops while the GM changes the note and comes back with the change. A page whose JavaScript speaks an older protocol reloads
// once and connects. Markers and a prop, on a second table, draw no box; a note on its map layer
// lies in a battlemap's halo. A plugin's overlay on a battlemap shows its <img> sharply at the
// largest zoom, and its points can be clicked, by a player only where the fog is explored. What a
// plugin writes in the GM's browser (ctx.table, ctx.objects) reaches the player's, a hidden note never. No page logs an error. Each step prints one line; the first failure
// ends the run with exit code 1. A step that loads pages runs again when a network change on the
// host broke a load (testkit's retryOnNetworkChange), each time in a fresh browser context.
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";

import {
  launchBrowser,
  objectCentre,
  objectElement,
  objectIds,
  objectPosition,
  retryOnNetworkChange,
  TIMEOUT_MS,
  waitConnected,
  waitForNewObject,
  waitForObject,
  watchConsole,
} from "../testkit/src/browser.js";

const { values: args } = parseArgs({
  options: {
    base: { type: "string" },
    seed: { type: "string" },
    browser: { type: "string", default: "chromium" },
  },
});
if (!args.base || !args.seed) throw new Error("usage: smoke.mjs --base URL --seed FILE [--browser chromium|firefox]");
const base = args.base.replace(/\/$/, "");
/** @type {{table: string, login: string, logins: Record<"gm" | "player" | "viewer", {username: string, password: string}>, boxless_table: string, boxless: {id: string, style: string | null}[], map_note: string, overlay_table: string, overlay_map: string}} */
const seed = JSON.parse(readFileSync(args.seed, "utf8"));
const tableUrl = base + seed.table;

/** What the GM writes in the note. */
const NOTE_TEXT = "Smoke test note";
/**
 * Console errors that aren't the table's; anything else fails the smoke. A network change on the
 * host fails the loads in flight (testkit's NETWORK_CHANGED), such as a picture after the page
 * connected.
 */
const ALLOWED = [/: console error: Failed to load resource: net::ERR_NETWORK_CHANGED$/];

/** @param {string} text */
const log = (text) => console.log(`smoke: ${text}`);
/**
 * @param {boolean} condition
 * @param {string} message
 */
function check(condition, message) {
  if (!condition) throw new Error(message);
}

/**
 * With a folder (BROWSER_SMOKE_ARTIFACTS), a screenshot of every open page into it, for a failure.
 * @param {string | undefined} folder
 */
async function screenshots(folder) {
  if (!folder) return;
  mkdirSync(folder, { recursive: true });
  let number = 0;
  for (const context of browser.contexts()) {
    for (const page of context.pages()) {
      number += 1;
      await page.screenshot({ path: path.join(folder, `page-${number}.png`) }).catch(() => {});
    }
  }
  console.error(`smoke: screenshots in ${folder}`);
}

const browser = await launchBrowser({ browser: /** @type {"chromium" | "firefox"} */ (args.browser) });
/** @type {ReturnType<typeof watchConsole>[]} */
const consoles = [];
/** The consoles of attempts a network change broke: printed on a failure, not checked. */
const retired = new Set();
let failed = false;

/**
 * `use(context)` in a browser context of its own, its pages named `label` in the console log, with
 * the cookies of `from` when given. When a network change on the host broke a load, the context
 * closes and `use` runs again in a fresh one (testkit's retryOnNetworkChange).
 * @template T
 * @param {string} what  the step, for the log
 * @param {string} label
 * @param {import("playwright-core").BrowserContext | null} from
 * @param {(context: import("playwright-core").BrowserContext) => Promise<T>} use
 * @returns {Promise<T>}
 */
function inOwnContext(what, label, from, use) {
  /** @type {ReturnType<typeof watchConsole> | null} */
  let watched = null;
  return retryOnNetworkChange(
    async (watch) => {
      const storageState = from ? await from.storageState() : undefined;
      const context = watch(await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: "en-GB", storageState }));
      watched = watchConsole(context, { label: () => label });
      consoles.push(watched);
      return use(context);
    },
    {
      onRetry: (error, attempt) => {
        if (watched) retired.add(watched);
        log(`a network change on the host broke ${what} (attempt ${attempt}), again: ${String(error).split("\n")[0]}`);
      },
    },
  );
}

try {
  // The player's socket goes through this route, so the smoke can cut it and let it come back.
  const playerLink = { up: true, /** @type {Set<import("playwright-core").WebSocketRoute>} */ open: new Set() };

  /**
   * A context of its own for `role`, logged in through the login form, on the table.
   * @param {"gm" | "player" | "viewer"} role
   */
  function join(role) {
    return inOwnContext(`the ${role}'s join`, role, null, async (context) => {
      const page = await context.newPage();
      if (role === "player") {
        playerLink.open.clear();
        await page.routeWebSocket(/\/ws\//, (socket) => {
          if (!playerLink.up) {
            socket.close({ code: 1012, reason: "smoke: link down" });
            return;
          }
          socket.connectToServer();
          playerLink.open.add(socket);
        });
      }
      await page.goto(`${base}${seed.login}?next=${encodeURIComponent(seed.table)}`);
      await page.fill("input[name=username]", seed.logins[role].username);
      await page.fill("input[name=password]", seed.logins[role].password);
      await Promise.all([page.waitForURL(tableUrl, { timeout: TIMEOUT_MS }), page.press("input[name=password]", "Enter")]);
      await waitConnected(page);
      return { context, page };
    });
  }

  const gm = await join("gm");
  const player = await join("player");
  const viewer = await join("viewer");
  log("GM, player and viewer are at the table");

  // Create: the GM's context menu on the empty table.
  const before = await objectIds(gm.page);
  const viewport = gm.page.locator(".table-viewport").first();
  const area = await viewport.boundingBox();
  check(area !== null, "the GM's table has no viewport");
  await gm.page.mouse.click(area.x + area.width / 2, area.y + area.height / 2, { button: "right" });
  await gm.page.getByRole("menuitem", { name: "Add a note here" }).click();
  const note = await waitForNewObject(gm.page, before);
  // The note opens for typing once the server has it (Table.addNote): write a text, then leave.
  await gm.page.locator(`[data-object-id="${note}"].is-editing`).waitFor({ timeout: TIMEOUT_MS });
  await gm.page.keyboard.type(NOTE_TEXT);
  await gm.page.keyboard.press("Escape");
  await gm.page.locator(`[data-object-id="${note}"].is-editing`).waitFor({ state: "detached", timeout: TIMEOUT_MS });
  for (const page of [player.page, viewer.page]) {
    await objectElement(page, note).getByText(NOTE_TEXT).waitFor({ timeout: TIMEOUT_MS });
  }
  log(`the GM added note ${note} and wrote in it, and the player and the viewer see it`);

  // Move: the GM drags it. The others see it move by the same distance (the same zoom).
  const start = { player: await objectCentre(player.page, note), viewer: await objectCentre(viewer.page, note) };
  const from = await objectCentre(gm.page, note);
  await gm.page.mouse.move(from.x, from.y);
  await gm.page.mouse.down();
  await gm.page.mouse.move(from.x + 120, from.y + 80, { steps: 8 });
  await gm.page.mouse.up();
  // Each page draws the move in a later frame, on a busy machine some frames later: wait for it.
  const moved = (page, at) =>
    page
      .waitForFunction(
        ({ id, at }) => {
          const element = document.querySelector(`[data-object-id="${id}"]`);
          if (!element) return false;
          const box = element.getBoundingClientRect();
          return Math.hypot(box.x + box.width / 2 - at.x, box.y + box.height / 2 - at.y) > 60;
        },
        { id: note, at },
        { timeout: TIMEOUT_MS },
      )
      .then(
        () => true,
        () => false,
      );
  check(await moved(gm.page, from), `the GM's drag didn't move the note (${JSON.stringify({ from, to: await objectCentre(gm.page, note) })})`);
  // The others get the drag's previews first (at most one each 50 ms, SyncClient) and the drop
  // after them, once the server has saved it. Each page waits until its note stands where the GM
  // dropped it: read at a preview's place, the viewer's check below would see a move that isn't
  // theirs.
  const dropped = await objectPosition(gm.page, note);
  /**
   * Whether `page` shows the note at `at` on the table (as objectPosition reads it), within the
   * timeout.
   * @param {import("playwright-core").Page} page
   * @param {{x: number, y: number}} at
   */
  const standsAt = (page, at) =>
    page
      .waitForFunction(
        ({ id, at }) => {
          const element = /** @type {HTMLElement | null} */ (document.querySelector(`[data-object-id="${id}"]`));
          if (!element) return false;
          const match = /translate\(\s*(-?[\d.]+)px,\s*(-?[\d.]+)px\)/.exec(element.style.transform);
          return match !== null && Number(match[1]) === at.x && Number(match[2]) === at.y;
        },
        { id: note, at },
        { timeout: TIMEOUT_MS },
      )
      .then(
        () => true,
        () => false,
      );
  for (const [role, page] of /** @type {const} */ ([["player", player.page], ["viewer", viewer.page]])) {
    check(await moved(page, start[role]), `the ${role} didn't see the note move`);
    check(await standsAt(page, dropped), `the ${role}'s note didn't come to where the GM dropped it (${JSON.stringify({ dropped, at: await objectPosition(page, note) })})`);
  }
  log("the GM moved the note, and the player and the viewer see it move");

  // The viewer can't change it: their menu on the note has no "Hide from players", and a drag
  // moves nothing. The end of the smoke checks that the GM's note never moved either.
  const seen = await objectCentre(viewer.page, note);
  const placed = await objectPosition(viewer.page, note);
  await viewer.page.mouse.click(seen.x, seen.y, { button: "right" });
  check((await viewer.page.getByRole("menuitem", { name: "Hide from players" }).count()) === 0, "the viewer's menu offers to hide the note");
  await viewer.page.keyboard.press("Escape");
  await viewer.page.mouse.move(seen.x, seen.y);
  await viewer.page.mouse.down();
  await viewer.page.mouse.move(seen.x - 150, seen.y - 100, { steps: 8 });
  await viewer.page.mouse.up();
  // Their camera may pan: where the note stands on the table counts.
  const after = await objectPosition(viewer.page, note);
  check(after.x === placed.x && after.y === placed.y, `the viewer dragged the note (${JSON.stringify({ placed, after })})`);
  log("the viewer can neither hide nor move the note");

  // Hide: the GM's context menu on the note.
  const at = await objectCentre(gm.page, note);
  await gm.page.mouse.click(at.x, at.y, { button: "right" });
  await gm.page.getByRole("menuitem", { name: "Hide from players" }).click();
  await waitForObject(player.page, note, { present: false });
  await waitForObject(viewer.page, note, { present: false });
  check((await objectElement(gm.page, note).count()) === 1, "the GM no longer sees the hidden note");
  log("the GM hid the note: the player and the viewer no longer see it, the GM does");

  // Reconnect: the player's link drops, the GM shows the note again meanwhile, the link comes back.
  playerLink.up = false;
  for (const socket of playerLink.open) await socket.close({ code: 1012, reason: "smoke: link down" });
  playerLink.open.clear();
  await player.page.locator('[data-status="open"]').waitFor({ state: "detached", timeout: TIMEOUT_MS });
  const hidden = await objectCentre(gm.page, note);
  await gm.page.mouse.click(hidden.x, hidden.y, { button: "right" });
  await gm.page.getByRole("menuitem", { name: "Show to players" }).click();
  await waitForObject(viewer.page, note);
  check((await objectElement(player.page, note).count()) === 0, "the player saw the note while offline");
  playerLink.up = true;
  await waitConnected(player.page, { timeout: 30000 });
  await waitForObject(player.page, note);
  log("the player's link dropped and came back with what the GM changed meanwhile");

  // Version mismatch: a page whose JavaScript speaks protocol 2 is closed with 4426, reloads once,
  // and the reload, with the server's JavaScript, connects. The viewer's, in a context of its own.
  await inOwnContext("the outdated page", "viewer", viewer.context, async (context) => {
    const outdated = await context.newPage();
    let patched = 0;
    await outdated.route(/protocolVersion[^/]*\.js(\?.*)?$/, async (route) => {
      if (patched > 0) return route.continue();
      patched += 1;
      const response = await route.fetch();
      const body = (await response.text()).replace(/PROTOCOL_VERSION = \d+/, "PROTOCOL_VERSION = 2");
      await route.fulfill({ response, body });
    });
    let loads = 0;
    outdated.on("load", () => (loads += 1));
    await outdated.goto(tableUrl);
    // The status says "open" in the outdated page too, until the server's version arrives, and in
    // the reloaded one maybe before its `load`: the second load comes first.
    for (const end = Date.now() + 30000; loads < 2 && Date.now() < end; ) await outdated.waitForTimeout(100);
    check(loads >= 2, `the outdated page loaded ${loads} times, not twice`);
    await outdated.waitForFunction(() => document.querySelector('[data-status="open"]') !== null, null, { timeout: 30000 });
    check(patched === 1, "the page never loaded protocolVersion.js: the mismatch wasn't tested");
    check(loads === 2, `the outdated page loaded ${loads} times, not twice`);
    // The note goes with the server's version, a moment after "open".
    await outdated.waitForFunction(() => sessionStorage.getItem("table.protocolReload") === null, null, { timeout: 10000 }).catch(() => {});
    const note2 = await outdated.evaluate(() => sessionStorage.getItem("table.protocolReload"));
    check(note2 === null, "the page kept its reload note after it matched");
  });
  log("an outdated page was closed with 4426, reloaded once and connected");

  // Markers and props draw no box: only the glyph, the effect or the model shows, without the
  // shadow, background or border of a card on their object's box or a ground shadow under it, on
  // the map layer without a battlemap's halo (table.css, markers.css; a stale kind selector once
  // left markers on the content's shadowed box). A note there lies in the halo. They are on a
  // table of their own, which keeps them out of the note's steps, seen by the GM in a context of
  // its own.
  await inOwnContext("the boxless table", "gm", gm.context, async (context) => {
    const boxlessPage = await context.newPage();
    await boxlessPage.goto(base + seed.boxless_table);
    await waitConnected(boxlessPage);
    for (const { id } of [...seed.boxless, { id: seed.map_note }]) await waitForObject(boxlessPage, id);
    const looks = await boxlessPage.evaluate((ids) => ids.map((id) => {
      const object = document.querySelector(`[data-object-id="${id}"]`);
      const content = object?.querySelector(":scope > .table-object__content");
      if (!content) return null;
      const style = getComputedStyle(content);
      return {
        id, kind: object.dataset.kind, layer: object.dataset.layer, style: content.dataset.style ?? null,
        shadow: style.boxShadow, background: style.backgroundColor, border: style.borderTopStyle,
        before: getComputedStyle(content, "::before").content,
      };
    }), [...seed.boxless.map(({ id }) => id), seed.map_note]);
    const mapNote = looks.pop();
    for (const [index, look] of looks.entries()) {
      const seeded = seed.boxless[index];
      check(look !== null, `object ${seeded.id} has no content`);
      check(look.shadow === "none" && look.background === "rgba(0, 0, 0, 0)" && look.border === "none" && look.before === "none", `a ${look.kind} draws a box: ${JSON.stringify(look)}`);
      check(look.style === seeded.style, `a ${look.kind} shows the style ${look.style}, not ${seeded.style}`);
    }
    check(mapNote !== null && mapNote.shadow.includes("60px"), `the map layer's note has no halo: ${JSON.stringify(mapNote)}`);
    // The prop starts the 3D layer (PropLayer): its canvas, or without WebGL the flat fallback. The
    // page stays open until then, or closing it would race the set-up and hide whether WebGL ran.
    await boxlessPage.waitForFunction(() => document.querySelector("canvas.table-props, .is-without-3d") !== null, null, { timeout: TIMEOUT_MS });
    check(await boxlessPage.locator("canvas.table-props").count() === 1, "the prop's 3D layer did not start: the browser has no WebGL");
    await context.close();
  });
  log("markers and a prop on the map layer draw no box, a note there lies in the halo, the prop is in 3D");

  // A plugin's overlay on a battlemap (ctx.ui.imageOverlay, SPEC §7.9). The camera drops
  // will-change once it settles, and the browser then rasters the overlay's content at the scale
  // it has: the stripes of its <img> are black and white at the largest zoom, not grey.
  for (const [role, from] of /** @type {const} */ ([["gm", gm.context], ["player", player.context]])) {
    await inOwnContext(`the ${role}'s overlay table`, role, from, async (context) => {
      const page = await context.newPage();
      await page.goto(base + seed.overlay_table);
      await waitConnected(page);
      await waitForObject(page, seed.overlay_map);
      const map = objectElement(page, seed.overlay_map);
      /** Where a spot of the map (in fractions) is on the screen. */
      const spot = async (x, y) => {
        const box = await map.boundingBox();
        check(box !== null, "the map has no box");
        return { x: box.x + x * box.width, y: box.y + y * box.height };
      };
      /** What the plugin was called with since the last time, without the updates. */
      const calls = () => page.evaluate(() => globalThis.smokeOverlay.splice(0).filter(({ name }) => name !== "update"));
      await page.waitForFunction(() => globalThis.smokeOverlay?.some(({ name }) => name === "update"), null, { timeout: TIMEOUT_MS });
      const layers = await map.evaluate((element) => [...element.querySelector(".table-object__content").children].map((child) => child.className));
      const order = ["table-object__image", "table-image-overlay", "table-grid", "table-fog"].map((name) => layers.findIndex((layer) => layer.split(" ").includes(name)));
      check(order.every((at, index) => at === index), `the overlay lies in the wrong place: ${layers.join(", ")}`);

      // The player's fog is decoded a moment after the map comes: the first hover waits for it.
      const port = await spot(0.29, 0.75);
      const overPort = () => map.evaluate((element) => element.title === "Port" && getComputedStyle(element).cursor === "pointer");
      for (const end = Date.now() + TIMEOUT_MS; !(await overPort()); ) {
        check(Date.now() < end, "no hand and tooltip over the port");
        await page.mouse.move(port.x + 1, port.y);
        await page.mouse.move(port.x, port.y);
        await page.waitForTimeout(100);
      }
      await calls();
      const clicked = page.waitForFunction(() => globalThis.smokeOverlay.some(({ name }) => name === "click"), null, { timeout: TIMEOUT_MS });
      await page.mouse.click(port.x, port.y);
      await clicked;
      check(JSON.stringify(await calls()) === JSON.stringify([{ name: "click", id: "port", pointerType: "mouse" }]), "the port's click didn't come once");
      check((await page.locator(".table-object.is-selected").count()) === 0, "a click on a point of a locked map selected it");
      const fort = await spot(0.75, 0.75);
      await page.mouse.move(fort.x, fort.y);
      await page.mouse.click(fort.x, fort.y);
      await page.waitForTimeout(400);
      const fortClicked = (await calls()).some(({ name, id }) => name === "click" && id === "fort");
      check(fortClicked === (role === "gm"), `the ${role}'s click on the point in the fog ${fortClicked ? "came" : "didn't come"}`);

      // Zoom to the largest scale at the tile, then let the camera settle.
      const tile = page.locator(".smoke-tile");
      const at = await spot(330 / 1200, 270 / 600);
      await page.mouse.move(at.x, at.y);
      await page.evaluate(() => globalThis.smokeOverlay.splice(0));
      for (let step = 0; step < 30; step += 1) await page.mouse.wheel(0, -240);
      await page.waitForFunction(() => globalThis.smokeOverlay.some(({ name, scale }) => name === "update" && Math.abs(scale - 6) < 1e-6), null, { timeout: TIMEOUT_MS });
      const updates = await page.evaluate(() => globalThis.smokeOverlay.filter(({ name }) => name === "update").length);
      check(updates <= 3, `the zoom called update ${updates} times`);
      await page.waitForTimeout(300);
      const box = await tile.boundingBox();
      check(box !== null && Math.abs(box.width - 252) < 1, `the tile is ${box?.width} px wide, not 252`);
      // The strip's darkest and lightest px, read from a screenshot: what the user sees.
      const strip = await page.screenshot({ clip: { x: Math.round(box.x) + 40, y: Math.round(box.y) + 40, width: 60, height: 4 } });
      const contrast = await page.evaluate(async (data) => {
        const image = new Image();
        image.src = `data:image/png;base64,${data}`;
        await image.decode();
        const canvas = document.createElement("canvas");
        canvas.width = image.width;
        canvas.height = image.height;
        const paint = canvas.getContext("2d");
        paint.drawImage(image, 0, 0);
        const values = [...paint.getImageData(0, 1, image.width, 1).data].filter((_, index) => index % 4 === 0);
        return Math.max(...values) - Math.min(...values);
      }, strip.toString("base64"));
      check(contrast > 200, `the overlay's <img> is blurred at scale 6: its stripes differ by ${contrast} of 255`);
      log(`the ${role}'s overlay is sharp at scale 6 (stripes differ by ${contrast} of 255), its points answer`);
      await context.close();
    });
  }

  // One plugin in two browsers (ctx.table and ctx.objects, SPEC §7.5): what the GM's writes, the
  // player's hears of, except a note that is hidden from its first moment.
  await inOwnContext("the GM's plugin table", "gm", gm.context, (gmContext) =>
    inOwnContext("the player's plugin table", "player", player.context, async (playerContext) => {
      const [gmPage, playerPage] = [await gmContext.newPage(), await playerContext.newPage()];
      /** Every socket frame the player's page received. @type {string[]} */
      const frames = [];
      playerPage.on("websocket", (socket) => socket.on("framereceived", ({ payload }) => void frames.push(String(payload))));
      for (const page of [gmPage, playerPage]) {
        await page.goto(base + seed.overlay_table);
        await waitConnected(page);
        await waitForObject(page, seed.overlay_map);
      }
      /** Until the player's plugin heard `event` of `id`; what it heard. */
      const heard = async (event, id) => {
        const found = await playerPage.waitForFunction(
          ([event, id]) => globalThis.smokePlugin.heard.find((one) => one.event === event && one.id === id),
          [event, id],
          { timeout: TIMEOUT_MS },
        );
        return found.jsonValue();
      };
      /** The code a write of the player's plugin is refused with. */
      const refusal = (write, id) =>
        playerPage.evaluate(
          ([write, id]) => {
            const { table, objects } = globalThis.smokePlugin;
            const done = write === "setExt" ? table.setExt({ hour: 1 }) : objects.update(id, { name: "Mine" });
            return done.then(() => "taken", (error) => error.code);
          },
          [write, id],
        );

      const hour = Date.now();
      const own = await gmPage.evaluate((hour) => globalThis.smokePlugin.table.setExt({ hour }).then(() => globalThis.smokePlugin.table.ext()), hour);
      check(own.hour === hour, "setExt resolved before the GM's plugin had the value");
      await playerPage.waitForFunction((hour) => globalThis.smokePlugin.heard.some(({ event, ext }) => event === "table" && ext?.hour === hour), hour, { timeout: TIMEOUT_MS });
      check((await refusal("setExt", null)) === "role.denied", "a player's plugin wrote on the table");

      // Both notes lie in the explored half of the map, so only "hidden" keeps one from the player.
      const [secret, open] = await gmPage.evaluate(async () => {
        const { objects } = globalThis.smokePlugin;
        const fields = (name) => ({ name, x: -500, y: -250, width: 200, height: 120, data: { text: name, ext: { "smoke-overlay": { place: name } } } });
        const secret = await objects.create("note", { ...fields("Secret"), hidden: true });
        const open = await objects.create("note", fields("Inn"));
        if (!objects.get(secret).hidden || objects.get(open).hidden) throw new Error("create resolved before the objects were there");
        return [secret, open];
      });
      const added = await heard("added", open);
      check(added.ext["smoke-overlay"].place === "Inn", "the player's plugin got the note without its data");
      check((await refusal("update", open)) === "role.denied", "a player's plugin changed the GM's note");
      check((await refusal("update", secret)) === "object.unknown", "a player's plugin learnt of the hidden note");
      await gmPage.evaluate(async ([secret, open]) => {
        const { objects } = globalThis.smokePlugin;
        await objects.update(secret, { name: "Still secret" });
        await objects.update(open, { name: "Old inn" });
        if (objects.get(open).name !== "Old inn") throw new Error("update resolved before the change was there");
        await objects.delete(secret);
        await objects.delete(open);
        if (objects.get(open) !== null) throw new Error("delete resolved before the note was gone");
      }, [secret, open]);
      check((await heard("changed", open)).name === "Old inn", "the player's plugin heard of another change");
      await heard("removed", open);
      check(frames.some((frame) => frame.includes(open)), "the smoke saw none of the player's frames");
      // The refusal of the player's own update above names the id it asked for, nothing else may.
      const leaks = frames.filter((frame) => frame.includes(secret) || frame.includes("Secret") || frame.includes("Still secret"));
      const answers = leaks.map((frame) => JSON.parse(frame)).map(({ type, code, message, request, id, ...rest }) => [type, code, Object.keys(rest).length].join(" "));
      check(answers.join() === "error object.unknown 0", `the player's page received something about the hidden note: ${leaks.join("\n")}`);
      log("the GM's plugin wrote on the table and changed notes, the player's heard of it, and never of the hidden note");
    }),
  );

  // Many round trips after the viewer's drag: had the server taken it, the GM would see it.
  const end = await objectPosition(gm.page, note);
  check(end.x === placed.x && end.y === placed.y, `the GM's note moved after the GM's drag (${JSON.stringify({ placed, end })})`);

  for (const watched of consoles) if (!retired.has(watched)) watched.assertClean(ALLOWED);
  log(`no page logged an error (${args.browser})`);
} catch (error) {
  failed = true;
  await screenshots(process.env.BROWSER_SMOKE_ARTIFACTS);
  console.error(`smoke: FAILED: ${error instanceof Error ? error.stack ?? error.message : error}`);
  const logged = consoles.flatMap((watched) => watched.errors);
  if (logged.length) console.error(`smoke: what the pages logged:\n${logged.join("\n")}`);
} finally {
  await browser.close();
}
process.exit(failed ? 1 : 0);
