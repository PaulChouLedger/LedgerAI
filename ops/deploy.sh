#!/usr/bin/env bash
# Copy this working tree to the Jetson, record exactly what was deployed,
# and optionally rebuild containers or restart the app.
#
#   ops/deploy.sh --dry-run          list what would change; touches nothing
#   ops/deploy.sh                    copy code only
#   ops/deploy.sh --build whisper    copy, then rebuild and start that compose service (repeatable)
#   ops/deploy.sh --restart          copy, then restart the systemd unit from ops/jetson.conf
#   ops/deploy.sh --delete           also remove files on the board that are gone from the repo
#
# Never copied: .env files, model weights, .git (see ops/deploy.exclude).
# data/ only gains files the board is missing; existing files are untouched.
#
# Exit code: 0 ok, 1 a build, restart or health check failed,
# 2 the board is unreachable, 64 bad arguments.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
    sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
    exit "${1:-64}"
}

dry_run=0
delete=0
restart=0
builds=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) dry_run=1 ;;
        --delete)  delete=1 ;;
        --restart) restart=1 ;;
        --build)
            [ $# -ge 2 ] || usage
            case "$2" in
                ''|*[!A-Za-z0-9_-]*) echo "invalid service name '$2'" >&2; exit 64 ;;
            esac
            builds="$builds $2"
            shift
            ;;
        -h|--help) usage 0 ;;
        *) echo "unknown option '$1'" >&2; usage ;;
    esac
    shift
done

require_board

# --- What is being deployed -------------------------------------------------
commit="$(git -C "$REPO_ROOT" rev-parse HEAD)"
branch="$(git -C "$REPO_ROOT" rev-parse --abbrev-ref HEAD)"
changed="$(git -C "$REPO_ROOT" status --porcelain)"
if [ -n "$changed" ]; then dirty=yes; else dirty=no; fi

echo "Deploying $branch @ ${commit:0:8} (uncommitted changes: $dirty) to $JETSON_SSH_HOST:$JETSON_REMOTE_DIR"

if [ "$dry_run" = 1 ] && ! remote "test -d '$JETSON_REMOTE_DIR'"; then
    echo "DRY RUN: the board has no $JETSON_REMOTE_DIR directory yet, so a real deploy copies the whole tree."
    exit 0
fi

# --- Copy --------------------------------------------------------------------
ssh_cmd="ssh ${SSH_OPTS[*]}"
flags="-az"
[ "$dry_run" = 1 ] && flags="${flags}n"

listing="$(mktemp)"
trap 'rm -f "$listing"' EXIT

[ "$dry_run" = 1 ] || remote "mkdir -p '$JETSON_REMOTE_DIR/data'"

code_args=("$flags" --itemize-changes --exclude-from "$OPS_DIR/deploy.exclude" -e "$ssh_cmd")
[ "$delete" = 1 ] && code_args+=(--delete)
rsync "${code_args[@]}" "$REPO_ROOT/" "$JETSON_SSH_HOST:$JETSON_REMOTE_DIR/" > "$listing"

# data/: add what the board is missing, never overwrite its runtime state.
rsync "$flags" --itemize-changes --ignore-existing \
    --exclude .DS_Store --exclude __pycache__/ -e "$ssh_cmd" \
    "$REPO_ROOT/data/" "$JETSON_SSH_HOST:$JETSON_REMOTE_DIR/data/" | sed 's|^\([^ ]* \)|\1data/|' >> "$listing"

# Drop directory lines whose only change is a timestamp, and repeated lines
# (macOS rsync reports each deletion twice); both are noise.
grep -v '^\.d' "$listing" | awk '!seen[$0]++' > "$listing.filtered" || true
mv "$listing.filtered" "$listing"

count="$(grep -c . "$listing" || true)"
if [ "$dry_run" = 1 ]; then
    cat "$listing"
    echo "DRY RUN: $count path(s) would change. Nothing was copied."
    exit 0
fi
head -40 "$listing"
[ "$count" -gt 40 ] && echo "... and $((count - 40)) more"
echo "Copied: $count path(s) changed."

# --- Record what is now on the board ------------------------------------------
{
    echo "commit: $commit"
    echo "branch: $branch"
    echo "uncommitted_changes: $dirty"
    echo "deployed_at: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo "deployed_from: $(hostname)"
    if [ "$dirty" = yes ]; then
        echo "changed_files:"
        echo "$changed" | sed 's/^/  /'
    fi
} | remote "cat > '$JETSON_REMOTE_DIR/.deploy_stamp'"

# --- Rebuild / restart ---------------------------------------------------------
if [ -z "$builds" ] && [ "$restart" = 0 ]; then
    echo "Code copied. Nothing was rebuilt or restarted, so running services still use the old code."
    exit 0
fi

for service in $builds; do
    echo "Building and starting compose service: $service"
    remote "cd '$JETSON_REMOTE_DIR/setup' && if docker compose version >/dev/null 2>&1; then c='docker compose'; else c='docker-compose'; fi && \$c build '$service' && \$c up -d '$service'" || {
        echo "Build or start of '$service' failed." >&2
        exit 1
    }
done

if [ "$restart" = 1 ]; then
    echo "Restarting $JETSON_SYSTEMD_UNIT"
    remote "sudo -n systemctl restart '$JETSON_SYSTEMD_UNIT'" || {
        echo "Restart failed. If sudo asked for a password, see .cursor/skills/jetson-setup/SKILL.md." >&2
        exit 1
    }
fi

# --- Verify --------------------------------------------------------------------
echo "Waiting up to ${JETSON_HEALTH_WAIT_SECONDS}s for health checks..."
waited=0
while :; do
    if health="$(remote_health)"; then
        echo "$health"
        echo "Deploy complete: all services healthy."
        exit 0
    fi
    if [ "$waited" -ge "$JETSON_HEALTH_WAIT_SECONDS" ]; then
        echo "$health"
        echo "Deploy finished but at least one service is still DOWN after ${JETSON_HEALTH_WAIT_SECONDS}s." >&2
        exit 1
    fi
    sleep 5
    waited=$((waited + 5))
done
