#!/usr/bin/env bash
# Set up a new Jetson so the app can run: system packages, the Python
# environment, the models, the microphone's tuning tool and the systemd units.
#
# Run it on the board, in a terminal, after the tree is in ~/LedgerAI
# (a clone of main, or ops/deploy.sh). From the Mac that is:
#
#   ssh -t jetson-nx LedgerAI/setup/install_board.sh
#
# On a freshly flashed Orin NX the cores are half off. This script sets the
# power mode that has every core on, starts the board again, and continues
# by itself after that start. When the check has passed it writes
# data/update_url if that file is not there, and starts the board again so
# the groups and the units take effect.
#
#   setup/install_board.sh                     run every stage, then the check
#   setup/install_board.sh --check             change nothing; report what is and is not in place
#   setup/install_board.sh --stage NAME        run one stage: system, python, models or units
#   setup/install_board.sh --render-units DIR  write the filled-in unit files to DIR; installs nothing
#
# Three more are for a pack of the pucks' update, and nobody runs them by hand:
#   --prepare     the Python environment and the models, where not whole (the app's account)
#   --from-pack   the stages system and units, as root, by setup/apply.sh, asking nothing
#   --tidy        once a pack is proven: the environments and models no tree here runs with go
#
# Run it as the account the app will run under, not as root. It asks for the
# sudo password (stages system and units). The language model is Qwen3.5-9B,
# for an Orin NX 16 GB, and there is no other. It is safe to run again: a
# stage that is already done is quick, and a stage that failed can be
# repeated on its own with --stage.
#
# Everything is written to ~/aura-install.log as well as the screen.
#
# Exit code: 0 everything is in place, 1 a stage failed or the check found
# something missing, 64 bad arguments.
set -euo pipefail

# ============================================================================
# Settings
# ============================================================================

# The JetPack release this script was written for. It refuses to install on
# anything else, because the NVIDIA-built packages below are tied to it.
SUPPORTED_L4T_MAJOR=36            # JetPack 6
L4T_RELEASE_FILE="/etc/nv_tegra_release"
SUPPORTED_PYTHON=3.10
# The board's own Python, which an environment is made from: never the first
# python3 on PATH, which under the app's unit is an environment's (20 December:
# one made so had its python3 a link into ~/aura-env, and lost it when that went).
SYSTEM_PYTHON="/usr/bin/python3"
# The Jetson packages are built for CUDA 12.6 and cuDNN 9 (JetPack 6.1 and
# 6.2). Both are part of the JetPack components, which a bare flash does not
# always include.
CUDA_DIR="/usr/local/cuda-12.6"

# Where the kernel lists the board's processor cores: "present" has all of
# them and "online" those that are switched on ("0-7" and "0-3"). A power mode
# may switch some off: a new Orin NX starts in its 15 W mode, with four of its
# eight on. NVIDIA's onnxruntime (the wake word runs on it) then damages the
# memory of the process that imports it. Seen on the Orin NX on 11 December:
# the environment check ended with "free(): invalid next size" and the python
# stage failed, with nothing missing. A Python that did nothing but import
# onnxruntime ended so with two, three or four cores off, whichever they were,
# every time; with one off or none it did not.
CPU_DIR="/sys/devices/system/cpu"
POWER_MODES_FILE="/etc/nvpmodel.conf"
# After the power mode is set the board has to start again before the cores
# come on. A reboot ends this script, so the install writes where it is and a
# unit starts it again at the next boot (setup/install_resume.sh).
INSTALL_RESUME_SOURCE="setup/install_resume.sh"
INSTALL_RESUME_FILE="/usr/local/lib/aura/install_resume"
INSTALL_RESUME_UNIT="aura-install-resume.service"
INSTALL_RESUME_STATE="/var/lib/aura/install_resume"
# sudo during that next start: nobody is there to type the password. Removed
# when the install has finished.
INSTALL_RESUME_SUDOERS="/etc/sudoers.d/90-aura-install-resume"
# A new puck looks for packs on the release channel. Written only when the
# file is not there: a puck already pointed at the test channel keeps it.
UPDATE_URL_DEFAULT="https://github.com/PaulChouLedger/LedgerAI/releases/download/aura-release/manifest.json"
UPDATE_URL_FILE=""   # set after AURA_REPO_DIR is known

# onnxruntime: NVIDIA's Jetson build. PyPI has a package of the same name
# that runs on the CPU only, so it is installed from the Jetson index alone
# and its version is fixed.
JETSON_INDEX="https://pypi.jetson-ai-lab.io/jp6/cu126"
JETSON_PACKAGES="onnxruntime-gpu==1.23.0"

# The LLM engine, llama-cpp-python, is built on the board from PyPI's source,
# with CUDA. The newest the Jetson index has is 0.3.14, whose llama.cpp does
# not know the app's model (Qwen3.5: "unknown model architecture: 'qwen35'"),
# and PyPI's own build runs on the CPU only. The build takes twenty minutes on
# an Orin NX (11 December); CMAKE_CUDA_ARCHITECTURES=87 is the Orin's GPU, and
# without it every CUDA file is compiled for eight kinds of GPU, two hours.
# The wheel is kept in LLM_ENGINE_WHEELS_DIR, outside the environment, and a
# wheel of this version that is there is installed in place of building one.
LLM_ENGINE_PACKAGE="llama-cpp-python==0.3.38"
LLM_ENGINE_CMAKE_ARGS="-DGGML_CUDA=on -DLLAMA_BUILD_TOOLS=off -DCMAKE_CUDA_ARCHITECTURES=87"
LLM_ENGINE_WHEELS_DIR="$HOME/.cache/aura/wheels"

# Whisper's engine, ctranslate2, comes in two halves that were built together:
# the Python package (on the cu129 index only), and the library it loads,
# libctranslate2.so, published separately as a tarball. The package alone
# fails to import.
CTRANSLATE2_VERSION="4.6.0"
CTRANSLATE2_PACKAGE="ctranslate2==$CTRANSLATE2_VERSION"
CTRANSLATE2_INDEX="https://pypi.jetson-ai-lab.io/jp6/cu129"
CTRANSLATE2_LIB_URL="https://apt.jetson-ai-lab.io/jp6/cu126/ctranslate2-$CTRANSLATE2_VERSION.tar.gz"
CTRANSLATE2_LIB_SHA256="ef7f2d2a9739dbba8101a0288cdb75682acd102dd19da2b9860cf0a50f3d1530"
NATIVE_LIB_DIR="/usr/local/lib"

# The browser in which a network's sign-in page is confirmed (a hotel's, a
# cafe's: aura/device/wifi.py says when) is Qt WebEngine, from PySide6-Addons
# in setup/requirements-board.txt. Qt built it on Ubuntu 20.04, and it asks
# for libwebp.so.6, which Ubuntu 22.04 does not have (it has libwebp.so.7, of
# another ABI). Ubuntu 20.04's own package of it, at its last security update,
# is unpacked and its library alone put where the loader finds it; the
# system's libwebp.so.7 and everything else of Ubuntu's stay as they are. The
# other libraries it needs are Ubuntu 22.04's, in APT_PACKAGES.
WEBP_LIB_URL="https://ports.ubuntu.com/ubuntu-ports/pool/main/libw/libwebp/libwebp6_0.6.1-2ubuntu0.20.04.3_arm64.deb"
WEBP_LIB_SHA256="053fb0fae737303a7b1a502dfa07fe48a407656ccd7cfccb388116b7fa911d24"
WEBP_LIB_FILE="libwebp.so.6.0.2"
WEBP_LIB_LINK="libwebp.so.6"

# torch: the CPU build from PyTorch's own index. The app uses torch on the
# CPU only (speech detection and document embeddings). The Jetson GPU build
# needs NVIDIA libraries JetPack does not include (cuDSS), and PyPI's build
# brings several GB of CUDA 13 libraries the Jetson cannot use.
TORCH_INDEX="https://download.pytorch.org/whl/cpu"
TORCH_PACKAGE="torch==2.14.1"

NUMPY_REQUIREMENT="numpy>=1.24,<2"

# Installed without its dependencies: it asks for the CPU build of
# onnxruntime, which must not sit next to the Jetson one. Its other
# dependencies are in setup/requirements-board.txt.
NO_DEPS_PACKAGES="faster-whisper"

# Models. The names must match what the app loads; a test compares them.
# The language model is Qwen3.5-9B (unsloth's file, 5.7 GB), for an Orin NX
# 16 GB: the one model the app loads, since 17 December. Until then a board
# was given one of three (Qwen3-4B-Instruct-2507, Qwen2.5-7B, Qwen2.5-1.5B),
# and the choice was written to models/llm_model. The app loads none of them
# any more: LLM_MODELS_NO_LONGER_USED is what the stage models takes out of
# models/ on a board that was installed before, the choice with them.
LLM_MODEL_FILE="Qwen3.5-9B-Q4_K_M.gguf"
LLM_MODEL_URL="https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/main/Qwen3.5-9B-Q4_K_M.gguf"
LLM_MODEL_SHA256="03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8"
LLM_MODELS_NO_LONGER_USED="Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf Qwen2.5-7B-Instruct-Q4_K_M.gguf Qwen2.5-1.5B-Instruct-Q4_K_M.gguf llm_model"
# The small model that writes the phrase said while an answer is worked out
# ("Let me check the lease."; aura/llm/filler.py). It runs on the CPU, in a
# process of its own, beside the language model.
# About 400 MB, bartowski's file.
FILLER_MODEL_FILE="Qwen2.5-0.5B-Instruct-Q4_K_M.gguf"
FILLER_MODEL_URL="https://huggingface.co/bartowski/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/Qwen2.5-0.5B-Instruct-Q4_K_M.gguf"
FILLER_MODEL_SHA256="6eb923e7d26e9cea28811e1a8e852009b21242fb157b26149d3b188f3a8c8653"
# The model that tells one voice from another, for the lock (aura/boot/voice_model.py):
# WeSpeaker's CAM++, trained on VoxCeleb, as one ONNX file of 29 MB, which the app
# runs with onnxruntime on the CPU. Creative Commons Attribution 4.0 (WeSpeaker's
# docs/pretrained.md). From sherpa-onnx's release of such models, whose name is
# spelled so. The app reads it in models/ under this name; without it no voice
# opens her and the passcode does.
LOCK_VOICE_MODEL_FILE="wespeaker_en_voxceleb_CAM++.onnx"
LOCK_VOICE_MODEL_URL="https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_CAM++.onnx"
LOCK_VOICE_MODEL_SHA256="00eddc01af58afef93d870df1138e41711619b4b7c1c505b48106ee003daa833"
WHISPER_MODEL="distil-whisper/distil-large-v3.5-ct2"
EMBEDDING_MODEL="BAAI/bge-small-en-v1.5"
# The wake word model: "Hey Aura", made with LiveKit WakeWord 2.1.4 (Apache-2.0;
# tools/wake_word/hey_aura.sh says how). The app runs it with onnxruntime. It is
# in git, in WAKE_WORD_MODEL_DIR, and the app reads it there, as it reads her
# voice from voices/: a deploy and the pucks' own update bring it with the code,
# so nothing is downloaded or copied for it. The install holds it to this
# checksum; a model made anew goes into git with its checksum here, in one commit.
# WAKE_WORD_MODEL_BEFORE is what a board installed before 14 December has in
# models/: LiveKit's ready-made "Hey Jarvis", which nothing reads any more.
WAKE_WORD_MODEL_FILE="hey_aura.onnx"
WAKE_WORD_MODEL_DIR="assets/wake_word"
WAKE_WORD_MODEL_SHA256="fb2451f2130408e3bdae4b6c4d0243df13026c79c1b659c3b366a0317ef354c5"
WAKE_WORD_MODEL_BEFORE="hey_jarvis.onnx"
# What a scanned PDF is read with: Tesseract is inside PyMuPDF and needs its
# data for English, one file of tessdata_fast (Apache-2.0) at one tag. The
# file's place under models/ is where aura/ingest/config.py looks for it.
OCR_DATA_FILE="tessdata/eng.traineddata"
OCR_DATA_URL="https://github.com/tesseract-ocr/tessdata_fast/raw/4.1.0/eng.traineddata"
OCR_DATA_SHA256="7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"
# What a pictured page and an image of a note are read with: LightOnOCR 2.1B
# (Apache-2.0), ggml-org's GGUF of lightonai/LightOnOCR-2-1B. Two files, about
# a gigabyte. The answering model cannot be given a picture. The ingest reads
# them from models/ (aura/ingest/parse/pictures.py).
PICTURE_MODEL_FILE="LightOnOCR-2-1B-Q8_0.gguf"
PICTURE_MODEL_URL="https://huggingface.co/ggml-org/LightOnOCR-2-1B-GGUF/resolve/main/LightOnOCR-2-1B-Q8_0.gguf"
PICTURE_MODEL_SHA256="f4cfc0ea9765a4cac22a235191c48aefa94df223419f5ab658b6201f36206d58"
PICTURE_SEES_FILE="mmproj-LightOnOCR-2-1B-Q8_0.gguf"
PICTURE_SEES_URL="https://huggingface.co/ggml-org/LightOnOCR-2-1B-GGUF/resolve/main/mmproj-LightOnOCR-2-1B-Q8_0.gguf"
PICTURE_SEES_SHA256="e9b45eb85b0f0afb3cc138236eec7adb75879420130e5e2049ee9af3f24e337f"
# The voice: Pocket TTS, from Kyutai. It is not a Python package: Kyutai's
# own program runs the model (aura/speech/voice.py starts it), and on the
# board it makes speech eight times as fast as Kyutai's Python package.
# Two things go in models/$VOICE_DIR_NAME, where the app looks for them:
#   - the program (MIT), from one release of Kyutai's repository. A build is
#     "platform:checksum of the archive:checksum of the program in it". The
#     board's is VOICE_PROGRAM_BUILD; the two for a Mac are what
#     tools/simulate/setup.sh installs, so the simulation runs the same
#     program at the same version.
#   - the model and its tokenizer (CC BY 4.0), each at one commit of the
#     repository Kyutai gives them from without an account.
# The config that names those two files, and the file with whose voice it
# speaks, come with the repo, in voices/.
VOICE_DIR_NAME="pocket-tts"
VOICE_PROGRAM_FILE="pocket-tts"
VOICE_PROGRAM_RELEASE="https://github.com/kyutai-labs/pocket-tts/releases/download/v4.0.1"
VOICE_PROGRAM_ARCHIVE="pocket-tts-3.3.0"
VOICE_PROGRAM_BUILD="aarch64-unknown-linux-gnu:2b9a727bffd86ea6d73370d675cbd91a7db118f11b7f5a60343c2d5da12b187a:824bc8b41dd6421a567c7cdd557adc3b4472135843cb70ce0272a0176c80973d"
VOICE_PROGRAM_BUILD_MAC_ARM="aarch64-apple-darwin:ee9ca6c7c000ee72c5846e3a8ba01d08f56636d94a614d2259c3f12b8fd69afa:447d95181e133b3fda268d248126041722cf1bdf767093f44f2a0d047ab192be"
VOICE_PROGRAM_BUILD_MAC_INTEL="x86_64-apple-darwin:f04baa94d4fc47a689cc9f11ca2b0ba869dc002f9e78e15d387c6ecaeb1d654b:699115fbf1b17a6c0bc3134e38d03c8c6c9b25aec31ec0414de8846512c00a93"
VOICE_MODEL_FILE="model.safetensors"
VOICE_MODEL_URL="https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/a7056f505a4a8ca72d8b5fb1440071d6f1a35739/languages/english/model.safetensors"
VOICE_MODEL_SHA256="4c56cbd171c63e8a26ea61f5d48b8a0cd8f3c51f4652c0ab9a19bfcced8c931d"
VOICE_TOKENIZER_FILE="tokenizer.json"
VOICE_TOKENIZER_URL="https://huggingface.co/kyutai/pocket-tts-without-voice-cloning/resolve/00eac05ed3d16bdc3f6b5d598874019c34a89214/languages/english/tokenizer.json"
VOICE_TOKENIZER_SHA256="f498428e1eafee50492f7be13dc9bfafcfc12e508cd0eb1b01c92ecd5d8c6687"

# System packages (Ubuntu names). nano: the bots' tokens may be typed into
# .env over SSH after the install, besides ops/put_env.sh from the Mac.
APT_PACKAGES="
    python3-venv python3-pip python3-dev build-essential cmake pkg-config git curl
    libsndfile1 libasound2-dev alsa-utils pulseaudio-utils ffmpeg
    bluez network-manager network-manager-config-connectivity-ubuntu policykit-1 openssl avahi-daemon avahi-utils tzdata
    libusb-1.0-0 usbutils gpiod jetson-gpio-common
    unclutter xdotool x11-xserver-utils psmisc libglib2.0-bin openbox xloadimage libx11-6 libxfixes3
    nano
    libnss3 libnspr4 libxcomposite1 libxdamage1 libxrandr2 libxtst6 libxkbfile1 libxkbcommon0 libgbm1 libdrm2
    libevent-2.1-7 libminizip1 libopus0 libwebpdemux2 libwebpmux3 libxslt1.1 libdbus-1-3
"

# What a pack asks to be upgraded, of what is installed already: a fix of
# Ubuntu's that pucks out in the field are to have (the certificates HTTPS is
# checked with, the time zones, a library with a hole in it). Every other
# package stays at the version it was installed at; a tap upgrades nothing it
# is not asked to. "NAME" is upgraded to the newest at every pack that lists
# it; "NAME>=VERSION" only while what is installed is older than VERSION.
# A failure is noted and fails nothing: a start with the network down is not
# failed for a fix. The board's own (kernel, bootloader, firmware, NVIDIA's
# L4T) are never upgraded by a pack (APT_NEVER_UPGRADED): one that went wrong
# leaves a puck that does not start, which nobody can reach once it is out.
APT_UPGRADES=""
APT_NEVER_UPGRADED="nvidia-l4t-* linux-* *-firmware* *bootloader* grub* u-boot* *kernel*"

# Groups the account needs: sound devices, the GPU, reading unit logs, and
# the header's lines (the panel's light is one: setup/panel_light.py).
# jetson-gpio-common makes the group gpio and gives it the lines.
ACCOUNT_GROUPS="audio video render systemd-journal gpio"

# The systemd units, as "installed-name:template" pairs, and where they go.
# UNITS are the app: ops/deploy.sh restarts them, and the board counts as up
# when they are active (JETSON_UNITS in ops/jetson.conf).
SYSTEMD_DIR="/etc/systemd/system"
SUDOERS_FILE="/etc/sudoers.d/ledgerai-ops"
UNITS="aura4.service:setup/units/aura4.service.in aura-ingest.service:setup/units/aura-ingest.service.in"
APP_UNIT="aura4.service"            # the app's own, which runs apply before every start
# BOOT_UNITS run once at boot and exit. They are installed and enabled the
# same way, but nothing restarts them.
BOOT_UNITS="xvf3800-tuning.service:setup/units/xvf3800-tuning.service.in aura-clocks.service:setup/units/aura-clocks.service.in aura-panel-light.service:setup/units/aura-panel-light.service.in"
# TIMED_UNITS: a timer and the unit it runs. The timer is enabled; the unit
# it runs has nothing to be enabled by.
TIMED_UNITS="aura-update-guard.timer:setup/units/aura-update-guard.timer.in aura-update-guard.service:setup/units/aura-update-guard.service.in aura-recovery-watch.timer:setup/units/aura-recovery-watch.timer.in aura-recovery-watch.service:setup/units/aura-recovery-watch.service.in aura-promote.timer:setup/units/aura-promote.timer.in aura-promote.service:setup/units/aura-promote.service.in"

