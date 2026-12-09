#!/usr/bin/env bash
# Local checks that need no Jetson. Run before every commit and deploy.
#
#   ops/check.sh
#
# Checks every Python and shell file git knows about (tracked or new):
#   1. Python files must compile.
#   2. Shell scripts must parse.
#
# Files that were already broken when this check was introduced are listed
# in ops/check.known_failures. They are reported on every run but do not
# fail the check; anything else that breaks does.
#
# Exit code: 0 no new failures, 1 a new failure or an out-of-date
# known-failures list.
#
# Limit: this uses the Mac's python3 and bash, which are newer and older
# respectively than the board's, so it cannot catch every version-specific
# syntax problem.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

known_file="ops/check.known_failures"
failures="$(mktemp)"
trap 'rm -f "$failures"' EXIT

# --- 1. Python ---------------------------------------------------------------
py_count="$(git ls-files -co --exclude-standard -- '*.py' | grep -c . || true)"
git ls-files -co --exclude-standard -z -- '*.py' | python3 -c '
import os, sys
for path in sys.stdin.buffer.read().decode().split("\0"):
    if not path or not os.path.exists(path):
        continue
    try:
        with open(path, encoding="utf-8") as fh:
            compile(fh.read(), path, "exec", dont_inherit=True)
    except SyntaxError as err:
        print(f"{path}\tline {err.lineno}: {err.msg}")
    except Exception as err:
        print(f"{path}\t{type(err).__name__}: {err}")
' >> "$failures"

# --- 2. Shell ----------------------------------------------------------------
sh_count=0
while IFS= read -r script; do
    [ -f "$script" ] || continue
    sh_count=$((sh_count + 1))
    if ! message="$(bash -n "$script" 2>&1)"; then
        printf '%s\t%s\n' "$script" "$(echo "$message" | head -1)" >> "$failures"
    fi
done < <(git ls-files -co --exclude-standard -- '*.sh')

# --- Compare with the known-failures list --------------------------------------
known="$(grep -v '^[[:space:]]*#' "$known_file" 2>/dev/null | grep -v '^[[:space:]]*$' || true)"
is_known() { [ -n "$known" ] && echo "$known" | grep -qxF "$1"; }

status=0
new=0
still_known=0
while IFS=$'\t' read -r path message; do
    [ -n "$path" ] || continue
    if is_known "$path"; then
        echo "known   $path ($message)"
        still_known=$((still_known + 1))
    else
        echo "FAIL    $path ($message)"
        new=$((new + 1))
        status=1
    fi
done < "$failures"

stale=0
while IFS= read -r path; do
    [ -n "$path" ] || continue
    if ! cut -f1 "$failures" | grep -qxF "$path"; then
        echo "STALE   $path is listed in $known_file but no longer fails; remove that line"
        stale=$((stale + 1))
        status=1
    fi
done <<< "$known"

echo "Checked $py_count Python and $sh_count shell files: $new new failure(s), $still_known known failure(s), $stale stale list entries."
exit $status
