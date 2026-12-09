#!/usr/bin/env bash
# The default Docker install (compose.yaml) on this checkout's working tree, uncommitted changes
# included: builds the image as taflor:dev and runs it as the Compose project "taflor-dev", next to
# a real install. Its .env (generated secrets) lives in server/.data/dev-compose/.
#
#   scripts/dev-compose.sh up        build the working tree and start, print the setup token
#   scripts/dev-compose.sh token     print the setup token again
#   scripts/dev-compose.sh logs      follow Taflor's log
#   scripts/dev-compose.sh down      stop, keep the data
#   scripts/dev-compose.sh reset     stop and delete the data volumes (fresh wizard on next up)
#   scripts/dev-compose.sh <args>    any other `docker compose` arguments, e.g. `exec taflor taflor doctor`
#
# TAFLOR_DEV_PORT (default 8100) is the port on 127.0.0.1.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
state="$root/server/.data/dev-compose"
port=${TAFLOR_DEV_PORT:-8100}
mkdir -p "$state"

if [[ ! -f "$state/.env" ]]; then
    umask 077
    cat > "$state/.env" <<EOF
SECRET_KEY=$(openssl rand -base64 48 | tr -d '\n')
POSTGRES_PASSWORD=$(openssl rand -hex 24)
ALLOWED_HOSTS=localhost,127.0.0.1
TABLE_SECURE_COOKIES=false
EOF
fi

# The project directory is the state folder, so compose.yaml's `.env` is the generated one. The
# override points the build back at the checkout and tags the image locally.
cat > "$state/override.yaml" <<EOF
services:
  taflor:
    image: taflor:dev
    build:
      context: $root
      dockerfile: server/Dockerfile
EOF

compose() {
    TAFLOR_PORT=$port docker compose --project-name taflor-dev --project-directory "$state" \
        --env-file "$state/.env" -f "$root/compose.yaml" -f "$state/override.yaml" "$@"
}

token() {
    compose exec -T taflor cat /data/setup-token 2>/dev/null \
        || echo "No setup token: the wizard is finished (or Taflor isn't up yet)."
}

case "${1:-up}" in
    up)
        compose up -d --build --wait
        echo "Taflor (working tree of $root) on http://localhost:$port/"
        echo -n "Setup token: "; token
        ;;
    token) token ;;
    logs) compose logs -f taflor ;;
    down) compose down ;;
    reset) compose down -v ;;
    *) compose "$@" ;;
esac
