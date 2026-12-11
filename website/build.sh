#!/usr/bin/env bash
# Build the Taflor website into website/dist (or $DIST):
#   /        product page, English     (website/src)
#   /de/     product page, German      (website/src/de)
#   /plugins/, /de/plugins/  the catalogue of plugins (website/src), from /registry/index.json
#   /docs/   MkDocs site, if website/mkdocs.yml exists, else a placeholder
#   /demo/   demo table, if website/demo/ provides one, else a placeholder
#   /schemas/ the protocol's JSON Schemas at their $id (build_schemas.py)
# Needs python3; mkdocs (website/requirements-docs.txt) when website/mkdocs.yml exists.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
dist="${DIST:-$here/dist}"

placeholders=()
[ -f "$here/mkdocs.yml" ] || placeholders+=(--placeholder docs)
[ -f "$here/demo/build.sh" ] || [ -f "$here/demo/index.html" ] || placeholders+=(--placeholder demo)

rm -rf "$dist"
mkdir -p "$dist"
# The product pages show the newest release of the changelog.
# The plugins page judges compatibility by the plugin API, the protocol and the server API.
python3 "$here/build_pages.py" "$here/src" "$dist" --changelog "$here/../CHANGELOG.md" \
    --protocol-js "$here/../protocol/version.js" \
    --extensions-py "$here/../server/taflor_server/extensions.py" "${placeholders[@]}"

# The JSON Schemas, where their $id (https://taflor.org/schemas/<path>) points.
python3 "$here/build_schemas.py" "$here/../protocol/schemas" "$dist/schemas"

# Docs: run from the repository root, as website/mkdocs.yml says.
if [ -f "$here/mkdocs.yml" ]; then
    (cd "$here/.." && mkdocs build --strict -f website/mkdocs.yml -d "$dist/docs")
fi

# Demo hook (W3): website/demo/build.sh gets the output directory as $1;
# without it, a static website/demo/ (with index.html) is copied as is.
if [ -f "$here/demo/build.sh" ]; then
    mkdir -p "$dist/demo"
    bash "$here/demo/build.sh" "$dist/demo"
elif [ -f "$here/demo/index.html" ]; then
    mkdir -p "$dist/demo"
    cp -R "$here/demo/." "$dist/demo/"
fi

echo "built $dist"
