#!/usr/bin/env bash
# Build the Taflor website into website/dist (or $DIST):
#   /        product page, English     (website/src)
#   /de/     product page, German      (website/src/de)
#   /docs/   MkDocs site, if website/mkdocs.yml exists, else a placeholder
#   /demo/   demo table, if website/demo/ provides one, else a placeholder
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
python3 "$here/build_pages.py" "$here/src" "$dist" --changelog "$here/../CHANGELOG.md" "${placeholders[@]}"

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
