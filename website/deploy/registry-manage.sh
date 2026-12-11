#!/bin/sh
# Run a manage.py command of the registry's submission service in its running container.
# Usage: ./registry-manage.sh <command> [args]
#   ./registry-manage.sh add_maintainer sven --name "..." --email ...   (asks for the password)
#   ./registry-manage.sh check_submissions                              (cron, website/README.md)
# Without a running service it says so and exits 1. Cron mails that line, so a stopped service
# is noticed.
set -eu

STACK_NAME="${STACK_NAME:-taflor}"
container="$(docker ps -q --filter "label=com.docker.swarm.service.name=${STACK_NAME}_registry" | head -n 1)"
if [ -z "$container" ]; then
    echo "registry-manage: the service ${STACK_NAME}_registry isn't running." >&2
    exit 1
fi
if [ -t 0 ]; then
    exec docker exec -it "$container" python manage.py "$@"
fi
exec docker exec -i "$container" python manage.py "$@"
