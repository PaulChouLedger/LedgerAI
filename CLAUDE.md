# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Is

**LedgerAI / Aura** is a voice-first conversational AI assistant designed for NVIDIA Jetson hardware. The system uses a Seeed XVF3800 4-mic array for far-field capture, runs inference locally on GPU, and presents a circular PyQt5 GUI. Everything runs on-device natively — no cloud, no containers.

## Running the System

On a puck, everything is launched by systemd at boot via `aura4.service` (which runs `boot/start_aura.sh`). For dev:

```bash
# Manual start (boot script does this automatically on the puck)
cd aura && python3 -u aura.py

# RAG ingest is a separate process with its own systemd unit:
sudo systemctl status aura-ingest.service
```

All services run natively via Python virtualenv (`~/aura-env`). No containers. On a new board that environment, the system packages, the models and the two systemd units are set up by `setup/install_board.sh` (see "New board" below).

**Persistent systemd units on each puck:**
- `aura4.service` — runs `boot/start_aura.sh` → `aura.py` (Whisper + LLM in-process)
- `aura-ingest.service` — standalone RAG auto-ingest watcher (decoupled from aura.py so the FAISS index stays in sync even if aura.py is down)

## Checks and Jetson Operations

Run the local checks before committing or deploying. They need no Jetson:

```bash
ops/check.sh
```

The `ops/` scripts and the install script have their own tests (`tests/ops/`, `tests/setup/`), which run against a stand-in for the board. `tests/aura/` holds tests that read the app's source without importing it (the app needs PyQt5 and the Jetson audio stack). Run them after changing anything in `ops/`, `setup/` or `aura/`:

```bash
python3 -m venv .venv && .venv/bin/pip install pytest   # once per machine
.venv/bin/python -m pytest                              # runs tests/ops, tests/aura and tests/setup (see pytest.ini)
```

gstack's `/build-check` runs the check through this declaration:

gstack:verify: ops/check.sh

It also runs the tests for changed files. That needs a gstack policy file, which is kept outside the repo at `~/.gstack/projects/PaulChouLedger-LedgerAI/pregate.json` on each developer's machine: runner `.venv/bin/python -m pytest {files}`, and `ops/**` mapped to `tests/ops/test_ops_scripts.py`.

The Jetson is controlled from the Mac over SSH with the scripts in `ops/` (`status.sh`, `deploy.sh`, `logs.sh`, `run_remote.sh`; settings in `ops/jetson.conf`). The step-by-step workflows are the project skills in `.cursor/skills/`: `jetson-setup`, `jetson-status`, `jetson-deploy` and `bug-loop`.

### New board

After the first `ops/deploy.sh`, run the install script on the board in a terminal (it asks for the sudo password):

```bash
ssh -t jetson LedgerAI/setup/install_board.sh            # every stage, then a check
ssh -t jetson LedgerAI/setup/install_board.sh --check    # change nothing; report what is and is not in place
ssh -t jetson LedgerAI/setup/install_board.sh --stage python   # repeat one stage: system, python, models or units
```

It needs JetPack 6.1 or 6.2 with the JetPack components (CUDA 12.6) and refuses anything else. What it installs is listed in three places, and `tests/setup/` fails if they disagree with the code:

