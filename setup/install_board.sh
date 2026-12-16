#!/usr/bin/env bash
# Set up a new Jetson so the app can run: system packages, the Python
# environment, the models, the microphone's tuning tool and the systemd units.
#
# Run it on the board, in a terminal, after ops/deploy.sh has copied the repo.
# From the Mac that is:
#
#   ssh -t jetson-nx LedgerAI/setup/install_board.sh
#
#   setup/install_board.sh                     run every stage, then the check
#   setup/install_board.sh --model 4b|7b|1.5b  which language model to install
#   setup/install_board.sh --check             change nothing; report what is and is not in place
#   setup/install_board.sh --stage NAME        run one stage: system, python, models or units
#   setup/install_board.sh --render-units DIR  write the filled-in unit files to DIR; installs nothing
#
# Run it as the account the app will run under, not as root. It asks for the
# sudo password (stages system and units) and, when a terminal is attached and
# no model has been chosen yet, which language model to download. 4b is
# Qwen3-4B-Instruct-2507 and 7b is Qwen2.5-7B, both for an Orin NX 16 GB.
# 1.5b is Qwen2.5-1.5B, for a board with 8 GB. With no terminal it
# installs 4b. It is safe to run again: a
# stage that is already done is quick, and a stage that failed can be
# repeated on its own with --stage. Pass --model to change the model.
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

# The LLM engine and onnxruntime: NVIDIA's Jetson builds. PyPI has packages
# with the same names that run on the CPU only, so these are installed from
# the Jetson index alone and their versions are fixed.
JETSON_INDEX="https://pypi.jetson-ai-lab.io/jp6/cu126"
JETSON_PACKAGES="llama-cpp-python==0.3.14 onnxruntime-gpu==1.23.0"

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
# 4b is the one installed when nobody is there to answer: on the Orin NX 16 GB
# it answers as well as 7b, the model before it, and sooner. 7b is still a
# choice there. 1.5b is for a board with 8 GB. The choice is written to
# models/$LLM_CHOICE_NAME and that is the file the app loads.
LLM_MODEL_FILE="Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
LLM_MODEL_URL="https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
LLM_MODEL_SHA256="2fde00ce69dd4899c70d020845e2638353015bba0fdf161b3eb965f2bca4464e"
LLM_MODEL_7B_FILE="Qwen2.5-7B-Instruct-Q4_K_M.gguf"
LLM_MODEL_7B_URL="https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/Qwen2.5-7B-Instruct-Q4_K_M.gguf"
LLM_MODEL_7B_SHA256="65b8fcd92af6b4fefa935c625d1ac27ea29dcb6ee14589c55a8f115ceaaa1423"
LLM_MODEL_1_5B_FILE="Qwen2.5-1.5B-Instruct-Q4_K_M.gguf"
LLM_MODEL_1_5B_URL="https://huggingface.co/bartowski/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/Qwen2.5-1.5B-Instruct-Q4_K_M.gguf"
LLM_MODEL_1_5B_SHA256="1adf0b11065d8ad2e8123ea110d1ec956dab4ab038eab665614adba04b6c3370"
LLM_CHOICE_NAME="llm_model"
# The small model that writes the phrase said while an answer is worked out
# ("Let me check the lease."; aura/llm/filler.py). It runs on the CPU, in a
# process of its own, beside whichever LLM the board was installed with.
# About 400 MB, from the publisher of the files above.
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
# Set by --model. Empty until the user chooses or a saved choice is read.
LLM_MODEL_PICK=""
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
# file's place under models/ is where aura/rag/documents.py looks for it.
OCR_DATA_FILE="tessdata/eng.traineddata"
OCR_DATA_URL="https://github.com/tesseract-ocr/tessdata_fast/raw/4.1.0/eng.traineddata"
OCR_DATA_SHA256="7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"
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

