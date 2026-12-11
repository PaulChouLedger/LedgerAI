#!/bin/bash
# Put the previous tree back when an update did not finish starting.
#
# The first boot after a pack is put in place finds .update_pending and
# marks .update_tried, then the app starts. If that start does not reach
# boot.complete, the app is started again and both files are still there:
# this puts <root>.previous back in <root>'s place. .env, data and models
# move with the tree that runs, when the other one does not have them.
#
#   boot/rollback_update.sh /path/to/the/tree
set -u
root="${1:?}"
pending="$root/.update_pending"
tried="$root/.update_tried"
previous="$root.previous"

move_kept() {
    from="$1"
    to="$2"
    for name in .env data models; do
        if [ -e "$from/$name" ] && [ ! -e "$to/$name" ]; then
            mv "$from/$name" "$to/$name"
        fi
    done
}

if [ -f "$pending" ] && [ -f "$tried" ] && [ -d "$previous" ]; then
    failed="$root.failed"
    rm -rf "$failed"
    move_kept "$root" "$previous"
    mv "$root" "$failed"
    mv "$previous" "$root"
    rm -f "$root/.update_pending" "$root/.update_tried"
    echo "[update] The pack did not finish starting — the previous tree is back"
    exit 0
fi
if [ -f "$pending" ]; then
    touch "$tried"
fi
