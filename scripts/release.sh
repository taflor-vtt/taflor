#!/usr/bin/env bash
# Prepare a release locally: check the API surface, set the version, write the surface baseline,
# pin the docs' install examples to it, compile the changelog, commit, tag, start the next
# development version. Never pushes; pushing the tag starts the release job (SPEC §13.5).
#
#   scripts/release.sh X.Y.Z [NEXT]   NEXT defaults to the next minor, X.(Y+1).0.dev0
#   scripts/release.sh notes X.Y.Z    print the changelog section of X.Y.Z (the release job uses it)
#
# Run it on an up-to-date main whose tree passed `claude-herdr check --full`
# (RELEASING.md).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
TOWNCRIER=(uvx --quiet --from "towncrier==26.9.0" towncrier)

die() {
    echo "release: $*" >&2
    exit 1
}

notes() {
    # From the version's heading to the next one; the heading itself stays out.
    local version="$1"
    awk -v heading="## $version " '
        index($0, heading) == 1 { found = 1; next }
        found && /^## / { exit }
        found { print }
        END { if (!found) exit 1 }
    ' CHANGELOG.md | sed -e '/./,$!d'
}

if [ "${1:-}" = notes ]; then
    [ -n "${2:-}" ] || die "usage: scripts/release.sh notes X.Y.Z"
    notes "$2" || die "CHANGELOG.md has no section for $2"
    exit 0
fi

version="${1:-}"
[[ "$version" =~ ^([0-9]+)\.([0-9]+)\.([0-9]+)$ ]] || die "usage: scripts/release.sh X.Y.Z [NEXT]"
next="${2:-${BASH_REMATCH[1]}.$((BASH_REMATCH[2] + 1)).0.dev0}"
[[ "$next" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.dev[0-9]+$ ]] || die "NEXT must be X.Y.Z.devN, not $next"

[ "$(git rev-parse --abbrev-ref HEAD)" = main ] || die "not on main"
[ -z "$(git status --porcelain)" ] || die "the working tree is not clean"
! git rev-parse --verify --quiet "refs/tags/$version" >/dev/null || die "tag $version exists"
current="$(scripts/version.py show)"
[[ "$current" == "$version".dev* ]] || die "VERSION is $current; expected $version.devN"
scripts/version.py check >/dev/null || die "the version copies disagree (scripts/version.py check)"
ls changes/*.md 2>/dev/null | grep -v '/README.md$' >/dev/null || die "no changelog fragments in changes/"

# Stage exactly what version.py writes (VERSION and every copy), so a new copy can't be missed.
stage_version() {
    local -a paths
    mapfile -t paths < <(scripts/version.py paths)
    git add -A -- "${paths[@]}"
}

# A missed copy must stop the script, not end up in a bad tag or commit.
committed() {
    scripts/version.py check >/dev/null || die "the version copies disagree after $1"
    git diff --quiet HEAD || die "uncommitted changes after $1: $(git status --porcelain | tr '\n' ' ')"
}

# The API surface against the last release (RELEASING.md, API surface): a refused change stops
# the release before anything is written.
(cd scripts/types && npm ci --prefer-offline --no-audit --no-fund --silent)
scripts/api_surface.py check || die "the API surface check refuses the release (scripts/api_surface.py check)"

scripts/version.py set "$version"
# This release's surface becomes the baseline of the next check, and reviewed.toml empties.
scripts/api_surface.py update "$version"
# The docs' install examples name the release (scripts/docs_pins.py has the list of pins).
scripts/docs_pins.py set "$version"
"${TOWNCRIER[@]}" build --yes --version "$version"
stage_version
git add -A -- docs
git add -A CHANGELOG.md changes api-surface
git commit --quiet --signoff -m "Release $version"
committed "the release commit"
git tag --annotate --cleanup=verbatim "$version" --file - <<EOF
Taflor $version

$(notes "$version")
EOF

scripts/version.py set "$next"
stage_version
git commit --quiet --signoff -m "Start $next"
committed "the next-version commit"

echo "Tagged $version; main is at $next. Nothing is pushed. With the user's OK:"
echo "    git push origin main $version"
