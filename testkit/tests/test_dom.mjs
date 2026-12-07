// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

// Element, installDom() and drawOverlays(): a token's overlays tested without a browser.
import assert from "node:assert/strict";
import test from "node:test";

import { drawOverlays, Element, installDom, mountPlugin, overlayLabel, hideSwitches, pageRegistries, Text } from "../index.js";

test("an Element keeps text as text and knows its classes, parent and simple selectors", () => {
  const list = new Element("ul");
  const item = new Element("li");
  item.className = "entry is-open";
  item.textContent = "<b>Wren</b>";
  item.dataset.overlay = "demo--wounds";
  item.setAttribute("data-x", "1");
  list.append(item);
  assert.equal(item.parentElement, list);
  assert.equal(item.textContent, "<b>Wren</b>");
  assert.equal(item.children.length, 0);
  assert.ok(item.classList.contains("is-open"));
  item.classList.toggle("is-open", false);
  assert.equal(item.className, "entry");
  assert.deepEqual(list.querySelectorAll(".entry, li"), [item]);
  assert.equal(list.querySelector("[data-x]"), item);
  item.remove();
  assert.deepEqual(list.children, []);
});

test("strings become text nodes: textContent reads them all, prepend and after keep the order", () => {
  const badge = new Element("span");
  const icon = new Element("i");
  badge.append("2", icon, " wounds");
  assert.equal(badge.textContent, "2 wounds");
  assert.deepEqual(badge.children, [icon], "children are the elements only");
  assert.equal(badge.childNodes.length, 3);
  assert.ok(badge.childNodes[0] instanceof Text);
  badge.prepend("Wren: ");
  assert.equal(badge.textContent, "Wren: 2 wounds");
  icon.textContent = "!";
  assert.equal(badge.textContent, "Wren: 2! wounds", "the text of the elements inside counts too");
  icon.after(" more");
  assert.equal(badge.textContent, "Wren: 2! more wounds");
  const list = new Element("ul");
  const [first, second] = [new Element("li"), new Element("li")];
  list.append(second);
  list.prepend(first);
  assert.deepEqual(list.children, [first, second]);
  badge.textContent = "gone";
  assert.equal(icon.parentElement, null);
  assert.deepEqual(badge.children, []);
  assert.equal(badge.textContent, "gone");
  badge.replaceChildren();
  assert.equal(badge.textContent, "");
});

test("installDom adds what is missing and keeps a test's own fakes", () => {
  const doc = installDom();
  assert.equal(doc, globalThis.document);
  const div = document.createElement("div");
  assert.ok(div instanceof Element);
  assert.equal(div.tagName, "DIV");
  assert.equal(typeof document.createElement("canvas").getContext, "function", "a canvas stays a fake canvas");
  assert.ok(document.body instanceof Element);
  const own = () => "mine";
  const before = document.createElementNS;
  document.createElementNS = /** @type {any} */ (own);
  installDom();
  assert.equal(document.createElementNS, own);
  document.createElementNS = before;
});

test("drawOverlays draws a mounted plugin's overlays from the page's registries, and nothing else", async () => {
  const manifest = {
    manifestVersion: 2,
    id: "wound-marks",
    version: "1.0.0",
    kind: "client",
    title: { en: "Wound marks" },
    api: "^1.0",
    entry: "main.js",
    contributes: { tokenOverlays: ["wounds"] },
  };
  const plugin = {
    activate(/** @type {any} */ ctx) {
      ctx.registry.tokenOverlays.register("wounds", {
        label: "wounds",
        slot: "left",
        key: "wounds",
        hiddenBy: "hide_wounds",
        render(/** @type {any} */ token, /** @type {any} */ element) {
          element.replaceChildren(String(token.data.wounds));
        },
      });
    },
  };
  const mounted = await mountPlugin(manifest, { plugin, registries: pageRegistries });
  try {
    const token = { id: "t-1", kind: "token", name: "Wren", data: { wounds: 2, renown: 3 } };
    const drawn = drawOverlays(token);
    const wounds = drawn.element("wound-marks:wounds");
    assert.equal(wounds?.textContent, "2");
    assert.equal(wounds.dataset.overlay, "wound-marks--wounds");
    assert.deepEqual(drawn.shown("left"), [wounds]);
    assert.deepEqual(drawn.shown("above"), [], "the core draws nothing of its own");
    // Drawn again with the GM's switch on: the same element, dimmed for the GM.
    const again = drawOverlays({ ...token, data: { wounds: 3, hide_wounds: true } }, { into: drawn.overlays });
    assert.equal(again.element("wound-marks:wounds"), wounds);
    assert.equal(wounds.textContent, "3");
    assert.ok(wounds.classList.contains("is-hidden-from-players"));
    const hide = hideSwitches().find((one) => one.key === "hide_wounds");
    assert.equal(overlayLabel(/** @type {any} */ (hide)), "wounds");
  } finally {
    await mounted.unmount();
  }
  assert.equal(drawOverlays({ id: "t-2", kind: "token", data: { wounds: 1 } }).element("wound-marks:wounds"), null);
});
