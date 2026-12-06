#!/usr/bin/env bash
# Build the demo table (taflor.org/demo/) into the directory given as $1: this directory's page,
# entry module, scene and travel map, and the table client next to them in table/ (the parts of
# server/taflor_server/static/table the page loads). Called by website/build.sh; plain files,
# no build tools. Nothing here talks to a server: the client runs on SandboxSync.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
client="$repo/server/taflor_server/static/table"
out="${1:?usage: build.sh OUTDIR}"

[ -d "$client/js" ] || { echo "demo: table client not found at $client" >&2; exit 1; }

mkdir -p "$out/table/css" "$out/table/sandbox"
cp "$here/index.html" "$here/demo.js" "$here/scene.js" "$here/demo.css" "$here/travel-map.svg" "$out/"

# The client's modules without the dev harness, the bundled plugins the demo loads
# (plugins/offline.js OFFLINE_PLUGIN_IDS, without their tests and bundles; sea-pack and papers bring their
# fonts, each with its licence file), the stylesheets index.html links and the battlemap.
cp -R "$client/js" "$out/table/js"
rm -rf "$out/table/js/dev"
mkdir -p "$out/table/plugins"
plugins="$(sed -n '/OFFLINE_PLUGIN_IDS = Object.freeze(\[/,/\]);/p' "$client/js/plugins/offline.js" | grep -o '"[a-z0-9-]*"' | tr -d '"')"
[ -n "$plugins" ] || { echo "demo: no OFFLINE_PLUGIN_IDS in plugins/offline.js" >&2; exit 1; }
for plugin in $plugins; do
    cp -R "$repo/server/taflor_server/plugins/$plugin" "$out/table/plugins/"
    # The demo loads the sources (offline.js), never a release bundle a checkout may have.
    rm -rf "$out/table/plugins/$plugin/tests" "$out/table/plugins/$plugin/_bundle"
done
for sheet in table markers marker-effects token-trails sandbox; do
    cp "$client/css/$sheet.css" "$out/table/css/"
done
cp "$client/sandbox/battlemap.jpg" "$out/table/sandbox/"
cp "$repo/LICENSES/MPL-2.0.txt" "$out/table/LICENSE-MPL-2.0.txt"
cat > "$out/table/README.txt" <<'TXT'
The Taflor table client (https://taflor.org), as the demo table loads it.

js/, css/: MPL-2.0 (LICENSE-MPL-2.0.txt); js/vendor/: three.js and cannon-es, MIT (licence files
there). plugins/sea-pack/fonts/ and plugins/papers/fonts/: SIL OFL 1.1 or Apache 2.0, licence files next to each
font. plugins/: the bundled plugins, MPL-2.0 (the table effects, the sea pack, the dice skins
and effects, the fog styles, the token and image frames, the markers, the note papers, the cloth
patterns, the pings, the cursors, the movement trails); the tiles of plugins/cloth-patterns/
CC0 1.0 (its LICENSE.md). sandbox/battlemap.jpg: by Sven Bröckling, CC0 1.0.
TXT