# The way back for the pucks' update (setup/update_guard.sh says what it
# does). It is copied out of the tree, to a place only root can write, and
# the app's unit runs that copy before the tree's own boot script: a pack
# replaces the whole tree, and one that broke or left out its own way back
# could never be put back. **It has to be on a puck before the puck leaves:
# an update cannot add it.** A newer one in the tree is not installed by an
# update either; --check says when the two differ, and this stage copies it.
GUARD_SOURCE="setup/update_guard.sh"
GUARD_FILE="/usr/local/lib/aura/update_guard"
GUARD_OWNER="root"

# What brings what is installed in line with the tree a pack brought
# (setup/apply.sh says what it does). The app's unit runs it as root before
# every start, with a copy of the key packs are signed with that is its own:
# the tree's (aura/device/update_key.pub) is the app's account's to write. A
# pack never changes either, nor the guard: they are the way a pack is
# trusted and the way back. A pack that needs a newer apply says so
# (needs_apply in its manifest), and a puck whose apply is older does not
# take it. Like the guard, it has to be on a puck before the puck leaves.
APPLY_SOURCE="setup/apply.sh"
APPLY_FILE="/usr/local/lib/aura/apply"
APPLY_KEY_SOURCE="aura/device/update_key.pub"
APPLY_KEY_FILE="/usr/local/lib/aura/update_key.pub"
# The oldest apply (APPLY_VERSION of setup/apply.sh) that can run this
# script's --from-pack. ops/pack_update.sh writes it into a pack's manifest
# (needs_apply), and a puck whose apply is older takes the pack's bridge
# first. Raised only when --from-pack needs what an older apply does not give
# it; a commit that raises APPLY_VERSION and not this is a bridge.
APPLY_NEEDED=1
# apply runs the account's part of a pack with runuser, which is /usr/sbin's.
# The app's unit of before 21 December gave it a PATH without /usr/sbin, and
# the apply on a puck then cannot be changed until a pack is proven: on the
# Orin NX the tap of 21 December, 07:03, was put back for it ("runuser:
# command not found"). --from-pack runs before that apply's prepare, in the
# same start, and leaves a link to runuser in /usr/local/bin, which that PATH
# has, so the start that is going finds it.
RUNUSER_FILE="/usr/sbin/runuser"
RUNUSER_LINK="/usr/local/bin/runuser"
# A pack's own apply, guard and key reach a puck all the same, by the tap:
# --from-pack leaves them in STAGED_DIR, root's, beside the pack's checksum,
# and PROMOTE_FILE (setup/promote.sh, run as root before every start and
# every minute while the app runs, by aura-promote.timer) puts them in place
# once that pack is proven, with no restart asked for. Until then
# the ones in place are the way back. PROMOTE_FILE itself is copied by this
# stage in both modes, as the panel's light is.
STAGED_DIR="/usr/local/lib/aura/staged"
# What the install put down that a later install may no longer have: the
# units and the sudo, polkit and udev rules, one path a line, root's. An
# install removes what the list it finds has and its own does not, so a unit
# or a rule a pack drops does not stay on a puck nobody can reach. Nothing of
# the update's way back (/usr/local/lib/aura) is ever in it, nor the app's
# own unit: a pack that is put back installs its own again.
INSTALLED_LIST="/var/lib/aura/installed.list"
PROMOTE_SOURCE="setup/promote.sh"
PROMOTE_FILE="/usr/local/lib/aura/promote"

# The restore page, outside the tree, so a pack that broke the app can still
# show it and install the latest signed pack. Like the guard, it has to be
# on a puck before the puck leaves. A newer one comes by a tap, staged until
# the pack is proven.
START_SOURCE="setup/recovery_start.sh"
START_FILE="/usr/local/lib/aura/start"
RECOVERY_SH_SOURCE="setup/recovery.sh"
RECOVERY_SH_FILE="/usr/local/lib/aura/recovery.sh"
RECOVERY_PY_SOURCE="setup/recovery.py"
RECOVERY_PY_FILE="/usr/local/lib/aura/recovery.py"
RECOVERY_PAGE_SOURCE="setup/recovery_page.py"
RECOVERY_PAGE_FILE="/usr/local/lib/aura/recovery_page.py"
RECOVERY_WATCH_SOURCE="setup/recovery_watch.sh"
RECOVERY_WATCH_FILE="/usr/local/lib/aura/recovery_watch"
RECOVERY_URL_FILE="/usr/local/lib/aura/update_url"
RECOVERY_SCREEN_DIR="/usr/local/lib/aura/screen"
RESTORE_PAGE_SOURCE="aura/screen/RestorePage.qml"

# The panel's light (setup/panel_light.py says what it is and does): header
# pin 7 is made an output once at every start, as root, by
# aura-panel-light.service. It runs as root, so it is copied out of the tree
# as the way back is, to where the app's account cannot write. What it found
# at this start it leaves in PANEL_LIGHT_NOTE, which is what --check reads:
# the kernel's own account of the pin is root's alone to read. A line that is
# let go keeps its level from L4T 36.5 on (PANEL_LIGHT_L4T_REVISION).
PANEL_LIGHT_SOURCE="setup/panel_light.py"
PANEL_LIGHT_FILE="/usr/local/lib/aura/panel_light"
PANEL_LIGHT_UNIT="aura-panel-light.service"
PANEL_LIGHT_NOTE="/run/aura-panel-light"
PANEL_LIGHT_GROUP="gpio"            # whose the header's lines are (jetson-gpio-common's udev rule)
PANEL_LIGHT_L4T_REVISION=5

# Microphone tuning. The XVF3800 forgets its settings when it loses power, so
# xvf3800-tuning.service sends them at every boot (boot/tune_xvf3800.py), using
# Seeed's xvf_host tool. Seeed publishes the tool for the Jetson as files in a
# git repository, not as a package, so they are taken from one fixed commit
# and each is checked. xvf_host looks for its two libraries in its own folder.
XVF_HOST_COMMIT="55ce3cdb0d3dd962ddf0c3d4ae9d79231740dc14"
XVF_HOST_URL="https://raw.githubusercontent.com/respeaker/reSpeaker_XVF3800_USB_4MIC_ARRAY/$XVF_HOST_COMMIT/host_control/jetson"
XVF_HOST_FILES="
    xvf_host:560526ba6495e6be22ea2fe43d8e2fd1cb6a91500238154fad609236ff9fd4e6
    libcommand_map.so:be99d237aae80d1247f3b26a39c2696eb8c6789862f17de833753b2499a875d9
    libdevice_usb.so:da7ab740c8c4435896456e1a903413304231eeee611453069af0712d4be75fe3
"
XVF_HOST_DIR="/opt/xvf_host"
# Sending settings means opening the microphone's USB device, which only root
# may do unless a udev rule says otherwise. The rule gives the device to a
# group the account is in, so the tuning does not run as root. 2886 is Seeed's
# USB vendor number.
MIC_USB_VENDOR="2886"
MIC_GROUP="audio"
MIC_UDEV_FILE="/etc/udev/rules.d/70-ledgerai-xvf3800.rules"
# The app's loudspeaker and its microphone are the board's two USB sound
# cards, and the app opens them itself (ALSA). The desktop's sound server,
# PulseAudio, opens every sound card when it starts and keeps each for five
# seconds; it starts with the login, and again whenever the boot script has
# ended it (boot/start_aura.sh ends whatever holds a sound device). For those
# seconds the app could not open its loudspeaker: on the Orin NX her first
# line at the boot waited for it, and the boot's music was not heard (14
# December). A udev rule marks every USB sound card as not PulseAudio's, which
# is what PULSE_IGNORE is for; ACP_IGNORE says the same to PipeWire. The
# board's own cards (HDMI, the header) stay PulseAudio's; the app uses neither.
USB_SOUND_UDEV_FILE="/etc/udev/rules.d/71-ledgerai-usb-sound.rules"
# Where the kernel lists the sound cards.
ASOUND_DIR="/proc/asound"

# What the app itself runs through sudo, as arguments to systemctl. Powering
# the board off is the voice command "shut down" (aura/aura.py). Starting it
# again is "Restart" on the screen's Shut down page, and the end of a reset
# (aura/dialog/shutdown.py): on a board whose rule was written before that,
# --check says so, the app starts itself again in the board's place, and
# --stage system writes the rule anew.
APP_SYSTEMCTL_COMMANDS="poweroff reboot"

# The Wi-Fi page (aura/device/wifi.py) lists, joins and forgets networks with nmcli.
# The app runs as a systemd unit, which polkit does not treat as someone
# sitting at the board, so NetworkManager refuses it unless this rule says
# otherwise. JetPack 6 is Ubuntu 22.04, whose polkit reads .pkla files.
POLKIT_FILE="/etc/polkit-1/localauthority/50-local.d/50-ledgerai-network.pkla"
POLKIT_ACTIONS="org.freedesktop.NetworkManager.*"
POLKIT_CHECK_ACTION="org.freedesktop.NetworkManager.settings.modify.system"
# The Time zone page (aura/device/zone.py) sets the board's zone with
# `timedatectl set-timezone`, which systemd's timedated refuses the app for
# the same reason. This one action and no other of timedated's: not the
# clock, and not whether the network sets it. It is a second entry of the
# same file, so a board installed before 15 December has the file and not
# the leave: --check asks polkit for the action itself, and --stage system
# writes the file anew. The zones the page lists are tzdata's.
POLKIT_ZONE_ACTION="org.freedesktop.timedate1.set-timezone"

# The display manager's settings. The app's window needs a desktop session,
# so the account has to be logged in at boot or the screen stays on the login
# prompt.
GDM_CONFIG="/etc/gdm3/custom.conf"

# The session the account is logged in to: a black screen and a window manager
# that shows nothing of its own (boot/aura_session.sh), in place of the Ubuntu
# desktop, which would be on the screen before the app's window and whenever
# the app restarts. SESSION_NAME is the name the display manager knows it by.
SESSION_NAME="aura"
SESSION_TEMPLATE="setup/session/aura.desktop.in"
XSESSIONS_DIR="/usr/share/xsessions"
# NVIDIA puts this file in every new account's home. It paints NVIDIA's logo
# over the screen each time a session starts.
SESSION_RC_NAME=".xsessionrc"
SESSION_RC_LOGO="NVIDIA_Login_Logo"

# The kernel's command line is the APPEND line of this file. With these words
# on it the kernel and systemd write nothing on the screen while the board
# boots. The file as it was is kept beside it, with ".before-aura" after its
# name.
BOOT_CONFIG="/boot/extlinux/extlinux.conf"
QUIET_BOOT_WORDS="quiet loglevel=0 systemd.show_status=false vt.global_cursor_default=0"
# And with this word taken off it, neither do the first programs of the start.
# NVIDIA's initial RAM disk loads the disk's modules with "modprobe -v", which
# writes a line for each, and waits for the disk with "mount", which says what
# it does not find yet. They write to the console, not to the kernel's log, so
# the words above do not reach them; and the console is the last one the
# command line names. With the screen's off it, that is the serial port
# (console=ttyTCU0, which stays), where the text is still to be had by cable.
# The login and X take a terminal of their own (tty1, tty2), not the console.
QUIET_BOOT_WITHOUT="console=tty0"
# The disk (NVMe) is told not to save power by itself. On the Orin NX, in four
# starts of fourteen, a read of the disk was done and its interrupt never
# came: the driver found it done when its 30 s ran out ("timeout, completion
# polled" in the kernel's log), and the start stood still that long. Each time
# the disk had been left alone for a second or two before that read, which is
# when a drive goes into a saving state by itself (0 is the longest it may
# take to come out of one: none is used). A guess, to be seen in the starts
# that follow. The link's own saving (ASPM) was off on that board already.
DISK_AWAKE_WORDS="nvme_core.default_ps_max_latency_us=0"
# The command line the running kernel was started with, and what the driver
# writes when it finds a read done that it was never told of.
RUNNING_COMMAND_LINE="/proc/cmdline"
# What the disk's driver says it was given, in the start the board runs from:
# the word reaches it through the initial RAM disk's modprobe, which loads it.
DISK_AWAKE_READ="/sys/module/nvme_core/parameters/default_ps_max_latency_us"
DISK_STALL_WORDS="timeout, completion polled"
# A read the disk leaves unanswered is found after five seconds, where the
# driver waits thirty by itself. Telling the disk not to save power did not
# end the stalls: on 14 December a start of the app took 67 s on the Orin NX
# with two reads left unanswered, thirty seconds each, and she was deaf for
# the first half minute after it. With the wait at five seconds, set by hand,
# a lost answer was found after five to six, in twenty minutes of a reading
# probe, and nothing was worse (Aura UI's trial of that day). It is a setting
# of NVIDIA's own kernel, and it is given twice, because neither way covers
# everything:
#   - the word on the kernel's command line is the driver's from the moment
#     it is loaded, so it holds for the first reads of a start (three of four
#     stalls at a start were asked for seven to eight seconds after the
#     kernel's, before udev runs). It holds from the board's next start;
#   - the udev rule writes the same number to each NVMe disk as udev comes to
#     it, nine seconds into a start, and at once when the install runs: no
#     start of the board is needed for it, and it holds on a board whose
#     command line has lost the word.
DISK_WAIT_S=5
DISK_WAIT_WORDS="nvme_core.io_timeout=$DISK_WAIT_S"
# What the disk's driver says it was given, in the start the board runs from.
DISK_WAIT_READ="/sys/module/nvme_core/parameters/io_timeout"
DISK_WAIT_UDEV_FILE="/etc/udev/rules.d/72-ledgerai-nvme-wait.rules"
# Where the kernel lists the disks; each has its wait in queue/io_timeout, in milliseconds.
BLOCK_DIR="/sys/block"

# The fan. NVIDIA's daemon (nvfancontrol) sets it by a table in
# FAN_CONFIG, and the profile an Orin NX comes with ("quiet") holds the fan at
# 4000 rpm of its 6000 until the board is at 94 C. On 17 December a long
# document was read on the Orin NX for a quarter of an hour (the GPU at 99 %,
# 20 to 25 W): the junction went to 93.1 C and was at 92 C or more for 110 s,
# with the fan at 4050 rpm throughout. The user, at the puck: "fan only at
# 55%, we can go higher or tune it so that it revs up to prevent temps higher
# tham 92 for exmaple?"
#
# So the install adds a profile of its own to that file and makes it the one
# the daemon follows. Each row is MARGIN:PWM:RPM, and the margin is how far
# the board is under FAN_MARGIN_UNDER_C (NVIDIA's "TMARGIN"):
#   - up to FAN_RISES_FROM_C (a margin of 25) the speeds are NVIDIA's own, so
#     at rest and in a conversation the fan turns, and sounds, as it did, and a
#     long read holds it at NVIDIA's 4000 rpm while the board is under 80 C;
#   - from FAN_RISES_FROM_C to FAN_FULL_FROM_C it goes from 4000 rpm to all it
#     has, where NVIDIA's holds 4000.
# The temperature the daemon goes by is not the junction's: it is the mean of
# five places (the processor, the GPU and three of the chip), and under that
# load the junction, the hottest of them, was 3.5 C above the mean (4.3 at the
# most). Full speed from a mean of 86 C is full speed with the junction at
# about 89.5, under the 92 he named.
# Until 20 December it rose from 74 C and was full from 80 C: on that evening's
# long read the fan turned at 5258 to 5605 rpm with the junction at 81 C, and
# the user, at the puck: "fan profile might be too aggressive. very loud".
# Not known: where the board settles under a long read with these rows.
FAN_CONFIG="/etc/nvfancontrol.conf"
FAN_UNIT="nvfancontrol.service"
# The daemon keeps the profile it follows here, across starts of the board,
# and goes by it and not by the file until it is removed; root's to read.
FAN_STATUS="/var/lib/nvfancontrol/status"
FAN_PROFILE_NAME="aura"
FAN_MARGIN_UNDER_C=105
FAN_FULL_RPM=6000
FAN_PROFILE_ROWS="0:255:$FAN_FULL_RPM 19:255:$FAN_FULL_RPM 25:187:4000 31:187:4000 70:0:0 105:0:0"
FAN_FULL_FROM_C=86
FAN_RISES_FROM_C=80
FAN_AS_NVIDIAS_TO_C=$FAN_RISES_FROM_C
# How long the daemon is given to be up, or gone, after it is started with the new file.
FAN_SETTLES_S=3

# Free space needed in the home folder before installing (packages plus models).
MIN_FREE_GB=20

# ============================================================================

# AURA_REPO_DIR and AURA_VENV_DIR
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/boot/paths.sh"

# Where this script's own files are read from (its templates, lists and the
# files it copies out as root), and the tree the units name. They are one
# folder but when setup/apply.sh runs this script as root for a pack
# (--from-pack): then this script is a copy it took out of the signed pack,
# into a folder of root's, and AURA_TREE is the tree, which the app's account
# can write and nothing is read from as root.
SOURCE_DIR="$AURA_REPO_DIR"
AURA_REPO_DIR="${AURA_TREE:-$AURA_REPO_DIR}"
# Whose the app is: the account that runs this script, or the one apply names
# when it runs it as root. HOME is that account's home either way.
ACCOUNT="${AURA_ACCOUNT:-$(id -un)}"
# 1 while apply runs it for a pack (--from-pack): it asks nothing and is root.
FROM_PACK=0
# 1 while --prepare makes the models ready for a tree that may not be in place yet.
PREPARING=0

VENV_PYTHON="$AURA_VENV_DIR/bin/python"
# The models are the tree's, but for --prepare, which makes ready a pack that
# is not in place yet: its models go where the running tree's are, which the
# pack's tree takes over when it is put in place.
MODELS_DIR="${AURA_MODELS_DIR:-$AURA_REPO_DIR/models}"
LOG_FILE="${AURA_INSTALL_LOG:-$HOME/aura-install.log}"
UPDATE_URL_FILE="$AURA_REPO_DIR/data/update_url"

venv_pip() { "$VENV_PYTHON" -m pip "$@"; }

say()  { echo; echo "== $*"; }
note() { echo "   $*"; }
die()  { echo "ERROR: $*" >&2; exit 1; }

usage() {
    sed -n '2,/^[^#]/p' "${BASH_SOURCE[0]}" | sed '/^[^#]/d; s/^# \{0,1\}//' >&2
    exit "${1:-64}"
}

# Every unit the script installs.
unit_names() {
    local pair
    for pair in $UNITS $BOOT_UNITS $TIMED_UNITS; do echo "${pair%%:*}"; done
}

# The units ops/deploy.sh restarts.
app_unit_names() {
    local pair
    for pair in $UNITS; do echo "${pair%%:*}"; done
}

sha256_matches() {
    [ "$(sha256sum "$1" | awk '{print $1}')" = "$2" ]
}

