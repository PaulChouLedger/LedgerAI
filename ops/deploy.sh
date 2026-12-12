#!/usr/bin/env bash
# Copy this working tree to the Jetson, record exactly what was deployed,
# and optionally restart the app.
#
#   ops/deploy.sh --dry-run          list what would change; touches nothing
#   ops/deploy.sh                    copy code only
#   ops/deploy.sh --restart          copy, restart the systemd units from ops/jetson.conf,
#                                    then check they are active and stay up
#   ops/deploy.sh --delete           also remove files on the board that are gone from the repo
#
# Never copied: .env files, model weights, .git (see ops/deploy.exclude).
# data/ only gains files the board is missing; existing files are untouched.
#
# Only the lead agent changes a board (CLAUDE.md, "One agent leads"): anything
# but --dry-run needs AURA_LEAD=1 in front of it.
#
# Exit code: 0 ok, 1 a restart failed or a unit is not up,
# 2 the board is unreachable, 64 bad arguments, 77 not the lead.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

usage() {
    sed -n '2,18p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
    exit "${1:-64}"
}

dry_run=0
delete=0
restart=0
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) dry_run=1 ;;
        --delete)  delete=1 ;;
        --restart) restart=1 ;;
        -h|--help) usage 0 ;;
        *) echo "unknown option '$1'" >&2; usage ;;
    esac
    shift
done

if [ "$dry_run" != 1 ] && [ "${AURA_LEAD:-}" != 1 ]; then
    cat >&2 <<'SAY'
Not deployed: only the lead agent changes a board (CLAUDE.md, "One agent leads").
Write what should be deployed, and to which board, in scratch/reports/ and
tell the user the report is there. A --dry-run is open to everyone.
SAY
    exit 77
fi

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
# git tracks nothing under data/, so a fresh clone has no such folder.
if [ -d "$REPO_ROOT/data" ]; then
    rsync "$flags" --itemize-changes --ignore-existing \
        --exclude .DS_Store --exclude __pycache__/ -e "$ssh_cmd" \
        "$REPO_ROOT/data/" "$JETSON_SSH_HOST:$JETSON_REMOTE_DIR/data/" | sed 's|^\([^ ]* \)|\1data/|' >> "$listing"
fi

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

# --- Restart -------------------------------------------------------------------
if [ "$restart" = 0 ]; then
    echo "Code copied. Nothing was restarted, so the running app still uses the old code."
    exit 0
fi

for unit in $JETSON_UNITS; do
    echo "Restarting $unit"
    remote "sudo -n systemctl restart '$unit'" || {
        echo "Restart of $unit failed. Either sudo asked for a password or the unit is not installed on the board; see .cursor/skills/jetson-setup/SKILL.md." >&2
        exit 1
    }
done

# --- Verify --------------------------------------------------------------------
echo "Waiting up to ${JETSON_HEALTH_WAIT_SECONDS}s for every unit to be active..."
waited=0
while :; do
    if before="$(remote_units)"; then
        break
    fi
    if [ "$waited" -ge "$JETSON_HEALTH_WAIT_SECONDS" ]; then
        echo "$before"
        echo "Deploy finished but at least one unit is not active after ${JETSON_HEALTH_WAIT_SECONDS}s." >&2
        exit 1
    fi
    sleep 5
    waited=$((waited + 5))
done
echo "$before"

# A unit that crashes is restarted by systemd, so it can look active at any
# single moment. It has really stayed up only if its process is still the same.
echo "Checking the units stay up for ${JETSON_SETTLE_SECONDS}s..."
sleep "$JETSON_SETTLE_SECONDS"
if after="$(remote_units)" && [ "$after" = "$before" ]; then
    echo "Deploy complete: every unit is active and stayed up for ${JETSON_SETTLE_SECONDS}s."
    echo "This shows the processes are running, not that Whisper and the LLM loaded."
    echo "To confirm the models: ops/logs.sh unit aura4.service  (look for 'Model loaded')"
    exit 0
fi
echo "$after"
echo "A unit stopped or was restarted by systemd within ${JETSON_SETTLE_SECONDS}s of starting. Read its log with ops/logs.sh unit <unit>." >&2
exit 1
