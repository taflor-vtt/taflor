#!/usr/bin/env bash
# The packaging smoke (SPEC §13.4, G10): the wheels of DIST (scripts/build-packages.sh) installed
# into a fresh virtual environment, outside the checkout, and the standalone started from them as
# docs/hosting/without-docker.md does: migrate, collectstatic, `taflor serve`, then a page, the
# health check and a static file of the table client.
#
#   scripts/package-smoke.sh DIST
#
# Environment: DATABASE_* as for the server, SMOKE_PYTHON the Python to install into (default
# 3.14, the floor). The smoke uses the database "${DATABASE_NAME}_smoke"
# (default taflor_check_smoke), which it creates afresh and drops at the end.
set -euo pipefail

dist="$(cd "${1:?usage: scripts/package-smoke.sh DIST}" && pwd)"
work="$(mktemp -d "${TMPDIR:-/tmp}/taflor-smoke-XXXXXX")"
server_pid=""

database() {
    # The maintenance database "postgres", through the wheel's psycopg: the image has no psql.
    "$work/venv/bin/python" - "$1" <<'PY'
import os, sys
import psycopg
from psycopg import sql
params = {
    key: os.environ[f"DATABASE_{key.upper()}"]
    for key in ("host", "port", "user", "password")
    if os.environ.get(f"DATABASE_{key.upper()}")
}
name = sql.Identifier(os.environ["DATABASE_NAME"])
with psycopg.connect(dbname="postgres", autocommit=True, **params) as connection:
    connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))
    if sys.argv[1] == "create":
        connection.execute(sql.SQL("CREATE DATABASE {}").format(name))
PY
}
drop_database() { database drop; }

cleanup() {
    if [ -n "$server_pid" ] && kill -0 "$server_pid" 2>/dev/null; then
        # `taflor serve` passes SIGTERM on to hypercorn and waits for it (standalone/supervisor.py).
        kill -TERM "$server_pid" 2>/dev/null || true
        for _ in $(seq 50); do kill -0 "$server_pid" 2>/dev/null || break; sleep 0.2; done
        kill -KILL "$server_pid" 2>/dev/null || true
    fi
    if [ -x "$work/venv/bin/python" ]; then drop_database || true; fi
    rm -rf "$work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

shopt -s nullglob
wheels=("$dist"/taflor_protocol-*.whl "$dist"/taflor_server-*.whl)
shopt -u nullglob
[ "${#wheels[@]}" -eq 2 ] || { echo "smoke: expected one wheel each of taflor-protocol and taflor-server in $dist"; exit 1; }

# Outside the checkout, so nothing imports its sources.
cd "$work"
echo "== a fresh environment with the wheels"
uv venv --quiet --python "${SMOKE_PYTHON:-3.14}" "$work/venv"
uv pip install --quiet --python "$work/venv/bin/python" "${wheels[@]}"
"$work/venv/bin/python" - <<'PY'
import taflor_server, pathlib, sys
location = pathlib.Path(taflor_server.__file__).resolve()
assert "site-packages" in location.parts, f"taflor_server comes from {location}, not the wheel"
print("taflor-server", taflor_server.__version__, "from", location.parent)
PY

export SECRET_KEY="taflor-package-smoke"
export ALLOWED_HOSTS="127.0.0.1,localhost"
export TABLE_DATA_DIR="$work/data"
export DATABASE_NAME="${DATABASE_NAME:-taflor_check}_smoke"
export TAFLOR_EXTENSIONS_SKIP=1
unset DJANGO_SETTINGS_MODULE


echo "== migrate and collectstatic"
database create
"$work/venv/bin/taflor" migrate >/dev/null
"$work/venv/bin/taflor" manage collectstatic --noinput >/dev/null

port="$("$work/venv/bin/python" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
echo "== taflor serve on port $port"
"$work/venv/bin/taflor" serve --bind "127.0.0.1:$port" >"$work/serve.log" 2>&1 &
server_pid=$!

"$work/venv/bin/python" - "$port" "$server_pid" <<'PY' || { echo "-- serve.log"; cat "$work/serve.log"; exit 1; }
import os, sys, time, urllib.error, urllib.request

port, pid = sys.argv[1], int(sys.argv[2])
base = f"http://127.0.0.1:{port}"


def get(path):
    try:
        with urllib.request.urlopen(base + path, timeout=5) as response:
            return response.status, response.geturl(), response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.url, error.read()


deadline = time.monotonic() + 60
while True:
    try:
        status, _, body = get("/healthz")
        break
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        if time.monotonic() > deadline:
            sys.exit("smoke: the server didn't answer within 60 s")
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            sys.exit("smoke: taflor serve exited")
        time.sleep(0.5)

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
