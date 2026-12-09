#!/usr/bin/env bash
# Show the state of the Jetson: what is deployed, memory, temperature,
# containers and service health.
#
#   ops/status.sh
#
# Exit code: 0 all health checks pass, 1 at least one service is down,
# 2 the board is unreachable.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

require_board

remote "REMOTE_DIR='$JETSON_REMOTE_DIR' bash -s" <<'EOF'
section() { echo; echo "== $1"; }

section "host"
hostname
uptime

section "deployed"
cat "$REMOTE_DIR/.deploy_stamp" 2>/dev/null || echo "no deploy stamp (nothing deployed by ops/deploy.sh yet)"

section "memory (MB)"
free -m 2>/dev/null || echo "free not available"

section "disk"
df -h "$HOME" 2>/dev/null | tail -1

section "power mode"
if command -v nvpmodel >/dev/null 2>&1; then
    nvpmodel -q 2>/dev/null | head -2
else
    echo "nvpmodel not available"
fi

section "temperature and load (tegrastats)"
if command -v tegrastats >/dev/null 2>&1; then
    timeout 3 tegrastats --interval 1000 2>/dev/null | head -1 || true
else
    echo "tegrastats not available"
fi

section "containers"
if command -v docker >/dev/null 2>&1; then
    docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Image}}' 2>&1 || true
else
    echo "docker not available"
fi

section "largest processes by memory (MB)"
ps -eo rss=,pid=,comm= 2>/dev/null | sort -rn | head -6 | awk '{printf "%7d  %-7s %s\n", $1/1024, $2, $3}'
EOF

echo
echo "== service health"
remote_health
