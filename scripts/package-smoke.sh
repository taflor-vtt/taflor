#!/usr/bin/env bash
# The packaging smoke (SPEC §13.4, G10): the wheels of DIST (scripts/build-packages.sh) installed
# into a fresh virtual environment, outside the checkout, and the standalone started from them as
# docs/hosting/without-docker.md does: migrate, collectstatic, `taflor serve`, then a page, the
# health check and a static file of the table client.
#
#   scripts/package-smoke.sh DIST
#
# The wheels' dependencies come from server/uv.lock, with their hashes, so a bad upstream release
# can't turn the smoke red without a change of ours. A user's `pip install` resolves them anew;
# the nightly latest job covers the newest versions.
#
# Environment: DATABASE_* as for the server, SMOKE_PYTHON the Python to install into (default
# 3.14, the floor). The smoke uses the database "${DATABASE_NAME}_smoke"
# (default taflor_check_smoke), which it creates afresh and drops at the end.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/smoke-lib.sh
. "$root/scripts/smoke-lib.sh"

dist="$(cd "${1:?usage: scripts/package-smoke.sh DIST}" && pwd)"
smoke_work="$(mktemp -d "${TMPDIR:-/tmp}/taflor-smoke-XXXXXX")"
smoke_python="$smoke_work/venv/bin/python"
trap smoke_cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

shopt -s nullglob
wheels=("$dist"/taflor_protocol-*.whl "$dist"/taflor_server-*.whl)
shopt -u nullglob
[ "${#wheels[@]}" -eq 2 ] || { echo "smoke: expected one wheel each of taflor-protocol and taflor-server in $dist"; exit 1; }

echo "== a fresh environment with the wheels"
(cd "$root/server" && uv export --frozen --quiet --no-dev --no-emit-project \
    --no-emit-package taflor-protocol --format requirements-txt) >"$smoke_work/requirements.txt"
# Outside the checkout, so nothing imports its sources.
cd "$smoke_work"
uv venv --quiet --python "${SMOKE_PYTHON:-3.14}" "$smoke_work/venv"
uv pip install --quiet --python "$smoke_python" --require-hashes -r "$smoke_work/requirements.txt"
uv pip install --quiet --python "$smoke_python" --no-deps "${wheels[@]}"
uv pip check --quiet --python "$smoke_python"
"$smoke_python" - <<'PY'
import taflor_server, pathlib, sys
location = pathlib.Path(taflor_server.__file__).resolve()
assert "site-packages" in location.parts, f"taflor_server comes from {location}, not the wheel"
print("taflor-server", taflor_server.__version__, "from", location.parent)
PY

export SECRET_KEY="taflor-package-smoke"
export ALLOWED_HOSTS="127.0.0.1,localhost"
export TABLE_DATA_DIR="$smoke_work/data"
export DATABASE_NAME="${DATABASE_NAME:-taflor_check}_smoke"
export TAFLOR_EXTENSIONS_SKIP=1
unset DJANGO_SETTINGS_MODULE

echo "== migrate and collectstatic"
smoke_database create
"$smoke_work/venv/bin/taflor" migrate >/dev/null
"$smoke_work/venv/bin/taflor" manage collectstatic --noinput >/dev/null

port="$(smoke_port)"
echo "== taflor serve on port $port"
smoke_serve "$smoke_work/venv/bin/taflor" "$port"

"$smoke_python" - "$port" <<'PY' || { echo "-- serve.log"; cat "$smoke_work/serve.log"; exit 1; }
import sys, urllib.error, urllib.request

base = f"http://127.0.0.1:{sys.argv[1]}"


def get(path):
    try:
        with urllib.request.urlopen(base + path, timeout=5) as response:
            return response.status, response.geturl(), response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.url, error.read()


status, _, body = get("/healthz")
assert status == 200, f"/healthz answered {status}: {body[:300]!r}"
print("/healthz", status)
# A fresh instance sends every page to the setup wizard (docs/hosting/first-start.md).
status, url, body = get("/")
assert status == 200 and "/setup/" in url, f"/ ended at {url} with {status}"
assert b"<html" in body.lower(), body[:300]
print("/", status, "via", url.removeprefix(base))
status, _, body = get("/static/table/js/api/index.js")
assert status == 200 and b"API_VERSION" in body, f"the table client's static file: {status}"
print("/static/table/js/api/index.js", status)
PY
echo "smoke passed"
