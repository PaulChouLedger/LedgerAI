#!/bin/bash
# The restore page, from the copy the install keeps outside the tree.
#
#   recovery.sh ROOT
#
# PySide6 is in a Python environment of the puck's, not in the system's
# Python. The first environment that can import it is used: the one the
# unit names, then any other ~/aura-env*, then the system's python3.
set -u

root="${1:-}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
home="${HOME:-/home/aura}"

if [ -z "${DISPLAY:-}" ]; then
    sock="$(ls /tmp/.X11-unix/ 2>/dev/null | grep '^X' | head -1)"
    if [ -n "$sock" ]; then
        export DISPLAY=":${sock#X}"
    else
        export DISPLAY=:0
    fi
fi
if [ -z "${XAUTHORITY:-}" ] && [ -f "/run/user/$(id -u)/gdm/Xauthority" ]; then
    export XAUTHORITY="/run/user/$(id -u)/gdm/Xauthority"
fi

python=""
for candidate in "${AURA_VENV_DIR:-}/bin/python3" "$home"/aura-env-*/bin/python3 "$home"/aura-env/bin/python3 /usr/bin/python3; do
    [ -x "$candidate" ] || continue
    if "$candidate" -c "from PySide6.QtQuick import QQuickView" 2>/dev/null; then
        python="$candidate"
        break
    fi
done
if [ -z "$python" ]; then
    echo "[recovery] No Python here can draw the restore page"
    exit 1
fi

export AURA_RECOVERY_KEY="${AURA_RECOVERY_KEY:-/usr/local/lib/aura/update_key.pub}"
if [ -f "$here/update_key.pub" ]; then
    export AURA_RECOVERY_KEY="$here/update_key.pub"
fi
echo "[recovery] The restore page is shown"
exec "$python" -u "$here/recovery_page.py" "$root"
