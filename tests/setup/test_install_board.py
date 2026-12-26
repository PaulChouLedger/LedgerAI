"""Tests for setup/install_board.sh and setup/check_board_env.py.

No board is needed. The install script is run against a stand-in: fake
`sudo`, `apt-get`, `systemctl`, `curl`, `python3` and friends on PATH record
what the script asked for, and the folders it would write under /etc are
pointed at a temporary folder. The sudo rule it writes is checked by the real
`visudo` when the machine has one.

Run:  .venv/bin/python -m pytest tests/setup -q

Limit: this proves the script's logic (the order of the stages, which package
comes from which index, what a failure leaves behind, what --check reports).
It does not prove that the packages install or that the models load on a real
Jetson; no test here downloads or imports any of them.
"""

import ast
import fnmatch
import getpass
import hashlib
import io
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from xml.etree import ElementTree

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "setup" / "install_board.sh"
CHECK_ENV = REPO / "setup" / "check_board_env.py"

JETSON_INDEX_HOST = "https://pypi.jetson-ai-lab.io/"
TORCH_CPU_INDEX = "https://download.pytorch.org/whl/cpu"
MODEL_BYTES = b"stand-in for the LLM model file\n"
FILLER_BYTES = b"stand-in for the small model that writes the phrase\n"
LOCK_VOICE_BYTES = b"stand-in for the model that tells one voice from another\n"
WAKE_WORD_BYTES = b"stand-in for the wake word model file\n"
OCR_DATA_BYTES = b"stand-in for Tesseract's data file\n"
PICTURE_MODEL_BYTES = b"stand-in for the reader of pictures\n"
PICTURE_SEES_BYTES = b"stand-in for the picture reader's seeing part\n"
LIBRARY_BYTES = b"stand-in for libctranslate2.so\n"
WEBP_BYTES = b"stand-in for Ubuntu 20.04's libwebp.so.6\n"
VOICE_PROGRAM_BYTES = b"#!/bin/sh\necho stand-in for the voice's program\n"
VOICE_MODEL_BYTES = b"stand-in for the voice's model\n"
VOICE_TOKENIZER_BYTES = b"stand-in for the voice model's tokenizer\n"
MIC_TOOL_FILES = ["xvf_host", "libcommand_map.so", "libdevice_usb.so"]
# NVIDIA's file for the fan of an Orin NX (nvfancontrol_p3767_0000.conf of nvidia-l4t-nvfancontrol 36.5.2), as the
# Orin NX has it, blank for blank, but for the notice at its top, which is NVIDIA's and stands here in other words.
NVIDIAS_FAN_FILE = (
    "#\n# (NVIDIA's notice: nine lines, each a comment)\n#\n"
    "\n"
    "POLLING_INTERVAL 2\n"
    "\n"
    "<FAN 1>\n"
    "\tTMARGIN ENABLED\n"
    "\tFAN_GOVERNOR cont {\n"
    "\t\tSTEP_SIZE 10\n"
    "\t}\n"
    "\tFAN_CONTROL close_loop {\n"
    "\t\tRPM_TOLERANCE 100\n"
    "\t}\n"
    "\tFAN_PROFILE quiet {\n"
    "\t\t#TEMP \tHYST\tPWM\tRPM\n"
    "\t\t0\t0\t255\t6000\n"
    "\t\t10\t0\t255\t6000\n"
    "\t\t11\t0\t187\t4000\n"
    "\t\t31\t0\t187\t4000\n"
    "\t\t70\t0 \t0\t0\n"
    "\t\t105\t0 \t0 \t0\n"
    "\t}\n"
    "\tFAN_PROFILE cool {\n"
    "\t\t#TEMP \tHYST\tPWM\tRPM\n"
    "\t\t0\t0\t255\t6000\n"
    "\t\t35\t0\t255\t6000\n"
    "\t\t70\t0 \t0\t0\n"
    "\t\t105\t0 \t0 \t0\n"
    "\t}\n"
    "\tTHERMAL_GROUP 0 {\n"
    "\t\tGROUP_MAX_TEMP 105\n"
    "\t\t#Thermal-Zone Coeffs Max-Temp\n"
    "\t\tCPU-therm 20,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0 0\n"
    "\t\tGPU-therm 20,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0 0\n"
    "\t\tSOC0-therm 20,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0 0\n"
    "\t\tSOC1-therm 20,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0 0\n"
    "\t\tSOC2-therm 20,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0 0\n"
    "\t}\n"
    "\tFAN_DEFAULT_CONTROL close_loop\n"
    "\tFAN_DEFAULT_PROFILE quiet\n"
    "\tFAN_DEFAULT_GOVERNOR cont\n"
    "\tKICKSTART_PWM 64\n"
)


def mic_tool_bytes(name: str) -> bytes:
    return f"stand-in for {name}\n".encode()


def mic_tool_setting() -> str:
    """XVF_HOST_FILES for the stand-in: the real names, with the checksums of the stand-in files."""
    return " ".join(f"{name}:{hashlib.sha256(mic_tool_bytes(name)).hexdigest()}" for name in MIC_TOOL_FILES)


def library_tarball(member: str) -> bytes:
    """A tarball laid out like the real one: ./lib/<library>, plus a file the script must not install."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, content in ((member, LIBRARY_BYTES), ("./bin/ct2-translator", b"not wanted\n")):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()

def webp_package(member: str = "./usr/lib/aarch64-linux-gnu/libwebp.so.6.0.2") -> bytes:
    """Ubuntu's package of libwebp.so.6, as the stand-in dpkg-deb unpacks it (a tarball): the library, the
    link Ubuntu makes to it, and its papers, of which only the library is installed."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, content in ((member, WEBP_BYTES), ("./usr/share/doc/libwebp6/copyright", b"not wanted\n")):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


def voice_archive(program: bytes = VOICE_PROGRAM_BYTES) -> bytes:
    """An archive laid out like Kyutai's: a folder named after it, with the program and its licence."""
    folder = f"{setting('VOICE_PROGRAM_ARCHIVE')}-{setting('VOICE_PROGRAM_BUILD').split(':')[0]}"
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for name, content, mode in ((setting("VOICE_PROGRAM_FILE"), program, 0o755), ("LICENSE", b"MIT\n", 0o644)):
            info = tarfile.TarInfo(f"{folder}/{name}")
            info.size, info.mode = len(content), mode
            tar.addfile(info, io.BytesIO(content))
    return buffer.getvalue()


FAKES = {
    "uname": """
if [ "$1" = "-m" ]; then cat "$FAKE_STATE/machine"; else exec /usr/bin/uname "$@"; fi
""",
    # The board's own python3: reports its version and creates the environment.
    "python3": """
echo "python3 $*" >> "$FAKE_STATE/calls.log"
case "$1" in
  -c) cat "$FAKE_STATE/python_version" ;;
  -m) for dir in "$@"; do :; done
      mkdir -p "$dir/bin" && cp "$FAKE_BIN/venv-python" "$dir/bin/python" ;;
esac
""",
    # The interpreter inside the environment: pip, the model downloads and check_board_env.py.
    "venv-python": """
echo "venv-python $*" >> "$FAKE_STATE/calls.log"
case "$*" in
  "-m pip show onnxruntime") [ -e "$FAKE_STATE/cpu_onnxruntime" ]; exit $? ;;
  "-m pip uninstall -y onnxruntime") rm -f "$FAKE_STATE/cpu_onnxruntime" ;;
  "-m pip freeze") echo "stand-in==1.0" ;;
  "-m pip wheel "*)
    if [ -e "$FAKE_STATE/pip_fails_on" ] && [[ "$*" == *"$(cat "$FAKE_STATE/pip_fails_on")"* ]]; then
      echo "ERROR: No matching distribution found" >&2
      exit 1
    fi
    echo "  with CMAKE_ARGS=${CMAKE_ARGS:-} and nvcc at $(command -v nvcc)" >> "$FAKE_STATE/calls.log"
    while [ $# -gt 1 ]; do if [ "$1" = "--wheel-dir" ]; then dir="$2"; fi; shift; done
    echo "the engine, built" > "$dir/llama_cpp_python-${1##*==}-py3-none-linux_aarch64.whl"
    ;;
  "-m pip install "*)
    if [ -e "$FAKE_STATE/pip_fails_on" ] && [[ "$*" == *"$(cat "$FAKE_STATE/pip_fails_on")"* ]]; then
      echo "ERROR: No matching distribution found" >&2
      exit 1
    fi
    if [ -e "$FAKE_STATE/pulls_cpu_onnxruntime" ] && [[ "$*" == *requirements-board.txt* ]]; then
      touch "$FAKE_STATE/cpu_onnxruntime"
    fi
    ;;
  -c*) echo "  with WHISPER_MODEL=${WHISPER_MODEL:-} EMBEDDING_MODEL=${EMBEDDING_MODEL:-}" >> "$FAKE_STATE/calls.log" ;;
  *check_board_env.py*)
    if [ -e "$FAKE_STATE/env_broken" ]; then echo "MISSING  import torch: stand-in"; exit 1; fi
    # The sign-in browser's import, without the library stage system brings: what the real check says.
    if [ ! -e "$FAKE_STATE/webp_on_the_board" ] && [[ "$*" != *--system-later* ]]; then
      echo "MISSING  import PySide6.QtWebEngineQuick: ImportError: libwebp.so.6: cannot open shared object file"; exit 1
    fi
    echo "-- every required item is in place"
    ;;
esac
exit 0
""",
    # `sudo -n -l` lists the account's rules; it changes nothing, so it is not logged.
    "sudo": """
if [ "$*" = "-n -l" ]; then cat "$FAKE_SUDOERS" 2>/dev/null; exit 0; fi
echo "sudo $*" >> "$FAKE_STATE/calls.log"
if [ -e "$FAKE_STATE/sudo_refuses" ]; then echo "sudo: 3 incorrect password attempts" >&2; exit 1; fi
while [[ "${1:-}" == *=* ]]; do export "$1"; shift; done
exec "$@"
""",
    "apt-get": """
echo "apt-get $*" >> "$FAKE_STATE/calls.log"
if [ "$1" = install ]; then
  shift
  for package in "$@"; do
    case "$package" in -*) ;; *) echo "$package" >> "$FAKE_STATE/apt_installed" ;; esac
  done
fi
""",
    "dpkg-query": """
for package in "$@"; do :; done
grep -qx -- "$package" "$FAKE_STATE/apt_installed" 2>/dev/null || exit 1
case "$*" in
  *Version*) awk -v name="$package" '$1 == name {print $2}' "$FAKE_STATE/apt_versions" 2>/dev/null | tail -1 ;;
  *) printf 'install ok installed' ;;
esac
""",
    # A package here is a tarball, which `dpkg-deb -x` unpacks as dpkg-deb unpacks a package.
    "dpkg-deb": """
echo "dpkg-deb $*" >> "$FAKE_STATE/calls.log"
[ "$1" = -x ] || exit 2
mkdir -p "$3" && tar -xzf "$2" -C "$3"
""",
    # Debian's comparison of versions, for the plain versions these tests give.
    "dpkg": """
[ "$1" = --compare-versions ] || exit 2
[ "$3" = ge ] || exit 2
[ "$(printf '%s\\n%s\\n' "$2" "$4" | sort -V | head -1)" = "$4" ]
""",
    "getent": """
[ "$1" = group ] && grep -qx -- "$2" "$FAKE_STATE/groups"
""",
    # usermod -aG GROUP ACCOUNT; `id -nG ACCOUNT` then lists the group, as on a real machine.
    "usermod": """
echo "usermod $*" >> "$FAKE_STATE/calls.log"
echo "$2" >> "$FAKE_STATE/added_groups"
""",
    # As root, when a test says so: the process is root (`id -u`) and every other answer is the machine's.
    "id": """
if [ "$1" = "-nG" ] && [ $# -eq 2 ]; then
  echo "$(/usr/bin/id -nG "$2") $(cat "$FAKE_STATE/added_groups" 2>/dev/null | tr '\\n' ' ')"
elif [ "$*" = "-u" ] && [ -e "$FAKE_STATE/as_root" ]; then
  echo 0
else
  exec /usr/bin/id "$@"
fi
""",
    # The cards PulseAudio has, when the account's PulseAudio runs and a test says which.
    "pactl": """
cat "$FAKE_STATE/pulseaudio_cards" 2>/dev/null
exit 0
""",
    # The kernel's log of the start the board runs from, when a test says what is in it.
    "journalctl": """
cat "$FAKE_STATE/kernel_log" 2>/dev/null
exit 0
""",
    # `udevadm info` reads and changes nothing, so it is not logged. A sound card is marked as not
    # PulseAudio's once the rules were applied to the sound cards (`trigger`) with the rule's file there.
    "udevadm": """
if [ "$1" = info ]; then
  [ -e "$FAKE_STATE/sound_cards_marked" ] && echo "PULSE_IGNORE=1"
  exit 0
fi
echo "udevadm $*" >> "$FAKE_STATE/calls.log"
if [[ "$*" == "trigger --subsystem-match=sound"* ]] && [ -e "$FAKE_USB_SOUND_RULE" ]; then
  touch "$FAKE_STATE/sound_cards_marked"
fi
# The rules applied to the NVMe disks: each is given the wait the rule's file has, as udev writes it.
if [[ "$*" == "trigger --subsystem-match=block --sysname-match=nvme*"* ]] && [ -e "$FAKE_DISK_WAIT_RULE" ]; then
  wait="$(sed -n 's/.*KERNEL=="nvme[*]".*ATTR{queue[/]io_timeout}="\\([0-9]*\\)".*/\\1/p' "$FAKE_DISK_WAIT_RULE")"
  for disk in "$FAKE_BLOCK_DIR"/nvme*/queue/io_timeout; do
    if [ -n "$wait" ] && [ -e "$disk" ]; then echo "$wait" > "$disk"; fi
  done
fi
""",
    # The microphone is on USB when the test says so.
    "lsusb": """
[ -e "$FAKE_STATE/microphone_plugged_in" ]
""",
    # polkit says yes to an action that an entry of the rule file names, as its local authority does.
    "pkcheck": """
action=""
while [ $# -gt 0 ]; do
  if [ "$1" = "--action-id" ]; then action="$2"; fi
  shift
done
set -f
for named in $(grep '^Action=' "$FAKE_POLKIT_FILE" 2>/dev/null | cut -d= -f2- | tr ';' ' '); do
  case "$action" in $named) exit 0 ;; esac
done
exit 1
""",
    # Checks the rule for real when the machine has visudo.
    "visudo": """
echo "visudo $*" >> "$FAKE_STATE/calls.log"
if [ -e "$FAKE_STATE/visudo_rejects" ]; then echo "syntax error" >&2; exit 1; fi
if [ -x /usr/sbin/visudo ]; then exec /usr/sbin/visudo "$@"; fi
""",
    # install -m MODE -o OWNER -g GROUP SOURCE TARGET, without needing root.
    "install": """
echo "install $*" >> "$FAKE_STATE/calls.log"
if [ "$1" = -d ]; then mkdir -p "${@: -1}"; exit; fi
while [ $# -gt 2 ]; do shift; done
mkdir -p "$(dirname "$2")" && cp "$1" "$2"
""",
    "systemctl": """
echo "systemctl $*" >> "$FAKE_STATE/calls.log"
case "$1" in
  enable) shift; for unit in "$@"; do touch "$FAKE_STATE/enabled_$unit"; done ;;
  is-enabled) if [ -e "$FAKE_STATE/enabled_$2" ]; then echo enabled; else echo disabled; exit 1; fi ;;
  is-active)
    if [[ "$*" == *nvfancontrol.service* ]]; then [ -s "$FAKE_STATE/fan_daemon" ]; exit $?; fi
    echo inactive; exit 3 ;;
  # The fan's daemon, as NVIDIA's is: it follows the profile its status file names, and the one its
  # file names only when there is no status. A test may say which profile it ends at once with, or
  # that it ends again and again (systemd starts it anew each time, as another process).
  show)
    if [[ "$*" == *nvfancontrol.service*MainPID* ]]; then
      if [ -e "$FAKE_STATE/fan_daemon_keeps_ending" ] && [ -s "$FAKE_STATE/fan_daemon" ]; then
        echo $(( $(cat "$FAKE_STATE/fan_daemon") + 1 )) > "$FAKE_STATE/fan_daemon"
      fi
      cat "$FAKE_STATE/fan_daemon" 2>/dev/null || echo 0
    fi ;;
  stop) if [ "$2" = nvfancontrol.service ]; then rm -f "$FAKE_STATE/fan_daemon"; fi ;;
  start)
    if [ "$2" = nvfancontrol.service ]; then
      follows="$(sed -n 's/^FAN1:FAN_PROFILE://p' "$FAKE_FAN_STATUS" 2>/dev/null)"
      if [ -z "$follows" ]; then
        follows="$(sed -n 's/^[[:space:]]*FAN_DEFAULT_PROFILE[[:space:]]*//p' "$FAKE_FAN_CONFIG")"
      fi
      if [ "$follows" = "$(cat "$FAKE_STATE/fan_daemon_ends_with" 2>/dev/null)" ]; then exit 0; fi
      mkdir -p "$(dirname "$FAKE_FAN_STATUS")"
      printf 'FAN1:FAN_PROFILE:%s\nFAN1:FAN_GOVERNOR:cont\nFAN1:FAN_CONTROL:close_loop\n' "$follows" > "$FAKE_FAN_STATUS"
      echo 4711 > "$FAKE_STATE/fan_daemon"
    fi ;;
  restart)
    # The unit that makes header pin 7 an output leaves a note of what it found, for --check.
    if [ "$2" = aura-panel-light.service ]; then
      mkdir -p "$(dirname "$FAKE_PANEL_NOTE")"
      if [ -e "$FAKE_STATE/pin_7_is_not_that_pad" ]; then
        printf '%s\\n' "drives=no" "what=the register at 0x02448030 reads 0x00000000, which is not how the kernel says soc_gpio59_pac6 is set: it is not that pad's, and nothing changed" \\
          "kernel=enable-input=1 pull=2 tristate=1" "lit=no" "uptime=9.02" > "$FAKE_PANEL_NOTE"
        exit 1
      fi
      printf '%s\\n' "drives=yes" "what=0x0000000a written at 0x02448030, where 0x0000005a was" \\
        "kernel=enable-input=0 pull=2 tristate=0" "lit=$(cat "$FAKE_STATE/panel_line" 2>/dev/null || echo yes)" "uptime=9.02" > "$FAKE_PANEL_NOTE"
    fi ;;
esac
""",
    # Asked which profile it follows, NVIDIA's daemon says what its status file has. It reads and changes nothing.
    "nvfancontrol": """
if [ "$1" = "-q" ]; then cat "$FAKE_STATE/fan_says" 2>/dev/null || cat "$FAKE_FAN_STATUS" 2>/dev/null; fi
exit 0
""",
    "curl": """
echo "curl $*" >> "$FAKE_STATE/calls.log"
if [ -e "$FAKE_STATE/offline" ]; then echo "curl: (6) Could not resolve host" >&2; exit 6; fi
while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; url="$1"; shift; done
case "$url" in
  */pocket-tts-*.tar.gz) cat "$FAKE_STATE/voice_archive" > "$out" ;;
  */libwebp6_*.deb) cat "$FAKE_STATE/webp_package" > "$out" ;;
  */model.safetensors) cat "$FAKE_STATE/voice_model" > "$out" ;;
  */tokenizer.json) cat "$FAKE_STATE/voice_tokenizer" > "$out" ;;
  *.tar.gz) cat "$FAKE_STATE/library_tarball" > "$out" ;;
  */host_control/jetson/*) cat "$FAKE_STATE/mic_tool/$(basename "$url")" > "$out" ;;
  *.traineddata) cat "$FAKE_STATE/ocr_data" > "$out" ;;
  */Qwen2.5-0.5B-*) cat "$FAKE_STATE/filler_model" > "$out" ;;
  */wespeaker_*.onnx) cat "$FAKE_STATE/lock_voice_model" > "$out" ;;
  */LightOnOCR-2-1B-Q8_0.gguf) cat "$FAKE_STATE/picture_model" > "$out" ;;
  */mmproj-LightOnOCR-2-1B-Q8_0.gguf) cat "$FAKE_STATE/picture_sees" > "$out" ;;
  *) cat "$FAKE_STATE/download_content" > "$out" ;;
esac
""",
    "ldconfig": """
echo "ldconfig $*" >> "$FAKE_STATE/calls.log"
""",
    # Says the board's power mode the way NVIDIA's tool does, when the test has given it one.
    # `-m NUMBER` sets it for the next start; the cores stay as they are until a test turns them on.
    "nvpmodel": """
echo "nvpmodel $*" >> "$FAKE_STATE/calls.log"
if [ "$1" = "-q" ]; then
  [ -e "$FAKE_STATE/power_mode" ] || exit 1
  echo "NV Power Mode: $(cat "$FAKE_STATE/power_mode")"
  echo 2
  exit 0
fi
if [ "$1" = "-m" ]; then
  echo "MAXN" > "$FAKE_STATE/power_mode"
  exit 0
fi
exit 1
""",
    "reboot": """
echo "reboot $*" >> "$FAKE_STATE/calls.log"
""",
    "runuser": """
echo "runuser $*" >> "$FAKE_STATE/calls.log"
[ "$1" = "-u" ] && shift 2
[ "${1:-}" = "--" ] && shift
exec "$@"
""",
    # The accounts service: keeps the session the account is logged in to.
    "busctl": """
case "$1" in
  get-property) printf 's "%s"\\n' "$(cat "$FAKE_STATE/account_session" 2>/dev/null)" ;;
  call) echo "busctl $*" >> "$FAKE_STATE/calls.log"
        for session in "$@"; do :; done
        printf '%s' "$session" > "$FAKE_STATE/account_session" ;;
esac
""",
    "sha256sum": """
if command -v shasum >/dev/null 2>&1; then exec shasum -a 256 "$@"; fi
exec /usr/bin/sha256sum "$@"
""",
}


