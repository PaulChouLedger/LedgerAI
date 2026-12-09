#!/usr/bin/env bash
# Fetch recent logs from the Jetson.
#
#   ops/logs.sh docker <compose-service> [lines]   e.g. ops/logs.sh docker whisper
#   ops/logs.sh unit   <systemd-unit>    [lines]   e.g. ops/logs.sh unit aura.service
#   ops/logs.sh file   <path-on-board>   [lines]   e.g. ops/logs.sh file /tmp/aura-llm.log
#
# Default is the last 200 lines. Exit code 2 if the board is unreachable.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

if [ $# -lt 2 ]; then
    sed -n '2,8p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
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
    docker)
        remote "cd '$JETSON_REMOTE_DIR/setup' && (docker compose logs --no-color --tail $lines '$target' 2>&1 || docker-compose logs --no-color --tail $lines '$target' 2>&1)"
        ;;
    unit)
        remote "journalctl -u '$target' -n $lines --no-pager 2>&1"
        ;;
    file)
        remote "tail -n $lines '$target'"
        ;;
    *)
        echo "unknown log kind '$kind' (expected docker, unit or file)" >&2
        exit 64
        ;;
esac
