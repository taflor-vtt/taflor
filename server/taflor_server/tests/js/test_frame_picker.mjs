// The Inspector's frame picker (FramePicker.js): the order of its choices, where the arrow keys
// move in its menu and where the menu opens in the Inspector's layouts.
import assert from "node:assert/strict";
import test from "node:test";

globalThis.document ??= { documentElement: { lang: "en" } };

const { FRAME_COLUMNS, frameChoices, MENU_MIN_WIDTH, MENU_WIDTH, nextIndex, placeMenu } = await import("../../static/table/js/FramePicker.js");
const { tokenFrameIds } = await import("../../static/table/js/objects/tokenFrames.js");
const { startBundled } = await import("./bundled.mjs");

/** Start a bundled frame plugin as the page does; returns what stops it again. @param {string} id */
async function startFramePlugin(id) {
  const [mounted] = await startBundled(id);
  return () => mounted.unmount();
}

test("Standard comes first, then every registered frame once: the core's, then the plugins'", async (t) => {
  assert.deepEqual(frameChoices(), ["", "classic"]);
  t.after(await startFramePlugin("token-frames"));
  t.after(await startFramePlugin("sea-pack"));
  const choices = frameChoices();
  assert.equal(choices[0], "");
  assert.deepEqual(choices.slice(1), tokenFrameIds());
  assert.equal(new Set(choices).size, 32);
  assert.deepEqual(choices.slice(2, 4), ["token-frames:vine", "token-frames:wood"]);
  assert.deepEqual(choices.slice(-5), ["sea-pack:helm", "sea-pack:porthole", "sea-pack:lifebuoy", "sea-pack:compassrose", "sea-pack:waves"]);
});

test("the arrow keys: Standard spans the menu above a grid of the frames", () => {
  const count = 32; // Standard and 31 frames, 4 to a row
  const columns = FRAME_COLUMNS;
  // From Standard down or right to the first frame; up and left stay.
  assert.equal(nextIndex(0, "ArrowDown", count), 1);
  assert.equal(nextIndex(0, "ArrowRight", count), 1);
  assert.equal(nextIndex(0, "ArrowUp", count), 0);
  assert.equal(nextIndex(0, "ArrowLeft", count), 0);
  // In the grid: a row down, a row up, and from the first row up to Standard.
  assert.equal(nextIndex(1, "ArrowDown", count), 1 + columns);
  assert.equal(nextIndex(1 + columns, "ArrowUp", count), 1);
  assert.equal(nextIndex(3, "ArrowUp", count), 0);
  assert.equal(nextIndex(1, "ArrowLeft", count), 0, "left from the first frame is Standard");
  assert.equal(nextIndex(7, "ArrowRight", count), 8);
  assert.equal(nextIndex(count - 1, "ArrowRight", count), count - 1);
  // The last row is short (31 = 7 rows of 4 and 3): down from above its end reaches the last
  // frame, down in the last row stays.
  assert.equal(nextIndex(28, "ArrowDown", count), 31, "the fourth column has no frame below");
  assert.equal(nextIndex(27, "ArrowDown", count), 31);
  assert.equal(nextIndex(26, "ArrowDown", count), 30);
  assert.equal(nextIndex(31, "ArrowDown", count), 31);
  assert.equal(nextIndex(30, "ArrowUp", count), 26);
  // With three to a row (a phone): the same moves by three.
  assert.equal(nextIndex(4, "ArrowDown", count, 3), 7);
  assert.equal(nextIndex(3, "ArrowUp", count, 3), 0);
  assert.equal(nextIndex(12, "Home", count), 0);
  assert.equal(nextIndex(12, "End", count), 31);
  assert.equal(nextIndex(12, "a", count), null);
  assert.equal(nextIndex(12, "Enter", count), null, "Enter and Space are the buttons' own");
});

const box = (left, top, right, bottom) => ({ left, top, right, bottom });

