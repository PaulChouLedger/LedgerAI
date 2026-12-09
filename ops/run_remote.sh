#!/usr/bin/env bash
# Run one command on the Jetson, from inside the deployed repo directory.
#
#   ops/run_remote.sh 'python3 -m py_compile shared/rag/rag_client.py'
#
# Exit code: the command's own exit code, or 2 if the board is unreachable.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

if [ $# -eq 0 ]; then
    echo "usage: ops/run_remote.sh '<command>'" >&2
    exit 64
fi

require_board
remote "cd '$JETSON_REMOTE_DIR' && $*"
