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

All services run natively via Python virtualenv (`~/aura-env`). No containers. On a new board that environment, the system packages, the models, the microphone's tuning tool and the systemd units are set up by `setup/install_board.sh` (see "New board" below).

**Persistent systemd units on each puck:**
- `aura4.service` — runs `boot/start_aura.sh` → `aura.py` (Whisper + LLM in-process)
- `aura-ingest.service` — runs `aura/rag/ingest.py`, which keeps the index of the user's documents in step with `data/input/`, whether or not `aura.py` is running

A third unit, `xvf3800-tuning.service`, runs once at each boot before `aura4.service` and exits: `boot/tune_xvf3800.py` sends the XVF3800 its settings (automatic gain control, echo cancellation, LEDs off), which the microphone forgets when it loses power. It uses Seeed's `xvf_host` tool in `/opt/xvf_host` and runs as the app's account, not root.

**What is on the screen from power on.** The install script has the board log the app's account in without a password, into a session of its own instead of the Ubuntu desktop: `/usr/share/xsessions/aura.desktop` runs `boot/aura_session.sh`, which paints the screen black and starts Openbox (`boot/openbox.xml`: no window frames, no keys, no menus) and nothing else. `aura4.service` then puts the app's window on that screen. The script also adds `quiet loglevel=0 systemd.show_status=false vt.global_cursor_default=0` to the kernel's command line in `/boot/extlinux/extlinux.conf`, so the kernel and systemd write nothing on the screen, and moves aside the `~/.xsessionrc` with which NVIDIA paints its logo at login. **The NVIDIA logo at power on is still there**: the board's UEFI firmware draws it, and removing it means building and flashing that firmware. From the kernel's start the app's process starts after 20 s and the boot screen ends after 64 s (Orin Nano Super, 1.5B model). What is on the screen in the first 20 s has not been looked at by anyone since these changes; the checks only show the settings are in place.

## Checks and Jetson Operations

Run the local checks before committing or deploying. They need no Jetson:

```bash
ops/check.sh
```

The `ops/` scripts and the install script have their own tests (`tests/ops/`, `tests/setup/`), which run against a stand-in for the board. `tests/aura/` holds tests of the app. Most read its source without importing it (the app needs PyQt5 and the Jetson audio stack); the upload page, the wake word, the Whisper engine, the listener's loop and the speaker are run for real: the upload page over HTTPS with certificates made by the `openssl` program, the others with numpy and stand-ins for the models and the microphone, and the speaker with the simulation's loudspeaker (`tools/simulate/bin/aplay`), which takes as long over a sound as the sound lasts and keeps what it played and when. The reading of documents and the index (`aura/rag/`) run for real too, on files of every type the device takes (the tests make the PDF, Word and Excel ones with the libraries that read them) and with a stand-in for the embedding model. A scanned PDF is read by Tesseract, which needs its data file, `models/tessdata/eng.traineddata` (`tools/simulate/setup.sh` downloads it); on a machine without the file the tests that read scans are skipped, and the others stand in for Tesseract. `tests/simulate/` tests the simulation (below). `tests/ui/` draws the new watch face (`aura/screen/`) in every state with the GPU of the machine the tests run on, and runs the screen with the app's events and a tap; those need the environment `tools/ui/setup.sh` makes and are skipped without it ("The screen"). Run them after changing anything in `ops/`, `setup/`, `aura/` or `tools/simulate/`:

```bash
python3 -m venv .venv && .venv/bin/pip install pytest numpy "pymupdf==1.28.2" python-docx openpyxl   # once per machine
.venv/bin/python -m pytest       # runs tests/ops, tests/aura, tests/setup, tests/simulate and tests/ui (see pytest.ini)
```

Three tests of the simulation's loudspeaker (`tests/simulate/`, "takes as long as it lasts" and "a silence between two sounds") time a sound to 0.15 s, and one of the speaker (`tests/aura/test_speaker.py`, "the next sentence is made while the one before is played") times the gap between two sentences with that loudspeaker. They fail while the Mac holds back the timers of the process: on 11 December they failed for ten minutes, with nothing changed in what they test, while `time.sleep(0.01)` took 0.06 to 0.09 s, and passed again when it took 0.05 s or less. Later that day they failed again for longer, in a copy of the last commit as well as in the checkout.

PyMuPDF is named at the version the board's Python gets. On a newer Python, pip would pick a newer PyMuPDF that brings a dozen packages the tests have no use for.

gstack's `/build-check` runs the check through this declaration:

gstack:verify: ops/check.sh

It also runs the tests for changed files. That needs a gstack policy file, which is kept outside the repo at `~/.gstack/projects/PaulChouLedger-LedgerAI/pregate.json` on each developer's machine: runner `.venv/bin/python -m pytest {files}`, and `ops/**` mapped to `tests/ops/test_ops_scripts.py`.

The Jetson is controlled from the Mac over SSH with the scripts in `ops/` (`status.sh`, `deploy.sh`, `logs.sh`, `run_remote.sh`; settings in `ops/jetson.conf`). The step-by-step workflows are the project skills in `.cursor/skills/`: `jetson-setup`, `jetson-status`, `jetson-deploy` and `bug-loop`.

### Simulation

`tools/simulate/` runs the app's voice pipeline on a development machine with the real models, and reports what each stage did with each question and how long it took. Use it to try a change before there is a board, and to compare before and after.

```bash
tools/simulate/setup.sh /path/to/python3.10                    # once: environment in .venv-sim, the models in models/ (about 6 GB)
.venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example
.venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example --ask "Who is the electrician?"
.venv-sim/bin/python tools/simulate/simulate.py tools/simulate/hearing    # what is heard, and what is not answered
.venv-sim/bin/python tools/simulate/ask.py tools/simulate/household       # 227 questions about 20 documents, asked in text (thirteen minutes)
.venv-sim/bin/python tools/simulate/ask.py tools/simulate/household --search   # the search alone (seconds)
.venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example --screen # with the new screen in a window ("The screen")
```

A scenario is a folder with `documents/` (files as a user would upload them) and `questions.json` (each question, the facts its answer must contain, and the file a passage must come from). Three are spoken: `example` asks about its documents, `commands` tells her to sleep and to shut down (below), and `hearing` says things the ways people say them (a question in one breath with the wake phrase, single words, a long question, a question with a pause in it, a question without the phrase, a hum and music after the phrase) and checks the transcript of each, or that nothing was answered. The simulation indexes the documents with the app's ingest, loads the models as the boot does, starts the app's listener, conversation, LLM client and speaker, and says each question to the microphone, wake phrase first. Per question it reports the wake word, the recording, the transcript, the passages found, the answer and the speech (how long the words last, and the longest silence from one sentence to the next), with a timeline, and checks the answer. It exits 1 if a question was not answered as expected. Everything is kept in `scratch/simulate/<time>/`: `report.json`, `app.log` (what the app printed, with times) and the audio of each question, recording and answer.

- **Real:** every model (wake word, speech detector, Whisper, embedding model, LLM, Piper) and all the app's code from reading the microphone to running `aplay`. `setup.sh` reads the engine versions, model names, addresses and checksums from `setup/install_board.sh` and the other packages from `setup/requirements-board.txt`, so the simulation runs what the board runs.
- **Stood in for:** the microphone (`room.py`, in place of the `alsaaudio` module), the loudspeaker and its volume control (`bin/aplay` and `bin/amixer`, first on PATH), and the user's voice (`user.py`: macOS `say`, voice Daniel, the one the stand-in "Hey Jarvis" model hears reliably). No boot sequence (the simulation loads the models itself, and says on the bus what the boot says as each is loaded and when all are, `boot.service_up` and `boot.complete`), and no screen unless `--screen` is given: then the new screen (`aura/screen/`, not the one the app shows today) is in a window, in the simulation's process as it would be in the app's, the report says how smoothly it was drawn, and pictures of it are kept: two of its start (`0_screen_1_starting.png`, `0_screen_2_started.png`) one at each step of each question (`N_screen_1_listening.png`, `_2_thinking`, `_3_speaking`, `_4_after`), and one of each thing a command does to it (`_5_asleep`, `_6_woken`, `_7_shutting_down`, `_8_called_off`, `_9_off`). Whisper runs on the CPU. The app's data folder is a new one in the output folder; the repo's `data/` is not touched.
- **Times are the development machine's, not the board's.** They show where the time goes and whether a change made a stage faster or slower. On a Mac, Whisper on the CPU takes about six seconds a question; on the board it runs on the GPU.

