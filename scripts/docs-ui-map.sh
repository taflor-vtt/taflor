#!/usr/bin/env bash
# The screenshots of "What changes where" (docs/extending/ui-map.md) and of the tutorials' tables
# (clocks-table.png of first-server-extension.md, sea-patterns-waves.png of first-plugin.md): the
# checkout's standalone, served by `taflor serve` as the browser smoke serves it, seeded with three
# games on the demo's sea cave (scripts/docs_ui_map_seed.py), and then driven in headless Chromium
# by scripts/docs-ui-map.mjs, which opens each part of the table, puts numbered badges on it and
# writes the pictures to docs/extending/img/.
#
#   scripts/docs-ui-map.sh
#
# Needs what the browser smoke needs (scripts/browser-smoke.sh): server/'s uv environment, node,
# the testkit's node packages (`npm ci` in testkit/), Chromium, and PostgreSQL through DATABASE_*.
# The script uses the database "${DATABASE_NAME}_ui_map" (default taflor_check_ui_map), which it
# creates afresh and drops at the end. The pictures are saved with 256 colours, dithered. The
# example server extension clocks_table (docs/examples/extensions/clocks) loads from its folder,
# named in a taflor.toml of the run's own.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/smoke-lib.sh
. "$root/scripts/smoke-lib.sh"

(cd "$root/server" && uv sync --frozen --quiet)
smoke_python="$root/server/.venv/bin/python"
smoke_work="$(mktemp -d "${TMPDIR:-/tmp}/taflor-ui-map-XXXXXX")"
# An installed plugin's files are read-only: make them writable for the cleanup to remove.
ui_map_cleanup() { chmod -R u+w "$smoke_work" 2>/dev/null || true; smoke_cleanup; }
trap ui_map_cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

export SECRET_KEY="taflor-docs-ui-map"
export ALLOWED_HOSTS="127.0.0.1,localhost"
export TABLE_DATA_DIR="$smoke_work/data"
export DATABASE_NAME="${DATABASE_NAME:-taflor_check}_ui_map"
# The server extension of the clocks, from its folder: [extensions] enabled of the run's operator
# file, and the folder on the path of every process.
cat >"$smoke_work/taflor.toml" <<'TOML'
[extensions]
enabled = ["clocks_table"]
TOML
export TAFLOR_CONFIG="$smoke_work/taflor.toml"
export PYTHONPATH="$root/docs/examples/extensions/clocks${PYTHONPATH:+:$PYTHONPATH}"
unset TAFLOR_EXTENSIONS_SKIP
export TAFLOR_PLUGIN_BUNDLES=off
export TABLE_SECURE_COOKIES=0
export DJANGO_SETTINGS_MODULE=taflor_server.standalone.settings
unset DEBUG

taflor="$root/server/.venv/bin/taflor"
echo "== migrate, collectstatic and the seed"
smoke_database create
"$taflor" migrate >/dev/null
"$taflor" manage collectstatic --noinput >/dev/null
(cd "$root/server" && "$smoke_python" "$root/scripts/docs_ui_map_seed.py") >"$smoke_work/seed.json"

port="$(smoke_port)"
echo "== taflor serve on port $port"
smoke_serve "$taflor" "$port"

echo "== the screenshots"
out="$root/docs/extending/img"
node "$root/scripts/docs-ui-map.mjs" --base "http://127.0.0.1:$port" --seed "$smoke_work/seed.json" --out "$out" ||
    { echo "-- serve.log"; tail -n 80 "$smoke_work/serve.log"; exit 1; }
# 256 colours, dithered, through Pillow, which the server has: a third to a fifth of the size.
pictures=("$out"/ui-map-*.png "$out/clocks-table.png" "$out/sea-patterns-waves.png")
"$smoke_python" - "${pictures[@]}" <<'PY'
import sys

from PIL import Image

for path in sys.argv[1:]:
    image = Image.open(path).convert("RGB")
    palette = image.quantize(colors=256, method=Image.Quantize.FASTOCTREE)
    image.quantize(palette=palette, dither=Image.Dither.FLOYDSTEINBERG).save(path, optimize=True)
PY
ls -l "${pictures[@]}"