# fetch_verified URL SHA256 TARGET: download a file and keep it only if its
# checksum is right. Does nothing if TARGET is already there and correct.
fetch_verified() {
    local url="$1" sha256="$2" target="$3"
    if [ -f "$target" ] && sha256_matches "$target" "$sha256"; then
        return 0
    fi
    if [ -f "$target.part" ] && sha256_matches "$target.part" "$sha256"; then
        note "Found a complete earlier download."
    else
        # -C - resumes a download that was cut off.
        curl -L --fail --retry 3 -C - -o "$target.part" "$url"
        sha256_matches "$target.part" "$sha256" \
            || die "the file downloaded from $url does not have the expected checksum; delete $target.part and run this stage again"
    fi
    mv "$target.part" "$target"
}

# ----------------------------------------------------------------------------
# Unit files
# ----------------------------------------------------------------------------

# Fill in one unit template and print the result.
render_unit() {
    local template="$1" value
    for value in "$ACCOUNT" "$(id -gn "$ACCOUNT")" "$HOME" "$AURA_REPO_DIR" "$AURA_VENV_DIR" "$GUARD_FILE" "$PANEL_LIGHT_FILE" "$APPLY_FILE" "$PROMOTE_FILE" "$START_FILE" "$RECOVERY_WATCH_FILE"; do
        if printf '%s' "$value" | grep -q '[[:space:]|&\\]'; then
            die "'$value' contains a space, '|', '&' or a backslash, which cannot be written into a unit file"
        fi
    done
    sed -e "s|@AURA_USER@|$ACCOUNT|g" \
        -e "s|@AURA_GROUP@|$(id -gn "$ACCOUNT")|g" \
        -e "s|@AURA_UID@|$(id -u "$ACCOUNT")|g" \
        -e "s|@AURA_HOME@|$HOME|g" \
        -e "s|@AURA_REPO_DIR@|$AURA_REPO_DIR|g" \
        -e "s|@AURA_VENV_DIR@|$AURA_VENV_DIR|g" \
        -e "s|@AURA_GUARD@|$GUARD_FILE|g" \
        -e "s|@AURA_PANEL_LIGHT@|$PANEL_LIGHT_FILE|g" \
        -e "s|@AURA_APPLY@|$APPLY_FILE|g" \
        -e "s|@AURA_PROMOTE@|$PROMOTE_FILE|g" \
        -e "s|@AURA_START@|$START_FILE|g" \
        -e "s|@AURA_RECOVERY_WATCH@|$RECOVERY_WATCH_FILE|g" \
        "$SOURCE_DIR/$template"
}

# Write every filled-in unit file into a folder.
render_units_into() {
    local out="$1" pair name
    mkdir -p "$out"
    for pair in $UNITS $BOOT_UNITS $TIMED_UNITS; do
        name="${pair%%:*}"
        render_unit "${pair#*:}" > "$out/$name"
        if grep -q '@AURA_[A-Z_]*@' "$out/$name"; then
            die "$name still has an unfilled @AURA_...@ placeholder: $(grep -o '@AURA_[A-Z_]*@' "$out/$name" | sort -u | tr '\n' ' ')"
        fi
    done
}

# The units that are enabled: every one that says what starts it. The unit a
# timer runs says nothing, and systemd calls it "static".
enabled_unit_names() {
    local pair
    for pair in $UNITS $BOOT_UNITS $TIMED_UNITS; do
        if grep -q '^\[Install\]' "$SOURCE_DIR/${pair#*:}"; then echo "${pair%%:*}"; fi
    done
}

# Who owns a file, by name (GNU's stat, and the Mac's for the tests).
owner_of() {
    stat -c %U "$1" 2>/dev/null || stat -f %Su "$1" 2>/dev/null
}

# The restore files, each as the tree has it, root's, and able to be run where it is a program.
recovery_is_installed() {
    local pair source dest
    for pair in "$START_SOURCE:$START_FILE" "$RECOVERY_SH_SOURCE:$RECOVERY_SH_FILE" \
                "$RECOVERY_PY_SOURCE:$RECOVERY_PY_FILE" "$RECOVERY_PAGE_SOURCE:$RECOVERY_PAGE_FILE" \
                "$RECOVERY_WATCH_SOURCE:$RECOVERY_WATCH_FILE"; do
        source="${pair%%:*}"
        dest="${pair#*:}"
        [ -f "$dest" ] && cmp -s "$SOURCE_DIR/$source" "$dest" && [ "$(owner_of "$dest")" = "$GUARD_OWNER" ] || return 1
        case "$dest" in
            *.py) ;;
            *) [ -x "$dest" ] || return 1 ;;
        esac
    done
    recovery_screen_is_installed
}

# The look of the restore page: the QML and the kit it is drawn with, outside the tree.
recovery_screen_is_installed() {
    local dest="$RECOVERY_SCREEN_DIR" path
    [ -f "$dest/RestorePage.qml" ] && cmp -s "$SOURCE_DIR/$RESTORE_PAGE_SOURCE" "$dest/RestorePage.qml" \
        && [ "$(owner_of "$dest/RestorePage.qml")" = "$GUARD_OWNER" ] || return 1
    for path in AuraKit LiquidGlass; do
        [ -d "$dest/$path" ] && diff -rq "$SOURCE_DIR/aura/screen/$path" "$dest/$path" >/dev/null || return 1
        [ "$(owner_of "$dest/$path")" = "$GUARD_OWNER" ] || return 1
    done
}

install_recovery_screen() {
    local dest="$RECOVERY_SCREEN_DIR"
    sudo rm -rf "$dest"
    sudo install -d -m 755 -o root -g root "$dest"
    sudo cp -a "$SOURCE_DIR/aura/screen/AuraKit" "$SOURCE_DIR/aura/screen/LiquidGlass" "$dest/"
    sudo install -m 644 -o root -g root "$SOURCE_DIR/$RESTORE_PAGE_SOURCE" "$dest/RestorePage.qml"
    sudo chown -R "$GUARD_OWNER" "$dest"
}

install_recovery() {
    sudo install -D -m 755 -o root -g root "$SOURCE_DIR/$START_SOURCE" "$START_FILE"
    sudo install -D -m 755 -o root -g root "$SOURCE_DIR/$RECOVERY_SH_SOURCE" "$RECOVERY_SH_FILE"
    sudo install -D -m 644 -o root -g root "$SOURCE_DIR/$RECOVERY_PY_SOURCE" "$RECOVERY_PY_FILE"
    sudo install -D -m 644 -o root -g root "$SOURCE_DIR/$RECOVERY_PAGE_SOURCE" "$RECOVERY_PAGE_FILE"
    sudo install -D -m 755 -o root -g root "$SOURCE_DIR/$RECOVERY_WATCH_SOURCE" "$RECOVERY_WATCH_FILE"
    install_recovery_screen
    # The address a restore looks at when the tree's data/ is gone. A file already there is left:
    # a test puck stays on its channel.
    if [ ! -s "$RECOVERY_URL_FILE" ]; then
        if [ -s "$UPDATE_URL_FILE" ]; then
            sudo install -D -m 644 -o root -g root "$UPDATE_URL_FILE" "$RECOVERY_URL_FILE"
        else
            local url_tmp
            url_tmp="$(mktemp)"
            printf '%s\n' "$UPDATE_URL_DEFAULT" > "$url_tmp"
            sudo install -D -m 644 -o root -g root "$url_tmp" "$RECOVERY_URL_FILE"
            rm -f "$url_tmp"
        fi
    fi
    note "Installed the restore page in /usr/local/lib/aura (outside the tree, root's)"
}

