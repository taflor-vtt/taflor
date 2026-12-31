# What the smokes share (scripts/package-smoke.sh, scripts/browser-smoke.sh): a database of their
# own, a standalone instance served on a free port, and the cleanup. Source it, set `smoke_python`
# to a Python that has psycopg and taflor_server, and `smoke_work` to the run's temp folder.
# Bash only; the caller runs with `set -euo pipefail`.

smoke_server_pid=""

# The database DATABASE_NAME made afresh (`smoke_database create`) or dropped (`... drop`), through
# the maintenance database "postgres" with psycopg: the CI image has no psql.
smoke_database() {
    "$smoke_python" - "$1" <<'PY'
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

# A free TCP port on 127.0.0.1.
smoke_port() {
    "$smoke_python" -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'
}

# `smoke_serve TAFLOR PORT`: `taflor serve` in the background, its output in $smoke_work/serve.log,
# and wait until /healthz answers (60 s at most, or until the server exits).
smoke_serve() {
    "$1" serve --bind "127.0.0.1:$2" >"$smoke_work/serve.log" 2>&1 &
    smoke_server_pid=$!
    "$smoke_python" - "$2" "$smoke_server_pid" <<'PY' || { echo "-- serve.log"; cat "$smoke_work/serve.log"; return 1; }
import os, sys, time, urllib.error, urllib.request

port, pid = sys.argv[1], int(sys.argv[2])
deadline = time.monotonic() + 60
while True:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as response:
            if response.status == 200:
                break
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        pass
    if time.monotonic() > deadline:
        sys.exit("smoke: the server didn't answer within 60 s")
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        sys.exit("smoke: taflor serve exited")
    time.sleep(0.5)
PY
}

# Stop the server, drop the database, remove the temp folder. For `trap smoke_cleanup EXIT`.
smoke_cleanup() {
    if [ -n "$smoke_server_pid" ] && kill -0 "$smoke_server_pid" 2>/dev/null; then
        # `taflor serve` drains for 2 s and then waits for hypercorn, which runs in a session of
        # its own: up to 2 + 15 s (standalone/supervisor.py). A SIGKILL before that would leave
        # hypercorn running and holding the port.
        kill -TERM "$smoke_server_pid" 2>/dev/null || true
        for _ in $(seq 125); do kill -0 "$smoke_server_pid" 2>/dev/null || break; sleep 0.2; done
        kill -KILL "$smoke_server_pid" 2>/dev/null || true
    fi
    if [ -n "${smoke_python:-}" ] && [ -x "$smoke_python" ]; then smoke_database drop || true; fi
    # Installed plugins are read-only.
    chmod -R u+w "$smoke_work" 2>/dev/null || true
    rm -rf "$smoke_work"
}
