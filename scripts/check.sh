#!/usr/bin/env bash
# The project's checks, one entry point for the team's `claude-herdr check` hook and for CI.
#
#   scripts/check.sh units           changed paths on stdin → the test units they affect
#   scripts/check.sh run [UNIT...]   the quick checks, then the tests of the given units
#   scripts/check.sh full            the quick checks and every unit
#   scripts/check.sh tests [UNIT...]   the given units alone, without the quick checks (CI jobs)
#   scripts/check.sh tracked-copy DIR   copy what git tracks, as it is in the working tree, to DIR
#   scripts/check.sh node-packages DIR [NPM-OPTION...]   install DIR's node packages if they changed
#
# Units: server (Django tests), client (node tests of the table client, the conformance scenarios
# against OfflineSync included, the testkit's self-tests, the plugins' tests through it, and the
# plugin bundler's tests: every code plugin bundled and compared with its sources), website
# (the build, from a tracked-copy of the checkout), protocol (the schema tests of protocol/, in
# Python and Node), package (the release's Python packages, built from a tracked-copy by
# scripts/build-packages.sh, with a fresh bundle for every code plugin, then installed into a fresh
# environment and started by scripts/package-smoke.sh), types (the strict
# `tsc --checkJs` of the table client and the bundled plugins, with scripts/types' TypeScript),
# surface (the API surface diff against the last release, scripts/api_surface.py), browser (the
# browser smoke in headless Chromium, scripts/browser-smoke.sh: GM, player and viewer at a table
# of the checkout's standalone), registry (the registry's submission service in registry/: its
# tests, migrations and ruff, with the server of this checkout).
# Quick checks: ruff check, ruff format --check, makemigrations --check, lint-imports, reuse lint,
# the version copies (scripts/version.py), the changelog fragments (changes/) and the docs' code
# references (scripts/doc_refs.py).
#
# Environment: DATABASE_* as for the server (SPEC §5.7; libpq's defaults when unset).
# CHECK_SLOT (set by claude-herdr, unique among the runs at a time) names the test databases;
# without it DATABASE_NAME does, default taflor_check. CHECK_JOBS caps the test processes.
# Runs in different slots may go side by side in one checkout (node_packages_of).
set -euo pipefail

REUSE_VERSION=6.3.0
TOWNCRIER_VERSION=26.9.0

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
server="$root/server"
tests="$server/taflor_server/tests"

if [ -n "${CHECK_SLOT:-}" ]; then
    # Slots are unique among concurrent runs, so runs never share databases, and runs in the same
    # slot reuse the template and the clones of the one before.
    export DATABASE_NAME="taflor_check_$CHECK_SLOT"
else
    export DATABASE_NAME="${DATABASE_NAME:-taflor_check}"
fi
jobs="${CHECK_JOBS:-$(nproc)}"

failed=()
passed=()

step() {
    local name="$1"
    shift
    echo "== $name"
    if "$@"; then
        passed+=("$name")
    else
        echo "!! $name failed"
        failed+=("$name")
    fi
}

uv_run() {
    (cd "$server" && uv run --frozen --quiet "$@")
}

# The files git tracks, as they are in the working tree (uncommitted changes and staged new files
# included, tracked files deleted in the working tree left out), copied to $1. What git can't see
# stays behind: untracked and ignored files, empty directories, build output. The website's build
# copies whole directories (the demo takes the table client and plugins with `cp -R`), so on the
# checkout itself a directory only this checkout has could make it pass where a clean one fails.
tracked_copy() {
    local dest="${1:?tracked_copy: no destination}"
    git -C "$root" rev-parse --is-inside-work-tree >/dev/null 2>&1 ||
        { echo "tracked-copy: $root is no git checkout" >&2; return 1; }
    mkdir -p "$dest"
    (
        cd "$root"
        git ls-files -z --cached | while IFS= read -r -d '' file; do
            if [ -e "$file" ] || [ -L "$file" ]; then printf '%s\0' "$file"; fi
        done | tar --null --no-recursion -T - -cf -
    ) | tar -xf - -C "$dest"
}

