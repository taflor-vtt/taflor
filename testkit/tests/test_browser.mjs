// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// The browser smoke helpers without a browser: which Chromium they pick, and what the console
// watcher collects from pages that emit like Playwright's. scripts/browser-smoke.sh runs them in
// a real one.
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";

import { findChromium, watchConsole } from "../src/browser.js";

/** A page as the watcher sees it: console and pageerror events. */
function fakePage(url) {
  const page = new EventEmitter();
  page.url = () => url;
  page.log = (type, text) => page.emit("console", { type: () => type, text: () => text });
  return page;
}

/** A context with `pages` open already, and `open()` for one opened later. */
function fakeContext(pages = []) {
  const context = new EventEmitter();
  context.pages = () => pages;
  context.open = (url) => {
    const page = fakePage(url);
    context.emit("page", page);
    return page;
  };
  return context;
}

test("TAFLOR_CHROMIUM names the Chromium", (t) => {
  t.after(() => delete process.env.TAFLOR_CHROMIUM);
  process.env.TAFLOR_CHROMIUM = "/opt/chromium/chrome";
  assert.equal(findChromium(), "/opt/chromium/chrome");
});

test("the watcher collects errors of open and later pages, once each", () => {
  const first = fakePage("http://table/1/");
  const context = fakeContext([first]);
  const watched = watchConsole(context);
  const later = context.open("http://table/2/");
  first.log("error", "boom");
  first.log("warning", "only a warning");
  first.log("log", "hello");
  later.emit("pageerror", new Error("thrown"));
  assert.deepEqual(watched.errors, [
    "http://table/1/: console error: boom",
    "http://table/2/: uncaught: thrown",
  ]);
});

test("assertClean throws with what no pattern allows", () => {
  const page = fakePage("x");
  const watched = watchConsole(fakeContext([page]), { label: () => "gm" });
  watched.assertClean();
  page.log("error", "expected noise");
  watched.assertClean([/expected noise/]);
  page.log("error", "real trouble");
  assert.throws(() => watched.assertClean([/expected noise/]), /gm: console error: real trouble/);
});
