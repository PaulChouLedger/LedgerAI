#!/usr/bin/env python3
"""Keep GLM-4.5-Air (:8003) up. Run from cron every 2 min + @reboot.

- healthy                         -> clear grace stamp, nothing to do
- unhealthy, process present,
    within load grace (<=GRACE s)  -> it is loading (JIT/cold read); leave it
    beyond grace                   -> HUNG -> SIGKILL it + relaunch
- unhealthy, no process            -> relaunch via /mnt/data/glm-stack/run_glm.sh

The old version only checked /health + "is a glm45air-q3 process present"; a
process that was up but wedged (never healthy) would sit in "skipping relaunch"
forever. The grace timer below bounds that: present-but-unhealthy past GRACE is
treated as hung and force-relaunched. /health still can't prove GENERATION works
(the 2026-11-28 600W bus-fall-off crashed only on a kernel launch), but we don't
probe the GPU every tick on purpose -- that would re-trigger a fall-off if the
card were ever unstable again. The 400W cap (nvidia-powercap.service) is what
keeps generation stable; this watchdog only guards liveness.

The live Telegram bot falls back to qwen3:32b (:11502) whenever GLM-Air is down,
so a missed tick degrades gracefully rather than muting the bot.
"""
import subprocess, urllib.request, sys, time, os, signal

STAMP = "/tmp/glm_unhealthy_since"
GRACE = 300  # s — cold-load of the ~77GB model from disk can run well past 1 min

def healthy():
    try:
        with urllib.request.urlopen("http://127.0.0.1:8003/health", timeout=4) as x:
            return b'"status":"ok"' in x.read()
    except Exception:
        return False

def glm_pids():
    out = subprocess.run(["ps", "-eo", "pid,args"], capture_output=True, text=True).stdout
    pids = []
    for ln in out.splitlines():
        if "glm45air-q3" in ln and "glm_watchdog" not in ln:
            try: pids.append(int(ln.split()[0]))
            except (ValueError, IndexError): pass
    return pids

def clear_stamp():
    try: os.remove(STAMP)
    except OSError: pass

ts = time.strftime("%Y-%m-%d %H:%M:%S")

if healthy():
    clear_stamp()
    print(f"{ts} ok"); sys.exit(0)

pids = glm_pids()
if pids:
    try:
        since = float(open(STAMP).read().strip())
    except Exception:
        open(STAMP, "w").write(str(time.time()))
        print(f"{ts} down-but-present -> starting {GRACE}s grace timer (pids={pids})")
        sys.exit(0)
    waited = int(time.time() - since)
    if waited < GRACE:
        print(f"{ts} down-but-loading ({waited}s/{GRACE}s grace); leave it"); sys.exit(0)
    print(f"{ts} HUNG: {waited}s unhealthy with process present -> SIGKILL+relaunch pids={pids}")
    for p in pids:
        try: os.kill(p, signal.SIGKILL)
        except OSError: pass
    clear_stamp()
    subprocess.run(["bash", "/mnt/data/glm-stack/run_glm.sh"])
    sys.exit(0)

clear_stamp()
print(f"{ts} GLM-Air DOWN and no process -> relaunching")
subprocess.run(["bash", "/mnt/data/glm-stack/run_glm.sh"])
