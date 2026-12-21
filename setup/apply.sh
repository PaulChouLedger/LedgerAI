#!/bin/bash
# Bring what is installed on a puck in line with the tree in place: what one
# tap on Update leaves for nobody to type.
#
#   apply ROOT ACCOUNT    as root, before every start of the app (ExecStartPre=+ of aura4.service)
#   apply --version       the version of this file (a pack's needs_apply is held to it)
#
# setup/install_board.sh --stage units copies this file to
# /usr/local/lib/aura/apply, root's, with a copy of the key packs are signed
# with beside it (update_key.pub). **A pack changes neither, nor the guard,
# while it is not proven**: they are what it is trusted by and its way back.
# Its install leaves its own copies aside, and setup/promote.sh puts them in
# place at the first start after it was proven. A pack that needs more of
# this file than it has says so in its manifest (needs_apply); the app then
# takes the pack that brings it first (its "bridge"), and only a puck that
# can take neither is told "This update needs a service visit".
#
# A tree that came by a pack has, in its .deploy_stamp, the pack's checksum
# (sha256:), and the app keeps the pack and its signed manifest in
# ROOT/data/update/ (CHECKSUM.tar, CHECKSUM.json, CHECKSUM.json.sig). Once
# for each pack, this:
#   1. copies the three into a folder of root's, and checks there that the
#      manifest is signed with its own key, that it is for this tree's commit
#      and checksum, and that the pack is the one it names. Nothing it runs as
#      root is read from the tree, which the app's account can write;
#   2. unpacks that copy, and runs its install script, as root, with
#      --from-pack: the stages system and units, asking nothing;
#   3. runs the same copy's --prepare as the account: the Python environment
#      and the models, which the app made before the tap put the pack in place
#      and which are then whole (it asks nothing of the network);
#   4. notes the pack as done (STATE/applied). A change to the kernel's
#      command line holds only from the board's next start: it leaves a note
#      in NOTE_DIR, which the Update page reads ("Restart to finish") and
#      which the next start takes away (/run is new at each).
# A tree that came by no pack (a deploy, the install) is given only its
# environment and models, by its own script as the account: nothing of it
# runs as root.
#
# **It fails a start only while the pack is not proven** (ROOT/.update_pending):
# the guard then puts the tree before back at the next start, and this brings
# what is installed in line with that one. A tree that is proven is started
# whatever happens here: a start without the network is not to keep her dark.
set -u

APPLY_VERSION=1

if [ "${1:-}" = --version ]; then
    echo "$APPLY_VERSION"
    exit 0
fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
key="${AURA_APPLY_KEY:-$here/update_key.pub}"
state="${AURA_APPLY_STATE:-/var/lib/aura/apply}"
note_dir="${AURA_APPLY_NOTE:-/run/aura-apply}"
boot_config="${AURA_APPLY_BOOT_CONFIG:-/boot/extlinux/extlinux.conf}"

# runuser and the like are /usr/sbin's, which the app's unit of before 21 December left off its PATH.
PATH="$PATH:/usr/sbin:/sbin"

root="${1:-}"
account="${2:-}"
if [ -z "$root" ] || [ -z "$account" ]; then
    echo "usage: apply ROOT ACCOUNT | apply --version" >&2
    exit 0
fi
root="${root%/}"
home="$(getent passwd "$account" | cut -d: -f6)"
if [ -z "$home" ]; then
    echo "[apply] There is no account $account: nothing is done"
    exit 0
fi

pending=0
[ -f "$root/.update_pending" ] && pending=1

# Why nothing more is done. The start goes on unless the pack is not proven yet.
stop() {
    echo "[apply] $*"
    if [ "$pending" = 1 ]; then
        echo "[apply] The pack is not proven, so the app is not started: the guard puts the tree before back at the next start"
        exit 1
    fi
    exit 0
}

as_account() {
    runuser -u "$account" -- env HOME="$home" "$@"
}

line_of() { sed -n "s/^$1: *//p" "$2" 2>/dev/null | head -1; }

said_in() {
    python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ""))' "$1" "$2" 2>/dev/null
}

digest() { sha256sum "$1" | awk '{print $1}'; }

