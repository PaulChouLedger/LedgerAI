#!/usr/bin/env bash
# Prepare this machine to run the simulation (tools/simulate/simulate.py).
#
#   tools/simulate/setup.sh [python3.10]
#
# It makes a Python environment in .venv-sim and puts the models in models/.
# What goes in is read from the board's install lists, so the simulation runs
# the same engines at the same versions as the board:
#
#   - setup/install_board.sh: the versions of the LLM engine, onnxruntime,
#     Whisper's engine and torch, the address and checksum of each model, and
#     the release of the voice's program;
#   - setup/requirements-board.txt: everything else.
#
# The differences are the ones the machine forces: the engines and the
# voice's program are the builds for this machine (no CUDA), and the ALSA
# binding is left out.
#
# It needs Python 3.10, the board's version; give its path if `python3.10` is
# not the one to use. The first run downloads about 6 GB and builds the LLM
# engine, which takes some minutes. It is safe to run again.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
INSTALL_SCRIPT="$REPO_ROOT/setup/install_board.sh"
BOARD_REQUIREMENTS="$REPO_ROOT/setup/requirements-board.txt"
ENV_DIR="$REPO_ROOT/.venv-sim"
MODELS_DIR="$REPO_ROOT/models"
NOT_ON_THIS_MACHINE="pyalsaaudio"       # needs ALSA; the simulation stands in for the sound card

# One setting from the top of the install script, e.g. board_setting TORCH_PACKAGE.
board_setting() {
    local value
    value="$(sed -n "s/^$1=\"\(.*\)\"\$/\1/p" "$INSTALL_SCRIPT")"
    [ -n "$value" ] || { echo "setup: $1 not found in $INSTALL_SCRIPT" >&2; exit 1; }
    printf '%s\n' "$value"
}

sha256_of() {
    if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

# fetch_verified URL SHA256 FILE: download unless FILE is already there and right.
fetch_verified() {
    local url="$1" sha="$2" file="$3"
    if [ -f "$file" ] && [ "$(sha256_of "$file")" = "$sha" ]; then
        echo "  already here: $file"
        return
    fi
    curl --fail --location --continue-at - --output "$file.part" "$url"
    [ "$(sha256_of "$file.part")" = "$sha" ] || { echo "setup: checksum of $file.part is wrong" >&2; exit 1; }
    mv "$file.part" "$file"
}

python="${1:-python3.10}"
version="$("$python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
board_version="$(sed -n 's/^SUPPORTED_PYTHON=\(.*\)$/\1/p' "$INSTALL_SCRIPT")"
[ "$version" = "$board_version" ] || { echo "setup: $python is Python $version; the board has $board_version" >&2; exit 1; }

echo "Python environment: $ENV_DIR"
[ -x "$ENV_DIR/bin/python" ] || "$python" -m venv "$ENV_DIR"
pip=("$ENV_DIR/bin/python" -m pip install --quiet --disable-pip-version-check)
"${pip[@]}" --upgrade pip

# The engines, at the board's versions. The board's onnxruntime is the GPU
# build, which has a different name.
read -r -a engines <<< "$(board_setting JETSON_PACKAGES | sed 's/onnxruntime-gpu/onnxruntime/') $(board_setting LLM_ENGINE_PACKAGE)"
engines+=("ctranslate2==$(board_setting CTRANSLATE2_VERSION)" "$(board_setting TORCH_PACKAGE)")
read -r -a speech <<< "$(board_setting NO_DEPS_PACKAGES)"
others="$(mktemp)"
grep -v -E "^($NOT_ON_THIS_MACHINE)\$" "$BOARD_REQUIREMENTS" > "$others"
echo "Packages: ${engines[*]} ${speech[*]} and $BOARD_REQUIREMENTS"
"${pip[@]}" "${engines[@]}" "${speech[@]}" -r "$others"
rm -f "$others"

mkdir -p "$MODELS_DIR"
echo "LLM: $(board_setting LLM_MODEL_FILE)"
fetch_verified "$(board_setting LLM_MODEL_URL)" "$(board_setting LLM_MODEL_SHA256)" "$MODELS_DIR/$(board_setting LLM_MODEL_FILE)"
echo "The small model, for the phrase said while an answer is worked out: $(board_setting FILLER_MODEL_FILE)"
fetch_verified "$(board_setting FILLER_MODEL_URL)" "$(board_setting FILLER_MODEL_SHA256)" "$MODELS_DIR/$(board_setting FILLER_MODEL_FILE)"
# The wake word model is in git, where the app reads it: nothing is fetched. It is held to the board's checksum.
wake_word="$REPO_ROOT/$(board_setting WAKE_WORD_MODEL_DIR)/$(board_setting WAKE_WORD_MODEL_FILE)"
echo "Wake word model: $wake_word (in git)"
[ -f "$wake_word" ] || { echo "setup: there is no $wake_word; it is in git, so this checkout is not whole" >&2; exit 1; }
[ "$(sha256_of "$wake_word")" = "$(board_setting WAKE_WORD_MODEL_SHA256)" ] \
    || { echo "setup: the checksum of $wake_word is not the one setup/install_board.sh names" >&2; exit 1; }
echo "Text recognition data: $(board_setting OCR_DATA_FILE)"
mkdir -p "$(dirname "$MODELS_DIR/$(board_setting OCR_DATA_FILE)")"
fetch_verified "$(board_setting OCR_DATA_URL)" "$(board_setting OCR_DATA_SHA256)" "$MODELS_DIR/$(board_setting OCR_DATA_FILE)"
echo "The reader of pictures: $(board_setting PICTURE_MODEL_FILE)"
fetch_verified "$(board_setting PICTURE_MODEL_URL)" "$(board_setting PICTURE_MODEL_SHA256)" "$MODELS_DIR/$(board_setting PICTURE_MODEL_FILE)"
fetch_verified "$(board_setting PICTURE_SEES_URL)" "$(board_setting PICTURE_SEES_SHA256)" "$MODELS_DIR/$(board_setting PICTURE_SEES_FILE)"

# The voice: Kyutai's program at the board's version, built for this machine,
# and the model it runs. They go where the app looks for them.
case "$(uname -sm)" in
    "Darwin arm64")  voice_build="$(board_setting VOICE_PROGRAM_BUILD_MAC_ARM)" ;;
    "Darwin x86_64") voice_build="$(board_setting VOICE_PROGRAM_BUILD_MAC_INTEL)" ;;
    "Linux aarch64") voice_build="$(board_setting VOICE_PROGRAM_BUILD)" ;;
    *) echo "setup: $INSTALL_SCRIPT names no build of the voice's program for this machine ($(uname -sm))" >&2; exit 1 ;;