# --- units -------------------------------------------------------------------------------------

units() {
    local path seen=" " unit
    while IFS= read -r path; do
        case "$path" in
            scripts/check.sh) echo ALL; return ;;
            # The bundler and its tests (they mount every code plugin through the testkit); the
            # release's packages carry its bundles.
            scripts/bundle/*) set -- client package ;;
            # The pinned TypeScript of the type check, which also reads the plugin API's surface.
            scripts/types/*) set -- types surface ;;
            # The API surface diff, its baseline and what it accepted.
            scripts/api_surface*.py | api-surface/*) set -- surface ;;
            # What builds and checks the release's packages (scripts/build-packages.sh).
            scripts/build-packages.sh | scripts/check-package-bundles.py | scripts/package-smoke.sh | \
                .forgejo/workflows/release.yml | server/MANIFEST.in)
                set -- package server ;;
            # registry/ installs server/ and protocol/ of this checkout (a uv path dependency).
            server/pyproject.toml | server/uv.lock) set -- package server browser registry ;;
            # The browser smoke: its driver, its seed and the start it shares with the packaging
            # smoke, and the testkit's browser helpers with its pinned playwright-core.
            scripts/smoke-lib.sh) set -- package browser ;;
            scripts/browser-smoke.sh | scripts/browser-smoke.mjs | scripts/browser_smoke_seed.py)
                set -- browser ;;
            testkit/src/browser.js | testkit/package.json | testkit/package-lock.json) set -- client browser ;;
            protocol/pyproject.toml) set -- protocol server client package surface registry ;;
            # The registry service writes and validates the index against the catalogue schema.
            # It validates submitted plugins against the manifest schema too.
            protocol/schemas/catalogue/* | protocol/schemas/manifest/*) set -- protocol server client surface registry ;;
            # Before *.md: the scenario format and the README are part of the package. The server
            # depends on taflor-protocol and reads its schemas and catalogues, so it runs too.
            # The client's conformance test (tests/js/test_conformance_offline.mjs) plays the
            # package's scenarios with its runner (conformance.js), so the client runs as well.
            # The hook catalogues and the schemas are API surface.
            protocol/*) set -- protocol server client surface ;;
            # The docs' examples and the extending pages' inline snippets run in the client and server
            # tests (test_docs_examples.mjs, test_docs_generated.py), and so do the tables
            # website/docs_hooks.py generates.
            docs/examples/* | docs/extending/* | website/docs_hooks.py) set -- website client server ;;
            # The docs site (website/mkdocs.yml, mkdocs --strict) builds from docs/ and SPEC.md.
            docs/* | SPEC.md | website/*) set -- website ;;
            # Before *.md: the README is part of the package. The plugins' tests run through it.
            testkit/*) set -- client ;;
            # Before *.md: every file of a bundled plugin is part of its bundle's sources, and the
            # release's packages carry what the server finds fresh (bundled.py). A plugin's own
            # tests run in the client unit (through the testkit).
            server/taflor_server/plugins/*) set -- server client package types browser ;;
            server/taflor_server/bundled.py) set -- server package ;;
            *.md | LICENSES/* | REUSE.toml | .forgejo/* | .gitignore) continue ;;
            # The submission service, and the validator and fetch it takes from the server.
            registry/*) set -- registry ;;
            server/taflor_server/installs/*) set -- server surface browser registry ;;
            # The type check covers the table client (static/table/tsconfig.json).
            server/taflor_server/static/*) set -- server client types surface browser ;;
            server/taflor_server/tests/js/* | server/taflor_server/tests/*.mjs) set -- client server ;;
            # A fixture plugin's own tests run in the client unit (through the testkit), and the
            # host's fixture plugins start there too (test_host_plugins.mjs).
            server/taflor_server/tests/fixtures/plugins/* | server/taflor_server/tests/fixtures/host-plugins/*) set -- server client ;;
            # taflor_server.api exports modules of the core (docs, registry, ...): its surface
            # may change with any of them.
            server/*) set -- server surface browser ;;
            *) continue ;;
        esac
        for unit in "$@"; do
            case "$seen" in *" $unit "*) ;; *) seen="$seen$unit " && echo "$unit" ;; esac
        done
    done
}

# --- quick checks ------------------------------------------------------------------------------

check_ruff() {
    uv_run ruff check . && uv_run ruff format --check . &&
        # The Python outside server/ (website build, scripts), with the same rules.
        uv_run ruff check --config pyproject.toml ../website ../scripts ../protocol &&
        uv_run ruff format --check --config pyproject.toml ../website ../scripts ../protocol
}

check_version() {
    "$root/scripts/version.py" check &&
        # The docs' install pins agree, and the release script's list of them still matches.
        "$root/scripts/docs_pins.py" check >/dev/null &&
        (cd "$root/scripts" && python3 -m unittest discover --quiet -s tests)
}

check_changelog() {
    # Every fragment in changes/ has a valid name and renders (changes/README.md).
    (cd "$root" && uvx --quiet --from "towncrier==$TOWNCRIER_VERSION" towncrier build --draft \
        --version "$("$root/scripts/version.py" show)" >/dev/null)
}

check_migrations() {
    # The test settings need no SECRET_KEY. Without a database of DATABASE_NAME, Django only
    # warns that it cannot check the history.
    uv_run python -W ignore::RuntimeWarning manage.py makemigrations --check --dry-run \
        --settings=taflor_server.testing.settings
}

check_imports() {
    uv_run lint-imports
}

check_doc_refs() {
    # Every file path and symbol the docs and SPEC.md name exists (SPEC §13.1, G6).
    python3 "$root/scripts/doc_refs.py" check
}

check_reuse() {
    (cd "$root" && uvx --quiet --from "reuse==$REUSE_VERSION" reuse lint)
}

quick() {
    step "ruff" check_ruff
    step "migrations" check_migrations
    step "lint-imports" check_imports
    step "reuse" check_reuse
    step "version" check_version
    step "changelog" check_changelog
    step "doc refs" check_doc_refs
}

# --- units -------------------------------------------------------------------------------------

test_server() {
    # test_js_clients runs the client scripts (tests/*_client.mjs) with node, and they import the
    # testkit and the protocol package: their node packages first, as in the client unit.
    if command -v node >/dev/null; then node_packages || return 1; fi
    uv_run python manage.py test --noinput --parallel "$jobs"
}

# What decides whether DIR's node_modules is what its lock file installs: the lock file,
# package.json, node's version and every installed file (size, time, link target). It fails where
# find has no -printf, and then every run installs.
node_packages_state() {
    (
        cd "$1"
        {
            cat package.json package-lock.json
            node --version
            find node_modules ! -type d ! -path node_modules/.taflor-check \
                -printf '%P %y %s %T@ %l\n' 2>/dev/null | LC_ALL=C sort
        } | sha256sum
    )
}

# DIR's node packages, from its lock file. `npm ci` empties node_modules first, and a run next to
# this one may be reading it (TF-28). So one run at a time installs, and only when the folder isn't
# what the last install left: any changed, missing or added file brings a fresh install.
node_packages_of() {
    local dir="$1" state
    shift
    (
        if command -v flock >/dev/null; then
            exec 9<"$dir" && flock 9 || exit 1
        fi
        stamp="$dir/node_modules/.taflor-check"
        if [ -f "$stamp" ] && state="$(node_packages_state "$dir")" &&
            [ "$state" = "$(cat "$stamp")" ]; then
            exit 0
        fi
        (cd "$dir" && npm ci "$@" --prefer-offline --no-audit --no-fund --silent) || exit 1
        # A lock file without packages leaves no node_modules to stamp.
        if [ -d "$dir/node_modules" ] && state="$(node_packages_state "$dir")"; then
            echo "$state" >"$stamp"
        fi
    )
}

protocol_packages() {
    # protocol/'s node packages (yaml, ajv): its tests and the client's conformance test need them.
    node_packages_of "$root/protocol"
}

testkit_packages() {
    # The testkit's node packages (ajv, D9): its self-tests and every plugin's tests need them.
    node_packages_of "$root/testkit"
}

bundle_packages() {
    # The plugin bundler's pinned esbuild (S5-B1): its tests build every code plugin's bundle.
    # --ignore-scripts: esbuild finds its binary through the pinned @esbuild/<platform> package, so
    # its postinstall (which may fetch one) never runs; the user allows this on developer machines.
    node_packages_of "$root/scripts/bundle" --ignore-scripts
}

# Every node package the checks use, from the lock files, once per run: the server tests (through
# the client scripts), the client tests and the protocol tests need them, on a clean checkout too.
node_packages_installed=""
node_packages() {
    [ -n "$node_packages_installed" ] && return 0
    protocol_packages && testkit_packages && bundle_packages && node_packages_installed=1
}

test_client() {
    local script name status=0 plugins="$server/taflor_server/plugins"
    command -v node >/dev/null || { echo "node is not installed"; return 1; }
    node_packages || return 1
    # The fixture plugins' tests (tests/fixtures/plugins/*/tests/) are among these.
    (cd "$tests" && node --test $(find . -name 'test_*.mjs' | sort)) || status=1
    (cd "$root/testkit" && node --test $(find tests -name 'test_*.mjs' | sort)) || status=1
    # The bundled plugins' own tests (SPEC §7.15).
    if [ -d "$plugins" ] && [ -n "$(find "$plugins" -path '*/tests/test_*.mjs' -print -quit)" ]; then
        (cd "$plugins" && node --test $(find . -path '*/tests/test_*.mjs' | sort)) || status=1
    fi
    # Each code plugin bundled into a temporary folder and started from sources and from bundle by
    # the testkit (test_equivalence.mjs); the checkout keeps no _bundle/.
    (cd "$root/scripts/bundle" && node --test $(find tests -name 'test_*.mjs' | sort)) || status=1
    while IFS= read -r script; do
        name="${script#./}"
        (cd "$tests" && node "$name" >/dev/null) || { echo "   $name failed"; status=1; }
    done < <(cd "$tests" && find . -name '*_client.mjs' | sort)
    return "$status"
}

