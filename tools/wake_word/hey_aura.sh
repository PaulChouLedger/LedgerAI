#!/bin/sh
# Makes assets/wake_word/hey_aura.onnx, the model that hears "Hey Aura" (CLAUDE.md, "Wake word"),
# with LiveKit WakeWord 2.1.4 (https://github.com/livekit/livekit-wakeword, Apache-2.0).
# On a development machine; nothing of this runs on a puck.
#
# Once, in a folder outside the repo (it grows to 5 GB: the speech and the tool's own models):
#
#   mkdir ~/aura-wakeword && cd ~/aura-wakeword
#   python3.13 -m venv venv && venv/bin/pip install "livekit-wakeword[train]==2.1.4"
#   cp /path/to/LedgerAI/tools/wake_word/hey_aura.sh run.sh
#
# and a file .env.local beside it with the three lines of a LiveKit Cloud project, which makes
# the speech (LiveKit Inference TTS). It is never in git, in a report or in a chat:
#
#   LIVEKIT_URL=wss://....livekit.cloud
#   LIVEKIT_API_KEY=...
#   LIVEKIT_API_SECRET=...
#
# Then:
#
#   sh run.sh setup    the speech: the phrase in many voices (500), phrases that sound close (500),
#                      everyday sentences (150), and a test set of voices the training does not hear
#                      (22 minutes on 14 December)
#   sh run.sh train    5,000 steps: hey_aura.onnx, here (an hour and fifty-five minutes that day, on a Mac with
#                      an M4 and other work beside it)
#   sh run.sh eval     the model's score on the test set: eval.json
#   sh run.sh all      the three, one after the other
#
# The model that is in git was made so on 14 December: 91 % of 500 sayings of the phrase heard with
# no false wake in an hour of other speech at a threshold of 0.52, and 21 to 23 % of 500 phrases
# made to sound like it taken for it. The speech is made anew at each setup, so a model made again
# is another file with other scores.
#
# A model made again goes into git with its checksum, in one commit:
#
#   cp hey_aura.onnx /path/to/LedgerAI/assets/wake_word/hey_aura.onnx
#   shasum -a 256 hey_aura.onnx          # WAKE_WORD_MODEL_SHA256 in setup/install_board.sh
#
# and is tried before that with the app's own code on the Mac's voices
# (tools/wake_word/trial.py) and with the three spoken simulations.
set -eu
cd "$(dirname "$0")"

PHRASE="hey aura"
# Said near her without being meant for her. "aura" is in the tool's dictionary (AO1 R AH0), and so
# are these; the tool adds phrases of its own that sound close.
CLOSE="hey laura|hey nora|hey dora|hey flora|aurora|hey aurora"

if [ ! -f .env.local ]; then
    echo "There is no .env.local here: the LiveKit Cloud project's three lines go in it (the top of this file)." >&2
    exit 2
fi
set -a
. ./.env.local
set +a
# python.org's Python for the Mac comes without root certificates until its "Install Certificates"
# is run: the ones the tool brought with it (certifi) are used.
SSL_CERT_FILE="$(venv/bin/python -c 'import certifi; print(certifi.where())')"
export SSL_CERT_FILE

setup() {
    set -- --wakeword "$PHRASE" --eval
    old_ifs=$IFS
    IFS='|'
    for phrase in $CLOSE; do
        set -- "$@" --hard-negative "$phrase"
    done
    IFS=$old_ifs
    venv/bin/livekit-wakeword setup "$@"
}

case "${1:-}" in
    setup) setup ;;
    train) venv/bin/livekit-wakeword train --wakeword "$PHRASE" --out . ;;
    eval)  venv/bin/livekit-wakeword eval --wakeword "$PHRASE" --json ;;
    all)   setup
           venv/bin/livekit-wakeword train --wakeword "$PHRASE" --out .
           venv/bin/livekit-wakeword eval --wakeword "$PHRASE" --json ;;
    *)     sed -n '2,27p' "$0" >&2; exit 2 ;;
esac