checksum="$(line_of sha256 "$root/.deploy_stamp" | tr -cd '0-9a-f')"
commit="$(line_of commit "$root/.deploy_stamp" | tr -cd '0-9a-f')"

if [ -z "$checksum" ]; then
    # Not from a pack: the tree's own --prepare, as the account and nothing more.
    if [ ! -f "$root/setup/install_board.sh" ]; then
        echo "[apply] $root came by no pack and has no install script: nothing is done"
        exit 0
    fi
    as_account bash "$root/setup/install_board.sh" --prepare | sed 's/^/[apply] /'
    [ "${PIPESTATUS[0]}" = 0 ] || stop "The environment or the models of $root could not be made"
    exit 0
fi

if [ "$(cat "$state/applied" 2>/dev/null)" = "$checksum" ]; then
    echo "[apply] What is installed is in line with the pack ${commit:0:8} already"
    exit 0
fi

kept="$root/data/update/$checksum"
[ -f "$kept.tar" ] && [ -f "$kept.json" ] && [ -f "$kept.json.sig" ] \
    || stop "The pack this tree came by (${commit:0:8}) is not kept in $root/data/update: what is installed is left as it is"
[ -f "$key" ] || stop "There is no key at $key to check the pack with: what is installed is left as it is"

mkdir -p -m 755 "$state"
work="$state/work"
rm -rf "$work"
mkdir -m 755 "$work" "$work/tree" || stop "No folder could be made at $work"
cp "$kept.json" "$work/manifest.json" && cp "$kept.json.sig" "$work/manifest.json.sig" && cp "$kept.tar" "$work/pack.tar" \
    || stop "The pack could not be copied out of the tree"

openssl dgst -sha256 -verify "$key" -signature "$work/manifest.json.sig" "$work/manifest.json" >/dev/null 2>&1 \
    || stop "The pack's manifest is not signed with the key apply has: nothing of it is run"
[ "$(said_in "$work/manifest.json" sha256)" = "$checksum" ] && [ "$(said_in "$work/manifest.json" commit)" = "$commit" ] \
    || stop "The signed manifest is not this tree's (commit ${commit:0:8}): nothing of it is run"
[ "$(digest "$work/pack.tar")" = "$checksum" ] || stop "The pack is not the one the signed manifest names: nothing of it is run"
needs="$(said_in "$work/manifest.json" needs_apply)"
case "$needs" in ''|*[!0-9]*) needs=0 ;; esac
[ "$needs" -le "$APPLY_VERSION" ] \
    || stop "The pack needs apply version $needs and this is $APPLY_VERSION: it needs a service visit"

tar -xf "$work/pack.tar" -C "$work/tree" --no-same-owner --no-same-permissions 2>/dev/null \
    || stop "The pack could not be unpacked"
chmod -R a+rX "$work/tree"

echo "[apply] What is installed is brought in line with the pack ${commit:0:8}"
before="$(digest "$boot_config" 2>/dev/null)"
AURA_TREE="$root" AURA_ACCOUNT="$account" HOME="$home" AURA_INSTALL_LOG="$state/install.log" \
    bash "$work/tree/setup/install_board.sh" --from-pack | sed 's/^/[apply] /'
[ "${PIPESTATUS[0]}" = 0 ] || stop "What is installed could not be brought in line with the pack ${commit:0:8} ($state/install.log)"
if [ "$(digest "$boot_config" 2>/dev/null)" != "$before" ]; then
    mkdir -p "$note_dir"
    echo "the kernel's command line changed; it holds from the board's next start" > "$note_dir/restart"
    echo "[apply] The kernel's command line changed: it holds from the board's next start (Restart to finish)"
fi

as_account AURA_MODELS_DIR="$root/models" bash "$work/tree/setup/install_board.sh" --prepare | sed 's/^/[apply] /'
[ "${PIPESTATUS[0]}" = 0 ] || stop "The environment or the models of the pack ${commit:0:8} could not be made"

echo "$checksum" > "$state/applied"
rm -rf "$work"
echo "[apply] What is installed is in line with the pack ${commit:0:8}"
exit 0