# System packages (Ubuntu names).
APT_PACKAGES="
    python3-venv python3-pip python3-dev build-essential cmake pkg-config git curl
    libsndfile1 libasound2-dev alsa-utils pulseaudio-utils ffmpeg
    bluez network-manager policykit-1 openssl avahi-daemon avahi-utils tzdata
    libusb-1.0-0 usbutils gpiod jetson-gpio-common
    unclutter xdotool x11-xserver-utils psmisc libglib2.0-bin openbox xloadimage libx11-6 libxfixes3
"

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
# BOOT_UNITS run once at boot and exit. They are installed and enabled the
# same way, but nothing restarts them.
BOOT_UNITS="xvf3800-tuning.service:setup/units/xvf3800-tuning.service.in aura-clocks.service:setup/units/aura-clocks.service.in aura-panel-light.service:setup/units/aura-panel-light.service.in"
# TIMED_UNITS: a timer and the unit it runs. The timer is enabled; the unit
# it runs has nothing to be enabled by.
TIMED_UNITS="aura-update-guard.timer:setup/units/aura-update-guard.timer.in aura-update-guard.service:setup/units/aura-update-guard.service.in"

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

# Free space needed in the home folder before installing (packages plus models).
MIN_FREE_GB=20

# ============================================================================

# AURA_REPO_DIR and AURA_VENV_DIR
source "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/boot/paths.sh"

VENV_PYTHON="$AURA_VENV_DIR/bin/python"
MODELS_DIR="$AURA_REPO_DIR/models"
LOG_FILE="$HOME/aura-install.log"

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
    for value in "$(id -un)" "$(id -gn)" "$HOME" "$AURA_REPO_DIR" "$AURA_VENV_DIR" "$GUARD_FILE" "$PANEL_LIGHT_FILE"; do
        if printf '%s' "$value" | grep -q '[[:space:]|&\\]'; then
            die "'$value' contains a space, '|', '&' or a backslash, which cannot be written into a unit file"
        fi
    done
    sed -e "s|@AURA_USER@|$(id -un)|g" \
        -e "s|@AURA_GROUP@|$(id -gn)|g" \
        -e "s|@AURA_UID@|$(id -u)|g" \
        -e "s|@AURA_HOME@|$HOME|g" \
        -e "s|@AURA_REPO_DIR@|$AURA_REPO_DIR|g" \
        -e "s|@AURA_VENV_DIR@|$AURA_VENV_DIR|g" \
        -e "s|@AURA_GUARD@|$GUARD_FILE|g" \
        -e "s|@AURA_PANEL_LIGHT@|$PANEL_LIGHT_FILE|g" \
        "$AURA_REPO_DIR/$template"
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
        if grep -q '^\[Install\]' "$AURA_REPO_DIR/${pair#*:}"; then echo "${pair%%:*}"; fi
    done
}

# Who owns a file, by name (GNU's stat, and the Mac's for the tests).
owner_of() {
    stat -c %U "$1" 2>/dev/null || stat -f %Su "$1" 2>/dev/null
}

# True if the update's way back is installed outside the tree, is the tree's own and is its owner's alone to change.
guard_is_installed() {
    [ -f "$GUARD_FILE" ] && [ -x "$GUARD_FILE" ] && cmp -s "$AURA_REPO_DIR/$GUARD_SOURCE" "$GUARD_FILE" \
        && [ "$(owner_of "$GUARD_FILE")" = "$GUARD_OWNER" ]
}

# The same of what makes the panel's pin an output.
panel_light_is_installed() {
    [ -f "$PANEL_LIGHT_FILE" ] && [ -x "$PANEL_LIGHT_FILE" ] && cmp -s "$AURA_REPO_DIR/$PANEL_LIGHT_SOURCE" "$PANEL_LIGHT_FILE" \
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
    echo "$(id -un) ALL=(root) NOPASSWD: $commands"
    commands=""
    for action in $APP_SYSTEMCTL_COMMANDS; do
        commands="$commands${commands:+, }$systemctl $action"
    done
    echo "# Lets the app run these itself (see APP_SYSTEMCTL_COMMANDS in setup/install_board.sh)."
    echo "$(id -un) ALL=(root) NOPASSWD: $commands"
}

