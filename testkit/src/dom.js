// SPDX-FileCopyrightText: 2026 The Taflor authors
//
// SPDX-License-Identifier: MPL-2.0

/**
 * A small DOM for Node, enough for what the table client builds outside a canvas: a token's
 * overlays, panels and the inspector. Elements have a parent, children and text nodes (`childNodes`:
 * strings appended become text nodes, `textContent` reads them all), classes, a dataset, a title,
 * options, simple selectors and listeners. Nothing parses markup.
 * `installDom()` puts `document.createElement` and the few other globals in place where they are
 * missing, so a test's own fakes win. Moved from the client's `tests/js/dom.mjs`, which uses it.
 */
import "./env.js";

import { canvasOnlyCreateElement, fakeCanvas } from "./canvas.js";

/** A text node: what `append("text")` and `textContent = "text"` put into an element. */
export class Text {
  constructor(text) {
    this.nodeType = 3;
    this.textContent = String(text);
    this.parentElement = null;
  }
  get data() { return this.textContent; }
  remove() { detach(this); }
}

/** Take `node` out of its parent's child nodes, if it has a parent. */
function detach(node) {
  const parent = node.parentElement;
  if (!parent) return;
  parent.childNodes.splice(parent.childNodes.indexOf(node), 1);
  node.parentElement = null;
}

/** Nodes as the DOM inserts them: a string becomes a text node, an element leaves its old place. */
function adopt(parent, nodes) {
  return nodes.map((node) => {
    const adopted = node instanceof Element || node instanceof Text ? node : new Text(node);
    detach(adopted);
    adopted.parentElement = parent;
    return adopted;
  });
}

/** An element: a parent, children, text nodes, classes, options, simple selectors and listeners. */
export class Element {
  constructor(tag) {
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    /** @type {(Element | Text)[]} */
    this.childNodes = [];
    this.parentElement = null;
    this.attributes = {};
    this.dataset = {};
    this.style = { setProperty() {} };
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.indeterminate = false;
    this.id = "";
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
  /** The child elements, without the text nodes. */
  get children() { return /** @type {Element[]} */ (this.childNodes.filter((node) => node instanceof Element)); }
  /** All the text inside, as the DOM reads it. Setting it replaces the content with one text node. */
  get textContent() { return this.childNodes.map((node) => node.textContent).join(""); }
  set textContent(value) {
    for (const node of this.childNodes) node.parentElement = null;
    const text = value === null || value === undefined ? "" : String(value);
    this.childNodes = text === "" ? [] : adopt(this, [text]);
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
  append(...nodes) { this.childNodes.push(...adopt(this, nodes)); }
  prepend(...nodes) { this.childNodes.unshift(...adopt(this, nodes)); }
  insertBefore(node, before) {
    if (!before) {
      this.append(node);
      return node;
    }
    const [adopted] = adopt(this, [node]);
    this.childNodes.splice(this.childNodes.indexOf(before), 0, adopted);
    return node;
  }
  after(...nodes) {
    const parent = this.parentElement;
    if (!parent) return;
    const adopted = adopt(parent, nodes);
    parent.childNodes.splice(parent.childNodes.indexOf(this) + 1, 0, ...adopted);
  }
  replaceChildren(...nodes) {
    for (const node of this.childNodes) node.parentElement = null;
    this.childNodes = [];
    this.append(...nodes);
  }
  remove() { detach(this); }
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
