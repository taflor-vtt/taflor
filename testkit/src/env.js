// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// @ts-check
/**
 * The few browser globals the table client touches outside the DOM, for Node: `document`'s
 * language (i18n) and `window`'s timers and listeners (OfflineSync answers on a timer). Only what
 * is missing is added, so a test's own fakes win. Every kit module imports this first.
 */
const root = /** @type {any} */ (globalThis);
root.document ??= { documentElement: { lang: "en" } };
root.document.documentElement ??= { lang: "en" };
root.window ??= {
  setTimeout: (/** @type {() => void} */ fn, /** @type {number} */ ms) => setTimeout(fn, ms),
  clearTimeout: (/** @type {any} */ handle) => clearTimeout(handle),
  setInterval: (/** @type {() => void} */ fn, /** @type {number} */ ms) => setInterval(fn, ms),
  clearInterval: (/** @type {any} */ handle) => clearInterval(handle),
  addEventListener() {},
  removeEventListener() {},
  dispatchEvent() {
    return true;
  },
};