# The restore page's address outside the tree follows the tree's: the app writes a new one there when the
# update file moved (aura/device/update.py). Only one https line, with nothing an address cannot have.
follow_the_update_url() {
    local url
    url="$(head -n 1 "$UPDATE_URL_FILE" 2>/dev/null | tr -d '\r' || true)"
    [[ "$url" =~ ^https://[^[:space:]\"\\]+$ ]] || return 0
    [ "$(head -n 1 "$RECOVERY_URL_FILE" 2>/dev/null || true)" = "$url" ] && return 0
    local url_tmp
    url_tmp="$(mktemp)"
    printf '%s\n' "$url" > "$url_tmp"
    sudo install -D -m 644 -o root -g root "$url_tmp" "$RECOVERY_URL_FILE"
    rm -f "$url_tmp"
    note "The restore page looks for updates at $url ($RECOVERY_URL_FILE), as the app does"
}

# True if the update's way back is installed outside the tree, is the tree's own and is its owner's alone to change.
guard_is_installed() {
    [ -f "$GUARD_FILE" ] && [ -x "$GUARD_FILE" ] && cmp -s "$SOURCE_DIR/$GUARD_SOURCE" "$GUARD_FILE" \
        && [ "$(owner_of "$GUARD_FILE")" = "$GUARD_OWNER" ]
}

# The same of what brings what is installed in line with a pack, and its key.
apply_is_installed() {
    [ -f "$APPLY_FILE" ] && [ -x "$APPLY_FILE" ] && cmp -s "$SOURCE_DIR/$APPLY_SOURCE" "$APPLY_FILE" \
        && [ "$(owner_of "$APPLY_FILE")" = "$GUARD_OWNER" ] \
        && [ -f "$APPLY_KEY_FILE" ] && cmp -s "$SOURCE_DIR/$APPLY_KEY_SOURCE" "$APPLY_KEY_FILE" \
        && [ "$(owner_of "$APPLY_KEY_FILE")" = "$GUARD_OWNER" ]
}

# The version an apply file says it is (APPLY_VERSION=N in it), or 0.
apply_version_of() {
    local version
    version="$(sed -n 's/^APPLY_VERSION=\([0-9][0-9]*\)$/\1/p' "$1" 2>/dev/null | head -1)"
    echo "${version:-0}"
}

# True if the pack's copy of one file of the way back waits in STAGED_DIR to be put in place, and is the tree's:
# `is_staged apply setup/apply.sh`.
is_staged() {
    [ -f "$STAGED_DIR/$1" ] && cmp -s "$SOURCE_DIR/$2" "$STAGED_DIR/$1"
}

# The same of what puts a pack's way back in place once the pack is proven.
promote_is_installed() {
    [ -f "$PROMOTE_FILE" ] && [ -x "$PROMOTE_FILE" ] && cmp -s "$SOURCE_DIR/$PROMOTE_SOURCE" "$PROMOTE_FILE" \
        && [ "$(owner_of "$PROMOTE_FILE")" = "$GUARD_OWNER" ]
}

# A pack's apply, guard and key, left in STAGED_DIR for promote, with the pack's checksum (the tree's stamp says it).
# Nothing is staged when the ones in place are the pack's already.
stage_way_back() {
    local pack staging
    pack="$(sed -n 's/^sha256: *//p' "$AURA_REPO_DIR/.deploy_stamp" 2>/dev/null | head -1 | tr -cd '0-9a-f' || true)"
    sudo rm -rf "$STAGED_DIR"
    if cmp -s "$SOURCE_DIR/$GUARD_SOURCE" "$GUARD_FILE" && cmp -s "$SOURCE_DIR/$APPLY_SOURCE" "$APPLY_FILE" \
            && cmp -s "$SOURCE_DIR/$APPLY_KEY_SOURCE" "$APPLY_KEY_FILE" && recovery_is_installed; then
        note "The update's way back ($GUARD_FILE, $APPLY_FILE and its key) is the pack's already"
        return 0
    fi
    if [ -z "$pack" ]; then
        note "The update's way back differs from the pack's, and the tree's stamp names no pack: nothing is staged"
        return 0
    fi
    staging="$(mktemp)"
    echo "$pack" > "$staging"
    sudo install -d -m 755 -o root -g root "$STAGED_DIR"
    sudo install -m 755 -o root -g root "$SOURCE_DIR/$APPLY_SOURCE" "$STAGED_DIR/$(basename "$APPLY_FILE")"
    sudo install -m 755 -o root -g root "$SOURCE_DIR/$GUARD_SOURCE" "$STAGED_DIR/$(basename "$GUARD_FILE")"
    sudo install -m 644 -o root -g root "$SOURCE_DIR/$APPLY_KEY_SOURCE" "$STAGED_DIR/$(basename "$APPLY_KEY_FILE")"
    sudo install -m 755 -o root -g root "$SOURCE_DIR/$START_SOURCE" "$STAGED_DIR/start"
    sudo install -m 755 -o root -g root "$SOURCE_DIR/$RECOVERY_SH_SOURCE" "$STAGED_DIR/recovery.sh"
    sudo install -m 644 -o root -g root "$SOURCE_DIR/$RECOVERY_PY_SOURCE" "$STAGED_DIR/recovery.py"
    sudo install -m 644 -o root -g root "$SOURCE_DIR/$RECOVERY_PAGE_SOURCE" "$STAGED_DIR/recovery_page.py"
    sudo install -m 755 -o root -g root "$SOURCE_DIR/$RECOVERY_WATCH_SOURCE" "$STAGED_DIR/recovery_watch"
    sudo rm -rf "$STAGED_DIR/screen"
    sudo install -d -m 755 -o root -g root "$STAGED_DIR/screen"
    sudo cp -a "$SOURCE_DIR/aura/screen/AuraKit" "$SOURCE_DIR/aura/screen/LiquidGlass" "$STAGED_DIR/screen/"
    sudo install -m 644 -o root -g root "$SOURCE_DIR/$RESTORE_PAGE_SOURCE" "$STAGED_DIR/screen/RestorePage.qml"
    sudo chown -R "$GUARD_OWNER" "$STAGED_DIR/screen"
    sudo install -m 644 -o root -g root "$staging" "$STAGED_DIR/pack"
    rm -f "$staging"
    note "The pack's apply (version $(apply_version_of "$SOURCE_DIR/$APPLY_SOURCE")), guard and key are staged in $STAGED_DIR: $PROMOTE_FILE puts them in place within a minute of the pack being proven (aura-promote.timer), or at the app's next start"
}

# The same of what makes the panel's pin an output.
panel_light_is_installed() {
    [ -f "$PANEL_LIGHT_FILE" ] && [ -x "$PANEL_LIGHT_FILE" ] && cmp -s "$SOURCE_DIR/$PANEL_LIGHT_SOURCE" "$PANEL_LIGHT_FILE" \
        && [ "$(owner_of "$PANEL_LIGHT_FILE")" = "$GUARD_OWNER" ]
}

# One line of PANEL_LIGHT_NOTE: `panel_light_noted drives` prints "yes" or "no", or nothing when there is no note.
panel_light_noted() {
    [ -r "$PANEL_LIGHT_NOTE" ] || return 0
    sed -n "s/^$1=//p" "$PANEL_LIGHT_NOTE" | head -1
}

# The second number of this board's L4T ("5" of R36, REVISION: 5.2), or nothing.
l4t_revision() {
    [ -r "$L4T_RELEASE_FILE" ] || return 0
    sed -n 's/^# R[0-9][0-9]* .*REVISION: \([0-9][0-9]*\).*/\1/p' "$L4T_RELEASE_FILE" | head -1
}

# The sudo rules: ops/deploy.sh --restart restarts the units without a password,
# and the app runs the commands in APP_SYSTEMCTL_COMMANDS.
sudoers_rule() {
    local systemctl commands="" name action
    systemctl="$(command -v systemctl || echo /usr/bin/systemctl)"
    for name in $(app_unit_names); do
        for action in restart stop start; do
            commands="$commands${commands:+, }$systemctl $action $name"
        done
    done
    echo "# Written by setup/install_board.sh. Lets ops/deploy.sh --restart work over SSH."
    echo "$ACCOUNT ALL=(root) NOPASSWD: $commands"
    commands=""
    for action in $APP_SYSTEMCTL_COMMANDS; do
        commands="$commands${commands:+, }$systemctl $action"
    done
    echo "# Lets the app run these itself (see APP_SYSTEMCTL_COMMANDS in setup/install_board.sh)."
    echo "$ACCOUNT ALL=(root) NOPASSWD: $commands"
}

# The polkit rule that lets the app's Wi-Fi page change network settings,
# and its Time zone page set the board's zone.
polkit_rule() {
    echo "# Written by setup/install_board.sh. Lets the app's Wi-Fi page scan and join networks,"
    echo "# and its Time zone page set the board's time zone."
    echo "[LedgerAI Wi-Fi page]"
    echo "Identity=unix-user:$ACCOUNT"
    echo "Action=$POLKIT_ACTIONS"
    echo "ResultAny=yes"
    echo "ResultInactive=yes"
    echo "ResultActive=yes"
    echo
    echo "[LedgerAI Time zone page]"
    echo "Identity=unix-user:$ACCOUNT"
    echo "Action=$POLKIT_ZONE_ACTION"
    echo "ResultAny=yes"
    echo "ResultInactive=yes"
    echo "ResultActive=yes"
}

# The udev rule that lets the tuning unit open the microphone's USB device.
mic_udev_rule() {
    echo "# Written by setup/install_board.sh. Lets the $MIC_GROUP group send settings to the XVF3800"
    echo "# microphone array, so xvf3800-tuning.service does not have to run as root."
    echo "SUBSYSTEM==\"usb\", ENV{DEVTYPE}==\"usb_device\", ATTR{idVendor}==\"$MIC_USB_VENDOR\", GROUP=\"$MIC_GROUP\", MODE=\"0664\""
}

# The udev rule that keeps PulseAudio off the loudspeaker and the microphone.
usb_sound_udev_rule() {
    echo "# Written by setup/install_board.sh. The USB sound cards are the app's loudspeaker and microphone,"
    echo "# which it opens itself: PulseAudio (and PipeWire) leave them alone, so that the loudspeaker is"
    echo "# free when the app starts."
    echo "SUBSYSTEM==\"sound\", KERNEL==\"card*\", SUBSYSTEMS==\"usb\", ENV{PULSE_IGNORE}=\"1\", ENV{ACP_IGNORE}=\"1\""
}

# The udev rule that has every NVMe disk wait DISK_WAIT_S for a read.
disk_wait_udev_rule() {
    echo "# Written by setup/install_board.sh. A read the disk leaves unanswered is found after $DISK_WAIT_S s,"
    echo "# not after the driver's own 30 (\"timeout, completion polled\" in the kernel's log): a start of the"
    echo "# app stood still that long. The kernel's command line says the same for the first seconds of a start."
    echo "ACTION==\"add|change\", SUBSYSTEM==\"block\", KERNEL==\"nvme*\", ENV{DEVTYPE}==\"disk\", ATTR{queue/io_timeout}=\"$((DISK_WAIT_S * 1000))\""
}

# The NVMe disks the kernel has, one name a line ("nvme0n1").
nvme_disks() {
    local wait
    for wait in "$BLOCK_DIR"/nvme*/queue/io_timeout; do
        if [ -r "$wait" ]; then basename "${wait%/queue/io_timeout}"; fi
    done
}

# How long that disk waits for a read now, in milliseconds.
disk_waits_ms() {
    cat "$BLOCK_DIR/$1/queue/io_timeout" 2>/dev/null || true
}

# The rows of the install's fan profile as the daemon's file has them, one a
# line: the margin, the hysteresis (none, as in NVIDIA's own), the PWM, the rpm.
fan_rows() {
    local row
    for row in $FAN_PROFILE_ROWS; do
        echo "$row" | awk -F: '{ print $1, 0, $2, $3 }'
    done
}

# What the fan's file $1 says. `fan_file_says FILE default` prints the profile
# the daemon is told to follow; `rows NAME` that profile's rows, as fan_rows
# writes them; `profiles NAME` how many profiles of that name it has.
fan_file_says() {
    awk -v what="$2" -v name="${3:-}" '
        {
            line = $0
            gsub(/[[:space:]]+/, " ", line); sub(/^ /, "", line); sub(/ $/, "", line)
            count = split(line, word, " ")
        }
        line == "" || line ~ /^#/ { next }
        word[1] == "FAN_PROFILE" && count == 3 && word[3] == "{" { inside = word[2]; if (inside == name) found++; next }
        inside != "" && line == "}" { inside = ""; next }
        inside != "" { if (what == "rows" && inside == name) print line; next }
        word[1] == "FAN_DEFAULT_PROFILE" && what == "default" { print word[2] }
        END { if (what == "profiles") print found + 0 }
    ' "$1"
}

# True if the fan's file ($1, or the board's) has the install's profile, row
# for row, once, and names it as the one to follow.
fan_profile_is_ours() {
    local file="${1:-$FAN_CONFIG}"
    [ -r "$file" ] && [ "$(fan_file_says "$file" default)" = "$FAN_PROFILE_NAME" ] \
        && [ "$(fan_file_says "$file" profiles "$FAN_PROFILE_NAME")" = 1 ] \
        && [ "$(fan_file_says "$file" rows "$FAN_PROFILE_NAME")" = "$(fan_rows)" ]
}

# Why the fan's file $1 is not one the install's profile can be added to;
# nothing if it is. The rows are margins under FAN_MARGIN_UNDER_C for a fan of
# FAN_FULL_RPM, and in a file that counts otherwise they would mean something
# else: NVIDIA has a file for each of its modules.
fan_file_is_not_known() {
    awk -v under="$FAN_MARGIN_UNDER_C" -v full="$FAN_FULL_RPM" '
        {
            line = $0
            gsub(/[[:space:]]+/, " ", line); sub(/^ /, "", line); sub(/ $/, "", line)
            count = split(line, word, " ")
        }
        line == "" || line ~ /^#/ { next }
        word[1] == "<FAN" { fans++ }
        line == "TMARGIN ENABLED" { margins = 1 }
        word[1] == "GROUP_MAX_TEMP" { groups++; if (word[2] == under) counted++ }
        word[1] == "THERMAL_GROUP" { places++ }
        word[1] == "FAN_DEFAULT_PROFILE" { defaults++ }
        count == 4 && word[4] == full { reaches = 1 }
        END {
            if (fans != 1) print "it is for " fans + 0 " fans, not for one"
            else if (!margins) print "its temperatures are not margins (it has no TMARGIN ENABLED)"
            else if (places != 1 || groups != 1 || counted != 1) print "its margins are not counted from " under " C (GROUP_MAX_TEMP, in one THERMAL_GROUP)"
            else if (defaults != 1) print "it does not name one profile to follow (FAN_DEFAULT_PROFILE)"
            else if (!reaches) print "no row of it has the fan at " full " rpm, so it is for another fan"
        }
    ' "$1"
}

# The fan's file $1 with the install's profile in it, and named as the one to
# follow: the profile stands before the list of places the temperature is
# taken at, as NVIDIA's own do, and nothing else of the file is changed. A
# profile of that name that is there already, and the lines an earlier run put
# at the top, are left out, so a second run makes the same file.
fan_file_with_our_profile() {
    echo "# LedgerAI: setup/install_board.sh added the profile \"$FAN_PROFILE_NAME\" and made it the one to follow"
    echo "# LedgerAI: (FAN_DEFAULT_PROFILE): the fan is at full speed from $FAN_FULL_FROM_C C, where NVIDIA's \"quiet\""
    echo "# LedgerAI: holds it at 4000 rpm until 94 C. The rest is NVIDIA's file; $FAN_CONFIG.before-aura is what was here."
    awk -v name="$FAN_PROFILE_NAME" -v rows="$(fan_rows | tr '\n' ';')" '
        /^# LedgerAI: / { next }
        {
            line = $0
            gsub(/[[:space:]]+/, " ", line); sub(/^ /, "", line); sub(/ $/, "", line)
            count = split(line, word, " ")
            match($0, /^[[:space:]]*/)
            indent = substr($0, 1, RLENGTH)
        }
        skipping { if (line == "}") skipping = 0; next }
        word[1] == "FAN_PROFILE" && count == 3 && word[2] == name && word[3] == "{" { skipping = 1; next }
        word[1] == "THERMAL_GROUP" && !added {
            print indent "FAN_PROFILE " name " {"
            print indent "\t#TEMP \tHYST\tPWM\tRPM"
            total = split(rows, row, ";")
            for (i = 1; i <= total; i++) if (row[i] != "") { gsub(/ /, "\t", row[i]); print indent "\t" row[i] }
            print indent "}"
            added = 1
        }
        word[1] == "FAN_DEFAULT_PROFILE" { print indent "FAN_DEFAULT_PROFILE " name; next }
        { print }
    ' "$1"
}

# The USB sound cards that are plugged in, one "NUMBER NAME" a line.
usb_sound_cards() {
    sed -n 's/^ *\([0-9][0-9]*\) \[\([^] ]*\) *\]: USB-Audio .*/\1 \2/p' "$ASOUND_DIR/cards" 2>/dev/null || true
}

# True if udev has that card marked as not PulseAudio's.
card_is_not_pulseaudios() {
    local properties
    # Read whole before it is looked through: grep leaves at its first match, and
    # with pipefail a program that is still writing then would count as failed.
    properties="$(udevadm info --query=property --path="/sys/class/sound/card$1" 2>/dev/null || true)"
    grep -qx "PULSE_IGNORE=1" <<< "$properties"
}

# True if PulseAudio has a USB sound card.
pulseaudio_has_a_usb_card() {
    local cards
    command -v pactl >/dev/null 2>&1 || return 1
    cards="$(pactl list short cards 2>/dev/null || true)"
    grep -q "alsa_card\.usb-" <<< "$cards"
}

# True if sudo lets this account run `systemctl <action>` without a password.
# `sudo -n -l` lists the account's rules and never asks for anything.
sudo_allows_systemctl() {
    local rules
    rules="$(sudo -n -l 2>/dev/null || true)"
    grep -Eq "NOPASSWD:.*systemctl $1(,|[[:space:]]|\$)" <<< "$rules"
}

# True if the display manager logs this account in at boot.
automatic_login_is_on() {
    grep -Eqi '^[[:space:]]*AutomaticLoginEnable[[:space:]]*=[[:space:]]*true' "$GDM_CONFIG" 2>/dev/null \
        && grep -Eq "^[[:space:]]*AutomaticLogin[[:space:]]*=[[:space:]]*$ACCOUNT[[:space:]]*\$" "$GDM_CONFIG" 2>/dev/null
}

# Log this account in at boot. Other lines in the display manager's file,
# including a Wayland setting and its comments, are left as they are.
enable_automatic_login() {
    local account src tmp
    account="$ACCOUNT"
    if automatic_login_is_on; then
        note "$account is already logged in to the desktop at boot"
        return 0
    fi
    src="$(mktemp)"
    tmp="$(mktemp)"
    if [ -f "$GDM_CONFIG" ]; then
        sudo cat "$GDM_CONFIG" > "$src"
    fi
    awk -v account="$account" '
        function write_login() {
            print "AutomaticLoginEnable=true"
            print "AutomaticLogin=" account
        }
        BEGIN { in_daemon = 0; have_daemon = 0 }
        /^\[/ {
            in_daemon = ($0 ~ /^\[daemon\][[:space:]]*$/)
            print
            if (in_daemon) {
                write_login()
                have_daemon = 1
            }
            next
        }
        in_daemon && /^[[:space:]]*AutomaticLogin(Enable)?[[:space:]]*=/ { next }
        { print }
        END {
            if (!have_daemon) {
                if (NR > 0) print ""
                print "[daemon]"
                write_login()
            }
        }
    ' "$src" > "$tmp"
    sudo install -m 644 -o root -g root "$tmp" "$GDM_CONFIG"
    rm -f "$src" "$tmp"
    note "Installed $GDM_CONFIG ($account is logged in to the desktop at the next boot)"
}

# Fill in the session's entry for the display manager and print it.
render_session() {
    local rendered
    rendered="$(render_unit "$SESSION_TEMPLATE")"
    if grep -q '@AURA_[A-Z_]*@' <<< "$rendered"; then
        die "$SESSION_TEMPLATE still has an unfilled @AURA_...@ placeholder"
    fi
    printf '%s\n' "$rendered"
}

# The session the display manager starts for this account; empty means the
# Ubuntu desktop. The accounts service keeps it and answers anyone.
account_session() {
    busctl get-property org.freedesktop.Accounts "/org/freedesktop/Accounts/User$(id -u "$ACCOUNT")" \
        org.freedesktop.Accounts.User Session 2>/dev/null | sed -n 's/^s "\(.*\)"$/\1/p'
}

# True if the account's home has NVIDIA's file that paints its logo.
session_shows_a_logo() {
    grep -q "$SESSION_RC_LOGO" "$HOME/$SESSION_RC_NAME" 2>/dev/null
}

# Have the display manager start Aura's session for this account, and
# nothing paint over it.
install_session() {
    local rendered target user rc
    target="$XSESSIONS_DIR/$SESSION_NAME.desktop"
    rendered="$(mktemp)"
    render_session > "$rendered"
    if cmp -s "$rendered" "$target"; then
        note "Aura's session is already in place: $target"
    else
        sudo install -D -m 644 -o root -g root "$rendered" "$target"
        note "Installed $target"
    fi
    rm -f "$rendered"

    if [ "$(account_session)" = "$SESSION_NAME" ]; then
        note "$ACCOUNT is already logged in to Aura's session"
    else
        user="/org/freedesktop/Accounts/User$(id -u "$ACCOUNT")"
        sudo busctl call org.freedesktop.Accounts "$user" org.freedesktop.Accounts.User SetSession s "$SESSION_NAME"
        sudo busctl call org.freedesktop.Accounts "$user" org.freedesktop.Accounts.User SetXSession s "$SESSION_NAME"
        note "$ACCOUNT is logged in to Aura's session, not the Ubuntu desktop, from the next boot"
    fi

    rc="$HOME/$SESSION_RC_NAME"
    if session_shows_a_logo; then
        mv "$rc" "$rc.before-aura"
        note "Moved $rc to $rc.before-aura (it painted NVIDIA's logo when the session started)"
    fi
}

# True if every kernel command line in the file $1 has every word of $2 and
# none of $3. (A line of /proc/cmdline is one too: it has no APPEND before it.)
command_lines_have() {
    [ -r "$1" ] && awk -v words="$2" -v without="$3" -v every="${4:-}" '
        BEGIN { count = split(words, want, " "); gone = split(without, drop, " "); lines = 0; wrong = 0 }
        every == "" && !/^[[:space:]]*APPEND[[:space:]]/ { next }
        {
            lines++
            line = $0
            gsub(/[[:space:]]+/, " ", line)
            line = " " line " "
            for (i = 1; i <= count; i++) if (index(line, " " want[i] " ") == 0) wrong = 1
            for (i = 1; i <= gone; i++) if (index(line, " " drop[i] " ") != 0) wrong = 1
        }
        END { exit (lines == 0 || wrong) }
    ' "$1"
}

# True if every kernel command line in the boot configuration has every word
# of QUIET_BOOT_WORDS and none of QUIET_BOOT_WITHOUT.
quiet_boot_is_on() {
    command_lines_have "$BOOT_CONFIG" "$QUIET_BOOT_WORDS" "$QUIET_BOOT_WITHOUT"
}

# True if every one has the words of DISK_AWAKE_WORDS.
disk_is_kept_awake() {
    command_lines_have "$BOOT_CONFIG" "$DISK_AWAKE_WORDS" ""
}

# True if every one has the words of DISK_WAIT_WORDS.
disk_wait_is_on_the_line() {
    command_lines_have "$BOOT_CONFIG" "$DISK_WAIT_WORDS" ""
}

# True if the kernel that is running was started with the words $1 and
# without the words $2; also true where that cannot be read.
running_kernel_has() {
    [ ! -r "$RUNNING_COMMAND_LINE" ] || command_lines_have "$RUNNING_COMMAND_LINE" "$1" "$2" every
}

# How many reads of the disk the driver found done without having been told,
# in the start the board is running from; nothing if the kernel's log cannot
# be read.
disk_stalls_this_start() {
    command -v journalctl >/dev/null 2>&1 || return 0
    journalctl -k -b --no-pager 2>/dev/null | grep -c -F "$DISK_STALL_WORDS" || true
}

# Add the words of $1 that are missing to every kernel command line of the
# boot configuration, and take the words of $2 off it. Nothing else in the
# file is changed, and the new file takes the old one's place in one step, so
# the board is never without one. The file as it was before this script first
# changed it is kept.
change_command_lines() {
    local tmp kept="$BOOT_CONFIG.before-aura"
    grep -Eq '^[[:space:]]*APPEND[[:space:]]' "$BOOT_CONFIG" \
        || die "$BOOT_CONFIG has no APPEND line to change ('$1' on it, '$2' off it); nothing was changed"
    tmp="$(mktemp)"
    awk -v words="$1" -v without="$2" '
        BEGIN { count = split(words, want, " "); gone = split(without, drop, " ") }
        /^[[:space:]]*APPEND[[:space:]]/ {
            sub(/[[:space:]]+$/, "")
            # A word that is to go is taken out wherever it stands as a word of its own. The line is then
            # written with one blank between its words; a line that has none of them is left as it is.
            line = $0
            gsub(/[[:space:]]+/, " ", line)
            line = line " "
            has = 0
            for (i = 1; i <= gone; i++) if (index(line, " " drop[i] " ") != 0) has = 1
            if (has) {
                match($0, /^[[:space:]]*/)
                kept = substr($0, 1, RLENGTH)
                parts = split(substr($0, RLENGTH + 1), part, /[[:space:]]+/)
                for (j = 1; j <= parts; j++) {
                    goes = 0
                    for (i = 1; i <= gone; i++) if (part[j] == drop[i]) goes = 1
                    if (!goes) kept = kept (j > 1 ? " " : "") part[j]
                }
                $0 = kept
            }
            line = $0
            gsub(/[[:space:]]+/, " ", line)
            line = line " "
            for (i = 1; i <= count; i++) if (index(line, " " want[i] " ") == 0) $0 = $0 " " want[i]
        }
        { print }
    ' "$BOOT_CONFIG" > "$tmp"
    if [ ! -e "$kept" ]; then
        sudo cp -p "$BOOT_CONFIG" "$kept"
    fi
    sudo install -m 644 -o root -g root "$tmp" "$BOOT_CONFIG.new"
    sudo mv "$BOOT_CONFIG.new" "$BOOT_CONFIG"
    rm -f "$tmp"
}

# Nothing is written on the screen while the board boots: the words of
# QUIET_BOOT_WORDS on the kernel's command line, and QUIET_BOOT_WITHOUT off it.
enable_quiet_boot() {
    if [ ! -f "$BOOT_CONFIG" ]; then
        note "There is no $BOOT_CONFIG, so what is written on the screen at boot stays"
        return 0
    fi
    if quiet_boot_is_on; then
        note "Nothing is written on the screen at boot already"
        return 0
    fi
    change_command_lines "$QUIET_BOOT_WORDS" "$QUIET_BOOT_WITHOUT"
    note "The kernel's command line in $BOOT_CONFIG has '$QUIET_BOOT_WORDS' and no '$QUIET_BOOT_WITHOUT' (the file as it was: $BOOT_CONFIG.before-aura). From the board's next start"
}

# The disk does not save power by itself: DISK_AWAKE_WORDS on the kernel's
# command line.
keep_the_disk_awake() {
    if [ ! -f "$BOOT_CONFIG" ]; then
        note "There is no $BOOT_CONFIG, so the disk saves power as it did"
        return 0
    fi
    if disk_is_kept_awake; then
        note "The disk is told not to save power by itself already"
        return 0
    fi
    change_command_lines "$DISK_AWAKE_WORDS" ""
    note "The kernel's command line in $BOOT_CONFIG has '$DISK_AWAKE_WORDS' (the file as it was: $BOOT_CONFIG.before-aura). From the board's next start"
}

# ----------------------------------------------------------------------------
# Preflight
# ----------------------------------------------------------------------------

l4t_major() {
    [ -r "$L4T_RELEASE_FILE" ] || return 0
    sed -n 's/^# R\([0-9][0-9]*\) .*/\1/p' "$L4T_RELEASE_FILE" | head -1
}

python_version() {
    "$SYSTEM_PYTHON" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true
}

free_gb() {
    df -Pk "$HOME" 2>/dev/null | awk 'NR==2 { printf "%d", $4 / 1024 / 1024 }'
}

# How many processor cores the kernel's list in file $1 names ("0-3,6" is 5).
# Prints nothing when there is no such file.
cores_in() {
    [ -r "$1" ] || return 0
    awk -F, 'NR == 1 { n = 0
                       for (i = 1; i <= NF; i++) { last = split($i, range, "-"); n += range[last] - range[1] + 1 }
                       print n }' "$1"
}

# The power mode the board is in ("15W"), or nothing when it cannot be asked.
power_mode() {
    command -v nvpmodel >/dev/null 2>&1 || return 0
    nvpmodel -q 2>/dev/null | sed -n 's/^NV Power Mode: *//p' | head -1
}

# True when the kernel lists cores and some of them are off.
cores_are_off() {
    local present on
    present="$(cores_in "$CPU_DIR/present")"
    on="$(cores_in "$CPU_DIR/online")"
    [ -n "$present" ] && [ -n "$on" ] && [ "$on" -lt "$present" ]
}

# The nvpmodel number of a mode that has every core on. MAXN, then MAXN_SUPER,
# then 0 (MAXN on an Orin NX as it is numbered).
power_mode_with_all_cores() {
    local line id
    if [ -r "$POWER_MODES_FILE" ]; then
        while IFS= read -r line; do
            case "$line" in
                *POWER_MODEL*NAME=MAXN_SUPER*|*POWER_MODEL*NAME=\"MAXN_SUPER\"*) ;;
                *POWER_MODEL*NAME=MAXN*|*POWER_MODEL*NAME=\"MAXN\"*)
                    id="$(printf '%s\n' "$line" | sed -n 's/.*ID=\([0-9][0-9]*\).*/\1/p')"
                    [ -n "$id" ] && { echo "$id"; return 0; }
                    ;;
            esac
        done < "$POWER_MODES_FILE"
        while IFS= read -r line; do
            case "$line" in
                *POWER_MODEL*NAME=MAXN_SUPER*|*POWER_MODEL*NAME=\"MAXN_SUPER\"*)
                    id="$(printf '%s\n' "$line" | sed -n 's/.*ID=\([0-9][0-9]*\).*/\1/p')"
                    [ -n "$id" ] && { echo "$id"; return 0; }
                    ;;
            esac
        done < "$POWER_MODES_FILE"
    fi
    echo 0
}

# Write the resume unit, the state, and a sudo rule that lasts until the
# install has finished. The next start of the board runs the install again.
arm_install_resume() {
    local unit rule
    sudo mkdir -p "$(dirname "$INSTALL_RESUME_STATE")" "$(dirname "$INSTALL_RESUME_FILE")"
    printf 'account=%s\nhome=%s\nrepo=%s\n' "$ACCOUNT" "$HOME" "$AURA_REPO_DIR" \
        | sudo tee "$INSTALL_RESUME_STATE" >/dev/null
    sudo chmod 644 "$INSTALL_RESUME_STATE"
    sudo install -D -m 755 -o root -g root "$SOURCE_DIR/$INSTALL_RESUME_SOURCE" "$INSTALL_RESUME_FILE"
    unit="$(mktemp)"
    cat > "$unit" <<EOF
[Unit]
Description=Continue Aura's install after the power-mode start
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=$INSTALL_RESUME_FILE
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
    sudo install -m 644 -o root -g root "$unit" "$SYSTEMD_DIR/$INSTALL_RESUME_UNIT"
    rm -f "$unit"
    rule="$(mktemp)"
    printf '%s ALL=(root) NOPASSWD:ALL\n' "$ACCOUNT" > "$rule"
    sudo visudo -cf "$rule" >/dev/null || { rm -f "$rule"; die "the resume sudo rule did not pass visudo's check"; }
    sudo install -m 440 -o root -g root "$rule" "$INSTALL_RESUME_SUDOERS"
    rm -f "$rule"
    sudo systemctl daemon-reload
    sudo systemctl enable "$INSTALL_RESUME_UNIT"
    note "After the next start, $INSTALL_RESUME_UNIT continues this install."
}

# Take the resume unit and its sudo rule away. Called when a full install
# has passed the check, and harmless when they were never put there.
clear_install_resume() {
    if [ ! -e "$SYSTEMD_DIR/$INSTALL_RESUME_UNIT" ] && [ ! -e "$INSTALL_RESUME_SUDOERS" ] \
            && [ ! -e "$INSTALL_RESUME_STATE" ]; then
        return 0
    fi
    sudo systemctl disable "$INSTALL_RESUME_UNIT" 2>/dev/null || true
    sudo rm -f "$SYSTEMD_DIR/$INSTALL_RESUME_UNIT" "$INSTALL_RESUME_FILE" \
        "$INSTALL_RESUME_STATE" "$INSTALL_RESUME_SUDOERS"
    sudo systemctl daemon-reload
}

# Set a power mode that has every core on, and start the board again. The
# script does not return: the reboot ends it, and the resume unit continues.
set_power_mode_and_reboot() {
    local mode
    command -v nvpmodel >/dev/null 2>&1 || die "nvpmodel is not on this board, so the power mode cannot be set"
    mode="$(power_mode_with_all_cores)"
    say "Power mode: every processor core has to be on (the wake word's engine damages memory otherwise)"
    note "Setting nvpmodel -m $mode. The cores come on at the next start."
    sudo nvpmodel -m "$mode" </dev/null || die "nvpmodel -m $mode failed"
    arm_install_resume
    note "The board starts again now. After that the install continues by itself."
    sudo reboot
    exit 0
}

# If data/update_url is not there, point this puck at the release channel.
# A file that is already there is left: that is how a test puck stays on test.
write_update_url_if_missing() {
    mkdir -p "$(dirname "$UPDATE_URL_FILE")"
    if [ -s "$UPDATE_URL_FILE" ]; then
        note "This puck looks for updates at $(tr -d '\n' < "$UPDATE_URL_FILE")"
    else
        printf '%s\n' "$UPDATE_URL_DEFAULT" > "$UPDATE_URL_FILE"
        note "This puck looks for updates at $UPDATE_URL_DEFAULT (data/update_url)"
    fi
}

# Print one line per problem that makes this machine unsuitable. Prints nothing when all is well.
preflight_problems() {
    if [ "$FROM_PACK" = 1 ]; then
        [ "$(id -u)" -eq 0 ] || echo "--from-pack is root's (setup/apply.sh runs it)"
        [ "$(id -u "$ACCOUNT" 2>/dev/null || echo 0)" -ne 0 ] || echo "--from-pack is run for the app's account (AURA_ACCOUNT), and '$ACCOUNT' is not one"
    else
        [ "$(id -u)" -ne 0 ] || echo "running as root; run it as the account the app will run under"
    fi
    [ "$(uname -m)" = aarch64 ] || echo "this machine is $(uname -m), not a Jetson (aarch64)"
    local l4t py free
    l4t="$(l4t_major)"
    if [ -z "$l4t" ]; then
        echo "$L4T_RELEASE_FILE not found, so this is not a Jetson with JetPack installed"
    elif [ "$l4t" != "$SUPPORTED_L4T_MAJOR" ]; then
        echo "JetPack with L4T R$l4t found; this script is written for L4T R$SUPPORTED_L4T_MAJOR (JetPack 6) and its package versions will not fit"
    elif [ ! -d "$CUDA_DIR" ]; then
        echo "CUDA not found at $CUDA_DIR; either the JetPack components are not installed (sudo apt install nvidia-jetpack) or this is JetPack 6.0, which has an older CUDA"
    fi
    py="$(python_version)"
    [ "$py" = "$SUPPORTED_PYTHON" ] || echo "python3 is ${py:-not installed}; the Jetson packages need Python $SUPPORTED_PYTHON"
    free="$(free_gb)"
    [ "${free:-0}" -ge "$MIN_FREE_GB" ] || [ "$FROM_PACK" = 1 ] || echo "only ${free:-0} GB free in $HOME; at least $MIN_FREE_GB GB is needed"
    local present on mode
    present="$(cores_in "$CPU_DIR/present")"
    on="$(cores_in "$CPU_DIR/online")"
    if [ -n "$present" ] && [ -n "$on" ] && [ "$on" -lt "$present" ]; then
        mode="$(power_mode)"
        echo "$((present - on)) of the $present processor cores are switched off${mode:+ (power mode $mode)}, and the wake word's engine damages the memory of whatever loads it then; choose a power mode that has every core on (sudo nvpmodel -m NUMBER; $POWER_MODES_FILE lists the modes)"
    fi
}

require_preflight() {
    local problems
    problems="$(preflight_problems)"
    if [ -n "$problems" ]; then
        echo "This machine cannot be set up by this script:" >&2
        echo "$problems" | sed 's/^/  - /' >&2
        echo "Nothing was changed." >&2
        exit 1
    fi
}

# ----------------------------------------------------------------------------
# Stage: system
# ----------------------------------------------------------------------------

whisper_library() { echo "$NATIVE_LIB_DIR/libctranslate2.so.$CTRANSLATE2_VERSION"; }

# Put libctranslate2.so where the system's loader finds it. Only that one
# file is taken from the tarball.
install_whisper_library() {
    local library work
    library="$(whisper_library)"
    if [ -f "$library" ]; then
        note "Whisper's GPU library already in place: $library"
        return 0
    fi
    work="$(mktemp -d)"
    note "Downloading Whisper's GPU library"
    fetch_verified "$CTRANSLATE2_LIB_URL" "$CTRANSLATE2_LIB_SHA256" "$work/ctranslate2.tar.gz"
    tar -xzf "$work/ctranslate2.tar.gz" -C "$work"
    [ -f "$work/lib/$(basename "$library")" ] || die "the tarball from $CTRANSLATE2_LIB_URL has no lib/$(basename "$library")"
    sudo install -m 644 -o root -g root "$work/lib/$(basename "$library")" "$library"
    sudo ldconfig
    rm -rf "$work"
    note "Installed $library"
}

webp_library() { echo "$NATIVE_LIB_DIR/$WEBP_LIB_FILE"; }

# Put Ubuntu 20.04's libwebp.so.6 where the system's loader finds it, for the
# sign-in browser (WEBP_LIB_URL says why). Only the library is taken from the
# package; dpkg is not told of it.
install_webp_library() {
    local library work found
    library="$(webp_library)"
    if [ -f "$library" ] && [ -L "$NATIVE_LIB_DIR/$WEBP_LIB_LINK" ]; then
        note "The sign-in browser's libwebp.so.6 already in place: $library"
        return 0
    fi
    work="$(mktemp -d)"
    note "Downloading libwebp.so.6 (the sign-in browser's)"
    fetch_verified "$WEBP_LIB_URL" "$WEBP_LIB_SHA256" "$work/libwebp6.deb"
    dpkg-deb -x "$work/libwebp6.deb" "$work/unpacked"
    found="$(find "$work/unpacked" -type f -name "$WEBP_LIB_FILE" | head -n 1)"
    [ -n "$found" ] || die "the package from $WEBP_LIB_URL has no $WEBP_LIB_FILE"
    sudo install -m 644 -o root -g root "$found" "$library"
    sudo ln -sfn "$WEBP_LIB_FILE" "$NATIVE_LIB_DIR/$WEBP_LIB_LINK"
    sudo ldconfig
    rm -rf "$work"
    note "Installed $library"
}

# Put Seeed's xvf_host and its libraries in XVF_HOST_DIR, and install the udev
# rule that lets the account use it.
install_mic_tool() {
    local pair name sha256 mode work rule
    work="$(mktemp -d)"
    for pair in $XVF_HOST_FILES; do
        name="${pair%%:*}"
        sha256="${pair#*:}"
        if [ -f "$XVF_HOST_DIR/$name" ] && sha256_matches "$XVF_HOST_DIR/$name" "$sha256"; then
            continue
        fi
        note "Downloading $name (microphone tuning tool)"
        fetch_verified "$XVF_HOST_URL/$name" "$sha256" "$work/$name"
        mode=644
        if [ "$name" = xvf_host ]; then mode=755; fi
        sudo install -D -m "$mode" -o root -g root "$work/$name" "$XVF_HOST_DIR/$name"
        note "Installed $XVF_HOST_DIR/$name"
    done
    rm -rf "$work"

    rule="$(mktemp)"
    mic_udev_rule > "$rule"
    sudo install -D -m 644 -o root -g root "$rule" "$MIC_UDEV_FILE"
    rm -f "$rule"
    # Apply the rule to a microphone that is already plugged in.
    sudo udevadm control --reload-rules
    sudo udevadm trigger --subsystem-match=usb --attr-match="idVendor=$MIC_USB_VENDOR"
    note "Installed $MIC_UDEV_FILE (the $MIC_GROUP group may send settings to the microphone)"
}

# The disk's driver waits DISK_WAIT_S for a read from the moment it is loaded:
# DISK_WAIT_WORDS on the kernel's command line.
shorten_the_disks_wait_from_the_start() {
    if [ ! -f "$BOOT_CONFIG" ]; then
        note "There is no $BOOT_CONFIG, so in the first seconds of a start the disk's driver waits as long as it did"
        return 0
    fi
    if disk_wait_is_on_the_line; then
        note "The disk's driver is told to wait $DISK_WAIT_S s for a read already"
        return 0
    fi
    change_command_lines "$DISK_WAIT_WORDS" ""
    note "The kernel's command line in $BOOT_CONFIG has '$DISK_WAIT_WORDS' (the file as it was: $BOOT_CONFIG.before-aura). From the board's next start"
}

# The udev rule, and the disks that are there told at once: no start of the board is needed for it.
install_disk_wait_rule() {
    local rule disk
    rule="$(mktemp)"
    disk_wait_udev_rule > "$rule"
    sudo install -D -m 644 -o root -g root "$rule" "$DISK_WAIT_UDEV_FILE"
    rm -f "$rule"
    sudo udevadm control --reload-rules
    sudo udevadm trigger --subsystem-match=block --sysname-match='nvme*' --action=change
    sudo udevadm settle --timeout=10 || true
    note "Installed $DISK_WAIT_UDEV_FILE (a read the disk leaves unanswered is found after $DISK_WAIT_S s)"
    for disk in $(nvme_disks); do
        note "The disk $disk now waits $(disk_waits_ms "$disk") ms for a read"
    done
}

# The fan's daemon, started anew with the file that is there. It keeps the
# profile it follows in FAN_STATUS, across starts of the board, and goes by
# that and not by the file until it is removed (which is NVIDIA's own way of
# changing the profile). True if the daemon is then up and stays up: one that
# ends is started again by systemd, so it is looked at twice; and one that
# ended too often for systemd to start again is started all the same.
start_the_fans_daemon_anew() {
    local first
    sudo systemctl stop "$FAN_UNIT" || true
    sudo systemctl reset-failed "$FAN_UNIT" 2>/dev/null || true
    sudo rm -f "$FAN_STATUS"
    sudo systemctl start "$FAN_UNIT" || return 1
    sleep "$FAN_SETTLES_S"
    first="$(systemctl show "$FAN_UNIT" -p MainPID --value 2>/dev/null || true)"
    sleep "$FAN_SETTLES_S"
    systemctl is-active --quiet "$FAN_UNIT" && [ -n "$first" ] && [ "$first" != 0 ] \
        && [ "$(systemctl show "$FAN_UNIT" -p MainPID --value 2>/dev/null || true)" = "$first" ]
}

# The fan follows the install's profile (FAN_PROFILE_ROWS, above): it is put
# into the file NVIDIA's daemon goes by, and the daemon is started anew with
# it, at once and for every start of the board after. On a board as it is
# flashed that file is a link to NVIDIA's own for the module, which belongs to
# NVIDIA's package and is not touched: the link is kept beside (.before-aura),
# and a file of the same content with the profile in it takes its place. If
# the daemon does not stay up with it, what was there is put back.
set_the_fans_profile() {
    local why new follows
    if [ ! -r "$FAN_CONFIG" ]; then
        note "There is no $FAN_CONFIG, so the fan is NOT given the profile '$FAN_PROFILE_NAME': it does what it did"
        return 0
    fi
    if fan_profile_is_ours; then
        note "The fan's profile is '$FAN_PROFILE_NAME' already (full speed from $FAN_FULL_FROM_C C)"
        return 0
    fi
    why="$(fan_file_is_not_known "$FAN_CONFIG")"
    [ -z "$why" ] || die "$FAN_CONFIG is not a file the fan's profile can be added to: $why; nothing was changed"
    new="$(mktemp)"
    fan_file_with_our_profile "$FAN_CONFIG" > "$new"
    if ! fan_profile_is_ours "$new"; then
        rm -f "$new"
        die "the profile '$FAN_PROFILE_NAME' could not be put into a copy of $FAN_CONFIG; nothing was changed"
    fi
    if [ ! -e "$FAN_CONFIG.before-aura" ] && [ ! -L "$FAN_CONFIG.before-aura" ]; then
        sudo cp -pP "$FAN_CONFIG" "$FAN_CONFIG.before-aura"
    fi
    sudo cp -pP "$FAN_CONFIG" "$FAN_CONFIG.was"
    sudo install -m 644 -o root -g root "$new" "$FAN_CONFIG.new"
    sudo mv "$FAN_CONFIG.new" "$FAN_CONFIG"
    rm -f "$new"
    if ! start_the_fans_daemon_anew; then
        sudo mv "$FAN_CONFIG.was" "$FAN_CONFIG"
        start_the_fans_daemon_anew || true
        die "$FAN_UNIT did not stay up with the profile '$FAN_PROFILE_NAME' in $FAN_CONFIG, so the file is as it was again and the fan does what it did; journalctl -u $FAN_UNIT says why"
    fi
    sudo rm -f "$FAN_CONFIG.was"
    note "$FAN_CONFIG has the profile '$FAN_PROFILE_NAME', and $FAN_UNIT was started anew with it: the fan is at full speed from $FAN_FULL_FROM_C C (what was there: $FAN_CONFIG.before-aura)"
    follows="$(sudo nvfancontrol -q 2>&1 || true)"
    if grep -q "FAN_PROFILE:$FAN_PROFILE_NAME\$" <<< "$follows"; then
        note "It says it follows it: $(grep 'FAN_PROFILE:' <<< "$follows" | tr '\n' ' ')"
    else
        note "NOT CONFIRMED: asked which profile it follows (sudo nvfancontrol -q), it said: ${follows:-nothing}"
    fi
}

# Install the udev rule that keeps PulseAudio off the USB sound cards, and
# apply it to the cards that are plugged in. PulseAudio keeps a card it has
# already taken until it is next started, and takes none it finds marked. It
# is not started again here: it holds a card it has for a few seconds after
# it starts and not after, and the next time it starts it finds them marked.
install_usb_sound_rule() {
    local rule
    rule="$(mktemp)"
    usb_sound_udev_rule > "$rule"
    sudo install -D -m 644 -o root -g root "$rule" "$USB_SOUND_UDEV_FILE"
    rm -f "$rule"
    sudo udevadm control --reload-rules
    sudo udevadm trigger --subsystem-match=sound --action=change
    note "Installed $USB_SOUND_UDEV_FILE (PulseAudio leaves the loudspeaker and the microphone alone from its next start)"
}

# Put the voice's program and its model in models/$VOICE_DIR_NAME. Needs no
# sudo: the program runs from there as the app's account.
install_voice() {
    local dir="$MODELS_DIR/$VOICE_DIR_NAME" platform archive_sha256 program_sha256 archive work
    IFS=: read -r platform archive_sha256 program_sha256 <<< "$VOICE_PROGRAM_BUILD"
    mkdir -p "$dir"

    if [ -x "$dir/$VOICE_PROGRAM_FILE" ] && sha256_matches "$dir/$VOICE_PROGRAM_FILE" "$program_sha256"; then
        note "The voice's program is already in place: $dir/$VOICE_PROGRAM_FILE"
    else
        archive="$VOICE_PROGRAM_ARCHIVE-$platform"
        note "The voice's program: $archive"
        work="$(mktemp -d)"
        fetch_verified "$VOICE_PROGRAM_RELEASE/$archive.tar.gz" "$archive_sha256" "$work/$archive.tar.gz"
        tar -xzf "$work/$archive.tar.gz" -C "$work"
        sha256_matches "$work/$archive/$VOICE_PROGRAM_FILE" "$program_sha256" \
            || die "the program in $archive.tar.gz does not have the expected checksum"
        # Its licence stays beside it.
        cp "$work/$archive/LICENSE" "$dir/LICENSE"
        cp "$work/$archive/$VOICE_PROGRAM_FILE" "$dir/$VOICE_PROGRAM_FILE.part"
        chmod 755 "$dir/$VOICE_PROGRAM_FILE.part"
        mv "$dir/$VOICE_PROGRAM_FILE.part" "$dir/$VOICE_PROGRAM_FILE"
        rm -rf "$work"
    fi

    note "The voice's model: $VOICE_MODEL_FILE and $VOICE_TOKENIZER_FILE"
    fetch_verified "$VOICE_MODEL_URL" "$VOICE_MODEL_SHA256" "$dir/$VOICE_MODEL_FILE"
    fetch_verified "$VOICE_TOKENIZER_URL" "$VOICE_TOKENIZER_SHA256" "$dir/$VOICE_TOKENIZER_FILE"
}

package_version() { dpkg-query -W -f='${Version}' "$1" 2>/dev/null || true; }

# True if a pack may not upgrade this package: it is the board's own.
never_upgraded() {
    local pattern
    for pattern in $APT_NEVER_UPGRADED; do
        # shellcheck disable=SC2254
        case "$1" in $pattern) return 0 ;; esac
    done
    return 1
}

# The names of APT_UPGRADES that are installed and to be upgraded now, one line. Says why one is not.
upgrades_asked() {
    local entry name want have asked=""
    set -f
    for entry in $APT_UPGRADES; do
        name="${entry%%>=*}"
        want=""
        [ "$name" = "$entry" ] || want="${entry#*>=}"
        if never_upgraded "$name"; then
            note "$name is not upgraded by a pack: it is the board's own, and a puck that does not start cannot be reached" >&2
            continue
        fi
        have="$(package_version "$name")"
        if [ -z "$have" ]; then
            note "$name is to be upgraded and is not installed: nothing is done" >&2
            continue
        fi
        if [ -n "$want" ] && dpkg --compare-versions "$have" ge "$want"; then
            continue
        fi
        asked="$asked $name"
    done
    set +f
    echo "${asked# }"
}

stage_system() {
    say "Stage system: packages, Whisper's GPU library, the sign-in browser's libwebp, the microphone's tuning tool, groups, the sudo, polkit and udev rules, automatic login to Aura's session, a boot without text, and the fan's profile (asks for the sudo password)"
    local packages="$APT_PACKAGES" package
    if [ "$FROM_PACK" = 1 ]; then
        # For a pack, only what is not there: a start of the app with the network down is not failed for nothing.
        packages=""
        for package in $APT_PACKAGES; do
            dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q "install ok installed" || packages="$packages $package"
        done
    fi
    local upgrades
    upgrades="$(upgrades_asked)"
    if [ -n "${packages// /}" ]; then
        sudo apt-get update
        # shellcheck disable=SC2086
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y $packages
    else
        note "Every system package is in place"
        if [ -n "$upgrades" ] && ! sudo apt-get update; then
            note "The lists of packages could not be read: what is to be upgraded waits for the next pack"
            upgrades=""
        fi
    fi
    if [ -n "$upgrades" ]; then
        # shellcheck disable=SC2086
        if sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --only-upgrade \
                -o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef $upgrades; then
            note "Upgraded, as the pack asks:$(for package in $upgrades; do printf ' %s %s' "$package" "$(package_version "$package")"; done)"
        else
            note "Could not upgrade$(printf ' %s' $upgrades): the next pack that asks tries again"
        fi
    fi

    install_runuser_link
    install_whisper_library
    install_webp_library
    install_mic_tool
    install_usb_sound_rule

    local group added=""
    for group in $ACCOUNT_GROUPS; do
        if getent group "$group" >/dev/null && ! id -nG "$ACCOUNT" | tr ' ' '\n' | grep -qx "$group"; then
            sudo usermod -aG "$group" "$ACCOUNT"
            added="$added $group"
        fi
    done
    if [ -n "$added" ]; then
        note "Added $ACCOUNT to:$added. This takes effect at the next login or reboot."
    fi

    # A sudoers file with a mistake in it can lock sudo, so it is checked before it is installed.
    local rule
    rule="$(mktemp)"
    sudoers_rule > "$rule"
    sudo visudo -cf "$rule" >/dev/null || { rm -f "$rule"; die "the sudo rule did not pass visudo's check; nothing was installed"; }
    sudo install -m 440 -o root -g root "$rule" "$SUDOERS_FILE"
    rm -f "$rule"
    note "Installed $SUDOERS_FILE:"
    sudo cat "$SUDOERS_FILE" | sed 's/^/     /'

    rule="$(mktemp)"
    polkit_rule > "$rule"
    sudo install -D -m 644 -o root -g root "$rule" "$POLKIT_FILE"
    rm -f "$rule"
    note "Installed $POLKIT_FILE (the Wi-Fi page may change network settings, and the Time zone page the board's zone)"

    enable_automatic_login
    install_session
    enable_quiet_boot
    keep_the_disk_awake
    shorten_the_disks_wait_from_the_start
    install_disk_wait_rule
    set_the_fans_profile
}

# ----------------------------------------------------------------------------
# Stage: python
# ----------------------------------------------------------------------------

# The LLM engine with CUDA: the wheel that was built here before, or one built now
# (LLM_ENGINE_PACKAGE, above). $1 is the file of versions every install is held to.
install_llm_engine() {
    local constraints="$1" version="${LLM_ENGINE_PACKAGE##*==}" wheel building
    wheel=""
    if [ -d "$LLM_ENGINE_WHEELS_DIR" ]; then
        wheel="$(find "$LLM_ENGINE_WHEELS_DIR" -maxdepth 1 -name "llama_cpp_python-$version-*.whl" | head -n 1)"
    fi
    if [ -n "$wheel" ]; then
        say "The LLM engine, $LLM_ENGINE_PACKAGE with CUDA, as it was built here before: $wheel"
    else
        say "The LLM engine, $LLM_ENGINE_PACKAGE, is built here with CUDA: about twenty minutes on an Orin NX"
        [ -x "$CUDA_DIR/bin/nvcc" ] || die "CUDA's compiler is not at $CUDA_DIR/bin/nvcc; it comes with the JetPack components"
        mkdir -p "$LLM_ENGINE_WHEELS_DIR"
        building="$(mktemp -d)"
        # Built aside and then put in place, so that a build that was cut off leaves no wheel.
        CMAKE_ARGS="$LLM_ENGINE_CMAKE_ARGS" PATH="$CUDA_DIR/bin:$PATH" \
            venv_pip wheel --no-deps --no-binary llama-cpp-python --wheel-dir "$building" "$LLM_ENGINE_PACKAGE"
        wheel="$(find "$building" -maxdepth 1 -name "llama_cpp_python-$version-*.whl" | head -n 1)"
        [ -n "$wheel" ] || die "the build of $LLM_ENGINE_PACKAGE left no wheel"
        mv "$wheel" "$LLM_ENGINE_WHEELS_DIR/"
        wheel="$LLM_ENGINE_WHEELS_DIR/$(basename "$wheel")"
        rm -rf "$building"
        note "Kept for a later run: $wheel"
    fi
    venv_pip install "$wheel" -c "$constraints"
}

stage_python() {
    say "Stage python: the environment at $AURA_VENV_DIR"
    if [ ! -x "$VENV_PYTHON" ]; then
        # The environment sees the system's packages, as it did when the screen's Qt came
        # from apt. Whether anything still needs them has not been tried.
        # --clear: what is there has no Python that runs (a link into an environment that is gone).
        "$SYSTEM_PYTHON" -m venv --clear --system-site-packages "$AURA_VENV_DIR"
    fi
    venv_pip install --upgrade pip setuptools wheel

    # Every later install is held to these, so nothing swaps one of them for PyPI's build.
    local constraints
    constraints="$(mktemp)"
    # shellcheck disable=SC2086
    printf '%s\n' "$NUMPY_REQUIREMENT" $JETSON_PACKAGES "$LLM_ENGINE_PACKAGE" "$CTRANSLATE2_PACKAGE" "$TORCH_PACKAGE" > "$constraints"

    say "Jetson builds from $JETSON_INDEX"
    # --index-url, not --extra-index-url: with both indexes visible pip prefers
    # PyPI's build of the same version.
    # shellcheck disable=SC2086
    venv_pip install --index-url "$JETSON_INDEX" "$NUMPY_REQUIREMENT" $JETSON_PACKAGES
    venv_pip install --index-url "$CTRANSLATE2_INDEX" -c "$constraints" "$CTRANSLATE2_PACKAGE"

    say "torch (CPU build) from $TORCH_INDEX"
    venv_pip install --index-url "$TORCH_INDEX" -c "$constraints" "$TORCH_PACKAGE"

    install_llm_engine "$constraints"

    say "Packages from PyPI"
    venv_pip install -c "$constraints" -r "$SOURCE_DIR/setup/requirements-board.txt"
    # shellcheck disable=SC2086
    venv_pip install -c "$constraints" --no-deps $NO_DEPS_PACKAGES

    rm -f "$constraints"

    # A dependency may have pulled in PyPI's onnxruntime after all; it shadows the Jetson build.
    if venv_pip show onnxruntime >/dev/null 2>&1; then
        note "Removing the CPU build of onnxruntime that a dependency pulled in."
        venv_pip uninstall -y onnxruntime
        # shellcheck disable=SC2086
        venv_pip install --index-url "$JETSON_INDEX" --force-reinstall --no-deps $(echo $JETSON_PACKAGES | tr ' ' '\n' | grep '^onnxruntime-gpu')
    fi

    rm -f "$AURA_VENV_DIR/installed-versions.txt"
    say "Checking the environment"
    # shellcheck disable=SC2086
    "$VENV_PYTHON" "$SOURCE_DIR/setup/check_board_env.py" ${CHECK_ENV_ARGS:-}
    # Written last: an environment that has it was built whole for its list (--prepare goes by it).
    venv_pip freeze > "$AURA_VENV_DIR/installed-versions.txt"
    note "Exact versions recorded in $AURA_VENV_DIR/installed-versions.txt"
}

# ----------------------------------------------------------------------------
# Stage: models
# ----------------------------------------------------------------------------

# What a board that was installed before 17 December has in models/ and the app does not load
# any more: the three language models of before, and the file that named the one chosen.
remove_models_no_longer_used() {
    local name
    for name in $LLM_MODELS_NO_LONGER_USED; do
        if [ -e "$MODELS_DIR/$name" ]; then
            rm -f "$MODELS_DIR/$name"
            note "Removed $MODELS_DIR/$name, which the app does not load any more."
        fi
    done
}

stage_models() {
    say "Stage models"
    [ -x "$VENV_PYTHON" ] || die "the Python environment is missing; run --stage python first"
    mkdir -p "$MODELS_DIR"

    local target="$MODELS_DIR/$LLM_MODEL_FILE"
    if [ -f "$target" ] && sha256_matches "$target" "$LLM_MODEL_SHA256"; then
        note "LLM model already in place: $target"
    else
        note "Downloading the LLM model (about 5.7 GB) to $target"
        fetch_verified "$LLM_MODEL_URL" "$LLM_MODEL_SHA256" "$target"
    fi
    if [ "$PREPARING" = 1 ]; then
        note "Models the app no longer loads are left: the tree that runs may load them, and a pack that is put back does"
    else
        remove_models_no_longer_used
    fi

    note "The small model, for the phrase said while an answer is worked out: $FILLER_MODEL_FILE"
    fetch_verified "$FILLER_MODEL_URL" "$FILLER_MODEL_SHA256" "$MODELS_DIR/$FILLER_MODEL_FILE"

    note "The model that tells voices apart, for the lock: $LOCK_VOICE_MODEL_FILE"
    fetch_verified "$LOCK_VOICE_MODEL_URL" "$LOCK_VOICE_MODEL_SHA256" "$MODELS_DIR/$LOCK_VOICE_MODEL_FILE"

    # The app starts with HF_HUB_OFFLINE=1, so everything it loads by name
    # has to be in the local cache before the first start.
    note "Whisper model: $WHISPER_MODEL"
    WHISPER_MODEL="$WHISPER_MODEL" "$VENV_PYTHON" -c '
import os
from faster_whisper.utils import download_model
download_model(os.environ["WHISPER_MODEL"], cache_dir=os.path.expanduser("~/.cache/huggingface/hub"))'

    note "Embedding model: $EMBEDDING_MODEL"
    EMBEDDING_MODEL="$EMBEDDING_MODEL" "$VENV_PYTHON" -c '
import os
from sentence_transformers import SentenceTransformer
SentenceTransformer(os.environ["EMBEDDING_MODEL"], device="cpu")'

    note "Speech detector (Silero VAD)"
    "$VENV_PYTHON" -c '
import torch
torch.hub.load("snakers4/silero-vad", "silero_vad", onnx=False, trust_repo=True)'

    note "Wake word model: $WAKE_WORD_MODEL_DIR/$WAKE_WORD_MODEL_FILE (in git: it came with the code)"
    [ -f "$AURA_REPO_DIR/$WAKE_WORD_MODEL_DIR/$WAKE_WORD_MODEL_FILE" ] \
        || die "there is no $AURA_REPO_DIR/$WAKE_WORD_MODEL_DIR/$WAKE_WORD_MODEL_FILE; it is in git, so the code on this board is not whole: deploy it again"
    sha256_matches "$AURA_REPO_DIR/$WAKE_WORD_MODEL_DIR/$WAKE_WORD_MODEL_FILE" "$WAKE_WORD_MODEL_SHA256" \
        || die "$AURA_REPO_DIR/$WAKE_WORD_MODEL_DIR/$WAKE_WORD_MODEL_FILE does not have the expected checksum; the file and its checksum go into git together, so deploy the code again"
    if [ -f "$MODELS_DIR/$WAKE_WORD_MODEL_BEFORE" ]; then
        note "$MODELS_DIR/$WAKE_WORD_MODEL_BEFORE, the phrase before, is not used any more and may be deleted."
    fi

    note "Text recognition data: $OCR_DATA_FILE"
    mkdir -p "$(dirname "$MODELS_DIR/$OCR_DATA_FILE")"
    fetch_verified "$OCR_DATA_URL" "$OCR_DATA_SHA256" "$MODELS_DIR/$OCR_DATA_FILE"

    note "The reader of pictures, for a pictured page and a note: $PICTURE_MODEL_FILE"
    fetch_verified "$PICTURE_MODEL_URL" "$PICTURE_MODEL_SHA256" "$MODELS_DIR/$PICTURE_MODEL_FILE"
    fetch_verified "$PICTURE_SEES_URL" "$PICTURE_SEES_SHA256" "$MODELS_DIR/$PICTURE_SEES_FILE"

    install_voice
    models_fingerprint > "$MODELS_DIR/$MODELS_READY"
}

# True when RUNUSER_LINK is a link to RUNUSER_FILE, or the board has runuser where an apply finds it anyway.
runuser_is_found() {
    [ "$(readlink "$RUNUSER_LINK" 2>/dev/null)" = "$RUNUSER_FILE" ] || [ ! -e "$RUNUSER_FILE" ]
}

install_runuser_link() {
    if runuser_is_found; then
        return 0
    fi
    if [ -e "$RUNUSER_LINK" ] && [ ! -L "$RUNUSER_LINK" ]; then
        note "$RUNUSER_LINK is a file that is not ours, and is left as it is"
        return 0
    fi
    sudo mkdir -p "$(dirname "$RUNUSER_LINK")"
    sudo ln -sfn "$RUNUSER_FILE" "$RUNUSER_LINK"
    note "Linked $RUNUSER_LINK to $RUNUSER_FILE (apply finds runuser with the PATH of the app's unit of before)"
}

# ----------------------------------------------------------------------------
# Stage: units
# ----------------------------------------------------------------------------

# What this install puts down that a later one may drop (INSTALLED_LIST), one path a line.
installed_now() {
    local name
    for name in $(unit_names); do
        echo "$SYSTEMD_DIR/$name"
    done
    printf '%s\n' "$SUDOERS_FILE" "$POLKIT_FILE" "$MIC_UDEV_FILE" "$USB_SOUND_UDEV_FILE" "$DISK_WAIT_UDEV_FILE"
}

# Remove what the install before put down and this one does not, then keep this one's list. A path is
# removed only in a folder this install writes its units or rules to; the app's own unit never is.
remove_what_is_no_longer_installed() {
    local now path name units=0 rules=0 list_tmp
    now="$(installed_now)"
    if [ -f "$INSTALLED_LIST" ]; then
        while IFS= read -r path; do
            [ -n "$path" ] || continue
            grep -qxF -- "$path" <<< "$now" && continue
            [ -e "$path" ] || continue
            name="$(basename "$path")"
            case "$(dirname "$path")" in
                "$SYSTEMD_DIR")
                    [ "$name" != "$APP_UNIT" ] || continue
                    sudo systemctl disable --now "$name" >/dev/null 2>&1 || true
                    sudo rm -f "$path"
                    units=1
                    note "Removed $path: this install has no such unit" ;;
                "$(dirname "$SUDOERS_FILE")"|"$(dirname "$POLKIT_FILE")")
                    sudo rm -f "$path"
                    note "Removed $path: this install has no such rule" ;;
                "$(dirname "$MIC_UDEV_FILE")")
                    sudo rm -f "$path"
                    rules=1
                    note "Removed $path: this install has no such rule" ;;
                *)
                    note "$path is no longer installed, and is left: it is in no folder this install writes to" ;;
            esac
        done < "$INSTALLED_LIST"
    fi
    [ "$units" = 0 ] || sudo systemctl daemon-reload
    [ "$rules" = 0 ] || sudo udevadm control --reload-rules
    list_tmp="$(mktemp)"
    printf '%s\n' "$now" > "$list_tmp"
    sudo install -D -m 644 -o root -g root "$list_tmp" "$INSTALLED_LIST"
    rm -f "$list_tmp"
}

