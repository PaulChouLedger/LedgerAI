#!/bin/bash
# Make the pack a puck is offered, from a commit, and sign the file that says so.
#
#   ops/pack_update.sh https://updates.example/aura              HEAD, into scratch/update/
#   ops/pack_update.sh https://updates.example/aura COMMIT OUT   another commit, another folder
#   ops/pack_update.sh --bridge FOLDER https://...               with the pack in FOLDER as its bridge (below)
#   ops/pack_update.sh --moved-to https://NEW/manifest.json https://...
#                                                                a puck that reads it looks at NEW from now on (below)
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
# **A pack whose commit needs a newer apply (setup/apply.sh, APPLY_VERSION)
# than the pucks have carries the pack that brings it: its bridge.** A puck
# cannot be given a new apply but by a pack, and a pack is not taken by a
# puck whose apply is older than it needs (APPLY_NEEDED of the commit's
# setup/install_board.sh); so the pack of a commit whose apply is new, and
# whose install still needs only the old one, is made first, served, and then
# given here with --bridge: its manifest and signature go into this pack's
# manifest (base64), and its tar into OUT beside this one, where
# ops/serve_update.sh sends it and keeps it. A puck with the old apply takes
# the bridge, its apply is put in place at the first start after it was
# proven (setup/promote.sh), and then it takes this pack. A pack that needs
# more than apply 1, which every puck has, is not made without one;
# `--bridge none` makes it all the same, for pucks that all have it.
#
# **When the update file is to be published elsewhere, the pack served at the
# old address says so** (--moved-to: the new manifest's whole address, signed
# with the rest). A puck that reads it looks at the new address, and from then
# on looks there, only once a manifest signed with our key is served there
# (aura/device/update.py): so serve a pack at the new address first, then
# this one at the old. Pucks that are out cannot be given a new
# line in data/update_url any other way.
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

bridge=""
moved_to=""
while :; do
    case "${1:-}" in
        --bridge)
            bridge="${2:-}"
            [ -n "$bridge" ] || { echo "--bridge needs the folder of the pack that is the bridge, or none" >&2; exit 2; }
            shift 2 ;;
        --moved-to)
            moved_to="${2:-}"
            case "$moved_to" in
                https://*/manifest.json) ;;
                *) echo "--moved-to needs the whole https address of the manifest at the new place (.../manifest.json)" >&2; exit 2 ;;
            esac
            case "$moved_to" in
                *[[:space:]\"\\]*) echo "The address moved to has a sign in it that an address cannot have." >&2; exit 2 ;;
            esac
            shift 2 ;;
        *) break ;;
    esac
done
address="${1:-}"
case "$address" in
    https://*) ;;
    *) echo "usage: ops/pack_update.sh [--bridge FOLDER|none] [--moved-to https://NEW/manifest.json] https://ADDRESS-OF-THE-FOLDER [COMMIT] [OUT]   (or --new-key)" >&2; exit 2 ;;
esac
case "$address" in
    *[[:space:]\"\\]*) echo "The address has a sign in it that an address cannot have." >&2; exit 2 ;;
esac
address="${address%/}"
if [ -n "$moved_to" ] && [ "$moved_to" = "$address/manifest.json" ]; then
    echo "--moved-to names the address this pack is served from: it has not moved." >&2
    exit 2
fi
moved_json=""
[ -z "$moved_to" ] || moved_json="$(printf ', "moved_to": "%s"' "$moved_to")"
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

said_in() {
    python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ""))' "$1" "$2" 2>/dev/null
}
apply_version_in() { sed -n 's/^APPLY_VERSION=\([0-9][0-9]*\)$/\1/p' | head -1; }
# The oldest apply (setup/apply.sh) that can run the commit's install script with --from-pack
# (APPLY_NEEDED in it; the commit's own APPLY_VERSION for a commit that does not say): a puck whose
# apply is older does not take the pack, but its bridge. 0 for a commit of before apply.
needs_apply=0
if [ -f "$work/commit/setup/install_board.sh" ]; then
    needs_apply="$(sed -n 's/^APPLY_NEEDED=\([0-9][0-9]*\)$/\1/p' "$work/commit/setup/install_board.sh" | head -1)"
fi
if [ -z "$needs_apply" ] && [ -f "$work/commit/setup/apply.sh" ]; then
    needs_apply="$(apply_version_in < "$work/commit/setup/apply.sh")"
fi
needs_apply="${needs_apply:-0}"

# The bridge, checked before anything is written: what a puck with an older apply takes first.
bridge_json=""
if [ "$bridge" = none ]; then
    bridge=""
