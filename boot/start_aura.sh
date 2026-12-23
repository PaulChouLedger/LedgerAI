#!/bin/bash
# start_aura.sh — Boot script for Aura (fully native, no containers)
# Waits for the X display, prepares the screen and audio, launches aura.py.
# It runs the code already on the board (whatever ops/deploy.sh last copied
# there) and never fetches code itself.
set -e

# AURA_REPO_DIR and AURA_VENV_DIR
source "$(dirname "${BASH_SOURCE[0]}")/paths.sh"

# A board whose unit still starts this file reaches the restore page through
# the copy outside the tree, once that copy is installed. The copy leaves a
# mark before it starts this script again, so this is not a loop.
_recovery_mark="$HOME/.cache/aura/started_outside"
if [ -x /usr/local/lib/aura/start ] && [ ! -f "$_recovery_mark" ]; then
    exec bash /usr/local/lib/aura/start "$AURA_REPO_DIR"
fi
rm -f "$_recovery_mark"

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

# A tree whose Python environment is not made yet makes it here, as the app's
# account, before she starts: a deploy, or a pack on a puck whose unit has no
# apply (setup/apply.sh) yet. Minutes; half an hour if the LLM's engine has
# to be built. Where it is whole, nothing is done.
if [ ! -s "$AURA_VENV_DIR/installed-versions.txt" ]; then
    echo "[boot] The Python environment for this tree is not made yet: $AURA_VENV_DIR"
    # Not under the unit's PATH, which names an environment that a later --tidy may remove.
    env -u VIRTUAL_ENV -u PYTHONHOME -u PYTHONPATH PATH=/usr/local/bin:/usr/bin:/bin \
        bash "$AURA_REPO_DIR/setup/install_board.sh" --prepare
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

# ── Maximize XVF3800 mic capture volume ────────────────────────
# The ALSA default is 52/60 (-8dB). Max it to 60/60 (0dB) for best SNR.
# The card is named, not numbered: the numbers change from boot to boot.
amixer -c Array cset numid=10 60,60 2>/dev/null || true

# ── Kill ALL stale processes from prior boots ──────────────────
# Without this, zombie python3/aplay/ffmpeg processes hold the mic
# and audio devices, causing "Device or resource busy" on restart.
# Use --older-than to avoid killing ourselves (we just started).
pkill -f "python3.*aura\.py" --older-than 5s 2>/dev/null || true
pkill -f "aplay.*(plughw|dmix)" 2>/dev/null || true
pkill -f "ffmpeg.*plughw" 2>/dev/null || true
pkill -f "unclutter" 2>/dev/null || true
# Release any lingering ALSA device handles (all cards, not just card 1)
for dev in /dev/snd/pcmC*c /dev/snd/pcmC*p; do
    [ -e "$dev" ] && fuser -k "$dev" 2>/dev/null || true
done
sleep 2

# A pack that did not start is put back before this script runs, by the
# guard the install keeps outside the tree: the unit runs it first. On a
# board whose unit is older than that, the tree's own copy does it here, as
# boot/rollback_update.sh did; where the unit's has run, this one finds the
# start noted and does nothing.
bash "$AURA_REPO_DIR/setup/update_guard.sh" start "$AURA_REPO_DIR" || true

# The microphone forgets its settings when it loses power. The boot's unit
# sends them once; this sends them at every start of the app. A start that
# follows the unit within a few minutes does not restart the microphone again.
python3 -B "$AURA_REPO_DIR/boot/tune_xvf3800.py" agc_20_ec || true

# Launch Aura
cd "$AURA_REPO_DIR/aura"
exec python3 -u aura.py
