#!/bin/bash
# Put in place what a pack brought of the update's own way: apply, the guard
# and the key packs are checked with.
#
#   promote ROOT    as root, before every start of the app, after the guard and
#                   before apply (ExecStartPre=-+ of aura4.service)
#   promote watch ROOT UNIT
#                   as root, every minute (aura-promote.timer), and only while
#                   UNIT, the app, runs: a proven pack's set is put in place
#                   without a restart. Says nothing while a pack is not proven.
#
# A pack's install (setup/install_board.sh --from-pack, which apply runs as
# root from the signed pack's own copy) leaves that pack's setup/apply.sh,
# setup/update_guard.sh and aura/device/update_key.pub in STAGED, with the
# pack's checksum beside them (pack), and changes none of the ones in place:
# a pack is put back, if it is, by the way back it came with. Once that pack
# is proven (ROOT/.update_pending gone, and the tree's stamp still the pack's)
# they are checked and each is put in place by one rename, the one before
# kept as NAME.previous. A staged set whose pack does not run here (it was put
# back) is let go. So every change to the way back reaches a puck by a tap: it
# holds within a minute of the pack that brought it being proven, or from the
# app's next start if that comes first.
#
# It never fails a start: what cannot be put in place stays staged, and what is
# in place stays as it was.
set -u

lib="${AURA_PROMOTE_LIB:-/usr/local/lib/aura}"
owner="${AURA_PROMOTE_OWNER:-root}"
staged="$lib/staged"

say() { echo "[promote] $*"; }
owner_of() { stat -c %U "$1" 2>/dev/null || stat -f %Su "$1" 2>/dev/null; }
version_of() { sed -n 's/^APPLY_VERSION=\([0-9][0-9]*\)$/\1/p' "$1" 2>/dev/null | head -1; }

watching=""
if [ "${1:-}" = watch ]; then
    watching="${3:-}"
    [ -n "$watching" ] || set -- ""
    shift
fi
root="${1:-}"
root="${root%/}"
if [ -z "$root" ]; then
    echo "usage: promote ROOT | promote watch ROOT UNIT" >&2
    exit 0
fi
[ -d "$staged" ] || exit 0

# From the timer, only while the app runs: while it starts, apply may be staging a pack's set.
if [ -n "$watching" ] && [ "$(systemctl is-active "$watching" 2>/dev/null)" != active ]; then
    exit 0
fi
# The timer's run and the one before a start do not put things in place at once.
if command -v flock >/dev/null 2>&1; then
    exec 9>"$lib/.promote.lock" || exit 0
    flock -w 120 9 || exit 0
    [ -d "$staged" ] || exit 0
fi

# What runs as root is only what root put there: a staged file the app's account could write is not taken.
for path in "$staged" "$staged"/*; do
    [ -e "$path" ] || continue
    if [ "$(owner_of "$path")" != "$owner" ]; then
        say "$path is not $owner's: nothing staged is put in place"
        exit 0
    fi
done

pack="$(tr -cd '0-9a-f' < "$staged/pack" 2>/dev/null)"
running="$(sed -n 's/^sha256: *//p' "$root/.deploy_stamp" 2>/dev/null | head -1 | tr -cd '0-9a-f')"
if [ -z "$pack" ] || [ "$pack" != "$running" ]; then
    rm -rf "$staged"
    say "What was staged came with a pack that does not run here (it was put back): let go"
    exit 0
fi
if [ -e "$root/.update_pending" ]; then
    [ -n "$watching" ] && exit 0
    say "What the pack ${pack:0:8} brought of the update's own way waits until the pack is proven"
    exit 0
fi

problem=""
if [ -f "$staged/apply" ]; then
    version="$(bash "$staged/apply" --version 2>/dev/null)"
    live="$(version_of "$lib/apply")"
    if ! bash -n "$staged/apply" 2>/dev/null; then
        problem="apply cannot be read"
    elif [ "$version" != "$(version_of "$staged/apply")" ] || [ -z "$version" ] || [ "$version" -lt 1 ]; then
        problem="apply does not say its version"
    elif [ "$version" -lt "${live:-0}" ]; then
        problem="apply is version $version, older than the $live in place"
    fi
fi
if [ -z "$problem" ] && [ -f "$staged/update_guard" ] && ! bash -n "$staged/update_guard" 2>/dev/null; then
    problem="the guard cannot be read"
fi
for script in start recovery.sh recovery_watch; do
    if [ -z "$problem" ] && [ -f "$staged/$script" ] && ! bash -n "$staged/$script" 2>/dev/null; then
        problem="the restore page's $script cannot be read"
    fi
done
if [ -z "$problem" ] && [ -d "$staged/screen" ] && [ ! -f "$staged/screen/RestorePage.qml" ]; then
    problem="the restore page's look cannot be read"
fi
for script in recovery.py recovery_page.py; do
    if [ -z "$problem" ] && [ -f "$staged/$script" ] \
            && ! python3 -c "import pathlib,sys; compile(pathlib.Path(sys.argv[1]).read_text(), sys.argv[1], 'exec')" "$staged/$script" 2>/dev/null; then
        problem="the restore page's $script cannot be read"
    fi
done
if [ -z "$problem" ] && [ -f "$staged/update_key.pub" ] \
        && ! openssl pkey -pubin -in "$staged/update_key.pub" -noout 2>/dev/null; then
    problem="the key is not a public key"
fi
if [ -n "$problem" ]; then
    # The timer says it once a pack, not every minute.
    if [ -n "$watching" ]; then
        [ "$(cat "$lib/.promote.said" 2>/dev/null)" = "$pack" ] && exit 0
        echo "$pack" > "$lib/.promote.said" 2>/dev/null
    fi
    say "What the pack ${pack:0:8} brought of the update's own way is not put in place: $problem. What is in place stays"
    exit 0
fi

# The key and the guard before apply: an apply that is new may count on them.
for name in update_key.pub update_guard apply start recovery.sh recovery.py recovery_page.py recovery_watch; do
    [ -f "$staged/$name" ] || continue
    if cmp -s "$staged/$name" "$lib/$name"; then
        continue
    fi
    mode=755
    case "$name" in
        update_key.pub|recovery.py|recovery_page.py) mode=644 ;;
    esac
    if [ -f "$lib/$name" ]; then
        cp -p "$lib/$name" "$lib/$name.previous" 2>/dev/null || true
    fi
    if ! { cp "$staged/$name" "$lib/$name.new" && chmod "$mode" "$lib/$name.new" && mv -f "$lib/$name.new" "$lib/$name"; }; then
        rm -f "$lib/$name.new"
        say "$lib/$name could not be put in place: what is staged stays, and is tried at the next start"
        exit 0
    fi
    case "$name" in
        apply) say "Put in place $lib/apply, version $(version_of "$lib/apply"), from the pack ${pack:0:8}" ;;
        *) say "Put in place $lib/$name, from the pack ${pack:0:8}" ;;
    esac
done
if [ -d "$staged/screen" ]; then
    if [ -d "$lib/screen" ]; then
        rm -rf "$lib/screen.previous"
        cp -a "$lib/screen" "$lib/screen.previous" 2>/dev/null || true
    fi
    rm -rf "$lib/screen.new"
    if ! { cp -a "$staged/screen" "$lib/screen.new" && rm -rf "$lib/screen" && mv "$lib/screen.new" "$lib/screen"; }; then
        rm -rf "$lib/screen.new"
        say "$lib/screen could not be put in place: what is staged stays, and is tried at the next start"
        exit 0
    fi
    say "Put in place $lib/screen, from the pack ${pack:0:8}"
fi
rm -rf "$staged"
exit 0
