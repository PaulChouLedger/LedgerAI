#!/bin/bash
# The way back for the pucks' update, kept outside the tree it judges.
#
#   update_guard start ROOT                  before every start of the app (ExecStartPre of aura4.service)
#   update_guard watch ROOT UNIT [SECONDS]   every two minutes (aura-update-guard.timer)
#
# setup/install_board.sh --stage units copies this file to
# /usr/local/lib/aura/update_guard, root's, and has the app's unit run it
# before the tree's own boot script. So a pack whose boot script is broken or
# missing is put back all the same: until 14 December the script that put a
# tree back was the new tree's own. It runs as the app's account and needs no
# more: it renames folders that account owns, and ends a process of its own.
#
# What it reads and writes is a contract with aura/device/update.py, **which
# an update can change and this file it cannot**. So the names and what is in
# them stay as they are:
#
#   ROOT/.update_pending    the app, when it puts a pack in place: the pack's checksum.
#                           There until the pack is proven (it started, and it
#                           fetched and checked the update file itself).
#   ROOT/.update_tried      this script, at each start while that is there:
#                           boot=, uptime=, starts=, invocation=
#   ROOT/.update_started    the app, when everything is loaded
#   ROOT/.update_give_up    this script (watch): the time is up, and why
#   ROOT.previous           the tree before; ROOT.next while a pack is unpacked;
#                           ROOT.failed the tree that was put back, kept to be looked at
#   ROOT/data/update_put_back   this script, a line for each pack put back:
#                           checksum, its commit, the commit that runs again, when, why
#                           (tabs between). The app does not take that pack again and
#                           tells the group.
#
# What happens:
#   - No ROOT, and ROOT.previous is there: the power went while a pack was
#     being put in place. The tree before is put back; the pack was never
#     started, so it is fetched again another time.
#   - A first start from a pack: noted.
#   - A start with the start before not finished (no .update_started): put back.
#   - A start after watch gave up: put back.
#   - A start in between (the board was switched off, she was started again):
#     counted; the fourth without proof is put back.
#   - watch: a pack that is not proven SECONDS (900) after its last start is
#     given up, and the app is ended; the unit starts it again, which comes
#     here as a start. That is what puts back a pack that starts and then
#     stands still, and one whose own updater no longer works.
#
# The tree's boot script runs the tree's own copy of this file as well, for
# a board whose unit does not run one. Run twice in one start of the unit,
# the second does nothing: systemd gives every start of a unit a number of
# its own (INVOCATION_ID), which is noted with the start.
#
# It never fails a start: whatever goes wrong here, the app is started.
set -u

DID_NOT_START="it did not finish starting"
STOOD_STILL="it stood still while it started"
COULD_NOT_LOOK="it could not look for an update"
STARTS_AT_MOST=3
# The kernel's own files, which a test replaces.
proc="${AURA_GUARD_PROC:-/proc}"
# Which start of the unit this is, by systemd; "" when systemd did not run this.
invocation="${INVOCATION_ID:-}"

what="${1:-}"
root="${2:-}"
if [ -z "$root" ] || { [ "$what" != start ] && [ "$what" != watch ]; }; then
    echo "usage: update_guard start ROOT | watch ROOT UNIT [SECONDS]" >&2
    exit 0
fi
root="${root%/}"
pending="$root/.update_pending"
tried="$root/.update_tried"
started="$root/.update_started"
give_up="$root/.update_give_up"
previous="$root.previous"
next="$root.next"

# Which start of the board this is, and how long it has run: the clock that
# nothing sets. The board's own clock is wrong after a power cut until the
# network sets it, and would make a quarter of an hour of ten.
this_boot() { cat "$proc/sys/kernel/random/boot_id" 2>/dev/null || echo unknown; }
uptime_s() { sed 's/[. ].*//' "$proc/uptime" 2>/dev/null || echo 0; }

noted() { sed -n "s/^$1=//p" "$tried" 2>/dev/null | head -1; }

note_a_start() {
    printf 'boot=%s\nuptime=%s\nstarts=%s\ninvocation=%s\n' "$(this_boot)" "$(uptime_s)" "$1" "$invocation" > "$tried"
}

commit_in() { sed -n 's/^commit: *//p' "$1" 2>/dev/null | head -1; }

# .env, data and models are with the tree that runs.
move_kept() {
    local name
    for name in .env data models; do
        if [ -e "$1/$name" ] && [ ! -e "$2/$name" ]; then
            mv "$1/$name" "$2/$name"
        fi
    done
}

