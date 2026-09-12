#!/usr/bin/env bash
# Relaunch the TG pilot bot detached, with the .env sourced explicitly —
# the 2026-08-07 launch inherited TELEGRAM_BOT_TOKEN from an interactive
# shell, which made the process impossible to reproduce from a clean one.
set -a
source /home/paul/LedgerAI/.env
set +a
cd /home/paul/LedgerAI/services/telegram
# 2026-09-12 — leash off (owner: "take the leash off ... be apologetic but still
# dignified and do exponential backoff of that user and/or group"). PILOT_MODE=0
# lifts the send gate everywhere AND wakes the proactive cultivation; the new
# annoyance.py backoff (per user + per group, exponential, one dignified apology)
# is the safety that replaces the pilot allowlist. Moderation stays log-only.
AURA_PILOT_MODE=0 AURA_SPEAK_EVERYWHERE=1 \
AURA_PILOT_CHATS="-1003025733750,-1002111119265" \
    setsid nohup /usr/bin/python3 -u bot.py >> /tmp/aura_tg.log 2>&1 < /dev/null &
disown
sleep 20
ps -eo pid,etimes,args --no-headers | grep "[b]ot\.py" | grep python3 \
    | awk '{print "  pid", $1, "age", $2"s"}'
tail -c 20000 /tmp/aura_tg.log | grep -aE "Loaded directives|Application started|409" | tail -3
