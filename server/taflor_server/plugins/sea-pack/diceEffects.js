// @ts-check
/**
 * sea-pack's dice effects (tidal wave, cannon fire, doubloons) with their animations, in the group
 * `sea-pack:dice-seafaring`.
 *
 * The few helpers they share with the `dice-effects` plugin's effects are copies here, so neither
 * imports the other.
 */

/** @typedef {import("../../static/table/js/DiceEffects.js").EffectContext} EffectContext */
/** @typedef {import("../../static/table/js/DiceEffects.js").DiceEffect} DiceEffect */

/** @type {CanvasRenderingContext2D | null | undefined} */
let colorParser;

/**
 * A CSS colour (hex, `hsl()`, …) as `[r, g, b]`, or null when it is no colour.
 * @param {string} color
 * @returns {[number, number, number] | null}
 */
function rgb(color) {
  if (colorParser === undefined) colorParser = document.createElement("canvas").getContext("2d");
  if (!colorParser) return null;
  // The canvas reads any CSS colour and gives an opaque one back as #rrggbb.
  colorParser.fillStyle = "#010203";
  colorParser.fillStyle = color;
  const value = String(colorParser.fillStyle);
  if (!/^#[0-9a-f]{6}$/i.test(value) || (value === "#010203" && color.toLowerCase() !== "#010203")) return null;
  const number = parseInt(value.slice(1), 16);
  return [(number >> 16) & 255, (number >> 8) & 255, number & 255];
}

/**
 * `base` mixed towards white (`amount` > 0) or black (< 0), as #rrggbb.
 * @param {string} base
 * @param {number} amount  -1…1
 */
function mixColor(base, amount) {
  const channels = rgb(base);
  if (!channels) return base;
  const target = amount > 0 ? 255 : 0;
  const share = Math.abs(amount);
  return `#${channels.map((channel) => Math.round(channel + (target - channel) * share).toString(16).padStart(2, "0")).join("")}`;
}

/**
 * @param {EffectContext} context
 * @param {string} className
 */
function fxElement(context, className) {
  const element = document.createElement("div");
  element.className = className;
  element.dataset.event = context.event;
  context.layer.append(element);
  return element;
}

/**
 * A coloured ring around the die; `ms` 0 shows it still for a moment.
 * @param {EffectContext} context
 * @param {number} ms
 */
function ring(context, ms) {
  const element = fxElement(context, "dice-fx dice-fx--ring");
  const size = context.size * 1.9;
  Object.assign(element.style, {
    left: `${context.x - size / 2}px`,
    top: `${context.y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    color: context.color,
  });
  const keyframes = ms
    ? [{ opacity: 0.95, transform: "scale(0.6)" }, { opacity: 0, transform: "scale(1.5)" }]
    : [{ opacity: 0.9 }, { opacity: 0.9, offset: 0.7 }, { opacity: 0 }];
  element.animate(keyframes, { duration: ms || 1200, easing: "ease-out" }).finished.then(() => element.remove(), () => element.remove());
}

/**
 * Animate an effect element and remove it when done.
 * @param {Element} element
 * @param {Keyframe[]} keyframes
 * @param {KeyframeAnimationOptions} options
 */
function play(element, keyframes, options) {
  element.animate(keyframes, options).finished.then(() => element.remove(), () => element.remove());
}

/**
 * An element of `size` px centred on the die.
 * @param {EffectContext} context
 * @param {string} className
 * @param {number} size
 */
function centred(context, className, size) {
  const element = fxElement(context, className);
  Object.assign(element.style, {
    left: `${context.x - size / 2}px`,
    top: `${context.y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    color: context.color,
  });
  return element;
}

/** Counts SVG gradients, so that dice playing at once never share an id. */
let gradientCount = 0;

/** @param {string} name  a fresh element id for an effect's SVG gradient */
function gradientId(name) {
  gradientCount += 1;
  return `dice-fx-${name}-${gradientCount}`;
}

/**
 * An SVG of `size` px centred on the die, its viewBox 100×100; styled inline so the effect
 * needs no stylesheet of its own.
 * @param {EffectContext} context
 * @param {number} size
 * @param {string} body  SVG content
 */
function centredSvg(context, size, body) {
  const element = centred(context, "dice-fx", size);
  element.innerHTML = `<svg viewBox="0 0 100 100" width="100%" height="100%" overflow="visible" aria-hidden="true">${body}</svg>`;
  return element;
}

/** A four-pointed star in a 100×100 box. */
const STAR_PATH = "M50 4 C54 38 62 46 96 50 C62 54 54 62 50 96 C46 62 38 54 4 50 C38 46 46 38 50 4Z";

/**
 * A point at `angle` and `radius` from the die's centre.
 * @param {number} angle  radians
 * @param {number} radius
 * @returns {[number, number]}
 */
function polar(angle, radius) {
  return [Math.cos(angle) * radius, Math.sin(angle) * radius];
}

/**
 * Fade a still element in, hold it and fade it out: the reduced form of the seafaring effects,
 * which keeps their picture but drops the motion.
 * @param {Element} element
 * @param {number} [delay]
 */
function still(element, delay = 0) {
  play(element, [{ opacity: 0 }, { opacity: 1, offset: 0.15 }, { opacity: 1, offset: 0.7 }, { opacity: 0 }], {
    duration: 1400,
    delay,
    easing: "ease-out",
    fill: "backwards",
  });
}

/**
 * The water's three tones, top to bottom: the sea's own blues, or the roller's colour.
 * @param {EffectContext} context
 */
function waterTones(context) {
  return context.tinted
    ? [mixColor(context.color, 0.65), context.color, mixColor(context.color, -0.5)]
    : ["#8fe3f2", "#1f93bd", "#0a4566"];
}

/**
 * A ring of foam blobs in a 100×100 box, round the die.
 * @param {string} rim  colour of the blobs' faint rim
 */
function foamRing(rim) {
  let blobs = "";
  for (let index = 0; index < 22; index++) {
    const angle = (index / 22) * Math.PI * 2 + Math.random() * 0.2;
    const radius = 34 + Math.random() * 6;
    const [x, y] = polar(angle, radius);
    blobs += `<circle cx="${(50 + x).toFixed(1)}" cy="${(50 + y).toFixed(1)}" r="${(3 + Math.random() * 4).toFixed(1)}"/>`;
  }
  return (
    `<g fill="#ffffff" fill-opacity="0.85" stroke="${rim}" stroke-opacity="0.5" stroke-width="0.8">${blobs}</g>` +
    `<circle cx="50" cy="50" r="37" fill="none" stroke="#ffffff" stroke-opacity="0.6" stroke-width="2.4" stroke-dasharray="6 3 2 3"/>`
  );
}

/**
 * Spray: drops thrown up and out of the crash, falling back under their weight.
 * @param {EffectContext} context
 * @param {string} color
 * @param {number} delay  ms
 */
function spray(context, color, delay) {
  for (let index = 0; index < 16; index++) {
    const drop = fxElement(context, "dice-fx");
    const dot = Math.max(3, context.size * (0.07 + Math.random() * 0.07));
    Object.assign(drop.style, {
      left: `${context.x}px`,
      top: `${context.y}px`,
      width: `${dot}px`,
      height: `${dot}px`,
      borderRadius: "50%",
      background: `radial-gradient(circle at 35% 30%, #ffffff 0, ${color} 75%)`,
      boxShadow: `0 0 ${Math.round(dot * 0.6)}px rgba(255, 255, 255, 0.6)`,
    });
    const angle = -Math.PI / 2 + (Math.random() - 0.5) * 2.6;
    const speed = context.size * (1.4 + Math.random() * 1.2);
    /** @type {Keyframe[]} */
    const frames = [];
    for (let step = 0; step <= 5; step++) {
      const t = step / 5;
      const x = Math.cos(angle) * speed * t;
      const y = Math.sin(angle) * speed * t + context.size * 1.8 * t * t;
      frames.push({ transform: `translate(-50%, -50%) translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) scale(${(1 - t * 0.5).toFixed(2)})`, opacity: t < 0.6 ? 1 : (1 - t) * 2.5 });
    }
    play(drop, frames, { duration: 700 + Math.random() * 300, delay: delay + Math.random() * 120, easing: "linear", fill: "backwards" });
  }
}

/**
 * Foam along a crest in a 100×100 box: overlapping white blobs of varied size along a cubic
 * Bézier, with a soft white haze under them.
 * @param {[number, number][]} curve  the four points of the crest's Bézier
 * @param {number} count
 * @param {number} big  the largest blob's radius
 */
function foamCrest(curve, count, big) {
  const [[x0, y0], [x1, y1], [x2, y2], [x3, y3]] = curve;
  /** @param {number} t @param {number} a @param {number} b @param {number} c @param {number} d */
  const bezier = (t, a, b, c, d) => (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d;
  let blobs = "";
  for (let index = 0; index < count; index++) {
    const t = index / (count - 1);
    // Thicker foam towards the lip, where the water tumbles.
    const radius = big * (0.35 + 0.65 * t) * (0.45 + Math.random() * 0.7);
    const x = bezier(t, x0, x1, x2, x3) + (Math.random() - 0.5) * big;
    const y = bezier(t, y0, y1, y2, y3) + (Math.random() - 0.5) * big;
    blobs += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${radius.toFixed(1)}" fill-opacity="${(0.75 + Math.random() * 0.25).toFixed(2)}"/>`;
  }
  const path = `M${x0} ${y0}C${x1} ${y1} ${x2} ${y2} ${x3} ${y3}`;
  return (
    `<path d="${path}" fill="none" stroke="#ffffff" stroke-opacity="0.45" stroke-width="${(big * 3).toFixed(1)}" stroke-linecap="round"/>` +
    `<g fill="#ffffff">${blobs}</g>`
  );
}

/**
 * A puff of churned foam: white at its heart, the water's light tone at its edge.
 * @param {EffectContext} context
 * @param {number} size  px
 * @param {number} x  centre in layer coordinates
 * @param {number} y
 * @param {string} light
 */
function foamPuff(context, size, x, y, light) {
  const puff = fxElement(context, "dice-fx");
  Object.assign(puff.style, {
    left: `${x - size / 2}px`,
    top: `${y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    borderRadius: "50%",
    background: `radial-gradient(circle at 42% 38%, rgba(255, 255, 255, 0.85) 0, rgba(255, 255, 255, 0.45) 35%, color-mix(in srgb, ${light} 35%, transparent) 55%, transparent 70%)`,
  });
  return puff;
}

/** @param {EffectContext} context */
function tidalWave(context) {
  const [light, middle, deep] = waterTones(context);
  const tube = mixColor(deep, -0.45);
  const water = gradientId("water");
  const swell = gradientId("swell");
  const glass = gradientId("glass");
  const size = context.size * 5;
  const depth = `drop-shadow(0 ${Math.round(context.size * 0.08)}px ${Math.round(context.size * 0.08)}px rgba(0, 25, 45, 0.5))`;
  // Behind: a darker swell with lace on its back, which lags behind the breaker.
  const back = centredSvg(
    context,
    size,
    `<defs><linearGradient id="${swell}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${middle}"/><stop offset="1" stop-color="${tube}"/></linearGradient></defs>` +
      `<path d="M-6 88C10 86 24 78 38 70C52 62 64 60 76 64C86 67 96 74 106 80V92H-6Z" fill="url(#${swell})" fill-opacity="0.8"/>` +
      `<path d="M2 86C14 83 26 77 38 71M30 80C40 74 52 68 62 66M58 70C70 66 82 68 92 74" fill="none" stroke="#ffffff" stroke-opacity="0.45" stroke-width="0.9" stroke-linecap="round" stroke-dasharray="5 2 1 2"/>` +
      foamCrest([[30, 74], [48, 64], [64, 60], [82, 66]], 18, 2),
  );
  back.style.filter = depth;
  // In front: the breaker, its face lit through the thin lip, the tube dark under the curl, and
  // foam tumbling along the crest.
  const front = centredSvg(
    context,
    size,
    `<defs><linearGradient id="${water}" x1="0" y1="0.25" x2="0" y2="1"><stop offset="0" stop-color="${light}"/><stop offset="0.4" stop-color="${middle}"/><stop offset="1" stop-color="${deep}"/></linearGradient>` +
      `<linearGradient id="${glass}" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="${light}" stop-opacity="0"/><stop offset="1" stop-color="#ffffff" stop-opacity="0.75"/></linearGradient></defs>` +
      `<path d="M0 86C14 84 28 76 40 64C52 51 62 38 76 32C88 27 97 35 96 45C95 52 89 56 85 52C82 49 84 45 87 46C80 42 72 48 69 58C66 68 68 78 74 86Z" fill="url(#${water})"/>` +
      `<path d="M87 46C80 42 72 48 69 58C67 65 69 72 72 78C74 66 79 55 87 50Z" fill="${tube}" fill-opacity="0.75"/>` +
      `<path d="M76 32C64 38 54 50 46 62C56 54 66 47 76 44C82 42 88 41 92 41C90 35 84 31 76 32Z" fill="url(#${glass})"/>` +
      `<path d="M8 84C18 81 28 75 36 67M16 86C26 82 34 77 42 70M44 74C52 66 58 60 64 56" fill="none" stroke="#ffffff" stroke-opacity="0.4" stroke-width="0.8" stroke-linecap="round" stroke-dasharray="6 2 2 3"/>` +
      foamCrest([[40, 64], [56, 44], [80, 24], [95, 42]], 30, 3.6) +
      foamCrest([[94, 46], [94, 52], [88, 56], [85, 51]], 9, 2.8) +
      foamCrest([[-4, 87], [20, 84], [50, 89], [78, 86]], 26, 2) +
      `<g fill="#ffffff" fill-opacity="0.85"><circle cx="99" cy="38" r="1.2"/><circle cx="102" cy="44" r="0.9"/><circle cx="97" cy="31" r="0.8"/><circle cx="104" cy="36" r="0.6"/><circle cx="90" cy="27" r="0.9"/></g>`,
  );
  front.style.filter = `${depth} drop-shadow(0 0 ${Math.max(2, Math.round(context.size * 0.05))}px ${context.color})`;
  // Both come in from the left or the right, rear up over the die and break onto it; the swell
  // behind moves less, so the water has depth.
  const from = Math.random() < 0.5 ? -1 : 1;
  const flip = from < 0 ? 1 : -1;
  const lift = context.size * 0.6;
  for (const [element, reach, delay] of /** @type {[HTMLElement, number, number][]} */ ([[back, 0.65, 60], [front, 1, 0]])) {
    play(
      element,
      [
        { opacity: 0, transform: `translate(${from * context.size * 1.4 * reach}px, ${lift}px) scale(${flip * 0.7}, 0.35)` },
        { opacity: 1, transform: `translate(${from * context.size * 0.7 * reach}px, ${lift * 0.5}px) scale(${flip * 0.9}, 0.8)`, offset: 0.25 },
        { opacity: 1, transform: `translate(${from * context.size * 0.15 * reach}px, 0px) scale(${flip}, ${reach === 1 ? 1.05 : 0.9})`, offset: 0.45 },
        { opacity: 0.55, transform: `translate(${-from * context.size * 0.3 * reach}px, ${lift * 0.4}px) scale(${flip * 1.1}, 0.5)`, offset: 0.62 },
        { opacity: 0, transform: `translate(${-from * context.size * 0.5 * reach}px, ${lift * 0.6}px) scale(${flip * 1.15}, 0.25)` },
      ],
      { duration: 1100, delay, easing: "cubic-bezier(0.4, 0, 0.6, 1)", fill: "backwards" },
    );
  }
  // The crash: a sheet of water and a ring of foam spreading from the die, churned foam boiling
  // up round it, and the spray.
  const sheet = centred(context, "dice-fx", context.size * 2.6);
  Object.assign(sheet.style, {
    borderRadius: "50%",
    background: `radial-gradient(circle, transparent 38%, ${middle} 55%, ${light} 64%, transparent 72%)`,
    opacity: "0",
  });
  play(sheet, [{ opacity: 0, transform: "scale(0.4)" }, { opacity: 0.85, transform: "scale(0.6)", offset: 0.12 }, { opacity: 0, transform: "scale(1.7)" }], {
    duration: 800,
    delay: 500,
    easing: "cubic-bezier(0.2, 0.7, 0.3, 1)",
    fill: "backwards",
  });
  const foam = centredSvg(context, context.size * 2.4, foamRing(context.color));
  play(
    foam,
    [
      { opacity: 0, transform: "scale(0.45) rotate(0deg)" },
      { opacity: 1, transform: "scale(0.8) rotate(8deg)", offset: 0.25 },
      { opacity: 0, transform: "scale(1.5) rotate(20deg)" },
    ],
    { duration: 950, delay: 540, easing: "cubic-bezier(0.2, 0.7, 0.3, 1)", fill: "backwards" },
  );
  for (let index = 0; index < 8; index++) {
    const puffSize = context.size * (0.55 + Math.random() * 0.35);
    const [dx, dy] = polar((index / 8) * Math.PI * 2 + Math.random() * 0.5, context.size * (0.7 + Math.random() * 0.3));
    // Boiling up round the die rather than over it, so the die stays in view.
    const puff = foamPuff(context, puffSize, context.x + dx * 0.6, context.y + dy * 0.6, light);
    play(
      puff,
      [
        { opacity: 0, transform: "scale(0.4)" },
        { opacity: 0.9, transform: `translate(${(dx * 0.3).toFixed(1)}px, ${(dy * 0.3).toFixed(1)}px) scale(1)`, offset: 0.3 },
        { opacity: 0, transform: `translate(${(dx * 0.9).toFixed(1)}px, ${(dy * 0.9).toFixed(1)}px) scale(1.4)` },
      ],
      { duration: 900 + Math.random() * 250, delay: 480 + Math.random() * 100, easing: "cubic-bezier(0.2, 0.6, 0.4, 1)", fill: "backwards" },
    );
  }
  spray(context, middle, 520);
}

/** @param {EffectContext} context */
function tidalWaveStill(context) {
  const [light, middle] = waterTones(context);
  // A still picture of the crash: the sheet of water, foam heaped round the die, a ring of foam
  // and drops.
  const sheet = centred(context, "dice-fx", context.size * 2.8);
  Object.assign(sheet.style, {
    borderRadius: "50%",
    background: `radial-gradient(circle, transparent 40%, ${middle} 56%, ${light} 63%, transparent 70%)`,
  });
  still(sheet);
  for (let index = 0; index < 7; index++) {
    const puffSize = context.size * (0.6 + (index % 3) * 0.12);
    const [dx, dy] = polar((index / 7) * Math.PI * 2 + 0.2, context.size * 0.85);
    still(foamPuff(context, puffSize, context.x + dx, context.y + dy, light));
  }
  const foam = centredSvg(context, context.size * 2.2, foamRing(context.color));
  foam.style.filter = `drop-shadow(0 0 ${Math.max(2, Math.round(context.size * 0.06))}px ${middle})`;
  still(foam);
  for (let index = 0; index < 7; index++) {
    const drop = fxElement(context, "dice-fx");
    const dot = Math.max(3, context.size * 0.08);
    const [dx, dy] = polar((index / 7) * Math.PI * 2 + 0.4, context.size * 1.35);
    Object.assign(drop.style, {
      left: `${context.x + dx - dot / 2}px`,
      top: `${context.y + dy - dot / 2}px`,
      width: `${dot}px`,
      height: `${dot}px`,
      borderRadius: "50%",
      background: `radial-gradient(circle at 35% 30%, #ffffff 0, ${middle} 75%)`,
    });
    still(drop);
  }
}

/**
 * The flame of a muzzle flash: a ragged star of spikes in a 100×100 box.
 * @param {string} fill
 */
function flashStar(fill) {
  const spikes = 14;
  let points = "";
  for (let index = 0; index < spikes * 2; index++) {
    const angle = (index / (spikes * 2)) * Math.PI * 2;
    const radius = index % 2 ? 14 + Math.random() * 6 : 30 + Math.random() * 18;
    const [x, y] = polar(angle, radius);
    points += `${(50 + x).toFixed(1)},${(50 + y).toFixed(1)} `;
  }
  return `<polygon points="${points.trim()}" fill="${fill}"/>`;
}

/**
 * A puff of powder smoke: light grey with a darker underside, so it reads on any table.
 * @param {EffectContext} context
 * @param {number} size  px
 * @param {number} x  centre in layer coordinates
 * @param {number} y
 */
function smokePuff(context, size, x, y) {
  const puff = fxElement(context, "dice-fx");
  Object.assign(puff.style, {
    left: `${x - size / 2}px`,
    top: `${y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    borderRadius: "50%",
    background:
      "radial-gradient(circle at 38% 32%, rgba(246, 244, 238, 0.95) 0, rgba(206, 202, 194, 0.85) 38%, rgba(128, 124, 118, 0.6) 62%, rgba(90, 88, 84, 0) 72%)",
  });
  return puff;
}

/** @param {EffectContext} context */
function cannonFire(context) {
  const fire = context.tinted ? mixColor(context.color, 0.2) : "#ff7a1a";
  const blaze = gradientId("blaze");
  // The flash: a white-hot core in a ragged star of flame.
  const flash = centredSvg(
    context,
    context.size * 3,
    `<defs><radialGradient id="${blaze}"><stop offset="0" stop-color="#ffffff"/><stop offset="0.3" stop-color="#ffe27a"/>` +
      `<stop offset="0.65" stop-color="${fire}"/><stop offset="1" stop-color="${fire}" stop-opacity="0"/></radialGradient></defs>` +
      flashStar(`url(#${blaze})`),
  );
  flash.style.filter = `drop-shadow(0 0 ${Math.round(context.size * 0.15)}px ${context.color})`;
  play(
    flash,
    [
      { opacity: 1, transform: "scale(0.25) rotate(0deg)" },
      { opacity: 1, transform: "scale(1.1) rotate(10deg)", offset: 0.35 },
      { opacity: 0, transform: "scale(1.3) rotate(14deg)" },
    ],
    { duration: 320, easing: "ease-out" },
  );
  ring(context, 420);
  // The recoil.
  context.shakeTarget.animate(
    [0, 8, -6, 4, -2, 0].map((dy, index) => ({ transform: `translate(${index % 2 ? -2 : 2}px, ${dy}px)` })),
    { duration: 360, easing: "ease-out" },
  );
  // Burning powder flung out.
  for (let index = 0; index < 10; index++) {
    const spark = fxElement(context, "dice-fx");
    const dot = Math.max(2, context.size * 0.05);
    const angle = Math.random() * Math.PI * 2;
    const distance = context.size * (1.3 + Math.random() * 1.2);
    Object.assign(spark.style, {
      left: `${context.x}px`,
      top: `${context.y}px`,
      width: `${dot}px`,
      height: `${dot}px`,
      borderRadius: "50%",
      background: "#fff1b0",
      boxShadow: `0 0 ${Math.round(dot * 2)}px ${fire}`,
    });
    play(
      spark,
      [
        { transform: "translate(-50%, -50%)", opacity: 1 },
        { transform: `translate(calc(-50% + ${(Math.cos(angle) * distance).toFixed(1)}px), calc(-50% + ${(Math.sin(angle) * distance + context.size * 0.4).toFixed(1)}px)) scale(0.3)`, opacity: 0 },
      ],
      { duration: 450 + Math.random() * 250, easing: "cubic-bezier(0.1, 0.7, 0.3, 1)" },
    );
  }
  // Smoke billowing out and drifting off with the wind, growing as it thins.
  const wind = (Math.random() < 0.5 ? -1 : 1) * context.size * 0.6;
  for (let index = 0; index < 9; index++) {
    const size = context.size * (0.8 + Math.random() * 0.5);
    const puff = smokePuff(context, size, context.x, context.y);
    const [dx, dy] = polar((index / 9) * Math.PI * 2 + Math.random() * 0.5, context.size * (0.7 + Math.random() * 0.5));
    const grow = 1.6 + Math.random() * 0.7;
    play(
      puff,
      [
        { opacity: 0, transform: "scale(0.3)" },
        { opacity: 0.95, transform: `translate(${(dx * 0.6).toFixed(1)}px, ${(dy * 0.6).toFixed(1)}px) scale(1)`, offset: 0.2 },
        { opacity: 0.7, transform: `translate(${(dx + wind * 0.5).toFixed(1)}px, ${(dy - context.size * 0.4).toFixed(1)}px) scale(${(grow * 0.8).toFixed(2)})`, offset: 0.6 },
        { opacity: 0, transform: `translate(${(dx + wind).toFixed(1)}px, ${(dy - context.size * 0.9).toFixed(1)}px) scale(${grow.toFixed(2)})` },
      ],
      { duration: 1300 + Math.random() * 300, delay: 60 + Math.random() * 120, easing: "cubic-bezier(0.2, 0.6, 0.4, 1)", fill: "backwards" },
    );
  }
}

/** @param {EffectContext} context */
function cannonFireStill(context) {
  const glow = centred(context, "dice-fx", context.size * 2);
  Object.assign(glow.style, {
    borderRadius: "50%",
    background: `radial-gradient(circle, #fff1b0 0, ${context.tinted ? context.color : "#ff9b3d"} 30%, transparent 68%)`,
  });
  still(glow);
  // A still wreath of smoke round the die.
  for (let index = 0; index < 7; index++) {
    const size = context.size * (0.8 + (index % 3) * 0.15);
    const [dx, dy] = polar((index / 7) * Math.PI * 2 + 0.3, context.size * 1.05);
    still(smokePuff(context, size, context.x + dx, context.y + dy - context.size * 0.1));
  }
}

/**
 * A gold coin (or one in the roller's colour), seen from above.
 * @param {EffectContext} context
 * @param {number} size  px
 */
function coin(context, size) {
  const element = fxElement(context, "dice-fx");
  const [shine, metal, dark] = context.tinted
    ? [mixColor(context.color, 0.75), mixColor(context.color, 0.25), mixColor(context.color, -0.45)]
    : ["#fff4c4", "#e9bd4f", "#8a5d14"];
  Object.assign(element.style, {
    width: `${size}px`,
    height: `${size}px`,
    borderRadius: "50%",
    background: `radial-gradient(circle at 34% 30%, ${shine} 0, ${metal} 38%, ${dark} 100%)`,
    // The milled rim, the ring of beads inside it and a shadow on the table.
    boxShadow: `inset 0 0 0 ${Math.max(1, size * 0.07).toFixed(1)}px ${dark}, inset 0 0 0 ${Math.max(2, size * 0.14).toFixed(1)}px ${shine}, 0 ${Math.max(1, size * 0.08).toFixed(1)}px ${Math.max(1, size * 0.12).toFixed(1)}px rgba(0, 0, 0, 0.45)`,
  });
  return element;
}

/**
 * A glint: a four-pointed white star.
 * @param {EffectContext} context
 * @param {number} x  centre in layer coordinates
 * @param {number} y
 * @param {number} size  px
 */
function glint(context, x, y, size) {
  const element = fxElement(context, "dice-fx");
  Object.assign(element.style, {
    left: `${x - size / 2}px`,
    top: `${y - size / 2}px`,
    width: `${size}px`,
    height: `${size}px`,
    filter: `drop-shadow(0 0 3px ${context.color})`,
  });
  element.innerHTML = `<svg viewBox="0 0 100 100" width="100%" height="100%" aria-hidden="true"><path d="${STAR_PATH}" fill="#ffffff"/></svg>`;
  return element;
}

/** @param {EffectContext} context */
function doubloons(context) {
  ring(context, 420);
  const count = 16;
  for (let index = 0; index < count; index++) {
    const size = context.size * (0.38 + Math.random() * 0.14);
    const piece = coin(context, size);
    Object.assign(piece.style, { left: `${context.x - size / 2}px`, top: `${context.y - size / 2}px` });
    // A fountain: up and out, landing round the die, one small bounce, then lying there.
    const angle = (index / count) * Math.PI * 2 + Math.random() * 0.4;
    const [landX, landY] = polar(angle, context.size * (1 + Math.random() * 0.9));
    const height = context.size * (1.4 + Math.random() * 1.1);
    const flips = 3 + Math.floor(Math.random() * 3);
    const spin = (Math.random() - 0.5) * 120;
    /** @type {Keyframe[]} */
    const frames = [];
    for (let step = 0; step <= 7; step++) {
      const u = step / 7;
      const x = landX * u;
      const y = landY * u - height * 4 * u * (1 - u);
      // The coin turns over and over, showing its edge now and then.
      const turn = Math.cos(u * Math.PI * flips).toFixed(2);
      frames.push({ transform: `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) rotate(${(spin * u).toFixed(0)}deg) scaleX(${turn})`, opacity: 1, offset: u * 0.6 });
    }
    const flat = `translate(${landX.toFixed(1)}px, ${landY.toFixed(1)}px) rotate(${spin.toFixed(0)}deg)`;
    frames.push(
      { transform: `${flat} translateY(${(-context.size * 0.12).toFixed(1)}px) scaleX(0.6)`, opacity: 1, offset: 0.68 },
      { transform: `${flat} scaleX(1)`, opacity: 1, offset: 0.76 },
      { transform: `${flat} scaleX(1)`, opacity: 1, offset: 0.88 },
      { transform: `${flat} scaleX(1)`, opacity: 0 },
    );
    play(piece, frames, { duration: 1500, delay: Math.random() * 120, easing: "linear", fill: "backwards" });
  }
  // Glints on the gold where it has come to rest.
  for (let index = 0; index < 6; index++) {
    const [dx, dy] = polar(Math.random() * Math.PI * 2, context.size * (0.9 + Math.random() * 0.8));
    const twinkle = glint(context, context.x + dx, context.y + dy, context.size * (0.3 + Math.random() * 0.2));
    play(
      twinkle,
      [
        { opacity: 0, transform: "scale(0) rotate(0deg)" },
        { opacity: 1, transform: "scale(1) rotate(45deg)", offset: 0.4 },
        { opacity: 0, transform: "scale(0.2) rotate(90deg)" },
      ],
      { duration: 500, delay: 950 + index * 90 + Math.random() * 80, easing: "ease-out", fill: "backwards" },
    );
  }
}

/** @param {EffectContext} context */
function doubloonsStill(context) {
  // A still scatter of coins round the die, and a few glints on them.
  for (let index = 0; index < 8; index++) {
    const size = context.size * (0.4 + (index % 3) * 0.05);
    const [dx, dy] = polar((index / 8) * Math.PI * 2 + 0.2, context.size * (1.05 + (index % 2) * 0.35));
    const piece = coin(context, size);
    Object.assign(piece.style, { left: `${context.x + dx - size / 2}px`, top: `${context.y + dy - size / 2}px` });
    still(piece);
  }
  for (let index = 0; index < 3; index++) {
    const [dx, dy] = polar((index / 3) * Math.PI * 2 + 0.9, context.size * 1.15);
    still(glint(context, context.x + dx, context.y + dy, context.size * 0.35));
  }
}

/** @type {Record<string, DiceEffect>} */
export const SEA_EFFECTS = {
  // A breaker rolls in, rears over the die and crashes onto it in foam and spray.
  tidalwave: (context) => {
    context.glowDie(1, 1000);
    if (context.reduced) return tidalWaveStill(context);
    tidalWave(context);
  },
  // A cannon's muzzle flash and recoil, burning powder and a billow of smoke.
  cannonfire: (context) => {
    context.glowDie(1.5, 500);
    if (context.reduced) return cannonFireStill(context);
    cannonFire(context);
  },
  // A fountain of gold coins spins up off the die and rains down round it, glinting.
  doubloons: (context) => {
    context.glowDie(1.1, 1000);
    if (context.reduced) return doubloonsStill(context);
    doubloons(context);
  },
};