stage_units() {
    say "Stage units: install and enable the systemd units (asks for the sudo password)"
    local rendered name timer changed=""
    rendered="$(mktemp -d)"
    render_units_into "$rendered"
    if [ "$FROM_PACK" = 1 ]; then
        # The way back in place is what puts this pack back: the pack's own waits until the pack is proven.
        stage_way_back
        follow_the_update_url
    else
        # The update's way back first: the app's unit names it, and must not be installed without it.
        sudo install -D -m 755 -o root -g root "$SOURCE_DIR/$GUARD_SOURCE" "$GUARD_FILE"
        note "Installed $GUARD_FILE (puts a pack of the update back that did not start; outside the tree, root's)"
        sudo install -D -m 755 -o root -g root "$SOURCE_DIR/$APPLY_SOURCE" "$APPLY_FILE"
        sudo install -D -m 644 -o root -g root "$SOURCE_DIR/$APPLY_KEY_SOURCE" "$APPLY_KEY_FILE"
        note "Installed $APPLY_FILE, version $(apply_version_of "$APPLY_FILE"), and $APPLY_KEY_FILE (bring what is installed in line with a pack at the app's start; root's)"
        install_recovery
        sudo rm -rf "$STAGED_DIR"
    fi
    # The first copy of the restore page has to be on the puck before it leaves.
    # A pack cannot wait for promote to put that first copy in place: if the
    # pack never starts, restore is what is left. A newer copy waits staged.
    if [ ! -f "$START_FILE" ]; then
        install_recovery
    fi
    sudo install -D -m 755 -o root -g root "$SOURCE_DIR/$PROMOTE_SOURCE" "$PROMOTE_FILE"
    note "Installed $PROMOTE_FILE (puts a pack's own way back in place once the pack is proven; root's)"
    sudo install -D -m 755 -o root -g root "$SOURCE_DIR/$PANEL_LIGHT_SOURCE" "$PANEL_LIGHT_FILE"
    note "Installed $PANEL_LIGHT_FILE (makes header pin 7 an output at every start, for the panel's light; root's)"
    for name in $(unit_names); do
        cmp -s "$rendered/$name" "$SYSTEMD_DIR/$name" || changed="$changed $name"
        sudo install -m 644 -o root -g root "$rendered/$name" "$SYSTEMD_DIR/$name"
        note "Installed $SYSTEMD_DIR/$name"
    done
    rm -rf "$rendered"
    sudo systemctl daemon-reload
    # shellcheck disable=SC2046
    sudo systemctl enable $(enabled_unit_names)
    remove_what_is_no_longer_installed
    if [ "$FROM_PACK" = 1 ]; then
        # What runs beside the app with a unit the pack changed runs as that unit now says. The app's own
        # unit holds from its next start; it is the one being started.
        for name in $changed; do
            if app_unit_names | grep -qx "$name" && [ "$name" != "$APP_UNIT" ]; then
                sudo systemctl try-restart "$name"
                note "$name is started again, with its unit as the pack has it"
            fi
        done
    fi
    # A timer counts from when it is started; the app's units wait for the next boot.
    for timer in $(unit_names | grep '\.timer$'); do
        sudo systemctl start "$timer"
    done
    # The panel's pin is made an output now as well, where it otherwise would be at the next
    # start of the board: nothing is seen of it (the line is put high, which is lit), and
    # --check can say at once whether the pin drives. A board it fails on is installed all the same.
    if sudo systemctl restart "$PANEL_LIGHT_UNIT"; then
        note "Header pin 7 drives (the panel's light): $(panel_light_noted what)"
    else
        note "Header pin 7 could NOT be made to drive: $(panel_light_noted what). journalctl -u $PANEL_LIGHT_UNIT -b says more; --check will say MISSING."
    fi
    note "The units start at the next boot. To start them now, from the Mac: ops/deploy.sh --restart"
}

