// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

/**
 * A small DOM for Node, enough for what the table client builds outside a canvas: a token's
 * overlays, panels and the inspector. Elements have a parent, children, classes, a dataset, a title,
 * `textContent` (text only: nothing parses markup), options, simple selectors and listeners.
 * `installDom()` puts `document.createElement` and the few other globals in place where they are
 * missing, so a test's own fakes win. Moved from the client's `tests/js/dom.mjs`, which uses it.
 */
import "./env.js";

import { canvasOnlyCreateElement, fakeCanvas } from "./canvas.js";

/** An element: a parent, children, classes, options, simple selectors and listeners. */
export class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parentElement = null;
    this.attributes = {};
    this.dataset = {};
    this.style = { setProperty() {} };
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.indeterminate = false;
    this.id = "";
    this.textContent = "";
    this.title = "";
    this.type = "";
    this.label = "";
    this._value = "";
    this.classes = new Set();
    const classes = this.classes;
    this.classList = {
      add: (...names) => names.forEach((name) => classes.add(name)),
      remove: (...names) => names.forEach((name) => classes.delete(name)),
      toggle: (name, on) => ((on ?? !classes.has(name)) ? classes.add(name) : classes.delete(name)),
      contains: (name) => classes.has(name),
    };
  }
  get className() { return [...this.classes].join(" "); }
  set className(value) { this.classes.clear(); for (const name of String(value).split(/\s+/).filter(Boolean)) this.classes.add(name); }
  get value() {
    if (this.tagName !== "SELECT") return this._value;
    const chosen = this.options.find((option) => option.selected);
    return chosen ? chosen.value : "";
  }
  set value(value) {
    if (this.tagName !== "SELECT") { this._value = String(value); return; }
    for (const option of this.options) option.selected = option.value === String(value);
  }
  get options() {
    const walk = (node) => node.children.flatMap((child) => (child.tagName === "OPTION" ? [child] : walk(child)));
    return walk(this);
  }
  setAttribute(name, value) { this.attributes[name] = String(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  append(...nodes) {
    for (const node of nodes) {
      if (typeof node === "string") continue;
      node.parentElement?.children.splice(node.parentElement.children.indexOf(node), 1);
      node.parentElement = this;
      this.children.push(node);
    }
  }
  prepend(...nodes) { this.append(...nodes); }
  after(...nodes) {
    const parent = this.parentElement;
    if (!parent) return;
    for (const node of nodes) node.remove?.();
    parent.children.splice(parent.children.indexOf(this) + 1, 0, ...nodes);
    for (const node of nodes) node.parentElement = parent;
  }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  remove() { this.parentElement?.children.splice(this.parentElement.children.indexOf(this), 1); this.parentElement = null; }
  closest(selector) {
    for (let node = this; node; node = node.parentElement) if (node.tagName === selector.toUpperCase()) return node;
    return null;
  }
  /** Only simple selectors: a tag, `.class` or `[data-x]`, or several of them with commas. */
  querySelectorAll(selector) {
    const tests = selector.split(",").map((one) => one.trim()).map((one) => (node) =>
      one.startsWith(".") ? node.classes.has(one.slice(1))
        : one.startsWith("[") ? Object.hasOwn(node.attributes, one.slice(1, -1).split("=")[0])
          : node.tagName === one.toUpperCase());
    const found = [];
    const walk = (node) => node.children.forEach((child) => { if (tests.some((matches) => matches(child))) found.push(child); walk(child); });
    walk(this);
    return found;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  contains(node) { return node === this || this.children.some((child) => child.contains(node)); }
  get lastElementChild() { return this.children.at(-1) ?? null; }
  addEventListener(type, listener) { ((this.listeners ??= {})[type] ??= []).push(listener); }
  removeEventListener() {}
  click() { for (const listener of this.listeners?.click ?? []) listener({ preventDefault() {} }); }
  focus() {}
  getBoundingClientRect() { return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 }; }
}

/**
 * Put the DOM globals the client's panels and overlays use in place where they are missing:
 * `document.createElement` (an `Element`, a `fakeCanvas` for "canvas"), `createElementNS`, `body`,
 * `activeElement` and its listeners, `requestAnimationFrame` and `Option`. Returns `document`.
 * @returns {any}
 */
export function installDom() {
  const root = /** @type {any} */ (globalThis);
  const doc = root.document;
  if (!doc.createElement || doc.createElement === canvasOnlyCreateElement) {
    doc.createElement = (/** @type {string} */ tag) => (String(tag).toLowerCase() === "canvas" ? fakeCanvas() : new Element(tag));
  }
  doc.createElementNS ??= (/** @type {string} */ _ns, /** @type {string} */ tag) => new Element(tag);
  doc.body ??= new Element("body");
  if (!("activeElement" in doc)) doc.activeElement = null;
  doc.addEventListener ??= () => {};
  doc.removeEventListener ??= () => {};
  root.requestAnimationFrame ??= () => 0;
  root.Option ??= function Option(text = "", value = text) {
    const option = new Element("option");
    option.textContent = text;
    option.value = value;
    return option;
  };
  return doc;
}