- the settings at the top of `setup/install_board.sh`: apt packages; the packages that must not come from PyPI, at fixed versions (`llama-cpp-python`, `onnxruntime-gpu` and `ctranslate2` from NVIDIA's Jetson index because PyPI's builds are CPU-only; `torch` as the CPU build from PyTorch's index because the app uses it on the CPU only); Whisper's GPU library `libctranslate2.so`, which the Jetson `ctranslate2` package needs and does not contain; the model names and the LLM file's checksum;
- `setup/requirements-board.txt`: everything that comes from PyPI;
- `setup/check_board_env.py`: every third-party module the device code imports, checked after the install and by `--check`.

**A new third-party import in `aura/` or `containers/llm/rag/` has to be added to `check_board_env.py` and to one of the install lists.** The unit files in `aura/services/` are templates (`*.service.in`); the script fills in the account and folders and installs them. As of this writing the script has only been run against the stand-in, never on a real board.

The board counts as up when both systemd units in `JETSON_UNITS` are active. That shows the processes are running, not that the models loaded; the log lines `[whisper_engine] Model loaded` and `[llm_engine] Model loaded` show that.

The board runs the code that `ops/deploy.sh` last copied to it. On this branch the boot script does not sync from git (`BOOT_SYNC_BRANCH` in `boot/start_aura.sh` is empty) and the in-app update checker is off (`OTA_UPDATER_ENABLED` in `aura/core/config.py`).

## Directory Structure

```
aura/                   # Main application (entry point: aura.py)
  core/                 # bus, state, config, updater
  voice/                # listener, speaker, llm_client, wake, intents
  gui/                  # PyQt5 circular GUI, complications, renderer
  boot/                 # orchestrator, enrollment, power_manager
  services/             # health, perpetual, memlog, diaglog, ingest_watcher
  ble_server.py         # On-demand BLE GATT server for AuraConnect file transfers

containers/
  llm/                  # Qwen2.5 model + RAG modules (loaded in-process by aura.py)
  whisper/              # faster-whisper STT (loaded in-process by aura.py)

shared/                 # Code shared across services (symlinked to /shared)
data/                   # Runtime state, settings, voice profiles, briefings
assets/                 # Media: boot prompts, voice samples, thinking fillers, logos
voices/                 # Voice model files (Piper ONNX)
setup/                  # install_board.sh (new-board install); scripts/ holds the XVF3800 microphone tuning, not yet part of the install
tools/                  # Generators for the audio in assets/ and data/voicelines/; clone_factory/ copies a finished puck's disk
boot/                   # start_aura.sh (systemd entry point)
tests/                  # ops/, aura/, setup/: tests that run on a development machine
```

## Architecture

### Services

| Component | How it runs | Port | Notes |
|---|---|---|---|
| LLM (Qwen2.5-7B Q4_K_M) | **In-process** inside `aura.py` via llama.cpp | — | No HTTP endpoint; called directly from Python |
| Whisper STT (faster-whisper) | **In-process** inside `aura.py` (GPU, int8) | — | No HTTP endpoint |
| RAG auto-ingest watcher | `aura-ingest.service` (systemd, independent) | — | Watches `data/input/`, embeds new files into `data/embeddings/faiss_index.bin` |
| BLE GATT server (`ble_server.py`) | On-demand subprocess from watchface AuraConnect page | — | Receives files from Mac AuraConnect app, drops them in `data/input/` for ingest |

`aura.py` shares the CUDA context across LLM + Whisper (unified memory on Jetson). Nothing on the boot path names an account or a fixed folder. The model file is read from `containers/llm/models/` (`MODELS_DIR` in `core/config.py`), the RAG index and the settings file from the repo's `data/` folder, and `boot/paths.sh` works out the repo folder and the Python environment for the boot script. `aura.py` does not use `/app`, `/models` or `/shared`.

> **Heads-up for older docs:** earlier revisions of this file described the LLM and Whisper as separate REST services (`run_llm_native.sh` on :11434, `run_whisper_native.sh` on :5000). That architecture was retired; both are now in-process. The boot log line `[health] Whisper+LLM run in-process; no external services to start` is the canonical confirmation.

### Main Application (`aura/`)

The entry point is `aura/aura.py`. It orchestrates:

- **`voice/listener.py`** — Continuous audio capture from XVF3800 via sounddevice, Silero VAD, optional OpenWakeWord wake-word gating, and direct in-process call to Whisper for transcription.
- **`voice/speaker.py`** — TTS playback using Piper; plays audio via `aplay` (ALSA).
- **`voice/llm_client.py`** — Wrapper around the in-process LLM (streaming + non-streaming).
- **`core/state.py`** — Global singleton for playback state, settings. Persists to `data/app_settings.json`.
- **`core/config.py`** — All paths, constants, color schemes. Single source of truth.
- **`gui/window.py`** — PyQt5 circular GUI with animated states.
- **`services/perpetual.py`**, **`services/household.py`**, **`services/presence.py`** — Background rumination, speaker-ID greetings and unprompted speech. All three are switched off for the MVP by the `*_SERVICE_ENABLED` constants in `core/config.py`.
- **`services/ingest_watcher.py`** — Standalone RAG auto-ingest daemon (run by `aura-ingest.service`, not by `aura.py`).
- **`ble_server.py`** — Standalone BLE GATT server, launched on-demand by the AuraConnect watchface page.

### Shared Module (`shared/`)

`shared/llm_base.py` contains `BaseLLMContainer` — the base class for LLM services. It handles model loading, llama.cpp inference, health checks, and sentence tagging for TTS chunking.

`shared/rag/` contains the modular RAG client (CPU mode: in-process FAISS, no external service).

### LLM (`containers/llm/`)

The LLM module lives at `containers/llm/`, but on the puck it is **loaded in-process** by `aura.py` (no Flask server, no port 11434). `container_rest.py` is still used as the inference module — its routes and helpers are imported and called directly from Python rather than reached over HTTP. Model: Qwen2.5-7B-Instruct-Q4_K_M.

If you need to expose it as a REST service for testing on a non-puck machine, the legacy `run_llm_native.sh` will still work — but on the pucks themselves nothing listens on 11434.

### Settings Priority

1. `data/app_settings.json` (GUI selections, persisted by `state.py`)
2. Environment variables, including a `.env` file in the repo root if there is one (loaded by `voice/speaker.py`)
3. Hardcoded defaults in `container_rest.py` or `state.py`

LLM/RAG parameters are hardcoded at the top of `containers/llm/container_rest.py` as module-level constants.

### Audio Pipeline

```
XVF3800 USB mic → sounddevice (listener.py)
  → Silero VAD (speech detection)
  → [OpenWakeWord gate, if enabled]
  → Advanced spectral filters (ZCR, flatness, centroid, RMS)
  → WAV bytes → in-process Whisper (faster-whisper, GPU int8)
  → Transcript text → in-process LLM (Qwen2.5-7B, llama.cpp)
  → Streamed sentence tokens → speaker.py
  → Piper TTS → aplay (ALSA)
```

### File-transfer / RAG ingest pipeline

```
Mac AuraConnect app
  → BLE GATT (write-with-response, MTU-capped 180 B chunks, SHA256 verify)
  → ble_server.py on the puck (on-demand from watchface)
  → data/input/<file>
  → aura-ingest.service (watchdog → CPU sentence-transformers → FAISS)
  → data/embeddings/{faiss_index.bin, metadata.pkl}
  → in-process LLM RAG retrieval on next query
```

## Configuration Files

- `.env` — for API keys only. The app reads none at present, so the file is not needed.
- `data/app_settings.json` — Runtime settings (TTS engine, wake word on/off)

## Key Conventions

- **RAG mode**: Set via `RAG_MODE` env var (`CPU` or `GPU`). Defaults to CPU (in-process FAISS).
- **Whisper model default**: Read dynamically from `containers/whisper/container_rest.py`'s `MODEL_NAME` variable.
- **`shared/` rule**: Any resource used by 2+ services belongs in `shared/` and is symlinked at `/shared`.
- **No containers**: Everything runs natively on Jetson via Python virtualenv. No Docker anywhere.