class Board:
    """A stand-in board: a copy of the files the script needs, a home folder and fake commands."""

    def __init__(self, tmp: Path):
        self.repo = tmp / "AnyFolderName"
        self.home = tmp / "home"
        self.etc = tmp / "etc"
        self.state = tmp / "state"
        self.bin = tmp / "bin"
        for folder in (self.home, self.etc, self.state, self.bin, self.etc / "cuda" / "bin"):
            folder.mkdir(parents=True)
        nvcc = self.etc / "cuda" / "bin" / "nvcc"          # CUDA's compiler, which the LLM engine is built with
        nvcc.write_text("#!/bin/sh\n")
        nvcc.chmod(0o755)

        shutil.copytree(REPO / "setup", self.repo / "setup")
        (self.repo / "boot").mkdir()
        shutil.copy(REPO / "boot" / "paths.sh", self.repo / "boot" / "paths.sh")
        shutil.copy(REPO / "boot" / "aura_session.sh", self.repo / "boot" / "aura_session.sh")
        (self.repo / "aura" / "device").mkdir(parents=True)
        shutil.copy(REPO / "aura" / "device" / "update_key.pub", self.repo / "aura" / "device" / "update_key.pub")
        shutil.copy(REPO / "aura" / "device" / "wifi.py", self.repo / "aura" / "device" / "wifi.py")
        shutil.copy(REPO / "aura" / "device" / "upload.py", self.repo / "aura" / "device" / "upload.py")
        (self.repo / "aura" / "screen").mkdir(parents=True)
        shutil.copy(REPO / "aura" / "screen" / "RestorePage.qml", self.repo / "aura" / "screen" / "RestorePage.qml")
        shutil.copytree(REPO / "aura" / "screen" / "AuraKit", self.repo / "aura" / "screen" / "AuraKit")
        shutil.copytree(REPO / "aura" / "screen" / "LiquidGlass", self.repo / "aura" / "screen" / "LiquidGlass")
        # Put there by a hand at the factory, before the puck leaves: a pack does not carry it.
        (self.repo / ".env").write_text("TELEGRAM_BOT_TOKEN=123456:made-up-for-the-test\n"
                                        "TELEGRAM_BACKUP_BOT_TOKEN=654321:made-up-backup-for-the-test\n")
        (self.repo / ".env").chmod(0o600)

        for name, body in FAKES.items():
            path = self.bin / name
            path.write_text("#!/bin/bash\n" + body.lstrip("\n"))
            path.chmod(path.stat().st_mode | stat.S_IEXEC)

        # A Jetson with JetPack 6.2, Python 3.10 and the usual groups.
        (self.state / "machine").write_text("aarch64\n")
        (self.state / "python_version").write_text("3.10\n")
        (self.state / "groups").write_text("audio\nvideo\nsystemd-journal\ngpio\n")
        (self.state / "download_content").write_bytes(MODEL_BYTES)
        (self.state / "ocr_data").write_bytes(OCR_DATA_BYTES)
        (self.state / "filler_model").write_bytes(FILLER_BYTES)
        (self.state / "lock_voice_model").write_bytes(LOCK_VOICE_BYTES)
        (self.state / "picture_model").write_bytes(PICTURE_MODEL_BYTES)
        (self.state / "picture_sees").write_bytes(PICTURE_SEES_BYTES)
        self.voice_archive = voice_archive()
        (self.state / "voice_archive").write_bytes(self.voice_archive)
        (self.state / "voice_model").write_bytes(VOICE_MODEL_BYTES)
        (self.state / "voice_tokenizer").write_bytes(VOICE_TOKENIZER_BYTES)
        self.library_name = f"libctranslate2.so.{setting('CTRANSLATE2_VERSION')}"
        self.tarball = library_tarball(f"./lib/{self.library_name}")
        (self.state / "library_tarball").write_bytes(self.tarball)
        self.webp = webp_package()
        (self.state / "webp_on_the_board").touch()
        self.webp_sha256 = hashlib.sha256(self.webp).hexdigest()
        (self.state / "webp_package").write_bytes(self.webp)
        (self.state / "mic_tool").mkdir()
        for name in MIC_TOOL_FILES:
            (self.state / "mic_tool" / name).write_bytes(mic_tool_bytes(name))
        (self.etc / "nv_tegra_release").write_text(
            "# R36 (release), REVISION: 4.3, GCID: 38968081, BOARD: generic, EABI: aarch64, DATE: Wed Jan  8 01:49:37 UTC 2025\n"
        )
        # Six processor cores, all switched on, as the kernel lists them.
        self.cpu = self.etc / "cpu"
        self.cpu.mkdir()
        (self.cpu / "present").write_text("0-5\n")
        (self.cpu / "online").write_text("0-5\n")
        (self.etc / "nvpmodel.conf").write_text("< POWER_MODEL ID=0 NAME=MAXN >\n")
        self.install_resume = self.etc / "usr-local-lib-aura" / "install_resume"
        self.install_resume_state = self.etc / "var-lib-aura" / "install_resume"
        self.install_resume_sudoers = self.etc / "sudoers.d" / "90-aura-install-resume"

        self.venv = self.home / environment_name(self.repo)
        self.units_dir = self.etc / "systemd"
        self.guard = self.etc / "usr-local-lib-aura" / "update_guard"       # the update's way back, outside the tree
        self.apply = self.etc / "usr-local-lib-aura" / "apply"              # brings what is installed in line with a pack, as root
        self.apply_key = self.etc / "usr-local-lib-aura" / "update_key.pub"
        self.staged = self.etc / "usr-local-lib-aura" / "staged"           # a pack's way back, until the pack is proven
        self.promote = self.etc / "usr-local-lib-aura" / "promote"          # puts it in place then, as root
        self.installed_list = self.etc / "var-lib-aura" / "installed.list"
        self.start = self.etc / "usr-local-lib-aura" / "start"              # the tree's boot script, or the restore page
        self.recovery_sh = self.etc / "usr-local-lib-aura" / "recovery.sh"
        self.recovery_py = self.etc / "usr-local-lib-aura" / "recovery.py"
        self.recovery_page = self.etc / "usr-local-lib-aura" / "recovery_page.py"
        self.recovery_watch = self.etc / "usr-local-lib-aura" / "recovery_watch"
        self.recovery_url = self.etc / "usr-local-lib-aura" / "update_url"
        self.recovery_screen = self.etc / "usr-local-lib-aura" / "screen"
        self.runuser = self.etc / "usr-sbin" / "runuser"                    # the board's, which apply runs the account's part with
        self.runuser.parent.mkdir(parents=True)
        self.runuser.write_text("#!/bin/sh\n")
        self.runuser.chmod(0o755)
        self.runuser_link = self.etc / "usr-local-bin" / "runuser"          # where an apply of before finds it
        self.guard_owner = getpass.getuser()        # root on a board; the stand-in's copy is the test's own account's
        self.panel_light = self.etc / "usr-local-lib-aura" / "panel_light"      # makes header pin 7 an output, as root
        self.panel_note = self.etc / "run" / "aura-panel-light"     # what it found at this start of the board
        self.sudoers = self.etc / "sudoers.d" / "ledgerai-ops"
        self.polkit = self.etc / "polkit-1" / "localauthority" / "50-local.d" / "50-ledgerai-network.pkla"
        self.gdm = self.etc / "gdm3" / "custom.conf"
        self.session = self.etc / "xsessions" / "aura.desktop"
        self.session_rc = self.home / ".xsessionrc"
        self.boot_config = self.etc / "boot" / "extlinux" / "extlinux.conf"
        self.running_command_line = self.etc / "cmdline"       # what the running kernel was started with: not there until a test writes it
        self.disk_awake_read = self.etc / "default_ps_max_latency_us"       # what the disk's driver says it was given, likewise
        self.mic_tool_dir = self.etc / "opt" / "xvf_host"
        self.udev = self.etc / "udev" / "rules.d" / "70-ledgerai-xvf3800.rules"
        self.usb_sound_udev = self.etc / "udev" / "rules.d" / "71-ledgerai-usb-sound.rules"
        # The disk, as the kernel lists it: it waits thirty seconds for a read, until it is told otherwise.
        self.disk_wait_udev = self.etc / "udev" / "rules.d" / "72-ledgerai-nvme-wait.rules"
        self.block = self.etc / "block"
        self.disk_wait = self.block / "nvme0n1" / "queue" / "io_timeout"
        self.disk_wait.parent.mkdir(parents=True)
        self.disk_wait.write_text("30000\n")
        (self.block / "zram0" / "queue").mkdir(parents=True)       # no disk of that kind, and it has no wait
        self.disk_wait_read = self.etc / "nvme_core_io_timeout"     # what the disk's driver says it was given: not there until a test writes it
        # The fan, as a board has it when it is flashed: a link to NVIDIA's own file for the module, and
        # NVIDIA's daemon running, which follows the profile "quiet" and has noted so.
        self.nvidias_fan_file = self.etc / "nvpower" / "nvfancontrol" / "nvfancontrol_p3767_0000.conf"
        self.nvidias_fan_file.parent.mkdir(parents=True)
        self.nvidias_fan_file.write_text(NVIDIAS_FAN_FILE)
        self.fan_config = self.etc / "nvfancontrol.conf"
        self.fan_config.symlink_to(self.nvidias_fan_file)
        self.fan_kept = self.etc / "nvfancontrol.conf.before-aura"
        self.fan_status = self.etc / "var-lib-nvfancontrol" / "status"
        self.fan_status.parent.mkdir()
        self.fan_status.write_text("FAN1:FAN_PROFILE:quiet\nFAN1:FAN_GOVERNOR:cont\nFAN1:FAN_CONTROL:close_loop\n")
        (self.state / "fan_daemon").write_text("760\n")
        # The kernel's list of sound cards: none until a test plugs them in.
        self.asound = self.etc / "asound"
        self.asound.mkdir()
        self.lib_dir = self.etc / "lib"
        self.library = self.lib_dir / self.library_name
        self.model = self.repo / "models" / setting("LLM_MODEL_FILE")
        # The wake word's model is in git: it is on the board with the code, before any stage is run.
        self.wake_word_model = self.repo / setting("WAKE_WORD_MODEL_DIR") / setting("WAKE_WORD_MODEL_FILE")
        self.wake_word_model.parent.mkdir(parents=True)
        self.wake_word_model.write_bytes(WAKE_WORD_BYTES)
        self.ocr_data = self.repo / "models" / setting("OCR_DATA_FILE")
        self.filler_model = self.repo / "models" / setting("FILLER_MODEL_FILE")
        self.lock_voice_model = self.repo / "models" / setting("LOCK_VOICE_MODEL_FILE")
        self.picture_model = self.repo / "models" / setting("PICTURE_MODEL_FILE")
        self.picture_sees = self.repo / "models" / setting("PICTURE_SEES_FILE")
        self.voice_dir = self.repo / "models" / setting("VOICE_DIR_NAME")
        self.voice_program = self.voice_dir / setting("VOICE_PROGRAM_FILE")
        self.voice_model = self.voice_dir / setting("VOICE_MODEL_FILE")
        self.voice_tokenizer = self.voice_dir / setting("VOICE_TOKENIZER_FILE")
        self.log = self.home / "aura-install.log"

    def voice_build(self) -> str:
        """VOICE_PROGRAM_BUILD for the stand-in: the board's platform, with the checksums of the stand-in archive and program."""
        platform = setting("VOICE_PROGRAM_BUILD").split(":")[0]
        return f"{platform}:{hashlib.sha256(self.voice_archive).hexdigest()}:{hashlib.sha256(VOICE_PROGRAM_BYTES).hexdigest()}"

    def flag(self, name: str, text: str = "") -> None:
        (self.state / name).write_text(text)

    def run(self, *args: str, more: dict | None = None) -> subprocess.CompletedProcess:
        # The script's settings are plain shell variables, so the stand-in
        # locations are set after sourcing it, the way the script itself would.
        program = f"""
            source "{self.repo}/setup/install_board.sh"
            L4T_RELEASE_FILE="{self.etc}/nv_tegra_release"
            CUDA_DIR="{self.etc}/cuda"
            CPU_DIR="{self.cpu}"
            POWER_MODES_FILE="{self.etc}/nvpmodel.conf"
            INSTALL_RESUME_FILE="{self.install_resume}"
            INSTALL_RESUME_STATE="{self.install_resume_state}"
            INSTALL_RESUME_SUDOERS="{self.install_resume_sudoers}"
            SYSTEMD_DIR="{self.units_dir}"
            GUARD_FILE="{self.guard}"
            GUARD_OWNER="{self.guard_owner}"
            APPLY_FILE="{self.apply}"
            APPLY_KEY_FILE="{self.apply_key}"
            STAGED_DIR="{self.staged}"
            INSTALLED_LIST="{self.installed_list}"
            RUNUSER_FILE="{self.runuser}"
            RUNUSER_LINK="{self.runuser_link}"
            PROMOTE_FILE="{self.promote}"
            START_FILE="{self.start}"
            RECOVERY_SH_FILE="{self.recovery_sh}"
            RECOVERY_PY_FILE="{self.recovery_py}"
            RECOVERY_PAGE_FILE="{self.recovery_page}"
            RECOVERY_WATCH_FILE="{self.recovery_watch}"
            RECOVERY_URL_FILE="{self.recovery_url}"
            RECOVERY_SCREEN_DIR="{self.recovery_screen}"
            PANEL_LIGHT_FILE="{self.panel_light}"
            PANEL_LIGHT_NOTE="{self.panel_note}"
            SUDOERS_FILE="{self.sudoers}"
            POLKIT_FILE="{self.polkit}"
            GDM_CONFIG="{self.gdm}"
            XSESSIONS_DIR="{self.session.parent}"
            BOOT_CONFIG="{self.boot_config}"
            RUNNING_COMMAND_LINE="{self.running_command_line}"
            DISK_AWAKE_READ="{self.disk_awake_read}"
            XVF_HOST_DIR="{self.mic_tool_dir}"
            XVF_HOST_FILES="{mic_tool_setting()}"
            MIC_UDEV_FILE="{self.udev}"
            USB_SOUND_UDEV_FILE="{self.usb_sound_udev}"
            DISK_WAIT_UDEV_FILE="{self.disk_wait_udev}"
            DISK_WAIT_READ="{self.disk_wait_read}"
            BLOCK_DIR="{self.block}"
            FAN_CONFIG="{self.fan_config}"
            FAN_STATUS="{self.fan_status}"
            FAN_SETTLES_S=0
            ASOUND_DIR="{self.asound}"
            NATIVE_LIB_DIR="{self.lib_dir}"
            CTRANSLATE2_LIB_SHA256="{hashlib.sha256(self.tarball).hexdigest()}"
            WEBP_LIB_SHA256="{self.webp_sha256}"
            MIN_FREE_GB=0
            SYSTEM_PYTHON="{self.bin}/python3"
            LLM_MODEL_SHA256="{hashlib.sha256(MODEL_BYTES).hexdigest()}"
            FILLER_MODEL_SHA256="{hashlib.sha256(FILLER_BYTES).hexdigest()}"
            LOCK_VOICE_MODEL_SHA256="{hashlib.sha256(LOCK_VOICE_BYTES).hexdigest()}"
            WAKE_WORD_MODEL_SHA256="{hashlib.sha256(WAKE_WORD_BYTES).hexdigest()}"
            OCR_DATA_SHA256="{hashlib.sha256(OCR_DATA_BYTES).hexdigest()}"
            PICTURE_MODEL_SHA256="{hashlib.sha256(PICTURE_MODEL_BYTES).hexdigest()}"
            PICTURE_SEES_SHA256="{hashlib.sha256(PICTURE_SEES_BYTES).hexdigest()}"
            VOICE_PROGRAM_BUILD="{self.voice_build()}"
            VOICE_MODEL_SHA256="{hashlib.sha256(VOICE_MODEL_BYTES).hexdigest()}"
            VOICE_TOKENIZER_SHA256="{hashlib.sha256(VOICE_TOKENIZER_BYTES).hexdigest()}"
            [ -z "${{FAKE_APT_UPGRADES+x}}" ] || APT_UPGRADES="$FAKE_APT_UPGRADES"
            main "$@"
        """
        env = {
            "PATH": f"{self.bin}:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(self.home),
            "FAKE_STATE": str(self.state),
            "FAKE_BIN": str(self.bin),
            "FAKE_SUDOERS": str(self.sudoers),
            "FAKE_POLKIT_FILE": str(self.polkit),
            "FAKE_USB_SOUND_RULE": str(self.usb_sound_udev),
            "FAKE_DISK_WAIT_RULE": str(self.disk_wait_udev),
            "FAKE_BLOCK_DIR": str(self.block),
            "FAKE_FAN_CONFIG": str(self.fan_config),
            "FAKE_FAN_STATUS": str(self.fan_status),
            "FAKE_PANEL_NOTE": str(self.panel_note),
            **(more or {}),
        }
        return subprocess.run(["bash", "-c", program, "install_board.sh", *args],
                              env=env, capture_output=True, text=True, timeout=120)

    def plug_in_the_sound_cards(self) -> None:
        """The Orin NX's four, as the kernel lists them: the loudspeaker and the microphone on USB, and the board's own two."""
        (self.asound / "cards").write_text(
            " 0 [UACDemoV10     ]: USB-Audio - UACDemoV1.0\n"
            "                      Jieli Technology UACDemoV1.0 at usb-3610000.usb-2.1, full speed\n"
            " 1 [Array          ]: USB-Audio - reSpeaker XVF3800 4-Mic Array\n"
            "                      Seeed Studio reSpeaker XVF3800 4-Mic Array at usb-3610000.usb-2.4, high speed\n"
            " 2 [HDA            ]: tegra-hda - NVIDIA Jetson Orin NX HDA\n"
            "                      NVIDIA Jetson Orin NX HDA at 0x3518000 irq 120\n"
            " 3 [APE            ]: tegra-ape - NVIDIA Jetson Orin NX APE\n"
            "                      NVIDIA-NVIDIAJetsonOrinNXEngineeringReferenceDeveloperKit-NotSpecified-Jetson\n")

    def fan_follows(self) -> str:
        """The profile NVIDIA's daemon follows, as it says when root asks it; "" when it does not run."""
        if not (self.state / "fan_daemon").exists():
            return ""
        return re.search(r"^FAN1:FAN_PROFILE:(.*)$", self.fan_status.read_text(), re.M).group(1)

    def account_session(self) -> str:
        """The session the display manager starts for the account; "" is the Ubuntu desktop."""
        kept = self.state / "account_session"
        return kept.read_text() if kept.exists() else ""

    def calls(self) -> list[str]:
        log = self.state / "calls.log"
        return log.read_text().splitlines() if log.exists() else []

    def changes(self) -> list[str]:
        """Calls that change the machine (reading its state does not count)."""
        changing = ("sudo ", "apt-get ", "usermod ", "install ", "curl ", "ldconfig", "udevadm ", "python3 -m venv",
                    "venv-python -m pip install", "venv-python -m pip uninstall", "venv-python -c",
                    "systemctl enable", "systemctl daemon-reload", "systemctl start", "systemctl restart",
                    "systemctl stop")
        return [call for call in self.calls() if call.startswith(changing)]

    def pip_installs(self) -> list[str]:
        return [call for call in self.calls() if call.startswith("venv-python -m pip install")]

    def downloads(self, url: str) -> list[str]:
        return [call for call in self.calls() if call.startswith("curl ") and call.endswith(url)]


def environment_name(tree: Path) -> str:
    """The name boot/paths.sh gives the Python environment of `tree`."""
    return subprocess.run(["bash", "-c", f'source "{REPO}/boot/paths.sh"; aura_environment_name "{tree}"'],
                          capture_output=True, text=True, check=True, env={"HOME": "/nowhere", "PATH": "/usr/bin:/bin"}).stdout.strip()


def setting(name: str) -> str:
    """The value of one of the settings at the top of the install script."""
    result = subprocess.run(["bash", "-c", f'source "{SCRIPT}"; printf "%s" "${name}"'],
                            capture_output=True, text=True, check=True)
    return result.stdout


@pytest.fixture
def board(tmp_path):
    return Board(tmp_path)


def index_of(calls: list[str], start: str) -> int:
    for position, call in enumerate(calls):
        if call.startswith(start):
            return position
    raise AssertionError(f"no call starting with {start!r} in:\n" + "\n".join(calls))


# --- A full install ------------------------------------------------------------

def test_full_install_on_a_new_board(board):
    result = board.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Everything is in place." in result.stdout
    assert "MISSING" not in result.stdout

    # Stages ran in the order each needs: system packages, environment, models, units.
    calls = board.calls()
    order = [index_of(calls, start) for start in (
        "apt-get install", "ldconfig", "python3 -m venv --clear --system-site-packages",
        "venv-python -m pip install --index-url", f"curl -L --fail --retry 3 -C - -o {board.model}.part",
        "systemctl daemon-reload", "systemctl enable")]
    assert order == sorted(order), calls

    # Of the library tarball, only the library itself is installed.
    assert board.library.read_bytes() == LIBRARY_BYTES
    assert sorted(path.name for path in board.lib_dir.iterdir()) == sorted(
        [board.library_name, "libwebp.so.6", "libwebp.so.6.0.2"]), "and of libwebp's package, its library and a link"

    assert board.model.read_bytes() == MODEL_BYTES
    assert board.wake_word_model.read_bytes() == WAKE_WORD_BYTES
    assert board.ocr_data.read_bytes() == OCR_DATA_BYTES
    assert board.filler_model.read_bytes() == FILLER_BYTES
    assert board.lock_voice_model.read_bytes() == LOCK_VOICE_BYTES
    assert board.picture_model.read_bytes() == PICTURE_MODEL_BYTES
    assert board.picture_sees.read_bytes() == PICTURE_SEES_BYTES
    voice = setting("VOICE_DIR_NAME")
    assert sorted(str(path.relative_to(board.model.parent)) for path in board.model.parent.rglob("*") if path.is_file()) == \
        sorted([board.model.name, board.filler_model.name, board.lock_voice_model.name, setting("OCR_DATA_FILE"),
                board.picture_model.name, board.picture_sees.name,
                f"{voice}/{setting('VOICE_PROGRAM_FILE')}", f"{voice}/LICENSE", f"{voice}/{setting('VOICE_MODEL_FILE')}",
                f"{voice}/{setting('VOICE_TOKENIZER_FILE')}", setting("MODELS_READY")])
    # What says the models are whole for this list of them, so --prepare asks nothing of the network.
    assert re.fullmatch(r"[0-9a-f]{64}\n", (board.model.parent / setting("MODELS_READY")).read_text())

    # The voice: the program out of its archive, with its licence, and the model's two files.
    assert board.voice_program.read_bytes() == VOICE_PROGRAM_BYTES and os.access(board.voice_program, os.X_OK)
    assert board.voice_model.read_bytes() == VOICE_MODEL_BYTES
    assert board.voice_tokenizer.read_bytes() == VOICE_TOKENIZER_BYTES
    assert (board.venv / "installed-versions.txt").read_text() == "stand-in==1.0\n"
    assert "Stage system" in board.log.read_text()

    # Seeed's tuning tool: the three files, each as downloaded, before the unit that runs it.
    assert sorted(path.name for path in board.mic_tool_dir.iterdir()) == sorted(MIC_TOOL_FILES)
    for name in MIC_TOOL_FILES:
        assert (board.mic_tool_dir / name).read_bytes() == mic_tool_bytes(name)
    assert index_of(calls, "install -D -m 755 -o root -g root") < index_of(calls, "systemctl daemon-reload")
    assert index_of(calls, "install -D -m 644 -o root -g root") < index_of(calls, "udevadm control --reload-rules")
    assert "udevadm trigger --subsystem-match=usb --attr-match=idVendor=2886" in calls
    # Enabled: every unit that says what starts it. The one the timer runs says nothing, and
    # "systemctl enable" of it would only warn. The timer is started now: it counts from then.
    assert ("systemctl enable aura4.service aura-ingest.service xvf3800-tuning.service aura-clocks.service "
            "aura-panel-light.service aura-update-guard.timer aura-recovery-watch.timer aura-promote.timer") in calls
    assert index_of(calls, "systemctl enable") < index_of(calls, "systemctl start aura-update-guard.timer")
    assert (board.units_dir / "aura-clocks.service").read_text() == \
        (REPO / "setup" / "units" / "aura-clocks.service.in").read_text()

    for unit in ("aura4.service", "aura-ingest.service", "xvf3800-tuning.service"):
        installed = (board.units_dir / unit).read_text()
        assert "@AURA_" not in installed
        assert f"User={getpass.getuser()}" in installed
        assert str(board.repo) in installed
        # The tuning script needs nothing from the environment; it runs on the system's Python.
        assert (str(board.venv) in installed) == (unit != "xvf3800-tuning.service")
    assert f"ExecStart={board.start} {board.repo}" in (board.units_dir / "aura4.service").read_text()
    assert board.start.read_bytes() == (REPO / "setup" / "recovery_start.sh").read_bytes()
    assert board.recovery_url.is_file()
    assert (board.recovery_screen / "RestorePage.qml").read_bytes() == (REPO / "aura" / "screen" / "RestorePage.qml").read_bytes()
    assert (board.recovery_screen / "AuraKit" / "Look.qml").is_file()
    assert (board.recovery_screen / "AuraKit" / "fonts" / "Michroma-Regular.ttf").is_file()
    assert (board.recovery_screen / "LiquidGlass" / "qmldir").is_file()

    # The script never starts the app; that is ops/deploy.sh --restart. What it starts is NVIDIA's daemon
    # for the fan, anew with the install's profile; the timer; and the unit that makes the panel's pin an
    # output, which changes nothing that is seen.
    assert [call for call in calls if re.match(r"systemctl (start|restart|stop)", call)] == \
        ["systemctl stop nvfancontrol.service", "systemctl start nvfancontrol.service",
         "systemctl start aura-update-guard.timer", "systemctl start aura-recovery-watch.timer",
         "systemctl start aura-promote.timer", "systemctl restart aura-panel-light.service"]
    assert board.fan_follows() == "aura"
    assert (board.repo / "data" / "update_url").read_text().strip() == setting("UPDATE_URL_DEFAULT")
    assert "sudo reboot" in calls


def test_each_model_the_app_loads_by_name_is_downloaded_under_that_name(board):
    assert board.run().returncode == 0
    downloads = "\n".join(board.calls())
    assert f"WHISPER_MODEL={setting('WHISPER_MODEL')} " in downloads
    assert f"EMBEDDING_MODEL={setting('EMBEDDING_MODEL')}" in downloads
    for module in ("faster_whisper", "sentence_transformers", "silero-vad"):
        assert module in downloads
    assert setting("LLM_MODEL_URL") in downloads
    assert setting("FILLER_MODEL_URL") in downloads
    assert setting("LOCK_VOICE_MODEL_URL") in downloads
    assert setting("PICTURE_MODEL_URL") in downloads
    assert setting("PICTURE_SEES_URL") in downloads
    assert [call.split()[-1] for call in board.calls() if call.startswith("curl ") and ".onnx" in call] == \
        [setting("LOCK_VOICE_MODEL_URL")], "the wake word's model is in git: nothing is downloaded for it"
    assert [path.name for path in (board.repo / "models").glob("*.onnx")] == [setting("LOCK_VOICE_MODEL_FILE")], \
        "and nothing of it is put in models/"
    assert setting("VOICE_MODEL_URL") in downloads and setting("VOICE_TOKENIZER_URL") in downloads
    platform = setting("VOICE_PROGRAM_BUILD").split(":")[0]
    assert f"{setting('VOICE_PROGRAM_RELEASE')}/{setting('VOICE_PROGRAM_ARCHIVE')}-{platform}.tar.gz" in downloads


def test_there_is_one_language_model_and_a_board_installed_before_loses_the_others(board):
    """The user, 17 December: only the 9B for what she answers and the 0.5B for her phrases. Until then a
    board was given one of three and models/llm_model named it; the app loads none of them any more."""
    assert setting("LLM_MODEL_FILE") == "Qwen3.5-9B-Q4_K_M.gguf"
    before = setting("LLM_MODELS_NO_LONGER_USED").split()
    assert len(before) == 4 and "llm_model" in before
    assert setting("LLM_MODEL_FILE") not in before and setting("FILLER_MODEL_FILE") not in before
    assert board.run().returncode == 0
    for name in before:
        (board.model.parent / name).write_text("of before\n")
    (board.model.parent / "another.gguf").write_text("somebody's own\n")

    check = board.run("--check")
    for name in before:
        assert f"warn     {board.model.parent / name} is not used any more; --stage models removes it" in check.stdout
    assert all((board.model.parent / name).exists() for name in before), "the check changes nothing"

    result = board.run("--stage", "models")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not any((board.model.parent / name).exists() for name in before)
    assert f"Removed {board.model.parent / before[0]}, which the app does not load any more." in result.stdout
    assert board.model.read_bytes() == MODEL_BYTES and board.filler_model.read_bytes() == FILLER_BYTES
    assert (board.model.parent / "another.gguf").exists(), "what the install never put there is left"
    assert "is not used any more" not in board.run("--check").stdout


def test_no_other_model_can_be_asked_for(board):
    result = board.run("--model", "7b")
    assert result.returncode == 64
    assert board.changes() == []


def test_the_llm_engine_is_built_on_the_board_with_cuda_once(board):
    """NVIDIA's index has no llama-cpp-python that knows the model, and PyPI's build is for the CPU."""
    assert board.run().returncode == 0
    package = setting("LLM_ENGINE_PACKAGE")
    assert re.fullmatch(r"llama-cpp-python==[0-9.]+", package), "fixed to one version"
    calls = board.calls()
    [build] = [call for call in calls if call.startswith("venv-python -m pip wheel")]
    assert "--no-deps --no-binary llama-cpp-python --wheel-dir " in build and build.endswith(f" {package}")
    assert "--index-url" not in build, "PyPI's source"
    how = calls[calls.index(build) + 1]
    assert f"CMAKE_ARGS={setting('LLM_ENGINE_CMAKE_ARGS')} " in how and "-DGGML_CUDA=on" in how
    assert "-DCMAKE_CUDA_ARCHITECTURES=87" in how, "the Orin's GPU alone: twenty minutes in place of two hours"
    assert how.endswith(f"nvcc at {board.etc}/cuda/bin/nvcc"), "the build finds CUDA's compiler"
    wheel = board.home / ".cache" / "aura" / "wheels" / f"llama_cpp_python-{package.split('==')[1]}-py3-none-linux_aarch64.whl"
    assert wheel.read_text() == "the engine, built\n"
    [install] = [call for call in board.pip_installs() if str(wheel) in call]
    assert " -c " in install, "held to the versions every install is held to"
    assert calls.index(build) < calls.index(install)

    # A later run installs the wheel that is there, and builds nothing.
    again = board.run("--stage", "python")
    assert again.returncode == 0, again.stdout + again.stderr
    assert f"as it was built here before: {wheel}" in again.stdout
    assert len([call for call in board.calls() if call.startswith("venv-python -m pip wheel")]) == 1


def test_without_cudas_compiler_the_engine_is_not_built(board):
    (board.etc / "cuda" / "bin" / "nvcc").unlink()
    result = board.run("--stage", "python")
    assert result.returncode == 1 and "CUDA's compiler is not at" in result.stdout + result.stderr
    assert not [call for call in board.calls() if call.startswith("venv-python -m pip wheel")]


def test_packages_with_a_wrong_build_on_pypi_never_come_from_pypi(board):
    """PyPI has CPU-only builds of the GPU packages, and a torch that brings CUDA libraries the Jetson cannot use."""
    assert board.run().returncode == 0
    installs = board.pip_installs()
    # With PyPI visible as well as another index, pip prefers PyPI's build of the same version.
    assert not any("--extra-index-url" in call for call in installs)

    wanted = {package: JETSON_INDEX_HOST
              for package in setting("JETSON_PACKAGES").split() + [setting("CTRANSLATE2_PACKAGE")]}
    wanted[setting("TORCH_PACKAGE")] = TORCH_CPU_INDEX
    assert sorted(package.split("==")[0] for package in wanted) == \
        ["ctranslate2", "onnxruntime-gpu", "torch"]
    for package, index in wanted.items():
        assert re.fullmatch(r"[a-z0-9-]+==[0-9.]+", package), f"{package} must be fixed to one version"
        named = [call for call in installs if f" {package}" in call]
        assert named, f"{package} is never installed"
        assert all(f"--index-url {index}" in call for call in named), named

    # Everything installed from PyPI is held to those versions, and to NumPy 1.
    from_pypi = [call for call in installs if "--index-url" not in call and "--upgrade pip" not in call]
    assert len(from_pypi) == 3, "the LLM engine's wheel, the board's list, and what is installed without its dependencies"
    assert all(" -c " in call for call in from_pypi), from_pypi
    assert "<2" in setting("NUMPY_REQUIREMENT")

    # torch is in place before the packages that depend on it, so pip does not fetch PyPI's.
    calls = board.calls()
    assert index_of(calls, f"venv-python -m pip install --index-url {TORCH_CPU_INDEX}") < \
        index_of(calls, "venv-python -m pip install -c")


def test_packages_that_ask_for_cpu_onnxruntime_are_installed_without_dependencies(board):
    assert board.run().returncode == 0
    assert setting("NO_DEPS_PACKAGES").split() == ["faster-whisper"]
    for package in ("faster-whisper",):
        named = [call for call in board.pip_installs() if f" {package}" in call]
        assert named and all("--no-deps" in call for call in named), named


def test_cpu_onnxruntime_is_removed_if_a_dependency_brings_it_in(board):
    board.flag("pulls_cpu_onnxruntime")
    result = board.run("--stage", "python")
    assert result.returncode == 0, result.stdout + result.stderr
    calls = board.calls()
    removed = index_of(calls, "venv-python -m pip uninstall -y onnxruntime")
    restored = [call for call in calls[removed:] if "--force-reinstall" in call]
    # Removing it deletes files the Jetson build shares, so that one is put back.
    assert len(restored) == 1
    assert "onnxruntime-gpu==" in restored[0] and f"--index-url {JETSON_INDEX_HOST}" in restored[0]
    assert not (board.state / "cpu_onnxruntime").exists()


def test_running_it_again_downloads_and_creates_nothing_twice(board):
    assert board.run().returncode == 0
    first = board.calls()
    result = board.run()
    assert result.returncode == 0, result.stdout + result.stderr
    second = board.calls()[len(first):]
    assert not any(call.startswith(("curl ", "ldconfig")) for call in second)
    assert not any("-m venv" in call for call in second)
    assert "LLM model already in place" in result.stdout
    assert "Whisper's GPU library already in place" in result.stdout
    assert "microphone tuning tool" in board.log.read_text().split("#### install_board.sh")[1]
    assert "microphone tuning tool" not in result.stdout


def test_an_update_url_already_on_the_puck_is_kept(board):
    """A test puck points at the test channel; a later install must not move it."""
    url = board.repo / "data" / "update_url"
    url.parent.mkdir()
    kept = "https://github.com/PaulChouLedger/LedgerAI/releases/download/puck-update/manifest.json"
    url.write_text(kept + "\n")
    result = board.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert url.read_text().strip() == kept


# --- Refusing and failing --------------------------------------------------------

@pytest.mark.parametrize("change, said", [
    (lambda b: b.flag("machine", "x86_64\n"), "not a Jetson"),
    (lambda b: (b.etc / "nv_tegra_release").unlink(), "not a Jetson with JetPack"),
    (lambda b: (b.etc / "nv_tegra_release").write_text("# R35 (release), REVISION: 4.1\n"), "L4T R35"),
    (lambda b: shutil.rmtree(b.etc / "cuda"), "nvidia-jetpack"),
    (lambda b: b.flag("python_version", "3.8\n"), "Python 3.10"),
])
def test_refuses_an_unsuitable_machine_without_changing_it(board, change, said):
    change(board)
    for args in ((), ("--stage", "python")):
        result = board.run(*args)
        assert result.returncode == 1
        assert said in result.stderr
        assert "Nothing was changed." in result.stderr
    assert board.changes() == []
    assert not board.log.exists() and not board.venv.exists()


