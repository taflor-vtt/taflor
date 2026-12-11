#!/bin/sh
# The only command the registry's deploy key may run (its authorized_keys line: website/README.md,
# "The plugin registry").
# The registry's publish workflow (taflor/registry) uses it twice per run:
#
#   rsync ... publish/ <host>:      uploads the signed tree into incoming/ (rrsync, write-only)
#   activate <sha256 of SHA256SUMS> makes incoming/ the served release
#
# activate checks that incoming/SHA256SUMS is the one the run computed and that every file it
# names is there with that hash. It hard-links exactly those files into releases/<name>/ and
# points current at it in one rename. nginx serves /registry/ from current
# (website/nginx/default.conf), so a request sees the old release or the new one, never a mix or
# a half upload. A file the new index doesn't name (a version blocked as malware) isn't in the
# new release. The last releases stay for a rollback.
#
# TAFLOR_REGISTRY_DIR is the folder that deployment.yml mounts into the web container.
set -eu
umask 022

dir="${TAFLOR_REGISTRY_DIR:-$HOME/deployments/taflor/registry}"
keep="${TAFLOR_REGISTRY_KEEP:-5}"
command="${SSH_ORIGINAL_COMMAND:-}"

die() {
    echo "registry-receive: $*" >&2
    exit 1
}

mkdir -p "$dir/incoming" "$dir/releases"
# Uploads and activations take turns, so activate never checks a tree that an upload is changing.
exec 9>"$dir/.lock"

case "$command" in
"rsync --server "*)
    flock 9
    exec rrsync -wo "$dir/incoming"
    ;;
"activate "*) ;;
*) die "not allowed: ${command:-an interactive login}" ;;
esac

sums="${command#activate }"
case "$sums" in
*[!0-9a-f]*) die "activate takes the sha256 of SHA256SUMS" ;;
esac
[ "${#sums}" -eq 64 ] || die "activate takes the sha256 of SHA256SUMS"

flock 9
cd "$dir/incoming"
[ -f SHA256SUMS ] || die "nothing uploaded: incoming/SHA256SUMS is missing"
printf '%s  SHA256SUMS\n' "$sums" | sha256sum --check --status ||
    die "incoming/SHA256SUMS isn't this run's (another upload came in between)"
# Only index.json and files below files/, one per line, as sha256sum writes them.
if LC_ALL=C grep -E -v -q '^[0-9a-f]{64}  (index\.json|files/[^[:cntrl:]\\]+)$' SHA256SUMS; then
    die "SHA256SUMS names something other than index.json and files/..."
fi
grep -q '^[0-9a-f]\{64\}  index\.json$' SHA256SUMS || die "SHA256SUMS has no index.json"
sha256sum --check --strict --quiet SHA256SUMS || die "the upload is incomplete or changed"
# sha256sum follows a symlink and ln would link the symlink itself, which nginx would then follow
# inside its container. The publish workflow uploads none (rsync without --links).
if [ -n "$(find . -type l -print -quit)" ]; then
    die "incoming/ holds a symlink"
fi

name="$(date -u +%Y%m%dT%H%M%SZ)-$(printf '%s' "$sums" | cut -c1-12)"
new="$dir/releases/$name"
[ ! -e "$new" ] || die "releases/$name exists"
rm -rf "$new.part"
mkdir "$new.part"
while IFS= read -r line; do
    path="${line#*  }"
    case "/$path/" in
    *//* | */./* | */../*) die "not a plain path: $path" ;;
    esac
    case "$path" in
    */*) mkdir -p "$new.part/${path%/*}" ;;
    esac
    ln "$path" "$new.part/$path"
done <SHA256SUMS
mv "$new.part" "$new"

# A run killed between these two lines leaves current.new behind.
rm -f "$dir/current.new"
ln -s "releases/$name" "$dir/current.new"
mv -T "$dir/current.new" "$dir/current"
echo "registry-receive: serving releases/$name"

# The newest releases stay, the served one always.
cd "$dir/releases"
ls -1 | grep -v '\.part$' | sort -r | tail -n +"$((keep + 1))" | while IFS= read -r old; do
    [ "$old" = "$name" ] || rm -rf -- "$old"
done