# The polkit rule that lets the app's Wi-Fi page change network settings,
# and its Time zone page set the board's zone.
polkit_rule() {
    echo "# Written by setup/install_board.sh. Lets the app's Wi-Fi page scan and join networks,"
    echo "# and its Time zone page set the board's time zone."
    echo "[LedgerAI Wi-Fi page]"
    echo "Identity=unix-user:$(id -un)"
    echo "Action=$POLKIT_ACTIONS"
    echo "ResultAny=yes"
    echo "ResultInactive=yes"
    echo "ResultActive=yes"
    echo
    echo "[LedgerAI Time zone page]"
    echo "Identity=unix-user:$(id -un)"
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
        && grep -Eq "^[[:space:]]*AutomaticLogin[[:space:]]*=[[:space:]]*$(id -un)[[:space:]]*\$" "$GDM_CONFIG" 2>/dev/null
}

# Log this account in at boot. Other lines in the display manager's file,
# including a Wayland setting and its comments, are left as they are.
enable_automatic_login() {
    local account src tmp
    account="$(id -un)"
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
    busctl get-property org.freedesktop.Accounts "/org/freedesktop/Accounts/User$(id -u)" \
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
        note "$(id -un) is already logged in to Aura's session"
    else
        user="/org/freedesktop/Accounts/User$(id -u)"
        sudo busctl call org.freedesktop.Accounts "$user" org.freedesktop.Accounts.User SetSession s "$SESSION_NAME"
        sudo busctl call org.freedesktop.Accounts "$user" org.freedesktop.Accounts.User SetXSession s "$SESSION_NAME"
        note "$(id -un) is logged in to Aura's session, not the Ubuntu desktop, from the next boot"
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
    python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true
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

# Print one line per problem that makes this machine unsuitable. Prints nothing when all is well.
preflight_problems() {
    [ "$(id -u)" -ne 0 ] || echo "running as root; run it as the account the app will run under"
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
    [ "${free:-0}" -ge "$MIN_FREE_GB" ] || echo "only ${free:-0} GB free in $HOME; at least $MIN_FREE_GB GB is needed"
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

stage_system() {
    say "Stage system: packages, Whisper's GPU library, the microphone's tuning tool, groups, the sudo, polkit and udev rules, automatic login to Aura's session, and a boot without text (asks for the sudo password)"
    sudo apt-get update
    # shellcheck disable=SC2086
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y $APT_PACKAGES

    install_whisper_library
    install_mic_tool
    install_usb_sound_rule

    local group added=""
    for group in $ACCOUNT_GROUPS; do
        if getent group "$group" >/dev/null && ! id -nG | tr ' ' '\n' | grep -qx "$group"; then
            sudo usermod -aG "$group" "$(id -un)"
            added="$added $group"
        fi
    done
    if [ -n "$added" ]; then
        note "Added $(id -un) to:$added. This takes effect at the next login or reboot."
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
}

# ----------------------------------------------------------------------------
# Stage: python
# ----------------------------------------------------------------------------

stage_python() {
    say "Stage python: the environment at $AURA_VENV_DIR"
    if [ ! -x "$VENV_PYTHON" ]; then
        # The environment sees the system's packages, as it did when the screen's Qt came
        # from apt. Whether anything still needs them has not been tried.
        python3 -m venv --system-site-packages "$AURA_VENV_DIR"
    fi
    venv_pip install --upgrade pip setuptools wheel

    # Every later install is held to these, so nothing swaps one of them for PyPI's build.
    local constraints
    constraints="$(mktemp)"
    # shellcheck disable=SC2086
    printf '%s\n' "$NUMPY_REQUIREMENT" $JETSON_PACKAGES "$CTRANSLATE2_PACKAGE" "$TORCH_PACKAGE" > "$constraints"

    say "Jetson builds from $JETSON_INDEX"
    # --index-url, not --extra-index-url: with both indexes visible pip prefers
    # PyPI's build of the same version.
    # shellcheck disable=SC2086
    venv_pip install --index-url "$JETSON_INDEX" "$NUMPY_REQUIREMENT" $JETSON_PACKAGES
    venv_pip install --index-url "$CTRANSLATE2_INDEX" -c "$constraints" "$CTRANSLATE2_PACKAGE"

    say "torch (CPU build) from $TORCH_INDEX"
    venv_pip install --index-url "$TORCH_INDEX" -c "$constraints" "$TORCH_PACKAGE"

    say "Packages from PyPI"
    venv_pip install -c "$constraints" -r "$AURA_REPO_DIR/setup/requirements-board.txt"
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

    venv_pip freeze > "$AURA_VENV_DIR/installed-versions.txt"
    note "Exact versions recorded in $AURA_VENV_DIR/installed-versions.txt"

    say "Checking the environment"
    "$VENV_PYTHON" "$AURA_REPO_DIR/setup/check_board_env.py"
}

# ----------------------------------------------------------------------------
# Stage: models
# ----------------------------------------------------------------------------

# 4b, 7b or 1.5b, from a flag, a prompt answer or a saved file name.
normalize_model_pick() {
    case "$1" in
        1|4b|4B) printf '%s\n' 4b ;;
        2|7b|7B) printf '%s\n' 7b ;;
        3|1.5b|1.5B) printf '%s\n' 1.5b ;;
        *) return 1 ;;
    esac
}