@pytest.mark.parametrize("present, online, said", [
    ("0-7", "0-3", "4 of the 8 processor cores are switched off"),
    ("0-7", "0-3,6", "3 of the 8 processor cores are switched off"),
])
def test_a_stage_refuses_when_cores_are_off(board, present, online, said):
    cores(board, present=present, online=online)
    result = board.run("--stage", "python")
    assert result.returncode == 1
    assert said in result.stderr
    assert "Nothing was changed." in result.stderr
    assert board.changes() == []


def cores(board, present: str, online: str) -> None:
    (board.cpu / "present").write_text(present + "\n")
    (board.cpu / "online").write_text(online + "\n")


def test_cores_that_a_power_mode_switched_off_are_named_with_the_mode_and_the_way_out(board):
    """A new Orin NX is in its 15 W mode, with four of eight cores on. NVIDIA's onnxruntime
    then damages the memory of the process that imports it, and the environment check dies."""
    cores(board, present="0-7", online="0-3")
    board.flag("power_mode", "15W\n")

    check = board.run("--check")
    assert check.returncode == 1
    assert "MISSING  4 of the 8 processor cores are switched off (power mode 15W)" in check.stdout
    assert "every processor core on" not in check.stdout
    assert board.changes() == []

    # A full install sets MAXN, arms the resume, and starts the board again. The stages wait.
    result = board.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "nvpmodel -m 0" in board.calls()
    assert any(call.startswith("reboot") or call == "sudo reboot" or call.startswith("sudo reboot")
               for call in board.calls())
    assert board.install_resume.is_file()
    assert board.install_resume_state.is_file()
    assert board.install_resume_sudoers.is_file()
    assert (board.units_dir / "aura-install-resume.service").is_file()
    assert "systemctl enable aura-install-resume.service" in board.calls()
    assert not board.venv.exists()
    assert "continues by itself" in result.stdout

    # After that start the cores are on. Running the install again finishes it, writes the
    # update address, takes the resume away, and starts the board again.
    cores(board, present="0-7", online="0-7")
    board.flag("power_mode", "MAXN\n")
    result = board.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "every processor core on" in result.stdout
    assert (board.repo / "data" / "update_url").read_text().strip() == setting("UPDATE_URL_DEFAULT")
    assert not board.install_resume_sudoers.exists()
    assert not (board.units_dir / "aura-install-resume.service").exists()


def test_a_machine_that_does_not_list_its_cores_is_not_refused_for_it(board):
    for name in ("present", "online"):
        (board.cpu / name).unlink()
    result = board.run()
    assert result.returncode == 0, result.stdout + result.stderr


