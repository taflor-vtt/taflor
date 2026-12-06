// The start view for every phase of perf.mjs and ffperf.mjs. A phase can leave the camera
// elsewhere (a pan circle doesn't close exactly), and the next phase would then measure another
// part of the scene: Firefox's drag took 199, 133 or 84 ms p95 depending on what ran before it.
//
// Evaluated in the page before each phase: the first call keeps the camera as it is (the view
// the page opened with), every later call puts it back there and settles it, as if it had
// stopped there. It returns "moved" when it put the camera back (the caller then waits for
// the settled view to render), "home" when there was nothing to do, "none" without a camera.
// It uses the camera's own fields (x, y, scale, apply), which 0.2.0 has as well, and its
// _stopAnimations and _settle where present.
export const CAMERA_HOME = `(() => {
  const camera = document.getElementById("table-root")?.tableClient?.camera;
  if (!camera) return "none";
  const home = (window.__t24CameraHome ??= { x: camera.x, y: camera.y, scale: camera.scale });
  if (camera.x === home.x && camera.y === home.y && camera.scale === home.scale) return "home";
  camera._stopAnimations?.();
  camera.x = home.x;
  camera.y = home.y;
  camera.scale = home.scale;
  if ("_targetScale" in camera) camera._targetScale = home.scale;
  camera.apply();
  camera._settle?.();
  return "moved";
})()`;

/** How long the page gets to render the settled start view before the next phase. */
export const CAMERA_SETTLE_MS = 500;
