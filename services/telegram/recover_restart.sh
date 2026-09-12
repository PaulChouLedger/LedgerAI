#!/usr/bin/env bash
# One clean recovery: stop the stray systemd bot, kill any leftover pilot
# bot, purge the contaminated profiles (bot stopped, so no race), relaunch
# the pilot with the name-fix + rail changes loaded. Run by name so a
# terminal line-wrap can't split it (that's what broke the last paste).
set -u

echo "[recover] stopping the stray aura-telegram systemd bot (Farsight), if running..."
sudo systemctl stop aura-telegram 2>/dev/null || true

echo "[recover] killing any running bot.py..."
PIDS=$(ps -eo pid,args | awk '/[b]ot\.py/ && /python3/{print $1}')
if [ -n "$PIDS" ]; then echo "  SIGINT -> $PIDS"; kill -INT $PIDS; sleep 4; fi
PIDS=$(ps -eo pid,args | awk '/[b]ot\.py/ && /python3/{print $1}')
if [ -n "$PIDS" ]; then echo "  still up, SIGKILL -> $PIDS"; kill -9 $PIDS; sleep 2; fi

echo "[recover] cleaning contaminated profiles..."
python3 /home/paul/LedgerAI/services/telegram/clean_profiles.py

echo "[recover] relaunching the pilot bot..."
bash /home/paul/LedgerAI/services/telegram/relaunch_pilot.sh

echo "[recover] DONE. Above: exactly one bot.py PID and NO '409' line = single healthy poller."
