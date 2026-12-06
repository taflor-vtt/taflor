#!/bin/sh
# The entrypoint of the standalone image (server/Dockerfile, SPEC §2.6).
#
#   serve (the default)  migrate, then serve with hypercorn on port 8000
#   migrate              only migrate
#   anything else        runs as given, e.g. django-admin createsuperuser
#
# TAFLOR_WORKERS (default 1): hypercorn's worker processes. More than one needs REDIS_URL, since
# the in-memory channel layer and the local cache only hold within one process (SPEC §2.2).
set -eu

workers="${TAFLOR_WORKERS:-1}"

check_workers() {
    case "$workers" in
        '' | *[!0-9]*)
            echo "taflor: TAFLOR_WORKERS must be a number, not '$workers'." >&2
            exit 64
            ;;
    esac
    if [ "$workers" -lt 1 ]; then
        echo "taflor: TAFLOR_WORKERS must be at least 1." >&2
        exit 64
    fi
    if [ "$workers" -gt 1 ] && [ -z "${REDIS_URL:-}" ]; then
        echo "taflor: TAFLOR_WORKERS=$workers needs REDIS_URL. Without Redis the table's" \
            "messages and the presence cache stay inside one process, and players on different" \
            "workers would not see each other. Set REDIS_URL or leave TAFLOR_WORKERS at 1." >&2
        exit 64
    fi
}

case "${1:-serve}" in
    serve)
        check_workers
        django-admin migrate --noinput
        exec hypercorn --bind 0.0.0.0:8000 --workers "$workers" \
            taflor_server.standalone.asgi:application
        ;;
    migrate)
        exec django-admin migrate --noinput
        ;;
    *)
        exec "$@"
        ;;
esac