# ----------------------------------------------------------------------------
# Check
# ----------------------------------------------------------------------------

# Report what is and is not in place. Changes nothing. Returns non-zero if anything required is missing.
# The token FILE gives NAME (TELEGRAM_BOT_TOKEN unless said), when it is not the example's; aura/device/report.py
# reads it so. It is compared, never printed.
env_token() {
    local value
    while IFS= read -r value || [ -n "$value" ]; do
        value="$(printf '%s' "$value" | tr -d "\"' \r")"
        [ -n "$value" ] && [ "$value" != your_telegram_bot_token ] && { printf '%s' "$value"; return 0; }
    done < <(sed -n "s/^${2:-TELEGRAM_BOT_TOKEN}=//p" "$1" 2>/dev/null || true)
    return 1
}
env_has_the_token() { env_token "$@" >/dev/null; }

# When the check found a Telegram token missing: the command, for the Mac, that puts both here, and what next.
say_how_to_put_the_tokens() {
    [ "${TOKENS_MISSING:-0}" = 1 ] || return 0
    echo
    echo "To put the Telegram tokens here, run this on the Mac, in the LedgerAI folder, with both tokens in its .env:"
    echo
    echo "    AURA_FACTORY=1 ops/put_env.sh --host $(board_ssh_address)"
    echo
    echo "$1"
}