esac
IFS=: read -r voice_platform voice_archive_sha voice_program_sha <<< "$voice_build"
voice_dir="$MODELS_DIR/$(board_setting VOICE_DIR_NAME)"
voice_program="$voice_dir/$(board_setting VOICE_PROGRAM_FILE)"
voice_archive="$(board_setting VOICE_PROGRAM_ARCHIVE)-$voice_platform"
mkdir -p "$voice_dir"
echo "The voice's program: $voice_archive"
if [ -x "$voice_program" ] && [ "$(sha256_of "$voice_program")" = "$voice_program_sha" ]; then
    echo "  already here: $voice_program"
else
    work="$(mktemp -d)"
    fetch_verified "$(board_setting VOICE_PROGRAM_RELEASE)/$voice_archive.tar.gz" "$voice_archive_sha" "$work/$voice_archive.tar.gz"
    tar -xzf "$work/$voice_archive.tar.gz" -C "$work"
    [ "$(sha256_of "$work/$voice_archive/$(basename "$voice_program")")" = "$voice_program_sha" ] \
        || { echo "setup: checksum of the program in $voice_archive.tar.gz is wrong" >&2; exit 1; }
    cp "$work/$voice_archive/LICENSE" "$voice_dir/LICENSE"
    cp "$work/$voice_archive/$(basename "$voice_program")" "$voice_program"
    chmod 755 "$voice_program"
    rm -rf "$work"
fi
echo "The voice's model: $(board_setting VOICE_MODEL_FILE) and $(board_setting VOICE_TOKENIZER_FILE)"
fetch_verified "$(board_setting VOICE_MODEL_URL)" "$(board_setting VOICE_MODEL_SHA256)" "$voice_dir/$(board_setting VOICE_MODEL_FILE)"
fetch_verified "$(board_setting VOICE_TOKENIZER_URL)" "$(board_setting VOICE_TOKENIZER_SHA256)" "$voice_dir/$(board_setting VOICE_TOKENIZER_FILE)"

echo "Whisper model: $(board_setting WHISPER_MODEL)"
"$ENV_DIR/bin/python" -c '
import os, sys
from faster_whisper.utils import download_model
download_model(sys.argv[1], cache_dir=os.path.expanduser("~/.cache/huggingface/hub"))' "$(board_setting WHISPER_MODEL)"

echo "Embedding model: $(board_setting EMBEDDING_MODEL)"
"$ENV_DIR/bin/python" -c '
import sys
from sentence_transformers import SentenceTransformer
SentenceTransformer(sys.argv[1], device="cpu")' "$(board_setting EMBEDDING_MODEL)"

echo "Speech detector (Silero VAD)"
"$ENV_DIR/bin/python" -c '
import torch
torch.hub.load("snakers4/silero-vad", "silero_vad", onnx=False, trust_repo=True)'

echo "Ready. Try: .venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example"
