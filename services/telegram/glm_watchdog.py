#!/usr/bin/env python3
"""Keep GLM-4.5-Air (:8003) up. Run from cron every 2 min + @reboot.

- healthy  -> nothing to do
- process present but not yet healthy -> it is loading (JIT ~39-76s); leave it
- no process and unhealthy -> relaunch via /mnt/data/glm-stack/run_glm.sh

The live Telegram bot falls back to qwen3:32b (:11502) whenever GLM-Air is down,
so a missed tick degrades gracefully rather than muting the bot.
"""
import subprocess, urllib.request, sys, time

def healthy():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8003/health", timeout=4) as x:
            return b'"status":"ok"' in x.read()
    except Exception:
        return False

def proc_running():
    out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    return any("glm45air-q3" in ln for ln in out.splitlines())

ts = time.strftime("%Y-%m-%d %H:%M:%S")
if healthy():
    print(f"{ts} ok"); sys.exit(0)
if proc_running():
    print(f"{ts} down-but-loading (process present); skipping relaunch"); sys.exit(0)
print(f"{ts} GLM-Air DOWN and no process -> relaunching")
subprocess.run(["bash", "/mnt/data/glm-stack/run_glm.sh"])