llm_id_for_file() {
    case "$1" in
        "$LLM_MODEL_FILE") printf '%s\n' 4b ;;
        "$LLM_MODEL_7B_FILE") printf '%s\n' 7b ;;
        "$LLM_MODEL_1_5B_FILE") printf '%s\n' 1.5b ;;
        *) return 1 ;;
    esac
}

# $1 is 4b, 7b or 1.5b, $2 is file, url, sha256 or note.
llm_model_field() {
    case "$1:$2" in
        4b:file) printf '%s\n' "$LLM_MODEL_FILE" ;;
        4b:url) printf '%s\n' "$LLM_MODEL_URL" ;;
        4b:sha256) printf '%s\n' "$LLM_MODEL_SHA256" ;;
        4b:note) printf '%s\n' "about 2.5 GB, Orin NX 16 GB" ;;
        7b:file) printf '%s\n' "$LLM_MODEL_7B_FILE" ;;
        7b:url) printf '%s\n' "$LLM_MODEL_7B_URL" ;;
        7b:sha256) printf '%s\n' "$LLM_MODEL_7B_SHA256" ;;
        7b:note) printf '%s\n' "about 4.7 GB, Orin NX 16 GB" ;;
        1.5b:file) printf '%s\n' "$LLM_MODEL_1_5B_FILE" ;;
        1.5b:url) printf '%s\n' "$LLM_MODEL_1_5B_URL" ;;
        1.5b:sha256) printf '%s\n' "$LLM_MODEL_1_5B_SHA256" ;;
        1.5b:note) printf '%s\n' "about 1 GB, a board with 8 GB" ;;
        *) return 1 ;;
    esac
}

# Ask on the terminal. stdout is piped to the log, so the question goes
# straight to the terminal and the answer is read from there.
ask_llm_model() {
    local answer id
    {
        printf '\nWhich language model should this board run?\n'
        printf '  1) 4b    Qwen3-4B-Instruct-2507  about 2.5 GB   Orin NX 16 GB\n'
        printf '  2) 7b    Qwen2.5-7B              about 4.7 GB   Orin NX 16 GB, the model before; slower\n'
        printf '  3) 1.5b  Qwen2.5-1.5B            about 1 GB     a board with 8 GB\n'
        printf 'Choice [1]: '
    } >/dev/tty
    IFS= read -r answer </dev/tty || answer=""
    if [ -z "$answer" ]; then
        printf '%s\n' 4b
        return 0
    fi
    if id="$(normalize_model_pick "$answer")"; then
        printf '%s\n' "$id"
        return 0
    fi
    printf "unknown choice '%s' (expected 1, 4b, 2, 7b, 3 or 1.5b)\n" "$answer" >/dev/tty
    ask_llm_model
}

