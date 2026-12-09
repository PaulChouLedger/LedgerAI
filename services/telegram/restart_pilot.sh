#!/usr/bin/env bash
# Restart ONLY: kill the pilot bot by PID, relaunch. Does NOT touch profiles
# (they are healthy and rebuilding — clean_profiles must not run again).
# Run by name so a terminal line-wrap can't split it.
set -u
PIDS=$(ps -eo pid,args | awk '/[b]ot\.py/ && /python3/{print $1}')
if [ -n "$PIDS" ]; then echo "SIGINT -> $PIDS"; kill -INT $PIDS; sleep 4; fi
PIDS=$(ps -eo pid,args | awk '/[b]ot\.py/ && /python3/{print $1}')
if [ -n "$PIDS" ]; then echo "SIGKILL -> $PIDS"; kill -9 $PIDS; sleep 2; fi
bash /home/paul/LedgerAI/services/telegram/relaunch_pilot.sh
echo "[restart] done — one bot.py PID above, no '409' = single healthy poller."
