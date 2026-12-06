#!/bin/sh
# Deploy the Taflor website stack. Usage: ./deploy.sh [image tag, default latest]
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

printf '%s' "$REGISTRY_TOKEN" | docker login -u "$REGISTRY_USER" --password-stdin "$REGISTRY"
docker pull "$IMAGE"
export TAFLOR_WEBSITE_IMAGE="$IMAGE"
docker stack deploy "$STACK_NAME" --compose-file deployment.yml --with-registry-auth