elif [ -n "$bridge" ]; then
    bridge="$(cd "$bridge" 2>/dev/null && pwd)" || { echo "There is no folder ${2:-} for the bridge." >&2; exit 1; }
    mkdir -p "$out"
    if [ "$bridge" = "$(cd "$out" && pwd)" ]; then
        echo "The bridge's folder is the one this pack is written into: make the bridge into a folder of its own." >&2
        exit 1
    fi
    for name in manifest.json manifest.json.sig; do
        [ -f "$bridge/$name" ] || { echo "$bridge has no $name: it is not a pack this script made." >&2; exit 1; }
    done
    if ! openssl dgst -sha256 -verify "$work/pack/$public" -signature "$bridge/manifest.json.sig" "$bridge/manifest.json" > /dev/null 2>&1; then
        echo "The bridge's manifest is not signed with the key whose public half is in this commit." >&2
        exit 1
    fi
    bridge_commit="$(said_in "$bridge/manifest.json" commit)"
    bridge_url="$(said_in "$bridge/manifest.json" url)"
    bridge_tar="${bridge_url##*/}"
    bridge_needs="$(said_in "$bridge/manifest.json" needs_apply)"
    bridge_needs="${bridge_needs:-0}"
    if [ -n "$(said_in "$bridge/manifest.json" bridge)" ]; then
        echo "The bridge has a bridge of its own: a puck takes one step at a time." >&2
        exit 1
    fi
    if [ "${bridge_url%/*}" != "$address" ]; then
        echo "The bridge is to be served from ${bridge_url%/*}, not from $address: both are sent to one release." >&2
        exit 1
    fi
    if [ ! -f "$bridge/$bridge_tar" ] \
            || [ "$(openssl dgst -sha256 -r "$bridge/$bridge_tar" | awk '{print $1}')" != "$(said_in "$bridge/manifest.json" sha256)" ]; then
        echo "$bridge has not the tar its manifest was signed for ($bridge_tar)." >&2
        exit 1
    fi
    brings="$(git -C "$root" show "$bridge_commit:setup/apply.sh" 2>/dev/null | apply_version_in)"
    if [ "${brings:-0}" -lt "$needs_apply" ]; then
        echo "The bridge (${bridge_commit:0:12}) brings apply ${brings:-0}, and this pack needs $needs_apply: it is no bridge to it." >&2
        exit 1
    fi
    if [ "$bridge_needs" -ge "$needs_apply" ]; then
        echo "The bridge needs apply $bridge_needs itself, as much as this pack: a puck that cannot take the one cannot take the other." >&2
        exit 1
    fi
    bridge_json="$(printf ', "bridge": {"manifest": "%s", "signature": "%s"}' \
        "$(openssl base64 -A < "$bridge/manifest.json")" "$(openssl base64 -A < "$bridge/manifest.json.sig")")"
elif [ "$needs_apply" -gt 1 ]; then
    echo "This commit needs apply $needs_apply, and pucks may have 1: give the pack that brings it with --bridge FOLDER (or --bridge none when every puck has it)." >&2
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
if [ -n "$bridge" ]; then
    cp "$bridge/$bridge_tar" "$out/$bridge_tar"
fi
printf '{"commit": "%s", "made": %s, "sha256": "%s", "size": %s, "url": "%s/%s", "needs_apply": %s%s}\n' \
    "$commit" "$made" "$checksum" "$size" "$address" "$tar_name" "$needs_apply" "$bridge_json$moved_json" > "$out/manifest.json"
openssl dgst -sha256 -sign "$key" -out "$out/manifest.json.sig" "$out/manifest.json"
# The key that signed has to be the one this commit's pucks will check the next pack with.
if ! openssl dgst -sha256 -verify "$work/pack/$public" -signature "$out/manifest.json.sig" "$out/manifest.json" > /dev/null 2>&1; then
    rm -f "$out/$tar_name" "$out/manifest.json" "$out/manifest.json.sig" "$out"/pack-*.tar
    echo "The key at $key is not the one whose public half is in that commit ($public). Nothing was written." >&2
    exit 1
fi

echo "commit: $commit"
echo "made:   $made"
echo "size:   $size"
echo "sha256: $checksum"
echo "wrote:  $out/$tar_name"
if [ -n "$bridge" ]; then
    echo "bridge: the pack of $bridge_commit (apply $brings), for a puck whose apply is older than $needs_apply"
    echo "wrote:  $out/$bridge_tar"
fi
echo "wrote:  $out/manifest.json"
echo "wrote:  $out/manifest.json.sig"
echo "A puck looks at $address/manifest.json (the one line of its data/update_url)."
if [ -n "$moved_to" ]; then
    echo "moved:  a puck that reads it looks at $moved_to from then on, once a manifest signed by us is served there"
fi
echo "Served from a GitHub release by: AURA_LEAD=1 ops/serve_update.sh $out"
