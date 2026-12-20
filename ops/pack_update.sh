#!/bin/bash
# Make the pack a puck is offered, from a commit, and sign the file that says so.
#
#   ops/pack_update.sh https://updates.example/aura              HEAD, into scratch/update/
#   ops/pack_update.sh https://updates.example/aura COMMIT OUT   another commit, another folder
#   ops/pack_update.sh --new-key                                 once: make the key packs are signed with
#
# The address is the https folder the three files will be served from. It is
# written into the manifest before it is signed, so it has to be known now.
# The script puts nothing there, and nothing on a puck: serving the folder,
# and the line in a puck's data/update_url (ADDRESS/manifest.json), are the
# lead's.
#
#   pack-COMMIT.tar     the commit as ops/deploy.sh would copy it (ops/deploy.exclude of
#                       that commit): no .git, no .env, no data, no models. COMMIT is
#                       the first twelve signs of the commit.
#   manifest.json       the commit, when the pack was made, its size, its checksum, its address
#   manifest.json.sig   our signature over manifest.json
#
# The tar has a name of its own so that the next pack can be put beside the
# one that is served, and the manifest changed only when it is whole there
# (ops/serve_update.sh). Under one name for every pack, the old tar had to be
# taken away before the new one was sent, and a puck that was told to fetch
# it in those minutes found nothing (14 December, 21:01, twice).
#
# The pack is made from the commit and not from the folder: what is not
# committed, here or by anybody else working in the checkout, cannot be in it.
#
# A puck believes a manifest only when it is signed with the key whose public
# half is in its tree (aura/device/update_key.pub). The private half stays on
# this machine, outside the repo: ~/.aura/update_key.pem, or the file
# AURA_UPDATE_KEY names. **Whoever has that file can put code on every puck,
# and without it no puck that is out takes another update: keep a copy of it
# somewhere safe.**
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
key="${AURA_UPDATE_KEY:-$HOME/.aura/update_key.pem}"
public="aura/device/update_key.pub"

if [ "${1:-}" = "--new-key" ]; then
    if [ -e "$key" ]; then
        echo "There is a key already: $key. It is not replaced: pucks that are out check with its public half." >&2
        exit 1
    fi
    mkdir -p "$(dirname "$key")"
    chmod 700 "$(dirname "$key")"
    (umask 077 && openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:prime256v1 -out "$key")
    openssl pkey -in "$key" -pubout -out "$root/$public"
    echo "private key: $key (keep a copy somewhere safe; it is never to be in the repo)"
    echo "public key:  $root/$public (commit it: a puck checks packs with the one in its tree)"
    exit 0
fi

address="${1:-}"
case "$address" in
    https://*) ;;
    *) echo "usage: ops/pack_update.sh https://ADDRESS-OF-THE-FOLDER [COMMIT] [OUT]   (or --new-key)" >&2; exit 2 ;;
esac
case "$address" in
    *[[:space:]\"\\]*) echo "The address has a sign in it that an address cannot have." >&2; exit 2 ;;
esac
address="${address%/}"
out="${3:-$root/scratch/update}"
if [ ! -f "$key" ]; then
    echo "There is no key to sign with at $key. Make one once with: ops/pack_update.sh --new-key" >&2
    exit 1
fi
if ! commit="$(git -C "$root" rev-parse --verify --quiet "${2:-HEAD}^{commit}")"; then
    echo "${2:-HEAD} is not a commit here." >&2
    exit 2
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir "$work/commit" "$work/pack"
git -C "$root" archive "$commit" | tar -xf - -C "$work/commit"
if [ ! -f "$work/commit/ops/deploy.exclude" ]; then
    echo "That commit has no ops/deploy.exclude, which says what a puck is not given." >&2
    exit 1
fi
rsync -a --exclude-from "$work/commit/ops/deploy.exclude" "$work/commit/" "$work/pack/"
if [ ! -f "$work/pack/$public" ]; then
    echo "That commit has no $public: a puck that ran it could check no later pack." >&2
    exit 1
fi
# A puck refuses a pack with a link in it (aura/device/update.py).
link="$(find "$work/pack" -type l -print -quit)"
if [ -n "$link" ]; then
    echo "The commit has a link in it, which a puck does not unpack: ${link#"$work/pack/"}" >&2
    exit 1
fi

mkdir -p "$out"
tar_name="pack-${commit:0:12}.tar"
# The folder has one pack: the tar of another commit that lies there is not what the manifest will name.
rm -f "$out"/pack.tar "$out"/pack-*.tar "$out/manifest.json" "$out/manifest.json.sig"
names=()
while IFS= read -r -d '' name; do
    names+=("${name#./}")
done < <(cd "$work/pack" && find . -mindepth 1 -maxdepth 1 -print0)
if [ "${#names[@]}" -eq 0 ]; then
    echo "Nothing of that commit is left to pack." >&2
    exit 1
fi
# Without the Mac's own notes on each file, which are not the commit's.
COPYFILE_DISABLE=1 tar --no-xattrs -C "$work/pack" -cf "$out/$tar_name" "${names[@]}"

size="$(wc -c < "$out/$tar_name" | tr -d ' ')"
checksum="$(openssl dgst -sha256 -r "$out/$tar_name" | awk '{print $1}')"
made="$(date +%s)"
# The version of apply (setup/apply.sh) the commit's install script is written for: a puck whose
# apply is older does not take the pack. 0 for a commit of before apply.
needs_apply=0
if [ -f "$work/commit/setup/apply.sh" ]; then
    needs_apply="$(sed -n 's/^APPLY_VERSION=\([0-9][0-9]*\)$/\1/p' "$work/commit/setup/apply.sh" | head -1)"
fi
printf '{"commit": "%s", "made": %s, "sha256": "%s", "size": %s, "url": "%s/%s", "needs_apply": %s}\n' \
    "$commit" "$made" "$checksum" "$size" "$address" "$tar_name" "${needs_apply:-0}" > "$out/manifest.json"
openssl dgst -sha256 -sign "$key" -out "$out/manifest.json.sig" "$out/manifest.json"
# The key that signed has to be the one this commit's pucks will check the next pack with.
if ! openssl dgst -sha256 -verify "$work/pack/$public" -signature "$out/manifest.json.sig" "$out/manifest.json" > /dev/null 2>&1; then
    rm -f "$out/$tar_name" "$out/manifest.json" "$out/manifest.json.sig"
    echo "The key at $key is not the one whose public half is in that commit ($public). Nothing was written." >&2
    exit 1
fi

echo "commit: $commit"
echo "made:   $made"
echo "size:   $size"
echo "sha256: $checksum"
echo "wrote:  $out/$tar_name"
echo "wrote:  $out/manifest.json"
echo "wrote:  $out/manifest.json.sig"
echo "A puck looks at $address/manifest.json (the one line of its data/update_url)."
echo "Served from a GitHub release by: AURA_LEAD=1 ops/serve_update.sh $out"
