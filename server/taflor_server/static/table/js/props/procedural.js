// @ts-check
import { registries, RegistryError } from "../plugins/registry.js";

/**
 * The procedural props: three.js builders that plugins register in the `props` registry (the
 * bundled `props-basic` its candle and lamp), by the id a prop definition names as `procedural`
 * (`TableProp.procedural` on the server). A prop whose builder is missing (the plugin is off, a
 * newer id) draws as a neutral placeholder of its size.
 *
 * A builder creates its geometries and materials only once nothing can fail anymore: what it
 * made before throwing is not disposed.
 */

/**
 * @typedef {Object} ProceduralBuilt
 * @property {any} object  a three.js object in metres, y up, standing on y = 0
 * @property {any} anchor  where the prop's light sits
 * @property {(n: number) => void} flicker  takes a noise value in -1…1
 */

/**
 * @typedef {Object} PropBuilderDef
 * @property {Record<string, string>} [name]  by language
 * @property {(THREE: any) => ProceduralBuilt} procedural
 */

/** @returns {import("../plugins/registry.js").Registry<PropBuilderDef>} */
export function propRegistry() {
  return /** @type {any} */ (registries.registry("props"));
}

// A def's builder, if it has one, is a function (a prop without one is a model, §7.6).
propRegistry().addCheck((def) => {
  if (!def || typeof def !== "object") throw new RegistryError("a prop is an object");
  if ("procedural" in def && typeof def.procedural !== "function") throw new RegistryError("a prop's procedural is a builder function");
});

/**
 * The builder registered for a procedural id, or null.
 * @param {unknown} id
 * @returns {((THREE: any) => ProceduralBuilt) | null}
 */
export function proceduralBuilder(id) {
  const def = typeof id === "string" ? propRegistry().get(id) : undefined;
  return typeof def?.procedural === "function" ? def.procedural : null;
}

/**
 * Build a procedural prop: its plugin's builder, else (or if that fails or returns something
 * else than a built prop) the placeholder. A plugin's `flicker` that throws stops flickering
 * (once warned), so the other props' flicker goes on.
 * @param {any} THREE
 * @param {string} id
 * @param {number} size  the prop's longest horizontal extent in metres
 * @returns {ProceduralBuilt}
 */
export function buildProcedural(THREE, id, size) {
  const build = proceduralBuilder(id);
  if (build) {
    try {
      const built = build(THREE);
      if (isBuilt(built)) return guarded(built, id);
      // Not a whole build: what it made of a scene object still goes.
      const partial = /** @type {any} */ (built);
      if (partial?.object?.isObject3D) disposeAll(partial.object);
      console.warn("[table] prop builder returned no {object, anchor, flicker}", id);
    } catch (error) {
      console.warn("[table] prop builder failed", id, error);
    }
  }
  return buildPlaceholder(THREE, size);
}

/**
 * Whether a builder's result is a built prop: a three.js object, a vector and a function.
 * @param {any} built
 * @returns {built is ProceduralBuilt}
 */
function isBuilt(built) {
  return (
    !!built &&
    typeof built === "object" &&
    built.object?.isObject3D === true &&
    built.anchor?.isVector3 === true &&
    typeof built.flicker === "function"
  );
}

/**
 * Free what a refused build made.
 * @param {any} object
 */
function disposeAll(object) {
  object.traverse((/** @type {any} */ child) => {
    child.geometry?.dispose?.();
    for (const material of [child.material].flat()) material?.dispose?.();
  });
}

/**
 * The built prop with a flicker that never throws: the first error is reported, then it rests.
 * @param {ProceduralBuilt} built
 * @param {string} id
 * @returns {ProceduralBuilt}
 */
function guarded(built, id) {
  const flicker = built.flicker;
  let broken = false;
  return {
    object: built.object,
    anchor: built.anchor,
    flicker: (n) => {
      if (broken) return;
      try {
        flicker(n);
      } catch (error) {
        broken = true;
        console.warn("[table] prop flicker failed", id, error);
      }
    },
  };
}

/**
 * A stand-in for a prop nobody can build: a plain grey drum of the prop's size, without light
 * of its own and without flicker.
 * @param {any} THREE
 * @param {number} size
 * @returns {ProceduralBuilt}
 */
export function buildPlaceholder(THREE, size) {
  const extent = Number.isFinite(size) && size > 0 ? size : 0.3;
  const height = extent * 0.5;
  const material = new THREE.MeshStandardMaterial({ color: 0x8a9099, roughness: 0.8, metalness: 0.05 });
  const drum = new THREE.Mesh(new THREE.CylinderGeometry(extent * 0.42, extent * 0.5, height, 24), material);
  drum.position.y = height / 2;
  const group = new THREE.Group();
  group.add(drum);
  return { object: group, anchor: new THREE.Vector3(0, height, 0), flicker: () => {} };
}
