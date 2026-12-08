#!/bin/sh
# The entrypoint of the standalone image (server/Dockerfile, SPEC §2.6). It hands everything to
# the console script `taflor` (taflor_server/standalone/cli.py):
#
#   serve (the default)  taflor extension sync, then taflor serve --migrate on 0.0.0.0:8000:
#                        the worker check, the migrations, the setup token, then hypercorn
#   a taflor command     runs it: migrate, createadmin, setup, doctor, backup, plugin,
#                        extension, safe-mode, game, manage (taflor_server/standalone/cli.py)
#
# taflor extension sync installs the server extensions of /data/extensions/extensions.lock and
# [extensions.sources] of taflor.toml again when their venv is missing, or was built for another
# Python or Taflor (SPEC §9.5). An extension that no longer fits is marked incompatible and left
# out, and a sync that fails leaves them all out: the server starts either way.
#   anything else        runs as given, e.g. sh
#
# TAFLOR_WORKERS (default 1): hypercorn's worker processes. More than one needs REDIS_URL, and
# taflor serve stops with exit code 64 without it (SPEC §2.2).
set -eu

case "${1:-serve}" in
    serve)
        [ "$#" -gt 0 ] && shift
        taflor extension sync || echo "taflor: the server extensions couldn't be synced, see above" >&2
        exec taflor serve --migrate --bind 0.0.0.0:8000 "$@"
        ;;
    migrate | createadmin | setup | doctor | backup | plugin | extension | safe-mode | game | manage)
        exec taflor "$@"
        ;;
    *)
        exec "$@"
        ;;
esac
