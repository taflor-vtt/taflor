// The example of an overlay on images and maps (docs/extending/examples/overlay.md): the names of
// places on a map, always 13 px high on the screen, and a click on a place or its name tells about
// it. Its tests are in tests/test_map_places.mjs.

// The maps the plugin knows, by the object's name, and their places in fractions of the picture.
const MAPS = {
  Kesterby: [
    { id: "lighthouse", x: 0.22, y: 0.18 },
    { id: "harbour", x: 0.61, y: 0.7 },
  ],
};

// A name's size on the screen, and its distance from the place's dot, in CSS px.
const LETTER = 8;
const HEIGHT = 18;
const GAP = 8;
const DOT = 5;

/** @type {import("@taflor/api").Plugin} */
export default {
  activate(ctx) {
    const t = ctx.plugin.t;
    ctx.ui.imageOverlay({
      id: "places",
      kinds: ["map"],
      match: (object) => Object.hasOwn(MAPS, object.name),
      mount(el, overlay) {
        const places = MAPS[overlay.object.name].map((place) => {
          const label = t(`place.${place.id}`);
          const width = label.length * LETTER;
          const mark = document.createElement("div");
          mark.style.cssText = `position: absolute; left: ${place.x * 100}%; top: ${place.y * 100}%; transform-origin: 0 0;`;
          const dot = document.createElement("div");
          dot.style.cssText = `position: absolute; left: ${-DOT}px; top: ${-DOT}px; width: ${2 * DOT}px; height: ${2 * DOT}px; border-radius: 50%; background: #a3301c;`;
          const name = document.createElement("div");
          name.style.cssText = `position: absolute; left: ${GAP}px; top: ${-HEIGHT / 2}px; width: ${width}px; font: 13px/${HEIGHT}px sans-serif; text-align: center; white-space: nowrap; color: #222; background: #fffc;`;
          name.textContent = label;
          mark.append(dot, name);
          el.append(mark);
          return { ...place, label, width, mark };
        });
        return {
          // The camera came to rest at another zoom, or the map changed its size: the element's px
          // are the world's, so each name is scaled back, and the boxes take its size in fractions.
          update({ scale, width, height }) {
            for (const { mark } of places) mark.style.transform = `scale(${1 / scale})`;
            const box = (place, x, y, w, h) => ({
              x: place.x + x / scale / width,
              y: place.y + y / scale / height,
              width: w / scale / width,
              height: h / scale / height,
            });
            overlay.setPoints(places.map((place) => ({
              id: place.id,
              x: place.x,
              y: place.y,
              label: place.label,
              boxes: [box(place, -DOT, -DOT, 2 * DOT, 2 * DOT), box(place, GAP, -HEIGHT / 2, place.width, HEIGHT)],
            })));
          },
          click(point) {
            ctx.ui.notify(t("seen", { place: point.label }));
          },
          hover(point) {
            for (const { id, mark } of places) mark.style.opacity = !point || point.id === id ? "" : "0.5";
          },
        };
      },
    });
  },
};
