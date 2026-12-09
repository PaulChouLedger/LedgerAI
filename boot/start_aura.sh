#!/bin/bash
# start_aura.sh — Boot script for Aura v9 (fully native, no containers)
# Waits for X display, starts all services natively, launches aura.py
set -e

# Branch to force-sync the code to on every boot. Empty means no sync: the
# board runs whatever ops/deploy.sh last copied to it. Setting a branch name
# here makes every boot discard local changes and deployed code in favour of
# origin/<branch>.
BOOT_SYNC_BRANCH=""

# AURA_REPO_DIR and AURA_VENV_DIR
source "$(dirname "${BASH_SOURCE[0]}")/paths.sh"

# Detect X display
for i in $(seq 1 30); do
    SOCK=$(ls /tmp/.X11-unix/ 2>/dev/null | grep "^X" | head -1)
    if [ -n "$SOCK" ]; then
        NUM=$(echo "$SOCK" | sed "s/X//")
        export DISPLAY=":$NUM"
        break
    fi
    sleep 1
done
export DISPLAY="${DISPLAY:-:0}"

# Set XAUTHORITY (GDM puts it in a non-standard location on Jetson)
if [ -f "/run/user/$(id -u)/gdm/Xauthority" ]; then
    export XAUTHORITY="/run/user/$(id -u)/gdm/Xauthority"
fi

# Allow local connections
xhost +local: 2>/dev/null || true

# Hide GNOME panels and cursor on the round display
gsettings set org.gnome.desktop.screensaver lock-enabled false 2>/dev/null || true
gsettings set org.gnome.desktop.lockdown disable-lock-screen true 2>/dev/null || true
gsettings set org.gnome.desktop.screensaver idle-activation-enabled false 2>/dev/null || true
gsettings set org.gnome.desktop.session idle-delay 0 2>/dev/null || true

# Hide cursor (unclutter if available, otherwise move it off-screen)
if command -v unclutter &>/dev/null; then
    unclutter -idle 0.1 -root &
else
    xdotool mousemove 9999 9999 2>/dev/null || true
fi

# Activate virtualenv
source "$AURA_VENV_DIR/bin/activate"

# Prevent HuggingFace from checking for model updates (no internet)
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1

# PyTorch/OpenMP: prevent worker threads from spin-waiting on CPU when idle.
# Without this, 7 OMP threads burn 100% CPU each after any inference call.
export OMP_WAIT_POLICY=PASSIVE
export OMP_NUM_THREADS=2
export MKL_NUM_THREADS=2
export GOTO_NUM_THREADS=2

# Farsight: remote GPU server for Perpetual deep thinking (via Tailscale)
export AURA_FARSIGHT_URL="http://100.76.191.92:11435"

# ── Maximize XVF3800 mic capture volume ────────────────────────
# The ALSA default is 52/60 (-8dB). Max it to 60/60 (0dB) for best SNR.
amixer -c 1 cset numid=10 60,60 2>/dev/null || true

# ── Kill ALL stale processes from prior boots ──────────────────
# Without this, zombie python3/aplay/ffmpeg processes hold the mic
# and audio devices, causing "Device or resource busy" on restart.
# Use --older-than to avoid killing ourselves (we just started).
# SIGKILL (-9) for container_rest: SIGTERM leaves CUDA contexts alive,
# blocking GPU VRAM for seconds and causing the new LLM to fail model load.
MY_PID=$$
pkill -f "python3.*aura\.py" --older-than 5s 2>/dev/null || true
pkill -9 -f "python3.*container_rest\.py" 2>/dev/null || true
pkill -f "aplay.*plughw" 2>/dev/null || true
pkill -f "ffmpeg.*plughw" 2>/dev/null || true
pkill -f "unclutter" 2>/dev/null || true
# Release any lingering ALSA device handles (all cards, not just card 1)
for dev in /dev/snd/pcmC*c /dev/snd/pcmC*p; do
    [ -e "$dev" ] && fuser -k "$dev" 2>/dev/null || true
done
sleep 2

# Wait for GPU VRAM to be released by killed CUDA processes.
# CUDA driver cleanup after SIGKILL can take several seconds on Jetson
# (unified memory, no discrete VRAM to free instantly).
for i in $(seq 1 10); do
    # Check if any python3 container_rest processes still linger
    if ! pgrep -f "python3.*container_rest" >/dev/null 2>&1; then
        break
    fi
    echo "[start_aura] Waiting for stale GPU processes to exit ($i/10)..."
    pkill -9 -f "python3.*container_rest\.py" 2>/dev/null || true
    sleep 1
done

# ── Optional force-sync to a remote branch (see BOOT_SYNC_BRANCH above) ──
cd "$AURA_REPO_DIR"
if [ -n "$BOOT_SYNC_BRANCH" ]; then
    echo "[start_aura] Syncing to latest origin/$BOOT_SYNC_BRANCH..."
    git fetch origin --timeout=15 2>/dev/null || true
    git stash --include-untracked 2>/dev/null || true
    git reset --hard "origin/$BOOT_SYNC_BRANCH" 2>/dev/null || true
else
    echo "[start_aura] Boot sync is off; running the code already on the board"
fi

# Ensure Tailscale is running (may stop after reboot)
sudo systemctl restart tailscaled 2>/dev/null || true

# Ensure data dir is writable (sudo git reset can make files root-owned)
chown -R "$(id -un):$(id -gn)" "$AURA_REPO_DIR/data" 2>/dev/null || true

# Launch Aura
cd "$AURA_REPO_DIR/aura"
exec python3 -u aura.py