An entry of `questions.json` is `"ask"` (the wake phrase, a pause, the words), `"say"` (exactly the words, with `"then"` for a sound file that follows them) or `"wav"`, and may say what must come of it: `"hears"` (the transcript), `"expect"` (facts in the answer), `"never"` (what the answer must not say), `"not_found": true` (the answer says it is not in the documents), `"source"` and `"passage"` (the file and the words of a passage the search must find), or `"unanswered": true`. A voice command says `"does"` (what the app did, as it says it on the bus: `["sleep.begin"]`, `["shutdown.begin", "shutdown.called_off"]`; anything more or less fails, and so does asking the LLM), `"says"` (words in what Aura said, the LLM's or not) and `"tap": 4` (the screen is tapped four seconds after the command begins; without `--screen` the simulation says on the bus what the screen says when it is tapped). For `ask.py` an entry may also say who asks: `"user": "Elena Marsh"` is the name the app has for the user while that question is asked. An entry that is a list is a conversation. The top of `simulate.py` describes each.

`commands` is seven things said in a row: told to sleep, woken by a question (which is not answered), asked again and answered, told to sleep and woken by a tap, told to shut down and called off by a tap, asked a question, and told to shut down with nobody tapping. It ends there: after `shutdown.execute` the app powers the board off, and here nothing follows it. With `--screen` the report says how long the tap kept the screen busy: 0.01 to 0.02 s on the Mac (four taps in two runs). In one run the face was drawn 114 to 116 times a second through all seven, with the wait as each sentence begins to sound and no other ("What was measured" under "The screen"). In the run before, made while other tests ran on the Mac, the tap that called a shutdown off was followed by a wait of a second and the face was drawn 25 times a second from then on; that has not been seen again.

The fourth scenario, `household`, is for `ask.py`, which asks in text: the documents go through the app's ingest, and each question goes to the app's LLM client, which searches the documents and has the model answer. No microphone, no Whisper and no speaker, so a question takes about three seconds, and a set large enough to measure the search and the answers with can be run. `household` is that set: 20 documents of one made-up household in every file type the device takes (`make_documents.py` writes the PDF, Word and Excel ones; one PDF has a table of six columns, and one is a scan, a picture of a letter), and 227 questions, 190 asked on their own and 12 conversations of follow-up questions. Most name the passage the search must find and the facts the answer must have; ten ask for something the documents do not have, which the answer must say; a few are general knowledge and small talk. Twenty-eight are asked as one of the two adults of the household ("When does my passport expire?", once as each of them), and the right answer depends on which; the others are asked with no name, as on a new device. Run it after changing `aura/rag/`, or the passage settings or the instructions in `aura/llm/engine.py`, and compare with the numbers under "Documents and search". Its options:

```bash
ask.py tools/simulate/household --only 14,150                       # some entries
ask.py tools/simulate/household --ask "Who is the plumber?" --ask "What is his number?"    # questions of your own, as one conversation
ask.py tools/simulate/household --set llm.engine.PASSAGES=4         # another value of a constant of the app, for this run
ask.py tools/simulate/household --user "Elena Marsh"                # the name the app has for the user, for the questions that give none
```

Everything is kept in `scratch/ask/<time>/`: `report.json` and `app.log`. The answers differ a little from one run to the next (the model is not run at temperature 0), so a difference of two or three answers between two runs is not a finding.

A `"wav"` entry is a recording (16 kHz, one or two channels, wake phrase included), so audio captured from the real microphone on the board can be played back through the app here. On the board, with `aura4.service` stopped (the app holds the microphone), something like this should capture eight seconds; it has not been tried on a board yet:

```bash
arecord -D plughw:CARD=Array,DEV=0 -f S16_LE -r 16000 -c 2 -d 8 question.wav
```

`tests/simulate/` runs the stand-ins, the report and `setup.sh` without the models, and fails if the app loses a name the simulation replaces or listens to. It cannot show that the simulation still runs end to end; after changing `aura/speech/`, `aura/llm/`, `aura/dialog/` or `aura/rag/`, run the example, and after changing `aura/speech/` the hearing scenario too (about three minutes each on a Mac).

### New board

After the first `ops/deploy.sh`, run the install script on the board in a terminal (it asks for the sudo password):

```bash
ssh -t jetson LedgerAI/setup/install_board.sh            # every stage, then a check
ssh -t jetson LedgerAI/setup/install_board.sh --check    # change nothing; report what is and is not in place
ssh -t jetson LedgerAI/setup/install_board.sh --stage python   # repeat one stage: system, python, models or units
```

It needs JetPack 6.1 or 6.2 with the JetPack components (CUDA 12.6) and refuses anything else. Besides the packages, models and units it sets up the login and the screen ("What is on the screen from power on" above) and installs Seeed's microphone tuning tool (`xvf_host`, from one fixed commit of Seeed's repository, each file checksum verified) with a udev rule that lets the account use it, and two permissions the app needs: a sudo rule for `systemctl poweroff` (shutdown by voice) and a polkit rule for NetworkManager (the Wi-Fi page). What it does not set up yet is listed in the `jetson-setup` skill under "Not covered by the install script". What it installs is listed in three places, and `tests/setup/` fails if they disagree with the code:

- the settings at the top of `setup/install_board.sh`: apt packages; the packages that must not come from PyPI, at fixed versions (`llama-cpp-python`, `onnxruntime-gpu` and `ctranslate2` from NVIDIA's Jetson index because PyPI's builds are CPU-only; `torch` as the CPU build from PyTorch's index because the app uses it on the CPU only); Whisper's GPU library `libctranslate2.so`, which the Jetson `ctranslate2` package needs and does not contain; the model names, and the address and checksum of the LLM file, of the wake word model and of Tesseract's data for English (`models/tessdata/eng.traineddata`, which a scanned PDF is read with);
- `setup/requirements-board.txt`: everything that comes from PyPI;
- `setup/check_board_env.py`: every third-party module the device code imports, checked after the install and by `--check`.

**A new third-party import in `aura/` has to be added to `check_board_env.py` and to one of the install lists.** PySide6 (`PySide6-Essentials`, for `aura/screen/`) is on them since 11 December: on a board installed before, `--check` says `MISSING  import PySide6.QtQuick` until `--stage python` has been run there. The app that runs today does not use it. The unit files in `setup/units/` are templates (`*.service.in`); the script fills in the account and folders and installs them. The script has been run on one board, an Orin Nano Super 8 GB with the 1.5B model, and never on an Orin NX.

The board counts as up when both systemd units in `JETSON_UNITS` are active (the tuning unit is not one of them). That shows the processes are running, not that the models loaded; the log lines `[whisper_engine] Model loaded` and `[llm_engine] Model loaded` show that.

The board runs the code that `ops/deploy.sh` last copied to it. Nothing on the board fetches code: the boot script does not, and the app has no update checker.

## Directory Structure

```
aura/                   # The application (entry point: aura.py, which starts things and wires them together)
  core/                 # bus, state, config, the GPU lock, memlog and diaglog (the two log helpers)
  speech/               # in: listener, alsa_mic, wake_word, whisper_engine; out: speaker, voicelines
  llm/                  # engine (model, prompt, the reply in sentences), client (one reply at a time, the conversation so far)
  rag/                  # documents (reads a file, cuts it into passages), index (the index file, the embedding model), ingest (run by aura-ingest.service), search
  dialog/               # conversation (what happens to each transcript), intents (voice commands), shutdown (the ten seconds before the power goes), household
  gui/                  # PyQt5 circular GUI, complications, renderer: the screen the app shows
  screen/               # the new screen, drawn by the GPU with Qt Quick and not shown by the app yet: Face.qml (the watch face), face (what it shows after each thing the app does), screen (PySide6), AuraKit/ and LiquidGlass/ (what it is drawn with)
  boot/                 # orchestrator, enrollment, voice capture
  device/               # upload (the upload page), ble_server (Bluetooth transfers), system_monitor, health

models/                 # The LLM model file; on the board only, never in git

data/                   # Runtime state, settings, voice profiles; almost all of it exists on the board only
assets/                 # Media: boot prompts, voice samples
voices/                 # Voice model files (Piper ONNX)
setup/                  # install_board.sh (new-board install), the lists it installs from, units/ (the systemd unit templates) and session/ (the login session's template)
tools/                  # simulate/ runs the voice pipeline on a development machine, and asks question sets in text; generators for the audio in assets/ and data/voicelines/; clone_factory/ copies a finished puck's disk; ui/ draws one of the screens in aura/screen/ without the app ("The screen")
boot/                   # start_aura.sh (systemd entry point), tune_xvf3800.py (microphone settings, once per boot), aura_session.sh and openbox.xml (the login session the app's window is shown in)
tests/                  # ops/, aura/, setup/, simulate/, ui/: tests that run on a development machine
```

## Architecture

### Services

| Component | How it runs | Port | Notes |
|---|---|---|---|
| LLM (Qwen2.5-7B on the NX; 1.5B if chosen at install) | **In-process** inside `aura.py` via llama.cpp | — | No HTTP endpoint; called directly from Python |
| Whisper STT (faster-whisper) | **In-process** inside `aura.py` (GPU, int8) | — | No HTTP endpoint |
| Document ingest (`rag/ingest.py`) | `aura-ingest.service` (systemd, independent) | — | Looks at `data/input/` every two seconds and keeps the index, `data/embeddings/index.npz`, in step with it |
| BLE GATT server (`device/ble_server.py`) | On-demand subprocess from watchface AuraConnect page | — | Receives files from Mac AuraConnect app, drops them in `data/input/` for ingest |
| Upload page (`device/upload.py`) | Thread inside `aura.py` | 8080 (HTTPS) | Web page for sending documents from a browser on the same network; encrypted, needs the device's password; saves to `data/input/` for ingest |

`aura.py` shares the CUDA context across LLM + Whisper (unified memory on Jetson). Nothing on the boot path names an account or a fixed folder. The model file is read from `models/` (`MODELS_DIR` in `core/config.py`), the RAG index and the settings file from the repo's `data/` folder, and `boot/paths.sh` works out the repo folder and the Python environment for the boot script. Everything runs natively — no Docker.

### Main Application (`aura/`)

`aura/` is one package per part of the device, and `tests/aura/test_structure.py` lists which part may import which; an import outside that list fails the tests:

| Package | May import |
|---|---|
| `core` | none of the others |
| `rag` | none of the others (the ingest watcher runs it in its own process, without the app) |
| `speech` | `core` |
| `llm` | `core`, `rag` |
| `dialog` | `core`, `llm` |
| `device` | `core`, `speech`, `llm` |
| `boot` | `core`, `speech`, `llm`, `device` |
| `gui` | `core`, PyQt5 |
| `screen` | `core`, PySide6. Nothing imports it yet, `aura.py` included: PyQt5 and PySide6 cannot be loaded into one process |
| `aura.py` | everything but `screen`; it is the only place the parts are connected, and with `gui` the only code that uses PyQt5 |

Beyond these imports the parts reach each other through the bus (`core/bus.py`). `aura.py` puts `aura/` on the import path, so modules are imported as `speech.listener`, `llm.engine` and so on; code outside `aura/` that imports the app (`tools/`, `setup/check_board_env.py`) does the same.

The entry point is `aura/aura.py`. It orchestrates:

- **`speech/listener.py`** — Continuous audio capture from XVF3800 through ALSA (`speech/alsa_mic.py`), the wake word, Silero VAD, and direct in-process call to Whisper for transcription.
- **`speech/wake_word.py`** — Hears the wake phrase: runs one LiveKit WakeWord model with onnxruntime on the CPU (see "Wake word" below).
- **`speech/speaker.py`** — Says each sentence of an answer: Piper makes it into sound, `aplay` plays it, and the next sentence is made meanwhile. It is also what says whether Aura is speaking (`tts.started`, `tts.finished`) and what stops her (see "Speech out" below).
- **`dialog/conversation.py`** — What happens to each transcript: a voice command (shut down, sleep, stop) is carried out on the spot, anything else goes to the LLM. No Qt; `aura.py` only constructs it. The commands are in `dialog/intents.py`. It also keeps whether she is asleep ("go to sleep", "good night"): the screen goes dark (`sleep.begin`) and the microphone listens on. The next thing said to her after the wake phrase wakes her, and so does a tap on the screen (`sleep.wake`, from here or from the screen); she says "Good morning. I'm here." **What was said to wake her is not answered**, as before; it has to be asked again. "Stop." or "Quiet." alone (and "be quiet", "stop talking") cancels the answer being worked out and the one being spoken, and nothing is said; inside a sentence the words are not a command. Shutting down takes Aura's name or a whole phrase ("Aura, shut down", "turn yourself off"). While Aura is speaking the listener does not listen for the wake phrase, so "stop" reaches her only before she starts; stopping her mid-sentence was left to speaking over her (the `bargein` event), which is switched off ("Audio Pipeline" says why), so for now nothing stops her mid-sentence. Nothing is said while an answer is worked out. The recorded phrases that used to fill the wait ("Give me a second.", "Yeah, cool, so.", "This is a tough one.") were picked at random, so they often did not fit the question, and they are gone, code and recordings; the first thing the user hears is the answer's first sentence.
- **`dialog/shutdown.py`** — The ten seconds between being told to shut down (`shutdown.begin`, from the conversation) and the power going off. It says how many seconds are left, at the start and as each ends (`shutdown.tick`, with `secs_left` and `of`), so whichever screen is shown has only to draw them. Each second ends when it is due by the clock, whatever those who hear of it take over it: waited for one after the other, the ten took 11.5 s in the simulation, and now take 10.2 s. She says one sentence at the start ("Shutting down in ten seconds. Tap the screen to cancel.") and "Goodbye." when they are over; when that has been said, or after 5 s (`GOODBYE_PATIENCE_S`), it says `shutdown.execute` and `aura.py` powers the board off. A tap on the screen meanwhile (`shutdown.abort`, from the screen) calls it off: `shutdown.called_off`, she is stopped mid-sentence and says "Shutdown cancelled.". **Only a tap calls it off; saying "stop" does not.** Until 11 December she said "Initiating shutdown." and then a number each second, the old screen counted, and `aura.py` did the talking. The numbers could not keep up: with Piper on the Mac "ten" began 2.1 s after the start and each number 1.2 to 1.3 s after the one before, so when the ten seconds were over she was at "four", and the app quit before "Goodbye.". The one sentence ends 4.5 s after the start, and "Goodbye." (1.3 s) is heard before the power goes. **Not run on a board, and not with the old screen at all** (PyQt5 is not on the Mac): `gui/shutdown_overlay.py` now only draws, from `shutdown.begin` and its own clock, and puts the tap on the bus.
- **`llm/client.py`** — One reply at a time: asks the engine for the reply to what was said, puts each sentence on the bus for the speaker (`llm.sentence`) as soon as the model has finished it, keeps the last four turns for the model to see (`MAX_TURNS`) until nothing has been asked for five minutes (`CONVERSATION_ENDS_AFTER_S`), and cancels the reply when told to. The log lines of `llm/engine.py` and `llm/client.py` start with `[llm_engine]` and `[llm_client]`.
- **`core/state.py`** — Global singleton for playback state, settings. Persists to `data/app_settings.json`.
- **`core/config.py`** — All paths, constants, color schemes. Single source of truth.
- **`gui/window.py`** — PyQt5 circular GUI with animated states.
- **`boot/orchestrator.py`** — The boot: loads Whisper and the LLM behind the boot screen, speaks an intro line, and tells `aura.py` when to start listening (`boot.complete`). It can also hold a conversation at boot to recognise a returning user by voice or enroll a new one (with a tour after a first enrollment); that is switched off by `VOICE_ENROLLMENT_ENABLED` in `core/config.py`. With it off the microphone is not opened during the boot, and the boot screen stays until the LLM has loaded (60 seconds at most).
- **`dialog/household.py`** — Speaker-ID greetings and enrolling new voices mid-conversation. Switched off for the MVP by `HOUSEHOLD_SERVICE_ENABLED` in `core/config.py`. The MVP only speaks when spoken to.
- **`rag/ingest.py`** — Keeps the index of the user's documents in step with `data/input/` (run by `aura-ingest.service`, not by `aura.py`; see "Documents and search").
- **`device/upload.py`** — The upload page on port 8080, HTTPS only (see "File-transfer" below). Standard library, and the `openssl` program to make the device's certificate.
- **`device/ble_server.py`** — Standalone BLE GATT server, launched on-demand by the AuraConnect watchface page.

### LLM and RAG

`aura/llm/engine.py` loads the model with llama-cpp-python, builds the prompt for each question and gives the reply back one whole sentence at a time, all inside `aura.py`. The install asks which file to download: Qwen2.5-7B-Instruct-Q4_K_M (about 4.7 GB, the Orin NX 16 GB model, and the one installed when nobody answers) or Qwen2.5-1.5B-Instruct-Q4_K_M (about 1 GB, for an 8 GB Orin Nano Super). The choice is `models/llm_model`; with that file absent the app loads the 7B. Everything that can be tuned is at the top of that file: how the model is loaded (`N_GPU_LAYERS`, `N_CTX`), how it answers (`MAX_TOKENS`, `TEMPERATURE`, `TOP_P`), which passages it is given (`PASSAGES`, `PASSAGES_ALWAYS`, `PASSAGE_SCORE_SPAN`, `PASSAGE_MIN_SCORE`, `PASSAGES_FOR_FOLLOW_UP`), and the instructions (`INSTRUCTIONS`, one text for every question).

What the model is given for a question (`_build_messages`), in this order:

1. One system message: the instructions, then the date and time from the board's clock (so Aura tells the time; **whether the board's clock is right without a network has not been checked**), then who the user is, when the app has their name ("The user is Elena Marsh."; see "Who the user is" below). The "qwen" chat format the model is loaded with drops every system message but the first, so there is never a second.
2. The last turns of the conversation.
3. What the user said, followed by the passages the search found, each with the name of its file and the heading it stands under ("Documents and search" below says which passages). When the search found nothing, a note saying so comes before what the user said.