test("on a wide screen the menu opens left of the Inspector, level with the button", () => {
  // 1270 x 900: the Inspector at the right edge (240 px), the frame button 300 px down.
  const place = placeMenu({
    button: box(1026, 300, 1244, 346), panel: box(1014, 64, 1254, 760),
    width: 1270, height: 900, top: 64, bottom: 836, menuHeight: 520,
  });
  assert.equal(place.side, "left");
  assert.equal(place.left + place.width, 1014 - 10, "a gap before the panel");
  assert.equal(place.width, MENU_WIDTH);
  assert.equal(place.top, 292);
  assert.ok(place.top + Math.min(520, place.maxHeight) <= 836, "above the HUD bar");
});

test("near the bottom, or on a low window, the menu moves up and scrolls, never onto the HUD bar", () => {
  // 1024 x 700 with the dice log under the Inspector: it is shorter and scrolled, the button low.
  const low = placeMenu({
    button: box(780, 560, 998, 606), panel: box(768, 64, 1008, 400),
    width: 1024, height: 700, top: 64, bottom: 636, menuHeight: 520,
  });
  assert.equal(low.side, "left");
  assert.equal(low.top, 636 - 520, "moved up to end at the HUD clearance");
  const tiny = placeMenu({
    button: box(780, 560, 998, 606), panel: box(768, 64, 1008, 400),
    width: 1024, height: 500, top: 64, bottom: 436, menuHeight: 520,
  });
  assert.equal(tiny.top, 64);
  assert.equal(tiny.maxHeight, 436 - 64, "it scrolls in the room there is");
});

test("beside the character panel the menu gets narrower before it leaves the side", () => {
  // 1024 x 768 with the character panel: the Inspector left of it, 348 px from the left edge.
  const narrow = placeMenu({
    button: box(361, 376, 575, 422), panel: box(348, 64, 588, 423),
    width: 1024, height: 768, top: 64, bottom: 704, menuHeight: 520,
  });
  assert.equal(narrow.side, "left");
  assert.equal(narrow.left, 12, "as wide as the room left of the Inspector");
  assert.ok(narrow.width >= MENU_MIN_WIDTH && narrow.width < MENU_WIDTH);
  // Less room than four frames need: over the panel's column instead.
  const over = placeMenu({
    button: box(161, 376, 375, 422), panel: box(148, 64, 388, 423),
    width: 824, height: 768, top: 64, bottom: 704, menuHeight: 520,
  });
  assert.notEqual(over.side, "left");
});

test("on a phone the menu opens over the bottom sheet, above the button, within the screen", () => {
  // 390 x 844: the sheet spans the width above the HUD bar; the button in its lower half.
  const place = placeMenu({
    button: box(28, 640, 362, 686), panel: box(16, 420, 374, 780),
    width: 390, height: 844, top: 64, bottom: 780, menuHeight: 600,
  });
  assert.equal(place.side, "above");
  assert.ok(place.left >= 12 && place.left + place.width <= 390 - 12);
  assert.equal(place.top + Math.min(600, place.maxHeight), 640 - 10, "ends just above the button");
  assert.equal(place.maxHeight, 640 - 10 - 64);
  // Its label ("Frame") above the button stays in sight: the menu ends above the whole field.
  const labelled = placeMenu({
    button: box(28, 640, 362, 686), field: box(28, 618, 362, 686), panel: box(16, 420, 374, 780),
    width: 390, height: 844, top: 64, bottom: 780, menuHeight: 600,
  });
  assert.equal(labelled.top + Math.min(600, labelled.maxHeight), 618 - 10);
  // With the button high in the sheet (scrolled to the top), there is more room below it.
  const high = placeMenu({
    button: box(28, 130, 362, 176), panel: box(16, 110, 374, 470),
    width: 390, height: 844, top: 64, bottom: 780, menuHeight: 600,
  });
  assert.equal(high.side, "below");
  assert.equal(high.top, 186);
  assert.equal(high.maxHeight, 780 - 186);
});
