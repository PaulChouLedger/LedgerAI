#!/usr/bin/env bash
# Fetch recent logs from the Jetson.
#
#   ops/logs.sh unit <systemd-unit>  [lines]   e.g. ops/logs.sh unit aura4.service
#   ops/logs.sh file <path-on-board> [lines]   e.g. ops/logs.sh file LedgerAI/.deploy_stamp
#
# Default is the last 200 lines. Exit code 2 if the board is unreachable.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

if [ $# -lt 2 ]; then
    sed -n '2,7p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
    exit 64
fi

kind="$1"
target="$2"
lines="${3:-200}"

case "$lines" in
    ''|*[!0-9]*) echo "lines must be a number, got '$lines'" >&2; exit 64 ;;
esac

require_board

case "$kind" in
    unit)
        remote "journalctl -u '$target' -n $lines --no-pager 2>&1"
        ;;
    file)
        remote "tail -n $lines '$target'"
        ;;
    *)
        echo "unknown log kind '$kind' (expected unit or file)" >&2
        exit 64
        ;;
esac
