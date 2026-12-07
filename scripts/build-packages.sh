#!/usr/bin/env bash
# Build the Python packages of a release into DIST, as the release job does (SPEC §13.5): the
# bundled plugins' bundles first (scripts/bundle, SPEC §10.8 "Plugin bundles"), then the sdists and
# wheels of taflor-protocol and taflor-server, then the check that every code plugin in the
# server's wheel and sdist has a fresh bundle (scripts/check-package-bundles.py).
#
#   scripts/build-packages.sh DIST
#
# Writes plugins/<id>/_bundle/ (and the standalone host's plugins' _bundle/) into the checkout it runs in, so run it on a clean checkout: the
# release job's, or the copy of what git tracks that the check's package unit makes
# (scripts/check.sh tracked-copy). Needs node, npm and uv.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dist="${1:?usage: scripts/build-packages.sh DIST}"
mkdir -p "$dist"
dist="$(cd "$dist" && pwd)"

echo "== plugin bundles"
# --ignore-scripts: esbuild finds its binary through its pinned platform package.
(cd "$root/scripts/bundle" && npm ci --ignore-scripts --prefer-offline --no-audit --no-fund --silent)
node "$root/scripts/bundle/bundle-plugins.mjs"
node "$root/scripts/bundle/bundle-plugins.mjs" --check
# The standalone host's own plugins (its TABLE_HOST_PLUGIN_DIRS), shipped in the same package.
host_plugins="$root/server/taflor_server/standalone/characters/table_plugins"
node "$root/scripts/bundle/bundle-plugins.mjs" --plugins "$host_plugins"
node "$root/scripts/bundle/bundle-plugins.mjs" --plugins "$host_plugins" --check

echo "== Python packages"
# taflor-server requires taflor-protocol==<version>, so the protocol package comes first. uv builds
# the sdist, then the wheel from the sdist, so the wheel shows what an sdist install gets.
(cd "$root/protocol" && uv build --quiet --out-dir "$dist")
(cd "$root/server" && uv build --quiet --out-dir "$dist")
rm -f "$dist/.gitignore"  # uv build writes one; it is not part of the release

echo "== bundles in the packages"
(cd "$root/server" && uv run --frozen --quiet python "$root/scripts/check-package-bundles.py" "$dist")