The order was measured on the example documents and matters more than the wording. With the passages before the question, or in the system message, the model often read the wrong entry of a dated list or gave half an answer. With the nothing-found note in the system message it made facts up in follow-up questions; with the note after the question it answered general knowledge with "I did not find it in your documents". `tests/aura/test_llm_engine.py` holds the order.

**Who the user is.** The documents name people ("Elena Marsh: passport expires in March 2031"), so "When does my passport expire?" has an answer only for a model that knows who is asking. The app has one name for the user, `active_user_name` in `data/app_settings.json`. With the voice enrollment off, the user types it at the bottom of the upload page, spelled the way the documents spell it; it holds from the next question on and over restarts, and an empty field takes it away. The model is told it with every question, after the date and time (`USER` in `aura/llm/engine.py`). The search is for what was said, without the name.

Measured on 28 questions of the household set that are asked as Elena Marsh or as Jonah Marsh, several of them the same question with two right answers:

- Without a name 15 of the 28 were answered as expected, with it 27 (two runs each, with the same result). With the first name alone, 26 (one run).
- The one that is still wrong is a yes-or-no question: "Was I at the residents' meeting in March?" is answered "You were" for Jonah, whom the minutes list under apologies. Asked without the month, Elena, who was there, was told "You were not at the residents' meeting" and then that the minutes list her as present; the minutes also give the date of the next meeting.
- The other 199 questions are answered as well with a name as without: 194 of them as expected when the whole set was asked as Elena Marsh (two runs), 192 with no name.
- What was tried and did no better: more words ("You are speaking with Elena Marsh. When the user says "I", "me" or "my", that is Elena Marsh." got 11 of the first 14 questions, the one sentence 13); the name in front of the question ("Elena Marsh asks: ..."), after which the model spoke of the user by name in answers the name had no place in ("The registration of Elena Marsh's car is..."); telling the model only when the question has "I" or "my" in it (219 of the 227 against 220); and adding the name to what is searched for (of 14 vague questions such as "What did I agree to do?", 12 found their passage without the name and 11 with it).

**It is one name, for whoever speaks.** Jonah asking a puck that has Elena's name is told when Elena's passport expires. Telling people apart needs the voice enrollment (`VOICE_ENROLLMENT_ENABLED`), which is off; it writes the same setting, with the name as Whisper heard it, which need not be how the documents spell it. With a name set, the welcome after the boot is the one for a returning user, and where that is made on the spot instead of taken from the recorded ones it says the name. **None of this has run on a board, and the name has only been typed in a browser on the Mac.**

Two things make the first sentence come sooner than it did. Measured back to back on the development machine, from the question to the first sentence for the speaker: 5.5 s before and 2.3 s now when passages were found, 3.0 s before and 0.75 s now when none were.

- Every layer of the model is on the GPU (`N_GPU_LAYERS = -1`). The 7B file is 4.7 GB; **that it fits beside Whisper on the 16 GB board has not been tried.** The 1.5B file is about 1 GB, and fits beside Whisper on the 8 GB Orin Nano Super: with both loaded the app holds 4.9 GB and 1.9 GB of the board's memory is left.
- llama.cpp keeps what it has read of the last prompt and reads on from where the next one differs. The instructions are word for word the same every time and come first, so they are read once, when the model loads. Nothing that changes may be put before or inside them.

The engine used to clear what llama.cpp keeps before every reply, because of garbage output after an interrupted reply (commit `68d73bad`). On the development machine 60 answers given after replies interrupted at different points were the same, word for word, as answers given with nothing kept. **On the board, look for `[speaker] Dropped degenerate output` in the log after interrupting a reply.**

**The Jetson build of llama-cpp-python needs two things the engine does right after loading the model** (`_name_the_sequence` and `_wait_for_each_batch` in `aura/llm/engine.py`). Both were found on the Orin Nano with NVIDIA's build of 0.3.14, the only one on the `jp6/cu126` index; PyPI's build on the Mac needs neither and is not harmed by them.

- llama-cpp-python clears llama.cpp's memory by asking for sequence -1. That build stops the whole process on it (`GGML_ASSERT` in `llama-kv-cache-unified.cpp`), which killed the app at the end of every boot. The engine has it ask for sequence 0, the only one there is.
- That build starts on the next batch of a prompt while the GPU is still working on the one before, and what the model keeps of the prompt is spoilt from then on: every reply was the letter G until the token limit, and nothing was spoken (`[llm_engine] The reply reached 150 tokens; not spoken: 'GGGG...`). The engine has llama-cpp-python wait for the GPU (`llama_synchronize`) after each batch. With that, 72 replies in a row on the board, 12 of them after an interrupted reply, were all sound; without it 11 or more of 36 were not. **This holds only while `n_batch` is left at llama-cpp-python's 512**: a larger batch is split inside llama.cpp, where the engine cannot wait between the parts, and the garbage is back (tried with 4096).

A reply that reaches `MAX_TOKENS` is cut by the model mid-sentence; the sentences before are spoken, the cut one is not, and the log says `[llm_engine] The reply reached 150 tokens; not spoken: ...`.

What the 7B model gets wrong, as measured on the Mac (the 1.5B model gets more wrong; see the table under "Documents and search"). The first four are from the household questions, where each happened in both of two runs:

- It answers a question about something the documents do not have from a passage about something similar: "When does the pet insurance renew?" (there is none) gets the car policy's or the home policy's date, and "Who is Toby's teacher?" gets his football coach. Two of the ten questions of that kind; the other eight are answered "I did not find it in your documents".
- It says it did not find something that is in a passage it was given, when the question uses another word than the document: "the Wi-Fi password for visitors" (the notes say "guest"), "the claims number" (the policy says "claims line").
- It gives half an answer: "Who is insured to drive the car?" gets the named driver and not the policy holder.
- Given two passages with a number to ring, it takes the wrong one: "Someone has driven into the car. Who do I ring?" gets the breakdown service from the service log, not the insurer's claims line.
- A yes-or-no question about a person is answered before the passage is read right: "Was I at the residents' meeting in March?" gets yes for the one who sent apologies (see "Who the user is").
- A single word that is not a question ("No.", "Sure.") is sometimes answered "I did not find it in your documents".
- "Thanks." is answered "You're welcome" and then with what a passage says, whenever the search finds one for it: "You're welcome. Your annual energy statement is from Brightgrid Energy, account number...". With 18 documents the search found none; with 20, a passage scored 0.51 for it, just over the least a passage must score (`PASSAGE_MIN_SCORE`), and the more documents there are the oftener that will be. Adding "whatever the search found" to the instruction about small talk changed nothing (three runs), and a passage with an answer has scored as low as 0.52, so the least score cannot be raised to keep these out.
- Sums with dates ("How many days until Christmas?") come out wrong.