put_back() {
    local why="$1" checksum pack back
    checksum="$(head -1 "$pending" 2>/dev/null | tr -cd '0-9a-f')"
    pack="$(commit_in "$root/.deploy_stamp")"
    rm -rf "$root.failed"
    move_kept "$root" "$previous"
    # If a folder cannot be renamed, the tree that is there keeps what it runs with and is started.
    if ! mv "$root" "$root.failed"; then
        move_kept "$previous" "$root"
        return 0
    fi
    if ! mv "$previous" "$root"; then
        mv "$root.failed" "$root" && move_kept "$previous" "$root"
        return 0
    fi
    rm -f "$pending" "$tried" "$started" "$give_up"
    rm -f "$root.failed/.update_pending" "$root.failed/.update_tried" "$root.failed/.update_started" "$root.failed/.update_give_up"
    back="$(commit_in "$root/.deploy_stamp")"
    mkdir -p "$root/data"
    printf '%s\t%s\t%s\t%s\t%s\n' "$checksum" "$pack" "$back" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$why" >> "$root/data/update_put_back"
    echo "[update] The pack ${pack:0:8} is put back: $why. ${back:0:8} runs again"
}

start() {
    if [ ! -d "$root" ] && [ -d "$previous" ]; then
        [ -d "$next" ] && move_kept "$next" "$previous"
        mv "$previous" "$root" || return 0
        rm -rf "$next"
        rm -f "$pending" "$tried" "$started" "$give_up"
        echo "[update] There was no tree: the power went while a pack was being put in place. The tree before is back, and the pack is fetched again another time"
        return 0
    fi
    if [ ! -f "$pending" ]; then
        rm -f "$tried" "$started" "$give_up"
        return 0
    fi
    if [ -n "$invocation" ] && [ "$(noted invocation)" = "$invocation" ]; then
        return 0        # this start of the unit is noted already: the guard outside the tree ran before the tree's own
    fi
    if [ ! -d "$previous" ]; then
        # Nothing to go back to: this tree is all there is.
        rm -f "$give_up"
        note_a_start 1
        return 0
    fi
    if [ ! -f "$tried" ]; then
        note_a_start 1
        return 0
    fi
    if [ -f "$give_up" ]; then
        put_back "$(head -1 "$give_up")"
    elif [ ! -f "$started" ]; then
        put_back "$DID_NOT_START"
    else
        local starts
        starts="$(noted starts)"
        case "$starts" in ''|*[!0-9]*) starts=1 ;; esac
        if [ "$starts" -ge "$STARTS_AT_MOST" ]; then
            put_back "$COULD_NOT_LOOK"
        else
            # Started again before it was proven: this start has to finish too.
            rm -f "$started"
            note_a_start $((starts + 1))
        fi
    fi
}

watch() {
    local unit="${3:-}" within="${4:-900}" since now pid waited
    [ -f "$pending" ] && [ -f "$tried" ] && [ -d "$previous" ] && [ ! -f "$give_up" ] || return 0
    [ "$(noted boot)" = "$(this_boot)" ] || return 0        # noted in another start of the board: the next start of the app sees to it
    since="$(noted uptime)"
    now="$(uptime_s)"
    case "$since$now" in ''|*[!0-9]*) return 0 ;; esac
    [ $((now - since)) -ge "$within" ] || return 0
    pid="$(systemctl show -p MainPID --value "$unit" 2>/dev/null)"
    case "$pid" in ''|0|1|*[!0-9]*) return 0 ;; esac       # the app is not running: somebody stopped it, and it is not judged meanwhile
    [ -f "$pending" ] || return 0                           # proven in this very moment
    if [ -f "$started" ]; then
        echo "$COULD_NOT_LOOK" > "$give_up"
    else
        echo "$STOOD_STILL" > "$give_up"
    fi
    echo "[update] The pack is not proven $((now - since)) s after its start ($(head -1 "$give_up")): the app is ended, and its next start puts the tree before back"
    kill -TERM "$pid" 2>/dev/null
    waited=0
    while kill -0 "$pid" 2>/dev/null && [ "$waited" -lt 20 ]; do
        sleep 1
        waited=$((waited + 1))
    done
    # Only one that is still there: the number may be another process's by the time one has gone.
    if kill -0 "$pid" 2>/dev/null; then
        kill -KILL "$pid" 2>/dev/null
    fi
    return 0
}

if [ "$what" = start ]; then
    start
else
    watch "$@"
fi
exit 0