test_website() {
    local dist src status=0
    # On a copy of what git tracks (tracked_copy), so the build sees what a clean checkout has.
    src="$(mktemp -d)"
    dist="$(mktemp -d)"
    # This runs in a subshell (run_units): its exit removes both, also when the check is killed.
    # The paths go into the trap now: the locals are gone when the subshell exits.
    # shellcheck disable=SC2064
    trap "rm -rf $(printf '%q %q' "$src" "$dist")" EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    if tracked_copy "$src"; then
        # From the copy's root: pymdownx.snippets reads SPEC.md relative to it.
        cd "$src"
        if [ -f "$src/website/mkdocs.yml" ] && [ -f "$src/website/requirements-docs.txt" ]; then
            DIST="$dist" uv run --no-project --quiet \
                --with-requirements "$src/website/requirements-docs.txt" \
                bash "$src/website/build.sh" || status=1
        else
            DIST="$dist" bash "$src/website/build.sh" || status=1
        fi
        # The website's own tests (stdlib only): the demo's CSP hash matches its import map, and
        # tracked_copy leaves out what git doesn't track.
        python3 -m unittest discover -s "$src/website/tests" || status=1
        cd "$root"
    else
        status=1
    fi
    return "$status"
}

test_package() {
    local dist src
    # On a copy of what git tracks, as the release job's clean checkout: the build writes
    # plugins/<id>/_bundle/ there, never into this checkout.
    src="$(mktemp -d)"
    dist="$(mktemp -d)"
    # shellcheck disable=SC2064
    trap "rm -rf $(printf '%q %q' "$src" "$dist")" EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    # Then the smoke: a clean install of the wheels and a standalone start (G10).
    tracked_copy "$src" && bash "$src/scripts/build-packages.sh" "$dist" &&
        bash "$src/scripts/package-smoke.sh" "$dist"
}

