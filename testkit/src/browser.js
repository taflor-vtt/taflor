// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
/**
 * `@taflor/testkit/browser` (SPEC §13.3): helpers for a smoke test of a running Taflor in a real
 * browser, with playwright-core (an optional peer dependency: only this module imports it). The
 * repository's browser smoke uses them (scripts/browser-smoke.mjs), and a plugin
 * repository points them at an instance with its plugin, such as the container image.
 *
 * ```js
 * import { launchBrowser, openTable, watchConsole } from "@taflor/testkit/browser";
 *
 * const browser = await launchBrowser();
 * const context = await browser.newContext();
 * const console = watchConsole(context);
 * const page = await openTable(context, "http://127.0.0.1:8000/table/1/");
 * // ...
 * console.assertClean();
 * await browser.close();
 * ```
 */
import { existsSync, readdirSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";

/** @typedef {import("playwright-core").Browser} Browser */
/** @typedef {import("playwright-core").BrowserContext} BrowserContext */
/** @typedef {import("playwright-core").Page} Page */

/** How long a table may take to load and connect, and an object to come or go. */
export const TIMEOUT_MS = 15000;

/**
 * The Chromium to drive: `TAFLOR_CHROMIUM`, else the system's (`chromium`, `chromium-browser`,
 * `google-chrome`), else the newest one Playwright installed. Null when there is none.
 * @returns {string | null}
 */
export function findChromium() {
  if (process.env.TAFLOR_CHROMIUM) return process.env.TAFLOR_CHROMIUM;
  const system = ["/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"].find((file) => existsSync(file));
  return system ?? playwrightChromium();
}

/**
 * The newest Chromium Playwright installed into `cache` (`PLAYWRIGHT_BROWSERS_PATH`, by default
 * `~/.cache/ms-playwright`), or null.
 * @param {string} [cache]
 * @returns {string | null}
 */
export function playwrightChromium(cache = process.env.PLAYWRIGHT_BROWSERS_PATH || path.join(homedir(), ".cache", "ms-playwright")) {
  if (!existsSync(cache)) return null;
  const builds = readdirSync(cache).filter((name) => /^chromium-\d+$/.test(name)).sort((a, b) => Number(b.split("-")[1]) - Number(a.split("-")[1]));
  for (const build of builds) {
    // `chrome-linux64` in the current builds, `chrome-linux` in older ones.
    for (const folder of ["chrome-linux64", "chrome-linux"]) {
      const file = path.join(cache, build, folder, "chrome");
      if (existsSync(file)) return file;
    }
  }
  return null;
}

/**
 * A headless browser: Chromium (`findChromium()`) or, with `browser: "firefox"`, the Firefox
 * build Playwright installs (`npx playwright-core install firefox`). WebGL runs in software, as on
 * a machine without a GPU: Chromium's on SwiftShader, Firefox's on Mesa's llvmpipe. Firefox on
 * Linux needs an X display for that, such as Xvfb (`xvfb-run`): without one it has no WebGL, and
 * three.js logs an error wherever the table draws a prop or a die.
 * @param {{browser?: "chromium" | "firefox", executablePath?: string}} [options]
 * @returns {Promise<Browser>}
 */
export async function launchBrowser({ browser = "chromium", executablePath } = {}) {
  const playwright = await import("playwright-core");
  if (browser === "firefox") return playwright.firefox.launch({ headless: true, executablePath });
  const chromium = executablePath ?? findChromium();
  if (!chromium) throw new Error("no Chromium found: install one or set TAFLOR_CHROMIUM");
  return playwright.chromium.launch({
    executablePath: chromium,
    headless: true,
    args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
  });
}

/**
 * Collects the console errors and uncaught exceptions of every page of `context`, with the page's
 * label (`label(page)`, its URL by default).
 * @param {BrowserContext} context
 * @param {{label?: (page: Page) => string}} [options]
 */
export function watchConsole(context, { label = (page) => page.url() } = {}) {
  /** @type {string[]} */
  const errors = [];
  /** @param {Page} page */
  const watch = (page) => {
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(`${label(page)}: console error: ${message.text()}`);
    });
    page.on("pageerror", (error) => errors.push(`${label(page)}: uncaught: ${error.message}`));
  };
  context.pages().forEach(watch);
  context.on("page", watch);
  return {
    errors,
    /**
     * Throws when a page logged an error that no pattern of `allowed` matches.
     * @param {RegExp[]} [allowed]
     */
    assertClean(allowed = []) {
      const unexpected = errors.filter((error) => !allowed.some((pattern) => pattern.test(error)));
      if (unexpected.length) throw new Error(`errors in the browser:\n${unexpected.join("\n")}`);
    },
  };
}

/**
 * What Chromium fails every request in flight with when the host's network changes: an interface
 * comes or goes, such as a container's virtual one whenever a container starts or stops on the
 * machine. A page whose modules were in flight then never runs. Its open websockets survive.
 */
export const NETWORK_CHANGED = "net::ERR_NETWORK_CHANGED";

