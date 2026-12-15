#!/usr/bin/env bash
# From the Mac: run thermal_stress.sh on the Jetson and stream output.
#   tools/enclosure/measure.sh
#   tools/enclosure/measure.sh --stress cpu --duration 300
#   tools/enclosure/measure.sh --stress full --duration 600 --csv enclosure_1
#
# With --csv NAME, rows are written on the board and copied to
# scratch/enclosure/NAME_<stamp>.csv on the Mac.
set -euo pipefail

OPS_DIR=$(cd "$(dirname "$0")/../../ops" && pwd)
REPO_ROOT=$(cd "$(dirname "$0")/../.." && pwd)
# shellcheck disable=SC1091
source "$OPS_DIR/lib.sh"

csv_name=""
remote_args=()
while [ $# -gt 0 ]; do
  case "$1" in
    --csv) csv_name=${2:?}; shift 2 ;;
    -h|--help)
      sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) remote_args+=("$1"); shift ;;
  esac
done

require_board

remote_csv=""
local_csv=""
if [ -n "$csv_name" ]; then
  mkdir -p "$REPO_ROOT/scratch/enclosure"
  stamp=$(date +%Y%m%d-%H%M%S)
  remote_csv="/tmp/aura_thermal_${stamp}.csv"
  local_csv="$REPO_ROOT/scratch/enclosure/${csv_name}_${stamp}.csv"
  remote_args+=(--csv "$remote_csv")
fi

script="$REPO_ROOT/tools/enclosure/thermal_stress.sh"
[ -f "$script" ] || { echo "missing $script" >&2; exit 1; }

echo "Board $JETSON_SSH_HOST — ${remote_args[*]:-watch only (Ctrl-C to stop)}" >&2
scp "${SSH_OPTS[@]}" "$script" "$JETSON_SSH_HOST:/tmp/aura_thermal_stress.sh" >/dev/null
# Quote each arg for the remote shell.
qargs=""
for a in "${remote_args[@]:-}"; do
  qargs+=" $(printf '%q' "$a")"
done
# -t when interactive so Ctrl-C reaches the remote stress; omit in pipes/CI.
# The Mac's bash (3.2) takes an empty array for unset under `set -u`, hence the `+`.
ssh_tty=()
[ -t 0 ] && [ -t 1 ] && ssh_tty=(-t)
ssh ${ssh_tty[@]+"${ssh_tty[@]}"} "${SSH_OPTS[@]}" "$JETSON_SSH_HOST" "chmod +x /tmp/aura_thermal_stress.sh && /tmp/aura_thermal_stress.sh$qargs"

if [ -n "$remote_csv" ]; then
  scp "${SSH_OPTS[@]}" "$JETSON_SSH_HOST:$remote_csv" "$local_csv" >/dev/null
  echo "CSV: $local_csv" >&2
fi
