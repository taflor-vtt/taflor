// A small DOM for the node client tests that build panels (the inspector, drawers): elements with
// a parent, classes, options, simple selectors and listeners, and the globals they touch. A helper
// module, not a test (test_js_clients.py's HELPERS). Importing it installs the globals.
/** Enough DOM for the inspector: elements with a parent, classes, options and listeners. */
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
globalThis.document = /** @type {any} */ ({
  documentElement: { lang: "en" },
  activeElement: null,
  body: new Element("body"),
  createElement: (tag) => new Element(tag),
  createElementNS: (_ns, tag) => new Element(tag),
  addEventListener() {},
  removeEventListener() {},
});
globalThis.window = /** @type {any} */ ({
  addEventListener() {}, removeEventListener() {}, setTimeout: () => 0, clearTimeout() {},
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
});
globalThis.requestAnimationFrame = () => 0;
globalThis.Option = function Option(text = "", value = text) {
  const option = new Element("option");
  option.textContent = text;
  option.value = value;
  return option;
};