test_protocol() {
    command -v node >/dev/null || { echo "node is not installed"; return 1; }
    (cd "$root/protocol" && uv run --frozen --quiet python -m unittest discover -s tests) &&
        node_packages && (cd "$root/protocol" && node --test $(find tests -name '*.test.js' | sort))
}

types_packages() {
    # The pinned TypeScript (scripts/types/package-lock.json), as the bundler's esbuild.
    node_packages_of "$root/scripts/types"
}

test_types() {
    # static/table/tsconfig.json: strict checkJs of the table client and the bundled plugins, no
    # output. tsc prints nothing and exits 0 when they are clean.
    command -v node >/dev/null || { echo "node is not installed"; return 1; }
    types_packages &&
        (cd "$root" && scripts/types/node_modules/.bin/tsc -p server/taflor_server/static/table --pretty false)
}

test_surface() {
    # The surface of this checkout against api-surface/baseline.json. It fails only once the
    # baseline is a 1.x release; before, it reports (RELEASING.md, API surface).
    command -v node >/dev/null || { echo "node is not installed"; return 1; }
    types_packages && python3 "$root/scripts/api_surface.py" check
}

test_browser() {
    # Chromium from the system, TAFLOR_CHROMIUM or Playwright's cache (testkit/src/browser.js).
    command -v node >/dev/null || { echo "node is not installed"; return 1; }
    testkit_packages || return 1
    if ! (cd "$root/testkit" && node --input-type=module \
        -e 'import { findChromium } from "./src/browser.js"; process.exit(findChromium() ? 0 : 1)'); then
        echo "no Chromium: install one or set TAFLOR_CHROMIUM"
        return 1
    fi
    bash "$root/scripts/browser-smoke.sh" chromium
}

