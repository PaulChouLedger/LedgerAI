#!/bin/bash
# Continue setup/install_board.sh after the reboot that turns every processor
# core on. systemd runs this as root (aura-install-resume.service). It reads
# the account, the home and the tree from the state file the install wrote,
# and runs the install as that account. The install itself removes this unit
# when every stage and the check have passed.
set -euo pipefail
state="${AURA_INSTALL_RESUME_STATE:-/var/lib/aura/install_resume}"
[ -f "$state" ] || exit 0

account="" home="" repo=""
while IFS='=' read -r key value; do
    case "$key" in
        account) account="$value" ;;
        home) home="$value" ;;
        repo) repo="$value" ;;
    esac
done < "$state"

[ -n "$account" ] && [ -n "$home" ] && [ -x "$repo/setup/install_board.sh" ] \
    || { echo "aura-install-resume: $state is not whole" >&2; exit 1; }

# runuser is on the board (util-linux). The install's stages that need root
# use sudo; a rule left for this first install lets that through without a
# password, and the install takes the rule away when it is done.
runuser="${AURA_RUNUSER:-runuser}"
exec "$runuser" -u "$account" -- env HOME="$home" AURA_INSTALL_RESUME=1 \
    "$repo/setup/install_board.sh"