### Documents and search

`aura/rag/` turns the user's files into passages the LLM can be given, and finds the ones a question is about. Four modules; none of them knows the app:

- **`documents.py`** reads a file and cuts it into passages: a few sentences that belong together, with the heading they stand under, 700 characters at most (`PASSAGE_CHARS`). It reads text, Markdown, PDF (PyMuPDF), Word (python-docx) and Excel (openpyxl); `FILE_TYPES` is the list, and the upload page takes the same. A row of a table is written "Column: value; Column: value", so it can be read on its own. In a PDF a table is one with lines around its cells (PyMuPDF finds those), and one that goes on over the page is read as one table. A page of a PDF that is a picture (a scan) is read with Tesseract, which is inside PyMuPDF, after the lines ruled on the page have been taken out of the picture. A file nothing can be made of (a PDF that needs a password, pictures with no words in them, another type) is refused, with the reason.
- **`index.py`** is the index, one file, `data/embeddings/index.npz`: every passage with its vector, and for each file the size and time it had when it was read. It also loads the embedding model, `BAAI/bge-small-en-v1.5` (`EMBEDDING_MODEL`; on the CPU, English only), from the files the install downloaded. A passage is embedded under the name of its file and its heading, so "The deductible is 500 dollars" is found for the car insurance.
- **`ingest.py`** is what `aura-ingest.service` runs. Every two seconds it looks at `data/input/` and makes the index match it: a new or changed file is read and embedded once it has stopped changing, and a deleted file is forgotten with its passages. It loads the embedding model when there is something to embed, and a minute after the last file it starts itself again without it (`MODEL_KEPT_S`): dropping the model gives the memory back only in part, a new start gives all of it. To systemd it is the same process, so the unit stays active.
- **`search.py`** compares the question's vector with every passage's, which is one matrix product, and reads the index again whenever its file has changed. So a document can be asked about a few seconds after it arrives, and deleting a file from `data/input/` takes it out of the answers; the app is not restarted for either. That is also the only way to remove a document for now.

```bash
ops/logs.sh unit aura-ingest.service 50
# [ingest] Indexed lisbon_trip.txt: 2 passages in 0.4 s
# [documents] jury_summons.pdf: 1 of 1 pages are pictures; their text was read with Tesseract
# [ingest] Indexed jury_summons.pdf: 5 passages in 0.9 s
# [ingest] Cannot use holiday_photos.pdf: there is no text in it
# [ingest] Forgot old_policy.pdf
ops/logs.sh unit aura4.service 200 | grep -e '\[search\]' -e Passages
# [search] The index has 111 passages of 20 documents
# [llm_engine] Passages: car_insurance.pdf 0.86, home_insurance_policy.pdf 0.74
```

The search is loaded with the model at boot (`llm_engine.load()`). If the embedding model is missing, the load fails and says so; the app does not answer without the documents.

**Which passages the model gets** (`LLMEngine.find`; the constants are at the top of `aura/llm/engine.py`): the best two, and after them those that score within 0.1 of the best, six at most, and none under 0.5. This embedding model's scores lie close together: the passage with the answer scored 0.52 at the least and 0.73 in the middle, and the best passage for a question the documents cannot answer 0.55 to 0.80. So the lowest score only keeps out what is plainly unrelated ("Hello.", "What is the tallest mountain in the world?"), and the distance from the best passage does the choosing: a question with one clear passage brings two, and one that many passages are about equally close to brings six. Every passage is more for the model to read before it answers.

A question that follows others ("What is his number?") is searched for on its own and again together with the questions before it, and two of its six places go to what the second search finds. The passages for the question itself come first, so a question about something new gets what it would get at the start of a conversation.

Measured with `ask.py` on the household set (Mac, the 7B model, two runs with the same result):

| | The search found the passage | Answers as expected | First sentence after |
|---|---|---|---|
| Before this step (FAISS, a whole file as one or two passages, `all-distilroberta-v1`) | 116 of 142 questions | 144 of 183 | 3.5 s |
| Now | 162 of 162 | 177 of 183 | 3.0 s |
| Now, with the 1.5B model (one run) | 162 of 162 | 165 of 183 | 0.8 s |
| With two more documents, an energy statement with a wide table and a scanned letter, and 16 questions about them | 178 of 178 | 192 of 199 | 3.2 s |

| With 28 questions asked as one of two people, the app having that name | 203 of 203 | 219 of 227 | 3.1 s |

(When the first row was measured the follow-up questions did not yet name their passage, hence 142.) The six answers that are still wrong all had the passage; they are the first four kinds under "What the model gets wrong". In the last row all 16 new questions were answered as expected; the seven wrong are five of those six and "Thanks." twice, which the new documents brought (see there). In the row after it they are the same seven and one of the 28 new questions ("Who the user is" under "LLM and RAG").