def test_refuses_on_this_machine_without_any_stand_in(tmp_path):
    """The script exactly as shipped, on the machine running the tests."""
    if Path("/etc/nv_tegra_release").exists():
        pytest.skip("this machine is a Jetson")
    result = subprocess.run([str(SCRIPT)], env={**os.environ, "HOME": str(tmp_path)},
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 1
    assert "Nothing was changed." in result.stderr
    # macOS's /usr/bin/python3 (SYSTEM_PYTHON), the developer tools' stand-in, keeps a cache in ~/Library.
    left = [path.name for path in tmp_path.iterdir()]
    assert left == [] or (sys.platform == "darwin" and left == ["Library"]), left


def test_a_failed_stage_stops_the_install_and_says_how_to_repeat_it(board):
    board.flag("pip_fails_on", "llama-cpp-python")
    result = board.run()
    assert result.returncode == 1
    assert "No matching distribution found" in result.stdout
    assert "Stage python FAILED" in result.stdout
    assert "setup/install_board.sh --stage python" in result.stdout
    assert "Everything is in place" not in result.stdout
    # The later stages did not run.
    assert board.downloads(setting("LLM_MODEL_URL")) == []
    assert not board.units_dir.exists()
    assert "Stage python FAILED" in board.log.read_text()

    # Once the cause is gone, that one stage can be repeated on its own.
    (board.state / "pip_fails_on").unlink()
    result = board.run("--stage", "python")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Stage python finished" in result.stdout


def test_a_sudo_rule_that_fails_visudo_is_never_installed(board):
    """A sudoers file with a mistake in it can lock sudo on the board."""
    board.flag("visudo_rejects")
    result = board.run()
    assert result.returncode == 1
    assert "Stage system FAILED" in result.stdout
    assert not board.sudoers.exists()
    assert not board.venv.exists()


def test_wrong_sudo_password_fails_the_first_stage(board):
    board.flag("sudo_refuses")
    result = board.run()
    assert result.returncode == 1
    assert "Stage system FAILED" in result.stdout
    assert not board.venv.exists()


def test_a_download_with_the_wrong_checksum_is_not_used(board):
    board.flag("download_content", "an error page, not the model\n")
    result = board.run()
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout
    assert "Stage models FAILED" in result.stdout
    assert not board.model.exists()
    assert not board.units_dir.exists()


def test_a_wake_word_model_with_the_wrong_checksum_fails_the_install(board):
    """The file comes with the code. One that is not the file the checksum is of is a deploy that was cut
    off, or a model put into git without its checksum."""
    board.wake_word_model.write_bytes(b"half a model")
    result = board.run()
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout and str(board.wake_word_model) in result.stdout
    assert "Stage models FAILED" in result.stdout
    assert board.wake_word_model.read_bytes() == b"half a model", "the install does not touch a file that is git's"
    assert not board.units_dir.exists()

    # With the right file there, the stage can be repeated.
    board.wake_word_model.write_bytes(WAKE_WORD_BYTES)
    assert board.run("--stage", "models").returncode == 0


def test_a_board_without_the_wake_word_model_fails_the_install_and_the_check_says_missing(board):
    board.wake_word_model.unlink()
    result = board.run()
    assert result.returncode == 1 and "Stage models FAILED" in result.stdout
    assert f"there is no {board.wake_word_model}" in result.stdout and "deploy it again" in result.stdout
    assert not board.units_dir.exists()


def test_the_model_of_the_phrase_before_is_left_where_it_is_and_named(board):
    """A board installed before 14 December has "Hey Jarvis" in models/. Nothing reads it; the install deletes
    nothing there, and says that it may be."""
    before = board.repo / "models" / setting("WAKE_WORD_MODEL_BEFORE")
    before.parent.mkdir(parents=True, exist_ok=True)
    before.write_bytes(b"the phrase before")
    result = board.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{before}, the phrase before, is not used any more and may be deleted." in result.stdout
    assert before.read_bytes() == b"the phrase before"
    assert not (board.repo / "models" / setting("WAKE_WORD_MODEL_FILE")).exists(), "nothing of the new one is copied there"


def test_the_small_model_with_the_wrong_checksum_is_not_used(board):
    """The model that writes the phrase said while an answer is worked out ("Let me check the lease.")."""
    board.flag("filler_model", "an error page, not the model\n")
    result = board.run()
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout
    assert "Stage models FAILED" in result.stdout
    assert not board.filler_model.exists()

    board.flag("filler_model", FILLER_BYTES.decode())
    (board.filler_model.parent / (board.filler_model.name + ".part")).unlink()
    assert board.run("--stage", "models").returncode == 0
    assert board.filler_model.read_bytes() == FILLER_BYTES


def test_a_board_installed_before_the_small_model_gets_it_when_the_stage_is_run_again(board):
    """And nothing it has is downloaded again: the Orin NX, installed before 15 December."""
    assert board.run().returncode == 0
    board.filler_model.unlink()
    (board.state / "calls.log").unlink()
    result = board.run("--stage", "models")
    assert result.returncode == 0, result.stdout + result.stderr
    assert board.filler_model.read_bytes() == FILLER_BYTES
    assert [call.split()[-1] for call in board.calls() if call.startswith("curl ")] == [setting("FILLER_MODEL_URL")]


def test_text_recognition_data_with_the_wrong_checksum_is_not_used(board):
    board.flag("ocr_data", "an error page, not the data\n")
    result = board.run()
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout
    assert "Stage models FAILED" in result.stdout
    assert not board.ocr_data.exists()
    assert not board.units_dir.exists()

    # With the right file on offer, repeating the stage puts it in place.
    board.flag("ocr_data", OCR_DATA_BYTES.decode())
    (board.ocr_data.parent / (board.ocr_data.name + ".part")).unlink()
    assert board.run("--stage", "models").returncode == 0
    assert board.ocr_data.read_bytes() == OCR_DATA_BYTES


# --- The voice -------------------------------------------------------------------------

def test_a_voice_program_archive_with_the_wrong_checksum_is_not_unpacked(board):
    board.flag("voice_archive", "an error page, not the archive\n")
    result = board.run()
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout
    assert "Stage models FAILED" in result.stdout
    assert not board.voice_program.exists()
    assert not board.units_dir.exists()

    # With the right archive on offer, repeating the stage puts the program in place.
    (board.state / "voice_archive").write_bytes(board.voice_archive)
    assert board.run("--stage", "models").returncode == 0
    assert board.voice_program.read_bytes() == VOICE_PROGRAM_BYTES


def test_a_program_other_than_the_expected_one_inside_the_archive_is_not_installed(board):
    """The archive's checksum says it is the file Kyutai published; the
    program's says what is run is what was tried."""
    other = voice_archive(b"#!/bin/sh\necho another program\n")
    (board.state / "voice_archive").write_bytes(other)
    program = f"""
        source "{board.repo}/setup/install_board.sh"
        MODELS_DIR="{board.repo}/models"
        VOICE_PROGRAM_BUILD="x:{hashlib.sha256(other).hexdigest()}:{hashlib.sha256(VOICE_PROGRAM_BYTES).hexdigest()}"
        install_voice
    """
    result = subprocess.run(["bash", "-c", program], capture_output=True, text=True, timeout=60,
                            env={"PATH": f"{board.bin}:/usr/bin:/bin", "HOME": str(board.home), "FAKE_STATE": str(board.state)})
    assert result.returncode != 0
    assert "the program in" in result.stdout + result.stderr and "does not have the expected checksum" in result.stdout + result.stderr
    assert not board.voice_program.exists()


@pytest.mark.parametrize("which", ["voice_model", "voice_tokenizer"])
def test_a_voice_model_file_with_the_wrong_checksum_is_not_used(board, which):
    right = (board.state / which).read_bytes()
    board.flag(which, "an error page, not the file\n")
    result = board.run()
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout
    assert "Stage models FAILED" in result.stdout
    target = getattr(board, which)
    assert not target.exists()

    (board.state / which).write_bytes(right)
    (target.parent / (target.name + ".part")).unlink()
    assert board.run("--stage", "models").returncode == 0
    assert target.read_bytes() == right


def test_the_voice_is_not_downloaded_again_when_it_is_in_place(board):
    """The model is 219 MB, and the stage is run again after every change to the lists."""
    assert board.run().returncode == 0
    (board.state / "calls.log").unlink()
    result = board.run("--stage", "models")
    assert result.returncode == 0
    assert "The voice's program is already in place" in result.stdout
    assert not [call for call in board.calls() if call.startswith("curl ") and ("pocket-tts" in call or "kyutai" in call)]


def test_a_voice_program_that_was_changed_is_put_back(board):
    assert board.run().returncode == 0
    board.voice_program.write_bytes(b"an older build\n")
    assert board.run("--stage", "models").returncode == 0
    assert board.voice_program.read_bytes() == VOICE_PROGRAM_BYTES


def test_the_voice_needs_no_root(board):
    """It is put in the repo's models/ and run from there by the app's account."""
    assert board.run().returncode == 0
    (board.state / "calls.log").unlink()
    shutil.rmtree(board.voice_dir)
    assert board.run("--stage", "models").returncode == 0
    assert not [call for call in board.calls() if call.startswith(("sudo ", "install "))]
    assert board.voice_program.exists()


def test_the_voice_is_what_the_app_starts():
    """The app (aura/speech/voice.py) and the install script name the same folder and files, and
    the model's config in the repo names the two files the script downloads."""
    source = (REPO / "aura/speech/voice.py").read_text()
    assert f'VOICE_DIR = MODELS_DIR / "{setting("VOICE_DIR_NAME")}"' in source
    assert f'PROGRAM = VOICE_DIR / "{setting("VOICE_PROGRAM_FILE")}"' in source
    assert f'MODEL_FILES = ("{setting("VOICE_MODEL_FILE")}", "{setting("VOICE_TOKENIZER_FILE")}")' in source
    config = (REPO / "voices" / "pocket-tts.yaml").read_text()
    assert re.search(rf"^weights_path: {re.escape(setting('VOICE_MODEL_FILE'))}$", config, re.M)
    assert re.search(rf"^\s+tokenizer_path: {re.escape(setting('VOICE_TOKENIZER_FILE'))}$", config, re.M)
    voice_file = re.search(r'^VOICE_FILE = WORKSPACE_ROOT / "voices" / "([^"]+)"$', source, re.M).group(1)
    assert (REPO / "voices" / voice_file).is_file(), "the voice's file comes with the repo"


def test_the_voice_comes_from_fixed_places_with_checksums():
    """One release of Kyutai's program and one commit of each model file, so every board gets the same."""
    assert re.fullmatch(r"https://github\.com/kyutai-labs/pocket-tts/releases/download/v[0-9.]+", setting("VOICE_PROGRAM_RELEASE"))
    assert re.fullmatch(r"pocket-tts-[0-9.]+", setting("VOICE_PROGRAM_ARCHIVE"))
    builds = {name: setting(name) for name in ("VOICE_PROGRAM_BUILD", "VOICE_PROGRAM_BUILD_MAC_ARM", "VOICE_PROGRAM_BUILD_MAC_INTEL")}
    for build in builds.values():
        assert re.fullmatch(r"[a-z0-9_]+-[a-z-]+:[0-9a-f]{64}:[0-9a-f]{64}", build), build
    assert builds["VOICE_PROGRAM_BUILD"].startswith("aarch64-unknown-linux-gnu:"), "the board's build"
    assert len({build.split(":")[index] for build in builds.values() for index in (1, 2)}) == 6
    for name in ("VOICE_MODEL", "VOICE_TOKENIZER"):
        assert re.fullmatch(r"https://huggingface\.co/kyutai/[a-z-]+/resolve/[0-9a-f]{40}/.*/" + re.escape(setting(f"{name}_FILE")),
                            setting(f"{name}_URL")), "at one commit, not at a branch"
        assert re.fullmatch(r"[0-9a-f]{64}", setting(f"{name}_SHA256"))


def test_a_library_tarball_with_the_wrong_checksum_is_not_installed(board):
    board.flag("library_tarball", "an error page, not the tarball\n")
    result = board.run()
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout
    assert "Stage system FAILED" in result.stdout
    assert not board.lib_dir.exists()
    assert not any(call.startswith("ldconfig") for call in board.calls())


def test_a_tuning_tool_file_with_the_wrong_checksum_is_not_installed(board):
    (board.state / "mic_tool" / "libdevice_usb.so").write_text("an error page, not the library\n")
    result = board.run()
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout
    assert "Stage system FAILED" in result.stdout
    assert not (board.mic_tool_dir / "libdevice_usb.so").exists()
    # The rule that opens the microphone to the account is not installed for a tool that is not there.
    assert not board.udev.exists()
    assert not any(call.startswith("udevadm") for call in board.calls())


def test_a_library_tarball_without_the_library_is_refused(board):
    """The tarball is laid out differently than expected, say after a version change."""
    other = library_tarball("./lib64/libctranslate2.so.9.9.9")
    (board.state / "library_tarball").write_bytes(other)
    board.tarball = other
    result = board.run("--stage", "system")
    assert result.returncode == 1
    assert f"has no lib/{board.library_name}" in result.stdout
    assert not board.lib_dir.exists()


# --- The sign-in browser's libwebp.so.6 -------------------------------------------------------------
# Qt WebEngine (PySide6-Addons), built by Qt on Ubuntu 20.04, asks for libwebp.so.6, which Ubuntu 22.04
# does not have. Tried on 24 December in an arm64 Ubuntu 22.04 container: without it the import fails
# ("libwebp.so.6: cannot open shared object file"); with Ubuntu 20.04's in /usr/local/lib and the
# packages of APT_PACKAGES, a page with a WebP picture loaded offscreen.

def test_the_sign_in_browsers_libwebp_is_installed_by_the_system_stage(board):
    assert board.run("--stage", "system").returncode == 0
    library = board.lib_dir / "libwebp.so.6.0.2"
    assert library.read_bytes() == WEBP_BYTES
    assert os.readlink(board.lib_dir / "libwebp.so.6") == "libwebp.so.6.0.2"
    assert not (board.lib_dir / "copyright").exists() and len(list(board.lib_dir.iterdir())) == 3, \
        "the library, its link and Whisper's, and nothing else of the package"
    assert "ldconfig" in " ".join(board.calls())
    downloads = [call for call in board.calls() if "libwebp6_" in call]
    assert board.run("--stage", "system").returncode == 0
    assert [call for call in board.calls() if "libwebp6_" in call] == downloads, "not fetched again"


def test_a_libwebp_package_with_the_wrong_checksum_is_not_installed(board):
    board.flag("webp_package", "an error page, not the package\n")
    result = board.run("--stage", "system")
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout
    assert not (board.lib_dir / "libwebp.so.6.0.2").exists()


def test_a_libwebp_package_without_the_library_is_refused(board):
    """Laid out differently than expected, say after a version change."""
    (board.state / "webp_package").write_bytes(other := webp_package("./usr/lib/aarch64-linux-gnu/libwebp.so.7.1.3"))
    board.webp_sha256 = hashlib.sha256(other).hexdigest()
    result = board.run("--stage", "system")
    assert result.returncode == 1
    assert "has no libwebp.so.6.0.2" in result.stdout
    assert not (board.lib_dir / "libwebp.so.6.0.2").exists()


def test_the_check_says_missing_without_the_sign_in_browsers_libwebp(board):
    assert board.run().returncode == 0
    assert "ok       " + str(board.lib_dir / "libwebp.so.6.0.2") + " (the sign-in browser's libwebp.so.6)" in board.run("--check").stdout
    (board.lib_dir / "libwebp.so.6").unlink()
    result = board.run("--check")
    assert result.returncode == 1
    assert "MISSING  " + str(board.lib_dir / "libwebp.so.6.0.2") + " (the sign-in browser's libwebp.so.6); run --stage system" in result.stdout


def test_the_sign_in_browsers_libwebp_comes_from_ubuntu_20_04_at_one_version_with_its_checksum():
    assert re.fullmatch(r"https://ports\.ubuntu\.com/ubuntu-ports/pool/main/libw/libwebp/libwebp6_[0-9.]+-[0-9a-z.]+20\.04[0-9.]*_arm64\.deb",
                        setting("WEBP_LIB_URL"))
    assert re.fullmatch(r"[0-9a-f]{64}", setting("WEBP_LIB_SHA256"))
    assert setting("WEBP_LIB_FILE").startswith(setting("WEBP_LIB_LINK") + ".")
    requirements = (REPO / "setup" / "requirements-board.txt").read_text()
    essentials = re.search(r"^PySide6-Essentials==(\S+)$", requirements, re.M).group(1)
    assert re.search(rf"^PySide6-Addons=={re.escape(essentials)}$", requirements, re.M), "at the version of the Essentials"


def test_models_stage_needs_the_environment_first(board):
    result = board.run("--stage", "models")
    assert result.returncode == 1
    assert "run --stage python first" in result.stdout
    assert not any(call.startswith("curl ") for call in board.calls())


def test_one_stage_runs_only_that_stage(board):
    result = board.run("--stage", "units")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (board.units_dir / "aura4.service").exists()
    assert not any(call.startswith(("apt-get", "curl", "python3 -m venv")) for call in board.calls())
    assert not board.sudoers.exists()


@pytest.mark.parametrize("args", [("--stage",), ("--stage", "everything"), ("--render-units",), ("--unknown",)])
def test_bad_arguments_exit_64_and_change_nothing(board, args):
    result = board.run(*args)
    assert result.returncode == 64
    assert board.changes() == []


# --- The sudo rule ---------------------------------------------------------------

def granted_commands(rule: str) -> list[str]:
    """Every command the sudo rule file lets the account run without a password."""
    commands = []
    for line in rule.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        account, granted = line.split(" ALL=(root) NOPASSWD: ")
        assert account == getpass.getuser()
        commands += granted.split(", ")
    return commands


def test_sudo_rule_allows_exactly_what_deploy_and_the_app_run(board):
    assert board.run("--stage", "system").returncode == 0
    rule = board.sudoers.read_text()
    systemctl = board.bin / "systemctl"       # where `command -v systemctl` points on the stand-in
    # ops/deploy.sh --restart runs `sudo -n systemctl restart <unit>` for each unit in ops/jetson.conf.
    conf = (REPO / "ops" / "jetson.conf").read_text()
    units = re.search(r'^JETSON_UNITS="([^"]+)"', conf, re.M).group(1).split()
    assert "sudo -n systemctl restart '$unit'" in (REPO / "ops" / "deploy.sh").read_text()
    # Nothing wider than start, stop and restart of those units, and what the app runs itself.
    expected = [f"{systemctl} {action} {unit}" for unit in units for action in ("restart", "stop", "start")]
    expected += [f"{systemctl} {arguments}" for arguments in app_sudo_commands()["systemctl"]]
    assert sorted(granted_commands(rule)) == sorted(expected)
    assert f"{systemctl} poweroff" in granted_commands(rule)
    assert f"{systemctl} reboot" in granted_commands(rule), "Restart on the screen, and the end of a reset"
    assert not any(command == "ALL" or command.endswith(" *") for command in granted_commands(rule))

    if Path("/usr/sbin/visudo").exists():
        checked = subprocess.run(["/usr/sbin/visudo", "-cf", str(board.sudoers)], capture_output=True, text=True)
        assert checked.returncode == 0, checked.stdout + checked.stderr


# Commands the app runs through sudo that the install script does not grant
# yet, with the reason. An entry the app stops running fails the test below.
SUDO_NOT_GRANTED: dict[str, str] = {}


def sudo_calls_in_the_app() -> dict[str, set[str]]:
    """Every `["sudo", ...]` command line in the app, with the files that run it.
    Without sudo's own options: `-n` (never ask for a password) is not part of what is run."""
    found: dict[str, set[str]] = {}
    for path in sorted((REPO / "aura").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.List) or not node.elts:
                continue
            first = node.elts[0]
            if isinstance(first, ast.Constant) and first.value == "sudo":
                words = [e.value for e in node.elts[1:] if isinstance(e, ast.Constant) and isinstance(e.value, str)]
                while words and words[0].startswith("-"):
                    words.pop(0)
                found.setdefault(" ".join(words), set()).add(str(path.relative_to(REPO)))
    return found


def app_sudo_commands() -> dict[str, list[str]]:
    """What the install script grants the app, by program."""
    return {"systemctl": setting("APP_SYSTEMCTL_COMMANDS").split()}


def test_every_command_the_app_runs_through_sudo_is_granted_or_listed():
    granted = {f"systemctl {arguments}" for arguments in app_sudo_commands()["systemctl"]}
    calls = sudo_calls_in_the_app()
    assert "systemctl poweroff" in calls, "aura.py no longer powers off through sudo; update this test"
    assert calls.get("systemctl reboot") == {"aura/dialog/shutdown.py"}, \
        "the board is no longer started again through sudo, or not by the one place that does it; update this test"
    unexplained = [command for command in calls
                   if command not in granted
                   and not any(command == known or command.startswith(known + " ") for known in SUDO_NOT_GRANTED)]
    assert unexplained == []
    # Nothing is granted that the app does not run, and no listed exception has gone away.
    assert granted <= set(calls)
    for known in SUDO_NOT_GRANTED:
        assert any(command == known or command.startswith(known + " ") for command in calls), known


def test_polkit_rule_lets_this_account_change_network_settings(board):
    assert board.run("--stage", "system").returncode == 0
    rule = board.polkit.read_text()
    assert f"Identity=unix-user:{getpass.getuser()}\n" in rule
    assert "Action=org.freedesktop.NetworkManager.*\n" in rule
    # The app runs as a systemd unit, which polkit counts as neither active nor local.
    assert "ResultAny=yes\n" in rule
    # The action the check asks polkit about is one the rule covers.
    assert setting("POLKIT_CHECK_ACTION").startswith(setting("POLKIT_ACTIONS").rstrip("*"))
    # The Wi-Fi page uses nmcli and nothing that needs more than NetworkManager.
    assert '"nmcli"' in (REPO / "aura" / "device" / "wifi.py").read_text()


def test_polkit_rule_lets_this_account_set_the_time_zone_and_nothing_else_of_the_clock(board):
    """The Time zone page (aura/device/zone.py) sets the board's zone with `timedatectl set-timezone`, as the
    app's account. systemd's timedated asks polkit, which does not take a systemd unit for somebody at the
    board. The user chooses the zone on the screen: a puck is flashed in one place and sent to another."""
    assert board.run("--stage", "system").returncode == 0
    rule = board.polkit.read_text()
    entries = [entry.splitlines() for entry in rule.split("\n\n")]
    assert [entry[-6] for entry in entries] == ["[LedgerAI Wi-Fi page]", "[LedgerAI Time zone page]"]
    for entry in entries:
        assert entry[-5] == f"Identity=unix-user:{getpass.getuser()}" and entry[-4].startswith("Action=")
        # The app runs as a systemd unit, which polkit counts as neither active nor local.
        assert entry[-2:] == ["ResultInactive=yes", "ResultActive=yes"] and entry[-3] == "ResultAny=yes"
    assert [line for line in rule.splitlines() if line.startswith("Action=")] == [
        "Action=org.freedesktop.NetworkManager.*", "Action=org.freedesktop.timedate1.set-timezone"]
    # The zone, and not the clock, nor whether the network sets it: those are timedated's other actions.
    assert setting("POLKIT_ZONE_ACTION") == "org.freedesktop.timedate1.set-timezone"
    for action, allowed in (("org.freedesktop.timedate1.set-timezone", True), ("org.freedesktop.timedate1.set-time", False),
                            ("org.freedesktop.timedate1.set-ntp", False), ("org.freedesktop.timedate1.set-local-rtc", False),
                            ("org.freedesktop.NetworkManager.settings.modify.system", True),
                            ("org.freedesktop.login1.reboot", False)):
        asked = subprocess.run([str(board.bin / "pkcheck"), "--action-id", action, "--process", "1"],
                               env={**os.environ, "FAKE_POLKIT_FILE": str(board.polkit)})
        assert (asked.returncode == 0) is allowed, action
    # What the page runs is that one command of timedatectl's, and the zones it lists are tzdata's.
    zone = (REPO / "aura" / "device" / "zone.py").read_text()
    assert 'self._run("set-timezone", name)' in zone and zone.count("self._run(") == 1
    assert 'shutil.which("timedatectl")' in zone
    assert "tzdata" in setting("APT_PACKAGES").split()

    # (The one stage was run, so the check finds other things missing.)
    assert "ok       setting the time zone (the Time zone page)" in board.run("--check").stdout


def test_a_board_installed_before_the_time_zone_page_is_told_which_stage_gives_the_leave(board):
    """Such a board has the rule's file with the Wi-Fi page's entry alone: the check asks polkit for the
    action, and does not look whether the file is there."""
    assert board.run().returncode == 0
    rule = board.polkit.read_text()
    board.polkit.write_text(rule.split("\n\n")[0] + "\n")
    result = board.run("--check")
    assert result.returncode == 1
    assert "ok       changing network settings (the Wi-Fi page)" in result.stdout
    assert "MISSING  setting the time zone (the Time zone page); run --stage system" in result.stdout
    assert board.run("--stage", "system").returncode == 0
    assert board.polkit.read_text() == rule
    result = board.run("--check")
    assert result.returncode == 0 and "ok       setting the time zone (the Time zone page)" in result.stdout
    assert "ok       the Wi-Fi join prefers 5 GHz" in result.stdout
    assert "ok       a reset forgets every saved Wi-Fi network" in result.stdout
    assert "ok       the upload page takes jpg, jpeg, png and webp" in result.stdout
    assert "ok       the upload page's server takes folders of documents" in result.stdout


def test_account_is_added_only_to_groups_that_exist(board):
    assert board.run("--stage", "system").returncode == 0
    added = [call.split()[2] for call in board.calls() if call.startswith("usermod -aG")]
    mine = subprocess.run(["id", "-nG"], capture_output=True, text=True).stdout.split()
    # The stand-in has no "render" group.
    assert added == [group for group in ("audio", "video", "systemd-journal", "gpio") if group not in mine]


# --- --check ---------------------------------------------------------------------

def test_check_on_a_new_board_lists_what_is_missing_and_changes_nothing(board):
    result = board.run("--check")
    assert result.returncode == 1
    for line in ("MISSING  openbox", f"MISSING  {board.library} (Whisper's GPU library)",
                 "MISSING  no Python environment",
                 "MISSING  aura4.service is not installed", "MISSING  aura-ingest.service is not installed",
                 "MISSING  xvf3800-tuning.service is not installed",
                 "MISSING  aura-clocks.service is not installed",
                 "MISSING  aura-panel-light.service is not installed",
                 f"MISSING  {board.panel_light} (makes header pin 7 an output at every start;",
                 f"MISSING  header pin 7 has not been made an output since this board started (no {board.panel_note}); "
                 "run --stage units",
                 f"MISSING  {getpass.getuser()} is not in the gpio group, so the app cannot put the panel's light out or on; "
                 "run --stage system",
                 "MISSING  gpiod", "MISSING  jetson-gpio-common",
                 "MISSING  aura-update-guard.timer is not installed",
                 "MISSING  aura-update-guard.service is not installed",
                 "MISSING  aura-recovery-watch.timer is not installed",
                 "MISSING  aura-recovery-watch.service is not installed",
                 f"MISSING  {board.start} (shows the restore page when the app does not come up); run --stage units",
                 f"MISSING  {board.guard} (puts a pack of the update back that did not start;",
                 f"MISSING  {board.mic_tool_dir}/xvf_host (Seeed's tuning tool)",
                 f"MISSING  {board.udev} (the tuning runs without root)",
                 f"MISSING  {board.usb_sound_udev} (PulseAudio leaves the USB sound cards alone)",
                 f"MISSING  {board.disk_wait_udev} (every NVMe disk waits 5 s for a read, from when udev comes to it); "
                 "run --stage system",
                 "MISSING  the disk nvme0n1 waits 30000 ms for a read it is not answered, and the app stands still that long; "
                 "run --stage system",
                 f"MISSING  {board.fan_config}: the fan's profile is 'quiet', not the install's ('aura': full speed from 86 C). "
                 "NVIDIA's holds the fan at 4000 rpm of its 6000 until the board is at 94 C; run --stage system",
                 "MISSING  systemctl poweroff without a password",
                 "MISSING  systemctl reboot without a password",
                 "MISSING  changing network settings (the Wi-Fi page)"):
        assert line in result.stdout
    assert "ok       nvfancontrol.service runs" in result.stdout
    assert "MISSING  data/update_url" in result.stdout
    assert "Something is missing" in result.stdout
    assert board.changes() == []
    assert not board.log.exists()


def test_check_after_install_passes_and_notices_later_damage(board):
    assert board.run().returncode == 0
    before = board.changes()

    assert board.run("--check").returncode == 0
    assert board.changes() == before

    # The environment stops working (say, a package was removed by hand).
    board.flag("env_broken")
    result = board.run("--check")
    assert result.returncode == 1 and "MISSING  import torch" in result.stdout
    (board.state / "env_broken").unlink()

    # The repo's unit template changed since the unit was installed.
    template = board.repo / "setup" / "units" / "aura4.service.in"
    template.write_text(template.read_text() + "# changed\n")
    result = board.run("--check")
    assert result.returncode == 1
    assert "aura4.service is installed but differs from the repo's template; run --stage units" in result.stdout

    assert board.run("--stage", "units").returncode == 0
    assert board.run("--check").returncode == 0

    # The polkit rule is removed, or the sudo rule is one written before the app's own commands were added.
    board.polkit.unlink()
    result = board.run("--check")
    assert result.returncode == 1 and "MISSING  changing network settings (the Wi-Fi page)" in result.stdout
    board.sudoers.write_text("\n".join(line for line in board.sudoers.read_text().splitlines()
                                        if "poweroff" not in line) + "\n")
    result = board.run("--check")
    assert result.returncode == 1 and "MISSING  systemctl poweroff without a password" in result.stdout

    # Or one written before the app could start the board again (Restart on the screen, 14 December):
    # the check says which stage writes it anew, and that stage does.
    assert board.run("--stage", "system").returncode == 0 and board.run("--check").returncode == 0
    systemctl = board.bin / "systemctl"
    assert f", {systemctl} reboot" in board.sudoers.read_text()
    board.sudoers.write_text(board.sudoers.read_text().replace(f", {systemctl} reboot", ""))
    result = board.run("--check")
    assert result.returncode == 1 and "ok       systemctl poweroff without a password" in result.stdout
    assert "MISSING  systemctl reboot without a password; run --stage system" in result.stdout
    assert board.run("--stage", "system").returncode == 0 and board.run("--check").returncode == 0
    board.polkit.unlink()
    board.sudoers.write_text("\n".join(line for line in board.sudoers.read_text().splitlines()
                                        if "poweroff" not in line) + "\n")

    # One of the tuning tool's files is replaced, and the udev rule is edited by hand.
    (board.mic_tool_dir / "libcommand_map.so").write_text("something else\n")
    board.udev.write_text(board.udev.read_text().replace('GROUP="audio"', 'GROUP="plugdev"'))
    result = board.run("--check")
    assert result.returncode == 1
    assert f"MISSING  {board.mic_tool_dir}/libcommand_map.so (Seeed's tuning tool)" in result.stdout
    assert f"ok       {board.mic_tool_dir}/xvf_host" in result.stdout
    assert f"MISSING  {board.udev} (the tuning runs without root)" in result.stdout

    assert board.run("--stage", "system").returncode == 0
    assert board.run("--check").returncode == 0


def test_check_is_told_which_model_files_to_verify(board):
    assert board.run().returncode == 0
    checks = [call for call in board.calls() if "check_board_env.py --models" in call]
    assert checks
    for call in checks:
        assert f"--llm-file {board.model} --llm-sha256 {hashlib.sha256(MODEL_BYTES).hexdigest()}" in call
        assert f"--filler-file {board.filler_model} --filler-sha256 {hashlib.sha256(FILLER_BYTES).hexdigest()}" in call
        assert (f"--lock-voice-file {board.lock_voice_model} "
                f"--lock-voice-sha256 {hashlib.sha256(LOCK_VOICE_BYTES).hexdigest()}") in call
        assert (f"--wake-word-file {board.wake_word_model} "
                f"--wake-word-sha256 {hashlib.sha256(WAKE_WORD_BYTES).hexdigest()}") in call
        assert f"--ocr-data-file {board.ocr_data} --ocr-data-sha256 {hashlib.sha256(OCR_DATA_BYTES).hexdigest()}" in call
        assert (f"--picture-model-file {board.picture_model} "
                f"--picture-model-sha256 {hashlib.sha256(PICTURE_MODEL_BYTES).hexdigest()}") in call
        assert (f"--picture-sees-file {board.picture_sees} "
                f"--picture-sees-sha256 {hashlib.sha256(PICTURE_SEES_BYTES).hexdigest()}") in call
        assert f"--voice-program {board.voice_program} --voice-program-sha256 {hashlib.sha256(VOICE_PROGRAM_BYTES).hexdigest()}" in call
        assert f"--voice-model {board.voice_model} --voice-model-sha256 {hashlib.sha256(VOICE_MODEL_BYTES).hexdigest()}" in call
        assert (f"--voice-tokenizer {board.voice_tokenizer} "
                f"--voice-tokenizer-sha256 {hashlib.sha256(VOICE_TOKENIZER_BYTES).hexdigest()}") in call


def test_check_says_whether_the_microphone_is_plugged_in(board):
    assert board.run().returncode == 0
    result = board.run("--check")
    assert result.returncode == 0
    assert "warn     no Seeed microphone on USB (vendor 2886)" in result.stdout
    board.flag("microphone_plugged_in")
    result = board.run("--check")
    assert result.returncode == 0
    assert "ok       a Seeed microphone is on USB" in result.stdout


def test_check_notices_an_account_that_cannot_open_the_microphone(board):
    assert board.run().returncode == 0
    account = getpass.getuser()
    assert f"ok       {account} is in the audio group" in board.run("--check").stdout
    mine = subprocess.run(["id", "-nG"], capture_output=True, text=True).stdout.split()
    if "audio" in mine:
        pytest.skip("this machine's account is in an audio group of its own")
    (board.state / "added_groups").unlink()
    result = board.run("--check")
    assert result.returncode == 1
    assert f"MISSING  {account} is not in the audio group" in result.stdout


def test_system_stage_logs_the_account_in_at_boot(board):
    account = getpass.getuser()
    missing = f"MISSING  {board.gdm} does not log {account} in at boot"
    assert missing in board.run("--check").stdout

    assert board.run().returncode == 0
    assert board.gdm.read_text().splitlines() == [
        "[daemon]", "AutomaticLoginEnable=true", f"AutomaticLogin={account}"]
    result = board.run("--check")
    assert result.returncode == 0
    assert f"ok       {account} is logged in to the desktop at boot" in result.stdout

    # A file that already has other settings keeps them, and a login for
    # someone else is replaced with this account.
    board.gdm.write_text(
        "[daemon]\n"
        "# AutomaticLoginEnable = true\n"
        "WaylandEnable=false\n"
        "AutomaticLoginEnable=true\n"
        "AutomaticLogin=someone-else\n"
        "\n"
        "[security]\n"
    )
    assert missing in board.run("--check").stdout
    assert board.run("--stage", "system").returncode == 0
    text = board.gdm.read_text()
    assert text.splitlines() == [
        "[daemon]",
        "AutomaticLoginEnable=true",
        f"AutomaticLogin={account}",
        "# AutomaticLoginEnable = true",
        "WaylandEnable=false",
        "",
        "[security]",
    ]
    assert board.run("--check").returncode == 0
    # Already set, so a second run does not write the file again.
    assert board.run("--stage", "system").returncode == 0
    assert board.gdm.read_text() == text


# --- What is on the screen ---------------------------------------------------------

def test_system_stage_logs_the_account_in_to_auras_session_not_the_desktop(board):
    account = getpass.getuser()
    result = board.run("--check")
    assert f"MISSING  {board.session} (Aura's session) is not installed" in result.stdout

    assert board.run().returncode == 0
    entry = board.session.read_text()
    assert f"Exec={board.repo}/boot/aura_session.sh" in entry.splitlines()
    assert "@AURA_" not in entry
    assert os.access(board.repo / "boot" / "aura_session.sh", os.X_OK), "the display manager runs it"
    assert board.account_session() == "aura"
    user = f"/org/freedesktop/Accounts/User{os.getuid()}"
    told = [call for call in board.calls() if " busctl call " in call]
    assert told == [
        f"sudo busctl call org.freedesktop.Accounts {user} org.freedesktop.Accounts.User SetSession s aura",
        f"sudo busctl call org.freedesktop.Accounts {user} org.freedesktop.Accounts.User SetXSession s aura"]
    result = board.run("--check")
    assert result.returncode == 0
    assert f"ok       {account} is logged in to Aura's session, with no desktop behind the app" in result.stdout

    # The account is put back on the Ubuntu desktop (in the login screen's menu, say).
    board.flag("account_session", "ubuntu")
    result = board.run("--check")
    assert result.returncode == 1
    assert f"MISSING  {account} is logged in to the Ubuntu desktop, not Aura's session" in result.stdout
    assert board.run("--stage", "system").returncode == 0
    assert board.account_session() == "aura"

    # The repo moved, or the entry was edited: it no longer starts this repo's session.
    board.session.write_text(entry.replace(str(board.repo), "/somewhere/else"))
    assert f"MISSING  {board.session} (Aura's session)" in board.run("--check").stdout
    assert board.run("--stage", "system").returncode == 0
    assert board.session.read_text() == entry
    assert board.run("--check").returncode == 0

    # In place already, so another run installs and sets nothing again.
    before = board.changes()
    assert board.run("--stage", "system").returncode == 0
    again = board.changes()[len(before):]
    assert not [call for call in again if "busctl" in call or str(board.session) in call], again


def test_the_session_needs_what_the_install_brings():
    script = (REPO / "boot" / "aura_session.sh").read_text()
    packages = setting("APT_PACKAGES").split()
    assert "exec openbox " in script and "openbox" in packages
    for program, package in (("xsetroot", "x11-xserver-utils"), ("xset", "x11-xserver-utils"), ("xdotool", "xdotool"),
                             ("xsetbg", "xloadimage")):
        assert re.search(rf"^ *{program} ", script, re.MULTILINE) and package in packages
    # What hides the pointer is the tree's own, and uses two of the X server's libraries.
    assert re.search(r'^python3 -B "\$\(dirname "\$\{BASH_SOURCE\[0\]\}"\)/hide_pointer.py" &$', script, re.MULTILINE)
    hides = (REPO / "boot" / "hide_pointer.py").read_text()
    for library, package in (("libX11.so.6", "libx11-6"), ("libXfixes.so.3", "libxfixes3")):
        assert f'"{library}"' in hides and package in packages
    # The window manager has no shortcuts or menus of its own: an empty section
    # means none, a missing one would bring Openbox's.
    settings = ElementTree.parse(REPO / "boot" / "openbox.xml").getroot()
    for section in ("keyboard", "mouse"):
        [found] = settings.findall(f"{{http://openbox.org/3.4/rc}}{section}")
        assert len(found) == 0


HIDES_THE_POINTER = "python3 -B REPO/boot/hide_pointer.py"


def run_the_session(folder: Path, picture: bool, xsetbg: str = "exit 0", python3: str = "exit 0") -> list:
    """Run boot/aura_session.sh in a copy of the repo's boot/ with stand-ins
    for the X programs, and give back what it ran, in order. What hides the
    pointer is run beside the rest, so its line comes where it may: it is
    looked for, once in every session, and not given back."""
    boot, programs, calls = folder / "repo" / "boot", folder / "bin", folder / "calls"
    boot.mkdir(parents=True), programs.mkdir()
    for name in ("aura_session.sh", "openbox.xml"):
        shutil.copy(REPO / "boot" / name, boot / name)
    if picture:
        (folder / ".cache" / "aura").mkdir(parents=True)
        (folder / ".cache" / "aura" / "first_picture.png").write_bytes(b"a picture")
    for name in ("xsetroot", "xdotool", "xset", "openbox", "xsetbg", "python3"):
        if name == "xsetbg" and xsetbg is None:
            continue                                # a board without xloadimage
        program = programs / name
        program.write_text(f'#!/bin/bash\necho "{name} $*" >> "{calls}"\n' + {"xsetbg": xsetbg, "python3": python3}.get(name, "exit 0") + "\n")
        program.chmod(0o755)
    ran = subprocess.run(["/bin/bash", str(boot / "aura_session.sh")], capture_output=True, text=True, timeout=30,
                         env={"PATH": f"{programs}:/usr/bin:/bin", "HOME": str(folder)})
    assert ran.returncode == 0, ran.stdout + ran.stderr
    lines = [line.replace(str(folder / "repo"), "REPO").replace(str(folder), "HOME") for line in calls.read_text().splitlines()]
    assert lines.count(HIDES_THE_POINTER) == 1, lines
    return [line for line in lines if line != HIDES_THE_POINTER]


def test_the_session_paints_her_start_once_the_app_has_kept_a_picture_of_it(tmp_path):
    """The user at the panel, 14 December, of the nineteen seconds between NVIDIA's logo and the app's
    window: "can our logo appear after the nvidia logo at least? black screen up for a long time before
    app boot page shows". The session has the screen for the last eight of them."""
    new_board = run_the_session(tmp_path / "new", picture=False)
    assert new_board[0] == "xsetroot -solid black" and not [call for call in new_board if call.startswith("xsetbg")]
    assert new_board[-1].startswith("openbox --config-file ")

    started_before = run_the_session(tmp_path / "started", picture=True)
    assert started_before[:2] == ["xsetroot -solid black",
                                  "xsetbg -center HOME/.cache/aura/first_picture.png -border black"], \
        "black first: a file that is no picture leaves it so (xloadimage 4.1 says so and ends, or falls over)"
    assert started_before[2:] == new_board[1:], "and everything else as it was"


def test_the_session_has_the_pointer_hidden_and_starts_whether_or_not_it_could_be(tmp_path):
    """The user at the panel, 14 December, 23:52: "also hide the ubintu cursor. white cursor appears during
    still image". Every session runs what hides it (run_the_session looks for it), beside the rest: it
    stays for as long as the X server runs, and the session does not wait for it."""
    hidden = run_the_session(tmp_path / "hidden", picture=True)
    not_hidden = run_the_session(tmp_path / "not", picture=True, python3="echo '[session] The pointer is NOT hidden' >&2; exit 1")
    assert hidden == not_hidden and hidden[-1].startswith("openbox --config-file ")
    script = (REPO / "boot" / "aura_session.sh").read_text()
    assert script.index("xsetroot -solid black") < script.index("hide_pointer.py") < script.index("\nexec openbox "), \
        "before the window manager, which is what gives the screen a pointer"


def test_a_picture_that_cannot_be_painted_does_not_keep_the_session_from_starting(tmp_path):
    """Without the window manager the display manager has no session, and the app no screen."""
    fails = run_the_session(tmp_path / "fails", picture=True, xsetbg="echo 'An internal error (SEGV) has occurred.' >&2; exit 1")
    assert fails[-1].startswith("openbox --config-file ")
    no_such_program = run_the_session(tmp_path / "none", picture=True, xsetbg=None)
    assert no_such_program[0] == "xsetroot -solid black" and no_such_program[-1].startswith("openbox --config-file ")


def test_nvidias_logo_is_not_painted_when_the_session_starts(board):
    """NVIDIA's file in the account's home paints its logo at every login."""
    nvidias = 'logo_path="/usr/share/backgrounds/NVIDIA_Login_Logo.png"\nxsetbg -center "${logo_path}" -border white\n'
    board.session_rc.write_text(nvidias)
    assert f"MISSING  {board.session_rc} paints NVIDIA's logo when the session starts" in board.run("--check").stdout
    assert board.session_rc.exists(), "the check changes nothing"

    assert board.run().returncode == 0
    assert not board.session_rc.exists()
    assert (board.home / ".xsessionrc.before-aura").read_text() == nvidias
    assert "ok       nothing paints a logo when the session starts" in board.run("--check").stdout

    # A file of the user's own is left alone.
    board.session_rc.write_text("xset r rate 300 30\n")
    assert board.run("--stage", "system").returncode == 0
    assert board.session_rc.read_text() == "xset r rate 300 30\n"
    assert board.run("--check").returncode == 0


# As JetPack 6 writes it, with the kernel's command line shortened.
BOOT_CONFIG = """\
TIMEOUT 30
DEFAULT primary

MENU TITLE L4T boot options

LABEL primary
      MENU LABEL primary kernel
      LINUX /boot/Image
      INITRD /boot/initrd
      APPEND ${cbootargs} root=PARTUUID=1c856561 rw rootwait mminit_loglevel=4 console=ttyTCU0,115200 console=tty0 nv-auto-config

# When testing a custom kernel, it is recommended that you create a backup of
# the original kernel and add a new entry to this file:
# LABEL backup
#    MENU LABEL backup kernel
#    LINUX /boot/Image.backup
#    APPEND ${cbootargs}
"""
QUIET = "quiet loglevel=0 systemd.show_status=false vt.global_cursor_default=0"
AWAKE = "nvme_core.default_ps_max_latency_us=0"
WAIT = "nvme_core.io_timeout=5"
WAIT_OK = f"ok       the disk's driver is told to wait 5 s for a read, from the first read of a start ({WAIT})"
QUIET_OK = "ok       neither the kernel nor the start's first programs write on the screen at boot"
AWAKE_OK = f"ok       the disk is told not to save power by itself ({AWAKE})"
NOT_STARTED_SINCE = "warn     but the board has not been started since"


def command_line(board) -> str:
    [line] = [line for line in board.boot_config.read_text().splitlines() if line.lstrip().startswith("APPEND")]
    return line


def test_system_stage_keeps_text_off_the_screen_at_boot_and_the_disk_awake(board):
    """The kernel's words go on its command line, the screen's console comes off it (what NVIDIA's initial RAM
    disk writes goes to the console, which is then the serial port), and the disk is told not to save power."""
    board.boot_config.parent.mkdir(parents=True)
    board.boot_config.write_text(BOOT_CONFIG)
    check = board.run("--check").stdout
    assert f"MISSING  text is written on the screen at boot: the kernel's command line lacks one of '{QUIET}' or has 'console=tty0' ({board.boot_config})" in check
    assert f"MISSING  the disk may save power by itself, after which a read has been kept waiting 30 s ({board.boot_config})" in check
    assert (f"MISSING  in the first seconds of a start a read the disk leaves unanswered is waited for 30 s: the kernel's "
            f"command line lacks '{WAIT}' ({board.boot_config}); run --stage system") in check
    assert board.boot_config.read_text() == BOOT_CONFIG, "the check changes nothing"

    assert board.run().returncode == 0
    assert (setting("QUIET_BOOT_WORDS"), setting("QUIET_BOOT_WITHOUT"), setting("DISK_AWAKE_WORDS"), setting("DISK_WAIT_WORDS")) == \
        (QUIET, "console=tty0", AWAKE, WAIT)
    # Only the kernel's command line changed: the screen's console is off it, and the words are at its end.
    before, after = BOOT_CONFIG.splitlines(), board.boot_config.read_text().splitlines()
    changed = [(old, new) for old, new in zip(before, after) if old != new]
    assert " console=tty0 " in before[9] and " console=ttyTCU0,115200 " in before[9]
    assert len(before) == len(after) and changed == [(before[9], f"{before[9].replace(' console=tty0', '')} {QUIET} {AWAKE} {WAIT}")]
    assert " console=ttyTCU0,115200 " in after[9], "the serial console stays: the text is still to be had by cable"
    assert board.boot_config.read_text().endswith("\n")
    kept = board.boot_config.with_name("extlinux.conf.before-aura")
    assert kept.read_text() == BOOT_CONFIG
    assert not board.boot_config.with_name("extlinux.conf.new").exists()
    result = board.run("--check")
    assert result.returncode == 0 and QUIET_OK in result.stdout and AWAKE_OK in result.stdout and WAIT_OK in result.stdout
    assert NOT_STARTED_SINCE not in result.stdout, "where the running kernel's command line cannot be read, nothing is said of it"

    # Already done: the file is not written again, and the copy stays the one from before the first change.
    calls = len(board.changes())
    assert board.run("--stage", "system").returncode == 0
    assert not [call for call in board.changes()[calls:] if "extlinux" in call]

    # A line that has some of the words gets the others, once each.
    board.boot_config.write_text(BOOT_CONFIG.replace("rw rootwait", "rw quiet rootwait"))
    assert board.run("--check").returncode == 1
    assert board.run("--stage", "system").returncode == 0
    line = command_line(board)
    assert line.endswith(f"nv-auto-config loglevel=0 systemd.show_status=false vt.global_cursor_default=0 {AWAKE} {WAIT}")
    assert line.split().count("quiet") == 1 and "console=tty0" not in line.split()
    assert kept.read_text() == BOOT_CONFIG


def test_a_board_installed_before_gets_the_screens_console_taken_off_and_nothing_else_changed(board):
    """The Orin NX had the kernel's words since 11 December and showed the initial RAM disk's lines all the same."""
    board.boot_config.parent.mkdir(parents=True)
    quiet_before = BOOT_CONFIG.replace("nv-auto-config", f"nv-auto-config {QUIET}")
    board.boot_config.write_text(quiet_before)
    check = board.run("--check")
    assert check.returncode == 1 and "MISSING  text is written on the screen at boot" in check.stdout
    assert board.run("--stage", "system").returncode == 0
    words = command_line(board).split()
    assert words == [word for word in quiet_before.splitlines()[9].split() if word != "console=tty0"] + [AWAKE, WAIT]
    assert command_line(board).startswith("      APPEND "), "as far in as it was"
    assert QUIET_OK in board.run("--check").stdout


def test_only_the_screens_console_is_taken_off_and_wherever_it_stands(board):
    """Not a console that only begins like it, and not the serial one; at the line's end, twice, or after a tab."""
    board.boot_config.parent.mkdir(parents=True)
    board.boot_config.write_text(BOOT_CONFIG.replace(
        "console=ttyTCU0,115200 console=tty0 nv-auto-config", "console=tty0\tconsole=ttyTCU0,115200 console=tty01 nv-auto-config console=tty0"))
    assert board.run("--stage", "system").returncode == 0
    words = command_line(board).split()
    assert [word for word in words if word.startswith("console=")] == ["console=ttyTCU0,115200", "console=tty01"]
    assert words[-7:] == ["nv-auto-config", *QUIET.split(), AWAKE, WAIT]


def test_the_check_says_when_the_board_has_not_been_started_since(board):
    """The command line is read at the board's start: what the install wrote holds from the next one."""
    board.boot_config.parent.mkdir(parents=True)
    board.boot_config.write_text(BOOT_CONFIG)
    assert board.run().returncode == 0
    board.running_command_line.write_text(BOOT_CONFIG.splitlines()[9].split("APPEND ${cbootargs} ")[1] + "\n")
    result = board.run("--check")
    assert result.returncode == 0, "nothing is missing"
    assert f"{NOT_STARTED_SINCE}: this start was not quiet" in result.stdout
    assert f"{NOT_STARTED_SINCE}: in this start it still may" in result.stdout
    assert f"{NOT_STARTED_SINCE}: in this start's first seconds it waited as long as before" in result.stdout
    board.running_command_line.write_text(command_line(board).split("APPEND ${cbootargs} ")[1] + "\n")
    assert NOT_STARTED_SINCE not in board.run("--check").stdout

    # Started since, and the driver that was loaded by the initial RAM disk says what it was given.
    board.disk_awake_read.write_text("100000\n")
    result = board.run("--check")
    assert result.returncode == 0 and f"warn     but the disk's driver did not take it: {board.disk_awake_read} says 100000" in result.stdout
    board.disk_awake_read.write_text("0\n")
    assert "did not take it" not in board.run("--check").stdout
    board.disk_wait_read.write_text("30\n")
    result = board.run("--check")
    assert result.returncode == 0 and f"warn     but the disk's driver did not take it: {board.disk_wait_read} says 30" in result.stdout
    board.disk_wait_read.write_text("5\n")
    assert "did not take it" not in board.run("--check").stdout


STALLED = """\
[    5.775393] ubuntu kernel:  nvme0n1: p1 p2 p3 p4 p5 p6 p7 p8 p9 p10 p11 p12 p13 p14 p15
[   37.859834] ubuntu kernel: nvme nvme0: I/O 594 QID 3 timeout, completion polled
[   37.916370] ubuntu kernel: EXT4-fs (nvme0n1p1): mounted filesystem with ordered data mode. Opts: (null). Quota mode: none.
[   68.612034] ubuntu kernel: nvme nvme0: I/O 12 QID 5 timeout, completion polled
"""


def test_the_check_says_when_the_disk_kept_a_read_waiting_in_this_start(board):
    """As the Orin NX's kernel wrote it on 14 December, 11:19; it is said, and is not something the install lacks."""
    assert "ok       in this start the disk left no read unanswered" in board.run("--check").stdout
    board.flag("kernel_log", STALLED)
    result = board.run("--check")
    assert ("warn     in this start the disk left a read unanswered 2 time(s), each found when its wait ran out "
            "('timeout, completion polled' in the kernel's log)") in result.stdout
    assert "MISSING" not in "".join(line for line in result.stdout.splitlines() if "left a read unanswered" in line)


# --- The disk's wait for a read ---------------------------------------------------------
# A read the Orin NX's disk leaves unanswered is found when the driver's wait runs out: thirty
# seconds by itself, and a start of the app stood still that long, twice in one start. The wait is
# put at five seconds twice over: by a word on the kernel's command line, which the driver has
# from the moment it is loaded, and by a udev rule, which holds at once and without that word.

def disk_rule(board) -> list[str]:
    return [line for line in board.disk_wait_udev.read_text().splitlines() if not line.startswith("#")]


def test_system_stage_has_every_nvme_disk_wait_five_seconds_at_once(board):
    """No start of the board is needed for it: the rule is applied to the disks that are there."""
    assert board.disk_wait.read_text() == "30000\n"
    result = board.run("--stage", "system")
    assert result.returncode == 0, result.stdout
    assert disk_rule(board) == \
        ['ACTION=="add|change", SUBSYSTEM=="block", KERNEL=="nvme*", ENV{DEVTYPE}=="disk", ATTR{queue/io_timeout}="5000"']
    calls = board.calls()
    installed = next(number for number, call in enumerate(calls)
                     if call.startswith("install -D -m 644 -o root -g root") and call.endswith(str(board.disk_wait_udev)))
    applied = index_of(calls, "udevadm trigger --subsystem-match=block --sysname-match=nvme* --action=change")
    # The rules are read anew after the file is there and before they are applied, and the install
    # waits for udev to have done it before it says what the disk now waits.
    assert installed < [n for n, call in enumerate(calls) if call == "udevadm control --reload-rules"][-1] < applied
    assert applied < index_of(calls, "udevadm settle")
    assert board.disk_wait.read_text() == "5000\n"
    assert "The disk nvme0n1 now waits 5000 ms for a read" in result.stdout
    assert not (board.block / "zram0" / "queue" / "io_timeout").exists(), "only the NVMe disks"
    # The number is the one of the word on the kernel's line, in the queue's milliseconds.
    assert setting("DISK_WAIT_S") == "5" and setting("DISK_WAIT_WORDS") == f"nvme_core.io_timeout={setting('DISK_WAIT_S')}"


def test_check_says_what_each_disk_waits_and_whether_the_rule_is_there(board):
    assert board.run().returncode == 0
    result = board.run("--check")
    assert result.returncode == 0, result.stdout
    assert f"ok       {board.disk_wait_udev} (every NVMe disk waits 5 s for a read, from when udev comes to it)" in result.stdout
    assert "ok       the disk nvme0n1 waits 5 s for a read now" in result.stdout

    # The board was started again and the rule did not reach the disk, or somebody wrote another number.
    board.disk_wait.write_text("30000\n")
    result = board.run("--check")
    assert result.returncode == 1
    assert ("MISSING  the disk nvme0n1 waits 30000 ms for a read it is not answered, and the app stands still that long; "
            "run --stage system") in result.stdout
    assert board.disk_wait.read_text() == "30000\n", "the check changes nothing"
    assert board.run("--stage", "system").returncode == 0 and board.run("--check").returncode == 0

    # The rule's file was changed, or is gone: the disk has its five seconds until the next start, and not after.
    board.disk_wait_udev.write_text(board.disk_wait_udev.read_text().replace("5000", "30000"))
    result = board.run("--check")
    assert result.returncode == 1 and f"MISSING  {board.disk_wait_udev} (every NVMe disk waits 5 s" in result.stdout
    board.disk_wait_udev.unlink()
    result = board.run("--check")
    assert result.returncode == 1 and f"MISSING  {board.disk_wait_udev} (every NVMe disk waits 5 s" in result.stdout
    assert "ok       the disk nvme0n1 waits 5 s for a read now" in result.stdout


def test_a_second_disk_is_told_and_checked_as_the_first(board):
    """The user has ordered a second NVMe disk."""
    second = board.block / "nvme1n1" / "queue" / "io_timeout"
    second.parent.mkdir(parents=True)
    second.write_text("30000\n")
    result = board.run()
    assert result.returncode == 0
    assert second.read_text() == "5000\n" and "The disk nvme1n1 now waits 5000 ms for a read" in result.stdout
    second.write_text("30000\n")
    result = board.run("--check")
    assert result.returncode == 1
    assert "ok       the disk nvme0n1 waits 5 s for a read now" in result.stdout
    assert "MISSING  the disk nvme1n1 waits 30000 ms" in result.stdout


def test_a_board_with_no_nvme_disk_is_installed_and_checked_without_a_word_about_one(board):
    board.disk_wait.unlink()
    result = board.run()
    assert result.returncode == 0 and "now waits" not in result.stdout
    result = board.run("--check")
    assert result.returncode == 0 and "waits 5 s for a read now" not in result.stdout and "the disk nvme" not in result.stdout
    assert f"ok       {board.disk_wait_udev}" in result.stdout, "the rule is there for the day a disk is"


def test_the_word_alone_is_not_enough_and_neither_is_the_rule(board):
    """Each is checked by itself: the word covers the first reads of a start, the rule a board that lost the word."""
    board.boot_config.parent.mkdir(parents=True)
    board.boot_config.write_text(BOOT_CONFIG)
    assert board.run().returncode == 0
    board.boot_config.write_text(board.boot_config.read_text().replace(f" {WAIT}", ""))
    result = board.run("--check")
    assert result.returncode == 1
    assert f"the kernel's command line lacks '{WAIT}'" in result.stdout
    assert "ok       the disk nvme0n1 waits 5 s for a read now" in result.stdout
    assert AWAKE_OK in result.stdout and QUIET_OK in result.stdout, "the other words are there"
    assert board.run("--stage", "system").returncode == 0
    assert command_line(board).split().count(WAIT) == 1 and board.run("--check").returncode == 0


def test_a_boot_configuration_without_a_command_line_is_left_alone(board):
    board.boot_config.parent.mkdir(parents=True)
    board.boot_config.write_text("TIMEOUT 30\nDEFAULT primary\n")
    result = board.run("--stage", "system")
    assert result.returncode == 1
    assert "has no APPEND line" in result.stderr + result.stdout
    assert board.boot_config.read_text() == "TIMEOUT 30\nDEFAULT primary\n"
    assert not [call for call in board.calls() if "extlinux" in call]


def test_a_board_without_that_boot_configuration_is_installed_all_the_same(board):
    result = board.run()
    assert result.returncode == 0
    assert f"warn     no {board.boot_config}" in board.run("--check").stdout


# --- The fan ---------------------------------------------------------------------

def fan_rows(text: str, profile: str) -> list[tuple[int, int, int, int]]:
    """The rows of one profile of a fan file: the margin under 105 C, the hysteresis, the PWM, the rpm."""
    block = re.search(rf"^\s*FAN_PROFILE {profile} \{{\n(.*?)^\s*\}}", text, re.M | re.S).group(1)
    return [tuple(int(number) for number in line.split()) for line in block.splitlines() if not line.strip().startswith("#")]


def fan_rpm(rows: list, mean_c: float) -> float:
    """What the daemon has the fan turn at, at that temperature: between two rows, in proportion."""
    margin = 105 - mean_c
    for (low, _, _, fast), (high, _, _, slow) in zip(rows, rows[1:]):
        if low <= margin <= high:
            return fast + (slow - fast) * (margin - low) / (high - low)
    raise AssertionError(f"no row for a margin of {margin}")


def test_system_stage_gives_the_fan_the_installs_profile_and_starts_its_daemon_anew(board):
    """17 December: with NVIDIA's profile a reading took the junction to 93 C, the fan at 4050 rpm of 6000."""
    assert board.fan_follows() == "quiet"
    result = board.run("--stage", "system")
    assert result.returncode == 0, result.stdout + result.stderr

    # NVIDIA's own file belongs to NVIDIA's package, and is as it was. The link to it is kept beside, as a link,
    # and what the daemon reads is a file of its own.
    assert board.nvidias_fan_file.read_text() == NVIDIAS_FAN_FILE
    assert board.fan_kept.is_symlink() and os.readlink(board.fan_kept) == str(board.nvidias_fan_file)
    assert board.fan_config.is_file() and not board.fan_config.is_symlink()
    assert sorted(path.name for path in board.fan_config.parent.glob("nvfancontrol.conf*")) == \
        ["nvfancontrol.conf", "nvfancontrol.conf.before-aura"], "nothing of the change is left lying"

    # The profile is added before the places the temperature is taken at, written as NVIDIA writes its own, and
    # named as the one to follow. Every other line is NVIDIA's, in its order.
    text = board.fan_config.read_text()
    assert ("\tFAN_PROFILE aura {\n"
            "\t\t#TEMP \tHYST\tPWM\tRPM\n"
            "\t\t0\t0\t255\t6000\n"
            "\t\t19\t0\t255\t6000\n"
            "\t\t25\t0\t187\t4000\n"
            "\t\t31\t0\t187\t4000\n"
            "\t\t70\t0\t0\t0\n"
            "\t\t105\t0\t0\t0\n"
            "\t}\n"
            "\tTHERMAL_GROUP 0 {\n") in text
    assert text.count("FAN_PROFILE aura {") == 1
    assert re.findall(r"^\s*FAN_DEFAULT_PROFILE.*$", text, re.M) == ["\tFAN_DEFAULT_PROFILE aura"]
    ours = fan_rows(text, "aura")
    block = text[text.index("\tFAN_PROFILE aura {"):text.index("\tTHERMAL_GROUP")]
    rest = [line for line in text.replace(block, "").splitlines() if not line.startswith("# LedgerAI: ")]
    assert rest == NVIDIAS_FAN_FILE.replace("FAN_DEFAULT_PROFILE quiet", "FAN_DEFAULT_PROFILE aura").splitlines()
    assert [line for line in text.splitlines() if line.startswith("# LedgerAI: ")] == text.splitlines()[:3]
    assert fan_rows(text, "quiet") == fan_rows(NVIDIAS_FAN_FILE, "quiet") and ours == fan_rows(text, "aura")

    # The daemon goes by what it noted before, not by the file, until the note is removed: stopped, the
    # note removed, started, in that order, and after the file is in place.
    calls = board.calls()
    in_place = index_of(calls, f"sudo mv {board.fan_config}.new {board.fan_config}")
    stopped = index_of(calls, "sudo systemctl stop nvfancontrol.service")
    assert "sudo systemctl reset-failed nvfancontrol.service" in calls
    forgotten = index_of(calls, f"sudo rm -f {board.fan_status}")
    started = index_of(calls, "sudo systemctl start nvfancontrol.service")
    assert in_place < stopped < forgotten < started
    assert board.fan_follows() == "aura"
    assert "It says it follows it: FAN1:FAN_PROFILE:aura" in result.stdout
    assert "NOT CONFIRMED" not in result.stdout


def test_the_fans_profile_is_nvidias_at_rest_and_at_full_speed_well_under_the_users_92(board):
    """What the numbers are for. The daemon goes by the mean of five places, and the junction is the hottest of
    them: 3.5 C above the mean under the load of 17 December, 4.3 at the most (the lead's log of that reading)."""
    assert board.run("--stage", "system").returncode == 0
    ours = fan_rows(board.fan_config.read_text(), "aura")
    quiet = fan_rows(NVIDIAS_FAN_FILE, "quiet")
    assert [row[0] for row in ours] == sorted(row[0] for row in ours) and ours[0][0] == 0 and ours[-1][0] == 105

    # At 80 C and under, where the board is at rest, in a conversation and in a long read, the fan turns as it did.
    for mean in (40, 55, 62.4, 66, 72.6, 74, 77, 80):
        assert fan_rpm(ours, mean) == fan_rpm(quiet, mean), mean
    assert round(fan_rpm(ours, 72.6)) == 3856, "what the Orin NX's fan was read at with that mean: 3914 rpm"
    # 20 December, 18:31: a long read, a mean of 77.1 to 78.0 and the junction at 81 C, with the fan at 5258 to
    # 5605 rpm by the rows of before; "very loud". Now NVIDIA's 4000.
    assert [fan_rpm(ours, mean) for mean in (77.1, 77.7, 78.0)] == [4000] * 3

    # Over it NVIDIA's holds 4000 rpm until 94 C; the install's goes to all the fan has by 86 C.
    assert [fan_rpm(quiet, mean) for mean in (75, 80, 87.4, 94)] == [4000] * 4 and fan_rpm(quiet, 95) == 6000
    assert [round(fan_rpm(ours, mean)) for mean in (75, 80, 83, 86, 87.4, 100)] == [4000, 4000, 5000, 6000, 6000, 6000]
    for cooler, hotter in zip(range(35, 105), range(36, 106)):
        assert fan_rpm(ours, cooler) <= fan_rpm(ours, hotter), "never slower as it gets hotter"
        assert fan_rpm(ours, cooler) >= fan_rpm(quiet, cooler), "and never slower than NVIDIA's"

    # Full speed is reached before the junction is at the 92 the user named, counted with the most it was above the mean.
    full_from = next(mean for mean in range(60, 106) if fan_rpm(ours, mean) == 6000)
    assert full_from == 86 and full_from + 4.3 < 92
    # What the script says of it, to the user and in the file, is what the rows are.
    assert setting("FAN_FULL_FROM_C") == str(full_from) and setting("FAN_AS_NVIDIAS_TO_C") == "80"
    assert setting("FAN_MARGIN_UNDER_C") == "105" and setting("FAN_FULL_RPM") == "6000"
    assert setting("FAN_PROFILE_ROWS").split() == [f"{margin}:{pwm}:{rpm}" for margin, _, pwm, rpm in ours]
    assert all(hysteresis == 0 for _, hysteresis, _, _ in ours + quiet)


def test_check_says_which_profile_the_fan_has_and_changes_nothing(board):
    before = board.fan_config.read_text()
    result = board.run("--check")
    assert result.returncode == 1
    assert f"MISSING  {board.fan_config}: the fan's profile is 'quiet', not the install's" in result.stdout
    assert board.fan_config.is_symlink() and board.fan_config.read_text() == before and not board.fan_kept.exists()
    assert board.fan_follows() == "quiet" and board.changes() == []

    assert board.run().returncode == 0
    result = board.run("--check")
    assert result.returncode == 0, result.stdout
    assert (f"ok       {board.fan_config}: the fan is at full speed from 86 C "
            "(the profile 'aura'; up to 80 C it turns as NVIDIA has it; rows 0:255:6000 19:255:6000 25:187:4000 31:187:4000 70:0:0 105:0:0)") in result.stdout
    assert "ok       nvfancontrol.service runs (which profile it follows is root's to ask: sudo nvfancontrol -q)" in result.stdout

    # NVIDIA's link is put back (its package set up anew, or somebody's hand), or a row is another.
    ours = board.fan_config.read_text()
    board.fan_config.unlink()
    board.fan_config.symlink_to(board.nvidias_fan_file)
    result = board.run("--check")
    assert result.returncode == 1 and "the fan's profile is 'quiet', not the install's" in result.stdout
    board.fan_config.unlink()
    board.fan_config.write_text(ours.replace("\t\t19\t0\t255\t6000\n", "\t\t20\t0\t255\t6000\n"))
    result = board.run("--check")
    assert result.returncode == 1
    assert (f"MISSING  {board.fan_config}: its profile 'aura' is not the install's, row for row "
            "(full speed from 86 C; rows 0:255:6000 19:255:6000 25:187:4000 31:187:4000 70:0:0 105:0:0); run --stage system") in result.stdout
    # The profile is there and the file does not name it; or it is there twice.
    board.fan_config.write_text(ours.replace("FAN_DEFAULT_PROFILE aura", "FAN_DEFAULT_PROFILE cool"))
    result = board.run("--check")
    assert result.returncode == 1 and "the fan's profile is 'cool', not the install's" in result.stdout
    block = ours[ours.index("\tFAN_PROFILE aura {"):ours.index("\tTHERMAL_GROUP")]
    board.fan_config.write_text(ours.replace(block, block + block))
    assert board.run("--check").returncode == 1
    # Also when the second has no row of its own: which of the two the daemon would go by is not known.
    board.fan_config.write_text(ours.replace(block, block + "\tFAN_PROFILE aura {\n\t}\n"))
    result = board.run("--check")
    assert result.returncode == 1 and "its profile 'aura' is not the install's, row for row" in result.stdout
    assert board.run("--stage", "system").returncode == 0 and board.fan_config.read_text() == ours
    # A row that is a comment is no row.
    board.fan_config.write_text(ours.replace("\t\t19\t0\t255\t6000\n", "\t\t#19\t0\t255\t6000\n"))
    assert board.run("--check").returncode == 1

    assert board.run("--stage", "system").returncode == 0 and board.run("--check").returncode == 0
    assert board.fan_config.read_text() == ours


def test_check_says_when_the_fans_daemon_does_not_run(board):
    assert board.run().returncode == 0
    (board.state / "fan_daemon").unlink()
    result = board.run("--check")
    assert result.returncode == 1
    assert "MISSING  nvfancontrol.service does not run, so nothing sets the fan by the temperature" in result.stdout
    assert f"ok       {board.fan_config}: the fan is at full speed from 86 C" in result.stdout


def test_a_daemon_that_does_not_say_it_follows_the_profile_is_named_in_the_stage(board):
    """It is up, so the stage has done what it can; which profile it goes by is its own word, and the user reads it."""
    board.flag("fan_says", "FAN1:FAN_PROFILE:quiet\nFAN1:FAN_GOVERNOR:cont\n")
    result = board.run("--stage", "system")
    assert result.returncode == 0
    assert ("NOT CONFIRMED: asked which profile it follows (sudo nvfancontrol -q), it said: "
            "FAN1:FAN_PROFILE:quiet") in result.stdout
    assert "It says it follows it" not in result.stdout
    board.flag("fan_says", "")
    result = board.run("--stage", "system")
    assert "The fan's profile is 'aura' already" in result.stdout, "the file is right, and is not made again"


def test_a_stage_run_again_leaves_the_fan_and_its_daemon_alone(board):
    assert board.run("--stage", "system").returncode == 0
    text, calls = board.fan_config.read_text(), len(board.calls())
    result = board.run("--stage", "system")
    assert result.returncode == 0 and "The fan's profile is 'aura' already (full speed from 86 C)" in result.stdout
    again = board.calls()[calls:]
    assert not [call for call in again if "nvfancontrol" in call], "the fan is not left to itself for a moment for nothing"
    assert board.fan_config.read_text() == text and board.fan_kept.is_symlink()


def test_a_board_given_a_profile_by_hand_gets_the_installs(board):
    """The lead's script of 17 December, for the Orin NX before the install had this: a file in the link's place, a
    profile of the same name with full speed from 85 C, and NVIDIA's content kept beside, as a file."""
    by_hand = NVIDIAS_FAN_FILE.replace("\tTHERMAL_GROUP 0 {\n", (
        "\tFAN_PROFILE aura {\n"
        "\t\t#TEMP \tHYST\tPWM\tRPM\n"
        "\t\t0\t0\t255\t6000\n"
        "\t\t20\t0\t255\t6000\n"
        "\t\t31\t0\t187\t4000\n"
        "\t\t70\t0 \t0\t0\n"
        "\t\t105\t0 \t0 \t0\n"
        "\t}\n"
        "\tTHERMAL_GROUP 0 {\n")).replace("FAN_DEFAULT_PROFILE quiet", "FAN_DEFAULT_PROFILE aura")
    board.fan_config.unlink()
    board.fan_config.write_text(by_hand)
    board.fan_kept.write_text(NVIDIAS_FAN_FILE)
    board.fan_status.write_text(board.fan_status.read_text().replace("quiet", "aura"))
    result = board.run("--check")
    assert result.returncode == 1 and "its profile 'aura' is not the install's, row for row" in result.stdout

    result = board.run("--stage", "system")
    assert result.returncode == 0, result.stdout + result.stderr
    text = board.fan_config.read_text()
    assert text.count("FAN_PROFILE aura {") == 1 and fan_rows(text, "aura")[1] == (19, 0, 255, 6000)
    assert text.count("\t}\n") == NVIDIAS_FAN_FILE.count("\t}\n") + 1, "the profile of before is gone whole"
    assert board.fan_kept.read_text() == NVIDIAS_FAN_FILE and not board.fan_kept.is_symlink(), "what was kept first stays"
    assert "sudo systemctl start nvfancontrol.service" in board.calls(), "the daemon reads its file when it starts"
    assert f"ok       {board.fan_config}: the fan is at full speed from 86 C" in board.run("--check").stdout


@pytest.mark.parametrize("ends", ["at once", "again and again"])
def test_a_daemon_that_does_not_stay_up_with_the_profile_gets_its_file_back(board, ends):
    """A fan nothing sets is worse than NVIDIA's profile."""
    if ends == "at once":
        board.flag("fan_daemon_ends_with", "aura")
    else:
        board.flag("fan_daemon_keeps_ending")
    result = board.run("--stage", "system")
    assert result.returncode == 1
    assert "nvfancontrol.service did not stay up with the profile 'aura'" in result.stderr + result.stdout
    assert "the file is as it was again" in result.stderr + result.stdout
    assert board.fan_config.is_symlink() and os.readlink(board.fan_config) == str(board.nvidias_fan_file)
    assert board.fan_config.read_text() == NVIDIAS_FAN_FILE
    assert not list(board.fan_config.parent.glob("nvfancontrol.conf.was")) and not list(board.fan_config.parent.glob("*.new"))
    # It was started once more, with what was there, and its note of the profile was removed for that too.
    calls = board.calls()
    # systemd gives up a unit that ended too often, and is told to forget that before each start.
    assert [call for call in calls if call.startswith("sudo systemctl") and "nvfancontrol" in call] == \
        ["sudo systemctl stop nvfancontrol.service", "sudo systemctl reset-failed nvfancontrol.service",
         "sudo systemctl start nvfancontrol.service"] * 2
    assert calls.count(f"sudo rm -f {board.fan_status}") == 2
    assert index_of(calls, f"sudo mv {board.fan_config}.was {board.fan_config}") < \
        [number for number, call in enumerate(calls) if call == "sudo systemctl start nvfancontrol.service"][-1]
    assert board.fan_follows() == "quiet"
    result = board.run("--check")
    assert "the fan's profile is 'quiet', not the install's" in result.stdout


@pytest.mark.parametrize("change, said", [
    (("\tTMARGIN ENABLED\n", ""), "its temperatures are not margins (it has no TMARGIN ENABLED)"),
    (("\tTMARGIN ENABLED\n", "\t#TMARGIN ENABLED\n"), "its temperatures are not margins"),
    (("GROUP_MAX_TEMP 105", "GROUP_MAX_TEMP 95"), "its margins are not counted from 105 C"),
    (("<FAN 1>\n", "<FAN 1>\n\tTMARGIN ENABLED\n<FAN 2>\n"), "it is for 2 fans, not for one"),
    (("\tFAN_DEFAULT_PROFILE quiet\n", ""), "it does not name one profile to follow"),
    (("6000", "2900"), "no row of it has the fan at 6000 rpm, so it is for another fan"),
])
def test_a_fan_file_that_counts_otherwise_is_left_as_it_is(board, change, said):
    """NVIDIA has a file for each of its modules. In one that counts otherwise the rows would mean something else."""
    other = NVIDIAS_FAN_FILE.replace(*change)
    assert other != NVIDIAS_FAN_FILE
    board.nvidias_fan_file.write_text(other)
    result = board.run("--stage", "system")
    assert result.returncode == 1
    assert f"{board.fan_config} is not a file the fan's profile can be added to: {said}" in result.stderr + result.stdout
    assert "nothing was changed" in result.stderr + result.stdout
    assert board.fan_config.is_symlink() and board.fan_config.read_text() == other and not board.fan_kept.exists()
    assert not [call for call in board.calls() if "nvfancontrol" in call]
    assert board.fan_follows() == "quiet"
    assert "MISSING" in next(line for line in board.run("--check").stdout.splitlines() if str(board.fan_config) in line)


def test_a_board_without_the_fans_file_is_installed_and_the_check_says_it_is_missing(board):
    board.fan_config.unlink()
    result = board.run()
    assert f"There is no {board.fan_config}, so the fan is NOT given the profile 'aura'" in result.stdout
    assert result.returncode == 1 and "Stage units" in result.stdout, "the other stages ran, and the check at the end says it"
    assert f"MISSING  no {board.fan_config}, which NVIDIA's fan control goes by" in result.stdout
    assert not [call for call in board.calls() if "nvfancontrol" in call and call.startswith("sudo")]


def test_the_fans_profile_is_made_the_same_by_the_boards_awk():
    """The board's awk is mawk; a Mac's is another. What either makes of NVIDIA's file is held to above; this
    holds the script to what both take: no interval in a pattern, and no line break in a value given to awk."""
    script = SCRIPT.read_text()
    functions = script[script.index("fan_rows() {"):script.index("# The USB sound cards that are plugged in")]
    assert "fan_file_with_our_profile() {" in functions and "fan_file_is_not_known() {" in functions
    for line in functions.splitlines():
        if line.lstrip().startswith("#"):
            continue
        assert not re.search(r"/[^/]*\{\d+(,\d*)?\}[^/]*/", line), line
    assert """-v rows="$(fan_rows | tr '\\n' ';')\"""" in functions


# --- Unit files --------------------------------------------------------------------

def test_render_units_fills_in_this_account_and_these_folders(board, tmp_path):
    out = tmp_path / "rendered"
    result = board.run("--render-units", str(out))
    assert result.returncode == 0, result.stderr
    assert sorted(path.name for path in out.iterdir()) == \
        ["aura-clocks.service", "aura-ingest.service", "aura-panel-light.service", "aura-promote.service",
         "aura-promote.timer", "aura-recovery-watch.service",
         "aura-recovery-watch.timer", "aura-update-guard.service",
         "aura-update-guard.timer", "aura4.service", "xvf3800-tuning.service"]
    uid = os.getuid()
    main_unit = (out / "aura4.service").read_text()
    # The folder may be missing (the "-"): a power cut in the middle of an update's swap leaves the
    # tree under another name, and the unit has to start all the same for the way back to be run.
    for line in (f"User={getpass.getuser()}", f"WorkingDirectory=-{board.repo}",
                 f'Environment="HOME={board.home}"', f'Environment="XDG_RUNTIME_DIR=/run/user/{uid}"',
                 f"ExecStartPre=-{board.guard} start {board.repo}",
                 f"ExecStart={board.start} {board.repo}"):
        assert line in main_unit.splitlines()
    # The way back is run before the tree's own boot script, and a failure of it does not keep her from starting.
    lines = main_unit.splitlines()
    assert lines.index(f"ExecStartPre=-{board.guard} start {board.repo}") < \
        lines.index(f"ExecStart={board.start} {board.repo}")
    # Every two minutes it is looked whether a start after an update stands still: as the app's
    # account, which is the tree's owner, by the copy outside the tree.
    watch = (out / "aura-update-guard.service").read_text().splitlines()
    for line in ("Type=oneshot", f"User={getpass.getuser()}",
                 f"ExecStart={board.guard} watch {board.repo} aura4.service"):
        assert line in watch
    assert "[Install]" not in watch, "its timer runs it, and nothing else"
    timer = (out / "aura-update-guard.timer").read_text().splitlines()
    for line in ("OnUnitActiveSec=2min", "WantedBy=timers.target"):
        assert line in timer
    assert not [line for line in timer if line.startswith("OnCalendar=")], \
        "by the time since it last ran: the board's clock is wrong after a power cut"
    # A name typed with no port is ports 80 and 443. The account is not root.
    # The bounding set stays whole: narrowed, sudo cannot become root, and
    # "sudo systemctl poweroff" would not shut the board down.
    assert "AmbientCapabilities=CAP_NET_BIND_SERVICE" in main_unit.splitlines()
    assert not [line for line in main_unit.splitlines() if line.startswith("CapabilityBoundingSet=")]
    # The ingest is started by a script of the tree, which says where the ingest is: the unit does not.
    ingest = (out / "aura-ingest.service").read_text()
    assert f"ExecStart={board.repo}/boot/start_ingest.sh" in ingest.splitlines()
    assert f'Environment="HOME={board.home}"' in ingest.splitlines(), "the script finds the environment by it"
    assert 'exec "$AURA_VENV_DIR/bin/python3" -u "$AURA_REPO_DIR/aura/ingest/run.py"' in \
        (REPO / "boot" / "start_ingest.sh").read_text().splitlines()
    assert (REPO / "aura" / "ingest" / "run.py").read_text().rstrip().endswith('if __name__ == "__main__":\n    sys.exit(main())')
    tuning = (out / "xvf3800-tuning.service").read_text()
    # The tuning runs as the account, not root, and before the app.
    for line in (f"User={getpass.getuser()}", "Before=aura4.service",
                 f"ExecStart=/usr/bin/python3 -B {board.repo}/boot/tune_xvf3800.py agc_20_ec"):
        assert line in tuning.splitlines()
    clocks = (out / "aura-clocks.service").read_text().splitlines()
    # The clocks are set by root (NVIDIA's tool refuses anyone else), once NVIDIA's unit has
    # put the board in its power mode, and what they were before is kept for stopping the unit.
    assert not [line for line in clocks if line.startswith(("User=", "Group="))]
    for line in ("After=nvpmodel.service", "Before=aura4.service", "ExecStart=/usr/bin/jetson_clocks"):
        assert line in clocks
    kept = [line.split()[-1] for line in clocks if "--store" in line]
    assert kept and [line.split()[-1] for line in clocks if "--restore" in line] == kept
    for text in (main_unit, ingest, tuning, "\n".join(clocks), "\n".join(watch), "\n".join(timer),
                 (out / "aura-panel-light.service").read_text()):
        assert "@AURA_" not in text
        assert "/home/ledger" not in text and "Aura4" not in text
    assert board.changes() == []


def test_a_placeholder_the_script_does_not_know_stops_the_install(board):
    template = board.repo / "setup" / "units" / "aura4.service.in"
    template.write_text(template.read_text() + "Environment=X=@AURA_SOMETHING_NEW@\n")
    result = board.run("--stage", "units")
    assert result.returncode == 1
    assert "@AURA_SOMETHING_NEW@" in result.stdout
    assert not board.units_dir.exists()


def test_the_ingests_script_becomes_the_ingest_of_its_own_tree(tmp_path):
    """The unit runs boot/start_ingest.sh. Whatever the folder and the account are, it starts the ingest that
    lies beside it with the environment's Python, unbuffered, and as the same process: what systemd tells the
    unit reaches the ingest, and the app tells by that process which tree the ingest was started from."""
    tree, home = tmp_path / "Any Folder" / "tree", tmp_path / "home of somebody"
    (tree / "boot").mkdir(parents=True)
    for name in ("start_ingest.sh", "paths.sh"):
        shutil.copy(REPO / "boot" / name, tree / "boot" / name)
    python = home / environment_name(tree) / "bin" / "python3"
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/bash\necho "pid $$"\nprintf "[%s]\\n" "$@"\n')
    python.chmod(0o755)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    started = subprocess.Popen([str(tree / "boot" / "start_ingest.sh")], cwd=elsewhere, text=True,
                               env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = started.communicate(timeout=20)
    assert started.returncode == 0, err
    assert out.splitlines() == [f"pid {started.pid}", "[-u]", f"[{tree.resolve()}/aura/ingest/run.py]"]
    # What it starts is there, and it is run, not read: git keeps that it may be, and so a deploy and a pack do.
    named = re.search(r'"\$AURA_REPO_DIR/(aura/[^"]+)"', (REPO / "boot" / "start_ingest.sh").read_text()).group(1)
    assert (REPO / named).is_file()
    assert os.access(REPO / "boot" / "start_ingest.sh", os.X_OK)
    if (REPO / ".git").exists():
        listed = subprocess.run(["git", "ls-files", "-s", "boot/start_ingest.sh"], cwd=REPO, capture_output=True, text=True).stdout
        assert listed.startswith("100755 "), listed
    # With no environment it fails, and systemd starts the unit again: it does not stand there as if it ran.
    python.unlink()
    assert subprocess.run([str(tree / "boot" / "start_ingest.sh")], env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                          capture_output=True).returncode != 0


def test_the_ingests_unit_of_before_starts_the_ingest_of_its_tree(tmp_path):
    """The Orin NX's unit runs `python3 -u .../aura/rag/ingest.py`, and a pack cannot change a unit. That file
    becomes boot/start_ingest.sh, as the same process and in the folder systemd gave it, so the ingest the old
    unit starts is the tree's own, and the app tells which tree it runs from as it does with the new unit."""
    tree, home = tmp_path / "Any Folder" / "tree", tmp_path / "home of somebody"
    (tree / "boot").mkdir(parents=True)
    (tree / "aura" / "rag").mkdir(parents=True)
    for name in ("start_ingest.sh", "paths.sh"):
        shutil.copy(REPO / "boot" / name, tree / "boot" / name)
    shutil.copy(REPO / "aura" / "rag" / "ingest.py", tree / "aura" / "rag" / "ingest.py")
    python = home / environment_name(tree) / "bin" / "python3"
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/bash\necho "pid $$"\necho "in $PWD"\nprintf "[%s]\\n" "$@"\n')
    python.chmod(0o755)
    started = subprocess.Popen([sys.executable, "-u", str(tree / "aura" / "rag" / "ingest.py")], cwd=tree, text=True,
                               env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out, err = started.communicate(timeout=20)
    assert started.returncode == 0, err
    assert out.splitlines() == [f"pid {started.pid}", f"in {tree}", "[-u]", f"[{tree.resolve()}/aura/ingest/run.py]"]
    # It is all the file does: nothing of the old ingest came back with it.
    assert sorted(path.name for path in (REPO / "aura" / "rag").iterdir() if path.name != "__pycache__") == ["ingest.py"]
    assert "import" not in (REPO / "aura" / "rag" / "ingest.py").read_text().replace("import os", "").replace(
        "from pathlib import Path", "")


# --- what a pack brings: --from-pack and --prepare -------------------------------------------

def for_a_pack(board, tmp_path):
    """The tree a pack is in, beside the copy of the script apply runs (board.repo), and the way back as a
    hand installed it: what --from-pack must leave as it is."""
    tree = tmp_path / "LedgerAI"
    (tree / "aura").mkdir(parents=True)
    for path, text in ((board.guard, "the guard a hand installed\n"), (board.apply, "APPLY_VERSION=1\n"),
                       (board.apply_key, "the key a hand installed\n")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    board.flag("as_root")
    for package in setting("APT_PACKAGES").split():
        with (board.state / "apt_installed").open("a") as listed:
            listed.write(package + "\n")
    return tree, {"AURA_TREE": str(tree), "AURA_ACCOUNT": getpass.getuser()}


@pytest.mark.parametrize("tree_says, outside", [
    ("https://elsewhere.example/aura/manifest.json\n", "https://elsewhere.example/aura/manifest.json\n"),
    ("http://elsewhere.example/aura/manifest.json\n", "https://before.example/manifest.json\n"),
    ('https://a"b.example/manifest.json\n', "https://before.example/manifest.json\n"),
    (None, "https://before.example/manifest.json\n"),
], ids=["moved", "not https", "a quote", "no file"])
def test_a_pack_has_the_restore_page_look_where_the_app_looks(board, tmp_path, tree_says, outside):
    """The app writes a new address to data/update_url when the update file moved; the restore page's copy
    outside the tree follows at the next pack, so a restore whose data/ is gone still finds it."""
    tree, more = for_a_pack(board, tmp_path)
    board.recovery_url.parent.mkdir(parents=True, exist_ok=True)
    board.recovery_url.write_text("https://before.example/manifest.json\n")
    if tree_says is not None:
        (tree / "data").mkdir()
        (tree / "data" / "update_url").write_text(tree_says)
    result = board.run("--from-pack", more=more)
    assert result.returncode == 0, result.stdout + result.stderr
    assert board.recovery_url.read_text() == outside


def test_a_pack_installs_what_is_roots_from_its_own_copy_for_the_tree_in_place(board, tmp_path):
    """apply runs the pack's copy of the script as root: the stages system and units, asking nothing, for the
    account and the tree it names. The units name the tree, never the copy; the way back is left as it is."""
    tree, more = for_a_pack(board, tmp_path)
    result = board.run("--from-pack", more=more)
    assert result.returncode == 0, result.stdout + result.stderr
    app = (board.units_dir / "aura4.service").read_text()
    assert f"WorkingDirectory=-{tree}\n" in app and str(board.repo) not in app
    assert f"ExecStartPre=+{board.apply} {tree} {getpass.getuser()}\n" in app
    assert f"ExecStart={tree}/boot/start_ingest.sh\n" in (board.units_dir / "aura-ingest.service").read_text()
    assert board.guard.read_text() == "the guard a hand installed\n"
    assert board.apply.read_text() == "APPLY_VERSION=1\n" and board.apply_key.read_text() == "the key a hand installed\n"
    assert board.start.is_file(), "the first copy of the restore page is installed even from a pack: a pack that never starts cannot wait for promote"
    assert f"ExecStart={board.start} {tree}" in app
    assert "Every system package is in place" in result.stdout
    assert not [call for call in board.calls() if call.startswith(("apt-get", "venv-python", "python3 -m venv", "curl -L --fail --retry 3 -C - -o " + str(board.model)))]
    assert not board.venv.exists(), "the environment is the account's, made by --prepare"
    # What runs beside the app is started again when its unit changed, and only then; the app's own unit is the one starting.
    assert "systemctl try-restart aura-ingest.service" in board.calls()
    assert "systemctl try-restart aura4.service" not in board.calls()
    (board.state / "calls.log").unlink()
    assert board.run("--from-pack", more=more).returncode == 0
    assert not [call for call in board.calls() if "try-restart" in call]


def test_a_pack_installs_only_the_system_packages_that_are_missing(board, tmp_path):
    tree, more = for_a_pack(board, tmp_path)
    listed = (board.state / "apt_installed").read_text().splitlines()
    (board.state / "apt_installed").write_text("\n".join(name for name in listed if name != "xloadimage") + "\n")
    assert board.run("--from-pack", more=more).returncode == 0
    assert "apt-get update" in board.calls()
    assert [call for call in board.calls() if call.startswith("apt-get install")] == ["apt-get install -y xloadimage"]


def test_a_pack_upgrades_only_what_it_asks_and_never_the_boards_own(board, tmp_path):
    """A fix of Ubuntu's comes by a tap when the pack lists it (APT_UPGRADES); nothing else is upgraded."""
    tree, more = for_a_pack(board, tmp_path)
    (board.state / "apt_versions").write_text("ca-certificates 20230311\ntzdata 2024a\nopenssl 3.0.2\n")
    with (board.state / "apt_installed").open("a") as listed:
        listed.write("ca-certificates\nnvidia-l4t-kernel\n")
    asks = "ca-certificates>=20240203 tzdata>=2024a openssl nvidia-l4t-kernel linux-image-tegra not-installed"
    result = board.run("--from-pack", more={**more, "FAKE_APT_UPGRADES": asks})
    assert result.returncode == 0, result.stdout + result.stderr
    assert "apt-get update" in board.calls()
    assert [call for call in board.calls() if call.startswith("apt-get install")] == [
        "apt-get install -y --only-upgrade -o Dpkg::Options::=--force-confold -o Dpkg::Options::=--force-confdef "
        "ca-certificates openssl"], "tzdata is new enough; the board's own and what is not installed are left"
    assert "nvidia-l4t-kernel is not upgraded by a pack" in result.stdout
    assert "Upgraded, as the pack asks: ca-certificates" in result.stdout


def test_a_pack_that_asks_for_no_upgrade_reads_no_lists(board, tmp_path):
    tree, more = for_a_pack(board, tmp_path)
    (board.state / "apt_versions").write_text("ca-certificates 20240203\n")
    with (board.state / "apt_installed").open("a") as listed:
        listed.write("ca-certificates\n")
    for asks in ("", "ca-certificates>=20240203"):
        (board.state / "calls.log").unlink(missing_ok=True)
        assert board.run("--from-pack", more={**more, "FAKE_APT_UPGRADES": asks}).returncode == 0
        assert not [call for call in board.calls() if call.startswith("apt-get")]


def test_an_upgrade_that_fails_fails_no_start(board, tmp_path):
    tree, more = for_a_pack(board, tmp_path)
    (board.state / "apt_versions").write_text("ca-certificates 1\n")
    with (board.state / "apt_installed").open("a") as listed:
        listed.write("ca-certificates\n")
    (board.bin / "apt-get").write_text('#!/bin/bash\necho "apt-get $*" >> "$FAKE_STATE/calls.log"\nexit 100\n')
    result = board.run("--from-pack", more={**more, "FAKE_APT_UPGRADES": "ca-certificates"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert "what is to be upgraded waits for the next pack" in result.stdout


def test_the_list_of_upgrades_names_nothing_of_the_boards_own():
    """A puck that does not start cannot be reached once it is out: no pack upgrades its kernel or firmware."""
    for entry in setting("APT_UPGRADES").split():
        name = entry.split(">=")[0]
        assert not any(fnmatch.fnmatch(name, pattern) for pattern in setting("APT_NEVER_UPGRADED").split()), name


def test_a_unit_or_a_rule_a_later_install_drops_is_removed_from_the_puck(board, tmp_path):
    """Nobody can reach a puck that is out to take away what a pack no longer has."""
    tree, more = for_a_pack(board, tmp_path)
    assert board.run("--from-pack", more=more).returncode == 0
    listed = board.installed_list.read_text().splitlines()
    assert str(board.units_dir / "aura4.service") in listed and str(board.sudoers) in listed
    assert not [path for path in listed if "usr-local-lib-aura" in path], "the way back is never on it"
    dropped_unit, dropped_rule = board.units_dir / "aura-old-thing.service", board.udev.parent / "73-ledgerai-old.rules"
    elsewhere = tmp_path / "somewhere-else" / "file"
    for path in (dropped_unit, dropped_rule, elsewhere):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("of an install before\n")
    board.installed_list.write_text("\n".join(listed + [str(dropped_unit), str(dropped_rule), str(elsewhere)]) + "\n")
    (board.state / "calls.log").unlink()
    result = board.run("--from-pack", more=more)
    assert result.returncode == 0, result.stdout + result.stderr
    assert not dropped_unit.exists() and not dropped_rule.exists()
    assert elsewhere.exists() and "is left: it is in no folder this install writes to" in result.stdout
    calls = board.calls()
    assert "systemctl disable --now aura-old-thing.service" in calls and "udevadm control --reload-rules" in calls
    assert board.installed_list.read_text().splitlines() == listed
    assert (board.units_dir / "aura4.service").exists()


def test_the_apps_own_unit_is_never_removed_and_the_first_install_removes_nothing(board, tmp_path):
    tree, more = for_a_pack(board, tmp_path)
    stray = board.units_dir / "aura-stray.service"
    stray.parent.mkdir(parents=True, exist_ok=True)
    stray.write_text("put there by a hand\n")
    assert board.run("--from-pack", more=more).returncode == 0
    assert stray.exists(), "with no list before, nothing is known to be the install's"
    listed = board.installed_list.read_text().splitlines()
    board.installed_list.write_text("\n".join(listed) + "\n")
    app = board.units_dir / "aura4.service"
    assert app.exists()
    calls_before = len(board.calls())
    assert board.run("--from-pack", more=more).returncode == 0
    assert not [call for call in board.calls()[calls_before:] if call.startswith("systemctl disable")]


def test_from_pack_is_roots_and_apply_names_the_tree_and_the_account(board, tmp_path):
    tree, more = for_a_pack(board, tmp_path)
    assert board.run("--from-pack", more={"AURA_TREE": str(tree)}).returncode == 64
    (board.state / "as_root").unlink()
    result = board.run("--from-pack", more=more)
    assert result.returncode == 1 and "--from-pack is root's" in result.stderr
    assert board.changes() == []


def test_prepare_makes_the_environment_and_the_models_once(board):
    """The updater makes a pack's environment and models before the pack is put in place, as the account;
    apply asks again at the start, where they are whole and nothing is fetched."""
    result = board.run("--prepare")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (board.venv / "installed-versions.txt").read_text() == "stand-in==1.0\n"
    assert board.model.read_bytes() == MODEL_BYTES and board.voice_model.read_bytes() == VOICE_MODEL_BYTES
    assert not [call for call in board.calls() if call.startswith(("sudo", "apt-get", "systemctl"))], "nothing of root's"
    (board.state / "calls.log").unlink()
    board.flag("offline")
    result = board.run("--prepare")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "The Python environment for this tree is whole" in result.stdout and "The models for this tree are whole" in result.stdout
    assert not [call for call in board.calls() if call.startswith(("curl", "venv-python -m pip", "python3 -m venv"))]


def test_a_tap_takes_a_pack_whose_environment_needs_a_library_only_its_stage_system_brings(board, tmp_path):
    """The lead, 24 December, 09:43: the tap of 2fb29031 was refused. Its --prepare checked the environment,
    whose sign-in browser needs libwebp.so.6, which only stage system puts there, and that runs at the start
    after the tap (--from-pack). So --prepare lets that library be missing, and nothing else."""
    (board.state / "webp_on_the_board").unlink()
    result = board.run("--prepare")
    assert result.returncode == 0, result.stdout + result.stderr
    assert [call for call in board.calls() if "check_board_env.py" in call][-1].endswith("check_board_env.py --system-later")
    assert (board.venv / "installed-versions.txt").is_file(), "the environment is whole for the pack"
    # Until it is there, a check made otherwise says so, the install's own too.
    checks = board.run("--stage", "python")
    assert checks.returncode != 0 and "MISSING  import PySide6.QtWebEngineQuick" in checks.stdout
    assert "--system-later" not in [call for call in board.calls() if "check_board_env.py" in call][-1]
    tree, more = for_a_pack(board, tmp_path)
    assert board.run("--from-pack", more=more).returncode == 0
    assert (board.lib_dir / "libwebp.so.6.0.2").read_bytes() == WEBP_BYTES, "the start after the tap brings it"


def test_prepare_puts_the_models_where_it_is_told_and_takes_none_away(board, tmp_path):
    """Made for a pack that is not in place yet: the models go where the running tree's are, and a model only
    the running tree loads stays, for it and for the pack's being put back."""
    models = tmp_path / "running" / "models"
    models.mkdir(parents=True)
    old = models / setting("LLM_MODELS_NO_LONGER_USED").split()[0]
    old.write_text("the running tree's model\n")
    assert board.run("--prepare", more={"AURA_MODELS_DIR": str(models)}).returncode == 0
    assert (models / setting("LLM_MODEL_FILE")).read_bytes() == MODEL_BYTES and old.exists()
    assert not board.model.exists()


def test_an_environment_whose_check_fails_is_not_taken_for_whole(board):
    board.flag("env_broken")
    assert board.run("--prepare").returncode != 0
    assert not (board.venv / "installed-versions.txt").exists()


def environments(board) -> list[str]:
    return sorted(path.name for path in board.home.glob("aura-env*"))


def a_tree(folder: Path, requirements: str) -> str:
    """A tree whose environment has a name of its own, and an environment by that name, made before."""
    (folder / "setup").mkdir(parents=True)
    (folder / "setup" / "requirements-board.txt").write_text(requirements)
    return environment_name(folder)


def test_a_pack_is_made_beside_the_running_trees_environment_and_no_other_is_left(board, tmp_path):
    """Two at the most: the updater makes a pack as LedgerAI.next beside LedgerAI; the environment that tree
    runs with stays, one an installed unit names stays, and any other goes before the new one is made."""
    running = a_tree(tmp_path / "LedgerAI", "what runs\n")
    named = "aura-env-111111111111"
    for name in (running, named, "aura-env-000000000000", "aura-env"):
        (board.home / name / "bin").mkdir(parents=True)
    board.units_dir.mkdir(parents=True, exist_ok=True)
    (board.units_dir / "aura-ingest.service").write_text(f'Environment="PATH={board.home}/{named}/bin:/usr/bin"\n')
    shutil.copytree(board.repo / "assets", tmp_path / "LedgerAI.next" / "assets")
    result = board.run("--prepare", more={"AURA_TREE": str(tmp_path / "LedgerAI.next"), "AURA_MODELS_DIR": str(board.repo / "models")})
    assert result.returncode == 0, result.stdout + result.stderr
    assert environments(board) == sorted([running, named, board.venv.name])
    assert "Removed " + str(board.home / "aura-env-000000000000") in result.stdout
    # Whole, it asks nothing and removes nothing.
    (board.home / "aura-env-222222222222").mkdir()
    assert board.run("--prepare", more={"AURA_TREE": str(tmp_path / "LedgerAI.next"), "AURA_MODELS_DIR": str(board.repo / "models")}).returncode == 0
    assert (board.home / "aura-env-222222222222").is_dir()


def test_the_tree_a_pack_not_yet_proven_is_put_back_to_keeps_its_environment(board, tmp_path):
    running = a_tree(tmp_path / "LedgerAI", "what runs\n")
    previous = a_tree(tmp_path / "LedgerAI.previous", "what ran before\n")
    (tmp_path / "LedgerAI" / ".update_pending").write_text("a checksum\n")
    for name in (running, previous):
        (board.home / name).mkdir()
    shutil.copytree(board.repo / "assets", tmp_path / "LedgerAI" / "assets")
    assert board.run("--prepare", more={"AURA_TREE": str(tmp_path / "LedgerAI"), "AURA_MODELS_DIR": str(board.repo / "models")}).returncode == 0
    assert environments(board) == sorted([running, previous, board.venv.name])


def test_an_environment_is_made_from_the_boards_python_not_from_an_environment_on_the_path(board, tmp_path):
    """20 December, the Orin NX: start_aura.sh made a pack's environment under the unit's PATH, whose first
    python3 was ~/aura-env's; the new one's python3 was a link into it, and --tidy then removed ~/aura-env."""
    assert setting("SYSTEM_PYTHON") == "/usr/bin/python3"
    other = tmp_path / "an-environment" / "bin"
    other.mkdir(parents=True)
    (other / "python3").write_text(f'#!/bin/sh\necho "the environment\'s python3 $*" >> "{board.state}/calls.log"\nexit 1\n')
    (other / "python3").chmod(0o755)
    result = board.run("--prepare", more={"PATH": f"{other}:{board.bin}:/usr/bin:/bin:/usr/sbin:/sbin",
                                          "VIRTUAL_ENV": str(other.parent)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"python3 -m venv --clear --system-site-packages {board.venv}" in board.calls()
    assert not [call for call in board.calls() if call.startswith("the environment's python3")]
    script = SCRIPT.read_text()
    assert not re.search(r"^[^#]*(?<![\w/$\"])python3 -m venv", script, re.M), "only $SYSTEM_PYTHON makes an environment"


def test_start_aura_makes_the_environment_with_a_path_that_names_no_environment():
    text = (REPO / "boot" / "start_aura.sh").read_text()
    line = text[text.index("--prepare") - 200:text.index("--prepare")]
    assert "env -u VIRTUAL_ENV -u PYTHONHOME -u PYTHONPATH PATH=/usr/local/bin:/usr/bin:/bin" in line


def test_the_units_path_names_the_trees_own_environment(board):
    assert board.run("--stage", "units").returncode == 0
    assert f'Environment="PATH={board.venv}/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"\n' in (board.units_dir / "aura4.service").read_text()
    assert f'Environment="PATH={board.venv}/bin:/usr/local/bin:/usr/bin:/bin"\n' in (board.units_dir / "aura-ingest.service").read_text()


def test_tidy_keeps_an_environment_whose_python_a_kept_one_runs(board):
    """What the Orin NX had after 18:06 on 20 December: the new environment's python3 a link into ~/aura-env.
    Removing ~/aura-env would leave it with no Python, so it stays."""
    (board.home / "aura-env" / "bin").mkdir(parents=True)
    (board.home / "aura-env" / "bin" / "python3").write_text("#!/bin/sh\n")
    (board.venv / "bin").mkdir(parents=True)
    (board.venv / "bin" / "python3").symlink_to(board.home / "aura-env" / "bin" / "python3")
    (board.home / "aura-env-000000000000").mkdir()
    assert board.run("--tidy").returncode == 0
    assert environments(board) == sorted([board.venv.name, "aura-env"])


def test_once_a_pack_is_proven_one_environment_is_left_and_the_old_models_go(board):
    named = "aura-env-111111111111"
    for name in (board.venv.name, named, "aura-env-000000000000", "aura-env"):
        (board.home / name).mkdir(parents=True, exist_ok=True)
    board.units_dir.mkdir(parents=True, exist_ok=True)
    (board.units_dir / "aura4.service").write_text(f'Environment="PATH={board.home}/{named}/bin:/usr/bin"\n')
    old = board.repo / "models" / setting("LLM_MODELS_NO_LONGER_USED").split()[0]
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_text("a model of before\n")
    result = board.run("--tidy")
    assert result.returncode == 0, result.stdout + result.stderr
    assert environments(board) == sorted([board.venv.name, named]), "the one a unit names goes once the unit does not"
    assert not old.exists()
    assert not [call for call in board.calls() if call.startswith(("sudo", "apt-get", "systemctl", "curl"))]
    (board.units_dir / "aura4.service").unlink()
    assert board.run("--tidy").returncode == 0
    assert environments(board) == [board.venv.name]


def test_the_stage_units_installs_apply_and_its_key_and_the_check_holds_them(board):
    assert board.run("--stage", "units").returncode == 0
    assert board.apply.read_bytes() == (REPO / "setup" / "apply.sh").read_bytes()
    assert board.apply_key.read_bytes() == (REPO / "aura" / "device" / "update_key.pub").read_bytes()
    assert os.access(REPO / "setup" / "apply.sh", os.X_OK)
    if (REPO / ".git").exists():
        listed = subprocess.run(["git", "ls-files", "-s", "setup/apply.sh"], cwd=REPO, capture_output=True, text=True).stdout
        assert listed.startswith("100755 ") or not listed, listed
    said = board.run("--check").stdout
    assert re.search(r"^ok +\S+apply \(version 1\) and its key", said, re.M), said
    board.apply.write_text("APPLY_VERSION=0\n")
    said = board.run("--check").stdout
    assert re.search(r"^MISSING .*apply \(version 0\) or its key differs from the tree's setup/apply.sh \(version 1\)", said, re.M), said
    board.apply.unlink()
    assert re.search(r"^MISSING .*apply or its key .*run --stage units", board.run("--check").stdout, re.M)


def test_no_unit_names_a_file_of_the_app():
    """A unit's file is root's once it is installed: no deploy and no pack of the pucks' update changes it. On
    18 December the ingest's unit named aura/rag/ingest.py and the ingest moved; a board with the new tree and
    the unit of before went on running the old ingest. What a unit runs is a script of boot/, or a file the
    install puts outside the tree."""
    for template in sorted((REPO / "setup" / "units").glob("*.in")):
        for line in template.read_text().splitlines():
            if line.startswith(("ExecStart", "ExecStop", "ExecReload")):
                assert "@AURA_REPO_DIR@/aura/" not in line, f"{template.name}: {line}"
                assert "@AURA_VENV_DIR@/bin/python" not in line, f"{template.name}: {line}"


def test_units_the_script_installs_are_the_ones_ops_controls():
    conf = (REPO / "ops" / "jetson.conf").read_text()
    ops_units = re.search(r'^JETSON_UNITS="([^"]+)"', conf, re.M).group(1).split()
    pairs = [pair.split(":") for pair in setting("UNITS").split()]
    assert [name for name, _ in pairs] == ops_units
    for _, template in pairs:
        assert (REPO / template).is_file()
    # Units that run once at boot are installed too, but ops does not restart or watch them.
    boot_pairs = [pair.split(":") for pair in setting("BOOT_UNITS").split()]
    assert not {name for name, _ in boot_pairs} & set(ops_units)
    for _, template in boot_pairs:
        assert (REPO / template).is_file()
        assert "Type=oneshot" in (REPO / template).read_text()
    # A timer and the unit it runs: installed, and ops neither restarts nor watches them.
    timed_pairs = [pair.split(":") for pair in setting("TIMED_UNITS").split()]
    assert not {name for name, _ in timed_pairs} & set(ops_units)
    timers = [name for name, _ in timed_pairs if name.endswith(".timer")]
    assert timers and {name for name, _ in timed_pairs} == \
        set(timers) | {name.replace(".timer", ".service") for name in timers}, "each timer with the unit of its name"
    for name, template in timed_pairs:
        assert ("[Install]" in (REPO / template).read_text()) == name.endswith(".timer")
    # No other unit file is left next to them to be installed by hand.
    assert sorted(str(path.relative_to(REPO)) for path in (REPO / "setup" / "units").glob("*")) == \
        sorted(template for _, template in pairs + boot_pairs + timed_pairs)


def test_every_unit_the_app_unit_waits_for_is_installed():
    """aura4.service names other units in After= and Wants=; one that is never installed is silently skipped."""
    installed = {pair.split(":")[0] for pair in (setting("UNITS") + " " + setting("BOOT_UNITS")).split()}
    template = (REPO / "setup" / "units" / "aura4.service.in").read_text()
    named = set()
    for line in re.findall(r"^(?:After|Wants|Requires)=(.*)$", template, re.M):
        named |= set(line.split())
    from_the_system = {"network.target", "display-manager.service"}
    assert named - from_the_system <= installed
    assert "xvf3800-tuning.service" in named


# --- The update's way back, outside the tree -----------------------------------------
# A pack of the update replaces the whole tree, boot script and all: one that broke or left out
# what puts it back could never be put back. So the install copies that script to a place the
# app's account cannot write, and the app's unit runs the copy before anything of the tree.

def test_the_way_back_is_installed_before_the_unit_that_runs_it(board):
    assert board.run("--stage", "units").returncode == 0
    assert board.guard.read_bytes() == (REPO / "setup" / "update_guard.sh").read_bytes()
    assert os.access(board.guard, os.X_OK)
    calls = board.calls()
    its = index_of(calls, "install -D -m 755 -o root -g root")
    assert calls[its].endswith(f"setup/update_guard.sh {board.guard}"), calls[its]
    assert its < index_of(calls, "install -m 644 -o root -g root"), "the unit names it, and is installed after it"
    assert f"ExecStartPre=-{board.guard} start {board.repo}" in (board.units_dir / "aura4.service").read_text()


def test_the_way_back_is_where_the_apps_account_cannot_write():
    """The account owns the tree and its own home; a pack is unpacked as that account."""
    assert setting("GUARD_OWNER") == "root"
    place = Path(setting("GUARD_FILE"))
    assert place.is_absolute() and place.parts[1] == "usr", place
    assert not {"home", "tmp", "var", "opt"} & set(place.parts)
    assert (REPO / setting("GUARD_SOURCE")).is_file() and os.access(REPO / setting("GUARD_SOURCE"), os.X_OK)


def test_check_says_when_the_way_back_is_missing_differs_or_could_be_changed(board):
    assert board.run().returncode == 0
    said = f"ok       {board.guard} is the tree's setup/update_guard.sh, and {getpass.getuser()}'s"
    result = board.run("--check")
    assert result.returncode == 0 and said in result.stdout
    assert "ok       aura-update-guard.timer installed and enabled" in result.stdout
    assert "ok       aura-update-guard.service installed (run by its timer)" in result.stdout
    assert "ok       aura-recovery-watch.timer installed and enabled" in result.stdout
    assert "ok       aura-recovery-watch.service installed (run by its timer)" in result.stdout
    assert "ok       the restore page is the tree's" in result.stdout

    # The tree has a newer one than the board was installed with: an update does not install it.
    source = board.repo / "setup" / "update_guard.sh"
    source.write_text(source.read_text() + "# changed\n")
    result = board.run("--check")
    assert result.returncode == 1
    assert f"MISSING  {board.guard} differs from the tree's setup/update_guard.sh; run --stage units" in result.stdout
    assert board.run("--stage", "units").returncode == 0 and board.run("--check").returncode == 0

    # It is somebody else's than it must be, or cannot be run.
    board.guard.chmod(0o644)
    result = board.run("--check")
    assert result.returncode == 1 and f"MISSING  {board.guard} is {getpass.getuser()}'s and not" in result.stdout
    assert "or cannot be run" in result.stdout
    board.guard.chmod(0o755)
    assert board.run("--check").returncode == 0

    board.guard.unlink()
    result = board.run("--check")
    assert result.returncode == 1 and f"MISSING  {board.guard} (puts a pack of the update back" in result.stdout


def test_a_way_back_that_is_another_accounts_is_missing(board):
    """On a board it must be root's: the app's account, which a pack is unpacked as, could change any other."""
    assert board.run().returncode == 0
    board.guard_owner = "somebody-else"
    result = board.run("--check")
    assert result.returncode == 1
    assert (f"MISSING  {board.guard} is {getpass.getuser()}'s and not somebody-else's, or cannot be run: "
            "a pack could change it; run --stage units") in result.stdout


# --- The panel's light: header pin 7 --------------------------------------------------
# The panel is lit by a line wired to header pin 7, whose pad does not drive as the board starts.
# setup/panel_light.py makes it drive, as root, once at every start (tests/setup/test_panel_light.py);
# the install copies it out of the tree, has it run at once, and --check says what it found.

def test_what_makes_the_pin_an_output_is_installed_before_its_unit_and_run_at_once(board):
    result = board.run("--stage", "units")
    assert result.returncode == 0, result.stdout
    assert board.panel_light.read_bytes() == (REPO / "setup" / "panel_light.py").read_bytes()
    assert os.access(board.panel_light, os.X_OK)
    calls = board.calls()
    its = [call for call in calls if call.startswith("install ") and call.endswith(f"setup/panel_light.py {board.panel_light}")]
    assert len(its) == 1 and its[0].startswith("install -D -m 755 -o root -g root "), its
    assert "sudo " + its[0] in calls, "root's: the account cannot write there"
    unit = [call for call in calls if call.startswith("install -m 644 -o root -g root")
            and call.endswith("aura-panel-light.service")]
    assert len(unit) == 1 and calls.index(its[0]) < calls.index(unit[0]), "the units name it"
    unit = (board.units_dir / "aura-panel-light.service").read_text()
    assert f"ExecStart={board.panel_light} output" in unit.splitlines() and "@AURA_" not in unit
    app = (board.units_dir / "aura4.service").read_text().splitlines()
    assert f"ExecStartPre=-{board.panel_light} lit" in app and f"ExecStopPost=-{board.panel_light} lit" in app
    # Run now, where it would otherwise be at the next start of the board: once the unit is there and enabled.
    assert index_of(calls, "systemctl enable") < index_of(calls, "sudo systemctl restart aura-panel-light.service")
    assert "Header pin 7 drives (the panel's light): 0x0000000a written at 0x02448030" in result.stdout


def test_a_board_whose_pin_cannot_be_made_to_drive_is_installed_all_the_same_and_the_check_says_so(board):
    board.flag("pin_7_is_not_that_pad")
    result = board.run("--stage", "units")
    assert result.returncode == 0, result.stdout
    assert "FAILED" not in result.stdout
    assert "Header pin 7 could NOT be made to drive: the register at 0x02448030 reads 0x00000000" in result.stdout
    assert "journalctl -u aura-panel-light.service -b" in result.stdout
    # Everything of the stage is there: the units after it too, and the timer is started.
    assert (board.units_dir / "aura-update-guard.timer").is_file()
    assert "systemctl start aura-update-guard.timer" in board.calls()
    assert board.run().returncode == 1, "the check at the end of an install says what is missing"
    result = board.run("--check")
    assert result.returncode == 1
    assert ("MISSING  header pin 7 does not drive: the register at 0x02448030 reads 0x00000000, which is not how "
            "the kernel says soc_gpio59_pac6 is set") in result.stdout
    assert "ok       aura-panel-light.service installed and enabled" in result.stdout


def test_check_asks_of_every_unit_that_is_enabled_whether_it_is(board):
    """It took an enabled unit for one that a timer runs, and did not ask: the list of the enabled
    was searched while it was still being written, and whoever wrote it was ended by that."""
    assert board.run().returncode == 0
    enabled = ("aura4.service", "aura-ingest.service", "xvf3800-tuning.service", "aura-clocks.service",
               "aura-panel-light.service", "aura-update-guard.timer", "aura-recovery-watch.timer",
               "aura-promote.timer")
    for _ in range(3):
        result = board.run("--check")
        for unit in enabled:
            assert f"ok       {unit} installed and enabled" in result.stdout, unit
        assert result.stdout.count("(run by its timer)") == 3 and "Broken pipe" not in result.stdout
    (board.state / "enabled_aura4.service").unlink()
    result = board.run("--check")
    assert result.returncode == 1 and "MISSING  aura4.service is installed but not enabled" in result.stdout


def test_check_says_that_the_pin_drives_and_what_was_found(board):
    assert board.run().returncode == 0
    result = board.run("--check")
    assert result.returncode == 0, result.stdout
    for line in (f"ok       {board.panel_light} is the tree's setup/panel_light.py, and {getpass.getuser()}'s",
                 "ok       header pin 7 drives since this start (9.02 s after the kernel's): 0x0000000a written at "
                 "0x02448030, where 0x0000005a was. The kernel: enable-input=0 pull=2 tristate=0",
                 "ok       the line was put high then: a panel wired to pin 7 is lit when nothing of ours runs",
                 f"ok       {getpass.getuser()} is in the gpio group (the header's lines)",
                 "ok       gpiod", "ok       jetson-gpio-common"):
        assert line in result.stdout, line
    assert board.changes() == [call for call in board.changes() if "--check" not in call]


def test_check_says_missing_after_a_start_of_the_board_at_which_the_unit_did_not_run(board):
    """The note is in /run, which is empty at every start: no note, and the pin is as the firmware left it."""
    assert board.run().returncode == 0
    board.panel_note.unlink()
    result = board.run("--check")
    assert result.returncode == 1
    assert (f"MISSING  header pin 7 has not been made an output since this board started (no {board.panel_note}); "
            "run --stage units") in result.stdout
    assert board.run("--stage", "units").returncode == 0 and board.run("--check").returncode == 0


def test_check_says_whose_the_line_was_when_it_was_not_put_high(board):
    board.flag("panel_line", "held")
    assert board.run().returncode == 0
    result = board.run("--check")
    assert result.returncode == 0
    assert "ok       the line was another program's then, which decides whether the panel is lit" in result.stdout
    board.flag("panel_line", "no")
    assert board.run("--stage", "units").returncode == 0
    result = board.run("--check")
    assert result.returncode == 0, "the pad drives; that the line was not put high is said, and the app does it at its start"
    assert "warn     the line could not be put high then; journalctl -u aura-panel-light.service -b says why" in result.stdout


def test_check_says_when_what_makes_the_pin_an_output_is_missing_differs_or_could_be_changed(board):
    assert board.run().returncode == 0
    source = board.repo / "setup" / "panel_light.py"
    source.write_text(source.read_text() + "# changed\n")
    result = board.run("--check")
    assert result.returncode == 1
    assert f"MISSING  {board.panel_light} differs from the tree's setup/panel_light.py; run --stage units" in result.stdout
    assert board.run("--stage", "units").returncode == 0 and board.run("--check").returncode == 0

    board.panel_light.chmod(0o644)
    result = board.run("--check")
    assert result.returncode == 1
    assert f"MISSING  {board.panel_light} is {getpass.getuser()}'s and not" in result.stdout
    assert "it runs as root, and the app's account could change it" in result.stdout
    board.panel_light.chmod(0o755)

    board.guard_owner = "somebody-else"         # on a board: root. The stand-in's copy is the test's own account's.
    assert f"MISSING  {board.panel_light} is {getpass.getuser()}'s and not somebody-else's" in board.run("--check").stdout
    board.guard_owner = getpass.getuser()

    board.panel_light.unlink()
    result = board.run("--check")
    assert result.returncode == 1
    assert f"MISSING  {board.panel_light} (makes header pin 7 an output at every start;" in result.stdout


def test_check_notices_an_account_that_cannot_drive_the_line(board):
    assert board.run().returncode == 0
    mine = subprocess.run(["id", "-nG"], capture_output=True, text=True).stdout.split()
    if "gpio" in mine:
        pytest.skip("this machine's account is in a gpio group of its own")
    (board.state / "added_groups").write_text("audio\nvideo\nsystemd-journal\n")
    result = board.run("--check")
    assert result.returncode == 1
    assert (f"MISSING  {getpass.getuser()} is not in the gpio group, so the app cannot put the panel's light out "
            "or on; run --stage system") in result.stdout


def test_check_warns_on_a_jetpack_whose_kernel_does_not_keep_a_line_that_is_let_go(board):
    """Before L4T 36.5 the kernel gave a line that was let go to its pad's other function (NVIDIA's forum)."""
    assert board.run().returncode == 0
    warning = "warn     L4T R36.4: before R36.5 the kernel gives a line that is let go to its pad's other function"
    result = board.run("--check")       # the stand-in is R36, REVISION: 4.3
    assert result.returncode == 0 and warning in result.stdout
    (board.etc / "nv_tegra_release").write_text(        # the Orin NX's
        "# R36 (release), REVISION: 5.2, GCID: 46426093, BOARD: generic, EABI: aarch64, DATE: Thu Jul 16 18:56:22 UTC 2026\n")
    result = board.run("--check")
    assert result.returncode == 0 and "the kernel gives a line that is let go" not in result.stdout


# --- Microphone tuning ---------------------------------------------------------------

def tuning_constant(name: str) -> str:
    """A constant at the top of boot/tune_xvf3800.py."""
    tree = ast.parse((REPO / "boot" / "tune_xvf3800.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and node.targets[0].id == name:
            return node.value.value
    raise AssertionError(f"boot/tune_xvf3800.py has no {name}")


def test_tuning_script_and_install_script_agree():
    assert tuning_constant("XVF_HOST_PATH") == setting("XVF_HOST_DIR") + "/xvf_host"
    assert tuning_constant("USB_VENDOR") == setting("MIC_USB_VENDOR")
    names = [pair.split(":")[0] for pair in setting("XVF_HOST_FILES").split()]
    # The program, the command table it loads, and the USB half; it is told to use nothing else.
    assert names == MIC_TOOL_FILES
    # The account is put in the group the udev rule gives the microphone to.
    assert setting("MIC_GROUP") in setting("ACCOUNT_GROUPS").split()
    # xvf_host's USB library needs libusb, and the tuning script waits with lsusb.
    assert {"libusb-1.0-0", "usbutils"} <= set(setting("APT_PACKAGES").split())


def test_tuning_tool_comes_from_one_fixed_commit_with_checksums():
    assert re.fullmatch(r"[0-9a-f]{40}", setting("XVF_HOST_COMMIT"))
    assert f"/{setting('XVF_HOST_COMMIT')}/" in setting("XVF_HOST_URL")
    assert not re.search(r"/(master|main|HEAD)/", setting("XVF_HOST_URL"))
    for pair in setting("XVF_HOST_FILES").split():
        assert re.fullmatch(r"[0-9a-f]{64}", pair.split(":")[1]), pair


def test_udev_rule_keeps_pulseaudio_off_the_usb_sound_cards(board):
    """PulseAudio opens every sound card when it starts and keeps it for five seconds: on the Orin NX
    the app could not open its loudspeaker for the first seconds of every start (14 December)."""
    assert board.run("--stage", "system").returncode == 0
    rules = [line for line in board.usb_sound_udev.read_text().splitlines() if not line.startswith("#")]
    assert rules == ['SUBSYSTEM=="sound", KERNEL=="card*", SUBSYSTEMS=="usb", ENV{PULSE_IGNORE}="1", ENV{ACP_IGNORE}="1"']
    calls = board.calls()
    # Applied to the cards that are plugged in, once the rule is where udev reads it.
    wrote = next(number for number, call in enumerate(calls)
                 if call.startswith("install -D -m 644 -o root -g root") and call.endswith(str(board.usb_sound_udev)))
    applied = calls.index("udevadm trigger --subsystem-match=sound --action=change")
    assert wrote < applied and "udevadm control --reload-rules" in calls[wrote:applied]
    # The rule names no card: the app's loudspeaker is whichever USB card is not the microphone.
    config = (REPO / "aura" / "core" / "config.py").read_text()
    assert 'driver == "USB-Audio" and name != MIC_CARD' in config
    assert "UACDemoV10" not in board.usb_sound_udev.read_text() and "Array" not in board.usb_sound_udev.read_text()


def test_check_says_whether_the_cards_that_are_plugged_in_are_marked(board):
    board.plug_in_the_sound_cards()
    result = board.run("--check")
    assert f"MISSING  {board.usb_sound_udev} (PulseAudio leaves the USB sound cards alone); run --stage system" in result.stdout
    for card in ("UACDemoV10", "Array"):
        assert f"warn     the sound card {card} is not marked as not PulseAudio's; run --stage system, or plug it in again" \
            in result.stdout
    assert "HDA" not in result.stdout and "APE" not in result.stdout, "the board's own cards stay PulseAudio's"
    assert board.changes() == [], "asking udev about a card changes nothing"

    assert board.run().returncode == 0
    result = board.run("--check")
    assert result.returncode == 0
    assert f"ok       {board.usb_sound_udev} (PulseAudio leaves the USB sound cards alone)" in result.stdout
    for card in ("UACDemoV10", "Array"):
        assert f"ok       the sound card {card} is marked as not PulseAudio's" in result.stdout
    assert "is not marked" not in result.stdout

    # PulseAudio took the two before the rule was there (the Orin NX on 14 December), and keeps them
    # until it is next started: said, and nothing is missing.
    (board.state / "pulseaudio_cards").write_text(
        "0\talsa_card.platform-3510000.hda\tmodule-alsa-card.c\n"
        "1\talsa_card.usb-Jieli_Technology_UACDemoV1.0_4150344C3631350A-00\tmodule-alsa-card.c\n")
    result = board.run("--check")
    assert result.returncode == 0
    assert "warn     PulseAudio still has a USB sound card, taken before the rule was there" in result.stdout
    (board.state / "pulseaudio_cards").write_text("0\talsa_card.platform-3510000.hda\tmodule-alsa-card.c\n")
    assert "PulseAudio still has" not in board.run("--check").stdout

    # The rule is edited by hand: it no longer keeps PulseAudio off anything.
    board.usb_sound_udev.write_text(board.usb_sound_udev.read_text().replace("PULSE_IGNORE", "PULSE_IGNORED"))
    result = board.run("--check")
    assert result.returncode == 1
    assert f"MISSING  {board.usb_sound_udev} (PulseAudio leaves the USB sound cards alone); run --stage system" in result.stdout
    assert board.run("--stage", "system").returncode == 0 and board.run("--check").returncode == 0


def test_a_board_with_no_sound_card_plugged_in_is_checked_without_a_word_about_cards(board):
    assert board.run().returncode == 0
    result = board.run("--check")
    assert result.returncode == 0 and "the sound card" not in result.stdout


def test_udev_rule_gives_the_microphone_to_the_accounts_group(board):
    assert board.run("--stage", "system").returncode == 0
    rules = [line for line in board.udev.read_text().splitlines() if not line.startswith("#")]
    assert rules == ['SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="2886", GROUP="audio", MODE="0664"']


# --- The lists agree with the code ---------------------------------------------------

# Removed from Python's standard library after 3.10, which is what the board runs.
STDLIB_ON_THE_BOARD = set(sys.stdlib_module_names) | {"cgi", "audioop", "imghdr", "pipes"}

# The folder the app puts on sys.path, where all its packages are.
IMPORT_ROOTS = [REPO / "aura"]
DEVICE_CODE = [REPO / "aura"]


def third_party_imports() -> dict[str, str]:
    """Top-level name of every non-standard, non-local module the device code imports -> one file that imports it."""
    found = {}
    for folder in DEVICE_CODE:
        for path in sorted(folder.rglob("*.py")):
            tree = ast.parse(path.read_text(), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module]
                else:
                    continue
                for name in names:
                    top = name.split(".")[0]
                    local = any((root / top).is_dir() or (root / f"{top}.py").is_file()
                                for root in IMPORT_ROOTS + [path.parent])
                    if top not in STDLIB_ON_THE_BOARD and not local:
                        found.setdefault(top, str(path.relative_to(REPO)))
    return found


def required_imports() -> dict:
    """Every module the check looks for, in the order it imports them."""
    tree = ast.parse(CHECK_ENV.read_text())
    [table] = [ast.literal_eval(node.value) for node in tree.body
               if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
               and node.targets[0].id == "REQUIRED_IMPORTS"]
    return table


def test_the_check_asks_the_gpu_for_the_precision_whisper_is_run_in():
    """A board whose GPU library lacks it would pass the check and fail when the app loads Whisper."""
    [precision] = re.findall(r'^COMPUTE_TYPE\s*=\s*"([^"]+)"', (REPO / "aura/speech/whisper_engine.py").read_text(), re.M)
    check = (REPO / "setup/check_board_env.py").read_text()
    whisper = check[check.index("def check_whisper_gpu"):]
    assert f'"{precision}" in types' in whisper[:whisper.index("\ndef ", 1)]


def test_every_module_the_device_code_imports_is_checked_for():
    known = {name.split(".")[0] for name in required_imports()}
    imported = third_party_imports()
    assert len(imported) >= 12, "the import scan found too little to be trusted"
    unknown = {name: where for name, where in imported.items() if name not in known}
    assert not unknown, (
        f"imported by the device code but not in setup/check_board_env.py: {unknown}. "
        "Add it there and to setup/requirements-board.txt (or the lists in setup/install_board.sh)."
    )
    unused = known - set(imported) - {"ctranslate2"}   # needed by faster-whisper, not imported directly
    assert not unused, f"checked for but no longer imported by the device code: {unused}"


def test_every_module_checked_for_is_installed_by_the_script():
    requirements = {re.split(r"[<>=!~ ]", line, maxsplit=1)[0].lower()
                    for line in (REPO / "setup" / "requirements-board.txt").read_text().splitlines()
                    if line.strip() and not line.startswith("#")}
    jetson = {package.split("==")[0] for package in
              setting("JETSON_PACKAGES").split() + [setting("CTRANSLATE2_PACKAGE")]}
    torch = {setting("TORCH_PACKAGE").split("==")[0]}
    sources = {
        "pip": requirements,
        "jetson": jetson,
        "built": {setting("LLM_ENGINE_PACKAGE").split("==")[0]},
        "pytorch-cpu": torch,
        "no-deps": set(setting("NO_DEPS_PACKAGES").split()),
        "apt": set(setting("APT_PACKAGES").split()),
    }
    for module, source in required_imports().items():
        kind, package = source.split(": ")
        assert package.lower() in {name.lower() for name in sources[kind]}, \
            f"{module} is said to come from '{source}', but the install script does not install {package} that way"
    # A package in two lists would be installed twice, the second time without the care the first took.
    special = jetson | torch | sources["no-deps"]
    assert not (requirements & special), requirements & special
    assert "onnxruntime" not in requirements


# --- The lock's voice: what tells voices apart ------------------------------------------------
# The user, 14 December, 15:37: "voice recognition is no longer optional, it is a core feature". Until
# then the install took resemblyzer "if possible": a board on which that one pip step failed was
# installed whole by every line of --check, and its lock could neither learn a voice nor compare one.
# Since 16 December the model is WeSpeaker's CAM++, one file in models/, run with onnxruntime;
# resemblyzer is still what takes the speech out of a recording before the model is given it.

def board_requirements() -> dict:
    """What setup/requirements-board.txt names, and the version it is held to ("" when left to pip)."""
    named = {}
    for line in (REPO / "setup" / "requirements-board.txt").read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, version = line.strip().partition("==")
            named[re.split(r"[<>=!~ ]", name, maxsplit=1)[0].lower()] = version
    return named


def test_nothing_is_installed_if_possible():
    script, check = SCRIPT.read_text(), CHECK_ENV.read_text()
    assert "OPTIONAL" not in script and "OPTIONAL" not in check and "optional" not in check.lower()
    assert "report.warn" not in check and "def warn" not in check, "what the check finds missing, it says MISSING"
    installs = [line for line in script.splitlines() if re.match(r"\s*venv_pip install\b", line)]
    assert len(installs) >= 6
    assert not [line for line in installs if "||" in line], "a pip step that fails, fails the stage"


def test_the_package_that_finds_the_speech_is_at_the_version_the_lock_was_tried_with():
    """And so is what it brings that is compiled: numba and llvmlite are made for one NumPy and one Python,
    and a newer librosa is free to ask for another of each. The Orin NX has had these since 11 December."""
    named = board_requirements()
    assert named["resemblyzer"] == "0.1.4"
    for package in ("librosa", "webrtcvad", "numba", "llvmlite", "soundfile", "soxr"):
        assert re.fullmatch(r"[0-9]+(\.[0-9]+)+", named.get(package, "")), f"{package} is not held to one version"
    # webrtcvad has no build for the board: it is compiled there.
    assert {"build-essential", "python3-dev"} <= set(setting("APT_PACKAGES").split())


def test_the_package_that_tells_voices_apart_does_not_bring_another_torch(board):
    """It asks for torch, any. The CPU build is in place before it, and its install is held to that version."""
    assert board.run().returncode == 0
    calls = board.calls()
    its = index_of(calls, "venv-python -m pip install -c")
    assert "requirements-board.txt" in calls[its], calls[its]
    assert index_of(calls, f"venv-python -m pip install --index-url {TORCH_CPU_INDEX}") < its
    assert "torch" not in board_requirements(), "it is installed once, from PyTorch's CPU index"
    script = SCRIPT.read_text()
    held = script[script.index('printf \'%s\\n\' "$NUMPY_REQUIREMENT"'):].splitlines()[0]
    assert '"$TORCH_PACKAGE"' in held and held.rstrip().endswith('> "$constraints"')


def test_torch_is_imported_before_the_package_that_tells_voices_apart():
    """On the board resemblyzer imported first loads a BLAS library with scipy that torch cannot use, and
    torch then fails ("undefined symbol: sbgemm_"): the check would say MISSING of a board that has both."""
    order = list(required_imports())
    assert order.index("torch") < order.index("resemblyzer")


@pytest.mark.parametrize("error, system_later, missing", [
    (ImportError("libwebp.so.6: cannot open shared object file: No such file or directory"), True, 0),
    (ImportError("libwebp.so.6: cannot open shared object file: No such file or directory"), False, 1),
    (ImportError("libnss3.so: cannot open shared object file: No such file or directory"), True, 0),
    (ModuleNotFoundError("No module named 'PySide6.QtWebEngineQuick'"), True, 1),
], ids=["for a tap", "checked", "another of its libraries, for a tap", "the package itself missing"])
def test_only_a_system_library_still_to_come_is_let_pass_for_a_tap(monkeypatch, capsys, error, system_later, missing):
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_board_env_under_test", CHECK_ENV)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    monkeypatch.setattr(check, "REQUIRED_IMPORTS", {"PySide6.QtWebEngineQuick": "pip: PySide6-Addons", "torch": "x: torch"})

    def importing(name):
        if name == "PySide6.QtWebEngineQuick":
            raise error
        raise ImportError("libwebp.so.6: cannot open shared object file")     # not a module that waits for it
    monkeypatch.setattr(check.importlib, "import_module", importing)
    report = check.Report()
    check.check_imports(report, system_later=system_later)
    assert report.missing == missing + 1, capsys.readouterr().out
    if not missing:
        assert "comes with stage system" in capsys.readouterr().out


def the_check(monkeypatch, tmp_path, model=None, file="there", trims=None):
    """setup/check_board_env.py with stand-ins for resemblyzer, torch and onnxruntime, and the app's own
    enrollment, on a board that learned its voice with the model before. Returns how many items are
    missing and what the two checks of the lock printed (the second is run when `model` is given: what
    stands in for onnxruntime's session; `file` is "there", "not there" or "elsewhere")."""
    import contextlib
    import importlib
    import importlib.util
    import types
    import numpy
    spec = importlib.util.spec_from_file_location("check_board_env_under_test", CHECK_ENV)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    names = ("boot", "boot.enrollment", "boot.voice_model", "core", "core.config")
    for name in names:
        monkeypatch.delitem(sys.modules, name, raising=False)
    monkeypatch.setitem(sys.modules, "torch", types.ModuleType("torch"))
    package = types.ModuleType("resemblyzer")
    package.preprocess_wav = trims or (lambda audio, source_sr=None: numpy.asarray(audio))
    monkeypatch.setitem(sys.modules, "resemblyzer", package)
    runtime = types.ModuleType("onnxruntime")
    runtime.SessionOptions = lambda: types.SimpleNamespace()
    runtime.InferenceSession = model
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    config = importlib.import_module("core.config")
    profiles = tmp_path / "voice_profiles"
    monkeypatch.setattr(config, "VOICE_PROFILES_DIR", profiles)
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path / "models")
    # The board's own voice, learned with the model before: the check is not to touch it.
    (profiles / "u1_samples").mkdir(parents=True)
    numpy.save(str(profiles / "u1_samples" / "enroll_1_0.npy"), numpy.ones(32000, numpy.float32))
    (profiles / "profiles.json").write_text('{"u1": {"name": "", "embedding_file": "u1_embedding.npy"}}')
    before = sorted((str(path.relative_to(profiles)), path.stat().st_mtime_ns) for path in profiles.rglob("*"))
    for folder in ("models", "elsewhere"):
        (tmp_path / folder).mkdir()
    name = setting("LOCK_VOICE_MODEL_FILE")
    if file != "not there":
        (tmp_path / ("models" if file == "there" else "elsewhere") / name).write_bytes(LOCK_VOICE_BYTES)
    out = io.StringIO()
    report = check.Report()
    with contextlib.redirect_stdout(out):
        check.check_speech_is_found(report, REPO)
        if model is not None:
            check.check_voices_are_told_apart(report, str(tmp_path / ("elsewhere" if file == "elsewhere" else "models") / name), REPO)
    for name in names:
        sys.modules.pop(name, None)
    assert sorted((str(path.relative_to(profiles)), path.stat().st_mtime_ns) for path in profiles.rglob("*")) == before, \
        "the check changes nothing: a voice learned with the model before is not made anew by it"
    return report.missing, out.getvalue()


def a_model(given):
    import types
    import numpy

    class Session:
        def __init__(self, path, sess_options=None, providers=None):
            given.append((Path(path).name, sess_options.intra_op_num_threads, providers))

        def get_modelmeta(self):
            return types.SimpleNamespace(custom_metadata_map={"feature_normalize_type": "global-mean"})

        def get_inputs(self):
            return [types.SimpleNamespace(name="feats")]

        def run(self, outputs, feeds):
            given.append(feeds["feats"].shape)
            return [numpy.ones((1, 512), numpy.float32)]
    return Session


def test_the_check_has_the_locks_own_code_find_the_speech_in_a_sound(monkeypatch, tmp_path):
    """Without the models, as at the end of the stage `python`: the trimming, which is where numba compiles."""
    given = []

    def trims(audio, source_sr=None):
        given.append((len(audio), source_sr))
        return audio
    missing, out = the_check(monkeypatch, tmp_path, trims=trims)
    assert missing == 0 and re.fullmatch(r"ok       the lock finds the speech in a sound  \(a second of sound in \d+\.\d s\)\n", out)
    assert given == [(16000, 16000)]


def test_a_package_that_does_not_find_the_speech_is_missing(monkeypatch, tmp_path):
    def trims(audio, source_sr=None):
        raise OSError("cannot load library 'libsndfile.so'")
    missing, out = the_check(monkeypatch, tmp_path, trims=trims)
    assert missing == 1
    assert out == "MISSING  the lock finds the speech in a sound: OSError: cannot load library 'libsndfile.so'  [pip: resemblyzer]\n"


def test_the_check_has_the_locks_own_code_make_its_numbers_of_a_sound(monkeypatch, tmp_path):
    given = []
    missing, out = the_check(monkeypatch, tmp_path, model=a_model(given))
    assert missing == 0, out
    assert out.splitlines()[1].startswith("ok       the lock tells voices apart  (a second of sound in ")
    assert given == [(setting("LOCK_VOICE_MODEL_FILE"), 2, ["CPUExecutionProvider"]), (1, 100, 80)], \
        "the model on the CPU with two threads, as the app loads it, and a second of sound as 100 frames of 80 bands"


def test_a_model_that_does_not_load_is_missing(monkeypatch, tmp_path):
    def model(path, sess_options=None, providers=None):
        raise RuntimeError("Protobuf parsing failed")

    missing, out = the_check(monkeypatch, tmp_path, model=model)
    assert missing == 1
    assert out.splitlines()[1] == "MISSING  the lock tells voices apart: RuntimeError: Protobuf parsing failed"


def test_a_model_that_is_not_where_the_app_looks_is_missing(monkeypatch, tmp_path):
    missing, out = the_check(monkeypatch, tmp_path, model=a_model([]), file="elsewhere")
    assert missing == 1
    assert out.splitlines()[1] == (f"MISSING  the lock tells voices apart: the app looks for the model at "
                                   f"{tmp_path / 'models' / setting('LOCK_VOICE_MODEL_FILE')}, not at "
                                   f"{tmp_path / 'elsewhere' / setting('LOCK_VOICE_MODEL_FILE')}")


def test_a_model_whose_file_is_not_there_is_said_once(monkeypatch, tmp_path):
    """The file's own line says it is missing; the run of it says nothing more."""
    missing, out = the_check(monkeypatch, tmp_path, model=a_model([]), file="not there")
    assert missing == 0 and "tells voices apart" not in out


def test_the_locks_model_with_the_wrong_checksum_is_not_used(board):
    board.flag("lock_voice_model", "an error page, not the model\n")
    result = board.run()
    assert result.returncode == 1
    assert "does not have the expected checksum" in result.stdout and "Stage models FAILED" in result.stdout
    assert not board.lock_voice_model.exists()


def test_a_board_installed_before_the_locks_model_gets_it_when_the_stage_is_run_again(board):
    """The Orin NX, before the pack that brings the lock's new model: --stage models, which asks for no
    password, and nothing else is fetched again."""
    assert board.run().returncode == 0
    board.lock_voice_model.unlink()
    (board.state / "calls.log").unlink()
    result = board.run("--stage", "models")
    assert result.returncode == 0, result.stdout + result.stderr
    assert board.lock_voice_model.read_bytes() == LOCK_VOICE_BYTES
    assert [call.split()[-1] for call in board.calls() if call.startswith("curl ")] == [setting("LOCK_VOICE_MODEL_URL")]
    assert not [call for call in board.calls() if call.startswith("sudo ")]


def test_the_locks_model_is_the_file_the_app_reads_and_is_held_to_one_checksum():
    app = (REPO / "aura/boot/voice_model.py").read_text()
    assert re.findall(r'^MODEL_FILE\s*=\s*"([^"]+)"', app, re.M) == [setting("LOCK_VOICE_MODEL_FILE")]
    assert "MODEL_PATH = MODELS_DIR / MODEL_FILE" in app
    assert setting("LOCK_VOICE_MODEL_URL").endswith("/" + setting("LOCK_VOICE_MODEL_FILE"))
    assert setting("LOCK_VOICE_MODEL_URL").startswith("https://github.com/k2-fsa/sherpa-onnx/releases/download/")
    assert re.fullmatch(r"[0-9a-f]{64}", setting("LOCK_VOICE_MODEL_SHA256"))
    # The tool that went through the kept sound with it names the same file and the same checksum.
    sys.path.insert(0, str(REPO / "tools" / "voice"))
    try:
        import models
    finally:
        sys.path.pop(0)
    assert models.FILES["cam++"] == (setting("LOCK_VOICE_MODEL_FILE"), setting("LOCK_VOICE_MODEL_SHA256"))
    assert models.RELEASE + models.FILES["cam++"][0] == setting("LOCK_VOICE_MODEL_URL")


# --- The small model: the phrase said while an answer is worked out ----------------------------

SMALL_MODEL = '''
import os

WRITES = os.environ["SMALL_MODEL_WRITES"]
if WRITES == "nothing: it cannot be loaded":
    raise ImportError("libllama.so: cannot open shared object file")


def llama_synchronize(ctx):
    pass


class _Context:
    ctx = None

    def kv_cache_seq_rm(self, seq_id, p0, p1):
        pass

    def decode(self, batch):
        pass


class Llama:
    def __init__(self, **how):
        self._ctx = _Context()

    def create_chat_completion(self, messages, **how):
        return {"choices": [{"message": {"content": WRITES}}]}
'''


def the_small_models_check(monkeypatch, tmp_path, writes, looked_for_in="models"):
    """setup/check_board_env.py's check that a phrase is written, with the app's own code starting the small
    model's process and a stand-in for llama_cpp in that process. Returns what it printed."""
    import contextlib
    import importlib
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_board_env_under_test", CHECK_ENV)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    (tmp_path / "stand_in" / "llama_cpp").mkdir(parents=True)
    (tmp_path / "stand_in" / "llama_cpp" / "__init__.py").write_text(SMALL_MODEL)
    monkeypatch.syspath_prepend(str(tmp_path / "stand_in"))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "stand_in"))
    monkeypatch.setenv("SMALL_MODEL_WRITES", writes)
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("llm", "llm.filler", "core", "core.config"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("llm.filler")
    for folder in ("models", "elsewhere"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / module.FILLER_MODEL_FILE).write_bytes(FILLER_BYTES)
    monkeypatch.setattr(module, "MODELS_DIR", tmp_path / "models")
    out, report = io.StringIO(), check.Report()
    with contextlib.redirect_stdout(out):
        check.check_a_phrase_is_written(report, str(tmp_path / looked_for_in / module.FILLER_MODEL_FILE), REPO)
    for name in ("llm", "llm.filler", "core", "core.config"):
        sys.modules.pop(name, None)
    left = subprocess.run(["pgrep", "-f", str(tmp_path / "models")], capture_output=True, text=True).stdout
    assert not left, "the check leaves no process behind"
    return report.missing, out.getvalue()


def test_the_check_has_the_small_model_write_a_phrase_in_a_process_started_as_the_app_starts_it(monkeypatch, tmp_path):
    missing, out = the_small_models_check(monkeypatch, tmp_path, "Let me check the deductible on your home insurance.")
    assert missing == 0
    assert re.fullmatch(r"ok       the small model writes a phrase  \('Let me check the deductible on your home insurance\.' "
                        r"in \d+\.\d\d s, on the CPU with \d threads, in a process of its own\)\n", out), out


def test_the_check_reads_what_the_small_model_wrote_whatever_opening_the_app_gives_it(monkeypatch, tmp_path):
    """The second phrase the app says begins "I'll" (OPENINGS in aura/llm/filler.py): the check is of what was
    written, and failed on `a09d5a09` when it read what is said."""
    sys.path.insert(0, str(REPO / "aura"))
    try:
        from llm import filler
    finally:
        sys.path.pop(0)
    assert filler.opened("Let me check the lease.", 1) != "Let me check the lease.", "the second is given another opening"
    missing, out = the_small_models_check(monkeypatch, tmp_path, "Let me check the deductible on your home insurance.")
    assert missing == 0 and "'Let me check the deductible on your home insurance.'" in out, out


def test_a_small_model_that_writes_something_else_is_missing(monkeypatch, tmp_path):
    """A file with the right checksum that llama.cpp reads as another model would, or a build that reads it wrongly."""
    missing, out = the_small_models_check(monkeypatch, tmp_path, "The deductible is $500.")
    assert missing == 1
    assert out.startswith("MISSING  the small model writes a phrase: it wrote 'The deductible is $500.' for "
                          "'What is the deductible on my home insurance?' (not the shape)"), out


def test_a_small_model_whose_process_does_not_stay_up_is_missing(monkeypatch, tmp_path):
    missing, out = the_small_models_check(monkeypatch, tmp_path, "nothing: it cannot be loaded")
    assert missing == 1
    assert out.startswith("MISSING  the small model writes a phrase: its process wrote none: "), out
    assert "no phrase is said until the app is started again" in out and out.endswith("[built: llama-cpp-python]\n")
    assert out.count("\n") == 1, "one line, whatever the process said as it ended"


def test_a_small_model_where_the_app_does_not_look_for_it_is_missing(monkeypatch, tmp_path):
    missing, out = the_small_models_check(monkeypatch, tmp_path, "Let me check the lease.", looked_for_in="elsewhere")
    assert missing == 1 and "the app looks for the small model at " in out


def the_documents_check(monkeypatch, sqlite=None):
    """What setup/check_board_env.py says of the search by words, with the app's own ingest. `sqlite`
    stands in for the sqlite3 module's `connect`."""
    import contextlib
    import importlib.util
    import numpy  # noqa: F401  (the check leaves it to check_imports to say that numpy is missing)
    spec = importlib.util.spec_from_file_location("check_board_env_under_test", CHECK_ENV)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    if sqlite is not None:
        import sqlite3
        monkeypatch.setattr(sqlite3, "connect", sqlite)
    out = io.StringIO()
    report = check.Report()
    with contextlib.redirect_stdout(out):
        check.check_documents_are_looked_up(report, REPO)
    return report.missing, out.getvalue()


def test_the_check_has_the_ingests_own_code_keep_a_passage_and_find_it_by_a_word(monkeypatch):
    """The search by words is SQLite's FTS5 with its porter tokenizer, which the sqlite3 of the board's
    Python has or has not: nothing installs it."""
    import sqlite3
    missing, out = the_documents_check(monkeypatch)
    assert (missing, out) == (0, f"ok       documents are looked up by their words  (SQLite {sqlite3.sqlite_version})\n")


def test_a_python_whose_sqlite_cannot_look_words_up_is_missing(monkeypatch):
    import sqlite3
    real = sqlite3.connect

    class WithoutIt(sqlite3.Connection):
        def execute(self, sql, *values):
            if "using fts5" in sql:
                raise sqlite3.OperationalError("no such module: fts5")
            return super().execute(sql, *values)
    missing, out = the_documents_check(monkeypatch, lambda *where, **how: real(*where, factory=WithoutIt, **how))
    assert missing == 1
    assert out == ("MISSING  documents are looked up by their words: OperationalError: no such module: fts5  "
                   "[the sqlite3 of this Python]\n")


def test_the_board_check_reads_and_looks_up_with_the_ingest_the_app_uses():
    """Without the models, the search by words; with them, a scan read by the reader of the app's ingest."""
    check = CHECK_ENV.read_text()
    main = check[check.index("def main("):]
    assert main.index("check_documents_are_looked_up(report, repo_root)") < main.index("if args.models:") \
        < main.index("check_text_recognition_runs(report, args.ocr_data_file, repo_root)")
    assert "from rag" not in check and "import rag" not in check
    scan = check[check.index("def check_text_recognition_runs("):check.index("def embedding_repo_id(")]
    assert "from ingest import chunk, parse" in scan and 'chunk.cut(parse.read(Path(folder) / "scan.pdf").blocks)' in scan


def test_the_locks_trimming_is_checked_without_the_models_and_its_model_with_them():
    """What finds the speech is inside its package, so the stage that installs the package is the one that
    shows it runs (and has numba compile). The model is a file of the stage `models`, checked with them."""
    check = CHECK_ENV.read_text()
    main = check[check.index("def main("):]
    with_models = main.index("if args.models:")
    assert main.index("check_speech_is_found(report, repo_root)") < with_models
    assert with_models < main.index('check_model_file(report, "lock\'s", args.lock_voice_file, args.lock_voice_sha256)') \
        < main.index("check_voices_are_told_apart(report, args.lock_voice_file, repo_root)")
    told_apart = check[check.index("def check_voices_are_told_apart("):check.index("def check_numpy_1(")]
    assert "VoiceEnrollment(nobodys).warm_up()" in told_apart and "VoiceEnrollment()" not in check, \
        "a folder of its own: the check reads and writes nothing of a voice the board has learned"


def test_model_names_are_the_ones_the_app_loads():
    def constant(path: str, pattern: str) -> set:
        values = set(re.findall(pattern, (REPO / path).read_text(), re.M | re.S))
        assert values, f"{pattern} not found in {path}"
        return values

    assert constant("aura/llm/engine.py", r'^LLM_MODEL_FILE\s*=\s*"([^"]+)"') == {setting("LLM_MODEL_FILE")}
    assert not re.search(r"^LLM_MODEL_\w+_FILE|^LLM_CHOICE_NAME", (REPO / "aura/llm/engine.py").read_text(), re.M), \
        "one model, and no file that names a choice"
    assert setting("LLM_MODEL_URL").endswith("/" + setting("LLM_MODEL_FILE"))
    assert re.fullmatch(r"[0-9a-f]{64}", setting("LLM_MODEL_SHA256"))
    # The small model that writes the phrase said while an answer is worked out: the file the app starts.
    assert constant("aura/llm/filler.py", r'^FILLER_MODEL_FILE\s*=\s*"([^"]+)"') == {setting("FILLER_MODEL_FILE")}
    assert setting("FILLER_MODEL_URL").endswith("/" + setting("FILLER_MODEL_FILE"))
    assert re.fullmatch(r"[0-9a-f]{64}", setting("FILLER_MODEL_SHA256"))
    assert setting("FILLER_MODEL_FILE") != setting("LLM_MODEL_FILE")
    assert constant("aura/speech/whisper_engine.py", r'^MODEL_NAME\s*=\s*"([^"]+)"') == {setting("WHISPER_MODEL")}
    assert constant("aura/speech/wake_word.py", r'^MODEL_FILE\s*=\s*"([^"]+)"') == {setting("WAKE_WORD_MODEL_FILE")}
    # The wake word's model is in git, where the app reads it, and the checksum is of that very file.
    in_git = REPO / setting("WAKE_WORD_MODEL_DIR") / setting("WAKE_WORD_MODEL_FILE")
    assert f'MODEL_PATH = ASSETS_DIR / "{Path(setting("WAKE_WORD_MODEL_DIR")).name}" / MODEL_FILE' in \
        (REPO / "aura/speech/wake_word.py").read_text()
    assert Path(setting("WAKE_WORD_MODEL_DIR")).parent.name == "assets"
    assert hashlib.sha256(in_git.read_bytes()).hexdigest() == setting("WAKE_WORD_MODEL_SHA256"), \
        "a model made anew goes into git with its checksum in setup/install_board.sh, in one commit"
    assert "WAKE_WORD_MODEL_URL" not in SCRIPT.read_text(), "nothing is downloaded for it"
    # Tesseract's data: where the reader of documents looks for it, and from one tag of Tesseract's repository
    folder, language = setting("OCR_DATA_FILE").split("/")
    assert constant("aura/ingest/config.py", r'^TESSDATA_DIR = Path\(__file__\)\.resolve\(\)\.parents\[2\] / "models" / "([^"]+)"$') == {folder}
    assert f'config.TESSDATA_DIR / "{language}"' in (REPO / "aura/ingest/parse/scan.py").read_text()
    assert re.fullmatch(r"https://github\.com/tesseract-ocr/tessdata_fast/raw/[0-9.]+/" + re.escape(language), setting("OCR_DATA_URL"))
    assert re.fullmatch(r"[0-9a-f]{64}", setting("OCR_DATA_SHA256"))
    # The reader of pictures: the files the ingest looks for, from ggml-org's GGUF.
    assert constant("aura/ingest/parse/pictures.py", r'^MODEL_FILE\s*=\s*"([^"]+)"') == {setting("PICTURE_MODEL_FILE")}
    assert constant("aura/ingest/parse/pictures.py", r'^SEES_FILE\s*=\s*"([^"]+)"') == {setting("PICTURE_SEES_FILE")}
    assert setting("PICTURE_MODEL_URL").endswith("/" + setting("PICTURE_MODEL_FILE"))
    assert setting("PICTURE_SEES_URL").endswith("/" + setting("PICTURE_SEES_FILE"))
    assert setting("PICTURE_MODEL_URL").startswith("https://huggingface.co/ggml-org/LightOnOCR-2-1B-GGUF/")
    assert re.fullmatch(r"[0-9a-f]{64}", setting("PICTURE_MODEL_SHA256"))
    assert re.fullmatch(r"[0-9a-f]{64}", setting("PICTURE_SEES_SHA256"))
    # The one place the embedding model is loaded (aura/ingest/embed.py), by the name the install fetches.
    assert constant("aura/ingest/config.py", r'^EMBEDDING_MODEL\s*=\s*"([^"]+)"') == {setting("EMBEDDING_MODEL")}
    loaded = sorted(path.relative_to(REPO / "aura").as_posix() for path in (REPO / "aura").rglob("*.py")
                    if "SentenceTransformer(" in path.read_text())
    assert loaded == ["ingest/embed.py"]


def test_the_install_script_knows_one_place_for_the_models():
    """No second, older location is looked in: the app reads models/ and nothing else."""
    text = SCRIPT.read_text()
    assert set(re.findall(r'^([A-Z_]*MODELS_DIR)=', text, re.M)) == {"MODELS_DIR"}
    assert setting("MODELS_DIR").endswith("/models")
    assert not re.search(r"container|docker", text, re.I)


def test_boot_script_and_install_script_agree_on_the_environment(board):
    """Both read the environment's location from boot/paths.sh, and nowhere else."""
    for path in ("boot/start_aura.sh", "setup/install_board.sh"):
        text = (REPO / path).read_text()
        assert "boot/paths.sh" in text or "/paths.sh" in text
        assert "aura-env" not in re.sub(r"^\s*#.*$", "", text, flags=re.M), f"{path} names the environment itself"
    assert "/home/" not in SCRIPT.read_text()


# --- check_board_env.py ---------------------------------------------------------------

def test_environment_check_names_what_is_missing_and_fails(tmp_path):
    # -S -I: no site-packages, so every third-party import is missing whatever this machine has installed.
    result = subprocess.run(
        [sys.executable, "-S", "-I", str(CHECK_ENV), "--models", "--llm-file", str(tmp_path / "none.gguf"),
         "--filler-file", str(tmp_path / "none-small.gguf"), "--lock-voice-file", str(tmp_path / "none-voices.onnx"),
         "--wake-word-file", str(tmp_path / "none.onnx"), "--ocr-data-file", str(tmp_path / "none.traineddata"),
         "--picture-model-file", str(tmp_path / "none-picture.gguf"),
         "--picture-sees-file", str(tmp_path / "none-sees.gguf"),
         "--voice-program", str(tmp_path / "pocket-tts"), "--voice-model", str(tmp_path / "model.safetensors"),
         "--voice-tokenizer", str(tmp_path / "tokenizer.json"),
         "--whisper-model", "some/whisper", "--embedding-model", "some-embedder"],
        capture_output=True, text=True, timeout=60, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert result.returncode == 1
    out = result.stdout
    assert "MISSING  import torch:" in out and "[pytorch-cpu: torch]" in out
    assert "MISSING  import llama_cpp:" in out and "[built: llama-cpp-python]" in out
    assert "MISSING  import PySide6.QtQuick:" in out and "[pip: PySide6-Essentials]" in out
    assert "MISSING  import resemblyzer:" in out and "[pip: resemblyzer]" in out, "the lock's voice is not optional"
    assert "warn " not in out and "the lock tells voices apart" not in out and "the lock finds the speech" not in out, \
        "what is not there is said once"
    assert "MISSING  lock's model file none-voices.onnx: not found" in out
    assert "MISSING  LLM can use the GPU" in out
    assert "MISSING  Whisper can use the GPU" in out
    assert "MISSING  LLM model file none.gguf: not found" in out
    assert "MISSING  small model file none-small.gguf: not found" in out
    assert "the small model writes a phrase" not in out, "said once: the file is missing"
    assert "MISSING  wake word model file none.onnx: not found" in out
    assert "MISSING  text recognition model file none.traineddata: not found" in out
    assert "MISSING  picture reader model file none-picture.gguf: not found" in out
    assert "MISSING  picture reader model file none-sees.gguf: not found" in out
    assert "MISSING  Whisper model: some/whisper is not in the local cache" in out
    assert "MISSING  embedding model: sentence-transformers/some-embedder is not in the local cache" in out
    assert "MISSING  speech detector (Silero VAD)" in out
    assert "MISSING  the voice's program pocket-tts: not found" in out
    assert "MISSING  voice model file model.safetensors: not found" in out
    assert "MISSING  voice model file tokenizer.json: not found" in out
    assert "the voice speaks" not in out, "said once: the program is missing"
    assert "required item(s) missing" in out


def test_environment_check_verifies_the_model_checksum(tmp_path):
    sys.path.insert(0, str(CHECK_ENV.parent))
    try:
        import check_board_env
    finally:
        sys.path.pop(0)
    model = tmp_path / "model.gguf"
    model.write_bytes(MODEL_BYTES)

    report = check_board_env.Report()
    check_board_env.check_model_file(report, "LLM", str(model), hashlib.sha256(MODEL_BYTES).hexdigest())
    assert report.missing == 0

    check_board_env.check_model_file(report, "LLM", str(model), "0" * 64)
    assert report.missing == 1


def test_a_pack_leaves_its_own_way_back_staged_for_promote_and_installs_promote(board, tmp_path):
    """The way back in place is what puts the pack back, so the pack's own apply, guard and key wait in
    STAGED_DIR with the pack's checksum, and the one that puts them in place is installed in both modes."""
    tree, more = for_a_pack(board, tmp_path)
    (tree / ".deploy_stamp").write_text("commit: " + "c" * 40 + "\nmade: 2000\nsha256: " + "ab" * 32 + "\n")
    result = board.run("--from-pack", more=more)
    assert result.returncode == 0, result.stdout + result.stderr
    assert board.guard.read_text() == "the guard a hand installed\n", "nothing in place changes while the pack is not proven"
    assert board.apply.read_text() == "APPLY_VERSION=1\n"
    assert (board.staged / "apply").read_bytes() == (REPO / "setup" / "apply.sh").read_bytes()
    assert (board.staged / "update_guard").read_bytes() == (REPO / "setup" / "update_guard.sh").read_bytes()
    assert (board.staged / "update_key.pub").read_bytes() == (REPO / "aura" / "device" / "update_key.pub").read_bytes()
    assert (board.staged / "pack").read_text() == "ab" * 32 + "\n"
    assert (board.staged / "start").read_bytes() == (REPO / "setup" / "recovery_start.sh").read_bytes()
    assert (board.staged / "recovery.py").read_bytes() == (REPO / "setup" / "recovery.py").read_bytes()
    assert (board.staged / "screen" / "RestorePage.qml").read_bytes() == (REPO / "aura" / "screen" / "RestorePage.qml").read_bytes()
    assert board.start.read_bytes() == (REPO / "setup" / "recovery_start.sh").read_bytes(), \
        "the first copy is in place: a pack that never starts cannot wait for promote"
    assert board.promote.read_bytes() == (REPO / "setup" / "promote.sh").read_bytes()
    assert f"ExecStartPre=-+{board.promote} {tree}\n" in (board.units_dir / "aura4.service").read_text()
    # A tap brings the timer that puts them in place once the pack is proven, as root, with no restart.
    timed = (board.units_dir / "aura-promote.service").read_text()
    assert f"ExecStart={board.promote} watch {tree} aura4.service\n" in timed and "User=" not in timed
    assert "systemctl start aura-promote.timer" in board.calls()
    assert "are staged in" in result.stdout
    # The way back in place being the pack's already, nothing is staged, and what was is let go.
    for source, path in (("setup/update_guard.sh", board.guard), ("setup/apply.sh", board.apply),
                         ("aura/device/update_key.pub", board.apply_key)):
        path.write_bytes((REPO / source).read_bytes())
        path.chmod(0o755 if path != board.apply_key else 0o644)
    result = board.run("--from-pack", more=more)
    assert result.returncode == 0 and "is the pack's already" in result.stdout
    assert not board.staged.exists()


def test_check_says_a_way_back_that_waits_staged_is_not_missing(board, tmp_path):
    board.guard.parent.mkdir(parents=True, exist_ok=True)
    board.guard.write_text("an older guard\n")
    board.guard.chmod(0o755)
    board.staged.mkdir(parents=True)
    (board.staged / "update_guard").write_bytes((REPO / "setup" / "update_guard.sh").read_bytes())
    output = board.run("--check").stdout
    assert "warn     " + str(board.guard) + " differs from the tree's setup/update_guard.sh, which waits in" in output
    assert "MISSING  " + str(board.guard) not in output
    assert "MISSING  " + str(board.promote) + " (puts a pack's own apply" in output
    (board.staged / "update_guard").unlink()
    assert "MISSING  " + str(board.guard) + " differs" in board.run("--check").stdout


def test_a_pack_links_runuser_where_the_apply_on_the_puck_finds_it_in_the_same_start(board, tmp_path):
    """The Orin NX, 21 December, 07:04: its apply ran the pack's --from-pack, then could not run runuser for
    the prepare (the unit's PATH has no /usr/sbin), and the pack was put back. --from-pack comes first."""
    tree, more = for_a_pack(board, tmp_path)
    assert "MISSING  " + str(board.runuser_link) in board.run("--check").stdout
    result = board.run("--from-pack", more=more)
    assert result.returncode == 0, result.stdout + result.stderr
    assert os.readlink(board.runuser_link) == str(board.runuser)
    assert "ok       apply finds runuser" in board.run("--check").stdout
    # Somebody else's file there is left alone.
    board.runuser_link.unlink()
    board.runuser_link.write_text("theirs\n")
    assert board.run("--from-pack", more=more).returncode == 0 and board.runuser_link.read_text() == "theirs\n"


@pytest.mark.parametrize("env", [None, "", "TELEGRAM_BOT_TOKEN=\n", "TELEGRAM_BOT_TOKEN=your_telegram_bot_token\n",
                                 "OTHER=1\n"], ids=["no file", "empty", "no value", "the example's", "another name"])
def test_check_says_missing_without_the_telegram_token_and_never_prints_it(board, env):
    """After a puck leaves, the group's word is the only one of it besides its screen."""
    assert board.run().returncode == 0
    result = board.run("--check")
    assert "ok       .env has the Telegram token" in result.stdout and "made-up-for-the-test" not in result.stdout
    if env is None:
        (board.repo / ".env").unlink()
    else:
        (board.repo / ".env").write_text(env)
    result = board.run("--check")
    assert result.returncode == 1 and "MISSING  .env with TELEGRAM_BOT_TOKEN" in result.stdout


@pytest.mark.parametrize("env", ["TELEGRAM_BOT_TOKEN=1:a\n", "TELEGRAM_BOT_TOKEN=1:a\nTELEGRAM_BACKUP_BOT_TOKEN=\n",
                                 "TELEGRAM_BOT_TOKEN=1:a\nTELEGRAM_BACKUP_BOT_TOKEN=your_telegram_bot_token\n"],
                         ids=["no line", "no value", "the example's"])
def test_check_says_missing_without_the_second_bots_token(board, env):
    """The user, 24 December: a second bot, its token on the board before it ships, in case one is lost or down."""
    assert board.run().returncode == 0
    result = board.run("--check")
    assert "ok       .env has the second Telegram bot's token" in result.stdout
    assert "made-up-backup-for-the-test" not in result.stdout
    (board.repo / ".env").write_text(env)
    result = board.run("--check")
    assert result.returncode == 1 and "MISSING  .env with TELEGRAM_BACKUP_BOT_TOKEN" in result.stdout
    assert "ok       .env has the Telegram token" in result.stdout


def test_the_install_ends_with_the_command_that_puts_the_tokens_here_from_the_mac(board):
    """The user, 24 December, 07:35: "just print command at end of install that needs to be ran from mac to
    add .env"."""
    (board.repo / ".env").unlink()
    result = board.run()
    assert "AURA_FACTORY=1 ops/put_env.sh --host " in result.stdout
    host = result.stdout.split("ops/put_env.sh --host ", 1)[1].split()[0]
    assert re.fullmatch(r"[^@\s]+@\S+", host), host
    assert result.stdout.rstrip().endswith("starts the board again once the check passes."), "the last thing it says"
    assert result.stdout.count("put_env.sh") == 1
    checked = board.run("--check").stdout
    assert checked.count("put_env.sh") == 1 and checked.rstrip().endswith("Then run setup/install_board.sh --check here again.")
    (board.repo / ".env").write_text("TELEGRAM_BOT_TOKEN=1:a\nTELEGRAM_BACKUP_BOT_TOKEN=2:b\n")
    assert "put_env.sh" not in board.run("--check").stdout, "not said once both are there"


def test_check_reads_a_last_line_with_no_newline_after_it(board):
    """As a .env written by hand often ends (the lead, 24 December, 07:36)."""
    assert board.run().returncode == 0
    (board.repo / ".env").write_text("TELEGRAM_BOT_TOKEN=1:a\nTELEGRAM_BACKUP_BOT_TOKEN=2:b")
    result = board.run("--check")
    assert "ok       .env has the second Telegram bot's token" in result.stdout
    (board.repo / ".env").write_text("TELEGRAM_BOT_TOKEN=1:a")
    assert "ok       .env has the Telegram token" in board.run("--check").stdout


def test_check_says_one_token_given_twice_is_not_a_second_bot(board):
    assert board.run().returncode == 0
    (board.repo / ".env").write_text("TELEGRAM_BOT_TOKEN=1:same-secret\nTELEGRAM_BACKUP_BOT_TOKEN='1:same-secret'\n")
    result = board.run("--check")
    assert result.returncode == 1 and "is the same token as TELEGRAM_BOT_TOKEN" in result.stdout
    assert "same-secret" not in result.stdout


def test_the_install_brings_an_editor_for_typing_the_tokens_over_ssh():
    """The user, 24 December, 07:28: "add nano install to install script to also have ability to enter tokens
    in manually after install via ssh". A listed package is installed by a tap too, and --check names it."""
    assert "nano" in setting("APT_PACKAGES").split()


def test_check_warns_of_an_env_others_can_read(board):
    assert board.run().returncode == 0
    (board.repo / ".env").write_text("A=1\nTELEGRAM_BOT_TOKEN='123:secret-value'\n")
    (board.repo / ".env").chmod(0o644)
    result = board.run("--check")
    assert "ok       .env has the Telegram token" in result.stdout and "secret-value" not in result.stdout
    assert "warn     .env can be read by others" in result.stdout
