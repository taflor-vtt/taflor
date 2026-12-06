#!/usr/bin/env bash
# Every commit in BASE..HEAD (merges aside) carries a "Signed-off-by:" line of its author, the
# Developer Certificate of Origin (SPEC §3.1). Sign off with `git commit -s`.
#
#   scripts/check-dco.sh BASE [HEAD]
set -euo pipefail

base="${1:?usage: scripts/check-dco.sh BASE [HEAD]}"
head="${2:-HEAD}"
status=0
count=0

for rev in "$base" "$head"; do
    if ! git rev-parse --verify --quiet "$rev^{commit}" >/dev/null; then
        echo "check-dco: unknown commit $rev (fetched with enough history?)" >&2
        exit 2
    fi
done

while IFS= read -r commit; do
    count=$((count + 1))
    author="$(git log -1 --format='%an <%ae>' "$commit")"
    if ! git log -1 --format='%(trailers:key=Signed-off-by,valueonly)' "$commit" \
        | grep -xF "$author" >/dev/null; then
        echo "$(git log -1 --format='%h %s' "$commit"): no \"Signed-off-by: $author\""
        status=1
    fi
done < <(git rev-list --no-merges "$base..$head")

if [ "$status" = 0 ]; then
    echo "DCO: $count commit(s) signed off"
fi
exit "$status"
