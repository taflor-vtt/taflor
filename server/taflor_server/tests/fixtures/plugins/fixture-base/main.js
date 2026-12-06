// The fixture plugin of tests/test_bundled.py and js/test_loader.mjs: it registers its kind.
export default {
  /** @param {any} ctx */
  activate(ctx) {
    ctx.registry.objectKinds.register("lantern", { layer: "objects" });
  },
};
