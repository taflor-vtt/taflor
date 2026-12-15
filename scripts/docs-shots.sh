#!/usr/bin/env bash
# The screenshots of the user guide (docs/using/img/): the checkout's standalone, served by
# `taflor serve` as the browser smoke serves it, seeded with the demo's adventure on the sea cave
# (scripts/docs_shots_seed.py), and then driven in headless Chromium by scripts/docs-shots.mjs,
# which writes the pictures under their names in docs/using/img/.
#
#   scripts/docs-shots.sh                  every picture
#   scripts/docs-shots.sh fog-gm dice-log  only these (names without extension)
#   scripts/docs-shots.sh --serve          seed and serve until Ctrl+C, to look around
#
# Needs what the browser smoke needs (scripts/browser-smoke.sh): server/'s uv environment, node,
# the testkit's node packages (`npm ci` in testkit/), Chromium, and PostgreSQL through DATABASE_*.
# The script uses the database "${DATABASE_NAME}_docs_shots" (default taflor_check_docs_shots),
# which it creates afresh and drops at the end. PNGs are saved with 256 colours, dithered.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/smoke-lib.sh
. "$root/scripts/smoke-lib.sh"

serve_only=0
if [ "${1:-}" = "--serve" ]; then serve_only=1; shift; fi

(cd "$root/server" && uv sync --frozen --quiet)
smoke_python="$root/server/.venv/bin/python"
smoke_work="$(mktemp -d "${TMPDIR:-/tmp}/taflor-docs-shots-XXXXXX")"
trap smoke_cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

export SECRET_KEY="taflor-docs-shots"
export ALLOWED_HOSTS="127.0.0.1,localhost"
export TABLE_DATA_DIR="$smoke_work/data"
export DATABASE_NAME="${DATABASE_NAME:-taflor_check}_docs_shots"
export TAFLOR_EXTENSIONS_SKIP=1
export TAFLOR_PLUGIN_BUNDLES=off
export TABLE_SECURE_COOKIES=0
export DJANGO_SETTINGS_MODULE=taflor_server.standalone.settings
unset DEBUG

taflor="$root/server/.venv/bin/taflor"
echo "== migrate, collectstatic and the seed"
smoke_database create
"$taflor" migrate >/dev/null
"$taflor" manage collectstatic --noinput >/dev/null
(cd "$root/server" && "$smoke_python" "$root/scripts/docs_shots_seed.py") >"$smoke_work/seed.json"

port="$(smoke_port)"
echo "== taflor serve on port $port"
smoke_serve "$taflor" "$port"

if [ "$serve_only" = 1 ]; then
    echo "http://127.0.0.1:$port/ with $smoke_work/seed.json; Ctrl+C ends it"
    wait "$smoke_server_pid"
    exit 0
fi

echo "== the screenshots"
out="$root/docs/using/img"
# For the combat and the rolls (scripts/docs_shots_rolls.py), which the pictures run in between.
export DOCS_SHOTS_PYTHON="$smoke_python"
node "$root/scripts/docs-shots.mjs" --base "http://127.0.0.1:$port" --seed "$smoke_work/seed.json" --out "$out" "$@" \
    >"$smoke_work/written" ||
    { cat "$smoke_work/written"; echo "-- serve.log"; tail -n 80 "$smoke_work/serve.log"; exit 1; }
cat "$smoke_work/written"
# The browser writes PNG. Through Pillow, which the server has: the PNGs get 256 colours, dithered
# (a third to a fifth of the size), and the pictures of the pages become WebP.
mapfile -t written < <(sed -n 's/^docs-shots: wrote //p' "$smoke_work/written")
if [ "${#written[@]}" -gt 0 ]; then
    "$smoke_python" - "${written[@]}" <<'PY'
import sys

from PIL import Image

for path in sys.argv[1:]:
    image = Image.open(path).convert("RGB")
    if path.endswith(".webp"):
        image.save(path, "WEBP", quality=82, method=6)
        continue
    palette = image.quantize(colors=256, method=Image.Quantize.FASTOCTREE)
    image.quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG).save(path, optimize=True)
PY
fi
