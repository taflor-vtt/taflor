#!/usr/bin/env bash
# The browser smoke (SPEC §13.4, G9): the checkout's standalone, served by `taflor serve` as in
# production (DEBUG off, collected static files), seeded with a game master, a player and a viewer
# at one table (scripts/browser_smoke_seed.py), and then driven in a headless browser by
# scripts/browser-smoke.mjs.
#
#   scripts/browser-smoke.sh [chromium|firefox]
#
# Needs server/'s uv environment, node, the testkit's node packages (its pinned playwright-core,
# `npm ci` in testkit/) and the browser: Chromium from the system or TAFLOR_CHROMIUM, Firefox as
# `npx playwright-core install firefox` puts it. Environment: DATABASE_* as for the server. The
# smoke uses the database "${DATABASE_NAME}_browser" (default taflor_check_browser), which it
# creates afresh and drops at the end. With BROWSER_SMOKE_ARTIFACTS, a failure leaves a screenshot of
# every page in that folder.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/smoke-lib.sh
. "$root/scripts/smoke-lib.sh"

browser="${1:-chromium}"
case "$browser" in chromium | firefox) ;; *) echo "usage: scripts/browser-smoke.sh [chromium|firefox]" >&2; exit 2 ;; esac

(cd "$root/server" && uv sync --frozen --quiet)
smoke_python="$root/server/.venv/bin/python"
smoke_work="$(mktemp -d "${TMPDIR:-/tmp}/taflor-browser-XXXXXX")"
trap smoke_cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

export SECRET_KEY="taflor-browser-smoke"
export ALLOWED_HOSTS="127.0.0.1,localhost"
export TABLE_DATA_DIR="$smoke_work/data"
export DATABASE_NAME="${DATABASE_NAME:-taflor_check}_browser"
export TAFLOR_EXTENSIONS_SKIP=1
# The checkout has no fresh bundles: the plugins run from their sources, as in development.
export TAFLOR_PLUGIN_BUNDLES=off
# Plain HTTP on the loopback: cookies without the Secure flag.
export TABLE_SECURE_COOKIES=0
export DJANGO_SETTINGS_MODULE=taflor_server.standalone.settings
unset DEBUG

taflor="$root/server/.venv/bin/taflor"
echo "== migrate, collectstatic and the seed"
smoke_database create
"$taflor" migrate >/dev/null
"$taflor" manage collectstatic --noinput >/dev/null
(cd "$root/server" && "$smoke_python" "$root/scripts/browser_smoke_seed.py") >"$smoke_work/seed.json"

port="$(smoke_port)"
echo "== taflor serve on port $port"
smoke_serve "$taflor" "$port"

echo "== $browser"
node "$root/scripts/browser-smoke.mjs" \
    --base "http://127.0.0.1:$port" --seed "$smoke_work/seed.json" --browser "$browser" ||
    { echo "-- serve.log"; tail -n 80 "$smoke_work/serve.log"; exit 1; }
echo "browser smoke passed"
