#!/bin/sh
# Deploy the Taflor website stack. Usage: ./deploy.sh [image tag, default latest]
# With TAFLOR_REGISTRY_SERVICE=1 in .env, the stack also runs the registry's submission service
# (registry.yml, its settings in .env as well, website/README.md).
set -eu

STACK_NAME="taflor"
REGISTRY="lorebase.eu"
IMAGE_TAG="${1:-latest}"
IMAGE="$REGISTRY/sven/taflor-website:$IMAGE_TAG"
DEPLOYMENT_DIR="${DEPLOYMENT_DIR:-$HOME/deployments/taflor}"
REGISTRY_USER="${REGISTRY_USER:-sven}"

cd "$DEPLOYMENT_DIR"

if [ -f .env ]; then
    set -a
    . ./.env
    set +a
fi

REGISTRY_TOKEN="${REGISTRY_TOKEN:-${FORGEJO_TOKEN:-}}"

if [ -z "$REGISTRY_TOKEN" ]; then
    echo "REGISTRY_TOKEN (or FORGEJO_TOKEN) is not set in .env."
    exit 1
fi

# The legal pages' address and phone number (website/nginx/legal.sh), exported for deployment.yml.
for name in TAFLOR_LEGAL_STREET TAFLOR_LEGAL_PLACE TAFLOR_LEGAL_PHONE; do
    eval "value=\${$name:-}"
    if [ -z "$value" ]; then
        echo "$name is not set in .env."
        exit 1
    fi
    export "$name"
done

# The registry's tree (registry-receive.sh fills it), mounted into nginx at /srv/registry.
export TAFLOR_REGISTRY_DIR="${TAFLOR_REGISTRY_DIR:-$DEPLOYMENT_DIR/registry}"
mkdir -p "$TAFLOR_REGISTRY_DIR/releases"

printf '%s' "$REGISTRY_TOKEN" | docker login -u "$REGISTRY_USER" --password-stdin "$REGISTRY"
docker pull "$IMAGE"
export TAFLOR_WEBSITE_IMAGE="$IMAGE"

set -- --compose-file deployment.yml
if [ "${TAFLOR_REGISTRY_SERVICE:-}" = 1 ]; then
    export TAFLOR_REGISTRY_SERVICE_IMAGE="${TAFLOR_REGISTRY_SERVICE_IMAGE:-$REGISTRY/sven/taflor-registry-service:latest}"
    export TAFLOR_REGISTRY_DATA="${TAFLOR_REGISTRY_DATA:-$DEPLOYMENT_DIR/registry-service}"
    mkdir -p "$TAFLOR_REGISTRY_DATA"
    docker pull "$TAFLOR_REGISTRY_SERVICE_IMAGE"
    set -- "$@" --compose-file registry.yml
fi
docker stack deploy "$STACK_NAME" "$@" --with-registry-auth
