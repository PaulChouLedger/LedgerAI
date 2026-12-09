#!/usr/bin/env bash
# Shared helpers for the ops/ scripts. Source this file; do not run it.

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$OPS_DIR/.." && pwd)"

# OPS_CONF lets a test or a second board point at another config file.
# shellcheck disable=SC1090
source "${OPS_CONF:-$OPS_DIR/jetson.conf}"

# BatchMode makes SSH fail instead of waiting for a password, so an
# automated run can never hang on a prompt.
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10)

# Run a command on the board. With no arguments the command is read from stdin.
remote() {
    ssh "${SSH_OPTS[@]}" "$JETSON_SSH_HOST" "$@"
}

# Exit with code 2 and a clear message when the board cannot be reached.
require_board() {
    if ! remote true 2>/dev/null; then
        echo "Cannot reach '$JETSON_SSH_HOST' over SSH without a password." >&2
        echo "Check that the board is on, and that ~/.ssh/config has a" >&2
        echo "'Host $JETSON_SSH_HOST' entry with a key the board accepts." >&2
        echo "One-time setup: .cursor/skills/jetson-setup/SKILL.md" >&2
        exit 2
    fi
}

# Print one line per health check ("name port UP|DOWN") and return non-zero
# if any service is down.
remote_health() {
    remote "HEALTH_CHECKS='$JETSON_HEALTH_CHECKS' bash -s" <<'EOF'
failed=0
for pair in $HEALTH_CHECKS; do
    name="${pair%%:*}"
    port="${pair##*:}"
    if curl -sf -m 3 "http://localhost:$port/health" >/dev/null 2>&1; then
        echo "$name $port UP"
    else
        echo "$name $port DOWN"
        failed=1
    fi
done
exit $failed
EOF
}