# Set LLM_SELECTED_FILE, _URL, _SHA256 and _NOTE from --model, the saved
# choice, or 4b. Prints a MISSING line and returns 1 when the saved
# choice names a file this installer does not know.
resolve_llm_model() {
    local id="" saved=""
    if [ -n "$LLM_MODEL_PICK" ]; then
        id="$LLM_MODEL_PICK"
    elif [ -f "$MODELS_DIR/$LLM_CHOICE_NAME" ]; then
        saved="$(tr -d '[:space:]' < "$MODELS_DIR/$LLM_CHOICE_NAME")"
        if ! id="$(llm_id_for_file "$saved")"; then
            echo "MISSING  $MODELS_DIR/$LLM_CHOICE_NAME names '$saved', which is not a model this installer knows"
            return 1
        fi
    else
        id="4b"
    fi
    LLM_SELECTED_FILE="$(llm_model_field "$id" file)"
    LLM_SELECTED_URL="$(llm_model_field "$id" url)"
    LLM_SELECTED_SHA256="$(llm_model_field "$id" sha256)"
    LLM_SELECTED_NOTE="$(llm_model_field "$id" note)"
}

# Decide, remember the file name, and leave LLM_SELECTED_* set for the download.
choose_llm_model() {
    local kept=0
    if [ -z "$LLM_MODEL_PICK" ] && [ -f "$MODELS_DIR/$LLM_CHOICE_NAME" ]; then
        kept=1
    elif [ -z "$LLM_MODEL_PICK" ]; then
        if [ -t 0 ]; then
            LLM_MODEL_PICK="$(ask_llm_model)"
        else
            LLM_MODEL_PICK="4b"
            note "No terminal, so the Orin NX model was chosen (4b, about 2.5 GB)."
            note "For a board with 8 GB, run: setup/install_board.sh --stage models --model 1.5b"
        fi
    fi
    resolve_llm_model || die "the saved model choice could not be read"
    mkdir -p "$MODELS_DIR"
    printf '%s\n' "$LLM_SELECTED_FILE" > "$MODELS_DIR/$LLM_CHOICE_NAME"
    if [ "$kept" = 1 ]; then
        note "Keeping the model chosen earlier: $LLM_SELECTED_FILE ($LLM_SELECTED_NOTE). Pass --model to change it."
    else
        note "Language model: $LLM_SELECTED_FILE ($LLM_SELECTED_NOTE)"
    fi
}

stage_models() {
    say "Stage models"
    [ -x "$VENV_PYTHON" ] || die "the Python environment is missing; run --stage python first"
    mkdir -p "$MODELS_DIR"
    choose_llm_model

    local target="$MODELS_DIR/$LLM_SELECTED_FILE"
    if [ -f "$target" ] && sha256_matches "$target" "$LLM_SELECTED_SHA256"; then
        note "LLM model already in place: $target"
    else
        note "Downloading the LLM model ($LLM_SELECTED_NOTE) to $target"
        fetch_verified "$LLM_SELECTED_URL" "$LLM_SELECTED_SHA256" "$target"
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

    install_voice
}

# ----------------------------------------------------------------------------
# Stage: units
# ----------------------------------------------------------------------------

