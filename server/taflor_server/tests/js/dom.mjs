// A small DOM for the node client tests that build panels (the inspector, drawers): the testkit's
// Element (testkit/src/dom.js) and the globals they touch, set here whatever was there before. A
// helper module, not a test (test_js_clients.py's HELPERS). Importing it installs the globals.
import { Element } from "../../../../testkit/src/dom.js";

export { Element };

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

