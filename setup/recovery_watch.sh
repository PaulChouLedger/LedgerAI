#!/bin/bash
# If the app's unit is running and the screen has not come up, ask for restore.
#
#   recovery_watch.sh UNIT [SECONDS]
#
# Run every two minutes. A start that is still loading is left alone until
# SECONDS (180) have passed since this start of the unit. Then the restore
# flag is written and the app is ended; the unit starts it again, and the
# start outside the tree shows the restore page.
set -u

unit="${1:-aura4.service}"
within="${2:-180}"
cache="${AURA_RECOVERY_CACHE:-$HOME/.cache/aura}"
flag="$cache/recovery"
up="${AURA_RECOVERY_UP:-$cache/app_up}"
proc="${AURA_RECOVERY_PROC:-/proc}"

[ -f "$flag" ] && exit 0
[ -f "$up" ] && exit 0

pid="$(systemctl show -p MainPID --value "$unit" 2>/dev/null)"
case "$pid" in ''|0|1|*[!0-9]*) exit 0 ;; esac
[ -d "$proc/$pid" ] || exit 0

# How long this process has run, by the clock that nothing sets.
now="$(sed 's/[. ].*//' "$proc/uptime" 2>/dev/null || echo 0)"
started="$(awk '{print int($22 / 100)}' "$proc/$pid/stat" 2>/dev/null || echo 0)"
case "$now$started" in ''|*[!0-9]*) exit 0 ;; esac
ran=$((now - started))
[ "$ran" -ge "$within" ] || exit 0

mkdir -p "$cache"
echo "the screen did not come up" > "$flag"
echo "[recovery] The screen did not come up in ${ran} s: restore is asked for, and the app is ended"
kill -TERM "$pid" 2>/dev/null || true
exit 0
