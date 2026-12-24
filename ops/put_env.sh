#!/usr/bin/env bash
# Put the Telegram bots' tokens on a puck, from this Mac, after the install.
# A factory step, done once a puck before it leaves: a pack never carries the
# tokens, and nobody types them on the board (it has no editor for it).
#
#   AURA_FACTORY=1 ops/put_env.sh                 the board in ops/jetson.conf
#   AURA_FACTORY=1 ops/put_env.sh --host aura@10.0.0.99
#   ops/put_env.sh --dry-run [--host HOST]        say what would be put there; touches nothing
#
# From this repo's .env, which git ignores: TELEGRAM_BOT_TOKEN, and
# TELEGRAM_BACKUP_BOT_TOKEN, the second bot that sends everything again. Only
# those two lines go; every other line of the board's .env stays as it is. The
# board's file is mode 600. A token is never printed, never on a command line,
# and the example's placeholder is never copied. setup/install_board.sh --check
# on the board is what then says the puck may leave.
#
# Exit code: 0 copied, 1 this Mac's .env has no token to copy, 2 the board is
# unreachable, 3 the board has no install, 64 bad arguments, 77 not asked for
# as a factory step.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
    sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
    exit "${1:-64}"
}

dry_run=0
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) dry_run=1 ;;
        --host) [ $# -ge 2 ] || usage; JETSON_SSH_HOST="$2"; shift ;;
        -h|--help) usage 0 ;;
        *) echo "unknown option '$1'" >&2; usage ;;
    esac
    shift
done

if [ "$dry_run" != 1 ] && [ "${AURA_FACTORY:-}" != 1 ]; then
    cat >&2 <<'SAY'
Not copied: putting the tokens on a puck is a factory step, done by hand at the
bench (AURA_FACTORY=1 in front of it). An agent does not change a board
(CLAUDE.md, "One agent leads"). A --dry-run is open to everyone.
SAY
    exit 77
fi

ENV_FILE="$REPO_ROOT/.env"
MAIN=TELEGRAM_BOT_TOKEN
BACKUP=TELEGRAM_BACKUP_BOT_TOKEN

# The token ENV_FILE gives NAME, as aura/device/report.py reads it; "" for none or the placeholder.
token_of() {
    local value
    while IFS= read -r value || [ -n "$value" ]; do
        value="$(printf '%s' "$value" | tr -d "\"' \r")"
        if [ -n "$value" ] && [ "$value" != your_telegram_bot_token ]; then
            printf '%s' "$value"
            return 0
        fi
    done < <(sed -n "s/^$1=//p" "$ENV_FILE" 2>/dev/null || true)
}

main="$(token_of "$MAIN")"
backup="$(token_of "$BACKUP")"
if [ -z "$main" ]; then
    echo "Not copied: $ENV_FILE has no $MAIN (or only the placeholder). Put the real token in that file first; git ignores it." >&2
    exit 1
fi
if [ -n "$backup" ] && [ "$backup" = "$main" ]; then
    echo "Not copied: $BACKUP in $ENV_FILE is the same token as $MAIN, so one bot lost would be both." >&2
    exit 1
fi
names="$MAIN"
if [ -n "$backup" ]; then
    names="$MAIN and $BACKUP"
else
    echo "warning: $ENV_FILE has no $BACKUP: only the first bot goes, and the board's --check will say MISSING for the second." >&2
fi

if [ "$dry_run" = 1 ]; then
    echo "Would put $names in $JETSON_SSH_HOST:$JETSON_REMOTE_DIR/.env (mode 600). Nothing was copied."
    exit 0
fi

require_board

# The tokens go over ssh's input. On the board: the old file's other lines, then these, into a new file of
# mode 600 beside it, which then takes its place.
status=0
{
    printf '%s=%s\n' "$MAIN" "$main"
    [ -z "$backup" ] || printf '%s=%s\n' "$BACKUP" "$backup"
} | remote "umask 077
dir='$JETSON_REMOTE_DIR'
[ -d \"\$dir/setup\" ] || exit 3
new=\"\$(mktemp \"\$dir/.env.XXXXXX\")\"
{ grep -v -E '^($MAIN|$BACKUP)=' \"\$dir/.env\" 2>/dev/null || true; cat; } > \"\$new\" &&
chmod 600 \"\$new\" && mv -f \"\$new\" \"\$dir/.env\"" || status=$?

case "$status" in
    0) echo "Put $names in $JETSON_SSH_HOST:$JETSON_REMOTE_DIR/.env (mode 600)."
       echo "On the board, setup/install_board.sh --check now says whether the puck may leave; the app reads the tokens at its next start." ;;
    3) echo "Not copied: $JETSON_SSH_HOST has no $JETSON_REMOTE_DIR/setup. Run the install there first." >&2; exit 3 ;;
    *) echo "Not copied: the board could not write $JETSON_REMOTE_DIR/.env (exit $status)." >&2; exit 1 ;;
esac