test_registry() {
    local work
    # registry/ has a uv project of its own: taflor-server from ../server, ruff at its own pin.
    # This runs in a subshell (run_units): its exit removes the test database's folder.
    work="$(mktemp -d)"
    # shellcheck disable=SC2064
    trap "rm -rf $(printf '%q' "$work")" EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    cd "$root/registry" || return 1
    export REGISTRY_DEBUG=1 REGISTRY_DB_PATH="$work/service.sqlite3" REGISTRY_STATIC_ROOT="$work/static"
    uv sync --frozen --quiet &&
        uv run --frozen --quiet ruff check . &&
        uv run --frozen --quiet ruff format --check . &&
        uv run --frozen --quiet python manage.py makemigrations --check --dry-run &&
        uv run --frozen --quiet python -W ignore::UserWarning manage.py test --noinput --parallel "$jobs" \
            submissions registry_tools
}

run_in_subshell() {
    ("$@")
}

run_units() {
    local unit
    for unit in "$@"; do
        case "$unit" in
            server) step "server tests" test_server ;;
            client) step "client tests" test_client ;;
            website) step "website build" run_in_subshell test_website ;;
            protocol) step "protocol tests" test_protocol ;;
            package) step "package build" run_in_subshell test_package ;;
            types) step "types" test_types ;;
            surface) step "API surface" test_surface ;;
            browser) step "browser smoke" test_browser ;;
            registry) step "registry tests" run_in_subshell test_registry ;;
            ALL) run_units server client website protocol package types surface browser registry ;;
            *) echo "unknown unit: $unit" >&2; failed+=("unknown unit $unit") ;;
        esac
    done
}

join() {
    local IFS="|"
    local joined="$*"
    echo "${joined//|/, }"
}

summary() {
    if [ "${#failed[@]}" -eq 0 ]; then
        echo "checks passed: $(join "${passed[@]}")"
    else
        echo "checks FAILED: $(join "${failed[@]}")${passed[*]:+; passed: $(join "${passed[@]}")}"
        return 1
    fi
}

case "${1:-}" in
    units)
        units
        ;;
    run)
        shift
        quick
        run_units "$@"
        summary
        ;;
    full)
        quick
        run_units server client website protocol package types surface browser registry
        summary
        ;;
    tests)
        shift
        run_units "$@"
        summary
        ;;
    tracked-copy)
        tracked_copy "${2:?usage: scripts/check.sh tracked-copy DIR}"
        ;;
    node-packages)
        shift
        node_packages_of "$@"
        ;;
    *)
        sed -n '2,25p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
        exit 2
        ;;
esac
