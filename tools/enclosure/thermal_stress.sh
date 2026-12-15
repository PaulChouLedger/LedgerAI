#!/usr/bin/env bash
# Stress the Jetson and print temp + fan RPM in real time (for enclosure trials).
# Run ON the board:
#   tools/enclosure/thermal_stress.sh
#   tools/enclosure/thermal_stress.sh --stress cpu --duration 600 --csv /tmp/thermal.csv
# From the Mac:
#   tools/enclosure/measure.sh [--stress cpu|full] [--duration SEC] [--csv NAME]
#
# Sysfs: fan RPM = hwmon name pwm_tach; PWM duty = hwmon name pwmfan (pwm1 0–255).
# Temps: cpu-thermal, gpu-thermal, tj-thermal (°C). Optional tegrastats power line.
set -euo pipefail

stress_mode=none   # none | cpu | full
duration=0         # seconds; 0 = until Ctrl-C
interval=1
csv=""
hold_clocks=0

usage() {
  sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
  echo "Options:"
  echo "  --stress none|cpu|full   CPU load (full = CPU + memory workers). Default none."
  echo "  --duration SEC           Stop after SEC (0 = until Ctrl-C)."
  echo "  --interval SEC           Sample period (default 1)."
  echo "  --csv PATH               Append CSV rows."
  echo "  --jetson-clocks          Run jetson_clocks once at start (needs sudo -n or password)."
  exit 2
}

while [ $# -gt 0 ]; do
  case "$1" in
    --stress) stress_mode=${2:?}; shift 2 ;;
    --duration) duration=${2:?}; shift 2 ;;
    --interval) interval=${2:?}; shift 2 ;;
    --csv) csv=${2:?}; shift 2 ;;
    --jetson-clocks) hold_clocks=1; shift ;;
    -h|--help) usage ;;
    *) echo "unknown option: $1" >&2; usage ;;
  esac
done

case "$stress_mode" in none|cpu|full) ;; *) echo "bad --stress: $stress_mode" >&2; exit 2 ;; esac

hwmon_by_name() {
  local want=$1 d
  for d in /sys/class/hwmon/hwmon*; do
    [ -f "$d/name" ] || continue
    if [ "$(cat "$d/name")" = "$want" ]; then echo "$d"; return 0; fi
  done
  return 1
}

temp_c() {
  # type name -> °C with one decimal, or -
  local want=$1 z t
  for z in /sys/class/thermal/thermal_zone*; do
    [ -f "$z/type" ] || continue
    if [ "$(cat "$z/type")" = "$want" ]; then
      t=$(cat "$z/temp")
      awk -v m="$t" 'BEGIN { printf "%.1f", m/1000 }'
      return 0
    fi
  done
  echo "-"
}

FAN_RPM_HWMON=$(hwmon_by_name pwm_tach || true)
FAN_PWM_HWMON=$(hwmon_by_name pwmfan || true)
STRESS_PIDS=()

cleanup() {
  local p
  for p in "${STRESS_PIDS[@]:-}"; do
    kill "$p" 2>/dev/null || true
    # children of stress (the per-CPU hogs) — kill the process group
    kill -- "-$p" 2>/dev/null || true
    wait "$p" 2>/dev/null || true
  done
  # If the Mac SSH dropped, orphans can remain: kill every stress we started as this user.
  pkill -x stress 2>/dev/null || true
}
trap cleanup EXIT INT TERM

if [ "$hold_clocks" = 1 ]; then
  if sudo -n jetson_clocks 2>/dev/null; then
    echo "jetson_clocks: held" >&2
  else
    echo "jetson_clocks: skipped (sudo -n failed)" >&2
  fi
fi

nproc=$(nproc)
if [ "$stress_mode" != none ]; then
  if ! command -v stress >/dev/null; then
    echo "stress is not installed (apt package stress)" >&2
    exit 1
  fi
  echo "stress: $stress_mode on $nproc CPUs" >&2
  # New process group so cleanup can kill all hogs even if the parent SSH dies.
  set -m
  if [ "$stress_mode" = cpu ]; then
    stress -c "$nproc" &
    STRESS_PIDS+=($!)
  else
    # half the workers on CPU, half on VM (malloc); keeps RAM pressure without OOM-killing the app if possible
    c=$((nproc / 2)); [ "$c" -lt 1 ] && c=1
    v=$((nproc - c)); [ "$v" -lt 1 ] && v=1
    stress -c "$c" -m "$v" --vm-bytes 256M &
    STRESS_PIDS+=($!)
  fi
fi

if [ -n "$csv" ] && [ ! -s "$csv" ]; then
  echo "time_iso,elapsed_s,fan_rpm,fan_pwm,cpu_c,gpu_c,tj_c,soc0_c,soc1_c,load1,note" > "$csv"
fi

printf "%-8s %6s %5s %6s %6s %6s %6s %5s  %s\n" \
  "elapsed" "rpm" "pwm%" "cpu" "gpu" "tj" "soc1" "load" "note"
start=$(date +%s)

while true; do
  now=$(date +%s)
  elapsed=$((now - start))
  rpm="-"; pwm_pct="-"
  if [ -n "${FAN_RPM_HWMON:-}" ] && [ -r "$FAN_RPM_HWMON/rpm" ]; then
    rpm=$(cat "$FAN_RPM_HWMON/rpm")
  fi
  if [ -n "${FAN_PWM_HWMON:-}" ] && [ -r "$FAN_PWM_HWMON/pwm1" ]; then
    pwm=$(cat "$FAN_PWM_HWMON/pwm1")
    pwm_pct=$(awk -v p="$pwm" 'BEGIN { printf "%.0f", 100*p/255 }')
  fi
  cpu=$(temp_c cpu-thermal)
  gpu=$(temp_c gpu-thermal)
  tj=$(temp_c tj-thermal)
  soc0=$(temp_c soc0-thermal)
  soc1=$(temp_c soc1-thermal)
  load1=$(awk '{print $1}' /proc/loadavg)
  note="$stress_mode"
  iso=$(date -Iseconds)

  printf "%-8s %6s %5s %6s %6s %6s %6s %5s  %s\n" \
    "${elapsed}s" "$rpm" "$pwm_pct" "$cpu" "$gpu" "$tj" "$soc1" "$load1" "$note"

  if [ -n "$csv" ]; then
    echo "$iso,$elapsed,$rpm,$pwm_pct,$cpu,$gpu,$tj,$soc0,$soc1,$load1,$note" >> "$csv"
  fi

  if [ "$duration" -gt 0 ] && [ "$elapsed" -ge "$duration" ]; then
    break
  fi
  sleep "$interval"
done
