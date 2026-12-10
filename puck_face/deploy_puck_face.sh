#!/usr/bin/env bash
# deploy_puck_face.sh — apply the Aura puck-face fixes to THIS unit so a
# clone_factory master image (or any mirrored setup) carries them.
#
# Brings a puck up to the shipping-verified state:
#   - on-screen Wi-Fi credential keyboard        (dj_face.py, settings_store.py)
#   - first-run auto-prompt (opens Wi-Fi setup if no network at boot)
#   - XVF3800 glow-ring USB self-heal            (drive_glow_ring.py)
#   - speaker unmuted + persisted                (never ships silent)
#
# Run this on a REFERENCE puck, verify it, THEN capture the master image with
# tools/clone_factory. clone_factory already handles per-unit identity + a fresh
# voice enroll on first boot, so cloned units inherit all of the above.
#
#   sudo bash deploy_puck_face.sh
set -uo pipefail

DST=/home/ledger/aura_face
REPO_URL=https://github.com/PaulChouLedger/LedgerAI.git
BR=puck-native
TS=$(date +%Y%m%d-%H%M%S)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

echo "[deploy] fetching puck_face from $REPO_URL ($BR)…"
git clone --depth 1 -b "$BR" "$REPO_URL" "$TMP/repo" >/dev/null 2>&1 || {
    echo "[deploy] ERROR: could not clone the repo — check network/access"; exit 1; }
SRC="$TMP/repo/puck_face"

for f in dj_face.py settings_store.py drive_glow_ring.py; do
    [ -f "$SRC/$f" ] || { echo "[deploy] ERROR: $f missing in repo"; exit 1; }
    if [ -f "$DST/$f" ]; then cp -f "$DST/$f" "$DST/$f.bak-predeploy-$TS"; fi
    cp -f "$SRC/$f" "$DST/$f"
    echo "[deploy]   installed $f"
done

# Speaker: unmute + sane level + persist so a cloned unit never boots silent.
# (card 0 = the UAC USB speaker on this hardware; adjust if the layout differs.)
amixer -c 0 sset PCM 85% unmute >/dev/null 2>&1 && echo "[deploy]   speaker unmuted → 85%" \
    || echo "[deploy]   WARN: could not set card 0 volume (check 'aplay -l')"
alsactl store 0 >/dev/null 2>&1 && echo "[deploy]   mixer state persisted (restores on boot)"

# Restart the two services that read these files.
systemctl restart aura-djface.service aura-amberglow.service 2>/dev/null \
    && echo "[deploy]   restarted face + glow ring"

echo "[deploy] done. Verify on-screen Wi-Fi + sound + amber ring, then capture the"
echo "[deploy] master image with tools/clone_factory (it resets identity + voice per unit)."