/**
 * Runs `step`, and again when a network change on the host (`NETWORK_CHANGED`) failed a request of
 * a context it watched, `attempts` times in all. Such an attempt ends at once, without waiting for
 * the step's own timeouts, and its contexts close: the next one starts afresh. Any other failure
 * ends it. `step(watch)` passes each context it opens to `watch`, and `onRetry(error, attempt)`
 * hears of each retry.
 * @template T
 * @param {(watch: (context: BrowserContext) => BrowserContext) => Promise<T>} step
 * @param {{attempts?: number, onRetry?: (error: unknown, attempt: number) => void}} [options]
 * @returns {Promise<T>}
 */
export async function retryOnNetworkChange(step, { attempts = 5, onRetry } = {}) {
  for (let attempt = 1; ; attempt += 1) {
    /** @type {BrowserContext[]} */
    const contexts = [];
    let changed = false;
    /** @type {(error: Error) => void} */
    let broke = () => {};
    const broken = new Promise((resolve, reject) => (broke = reject));
    broken.catch(() => {});
    /** @param {BrowserContext} context */
    const watch = (context) => {
      contexts.push(context);
      context.on("requestfailed", (request) => {
        if (changed || request.failure()?.errorText !== NETWORK_CHANGED) return;
        changed = true;
        broke(new Error(`a network change on the host failed ${request.url()}`));
      });
      return context;
    };
    const running = step(watch);
    running.catch(() => {});
    try {
      return await Promise.race([running, broken]);
    } catch (error) {
      if (!changed) throw error;
      await Promise.all(contexts.map((context) => context.close().catch(() => {})));
      if (attempt >= attempts) throw error;
      onRetry?.(error, attempt);
    }
  }
}

/**
 * Waits until the table on `page` is connected: the HUD's status says `open` (`Hud.setStatus`).
 * @param {Page} page
 * @param {{timeout?: number}} [options]
 */
export async function waitConnected(page, { timeout = TIMEOUT_MS } = {}) {
  await page.locator('[data-status="open"]').first().waitFor({ state: "attached", timeout });
}

/**
 * Opens the table page `url` in a new page of `context` and waits until it is connected.
 * @param {BrowserContext} context
 * @param {string} url
 * @param {{timeout?: number}} [options]
 * @returns {Promise<Page>}
 */
export async function openTable(context, url, { timeout = TIMEOUT_MS } = {}) {
  const page = await context.newPage();
  await page.goto(url, { timeout });
  await waitConnected(page, { timeout });
  return page;
}

/**
 * The ids of the table objects `page` shows (`[data-object-id]`).
 * @param {Page} page
 * @returns {Promise<string[]>}
 */
export function objectIds(page) {
  return page.evaluate(() => [...document.querySelectorAll("[data-object-id]")].map((element) => /** @type {HTMLElement} */ (element).dataset.objectId ?? ""));
}

/**
 * The element of object `id` on `page`.
 * @param {Page} page
 * @param {string} id
 */
export function objectElement(page, id) {
  return page.locator(`[data-object-id="${id}"]`).first();
}

/**
 * Waits until `page` shows object `id` (`present`, the default) or no longer does.
 * @param {Page} page
 * @param {string} id
 * @param {{present?: boolean, timeout?: number}} [options]
 */
export async function waitForObject(page, id, { present = true, timeout = TIMEOUT_MS } = {}) {
  await objectElement(page, id).waitFor({ state: present ? "attached" : "detached", timeout });
}

/**
 * Waits until `page` shows an object that is not among `before`, and returns its id.
 * @param {Page} page
 * @param {string[]} before
 * @param {{timeout?: number}} [options]
 * @returns {Promise<string>}
 */
export async function waitForNewObject(page, before, { timeout = TIMEOUT_MS } = {}) {
  const handle = await page.waitForFunction(
    (known) => [...document.querySelectorAll("[data-object-id]")].map((element) => /** @type {HTMLElement} */ (element).dataset.objectId).find((id) => id && !known.includes(id)),
    before,
    { timeout },
  );
  return /** @type {string} */ (await handle.jsonValue());
}

/**
 * Where object `id` stands on the table on `page`, in table pixels: its element's `translate`
 * (`TableObject`), whatever the camera shows.
 * @param {Page} page
 * @param {string} id
 * @returns {Promise<{x: number, y: number}>}
 */
export async function objectPosition(page, id) {
  const transform = await objectElement(page, id).evaluate((element) => /** @type {HTMLElement} */ (element).style.transform);
  const match = /translate\(\s*(-?[\d.]+)px,\s*(-?[\d.]+)px\)/.exec(transform);
  if (!match) throw new Error(`object ${id} has no position (${transform})`);
  return { x: Number(match[1]), y: Number(match[2]) };
}

/**
 * The centre of object `id` on the screen of `page`.
 * @param {Page} page
 * @param {string} id
 * @returns {Promise<{x: number, y: number}>}
 */
export async function objectCentre(page, id) {
  const box = await objectElement(page, id).boundingBox();
  if (!box) throw new Error(`object ${id} is not on the screen`);
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}
