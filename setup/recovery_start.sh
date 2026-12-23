#!/bin/bash
# What the app's unit starts: the tree's boot script, or the restore page.
#
#   recovery_start.sh ROOT
#
# This file is copied out of the tree, to /usr/local/lib/aura/start, so a
# pack that broke or left out boot/start_aura.sh can still be restored. The
# restore page is started when:
#   - restore was asked for (~/.cache/aura/recovery);
#   - the tree has no boot script;
#   - the app has been started three times since the screen last came up.
set -u

root="${1:-}"
root="${root%/}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cache="${AURA_RECOVERY_CACHE:-$HOME/.cache/aura}"
flag="$cache/recovery"
starts="$cache/recovery_starts"
mkdir -p "$cache"

n=0
if [ -f "$starts" ]; then
    n="$(tr -cd '0-9' < "$starts")"
fi
n="${n:-0}"

if [ -f "$flag" ] || [ ! -f "$root/boot/start_aura.sh" ] || [ "$n" -ge 3 ]; then
    echo "[recovery] The restore page is started (asked for, no boot script, or the app did not come up)"
    exec bash "$here/recovery.sh" "$root"
fi

echo $((n + 1)) > "$starts"
rm -f "$cache/app_up" 2>/dev/null || true
mkdir -p "$cache"
: > "$cache/started_outside"
exec bash "$root/boot/start_aura.sh"