**The 1.5B model answers four times as fast and makes things up.** Of the ten questions about something the documents do not have, it answered eight with a fact from a passage about something else ("Who is the gardener?": "The gardener is Dev Okafor, the plumber"; "When is my next dentist appointment?": the date of the residents' meeting); the 7B model did that for two. It also gave the wrong day for two lessons, and answered "Thanks." with the alarm code that the conversation had been about. The instructions and the passage settings were set with the 7B model and have not been tried another way for the 1.5B. Indexing the 18 documents takes four seconds on the Mac, the model's loading included, and a search 0.03 s.

What was tried, on the 122 questions that are asked on their own and name the passage with the answer:

- **Embedding model** (the passage among the best three): `all-distilroberta-v1`, the one before, 98; `all-MiniLM-L6-v2` 109; `multi-qa-MiniLM-L6-cos-v1` 111; `multi-qa-mpnet-base-cos-v1` 112; `bge-small-en-v1.5` 117; `gte-small` 117; `bge-base-en-v1.5` 118, at three times the size.
- **What is embedded with a passage**: its text alone 107; with the file's name 116; with the heading 114; with both 117.
- **No effect**: the size of a passage from 300 to 1500 characters (116 to 117), a keyword search beside the vectors (BM25), and the prefix this model's makers suggest for questions.
- **How many passages**: the best three have the answer for 118 (one question's check was corrected after the comparisons above), the best five for 120, the best six for all 122. The rule above keeps all 122 and gives 3.8 passages a question. With the model: three passages, 170 answers of 183 and 2.6 s to the first sentence; five, 174 and 3.5 s; the rule, 177 and 3.0 s.
- **Follow-up questions**: searched for on their own, 7 of 19 found their passage; with the conversation, all 19. Adding Aura's answers to what is searched for did not help.

What is not done, or not known:

- **A table in a PDF without lines around its cells is not recognised.** Columns set apart by space alone, as on many bank statements, are read as text in the order of the page, without the names of the columns. No such file has been tried. A table of two columns in a PDF or a Word file is read as names and what belongs to them ("Heat output: 24 kilowatts"), its first row too, since nothing says whether that row names the columns.
- **Scans were tried only as pictures made from the household PDFs**: three kinds, from clean at 300 dots per inch to 150 dots, 1.5 degrees crooked, grainy and heavily compressed. Of 5,109 words of running text 8 were lost. Next to ruled lines Tesseract loses words, 179 of the 573 in the cells of tables; with the lines taken out of the picture first (`_without_rules` in `documents.py`) it lost 9. A row of a table in a scan is a line of text, without the names of the columns, and a heading is told by its words (one short line that begins with a capital or a number), since the size of type is a guess there. Tesseract's data is the "fast" set for English, 4 MB; the "best" set was ten times slower and no more accurate on these. A page took 0.7 s on the Mac. **Not tried: a real scan, a phone's photo of a page (shadow, perspective), and the board, where a long scan may take minutes**; the upload page says "being read" for as long. Not read at all: handwriting, a page scanned sideways or upside down, a language other than English, and a picture that is not in a PDF (`.jpg`, `.png`).
- **The old `.xls` and `.doc` formats are not read.** For every file that is refused the log says why, and the upload page says so under the file's name. A file that came by Bluetooth is listed on the page too; the AuraConnect app is not told.
- **The documents are one made-up household's, written for this.** Real files (a bank's PDF, a long contract) have to be tried, and a real user's questions.
- **Nothing here has run on a board.** How long the board's CPU takes to embed a long document is not known (the ingest is held to two cores at low priority, and says the time in its log), nor how much memory the embedding model takes there. On the Mac a process that has loaded it holds about 0.5 GB, and 0.7 GB after embedding a hundred passages; the ingest without it holds 35 MB. The app holds one for the search all the time. The ingest holds a second while it indexes and for a minute after, then goes back to 35 MB (measured on the Mac with the household documents: 677 MB, then 33 MB, the same process); the log says `[ingest] Starting again without the embedding model`. Loading it again for the next document took three seconds on the Mac.
- A conversation ends five minutes after its last reply (`CONVERSATION_ENDS_AFTER_S` in `llm/client.py`); what is asked after that is neither searched for together with the earlier questions nor answered with them in view. The five minutes are a guess, not a measurement: there are no real conversations to measure yet.

### The screen

`gui/window.py` draws everything with QPainter on the processor, and drawing is what limits the animation on the board. Measured on the Orin Nano at 1080 by 1080: one frame of the boot screen takes 44 ms and one of the watch face 81 to 90 ms, nearly all of it Qt's antialiased lines. So the watch face cannot pass about 11 frames a second however often it is asked for.

The boot screen is drawn five times a second (`BOOT_FRAME_MS`), and looks it. More often makes the boot longer, because the models that are loading wait while a frame is drawn (both are Python, which runs one at a time): on a boot from power on the boot screen stayed 40 s at 200 ms a frame and 64 s at 100 ms. A tap on the boot screen changes neither the rate nor the boot; with the enrollment conversation off there is nothing for it to skip. The log says what the screen managed:

```bash
ops/logs.sh unit aura4.service 300 | grep 'boot screen was drawn'
# [window] The boot screen was drawn 175 times in 40 s (4 a second); the longest wait between two was 2.7 s
```

**Smooth animation needs the drawing moved to the GPU, which is not done.** Tried once on the board: the boot screen drawn through a `QOpenGLWidget` came out right at 12 ms a frame instead of 44; the watch face came out as one flat colour, so its drawing (blend modes, clip paths) has to be gone through page by page.

**A screen drawn by the GPU has been tried beside the app on the board, and holds 60 frames a second.** A trial face (in git history, `tools/ui/scenes/Face.qml`: colour that moves, three pieces of glass that bend it, one of them moving, type and icons) was drawn with Qt Quick (Qt 6, through PySide6) by a process of its own and shown on the Orin Nano over the running app:

| While the face was shown | Frames in each second | Longest wait between two | Processor |
|---|---|---|---|
| a spoken question transcribed and answered | 60 or 61, every second of 30 | 24 ms | 18 % of one core |
| the app restarted, Whisper and the LLM loading | 60 or 61, every second of 60 | 28 ms | 18 % |

The process held 180 MB. The app's boot took 38.6 s with the face drawn over it and 39.7 s without; Whisper took 2.1 s for the question with it and 1.9 s without (one go each). Two things it needs: the picture is drawn with the board's OpenGL driver on the X session the app already has, and `__GL_YIELD=USLEEP` must be set, or the driver waits for the screen in a busy loop and takes a whole core (101 %) for the same frames. For comparison, the app's own process takes 1.6 to 1.8 cores at rest (two goes of ten seconds), its main thread, which draws the face, about half of one in the one look taken; where the rest goes has not been looked at.

```bash
tools/ui/setup.sh /path/to/python3.10        # once per machine: .venv-ui, with PySide6 at the board's version (on the board: ops/run_remote.sh tools/ui/setup.sh)
.venv-ui/bin/python tools/ui/look.py aura/screen/Face.qml --picture scratch/ui/face.png     # one frame, no window
.venv-ui/bin/python tools/ui/look.py aura/screen/Face.qml --picture scratch/ui/face.png --set mode=speaking --set "heard=Who is the plumber?" --set "answer=The plumber is Dev Okafor."
ops/run_remote.sh '.venv-ui/bin/python tools/ui/look.py aura/screen/Face.qml --run 20'      # on the board's screen, with the numbers
```

`look.py` exits 1 if Qt warned about the scene or a piece of glass was not drawn. A picture is 1080 by 1080 on any screen, a Mac's own display included, and is of the scene at rest in the state asked for: `--picture` stops the scene before it sets the state, and a scene that eases into a state must not do so while stopped (`Behavior on wake { enabled: face.moving; ... }`). `--set mode=listening` sets a property of the scene, so the face can be drawn in any state without the app.

**The new screen is `aura/screen/`: the watch face, drawn by the GPU and working from what the app does. The app does not show it yet**; `aura.py` still starts `aura/gui`. It has three parts:

- **`Face.qml`** is the look the user chose, from ten that were drawn (the other nine are in git history, in `tools/ui/scenes/`). It draws what it is told and decides nothing. While the app starts it shows her name, AURA, with a line under it that says what she is doing, and the ring draws itself round the edge from the top, clockwise, as far as she has come; when it closes, the name gives way to the clock and the controls (the first of five boot screens that were sketched, chosen by the user on 11 December). At rest it is a dark face with the time large, Aura a thin ring of light at the edge, and three controls at the bottom: files, mute (the largest) and settings. In a conversation the clock goes small to the top and the middle is the conversation: what the user said in a bubble of pale glass on the right, and under it on the left Aura's bubble. The ring says what she is doing: thick and pulsing once in two seconds while she listens, steady while she thinks, as thick as her voice is loud while she speaks, and one dull red while the microphone is muted. Asleep the face is black. Told to shut down, it shows the seconds that are left where the clock was, large, with "Shutting down" under them and "Tap to cancel" where the controls were, and the ring goes from the edge as the seconds go, the start's ring backwards; when they are over it says "Goodbye" and goes black.
- **`face.py`** works out what the face shows from the events on the bus. No Qt in it.

  | The app | The face (`mode`) |
  |---|---|
  | is starting, until `boot.complete` | `boot`: the ring as far round as she has come (`progress`), and the words under her name (`status`) |
  | waits for the wake phrase | `rest` |
  | has heard the wake phrase (`listener.state` listening) | `listening`: the user's bubble with three dots that move, then the words, once Whisper has written them (`transcript.heard`) |
  | works on the answer (`llm.started`) | `thinking`: Aura's bubble with the dots, until her first sentence sounds |
  | says a sentence (`tts.sentence`) | `speaking`: the sentence in her bubble, as the model wrote it and not as Piper is given it; each sentence takes the place of the one before |
  | has finished (`tts.finished`) | `after`: the conversation stays for 8 s (`STAYS_AFTER_AN_ANSWER_S`), or 3 s if nothing was said in answer (a command, a reply that came to nothing), then `rest` |
  | was told to sleep (`sleep.begin`) | `asleep`: black, whatever is heard or said, until `sleep.wake` |
  | counts the seconds to shutting down (`shutdown.tick`) | `shutdown`: the seconds left (`seconds`), and the ring at where it will be when the second that has begun is over (`progress`, 0.9 at ten seconds and nothing at one; the face moves it there at a tenth of the ring a second). What she says meanwhile moves the ring and is not shown. Only `shutdown.called_off` ends it, with the face at rest and "Shutdown cancelled." in her bubble |
  | powers off (`shutdown.execute`) | `off`: black, and nothing comes after it |

  **How far round the ring is while she starts** (`BOOT_MARKS` and the constants beside it, at the top of `face.py`). The boot says when each thing is loaded (`boot.service_up` with `name` "voice", "whisper" or "llm"; the one for the voice was added for this), and each has its mark on the ring:

  | Loaded | The ring is then at | Under her name until then |
  |---|---|---|
  | the voice (Piper) | 0.14 | "Starting" |
  | Whisper | 0.50 | "Getting ready to listen" |
  | the LLM | 0.94 | "Getting ready to answer" |
  | everything (`boot.complete`) | 1, and the face comes up | "Almost ready" |

  Between two marks the ring goes on at the pace of a usual start, once round in 42 s (`BOOT_USUALLY_S`), and stops 0.02 short of a mark until the thing is loaded; what loads sooner than usual takes the ring to its mark at once (the face eases there, a quarter of the ring a second at most). It never goes back, and the marks may come in any order. The marks and the 42 s are from two boots of the Orin Nano with the 1.5B model on 11 December (38.7 and 45.0 s from the app's start: Piper loaded after 5.6 s, Whisper after 19 to 21 s, the LLM after 36 to 42 s). **On another board or with the 7B model the ring will wait at a mark or jump to it; the constants have to be set again from that board's log.** Nothing but `boot.complete` brings the face up: if the boot never says it, the ring waits just short of the end. While she starts nothing is heard, so no conversation is shown and the controls are not there; what she says (the intro line) moves the ring.

  A recorded line (the welcome) moves the ring and shows no words. What Aura says unasked ("Shutdown cancelled.") is in her bubble alone. The 8 and the 3 seconds are guesses. Muting takes the conversation off the face at once, and while the microphone is muted nothing the listener says is shown.
- **`screen.py`** is the only part that uses Qt (PySide6). It shows `Face.qml` on the whole display (`Screen(side=540)` is a window of that size, for a development machine), carries each event from the thread that put it on the bus over to Qt's thread, sets on the face what `face.py` says, and puts taps on the bus: on the mute control `mute.toggled`, which the listener, the LLM client and the speaker hear; anywhere on the face while she is asleep `sleep.wake`; anywhere while the seconds to shutting down are shown `shutdown.abort`. At any other time a tap beside the controls does nothing. It sets `__GL_YIELD=USLEEP` on the board.

Two changes were made for it in the app that runs today. The speaker says which sentence is beginning to sound (`tts.sentence`, with the sentence as written). And the listener says `listening` again, not `waiting`, after a recording it does not answer while the wake window is still running: told `waiting`, a screen shows nothing while the question is being said.

**The bubbles stay on the face whatever is said.** The conversation has the room from under the date to above the controls. What the user said may take 250 pixels of its height, and two lines once Aura has words of her own; her bubble has the rest. Each is as wide as its words up to a limit, then on more lines, then in smaller type (44 down to 30 pixels). Of words that still do not fit, the user's bubble shows the latest after an ellipsis (what was said last is what the user is waiting to see), and Aura's the first before one (a sentence being said is read from its beginning). `tests/ui/` draws five things said, from a word to far too much, against five answers, and holds both bubbles inside the ring and above the controls. **The ring is not where its numbers say**: `Halo` draws it smaller than its `size`, by `size / (size + 128)`, because the blur of its glow takes 64 pixels of room on every side of the ring's picture and the ring is drawn from that picture. On the face its outer edge is 474 pixels from the middle of the screen, not 527, its inner edge at her loudest 448, and the glow is a band at the screen's rim. That is the look the user chose, so it is left so; the tests measure where the ring is in the picture, and the furthest point of a bubble is 447 from the middle.

**What was measured, on the Mac only** (`simulate.py --screen`: the screen in the simulation's process, as it would be in the app's; the 7B model; sixteen questions in three runs):

- The face alone, with a conversation played to it and no models in the process: 60 frames a second and no wait of over 44 ms between two frames.
- With the app in the process, 58 or 59 frames a second through nine of the sixteen questions (the other seven are the fourth point here), and **one wait of 0.13 to 0.36 s each time a sentence begins to sound**, in which nothing is drawn. It begins when Piper has made the sentence and ends when `aplay` has been started, so it is the starting of a program from this process that holds the drawing up. Why is not known (starting one from a process that held 4 GB and no models took 0.01 s and held nothing up), **nor whether the board does the same.** If it does, the ring stops for a moment as each sentence begins.
- While the models loaded, 51 to 55 frames a second, with one or two waits of 0.4 to 0.7 s (in the first run 29 a second and a wait of 1.3 s). With the ring of the start drawn meanwhile, 56 a second and three waits, the longest 0.43 s (one run). The screen the app shows today is drawn four times a second while the models load on the board, with a wait of up to 5 s.
- Twice the face was drawn at 13 to 15 frames a second for a stretch: the last four questions of the first run, and ten seconds of the third, where every frame came 75 ms after the one before. That evenness is not the app holding the drawing up, which gives single long waits. What it was is not shown. Later that day the same Mac made `time.sleep(0.01)` take 0.05 to 0.09 s in a process started the same way, which is a hold of the same length; macOS does that to the timers of processes it counts as in the background, and the Mac was in use for other things both times. Two more questions of the first run came to 51 and 54 a second, and the waits of that run were not kept.
- Whisper took as long with the screen as without it (5.5 to 6.6 s on the Mac's processor).

What is in `aura/screen/` besides, and from where (`aura/screen/THIRD_PARTY.txt` has the versions and licences):

- `LiquidGlass/`: the glass, a Qt Quick shader from `shayann07/liquidglass` (Apache-2.0), unchanged. `GlassSurface { backdrop: ... }` bends and tints whatever item it is given. Its shaders are in git compiled (`.qsb`); after changing one, `tools/ui/setup.sh --shaders` on a development machine.
- `AuraKit/`: `Type` (text in Inter, SIL Open Font License), `Icon` (Lucide's icons, ISC, in any colour) and the pieces the face is made of: `Halo` (the ring, or with `sweep` a part of it), `Mark` (her name: the project's own wordmark, `AuraLogo.png`, which was in `assets/`, in any colour), `ColourField`, `GlassButton` (says `tapped`), `SpeechBubble` and `RoundScreen`. Qt cuts text of several lines at its end only and does not say where, so `SpeechBubble` works out itself which words to leave out (`fit()`), and its `shown` is the text as it shows it. **Nothing of Apple's is in it or may be**: the San Francisco fonts and SF Symbols are licensed for Apple's own platforms. The look can be aimed at; the type and the icons have to be others.
- PySide6 at 6.8.0.2, the newest pip offers the board (later ones need a newer glibc than JetPack 6 has), and only `PySide6-Essentials`: a scene may import QtQuick, its Shapes, Effects and Layouts, and the two folders above (`tests/ui/` holds that). The version is in `setup/requirements-board.txt`; `tools/ui/setup.sh` and the simulation's setup take it from there.

**Not done, and not known:**

- **The app's screen is still `aura/gui`, in PyQt5.** PyQt5 and PySide6 cannot be loaded into one process, so there is no half way: `aura.py` changes over in one step, and what `aura/gui` does besides drawing has to be in the new screen or elsewhere by then. Sleep and the shutdown countdown are (`dialog/conversation.py`, `dialog/shutdown.py`; both screens only draw them and say when they are tapped); starting the Bluetooth server is not. **The user decided on 11 December that the app changes over once the new look has the boot screen, sleep, the shutdown countdown and the settings (Wi-Fi, volume, shut down), not before.**
- **The new screen is the start, the face, sleep and the shutdown countdown.** The files and settings controls do nothing. There is no Wi-Fi page or volume in the new look, and no way to shut down from the screen. The look of the last two is not one the user has seen: black for sleep (the old screen is black too), and the seconds with the ring going for the countdown. **The pages the new screen gets, as the user decided on 11 December: the face with the conversation, the boot screen, files, settings (Wi-Fi, volume, shut down), the shutdown countdown and sleep.** The others of `aura/gui` are not rebuilt and go with it: Alerts, Ledger Balance, Concierge, Topics Center, Education, the colour schemes and the tour.
- **The start has been drawn on the Mac only**, where the models load in 13 s and in another order than on the board (the ring jumped to Whisper's mark and to the LLM's). Whether it is drawn smoothly on the board while the models load there, in the app's process, is not known. The app's boot also plays music and says an intro line, and can hold the enrollment conversation; the new start shows nothing of that conversation, which is switched off.
- **Nothing of it has run on the board inside the app's process**, where the LLM and Whisper use the GPU that draws it. The trial face above was another process. Touch has not been tried: the tests tap with a mouse click.
- **Nobody has seen it on the panel.** The pictures are read back from memory.
- PyQt5 is under the GPL (or Riverbank's commercial licence) and PySide6 under the LGPL. The user decided on 11 December that PySide6 is fine for the device.
- When the LLM fails nothing is said, and the face shows the question for 3 s and goes back to rest; the user is not told why.

**The panel stops showing the picture and does not find it again until its power is taken away and given back.** Seen twice on 10 December, both times after the board's signal to it had been interrupted. After a restart of the board from the Mac (`sudo reboot`, 18:48) it showed a plain blue, in three films made up to 19:41. At 19:48 the signal was switched off for four seconds and on again from the Mac (`xset dpms force off`, then `on`); after that it was black. At 20:46 the panel's USB-C plug was pulled and put back, and the picture was there again. All that time the board was sending the picture: the X server had the panel connected at 1080 by 1080, nothing was unplugged or plugged according to its log, and what was read back from its memory was the watch face. The app went on hearing and answering (a question at 20:40, while the panel was black). Taps cannot bring the picture back: the board is not what went dark. Nothing on the board switches the screen off: the session runs `xset s off -dpms` (`boot/aura_session.sh`), and the app's own sleep, which a tap does end, comes only by voice ("go to sleep", "good night"; `dialog/intents.py`) and was not asked for that day.

The panel's USB-C cable gives it power and carries the touch; it is in one of the board's USB sockets (`usb 1-2.3`, behind the board's own hub). **Not known: whether the panel goes dark with nothing interrupting the signal; whether it shows a picture after every start from power on; and whether a restart always leaves it blue.** One boot filmed earlier that day showed the picture from beginning to end; whether that was a restart or a start from power off was not noted. Nobody has watched the panel through any of these on purpose. Tried from the board, with nobody watching: `sudo uhubctl -l 1-2 -p 3 -a off` (the hub says it can switch each socket's power). The touch went away and was back 0.35 s later, without `-a on`; whether the panel lost its power in between is not known. The board's power meter cannot tell: it read 5.7 W before, during and after, so it does not measure what the USB sockets give. `uhubctl` is not installed by anything.

### Settings Priority

1. `data/app_settings.json` (GUI selections, persisted by `state.py`)
2. Constants at the top of the module that uses them, and the defaults in `core/state.py`

Tunable values are constants at the top of the file that uses them (`aura/llm/engine.py` for the LLM, `aura/speech/whisper_engine.py` for Whisper, `aura/core/config.py` for the rest). **No setting is read from an environment variable.** Environment variables are for API keys only, and the app reads none at present; `tests/aura/test_no_env_settings.py` fails if device code reads one that is not listed there. The systemd units and the boot script export only what the system and libraries need (display, paths, thread counts).

### Audio Pipeline

```
XVF3800 USB mic → ALSA capture (alsa_mic.py, read by listener.py)
  → Wake word (wake_word.py; nothing is recorded until it is heard)
  → Silero VAD (speech detection)
  → Advanced spectral filters (ZCR, flatness, centroid, RMS)
  → WAV bytes → in-process Whisper (faster-whisper, GPU int8)
  → Transcript text → in-process LLM (llama.cpp; 7B on the NX, or 1.5B if chosen at install)
  → Streamed sentence tokens → speaker.py
  → Piper TTS → aplay (ALSA)
```

One thread reads the microphone and does everything up to the transcript, Whisper included. The sound card is asked to keep a second of unread audio (`BUFFER_S` in `aura/speech/alsa_mic.py`), so a busy moment anywhere in the app delays the listener instead of cutting a hole in a question; ALSA's default is an eighth of a second. The log says what the card gave and whenever audio was lost all the same:

```bash
ops/logs.sh unit aura4.service 500 | grep -e alsa_mic -e 'lost audio'
# [alsa_mic] Opened hw:1,0 (2ch, 16000Hz, period=512, keeps 0.99 s of unread audio)
# [listener] The microphone lost audio: the app did not read it in time
```

The second line is expected only right after a transcription that took longer than the card keeps (in the simulation, every one). Anywhere else, something held the app up for over a second. On the Orin Nano the card gave the 0.99 s, and the second line follows every transcription (Whisper takes 1.9 s there). If the microphone stops answering (unplugged, say), the log says `[listener] The microphone cannot be read: ...` once, and the listener keeps trying.

**The loudspeaker** is the sound card named `UACDemoV10`, the puck's; on a board without it, the first USB sound card that plays and is not the microphone (`speaker_card` in `aura/core/config.py`, worked out when the app starts). Cards are named, never numbered: their numbers change from one boot to the next. The log says which card is used (`[speaker] Volume set to 75% (PCM of hw:CARD=...)`).

Speech is brought to one loudness and multiplied by `TTS_GAIN` (4.7), which puts its loud syllables at 1.6 to 2.3 times full scale. `_hold_the_peaks` in `aura/speech/speaker.py` turns those moments down to fit, 5 ms at a time, instead of cutting their tops off, which was heard as distortion. **Nobody has listened to the result**; the numbers say no flat tops and about 1 dB less loudness. The recorded prompts in `assets/` were made with the old cut and still have flat tops in the files.

**Speaking over Aura does not stop her; that is switched off** (`BARGEIN_ENABLED` in `aura/speech/listener.py`). On the Orin Nano she took her own voice for the user's and stopped mid-answer, 2 of 11 answers in one count and at least twice more after (`[listener] BARGE-IN detected` with nobody speaking). An answer is now stopped by nothing but its end; "Stop." reaches her only before she starts.

**The microphone does not take Aura's voice out of what it hears, because the app does not give it her voice.** The XVF3800 cancels the sound that is played through its own USB output (the left channel is its reference), and the app plays to another sound card, the loudspeaker's. Measured on the Orin Nano with the loudspeaker beside the microphone, while a recorded prompt played: channel 0 at -11.5 dB with its loudest samples at full scale; with the same sound played to `plughw:CARD=Array,DEV=0` at the same moment, -63 to -66 dB in three goes. Her voice reached the microphone 18 ms after the reference. Channel 1 is not the raw microphone the old rule took it for: the microphone reports it as `AUDIO_MGR_OP_R MUX_AEC_RESIDUALS[7] 3`, which XMOS's guide describes as "AEC residuals for the specified microphone, or ASR output for the specified beam". It stayed at -9.7 dB with the reference and without, which an echo canceller's residual would not; why is not known, and the microphone's `AEC_AECCONVERGED` read 0 throughout. **Not done: playing every sound to the microphone's output as well** (speech and the recorded prompts in `speech/speaker.py`, the boot music). Until then her voice is in every recording made while she speaks, at full scale, and speaking over her cannot be told from her.

After the wake phrase, whatever Whisper is sure was said is answered, a single word included ("Yes.", "Stop.", "Thank you."). Whisper is given no prompt. What is not passed on (`why_not_answered` and the constants at the top of `aura/speech/listener.py`):

- a sound too short to be a word (`MIN_SPEECH_S`), or a recording the spectral filters call noise; neither reaches Whisper;
- a transcript Whisper itself is unsure of (`WHISPER_MIN_LOG_PROB`, `WHISPER_MAX_NO_SPEECH`);
- "you", which is what this Whisper model writes for a sound that is not a voice (`NOT_SAID_TO_AURA`, with the sounds of hesitation and the video endings Whisper is known to write over music);
- one word over and over (singing).

A recording ends when the speaker has been silent for 0.8 s (`SILENCE_TIMEOUT`). Every answer waits that long, and a longer pause inside a question cuts it in two: only the first part is answered. In the simulation a pause of up to 0.9 s was kept whole and one of a second was not.

**How long the user waits for an answer**, from the end of the question to the answer's first word, with nothing said in between. On the Orin Nano with the 1.5B model, five questions played through the puck's own loudspeaker, no documents on the board: 4.8, 5.2 and 5.3 s when the answer's first sentence was short ("The capital of France is Paris."), 7.6 and 8.3 s when it was long (170 characters). Where it went:

| | Short first sentence | Long first sentence |
|---|---|---|
| Until the listener takes the question for finished (`SILENCE_TIMEOUT`) | 0.9 to 1.0 s | 0.9 to 1.1 s |
| Whisper | 2.0 s | 2.0 to 2.1 s |
| Until the model has finished its first sentence | 0.9 to 1.4 s | 2.8 to 2.9 s |
| Until Piper has made that sentence into sound | 0.9 to 1.2 s | 1.7 to 2.4 s |

The last two grow with the first sentence: the model has to finish it before the speaker gets it, and Piper makes the whole of it before any of it is played. **Not measured: the Orin NX with the 7B model, and a question that brings passages.** Until that is known nothing covers the wait. The recorded phrases that did were removed (`dialog/conversation.py` above); with one, the phrase began about two seconds after the recording ended, and the answer began later than it does now, because it waits its turn behind the phrase (in the one question timed, 1.9 s after its first sentence was ready instead of 0.9 to 1.2 s). The times are in the log:

```bash
ops/run_remote.sh "journalctl -u aura4.service -n 300 --no-pager -o short-precise | grep -e 'Recording ended' -e 'whisper_engine.*s audio' -e 'first sentence' -e 'Saying'"
# 21:41:40.345 [listener] Recording ended: 2.7s, 100 frames
# 21:41:42.377 [whisper_engine] 'What is the capital of France?' (1.88s, 3.2s audio, conf=-0.25, nsp=0.01)
# 21:41:43.230 [llm_client] first sentence to TTS (31 chars)
# 21:41:44.144 [speaker] Saying 2.8 s, made in 0.90 s, begun 0.91 s after it was asked for: "The capital of France is Paris."
```

The question ended 0.9 to 1.1 s before `Recording ended`. The first word sounds when the first `Saying` line is written, which is when `aplay` is started: here 21:41:44.1, which is 4.8 s after the question ended. The first three lines are the board's. The fourth is how the speaker writes it since it was rewritten ("Speech out" below), filled in with what the board's log gave for that sentence in the old form (`Direct PCM: 3859ms total, 2695ms audio, first=903ms`, written at 21:41:47.100); **the board has not run the new speaker.**

A rejection leaves the 8 seconds after the wake phrase running, so a door closing before the question does not cost the question. Every rejection is in the log with its reason and the text (`[listener] Rejected (...)`). These rules were set in the simulation, with synthetic voices and sounds; another voice in the room (a television) is answered like the user's. They have to be checked against the board's log once there is a real microphone.

### Speech out

`aura/speech/speaker.py` has two threads. One makes the sound of each sentence, in the order they were asked for; the other plays the sounds, one `aplay` for each. So the next sentence is made while the one before it is played. Before, one thread did both, a sentence was made only when the one before had been played to its end, and every sentence was followed by a silence as long as Piper took over the next.

Measured on the Mac with the simulation's loudspeaker, on 12 answers of two to four sentences from the household set, with Piper held to the speed the Orin Nano makes speech at (0.33 s for a second of speech):

| | Before | Now |
|---|---|---|
| Silence between two sentences | 1.35 to 3.59 s, 1.96 s in the middle | 0.61 to 0.71 s, 0.63 s in the middle |
| The 12 answers, 145 s of speech | 188 s | 163 s |
| `tts.started` and `tts.finished` | twice each for every sentence | once each for an answer |
| From a first sentence being asked for to its first sound | 1.5 s in the middle | the same |

What is left between two sentences is the pause the first ends with (0.35 s after a full stop, `_PAUSE_AFTER`), 0.15 s of silence so that the sound card has played the last syllable before `aplay` closes it (`END_SILENCE_S`), the quiet at the ends of what Piper makes, and `aplay` starting. That last took 0.06 s with the stand-in on its own, and 0.2 to 0.3 s in the simulation, where the stand-in (a Python program) starts while the model is still writing; **how long the board's `aplay` and sound card take is not known**, and it is paid between every two sentences. The first sentence comes no sooner than it did: Piper makes the whole of it before any of it is played. Playing it piece by piece as Piper makes it would bring the first word sooner and is not done, because a sentence's loudness is set from the whole of it.

**Piper is given a sentence whole, and a pause is silence.** Until 11 December a sentence was cut at every comma and each piece was made on its own, so the voice began again at each comma. And every pause, after each piece and at the end of the sentence, was filled with noise, which at the loudness speech is given lay 35 dB under the speech (measured in what the speaker makes of three sentences, on the Mac): a hiss after every phrase, which the user heard on the puck as static after she had spoken. The pauses inside a sentence are now the voice's own, and the sentence ends with silence. Its loudness is set from the speech alone; with the silence counted in, "Yes." would be made louder than a long sentence. What still has the hiss in it: the recorded prompts in `assets/` and the lines in `data/voicelines/`, which were made the old way. **The voice is run slower and less steadily than it was trained** (`PIPER_LENGTH_SCALE` 1.2, `PIPER_NOISE_SCALE` 0.85 and `PIPER_NOISE_W` 0.9 in `core/config.py`; the voice's own file says 1, 0.667 and 0.8). A sentence of 6.5 s at the voice's own settings lasts 7.6 s at the app's. Which of the two sounds better is for a listener to say, and has not been said. The Orin Nano has run this speaker since 11 December; whether the static is gone there has not been said either.

**Another voice model, Pocket TTS, is fast enough on the board when Kyutai's own program runs it, and not when its Python package does.** The user heard Olga's voice copied by it beside the Piper voice and called it significantly better. Pocket TTS (Kyutai, 100 million parameters, on the CPU, 24 kHz) gives its sound in pieces of 80 ms as it makes them, and can copy a voice from a recording. On the Orin Nano on 11 December, with the app running beside it, over four sentences of 2 to 12 s:

| | For each second of speech | First sound ready after | Memory, in a process of its own |
|---|---|---|---|
| Piper, with the speaker's processing | 0.17 to 0.18 s | 0.5 to 2.1 s (the whole sentence) | 386 MB |
| Pocket TTS 4.0.1, PyTorch 2.14.1 on the CPU | 2.5 to 2.7 s | 0.6 to 0.7 s | 1.2 GB |
| the same, the model in 8-bit numbers, four threads | 1.5 s (one sentence) | 0.45 s | not measured |
| Kyutai's `pocket-tts` program 3.3.0 (Rust, no Python), as a server, 32-bit | 0.39 to 0.42 s | 0.13 to 0.19 s | 524 MB |
| the same, 8-bit (`--quantize`) | 0.29 to 0.34 s | 0.14 to 0.35 s | 402 MB |

With the Python package the first sound comes soon and the rest comes slower than it is played; more threads changed nothing with the 32-bit model. Kyutai's program is the file `pocket-tts-3.3.0-aarch64-unknown-linux-gnu.tar.gz` of the project's release v4.0.1 (8 MB, its checksum compared with the release's list). Started as `pocket-tts serve --default-voice <Olga's voice file> --quantize`, it keeps the model loaded and answers `POST /tts` on localhost with the sound as it is made, and every sentence stayed ahead of a loudspeaker that begins with the first sound. So the first sound of a sentence would come 0.3 to 1.9 s sooner than Piper's, which makes the whole sentence first. What it has left over, in 8-bit, with other programs keeping more of the board's six cores busy (the app at rest takes 1.7 of them): with two more busy, 0.52 to 0.56 s for a second of speech; with four more, 0.72 to 0.87 s, and the longest sentence fell 0.07 s behind the loudspeaker once. The board's processor ran at 1.34 GHz, the most the 25 W power mode allows. **Not tried: the app using it (see below), an answer being worked out by the LLM at the same moment, the GPU, another power mode, and the smaller English models the program also has** (`--language english_18m_2026-10`). The trial is in `~/tts-trial` on the board (1 GB, outside the repo and the app's environment); `tts-trial/play.sh 0` plays a sentence on the puck's loudspeaker as Piper says it and then as Pocket TTS does, at one loudness (`play.sh 0 pocket_rs_olga_a_q8` for what the program made on the board in 8-bit, `pocket_rs_olga_a_f32` in 32-bit, `pocket_olga_a` for what the Python package made on the Mac).

**Pocket TTS copies Olga's voice from a few seconds of her recordings, and gets numbers wrong.** Made on the Mac, with the model Kyutai gives only to a Hugging Face account that has accepted its terms (the user's), from three references of 13, 24 and 32 seconds, each several of her clips joined. Nobody's ears are in what follows; the user has the files and has not yet said how they sound.

- **Whose voice it is**, by the speaker embedding the app's enrollment uses (resemblyzer; 1 is the same voice), against 200 of her recordings: 100 others of her recordings 0.86, the three copies 0.85 to 0.86, the Piper voice 0.77, Pocket TTS's own voice Alba 0.58, Kokoro's Heart 0.66. The measure hears the sound of a recording as well as the speaker, so it says the copies are hers, not how good they are.
- **The words**, written down again by Whisper: "180 pounds" came out as "80 pounds" in all three copies and in two more sentences, and right when written "one hundred and eighty pounds". "4471902" lost a digit and "020 7946 0143" lost one. Pocket TTS's own voice read "180" right and got "2749" and "$1,250.75" wrong. Piper, given the same sentences through `spoken()`, read every number right. Kyutai's program on the board gets the same numbers wrong, in 32-bit and in 8-bit. Written in words, or digit by digit with spaces between ("4 4 7 1 9 0 2", which is how `spoken()` already writes telephone numbers and codes), every one came out right: "one hundred and eighty", "two seven four nine", "one thousand two hundred and fifty dollars and seventy-five cents", "the fourteenth of March twenty twenty-seven". So Pocket TTS needs quantities, amounts and years written out in words before it is given them, which `spoken()` does not do yet.
- **What the program made on the board** is hers by the same measure, 0.80 to 0.84 in 32-bit and 0.81 to 0.84 in 8-bit, and Whisper wrote down the four sentences as they were given but for the 180 pounds. Whether 8-bit sounds worse than 32-bit is for a listener to say.

**The app does not use Pocket TTS; its voice is still Piper.** What using it would take: the speaker starting the program and asking it for each sentence, and playing the sound as it arrives (the loudness of a sentence is now set from the whole of it, which cannot be done to sound that is already playing); numbers in words; the program, the model's file and Olga's voice file on the install lists (the board fetched the model from `kyutai/pocket-tts-without-voice-cloning` on Hugging Face, which asks for no account, and a voice file made elsewhere works with it; copying a voice from a recording is what needs the account, and is done once, on a developer's machine); the licences (the model is CC BY 4.0, which asks for Kyutai to be named, and its terms forbid copying a voice without the speaker's consent); and the simulation, which can run the same program's macOS build.

**Olga's recordings are 60 sentences.** `wavs/` (on a developer's machine only; git and the deploy leave it out, with its list `train.txt`) has 1,500 clips, 50 minutes, 22 kHz: 60 different sentences of 2 to 9 words, each said about 25 times ("Translate this sentence into French" 43 times); 250 of the clips have "Please," in front. If the Piper voice was trained on these, it has never heard a sentence as long as the ones it is given to say; whether it was is not written down anywhere in the repo.

**Whether Aura is speaking** is one thing now: something has been asked for and has not been played to its end. `speaker.is_playing()`, `state.playing` and the two events all say that. `tts.started` goes on the bus when a sentence is asked for and nothing else is waiting, before Piper begins, so the listener has stopped listening before the first sound; `tts.finished` when the last sound has ended, or when she is stopped. `tts.sentence` goes on the bus as the sound of each sentence begins, with the sentence as the model wrote it (not as Piper is given it), for the new screen to show. An answer whose next sentence is asked for before the one before has ended is one `tts.started` and one `tts.finished`. Before, the listener was told she had finished after every sentence. `core/state.py` used to put `tts.finished` on the bus by itself once she had been speaking for 15 seconds, which is shorter than many answers; that is gone. What it was there for is done where it can be known: an `aplay` that is still running 5 s after its sound should have ended is killed (`APLAY_PATIENCE_S`), with a line in the log, so a sound card that has stopped taking sound does not leave her speaking and the listener deaf.

**Stopping her** (`Speaker.interrupt()`: the mute button, a new question or "Stop." that arrives while she speaks, and the `bargein` event if it is switched on again) ends the sound, drops everything asked for until then, and leaves her ready for what is asked next. Measured by muting four seconds into an answer, six times each: before, the sentence went on for 0.8, 1.1 and 4.6 s in three of the six; now for 0.10 to 0.11 s in all six. A word or two that reaches the conversation while she speaks ("yeah", "ok") is not taken for a question and she goes on, with the sentence and with the rest of the reply; before, it cancelled the rest of the reply and she finished the sentence she was on.

**What Piper is given** is the sentence with words in place of what Piper reads wrongly (`spoken()`, with the rules above it). Each row was read from the sounds Piper makes of the text (`PiperVoice.phonemize`), which is exact, and not by ear:

| Written | Piper said | Piper is given |
|---|---|---|
| "Turn right." (also "okay", "all right" at the end) | "Turn." The old speaker took the last word for a filler and removed it | the sentence as written |
| "Dr. Patel", "Ms. Arden" | "Doctor." and "Patel" as two sentences; "em ess Arden" | "Doctor Patel", "Miz Arden" (and Mister, Missus, Professor) |
| "8 a.m. and" | "eight a", a pause, "m and" | "8 am and" |
| "020 7946 0143" | "zero twenty, seven thousand nine hundred forty-six, zero one four three" | every digit, with a pause between the groups |
| "HL-20-883154" | "H L twenty dash eight hundred eighty-three thousand one hundred fifty-four" | "H L", then every digit |
| "$1,250.75", "£84.50" | "dollar one thousand two hundred fifty point seven five" | "1,250 dollars and 75 cents", "84 pounds and 50 pence" |
| "5:00 pm", "9:00", "7:05" | "five zero zero pm", "seven zero five" | "5 pm", "9 o'clock", "7 oh 5" |

A number is said digit by digit when it has seven digits or more and no comma or point (a telephone or account number), or when it follows capital letters and has three or more (a policy or membership number; not "M25" or "Q4-2025"). 38 of the 227 answers of the household set are given to Piper differently than before, most of them for a telephone number or a time on the hour.

The household answers were also spoken by the new speaker and written down again by Whisper: of 217 facts in 211 answers, 195 were heard. The 22 that were not are 17 names Whisper spells another way ("Reyes" as "Rays"), "grey" written "gray" twice, two answers about the clock, and the membership number, before the rule for codes. **That shows nothing was lost; it does not show that the numbers are easier to follow.** On the 38 changed answers Whisper wrote down 22 of the 25 long numbers from the old speech and 24 from the new, which is no difference: it knows what a telephone number looks like.

What is not done, or not known:

- **Nobody has listened to any of it, and none of it has run on a board.** The pauses between the groups of a number, "Miz", and "7 oh 5" are choices made from the phonemes.
- A code of four to six digits without letters ("The alarm code is 2749") is said as a quantity, "two thousand seven hundred forty-nine". It cannot be told from a year or an amount.
- A date written with slashes is read with "slash", and "$3.5 million", "No. 7" and "St." are given to Piper as written.
- When the LLM fails (`llm.error`, with `[llm_client] Generation error` in the log), nothing is said, and nothing listens to that event: the user hears no answer and is not told why.
- The recorded prompts in `assets/` are played as they are, each by its own `aplay`.

In the log:

```bash
ops/logs.sh unit aura4.service 300 | grep '\[speaker\]'
# [speaker] Saying 2.8 s, made in 0.90 s, begun 0.91 s after it was asked for: "The capital of France is Paris."
# [speaker] Cannot say 'The boiler is in the kitchen.': ...        the voice failed on a sentence; the rest of the answer is said
# [speaker] aplay failed (exit 1): ...                            with what aplay wrote about it
# [speaker] aplay was still running 5 s after the sound should have ended; killed
# [speaker] Dropped degenerate output: 'GGGGGGGGGGGG'
```

A sentence that is `made in` longer than the one before it lasts is one the user waits for in silence.

### Wake word

The app listens for one phrase with one model, `models/hey_jarvis.onnx`: LiveKit WakeWord's ready-made "Hey Jarvis" (Apache-2.0), standing in until a model for Aura's own phrase is trained. `aura/speech/wake_word.py` runs it with onnxruntime on the CPU; LiveKit's own Python package needs Python 3.11 and is not used. Nothing is fetched when the app runs. The install script downloads the file from one LiveKit release and checks its checksum; if the file is missing, the listener says so in the log and stops, and `--check` reports it.

After the phrase, the next thing said within 8 seconds is recorded and answered, whatever it is; the transcript is not searched for wake words. A question said in one breath with the phrase ("Hey Jarvis, what time is it") is recorded whole: the model reports the phrase up to a quarter second after it ends, so the recording may reach that far back before the report (`WAKE_LEAD_FRAMES` in `aura/speech/listener.py`), and no further. For that the listener keeps the last quarter second of sound in memory while it waits for the phrase; it is overwritten as it goes and is never transcribed or saved unless the phrase follows. The quarter second fits the "Hey Jarvis" model on synthetic voices and has to be checked again with real voices and with a new model: too short and the first word of a question loses its start, too long and the end of the phrase is transcribed with the question. Each question needs the phrase again. `wake_word_enabled: false` in `data/app_settings.json` switches the wake word off, and everything said is then answered.

`MODEL_FILE` and `THRESHOLD` are at the top of `aura/speech/wake_word.py`. The threshold is 0.5, the value the model was tuned for. **It has not been set for the XVF3800, and cannot be without audio from it**: the same words score differently at different levels (on synthetic voices the median score was 0.83 for quiet audio and 0.44 at full scale), and the level the app sees depends on the microphone's automatic gain and on `MIC_GAIN`. The app logs what is needed to set it on the device: every wake with its score and level, and every near miss (a score from 0.2 up that stayed under the threshold):

```bash
ops/logs.sh unit aura4.service 500 | grep wake_word
# [wake_word] Heard the wake phrase (score 0.80, level 0.70)
# [wake_word] Close to the wake phrase, under the threshold (score 0.39, level 0.40)
```

To set it: say the phrase twenty times from where the puck will be used and note the scores; then leave a television or a conversation running for an hour without saying it and note the highest scores. The threshold belongs between the two groups. `jetson-setup` has the steps.

To change the phrase, train a model with LiveKit's tool (`livekit-wakeword`, on a machine with a CUDA GPU or an Apple-silicon Mac; training needs a LiveKit Cloud account, running the model does not). With the account's `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` in the environment, in a folder outside this repository:

```bash
python3.13 -m venv venv && venv/bin/pip install "livekit-wakeword[train]==2.1.4"
venv/bin/livekit-wakeword setup --wakeword "hey aura" --eval     # makes the training and test speech with LiveKit's voices
venv/bin/livekit-wakeword train --wakeword "hey aura" --out .    # writes the .onnx file
venv/bin/livekit-wakeword eval  --wakeword "hey aura"            # scores the model on the test speech
```

Then put the `.onnx` file where the install script can fetch it and set `MODEL_FILE` in the app and `WAKE_WORD_MODEL_FILE`, `_URL` and `_SHA256` in `setup/install_board.sh`.

### File-transfer / RAG ingest pipeline

```
Mac AuraConnect app
  → BLE GATT (write-with-response, MTU-capped 180 B chunks, SHA256 verify)
  → device/ble_server.py on the puck (on-demand from watchface)
  → data/input/<file>
  → aura-ingest.service (rag/ingest.py: reads the file, cuts it into passages, embeds them on the CPU)
  → data/embeddings/index.npz
  → the app's search reads the index again; the passages go to the LLM with the next question
```

The second way in is the upload page: a browser on the same network opens `https://<puck>:8080`, gives the device's password (any user name) and drops files. It takes the file types the ingest reads, up to 100 MB each, and each file appears in `data/input/` only once it is complete. Under the drop area the page lists every document on the device and what became of it: "being read...", "ready", or "cannot be read" with the reason ("there is no text in it", "it is damaged, or is not a .docx file"). It asks the device again every two seconds while a document is being read. The ingest is another process, so the page reads what became of a file from the index (`rag.index.listing`, which `aura.py` hands to the page). The page has been opened in a browser on the Mac against the real ingest; **it has not been opened on a phone**, and nothing on it removes a document. At the bottom of the page is a field for the user's name ("Who the user is" under "LLM and RAG"); the log says that the name was set, not the name. The password is made the first time the app starts and kept in `data/upload_password.txt` on the board (readable by the app's account only, never in git, never in the log):

```bash
ops/run_remote.sh 'cat data/upload_password.txt'    # read it; to choose your own, write it to that file and restart aura4.service
```

The page is HTTPS only, so the password and the files are encrypted on the network; `http://` gets no answer. Each device makes its own certificate the first time the app starts (`data/upload_cert.pem`, key in `data/upload_key.pem`, on the board only). No authority signed it, so every browser shows a warning on the first visit and the user has to choose to continue. The encryption works either way; what the warning means is that the browser cannot tell this puck from another machine answering at the same address. To check, compare the certificate's SHA-256 fingerprint in the browser's certificate details with the one the app logs:

```bash
ops/logs.sh unit aura4.service 200 | grep fingerprint
```

Deleting the two files and restarting `aura4.service` makes a new certificate (and a new warning in every browser).

## Configuration Files

- `.env` — for API keys only. The app reads none at present and nothing loads the file, so it is not needed.
- `data/app_settings.json` — Runtime settings (TTS engine, wake word on/off, the user's name)
- `data/upload_password.txt` — The upload page's password, on the board only
- `data/upload_cert.pem`, `data/upload_key.pem` — The upload page's certificate and private key, on the board only

## Key Conventions

- **RAG**: one mode. The embedding model runs on the CPU inside the process that uses it (the app to search, the ingest to index), and the search is one numpy matrix product. No search library and no RAG service.
- **Whisper model**: `MODEL_NAME` at the top of `aura/speech/whisper_engine.py`. **The model is fixed** (`distil-whisper/distil-large-v3.5-ct2`): the user chose it as the one that hears best in his experience, and it is not to be swapped for a smaller one to save time, though it is the largest part of the wait for an answer (about 2 s of 4.4 s on the Orin Nano). What may still be tried is how the same model is run.
- **No containers**: Everything runs natively on Jetson via Python virtualenv. No Docker anywhere.