stage_units() {
    say "Stage units: install and enable the systemd units (asks for the sudo password)"
    local rendered name timer
    rendered="$(mktemp -d)"
    render_units_into "$rendered"
    # The update's way back first: the app's unit names it, and must not be installed without it.
    sudo install -D -m 755 -o root -g root "$AURA_REPO_DIR/$GUARD_SOURCE" "$GUARD_FILE"
    note "Installed $GUARD_FILE (puts a pack of the update back that did not start; outside the tree, root's)"
    sudo install -D -m 755 -o root -g root "$AURA_REPO_DIR/$PANEL_LIGHT_SOURCE" "$PANEL_LIGHT_FILE"
    note "Installed $PANEL_LIGHT_FILE (makes header pin 7 an output at every start, for the panel's light; root's)"
    for name in $(unit_names); do
        sudo install -m 644 -o root -g root "$rendered/$name" "$SYSTEMD_DIR/$name"
        note "Installed $SYSTEMD_DIR/$name"
    done
    rm -rf "$rendered"
    sudo systemctl daemon-reload
    # shellcheck disable=SC2046
    sudo systemctl enable $(enabled_unit_names)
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
    echo "         account $(id -un), repo $AURA_REPO_DIR, environment $AURA_VENV_DIR"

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
    if id -nG "$(id -un)" | tr ' ' '\n' | grep -qx "$MIC_GROUP"; then
        echo "ok       $(id -un) is in the $MIC_GROUP group"
    else
        echo "MISSING  $(id -un) is not in the $MIC_GROUP group; run --stage system"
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
        if ! resolve_llm_model; then
            missing=1
            LLM_SELECTED_FILE="$LLM_MODEL_FILE"
            LLM_SELECTED_SHA256="$LLM_MODEL_SHA256"
        fi
        "$VENV_PYTHON" "$AURA_REPO_DIR/setup/check_board_env.py" --models \
            --llm-file "$MODELS_DIR/$LLM_SELECTED_FILE" --llm-sha256 "$LLM_SELECTED_SHA256" \
            --filler-file "$MODELS_DIR/$FILLER_MODEL_FILE" --filler-sha256 "$FILLER_MODEL_SHA256" \
            --lock-voice-file "$MODELS_DIR/$LOCK_VOICE_MODEL_FILE" --lock-voice-sha256 "$LOCK_VOICE_MODEL_SHA256" \
            --wake-word-file "$AURA_REPO_DIR/$WAKE_WORD_MODEL_DIR/$WAKE_WORD_MODEL_FILE" --wake-word-sha256 "$WAKE_WORD_MODEL_SHA256" \
            --ocr-data-file "$MODELS_DIR/$OCR_DATA_FILE" --ocr-data-sha256 "$OCR_DATA_SHA256" \
            --voice-program "$MODELS_DIR/$VOICE_DIR_NAME/$VOICE_PROGRAM_FILE" --voice-program-sha256 "${VOICE_PROGRAM_BUILD##*:}" \
            --voice-model "$MODELS_DIR/$VOICE_DIR_NAME/$VOICE_MODEL_FILE" --voice-model-sha256 "$VOICE_MODEL_SHA256" \
            --voice-tokenizer "$MODELS_DIR/$VOICE_DIR_NAME/$VOICE_TOKENIZER_FILE" --voice-tokenizer-sha256 "$VOICE_TOKENIZER_SHA256" \
            --whisper-model "$WHISPER_MODEL" --embedding-model "$EMBEDDING_MODEL" || missing=1
    else
        echo "MISSING  no Python environment at $AURA_VENV_DIR"
        missing=1
    fi

    say "Check: the update's way back, outside the tree"
    if guard_is_installed; then
        echo "ok       $GUARD_FILE is the tree's $GUARD_SOURCE, and $GUARD_OWNER's"
    elif [ ! -f "$GUARD_FILE" ]; then
        echo "MISSING  $GUARD_FILE (puts a pack of the update back that did not start; without it the tree's own copy does, which a pack can break); run --stage units"
        missing=1
    elif ! cmp -s "$AURA_REPO_DIR/$GUARD_SOURCE" "$GUARD_FILE"; then
        echo "MISSING  $GUARD_FILE differs from the tree's $GUARD_SOURCE; run --stage units"
        missing=1
    else
        echo "MISSING  $GUARD_FILE is $(owner_of "$GUARD_FILE")'s and not $GUARD_OWNER's, or cannot be run: a pack could change it; run --stage units"
        missing=1
    fi

    say "Check: the panel's light (header pin 7)"
    if panel_light_is_installed; then
        echo "ok       $PANEL_LIGHT_FILE is the tree's $PANEL_LIGHT_SOURCE, and $GUARD_OWNER's"
    elif [ ! -f "$PANEL_LIGHT_FILE" ]; then
        echo "MISSING  $PANEL_LIGHT_FILE (makes header pin 7 an output at every start; without it a panel whose light is wired to that pin is black); run --stage units"
        missing=1
    elif ! cmp -s "$AURA_REPO_DIR/$PANEL_LIGHT_SOURCE" "$PANEL_LIGHT_FILE"; then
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
    if id -nG "$(id -un)" | tr ' ' '\n' | grep -qx "$PANEL_LIGHT_GROUP"; then
        echo "ok       $(id -un) is in the $PANEL_LIGHT_GROUP group (the header's lines)"
    else
        echo "MISSING  $(id -un) is not in the $PANEL_LIGHT_GROUP group, so the app cannot put the panel's light out or on; run --stage system"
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
    if pkcheck --action-id "$POLKIT_ZONE_ACTION" --process $$ >/dev/null 2>&1; then
        echo "ok       setting the time zone (the Time zone page)"
    else
        echo "MISSING  setting the time zone (the Time zone page); run --stage system"
        missing=1
    fi
    if automatic_login_is_on; then
        echo "ok       $(id -un) is logged in to the desktop at boot"
    else
        echo "MISSING  $GDM_CONFIG does not log $(id -un) in at boot; run --stage system"
        missing=1
    fi

    say "Check: what is on the screen from power on"
    rendered="$(mktemp)"
    render_session > "$rendered"
    if ! cmp -s "$rendered" "$XSESSIONS_DIR/$SESSION_NAME.desktop"; then
        echo "MISSING  $XSESSIONS_DIR/$SESSION_NAME.desktop (Aura's session) is not installed or differs from the repo's; run --stage system"
        missing=1
    elif [ "$(account_session)" != "$SESSION_NAME" ]; then
        echo "MISSING  $(id -un) is logged in to the Ubuntu desktop, not Aura's session; run --stage system"
        missing=1
    else
        echo "ok       $(id -un) is logged in to Aura's session, with no desktop behind the app"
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

    echo
    if [ "$missing" = 0 ]; then
        echo "Everything is in place."
    else
        echo "Something is missing (lines marked MISSING above)."
    fi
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
    echo "#### install_board.sh ${only:+--stage $only }started $(date -u +%Y-%m-%dT%H:%M:%SZ) by $(id -un) in $AURA_REPO_DIR"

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
        run_check
        echo
        echo "Next: reboot the board (sudo reboot). The app starts at boot, and the group"
        echo "changes above take effect. Then, from the Mac: ops/status.sh"
    fi
}

main() {
    local mode=install stage="" render_dir="" status
    while [ $# -gt 0 ]; do
        case "$1" in
            --check) mode=check ;;
            --model)
                [ $# -ge 2 ] || usage
                if ! LLM_MODEL_PICK="$(normalize_model_pick "$2")"; then
                    echo "unknown model '$2' (expected 4b, 7b or 1.5b)" >&2
                    exit 64
                fi
                shift
                ;;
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
        stage)
            case "$stage" in
                system|python|models|units) ;;
                *) echo "unknown stage '$stage' (expected system, python, models or units)" >&2; exit 64 ;;
            esac
            ;;
    esac

    require_preflight

    # A pipe rather than `exec > >(tee ...)`, so the script does not return
    # before the last lines are written. `|| status=$?` would switch off
    # `set -e` inside the subshell, hence set +e around it instead.
    set +e
    ( set -e; run_stages "$stage" ) 2>&1 | tee -a "$LOG_FILE"
    status="${PIPESTATUS[0]}"
    set -e
    return "$status"
}

# Tests source this file to call the stages against a stand-in board.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    main "$@"
fi
