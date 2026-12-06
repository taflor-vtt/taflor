// @ts-check
/**
 * Work that follows a registry's "change" once per batch instead of once per entry. A plugin's
 * `activate` registers all its entries in one go (token-frames: 25 frames), and the page builds
 * its panels before the plugins start: a listener that rebuilt a grid on every `register` built
 * it 25 times over, for a panel nobody had opened yet (S5-L).
 */

/**
 * `fn`, run once after the calls of one batch (one task: a plugin's `activate`), in a microtask
 * after the last of them.
 * @param {() => void} fn
 * @returns {() => void}
 */
export function perBatch(fn) {
  let queued = false;
  return () => {
    if (queued) return;
    queued = true;
    queueMicrotask(() => {
      queued = false;
      fn();
    });
  };
}

/**
 * Whether `element` shows: on the page (where the DOM can tell) and under no hidden ancestor.
 * @param {HTMLElement} element
 */
export function isShown(element) {
  if (element.isConnected === false) return false;
  for (let node = /** @type {HTMLElement | null} */ (element); node; node = node.parentElement) {
    if (node.hidden) return false;
  }
  return true;
}

/**
 * A part of a panel filled from registries, built only when it shows. A change while the part
 * is hidden only marks it stale, and the panel fills it when it shows next (`flush`). A change
 * while it shows runs `refresh` once per batch of changes, as before.
 */
export class LazyFill {
  /**
   * @param {() => void} fill  builds the part from the registries
   * @param {{shown: () => boolean, refresh?: () => void}} options  `shown`: whether the part
   *   shows; `refresh`: what a change while it shows does (by default `flush`, a panel may
   *   also show its values again)
   */
  constructor(fill, { shown, refresh }) {
    this._fill = fill;
    /** Whether the registries changed since the last fill (nothing is filled at first). */
    this.stale = true;
    const later = perBatch(() => {
      if (this.stale && shown()) (refresh ?? (() => this.flush()))();
    });
    /** The registry's "change" listener. */
    this.changed = () => {
      this.stale = true;
      if (shown()) later();
    };
  }

  /** Fill the part if the registries changed since the last fill. */
  flush() {
    if (!this.stale) return;
    this.stale = false;
    this._fill();
  }
}