# How the Mac reaches this board: the account and the board's first IPv4 address (its name when it has none).
board_ssh_address() {
    local address
    address="$(hostname -I 2>/dev/null | awk '{print $1}')"
    printf '%s@%s' "$ACCOUNT" "${address:-$(hostname)}"
}

run_check() {
    local missing=0 problems package name rendered stalls

    say "Check: this machine"
    problems="$(preflight_problems)"
    if [ -n "$problems" ]; then
        echo "$problems" | sed 's/^/MISSING  /'
        missing=1
    else
        echo "ok       Jetson with L4T R$SUPPORTED_L4T_MAJOR, Python $SUPPORTED_PYTHON, every processor core on, $(free_gb) GB free"
    fi
    echo "         account $ACCOUNT, repo $AURA_REPO_DIR, environment $AURA_VENV_DIR"
    if [ -s "$UPDATE_URL_FILE" ]; then
        echo "ok       data/update_url ($(tr -d '\n' < "$UPDATE_URL_FILE"))"
    else
        echo "MISSING  data/update_url (the address this puck looks for a pack at)"
        missing=1
    fi
    # The token is never printed. A pack does not carry it, so a puck that leaves without it never tells anybody anything.
    local env_file="$AURA_REPO_DIR/.env" env_mode
    TOKENS_MISSING=0
    if env_has_the_token "$env_file"; then
        echo "ok       .env has the Telegram token (reports, and whether a pack stayed, are told to the group)"
        env_mode="$(stat -c %a "$env_file" 2>/dev/null || stat -f %Lp "$env_file" 2>/dev/null)"
        case "$env_mode" in
            600|400) ;;
            *) echo "warn     .env can be read by others than $ACCOUNT (mode $env_mode); chmod 600 it" ;;
        esac
    else
        echo "MISSING  .env with TELEGRAM_BOT_TOKEN: without it a report is kept and never sent, and nothing of this puck is told to the group. A pack does not carry it: it is put there before the puck leaves"
        missing=1
        TOKENS_MISSING=1
    fi
    # The second bot, which sends everything again to a chat of its own: a puck out in the field keeps
    # reporting when one bot is lost or down. A pack cannot bring it either.
    if env_has_the_token "$env_file" TELEGRAM_BACKUP_BOT_TOKEN; then
        if [ "$(env_token "$env_file" TELEGRAM_BACKUP_BOT_TOKEN)" = "$(env_token "$env_file" || true)" ]; then
            echo "MISSING  a second Telegram bot: TELEGRAM_BACKUP_BOT_TOKEN in .env is the same token as TELEGRAM_BOT_TOKEN, so one bot lost is both"
            missing=1
            TOKENS_MISSING=1
        else
            echo "ok       .env has the second Telegram bot's token (everything is sent again by it)"
        fi
    else
        echo "MISSING  .env with TELEGRAM_BACKUP_BOT_TOKEN: the second bot, which sends everything again in case the first is lost or down. A pack does not carry it: it is put there before the puck leaves"
        missing=1
        TOKENS_MISSING=1
    fi

    say "Check: system packages"
    if command -v dpkg-query >/dev/null 2>&1; then
        for package in $APT_PACKAGES; do
            if dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q "install ok installed"; then
                echo "ok       $package"
            else
                echo "MISSING  $package"
                missing=1
            fi
        done
    else
        echo "MISSING  dpkg-query not found, so system packages cannot be checked"
        missing=1
    fi
    if [ -f "$(whisper_library)" ]; then
        echo "ok       $(whisper_library) (Whisper's GPU library)"
    else
        echo "MISSING  $(whisper_library) (Whisper's GPU library); run --stage system"
        missing=1
    fi
    if [ -f "$(webp_library)" ] && [ -L "$NATIVE_LIB_DIR/$WEBP_LIB_LINK" ]; then
        echo "ok       $(webp_library) (the sign-in browser's libwebp.so.6)"
    else
        echo "MISSING  $(webp_library) (the sign-in browser's libwebp.so.6); run --stage system"
        missing=1
    fi

    say "Check: microphone tuning"
    local pair
    for pair in $XVF_HOST_FILES; do
        name="${pair%%:*}"
        if [ -f "$XVF_HOST_DIR/$name" ] && sha256_matches "$XVF_HOST_DIR/$name" "${pair#*:}"; then
            echo "ok       $XVF_HOST_DIR/$name"
        else
            echo "MISSING  $XVF_HOST_DIR/$name (Seeed's tuning tool); run --stage system"
            missing=1
        fi
    done
    if [ -f "$MIC_UDEV_FILE" ] && [ "$(cat "$MIC_UDEV_FILE")" = "$(mic_udev_rule)" ]; then
        echo "ok       $MIC_UDEV_FILE (the tuning runs without root)"
    else
        echo "MISSING  $MIC_UDEV_FILE (the tuning runs without root); run --stage system"
        missing=1
    fi
    # Asked by name, id answers from the account database, so this is right
    # even before the login that makes a new group take effect.
    if id -nG "$ACCOUNT" | tr ' ' '\n' | grep -qx "$MIC_GROUP"; then
        echo "ok       $ACCOUNT is in the $MIC_GROUP group"
    else
        echo "MISSING  $ACCOUNT is not in the $MIC_GROUP group; run --stage system"
        missing=1
    fi
    if lsusb -d "$MIC_USB_VENDOR:" >/dev/null 2>&1; then
        echo "ok       a Seeed microphone is on USB"
    else
        echo "warn     no Seeed microphone on USB (vendor $MIC_USB_VENDOR); the app hears nothing without it"
    fi

    say "Check: the loudspeaker and the microphone are the app's alone"
    if [ -f "$USB_SOUND_UDEV_FILE" ] && [ "$(cat "$USB_SOUND_UDEV_FILE")" = "$(usb_sound_udev_rule)" ]; then
        echo "ok       $USB_SOUND_UDEV_FILE (PulseAudio leaves the USB sound cards alone)"
    else
        echo "MISSING  $USB_SOUND_UDEV_FILE (PulseAudio leaves the USB sound cards alone); run --stage system"
        missing=1
    fi
    local card_number card_name
    while read -r card_number card_name; do
        [ -n "$card_number" ] || continue
        if card_is_not_pulseaudios "$card_number"; then
            echo "ok       the sound card $card_name is marked as not PulseAudio's"
        else
            echo "warn     the sound card $card_name is not marked as not PulseAudio's; run --stage system, or plug it in again"
        fi
    done < <(usb_sound_cards)
    # PulseAudio keeps a card it took before the rule was there, and takes none when it is next started
    # (at the board's next start, or when the boot script has ended it: boot/start_aura.sh).
    if pulseaudio_has_a_usb_card; then
        echo "warn     PulseAudio still has a USB sound card, taken before the rule was there; it takes none when it is next started"
    fi

    say "Check: Python environment and models"
    if [ -x "$VENV_PYTHON" ]; then
        local unused
        for unused in $LLM_MODELS_NO_LONGER_USED; do
            if [ -e "$MODELS_DIR/$unused" ]; then
                echo "warn     $MODELS_DIR/$unused is not used any more; --stage models removes it"
            fi
        done
        "$VENV_PYTHON" "$SOURCE_DIR/setup/check_board_env.py" --models \
            --llm-file "$MODELS_DIR/$LLM_MODEL_FILE" --llm-sha256 "$LLM_MODEL_SHA256" \
            --filler-file "$MODELS_DIR/$FILLER_MODEL_FILE" --filler-sha256 "$FILLER_MODEL_SHA256" \
            --lock-voice-file "$MODELS_DIR/$LOCK_VOICE_MODEL_FILE" --lock-voice-sha256 "$LOCK_VOICE_MODEL_SHA256" \
            --wake-word-file "$AURA_REPO_DIR/$WAKE_WORD_MODEL_DIR/$WAKE_WORD_MODEL_FILE" --wake-word-sha256 "$WAKE_WORD_MODEL_SHA256" \
            --ocr-data-file "$MODELS_DIR/$OCR_DATA_FILE" --ocr-data-sha256 "$OCR_DATA_SHA256" \
            --picture-model-file "$MODELS_DIR/$PICTURE_MODEL_FILE" --picture-model-sha256 "$PICTURE_MODEL_SHA256" \
            --picture-sees-file "$MODELS_DIR/$PICTURE_SEES_FILE" --picture-sees-sha256 "$PICTURE_SEES_SHA256" \
            --voice-program "$MODELS_DIR/$VOICE_DIR_NAME/$VOICE_PROGRAM_FILE" --voice-program-sha256 "${VOICE_PROGRAM_BUILD##*:}" \
            --voice-model "$MODELS_DIR/$VOICE_DIR_NAME/$VOICE_MODEL_FILE" --voice-model-sha256 "$VOICE_MODEL_SHA256" \
            --voice-tokenizer "$MODELS_DIR/$VOICE_DIR_NAME/$VOICE_TOKENIZER_FILE" --voice-tokenizer-sha256 "$VOICE_TOKENIZER_SHA256" \
            --whisper-model "$WHISPER_MODEL" --embedding-model "$EMBEDDING_MODEL" || missing=1
    else
        echo "MISSING  no Python environment at $AURA_VENV_DIR"
        missing=1
    fi

    say "Check: the update's way back, outside the tree"
    if runuser_is_found; then
        echo "ok       apply finds runuser ($RUNUSER_LINK)"
    else
        echo "MISSING  $RUNUSER_LINK, a link to $RUNUSER_FILE: without it an apply of before 21 December cannot make a pack's environment, and the pack is put back; a tap brings it, or run --stage system"
        missing=1
    fi
    if guard_is_installed; then
        echo "ok       $GUARD_FILE is the tree's $GUARD_SOURCE, and $GUARD_OWNER's"
    elif [ ! -f "$GUARD_FILE" ]; then
        echo "MISSING  $GUARD_FILE (puts a pack of the update back that did not start; without it the tree's own copy does, which a pack can break); run --stage units"
        missing=1
    elif ! cmp -s "$SOURCE_DIR/$GUARD_SOURCE" "$GUARD_FILE" && is_staged "$(basename "$GUARD_FILE")" "$GUARD_SOURCE"; then
        echo "warn     $GUARD_FILE differs from the tree's $GUARD_SOURCE, which waits in $STAGED_DIR: it is put in place within a minute of the pack being proven"
    elif ! cmp -s "$SOURCE_DIR/$GUARD_SOURCE" "$GUARD_FILE"; then
        echo "MISSING  $GUARD_FILE differs from the tree's $GUARD_SOURCE; run --stage units"
        missing=1
    else
        echo "MISSING  $GUARD_FILE is $(owner_of "$GUARD_FILE")'s and not $GUARD_OWNER's, or cannot be run: a pack could change it; run --stage units"
        missing=1
    fi
    if apply_is_installed; then
        echo "ok       $APPLY_FILE (version $(apply_version_of "$APPLY_FILE")) and its key $APPLY_KEY_FILE are the tree's, and $GUARD_OWNER's"
    elif [ ! -f "$APPLY_FILE" ] || [ ! -f "$APPLY_KEY_FILE" ]; then
        echo "MISSING  $APPLY_FILE or its key $APPLY_KEY_FILE (brings what is installed in line with a pack at the app's start; without it a tap on Update brings only the code); run --stage units"
        missing=1
    elif { ! cmp -s "$SOURCE_DIR/$APPLY_SOURCE" "$APPLY_FILE" || ! cmp -s "$SOURCE_DIR/$APPLY_KEY_SOURCE" "$APPLY_KEY_FILE"; } \
            && is_staged "$(basename "$APPLY_FILE")" "$APPLY_SOURCE" && is_staged "$(basename "$APPLY_KEY_FILE")" "$APPLY_KEY_SOURCE"; then
        echo "warn     $APPLY_FILE (version $(apply_version_of "$APPLY_FILE")) or its key differs from the tree's, which wait in $STAGED_DIR (version $(apply_version_of "$STAGED_DIR/$(basename "$APPLY_FILE")")): they are put in place within a minute of the pack being proven"
    elif ! cmp -s "$SOURCE_DIR/$APPLY_SOURCE" "$APPLY_FILE" || ! cmp -s "$SOURCE_DIR/$APPLY_KEY_SOURCE" "$APPLY_KEY_FILE"; then
        echo "MISSING  $APPLY_FILE (version $(apply_version_of "$APPLY_FILE")) or its key differs from the tree's $APPLY_SOURCE (version $(apply_version_of "$SOURCE_DIR/$APPLY_SOURCE")) or $APPLY_KEY_SOURCE; a pack cannot change them: run --stage units"
        missing=1
    else
        echo "MISSING  $APPLY_FILE or $APPLY_KEY_FILE is not $GUARD_OWNER's, or cannot be run: a pack could change it; run --stage units"
        missing=1
    fi

    say "Check: the restore page, outside the tree"
    if recovery_is_installed; then
        echo "ok       the restore page is the tree's, and $GUARD_OWNER's"
        if [ -s "$RECOVERY_URL_FILE" ]; then
            echo "ok       restore looks for a pack at $(tr '\n' ' ' < "$RECOVERY_URL_FILE")"
        else
            echo "MISSING  $RECOVERY_URL_FILE (the address restore looks at when the tree cannot); run --stage units"
            missing=1
        fi
    elif [ ! -f "$START_FILE" ]; then
        echo "MISSING  $START_FILE (shows the restore page when the app does not come up); run --stage units"
        missing=1
    elif is_staged start "$START_SOURCE"; then
        echo "warn     the restore page differs from the tree's, which waits in $STAGED_DIR: it is put in place within a minute of the pack being proven"
    else
        echo "MISSING  the restore page differs from the tree's, or is not $GUARD_OWNER's; run --stage units"
        missing=1
    fi

    if promote_is_installed; then
        echo "ok       $PROMOTE_FILE is the tree's $PROMOTE_SOURCE, and $GUARD_OWNER's"
    elif [ ! -f "$PROMOTE_FILE" ]; then
        echo "MISSING  $PROMOTE_FILE (puts a pack's own apply, guard and key in place once it is proven; without it they never change by a tap); a tap on Update brings it, or run --stage units"
        missing=1
    elif ! cmp -s "$SOURCE_DIR/$PROMOTE_SOURCE" "$PROMOTE_FILE"; then
        echo "MISSING  $PROMOTE_FILE differs from the tree's $PROMOTE_SOURCE; a tap on Update brings it, or run --stage units"
        missing=1
    else
        echo "MISSING  $PROMOTE_FILE is $(owner_of "$PROMOTE_FILE")'s and not $GUARD_OWNER's, or cannot be run: it runs as root, and the app's account could change it; run --stage units"
        missing=1
    fi

    say "Check: the panel's light (header pin 7)"
    if panel_light_is_installed; then
        echo "ok       $PANEL_LIGHT_FILE is the tree's $PANEL_LIGHT_SOURCE, and $GUARD_OWNER's"
    elif [ ! -f "$PANEL_LIGHT_FILE" ]; then
        echo "MISSING  $PANEL_LIGHT_FILE (makes header pin 7 an output at every start; without it a panel whose light is wired to that pin is black); run --stage units"
        missing=1
    elif ! cmp -s "$SOURCE_DIR/$PANEL_LIGHT_SOURCE" "$PANEL_LIGHT_FILE"; then
        echo "MISSING  $PANEL_LIGHT_FILE differs from the tree's $PANEL_LIGHT_SOURCE; run --stage units"
        missing=1
    else
        echo "MISSING  $PANEL_LIGHT_FILE is $(owner_of "$PANEL_LIGHT_FILE")'s and not $GUARD_OWNER's, or cannot be run: it runs as root, and the app's account could change it; run --stage units"
        missing=1
    fi
    case "$(panel_light_noted drives)" in
        yes)
            echo "ok       header pin 7 drives since this start ($(panel_light_noted uptime) s after the kernel's): $(panel_light_noted what). The kernel: $(panel_light_noted kernel)"
            case "$(panel_light_noted lit)" in
                yes)  echo "ok       the line was put high then: a panel wired to pin 7 is lit when nothing of ours runs" ;;
                held) echo "ok       the line was another program's then, which decides whether the panel is lit" ;;
                *)    echo "warn     the line could not be put high then; journalctl -u $PANEL_LIGHT_UNIT -b says why" ;;
            esac
            ;;
        no)
            echo "MISSING  header pin 7 does not drive: $(panel_light_noted what). A panel whose light is wired to it is black; journalctl -u $PANEL_LIGHT_UNIT -b"
            missing=1
            ;;
        *)
            echo "MISSING  header pin 7 has not been made an output since this board started (no $PANEL_LIGHT_NOTE); run --stage units"
            missing=1
            ;;
    esac
    # The app's account drives the line once it is an output: the unit before each start and
    # after each end, and the screen while she runs. Asked by name, as for the microphone's group.
    if id -nG "$ACCOUNT" | tr ' ' '\n' | grep -qx "$PANEL_LIGHT_GROUP"; then
        echo "ok       $ACCOUNT is in the $PANEL_LIGHT_GROUP group (the header's lines)"
    else
        echo "MISSING  $ACCOUNT is not in the $PANEL_LIGHT_GROUP group, so the app cannot put the panel's light out or on; run --stage system"
        missing=1
    fi
    name="$(l4t_revision)"
    if [ -n "$name" ] && [ "$name" -lt "$PANEL_LIGHT_L4T_REVISION" ]; then
        echo "warn     L4T R$SUPPORTED_L4T_MAJOR.$name: before R$SUPPORTED_L4T_MAJOR.$PANEL_LIGHT_L4T_REVISION the kernel gives a line that is let go to its pad's other function (NVIDIA's forum; not tried here), so the panel may go dark when nothing holds the line"
    fi

    say "Check: systemd units"
    rendered="$(mktemp -d)"
    render_units_into "$rendered"
    # The list is made first and then searched. Searched as it was written, grep ended at the
    # name it looked for, whoever wrote the names after it was ended by that, and with pipefail
    # an enabled unit was then taken for one a timer runs and never asked whether it is enabled.
    local enabled
    enabled="$(enabled_unit_names)"
    for name in $(unit_names); do
        if [ ! -f "$SYSTEMD_DIR/$name" ]; then
            echo "MISSING  $name is not installed"
            missing=1
        elif ! cmp -s "$rendered/$name" "$SYSTEMD_DIR/$name"; then
            echo "MISSING  $name is installed but differs from the repo's template; run --stage units"
            missing=1
        elif ! grep -qx -- "$name" <<<"$enabled"; then
            echo "ok       $name installed (run by its timer)"
        elif [ "$(systemctl is-enabled "$name" 2>/dev/null)" != enabled ]; then
            echo "MISSING  $name is installed but not enabled"
            missing=1
        else
            echo "ok       $name installed and enabled ($(systemctl is-active "$name" 2>/dev/null || true))"
        fi
    done
    rm -rf "$rendered"
    if [ -f "$SUDOERS_FILE" ]; then
        echo "ok       $SUDOERS_FILE (restart without a password, for ops/deploy.sh)"
    else
        echo "MISSING  $SUDOERS_FILE (restart without a password, for ops/deploy.sh)"
        missing=1
    fi

    say "Check: what the app is allowed to do"
    local action
    for action in $APP_SYSTEMCTL_COMMANDS; do
        if sudo_allows_systemctl "$action"; then
            echo "ok       systemctl $action without a password"
        else
            echo "MISSING  systemctl $action without a password; run --stage system"
            missing=1
        fi
    done
    # Run from the board's own desktop this passes without the rule, because
    # polkit trusts someone sitting at the board. Over SSH it needs the rule,
    # as the app does.
    if pkcheck --action-id "$POLKIT_CHECK_ACTION" --process $$ >/dev/null 2>&1; then
        echo "ok       changing network settings (the Wi-Fi page)"
    else
        echo "MISSING  changing network settings (the Wi-Fi page); run --stage system"
        missing=1
    fi
    # The preference is the tree's, brought by a tap. A board whose tree is older does not have it.
    if grep -q '802-11-wireless.band' "$SOURCE_DIR/aura/device/wifi.py" 2>/dev/null; then
        echo "ok       the Wi-Fi join prefers 5 GHz"
    else
        echo "MISSING  the Wi-Fi join prefers 5 GHz; a tap brings it"
        missing=1
    fi
    if grep -q 'A reset forgot' "$SOURCE_DIR/aura/device/wifi.py" 2>/dev/null; then
        echo "ok       a reset forgets every saved Wi-Fi network"
    else
        echo "MISSING  a reset forgets every saved Wi-Fi network; a tap brings it"
        missing=1
    fi
    if grep -q '".webp"' "$SOURCE_DIR/aura/device/upload.py" 2>/dev/null; then
        echo "ok       the upload page takes jpg, jpeg, png and webp"
    else
        echo "MISSING  the upload page takes jpg, jpeg, png and webp; a tap brings it"
        missing=1
    fi
    if grep -q '"/folders/make"' "$SOURCE_DIR/aura/device/upload.py" 2>/dev/null; then
        echo "ok       the upload page's server takes folders of documents"
    else
        echo "MISSING  the upload page's server takes folders of documents; a tap brings it"
        missing=1
    fi
    if pkcheck --action-id "$POLKIT_ZONE_ACTION" --process $$ >/dev/null 2>&1; then
        echo "ok       setting the time zone (the Time zone page)"
    else
        echo "MISSING  setting the time zone (the Time zone page); run --stage system"
        missing=1
    fi
    if automatic_login_is_on; then
        echo "ok       $ACCOUNT is logged in to the desktop at boot"
    else
        echo "MISSING  $GDM_CONFIG does not log $ACCOUNT in at boot; run --stage system"
        missing=1
    fi

    say "Check: what is on the screen from power on"
    rendered="$(mktemp)"
    render_session > "$rendered"
    if ! cmp -s "$rendered" "$XSESSIONS_DIR/$SESSION_NAME.desktop"; then
        echo "MISSING  $XSESSIONS_DIR/$SESSION_NAME.desktop (Aura's session) is not installed or differs from the repo's; run --stage system"
        missing=1
    elif [ "$(account_session)" != "$SESSION_NAME" ]; then
        echo "MISSING  $ACCOUNT is logged in to the Ubuntu desktop, not Aura's session; run --stage system"
        missing=1
    else
        echo "ok       $ACCOUNT is logged in to Aura's session, with no desktop behind the app"
    fi
    rm -f "$rendered"
    if session_shows_a_logo; then
        echo "MISSING  $HOME/$SESSION_RC_NAME paints NVIDIA's logo when the session starts; run --stage system"
        missing=1
    else
        echo "ok       nothing paints a logo when the session starts"
    fi
    if quiet_boot_is_on; then
        echo "ok       neither the kernel nor the start's first programs write on the screen at boot"
        running_kernel_has "$QUIET_BOOT_WORDS" "$QUIET_BOOT_WITHOUT" \
            || echo "warn     but the board has not been started since: this start was not quiet"
    elif [ -f "$BOOT_CONFIG" ]; then
        echo "MISSING  text is written on the screen at boot: the kernel's command line lacks one of '$QUIET_BOOT_WORDS' or has '$QUIET_BOOT_WITHOUT' ($BOOT_CONFIG); run --stage system"
        missing=1
    else
        echo "warn     no $BOOT_CONFIG, so whether anything is written on the screen at boot is not known"
    fi
    if disk_is_kept_awake; then
        echo "ok       the disk is told not to save power by itself ($DISK_AWAKE_WORDS)"
        if ! running_kernel_has "$DISK_AWAKE_WORDS" ""; then
            echo "warn     but the board has not been started since: in this start it still may"
        elif [ -r "$DISK_AWAKE_READ" ] && [ "$(cat "$DISK_AWAKE_READ")" != "${DISK_AWAKE_WORDS##*=}" ]; then
            echo "warn     but the disk's driver did not take it: $DISK_AWAKE_READ says $(cat "$DISK_AWAKE_READ")"
        fi
    elif [ -f "$BOOT_CONFIG" ]; then
        echo "MISSING  the disk may save power by itself, after which a read has been kept waiting 30 s ($BOOT_CONFIG); run --stage system"
        missing=1
    fi
    if disk_wait_is_on_the_line; then
        echo "ok       the disk's driver is told to wait $DISK_WAIT_S s for a read, from the first read of a start ($DISK_WAIT_WORDS)"
        if ! running_kernel_has "$DISK_WAIT_WORDS" ""; then
            echo "warn     but the board has not been started since: in this start's first seconds it waited as long as before"
        elif [ -r "$DISK_WAIT_READ" ] && [ "$(cat "$DISK_WAIT_READ")" != "$DISK_WAIT_S" ]; then
            echo "warn     but the disk's driver did not take it: $DISK_WAIT_READ says $(cat "$DISK_WAIT_READ")"
        fi
    elif [ -f "$BOOT_CONFIG" ]; then
        echo "MISSING  in the first seconds of a start a read the disk leaves unanswered is waited for 30 s: the kernel's command line lacks '$DISK_WAIT_WORDS' ($BOOT_CONFIG); run --stage system"
        missing=1
    fi
    if [ -f "$DISK_WAIT_UDEV_FILE" ] && [ "$(cat "$DISK_WAIT_UDEV_FILE")" = "$(disk_wait_udev_rule)" ]; then
        echo "ok       $DISK_WAIT_UDEV_FILE (every NVMe disk waits $DISK_WAIT_S s for a read, from when udev comes to it)"
    else
        echo "MISSING  $DISK_WAIT_UDEV_FILE (every NVMe disk waits $DISK_WAIT_S s for a read, from when udev comes to it); run --stage system"
        missing=1
    fi
    local disk
    for disk in $(nvme_disks); do
        if [ "$(disk_waits_ms "$disk")" = "$((DISK_WAIT_S * 1000))" ]; then
            echo "ok       the disk $disk waits $DISK_WAIT_S s for a read now"
        else
            echo "MISSING  the disk $disk waits $(disk_waits_ms "$disk") ms for a read it is not answered, and the app stands still that long; run --stage system"
            missing=1
        fi
    done
    stalls="$(disk_stalls_this_start)"
    if [ -n "$stalls" ] && [ "$stalls" -gt 0 ]; then
        echo "warn     in this start the disk left a read unanswered $stalls time(s), each found when its wait ran out ('$DISK_STALL_WORDS' in the kernel's log)"
    elif [ -n "$stalls" ]; then
        echo "ok       in this start the disk left no read unanswered"
    fi
    echo "         not changed by this script: the NVIDIA logo the board's firmware shows first"

    say "Check: the fan"
    if [ ! -r "$FAN_CONFIG" ]; then
        echo "MISSING  no $FAN_CONFIG, which NVIDIA's fan control goes by, so what the fan does as the board gets hot is not known"
        missing=1
    elif fan_profile_is_ours; then
        echo "ok       $FAN_CONFIG: the fan is at full speed from $FAN_FULL_FROM_C C (the profile '$FAN_PROFILE_NAME'; up to $FAN_AS_NVIDIAS_TO_C C it turns as NVIDIA has it; rows $FAN_PROFILE_ROWS)"
    elif [ "$(fan_file_says "$FAN_CONFIG" default)" = "$FAN_PROFILE_NAME" ]; then
        echo "MISSING  $FAN_CONFIG: its profile '$FAN_PROFILE_NAME' is not the install's, row for row (full speed from $FAN_FULL_FROM_C C; rows $FAN_PROFILE_ROWS); run --stage system"
        missing=1
    else
        echo "MISSING  $FAN_CONFIG: the fan's profile is '$(fan_file_says "$FAN_CONFIG" default | tr '\n' ' ' | sed 's/ $//')', not the install's ('$FAN_PROFILE_NAME': full speed from $FAN_FULL_FROM_C C). NVIDIA's holds the fan at 4000 rpm of its $FAN_FULL_RPM until the board is at 94 C; run --stage system"
        missing=1
    fi
    if systemctl is-active --quiet "$FAN_UNIT" 2>/dev/null; then
        echo "ok       $FAN_UNIT runs (which profile it follows is root's to ask: sudo nvfancontrol -q)"
    else
        echo "MISSING  $FAN_UNIT does not run, so nothing sets the fan by the temperature; journalctl -u $FAN_UNIT says why, and sudo systemctl start $FAN_UNIT starts it"
        missing=1
    fi

    echo
    if [ "$missing" = 0 ]; then
        echo "Everything is in place."
    else
        echo "Something is missing (lines marked MISSING above)."
    fi
    [ "${INSTALLING:-0}" = 1 ] || say_how_to_put_the_tokens "Then run setup/install_board.sh --check here again."
    return "$missing"
}

# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------

# Run one stage, or all of them and then the check. Runs in a subshell whose
# output goes to the log as well as the screen (see main).
run_stages() {
    local only="$1" name
    echo
    echo "#### install_board.sh ${only:+--stage $only }started $(date -u +%Y-%m-%dT%H:%M:%SZ) by $ACCOUNT in $AURA_REPO_DIR"

    current_stage=""
    trap 'if [ $? -ne 0 ] && [ -n "$current_stage" ]; then
              echo
              echo "Stage $current_stage FAILED. Fix the cause shown above, then run: setup/install_board.sh --stage $current_stage"
              echo "Full log: $LOG_FILE"
          fi' EXIT

    for name in ${only:-system python models units}; do
        current_stage="$name"
        "stage_$name"
        current_stage=""
    done

    if [ -n "$only" ]; then
        echo
        echo "Stage $only finished. Run setup/install_board.sh --check to see the whole picture."
    else
        write_update_url_if_missing
        local check_status=0
        INSTALLING=1 run_check || check_status=$?
        if [ "$check_status" -eq 0 ]; then
            clear_install_resume
            echo
            echo "The board starts again now, so the groups and the units take effect."
            sudo reboot
        else
            echo
            echo "The check found something missing. The board is not started again."
            say_how_to_put_the_tokens "Then run setup/install_board.sh here again: it finds the rest in place, and starts the board again once the check passes."
        fi
        return "$check_status"
    fi
}

# What is installed as root for a pack: the stages system and units, from this
# copy of the script, which setup/apply.sh took out of the signed pack. Asks
# nothing; leaves the update's way back as it is.
run_for_a_pack() {
    echo
    echo "#### install_board.sh --from-pack started $(date -u +%Y-%m-%dT%H:%M:%SZ) for $ACCOUNT in $AURA_REPO_DIR, from $SOURCE_DIR"
    stage_system
    stage_units
}

# The settings the models are fetched by, as one line: the models are whole
# for this tree when MODELS_READY in the models' folder has it.
MODELS_READY=".ready"
models_fingerprint() {
    grep -E '^(LLM_MODEL|FILLER_MODEL|LOCK_VOICE_MODEL|WHISPER_MODEL|EMBEDDING_MODEL|WAKE_WORD_MODEL|OCR_DATA|PICTURE_|VOICE)[A-Z_]*=' \
        "$SOURCE_DIR/setup/install_board.sh" | sha256sum | awk '{print $1}'
}

# The account's Python environments but those a tree here may still run with:
# this tree's; the running tree's, when this is a pack made beside it
# (LedgerAI.next); the tree a pack not proven yet is put back to; and any an
# installed unit names (the ingest's unit of before 18 December names
# ~/aura-env). So there are two at the most while a pack is made and tried,
# and one once it is proven (--tidy).
tidy_environments() {
    local running="${AURA_REPO_DIR%.next}" keep path
    keep=" $AURA_VENV_DIR $HOME/$(aura_environment_name "$running") "
    if [ -e "$running/.update_pending" ] && [ -d "$running.previous" ]; then
        keep="$keep$HOME/$(aura_environment_name "$running.previous") "
    fi
    for path in $(grep -ho "$HOME/$AURA_ENVIRONMENT_PATTERN" "$SYSTEMD_DIR"/*.service 2>/dev/null | sort -u); do
        keep="$keep$path "
    done
    # And one whose Python a kept one runs: an environment made from another's python3.
    local target other
    for path in $keep; do
        target="$(readlink -f "$path/bin/python3" 2>/dev/null || true)"
        [ -n "$target" ] || continue
        for other in $(aura_environments); do
            case "$target" in "$(readlink -f "$other")"/*) keep="$keep$other " ;; esac
        done
    done
    for path in $(aura_environments); do
        case "$keep" in *" $path "*) continue ;; esac
        rm -rf "$path"
        note "Removed $path, which no tree here runs with any more."
    done
}

# What the updater runs once a pack is proven and stays: the environments and
# the models no tree here runs with any more go.
tidy() {
    echo
    echo "#### install_board.sh --tidy started $(date -u +%Y-%m-%dT%H:%M:%SZ) by $ACCOUNT for $AURA_REPO_DIR"
    tidy_environments
    remove_models_no_longer_used
    echo "Tidied."
}

# What a tree needs that is the app's account's: its Python environment
# (named by what is in it, boot/paths.sh) and its models. Each is made only
# when it is not whole, so where nothing is missing it asks nothing of the
# network. The updater runs it for a pack before the pack is put in place, so
# the tree that runs goes on running while it is made; setup/apply.sh runs it
# again at the app's start, for a pack whose making was cut off and for a
# tree a deploy put here.
prepare() {
    echo
    echo "#### install_board.sh --prepare started $(date -u +%Y-%m-%dT%H:%M:%SZ) by $ACCOUNT for $AURA_REPO_DIR"
    if [ -s "$AURA_VENV_DIR/installed-versions.txt" ]; then
        note "The Python environment for this tree is whole: $AURA_VENV_DIR"
    else
        tidy_environments
        # A pack's stage system, which brings the libraries some modules load, runs only at the start after
        # the tap (--from-pack): the check is not to refuse the pack for one of them being missing yet.
        CHECK_ENV_ARGS="--system-later"
        stage_python
        CHECK_ENV_ARGS=""
    fi
    if [ "$(cat "$MODELS_DIR/$MODELS_READY" 2>/dev/null)" = "$(models_fingerprint)" ]; then
        note "The models for this tree are whole: $MODELS_DIR"
    else
        PREPARING=1
        stage_models
    fi
    echo "Prepared."
}

main() {
    local mode=install stage="" render_dir="" status
    while [ $# -gt 0 ]; do
        case "$1" in
            --check) mode=check ;;
            --stage)
                [ $# -ge 2 ] || usage
                mode=stage
                stage="$2"
                shift
                ;;
            --render-units)
                [ $# -ge 2 ] || usage
                mode=render
                render_dir="$2"
                shift
                ;;
            --from-pack) mode=from_pack ;;
            --prepare) mode=prepare ;;
            --tidy) mode=tidy ;;
            -h|--help) usage 0 ;;
            *) echo "unknown option '$1'" >&2; usage ;;
        esac
        shift
    done

    case "$mode" in
        render)
            render_units_into "$render_dir"
            echo "Wrote $(unit_names | tr '\n' ' ')to $render_dir. Nothing was installed."
            return 0
            ;;
        check)
            run_check
            return
            ;;
        from_pack)
            FROM_PACK=1
            [ -n "${AURA_TREE:-}" ] && [ -n "${AURA_ACCOUNT:-}" ] \
                || { echo "--from-pack is setup/apply.sh's, which names the tree (AURA_TREE) and the account (AURA_ACCOUNT)" >&2; exit 64; }
            ;;
        prepare|tidy) ;;
        stage)
            case "$stage" in
                system|python|models|units) ;;
                *) echo "unknown stage '$stage' (expected system, python, models or units)" >&2; exit 64 ;;
            esac
            ;;
    esac

    # A full install on a board whose cores are off sets the power mode and
    # starts again; a stage, a pack and --check still refuse.
    if [ "$mode" = install ] && [ "$FROM_PACK" != 1 ] && cores_are_off; then
        local problems
        problems="$(preflight_problems | grep -v 'processor cores are switched off' || true)"
        if [ -n "$problems" ]; then
            echo "This machine cannot be set up by this script:" >&2
            echo "$problems" | sed 's/^/  - /' >&2
            echo "Nothing was changed." >&2
            exit 1
        fi
        set +e
        ( set -e; set_power_mode_and_reboot ) 2>&1 | tee -a "$LOG_FILE"
        status="${PIPESTATUS[0]}"
        set -e
        return "$status"
    fi

    require_preflight

    # A pipe rather than `exec > >(tee ...)`, so the script does not return
    # before the last lines are written. `|| status=$?` would switch off
    # `set -e` inside the subshell, hence set +e around it instead.
    set +e
    case "$mode" in
        from_pack) ( set -e; run_for_a_pack ) 2>&1 | tee -a "$LOG_FILE" ;;
        prepare) ( set -e; prepare ) 2>&1 | tee -a "$LOG_FILE" ;;
        tidy) ( set -e; tidy ) 2>&1 | tee -a "$LOG_FILE" ;;
        *) ( set -e; run_stages "$stage" ) 2>&1 | tee -a "$LOG_FILE" ;;
    esac
    status="${PIPESTATUS[0]}"
    set -e
    return "$status"
}

# Tests source this file to call the stages against a stand-in board.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
