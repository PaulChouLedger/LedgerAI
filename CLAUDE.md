# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What This Project Is

**LedgerAI / Aura** is a voice-first conversational AI assistant designed for NVIDIA Jetson hardware. The system uses a Seeed XVF3800 4-mic array for far-field capture, runs inference locally on GPU, and shows a watch face on a round touch panel, drawn by the GPU with Qt Quick (PySide6). Everything runs on-device natively — no cloud, no containers.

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
- `aura4.service` — runs `boot/start_aura.sh` → `aura.py` (Whisper + LLM in-process; the app starts the voice's program beside itself, see "Speech out")
- `aura-ingest.service` — runs `aura/rag/ingest.py`, which keeps the index of the user's documents in step with `data/input/`, whether or not `aura.py` is running

A third unit, `xvf3800-tuning.service`, runs once at each boot before `aura4.service` and exits: `boot/tune_xvf3800.py` sends the XVF3800 its settings (automatic gain control, echo cancellation, LEDs off), which the microphone forgets when it loses power. It uses Seeed's `xvf_host` tool in `/opt/xvf_host` and runs as the app's account, not root.

A fourth, `aura-clocks.service`, also runs once at each boot and exits: as root it runs NVIDIA's `jetson_clocks`, which holds every processor core and the GPU at the highest frequency the board's power mode allows instead of letting them fall back while the app is at rest ("New board" has what that gains and costs). `sudo systemctl stop aura-clocks` lets them fall back again until the next boot. **It is on the Orin NX only so far**: the Orin Nano gets it when `--stage units` is run there.

**What is on the screen from power on.** The install script has the board log the app's account in without a password, into a session of its own instead of the Ubuntu desktop: `/usr/share/xsessions/aura.desktop` runs `boot/aura_session.sh`, which paints the screen black and starts Openbox (`boot/openbox.xml`: no window frames, no keys, no menus) and nothing else. `aura4.service` then puts the app's window on that screen. The script also adds `quiet loglevel=0 systemd.show_status=false vt.global_cursor_default=0` to the kernel's command line in `/boot/extlinux/extlinux.conf`, so the kernel and systemd write nothing on the screen, and moves aside the `~/.xsessionrc` with which NVIDIA paints its logo at login. **The NVIDIA logo at power on is still there**: the board's UEFI firmware draws it, and removing it means building and flashing that firmware. From the kernel's start the app's process starts after 20 s and the boot screen ends after 64 s (Orin Nano Super, 1.5B model). What is on the screen in the first 20 s has not been looked at by anyone since these changes; the checks only show the settings are in place.

## Checks and Jetson Operations

Run the local checks before committing or deploying. They need no Jetson:

```bash
ops/check.sh
```

The `ops/` scripts and the install script have their own tests (`tests/ops/`, `tests/setup/`), which run against a stand-in for the board. `tests/aura/` holds tests of the app. Most read its source without importing it (the app needs the Jetson audio stack); the upload page, the wake word, the Whisper engine, the listener's loop and the speaker are run for real: the upload page over HTTPS with certificates made by the `openssl` program, the others with numpy and stand-ins for the models and the microphone, and the speaker with the simulation's loudspeaker (`tools/simulate/bin/aplay`), which takes as long over a sound as the sound lasts and keeps what it played and when. The reading of documents and the index (`aura/rag/`) run for real too, on files of every type the device takes (the tests make the PDF, Word and Excel ones with the libraries that read them) and with a stand-in for the embedding model. A scanned PDF is read by Tesseract, which needs its data file, `models/tessdata/eng.traineddata` (`tools/simulate/setup.sh` downloads it); on a machine without the file the tests that read scans are skipped, and the others stand in for Tesseract. `tests/simulate/` tests the simulation (below). `tests/ui/` draws the watch face (`aura/screen/`) in every state with the GPU of the machine the tests run on, and runs the screen with the app's events and a tap; those need the environment `tools/ui/setup.sh` makes and are skipped without it ("The screen"). Run them after changing anything in `ops/`, `setup/`, `aura/` or `tools/simulate/`:

```bash
python3 -m venv .venv && .venv/bin/pip install pytest numpy "pymupdf==1.28.2" python-docx openpyxl   # once per machine
.venv/bin/python -m pytest       # runs tests/ops, tests/aura, tests/setup, tests/simulate and tests/ui (see pytest.ini)
```

Three tests of the simulation's loudspeaker (`tests/simulate/`, "takes as long as it lasts" and "a silence between two sounds") time a sound to 0.15 s, and several of the speaker (`tests/aura/test_speaker.py`: "the next sentence is made while the one before is played", "a sentence begins to sound while the rest of it is still being made", "a sentence whose sound comes in lumps", "the screen is told how loud the sound is", "the log has what is needed to time a sentence", "a voice that keeps ahead of the loudspeaker") time sounds with that loudspeaker. They fail while the Mac holds back the timers of the process: on 11 December they failed for ten minutes, with nothing changed in what they test, while `time.sleep(0.01)` took 0.06 to 0.09 s, and passed again when it took 0.05 s or less. Later that day they failed again for longer, in a copy of the last commit as well as in the checkout: three to six of the speaker's, a different few from one run to the next, while `time.sleep(0.01)` took 0.045 to 0.073 s.

PyMuPDF is named at the version the board's Python gets. On a newer Python, pip would pick a newer PyMuPDF that brings a dozen packages the tests have no use for.

gstack's `/build-check` runs the check through this declaration:

gstack:verify: ops/check.sh

It also runs the tests for changed files. That needs a gstack policy file, which is kept outside the repo at `~/.gstack/projects/PaulChouLedger-LedgerAI/pregate.json` on each developer's machine: runner `.venv/bin/python -m pytest {files}`, and `ops/**` mapped to `tests/ops/test_ops_scripts.py`.

The Jetson is controlled from the Mac over SSH with the scripts in `ops/` (`status.sh`, `deploy.sh`, `logs.sh`, `run_remote.sh`; settings in `ops/jetson.conf`). There are two boards: `ops/jetson.conf` is the Orin Nano Super (the `jetson` entry of `~/.ssh/config`), and `ops/jetson-nx.conf` the Orin NX 16 GB (`jetson-nx`), which a script is pointed at by name: `OPS_CONF=ops/jetson-nx.conf ops/status.sh`. The step-by-step workflows are the project skills in `.cursor/skills/`: `jetson-setup`, `jetson-status`, `jetson-deploy` and `bug-loop`.

### Simulation

`tools/simulate/` runs the app's voice pipeline on a development machine with the real models, and reports what each stage did with each question and how long it took. Use it to try a change before there is a board, and to compare before and after.

```bash
tools/simulate/setup.sh /path/to/python3.10                    # once: environment in .venv-sim, the models in models/ (about 6 GB)
.venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example
.venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example --ask "Who is the electrician?"
.venv-sim/bin/python tools/simulate/simulate.py tools/simulate/hearing    # what is heard, and what is not answered
.venv-sim/bin/python tools/simulate/ask.py tools/simulate/household       # 227 questions about 20 documents, asked in text (thirteen minutes)
.venv-sim/bin/python tools/simulate/ask.py tools/simulate/household --search   # the search alone (seconds)
.venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example --screen # with the screen in a window ("The screen")
```

A scenario is a folder with `documents/` (files as a user would upload them) and `questions.json` (each question, the facts its answer must contain, and the file a passage must come from). Three are spoken: `example` asks about its documents, `commands` tells her to sleep and to shut down (below), and `hearing` says things the ways people say them (a question in one breath with the wake phrase, single words, a long question, a question with a pause in it, a question without the phrase, a hum and music after the phrase) and checks the transcript of each, or that nothing was answered. The simulation indexes the documents with the app's ingest, loads the models as the boot does, starts the app's listener, conversation, LLM client and speaker, and says each question to the microphone, wake phrase first. Per question it reports the wake word, the recording, the transcript (how long Whisper took, and how long after the question's last word it was begun), the passages found, the answer and the speech (how long the words last, and the longest silence from one sentence to the next), with a timeline, and checks the answer. It exits 1 if a question was not answered as expected. Everything is kept in `scratch/simulate/<time>/`: `report.json`, `app.log` (what the app printed, with times) and the audio of each question, recording and answer.

- **Real:** every model (wake word, speech detector, Whisper, embedding model, LLM, the voice) and all the app's code from reading the microphone to running `aplay`. The voice's program is Kyutai's build for the Mac of the version the board has, in `models/pocket-tts/`. `setup.sh` reads the engine versions, model names, addresses and checksums from `setup/install_board.sh` and the other packages from `setup/requirements-board.txt`, so the simulation runs what the board runs.
- **Stood in for:** the microphone (`room.py`, in place of the `alsaaudio` module), the loudspeaker and its volume control (`bin/aplay` and `bin/amixer`, first on PATH; each level the volume was set to is kept in `played/volume.txt`), and the user's voice (`user.py`: macOS `say`, voice Daniel, the one the stand-in "Hey Jarvis" model hears reliably). No boot sequence (the simulation loads the models itself, and says on the bus what the boot says as each is loaded and when all are, `boot.service_up` and `boot.complete`), and no screen unless `--screen` is given: then the screen (`aura/screen/`) is in a window, in the simulation's process as it is in the app's, the report says how smoothly it was drawn, and pictures of it are kept: two of its start (`0_screen_1_starting.png`, `0_screen_2_started.png`) one at each step of each question (`N_screen_1_listening.png`, `_2_thinking`, `_3_speaking`, `_4_after`), and one of each thing a command does to it (`_5_asleep`, `_6_woken`, `_7_shutting_down`, `_8_called_off`, `_9_off`). Whisper runs on the CPU. The app's data folder is a new one in the output folder; the repo's `data/` is not touched.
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

- the settings at the top of `setup/install_board.sh`: apt packages; the packages that must not come from PyPI, at fixed versions (`llama-cpp-python`, `onnxruntime-gpu` and `ctranslate2` from NVIDIA's Jetson index because PyPI's builds are CPU-only; `torch` as the CPU build from PyTorch's index because the app uses it on the CPU only); Whisper's GPU library `libctranslate2.so`, which the Jetson `ctranslate2` package needs and does not contain; the model names, and the address and checksum of the LLM file, of the wake word model and of Tesseract's data for English (`models/tessdata/eng.traineddata`, which a scanned PDF is read with); and the voice (`VOICE_...`): Kyutai's program from one release, the model and its tokenizer, each with its address and checksum, which go in `models/pocket-tts/`;
- `setup/requirements-board.txt`: everything that comes from PyPI;
- `setup/check_board_env.py`: every third-party module the device code imports, checked after the install and by `--check`.

**A new third-party import in `aura/` has to be added to `check_board_env.py` and to one of the install lists.** PySide6 (`PySide6-Essentials`, for `aura/screen/`) is on them since 11 December: on a board installed before, `--check` says `MISSING  import PySide6.QtQuick` until `--stage python` has been run there. **The app needs it since the same day** ("The screen"): the Orin Nano got it with `--stage python`, which asks for no password, and the Orin NX had it. The unit files in `setup/units/` are templates (`*.service.in`); the script fills in the account and folders and installs them. The script has been run on two boards: an Orin Nano Super 8 GB with the 1.5B model, and on 11 December an Orin NX 16 GB with the 7B.

**Every processor core has to be switched on, and a new Orin NX has four of its eight off.** It starts in its 15 W power mode, which switches the second four off. NVIDIA's onnxruntime, which the wake word runs on, then damages the memory of the process that imports it: on the Orin NX the first install failed at the python stage with nothing missing, because the environment check ended with `free(): invalid next size`. A Python that did nothing but `import onnxruntime` ended so every time with two, three or four cores off, whichever they were, and not with one off or none (three goes each). The app imports it too; what it would have done to the app was not looked at. The install script and `--check` now refuse a board with a core off and say so. The modes are in `/etc/nvpmodel.conf`, and a mode is chosen once, by hand, with `sudo nvpmodel -m NUMBER` (it asks to restart the board); nothing in the repo sets it.

**The Orin NX is in MAXN, the most it has as it was flashed; the 40 W mode the user asked for is not there.** Its modes are MAXN (0), 10 W, 15 W and 25 W. MAXN has all eight cores at up to 1.98 GHz and the GPU at up to 918 MHz; the 25 W mode holds the GPU to 408 MHz. The 40 W mode (the GPU at up to 1173 MHz) and MAXN_SUPER are in `/etc/nvpmodel/nvpmodel_p3767_0000_super.conf`, which NVIDIA's start-up script takes only on a board flashed with the Super configuration: this one says it is `p3768-0000+p3767-0000`, without `-super`, and its GPU offers no frequency over 918 MHz. **Getting the 40 W mode means flashing the board again as "Super"** (from a Linux PC over USB, which wipes it).

**Giving `nvpmodel` the Super file changes the mode's name and nothing else.** `sudo nvpmodel -f /etc/nvpmodel/nvpmodel_p3767_0000_super.conf -m 0` was run on the Orin NX on 11 December, as the user said to; `nvpmodel -q` then says `MAXN_SUPER`. MAXN in the one file and MAXN_SUPER in the other are the same, line for line but the name: both take every limit away, and what is then the most comes from what the board was flashed with. The GPU still offered 918 MHz at the most, and the app's Whisper took 1.71 s for a recording where it had taken 1.69 s. After a restart the board is in MAXN again by name.

**`jetson_clocks` makes Whisper 0.07 s faster and the LLM 6 % faster, and costs 1.6 W at rest.** It holds every core at 1.98 GHz and the GPU at 918 MHz instead of letting them fall back when idle (the GPU to 306 MHz). Measured on the Orin NX outside the app, with the app at rest, eight goes each: the app's Whisper took 1.62 s for a recording of 1.2 s with it and 1.69 s without (every go within 0.03 s of that), and the voice 0.19 s for a second of speech against 0.20 s. The LLM was timed the same way, with the app stopped, two questions five times each at temperature 0: its first token came 0.15 s after the question with it and 0.22 s without, it wrote 10.3 tokens a second against 9.7, and the six tokens of "The largest planet is Jupiter." were done after 0.72 s against 0.89 s. **So the 7B model writes about ten tokens a second on the Orin NX, and a first sentence of thirty tokens takes three seconds**, a quarter of a second less with `jetson_clocks` (worked out from those rates). The board drew 9.0 W at rest with it and 7.4 W without. The setting lasts until the board restarts. **The user decided on 11 December that every board has it from every boot**, so the install script installs `aura-clocks.service`, which runs it after NVIDIA's unit has put the board in its power mode. On the Orin NX, after a restart, the unit had run 11 s after the kernel's start, six seconds before the app's; the cores were held at 1.98 GHz and the GPU at 918 MHz, the board drew 8.8 W at rest, and the boot was complete 26 s after the app's start. Stopping the unit put the clocks back (the GPU's least to 306 MHz) and starting it held them again. **On the Orin Nano it is not installed yet, and nothing has been measured there.** Whisper takes 1.6 to 1.7 s whatever the clocks, and 1.9 s inside the app on the Orin Nano; where the time goes is under "Audio Pipeline" ("Whisper takes the same time for every recording").

What the Orin NX did on 11 December, in MAXN with the 7B model and the puck's microphone and loudspeaker (`UACDemoV10`). The first start was with no display connected; the panel (Waveshare, 1080 by 1080, with touch) was connected after it:

- The install's second run, the one that finished, took 23 minutes: 20 for the LLM's file over Wi-Fi, 3 for everything else (the packages and the Python environment were there from the first run, which had taken under five). `--check` then had every line `ok`. It was run without a terminal: the account's password was given to sudo by a helper for that one run.
- The boot was complete 29 s after the unit's start (`[boot] Complete (25.0s)`) and the microphone open 3 s later; Whisper loaded in 3.9 s and the LLM in 5.3 s. One start, after a restart of the board.
- **The 7B model fits beside Whisper with every layer on the GPU**: the app's process held 7.9 GB, the voice's program 0.47 GB, and 6.6 GB of the board's 15.6 GB was free for use.
- Three questions the user asked with no documents on the board were answered 3.5 to 4.5 s after the recording ended (which is about a second after the question does): Whisper 1.7 to 1.8 s, the model's first sentence 1.2 to 2.1 s after the transcript, the voice's first sound 0.46 to 0.53 s after that.
- The face (`aura/screen/Face.qml`) was drawn there once, by the board's GPU with the app's own environment (`tools/ui/look.py ... --picture`): PySide6 6.8.0.2, five pieces of glass, 3.6 s for the one picture. How many frames a second it holds there is not measured.
- The wake word was heard at `level 1.00` three times out of three, which is the microphone at full scale (the `jetson-setup` skill, "Wake word phrase and sensitivity", says what to try then). At the very start `[loudspeaker]` said once that its silence could not open the card, and five seconds later that the card is kept awake.
- With the panel connected the board was started from power off, once. The boot screen stayed 26 s, and the disk answered every read (no `nvme ... timeout` in the kernel's log; "The screen" has what the Orin Nano's disk does). The X server then had the panel at 1080 by 1080 and the watch face on it, read back from the server's memory; nobody has said what the panel showed.
- **Its clock was six minutes slow when it started from power off, until the network set it.** It began at about the time the board had been switched off, and the network put it right 21 s after the app's unit started, while the LLM was loading. So without a network Aura tells the wrong time after a power cut, by as long as the board was off. The app measures its waits with that clock: the log of that start says `[llm_engine] Model loaded in 368.8s` and `[boot] Complete (388.7s)` for a model that loaded in about six seconds and a boot of about thirty. The boot's own limits (`BOOT_SERVICE_TIMEOUT_S`) are counted the same way and would have run out early had the clock been set a moment sooner; that start was not harmed. **Not changed.**
- With the household documents on it, both LLM files were asked the 227 household questions and 16 spoken ones ("On the Orin NX the 7B is worth its wait" under "Documents and search"); the documents were taken off again after.
- **Not done on it: an answer interrupted (`[speaker] Dropped degenerate output`), and anyone looking at or touching the panel.**

The board counts as up when both systemd units in `JETSON_UNITS` are active (the tuning unit is not one of them). That shows the processes are running, not that the models loaded; the log lines `[whisper_engine] Model loaded` and `[llm_engine] Model loaded` show that.

The board runs the code that `ops/deploy.sh` last copied to it, and that is whatever is in the folder the script is run from, finished or not. **While more than one person or agent works in the checkout, deploy a commit from a worktree of it**: on 11 December a deploy from the checkout put a boot script on the Orin NX that ran a script somebody else had not written yet, and the app could not start until the committed one was put back.

```bash
git worktree add --detach /tmp/deploy_tree HEAD        # the commit, and nothing else
(cd /tmp/deploy_tree && OPS_CONF=ops/jetson-nx.conf ops/deploy.sh --restart)
git worktree remove /tmp/deploy_tree
```

The board's stamp then says `uncommitted_changes: no`. Nothing on the board fetches code: the boot script does not, and the app has no update checker.

## Directory Structure

```
aura/                   # The application (entry point: aura.py, which starts things and wires them together)
  core/                 # bus, state, config, the GPU lock, memlog and diaglog (the two log helpers)
  speech/               # in: listener, alsa_mic, wake_word, whisper_engine; out: speaker, voice (the voice's program), in_words (numbers in words), loudspeaker (keeps it awake), volume (how loud the loudspeaker is set), voicelines
  llm/                  # engine (model, prompt, the reply in sentences), client (one reply at a time, the conversation so far)
  rag/                  # documents (reads a file, cuts it into passages), index (the index file, the embedding model), ingest (run by aura-ingest.service), search
  dialog/               # conversation (what happens to each transcript), intents (voice commands), shutdown (the ten seconds before the power goes), household
  screen/               # the screen, drawn by the GPU with Qt Quick: Face.qml (the watch face), face (what it shows after each thing the app does), screen (PySide6), AuraKit/ and LiquidGlass/ (what it is drawn with)
  boot/                 # orchestrator, enrollment, voice capture
  device/               # upload (the upload page), wifi (the networks, and joining one), ble_server (Bluetooth transfers) and bluetooth (starts it), report (a spoken report of a problem), health

models/                 # The LLM model file, and the voice's program and model (pocket-tts/); on the board only, never in git

data/                   # Runtime state, settings, voice profiles; almost all of it exists on the board only
assets/                 # Media: boot prompts, voice samples
voices/                 # Whose voice Aura speaks with (aura_olga.safetensors) and the config the voice's program is given; the Piper voice of before is still here, unused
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
| Whisper STT (faster-whisper) | **In-process** inside `aura.py` (GPU, float16) | — | No HTTP endpoint |
| Document ingest (`rag/ingest.py`) | `aura-ingest.service` (systemd, independent) | — | Looks at `data/input/` every two seconds and keeps the index, `data/embeddings/index.npz`, in step with it |
| BLE GATT server (`device/ble_server.py`) | A process of its own, started by `aura.py` when the boot is complete (`device/bluetooth.py`) and not ended with it | — | Receives files from Mac AuraConnect app, drops them in `data/input/` for ingest |
| The voice (Pocket TTS, run by Kyutai's `pocket-tts` program; `speech/voice.py`) | A process of its own, started by `aura.py` at boot and ended with it | a free port, on 127.0.0.1 only | Keeps the voice's model loaded, on the CPU; the speaker asks it for the sound of each sentence |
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
| `screen` | `core`, PySide6 |
| `aura.py` | everything; it is the only place the parts are connected, and with `screen` the only code that uses Qt (PySide6) |

Beyond these imports the parts reach each other through the bus (`core/bus.py`). `aura.py` puts `aura/` on the import path, so modules are imported as `speech.listener`, `llm.engine` and so on; code outside `aura/` that imports the app (`tools/`, `setup/check_board_env.py`) does the same.

The entry point is `aura/aura.py`. It orchestrates:

- **`speech/listener.py`** — Continuous audio capture from XVF3800 through ALSA (`speech/alsa_mic.py`), the wake word, Silero VAD, and Whisper for the transcript, in-process: begun 0.3 s into a silence, on a thread of its own, while the recording goes on to its end ("Audio Pipeline").
- **`speech/wake_word.py`** — Hears the wake phrase: runs one LiveKit WakeWord model with onnxruntime on the CPU (see "Wake word" below).
- **`speech/speaker.py`** — Says each sentence of an answer: the voice makes it into sound, `aplay` plays the sound as it is made, and the next sentence is made meanwhile. A long first sentence comes to it in two parts, and it says the first as one that goes on. It is also what says whether Aura is speaking (`tts.started`, `tts.finished`) and what stops her (see "Speech out" below).
- **`dialog/conversation.py`** — What happens to each transcript: a voice command (shut down, sleep, stop) is carried out on the spot, anything else goes to the LLM. No Qt; `aura.py` only constructs it. The commands are in `dialog/intents.py`. It also keeps whether she is asleep ("go to sleep", "good night"): the screen goes dark (`sleep.begin`) and the microphone listens on. The next thing said to her after the wake phrase wakes her, and so does a tap on the screen (`sleep.wake`, from here or from the screen); she says "Good morning. I'm here." **What was said to wake her is not answered**, as before; it has to be asked again. "Stop." or "Quiet." alone (and "be quiet", "stop talking") cancels the answer being worked out and the one being spoken, and nothing is said; inside a sentence the words are not a command. Shutting down takes Aura's name or a whole phrase ("Aura, shut down", "turn yourself off"). While Aura is speaking the listener does not listen for the wake phrase, so "stop" reaches her only before she starts; stopping her mid-sentence was left to speaking over her (the `bargein` event), which is switched off ("Audio Pipeline" says why), so for now nothing stops her mid-sentence. Nothing is said while an answer is worked out. The recorded phrases that used to fill the wait ("Give me a second.", "Yeah, cool, so.", "This is a tough one.") were picked at random, so they often did not fit the question, and they are gone, code and recordings; the first thing the user hears is the answer's first sentence.
- **`dialog/shutdown.py`** — The ten seconds between being told to shut down (`shutdown.begin`, from the conversation) and the power going off. It says how many seconds are left, at the start and as each ends (`shutdown.tick`, with `secs_left` and `of`), so whichever screen is shown has only to draw them. Each second ends when it is due by the clock, whatever those who hear of it take over it: waited for one after the other, the ten took 11.5 s in the simulation, and now take 10.2 s. She says one sentence at the start ("Shutting down in ten seconds. Tap the screen to cancel.") and "Goodbye." when they are over; when that has been said, or after 5 s (`GOODBYE_PATIENCE_S`), it says `shutdown.execute` and `aura.py` powers the board off. A tap on the screen meanwhile (`shutdown.abort`, from the screen) calls it off: `shutdown.called_off`, she is stopped mid-sentence and says "Shutdown cancelled.". **Only a tap calls it off; saying "stop" does not.** Until 11 December she said "Initiating shutdown." and then a number each second, the screen of then counted, and `aura.py` did the talking. The numbers could not keep up: with Piper on the Mac "ten" began 2.1 s after the start and each number 1.2 to 1.3 s after the one before, so when the ten seconds were over she was at "four", and the app quit before "Goodbye.". The one sentence ends 4.5 s after the start, and "Goodbye." (1.3 s) is heard before the power goes. **Not run on a board.**
- **`llm/client.py`** — One reply at a time: asks the engine for the reply to what was said, puts each sentence on the bus for the speaker (`llm.sentence`) as soon as the model has finished it (a long first sentence in two parts, the first as soon as the model is past its comma; "How long the user waits"), keeps the last four turns for the model to see (`MAX_TURNS`) until nothing has been asked for five minutes (`CONVERSATION_ENDS_AFTER_S`), and cancels the reply when told to. The log lines of `llm/engine.py` and `llm/client.py` start with `[llm_engine]` and `[llm_client]`.
- **`core/state.py`** — Global singleton for playback state, settings. Persists to `data/app_settings.json`, which is written beside itself and put in place whole, so it is never half written when the power goes.
- **`core/config.py`** — All paths, constants, color schemes. Single source of truth.
- **`screen/`** — The screen: `aura.py` shows it before anything else is started, and it hears on the bus what the other parts do ("The screen" below). Nothing tells it by hand.
- **`boot/orchestrator.py`** — The boot: loads Whisper and the LLM behind the boot screen, speaks an intro line, and tells `aura.py` when to start listening (`boot.complete`). It can also hold a conversation at boot to recognise a returning user by voice or enroll a new one (with a tour after a first enrollment); that is switched off by `VOICE_ENROLLMENT_ENABLED` in `core/config.py`. With it off the microphone is not opened during the boot, and the boot screen stays until the LLM has loaded (60 seconds at most).
- **`dialog/household.py`** — Speaker-ID greetings and enrolling new voices mid-conversation. Switched off for the MVP by `HOUSEHOLD_SERVICE_ENABLED` in `core/config.py`. The MVP only speaks when spoken to.
- **`rag/ingest.py`** — Keeps the index of the user's documents in step with `data/input/` (run by `aura-ingest.service`, not by `aura.py`; see "Documents and search").
- **`device/upload.py`** — The upload page on port 8080, HTTPS only (see "File-transfer" below). Standard library, and the `openssl` program to make the device's certificate. It also tells the screen's files page the page's address, the password and the documents (`files.look`, `files.listed`).
- **`device/wifi.py`** — Which Wi-Fi networks there are, joining one, forgetting the one the device is on, and switching the Wi-Fi off and on, for the screen's Wi-Fi page: it asks NetworkManager with `nmcli` on a thread of its own ("The screen" says what, and what is not known).
- **`device/ble_server.py`** — Standalone BLE GATT server. `device/bluetooth.py` starts it as a program of its own when the boot is complete, unless one is running, and says in the log whether it started. **On the Orin Nano it has not started in any of the app's starts of 11 December**, with the screen before as with this one, nor in the two on the Orin NX: the server runs `sudo btmgmt` eight times, which sudo refuses (the install script sets up no rule for it), and BlueZ then refuses to make the board discoverable (`/tmp/ble.log`). So nothing can be sent to that board by Bluetooth.

### LLM and RAG

`aura/llm/engine.py` loads the model with llama-cpp-python, builds the prompt for each question and gives the reply back one whole sentence at a time, all inside `aura.py`. The install asks which file to download: Qwen2.5-7B-Instruct-Q4_K_M (about 4.7 GB, the Orin NX 16 GB model, and the one installed when nobody answers) or Qwen2.5-1.5B-Instruct-Q4_K_M (about 1 GB, for an 8 GB Orin Nano Super). The choice is `models/llm_model`; with that file absent the app loads the 7B. Everything that can be tuned is at the top of that file: how the model is loaded (`N_GPU_LAYERS`, `N_CTX`), how it answers (`MAX_TOKENS`, `TEMPERATURE`, `TOP_P`), which passages it is given (`PASSAGES`, `PASSAGES_ALWAYS`, `PASSAGE_SCORE_SPAN`, `PASSAGE_MIN_SCORE`, `PASSAGES_FOR_FOLLOW_UP`), and the instructions (`INSTRUCTIONS`, one text for every question).

What the model is given for a question (`_build_messages`), in this order:

1. One system message: the instructions, then the date and time from the board's clock (so Aura tells the time; **after a power cut the Orin NX's clock was wrong until the network set it**, "New board"), then who the user is, when the app has their name ("The user is Elena Marsh."; see "Who the user is" below). The "qwen" chat format the model is loaded with drops every system message but the first, so there is never a second.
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

- Every layer of the model is on the GPU (`N_GPU_LAYERS = -1`). The 7B file is 4.7 GB, and fits beside Whisper on the 16 GB Orin NX: the app held 7.9 GB and 6.6 GB was left ("New board"). The 1.5B file is about 1 GB, and fits beside Whisper on the 8 GB Orin Nano Super: with both loaded the app held 4.9 GB and 1.9 GB of the board's memory was left. Since 11 December the voice is a program beside the app ("Speech out"): the app holds 4.4 GB, the voice's program 0.4 to 0.6 GB, and 2.3 GB is left.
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

**On the Orin NX the 7B is worth its wait: the 1.5B has its first sentence two seconds sooner, and one answer in eight is wrong and said as a fact.** Measured on the NX on 11 December, in MAXN with the clocks held (`aura-clocks.service`), the app stopped and both files in `models/`: `ask.py` with the household set, in the environment the boot script gives the app. Each model was asked the 227 questions four times: twice as the app is set, once with six passages for every question (`--set llm.engine.PASSAGE_SCORE_SPAN=1.0`), and once with 177 documents beside the household's 20 that have nothing to do with it (the READMEs and licences in the board's `/usr/share/doc`, 2.3 MB; 2,527 passages in the index instead of 111).

| | 7B | 1.5B |
|---|---|---|
| Answers as expected, of 227 (two runs) | 218, 217 | 203, 197 |
| a fact, asked on its own, of 159 | 156, 155 | 152, 152 |
| a fact, in a follow-up question, of 19 | 19, 19 | 19, 17 |
| asked as one of two people, of 28 | 27, 27 | 22, 21 |
| something the documents do not have, of 10 (the answer says so) | 8, 8 | 1, 0 |
| general knowledge and small talk, of 11 | 8, 8 | 9, 7 |
| With six passages for every question (5.8 on average instead of 4.0) | 218 | 200 |
| Among 197 documents | 218 | 200 |
| To the first token, which is the prompt being read (middle, nine in ten) | 1.5, 2.4 s | 0.4, 0.7 s |
| To the first sentence (middle, nine in ten, longest) | 3.1, 4.8, 6.4 s | 1.2, 1.8, 2.5 s |
| the same with six passages | 3.6, 5.0, 6.7 s | 1.3, 1.8, 2.4 s |
| To the end of the answer (middle, nine in ten) | 3.3, 5.6 s | 1.4, 2.7 s |
| Tokens written a second | 10.7 | 28.9 |
| An answer, in tokens (middle, nine in ten) | 17, 36 | 23, 60 |
| The model loaded in | 3.9 s | 1.3 s |
| The board's power while answering (mean, most) | 21.2, 23.6 W | 18.1, 19.4 W |
| Hottest | 76 °C | 71 °C |
| In the app with Whisper and the voice: the app's process, and what was left of the board's memory | 8.2 GB, 6.4 GB | 4.5 GB, 9.8 GB |

- **The 7B is wrong where it is wrong on the Mac.** Eight questions in all three runs on the household's own documents: four of the kinds under "What the 7B model gets wrong" (the fifth, the wrong one of two numbers to ring, in one run of the three), "Thanks.", and one that is right on the Mac ("How long do I boil an egg?": "The document you provided does not specify how long to boil an egg"). Three of the eight are "I did not find it" for something that is there or that it knows; five say something wrong.
- **The 1.5B is wrong on 21 questions in all three runs, and it never says it does not know**: of 81 wrong answers in three runs, one said it did not find it. Nine or ten of the ten things the documents do not have were answered from a passage about something else ("Jonah's passport number is 18 Alder Lane, Fairhaven."; "The new kitchen cost 2,150 dollars."). Among the facts: Mira's piano lesson on Friday (it is Wednesday) and her swimming lesson on Friday (Monday), the wrong date for the oil change and for the tyres, and "No, you are not insured to drive the car" to the driver the policy names. It also says more: 111 characters an answer against 75, and 29 answers of the 227 had more than two sentences against 8.
- **Neither was made worse by more to read.** With six passages for every question the 7B had the same 218 and its first sentence came half a second later. Among the 197 documents the search found the passage for 202 of the 203 questions that name one (the one it lost, "What did I agree to do?", went to a licence of NVIDIA's), 22 questions were given a passage of the other documents, and a search took 0.05 s, as with 111 passages. What changed: the 7B answered "Thanks." with the thanks in a README, and "What is the registration of the motorbike?" with the car's.
- **Nothing gave way under the load.** A run is 227 answers one after the other, 14 minutes for the 7B with the GPU at 93 %: it wrote 10.8 tokens a second in the first quarter and 10.6 in the last, the board came to 76 °C, and the swap was not used. None of the 1,816 replies was empty, and none of the 7B's was cut at the token limit (three of the 1.5B's were).
- **Half of the 7B's wait is reading the prompt.** A prompt was 912 tokens in the middle (1,588 at the most); what follows the instructions is read anew for every question, at about 310 tokens a second (the 1.5B: about 1,000), and each passage is 0.3 s more. Then the sentence is written at 10.7 tokens a second.
- **In the app, spoken**: the 20 documents in `data/input/` (the ingest read them in 25 s, 0.3 to 2.6 s a file and 7.4 s for the first), and 16 questions played through the puck's loudspeaker as one conversation, with each model in turn. This was the code of commit `5d5e3851`: the old screen, which holds the search and the model up ("The search itself takes 0.09 s on the board" under "Audio Pipeline"), and Whisper not yet begun early.

  | From the end of the question | 7B (15 questions) | 1.5B (16) |
  |---|---|---|
  | to the answer's first sound | 7.3 to 15.0 s, 9.8 in the middle | 5.1 to 10.1 s, 6.7 in the middle |
  | until the recording ended | 1.2 s | 1.2 s |
  | Whisper | 1.8 s | 1.8 s |
  | the search | 0.6 s (0.1 to 1.8) | 0.8 s (0.1 to 2.2) |
  | until the model finished its first sentence | 5.0 s (3.2 to 9.6) | 2.1 s (1.1 to 4.0) |
  | until the voice's first sound | 0.6 s | 0.5 s |

  The model's part is longer here than in `ask.py` because every question followed others, so the prompt had four turns of the conversation in it, and because of the old screen. In these few the 1.5B gave the home policy's number for the car's once, and a policy number both times it was asked what the home insurance costs a year; the 7B said both times that the policy does not give a yearly cost. **Whisper heard 4 of the 15 and 4 of the 16 wrongly on this board** ("Mira's" as "Morris" all four times, "train" as "frame" twice, "plumber" as "brother" and "car" as "power" once each); the microphone is at full scale there ("New board"). One question of the 7B's round was played while she was still speaking and was not heard.
- **Not tried:** a model between the two; instructions and passage settings made for the 1.5B; the 7B given fewer passages on this board (on the Mac three passages cost seven answers of 183); the board flashed as "Super", whose GPU runs at 1173 MHz instead of 918; and the spoken round with the new screen.

The 1.5B file was left on the NX; `models/llm_model` names the 7B there. `ask.py` takes the other file for a run with `--set 'llm.engine.LLM_MODEL_FILE="Qwen2.5-1.5B-Instruct-Q4_K_M.gguf"' --set 'llm.engine.LLM_CHOICE_NAME="none"'`. What was used is in `scratch/nx/` on the Mac, not in git: `ask_tokens.py` (`ask.py` with each reply's tokens counted and timed), `run_ask.sh` (one run on the board, with `tegrastats` beside it), `compare.py` (the table), `e2e.sh` and `e2e_report.py` (the spoken round), and every run's report in `ask-runs/`.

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
- **On a board it has run once**, on the Orin Nano on 11 December, with the 20 household documents and 16 spoken questions (they were taken off again after). The ingest read and embedded the 20 in 45 s: 0.6 to 4.4 s a file, 4.8 s for the scanned letter of one page, and 12.5 s for the first, the embedding model's loading included; 111 passages, as on the Mac, where it takes four seconds. **A search took 1.4 s there, against 0.03 s on the Mac**, and a question that follows others is searched for twice; alone it takes 0.09 s there, and it was the old screen's drawing that held it up ("The search itself takes 0.09 s on the board" under "Audio Pipeline"). How long the board's CPU takes to embed a long document is still not known (the ingest is held to two cores at low priority, and says the time in its log), nor how much memory the embedding model takes there. On the Mac a process that has loaded it holds about 0.5 GB, and 0.7 GB after embedding a hundred passages; the ingest without it holds 35 MB. The app holds one for the search all the time. The ingest holds a second while it indexes and for a minute after, then goes back to 35 MB (measured on the Mac with the household documents: 677 MB, then 33 MB, the same process); the log says `[ingest] Starting again without the embedding model`. Loading it again for the next document took three seconds on the Mac.
- A conversation ends five minutes after its last reply (`CONVERSATION_ENDS_AFTER_S` in `llm/client.py`); what is asked after that is neither searched for together with the earlier questions nor answered with them in view. The five minutes are a guess, not a measurement: there are no real conversations to measure yet.

### The screen

**The app shows the screen in `aura/screen/` since 11 December**: the watch face, drawn by the GPU with Qt Quick (PySide6). The screen before it (`aura/gui`, PyQt5, drawn with QPainter on the processor) is gone, with its pages that were not rebuilt (Alerts, Ledger Balance, Concierge, Topics Center, Education, the colour schemes, the tour). On the Orin Nano that screen took 44 ms for a frame of its boot screen and 81 to 90 ms for one of its watch face, so it showed 4 frames a second while the models loaded and at most 11 after, and the models waited while each frame was drawn.

**What the Orin Nano did with it on 11 December** (1.5B model; the app restarted twice, not started from power on; nobody looked at the panel, and nothing was touched with a finger):

- **The start takes 24 s, where it took 32 to 47 s**: the boot was complete 23.3 and 23.8 s after it began (`[boot] Complete`), Whisper loaded 10 s into it and the LLM 22 s. The one start of that day measured with the screen before, half an hour earlier, took 31.5 s.
- **While she started the face was drawn 55 times a second**, 1334 times in 24.2 s, with one wait of 0.48 s as the longest (one start). In the 3.3 s after, up to the end of her welcome, 58 a second and no wait over 0.13 s; in the 15 s after that, 60 a second and no wait over 0.04 s.
- **It costs 0.4 GB**: the app's process held 4.8 GB once Whisper was warmed up, where it held 4.4 GB with the screen before, and 2.0 GB of the board's memory was left where 2.3 GB had been (two starts against one).
- The face, the settings, the Wi-Fi page and the files page were opened with clicks of the X server's pointer (`xdotool`) and read back from the X server's memory (`scratch/board/`): the face at rest with the time and the date; the settings with the network's name on the Wi-Fi row; the Wi-Fi page with the networks NetworkManager hears, the one the board is on first with its check and the board's address over the list; the files page with the upload page's address and "No documents yet". Each back control went back.
- No loudspeaker was on that board at those two starts. Later that day, with one, nine questions were asked of it ("How long the user waits" under "Audio Pipeline": the answer began two seconds sooner than with the screen before).
- **A question, sleep and a shutdown called off were then gone through once, with a picture of the screen every second** (read back from the X server; `scratch/board/look/`). "Hey Jarvis, what is the capital of France?" was played through the loudspeaker: the user's bubble came with its dots when the wake phrase was heard, then the question in it, Aura's bubble with its dots, and "The capital of France is Paris." in it while she said it; the face was at rest again afterwards. Told "go to sleep", the face went black once she had said so; a click on it woke her ("Good morning. I'm here." in her bubble). "Shut down" on the settings showed the seconds (9, with "Shutting down" and "Tap to cancel", the ring going); a click four seconds in called it off (`[shutdown] Called off by a tap`), with "Shutdown cancelled." in her bubble and the ring drawing itself back. The face was drawn 60 times a second through all of it, with no wait of over 0.06 s between two frames. **A shutdown that runs to its end has not been tried with this screen on a board.**
- **On the Orin NX (7B model) the app was started with it twice**, while six of its cores were building something else, so the times are not a measure: the boot was complete after 33 and 38 s, the face was drawn 57 and 58 times a second meanwhile with a longest wait of 0.34 s, and 60 a second through the questions that were then asked of it. In the log of those minutes the volume is dragged from 70 to 100 and the microphone muted and unmuted, with nothing sent from the Mac: somebody's finger on its panel, by all appearances. In one picture read back from it, of the settings, a black strip lies across the right of one row; whether the panel showed that is not known.

The log says how smoothly the face was drawn, while she started and up to the end of each thing she says (`Screen(logs=True)`, which `aura.py` asks for):

```bash
ops/logs.sh unit aura4.service 300 | grep '\[screen\]'
# [screen] While she started the face was drawn 1334 times in 24.2 s (55 a second); the longest wait between two was 0.48 s
# [screen] Up to the end of what she said the face was drawn 194 times in 3.3 s (58 a second); the longest wait between two was 0.13 s
```

**In about half of the app's starts the board's disk leaves one read unanswered for 30 s, and the start takes that much longer.** On 11 December `aura4.service` was started 17 times on the Orin Nano (restarts, none from power on). In 8 of them the kernel's log has `nvme nvme0: I/O ... timeout, completion polled`, each time while Whisper or the LLM was loading: that model then took 33 to 62 s to load instead of 3 to 17 s, and the boot screen stayed 62 to 75 s instead of 32 to 47 s. All 17 were with the screen before this one; the two starts with this one had no timeout.

```bash
ops/run_remote.sh "journalctl -k --no-pager | grep 'nvme.*timeout'"
ops/logs.sh unit aura4.service 300 | grep -e 'Model loaded in' -e '\[boot\] Complete'
```

It happened with the voice the app had before that day (1 of 5 starts) and with the one it has now (7 of 12), which is too few to say whether the voice changes how often; without a timeout the starts took 38 to 45 s before and 32 to 47 s now. Read on its own with the app at rest, the LLM's file took 0.8 s nine times out of nine. The disk's interrupts are handled by threads (`nvme.use_threaded_interrupts=1` is on the kernel's command line), and its power saving is as the kernel sets it (`default_ps_max_latency_us` 100000). **Not tried: the disk's power saving switched off (`nvme_core.default_ps_max_latency_us=0` on the kernel's command line), another disk, and a start from power on.** The 64 s at 100 ms a frame above was one start, measured before this was known, and may have been such a start and not the frames.

**Before the app showed it, a screen drawn by the GPU was tried beside the app on the board, and held 60 frames a second.** A trial face (in git history, `tools/ui/scenes/Face.qml`: colour that moves, three pieces of glass that bend it, one of them moving, type and icons) was drawn with Qt Quick (Qt 6, through PySide6) by a process of its own and shown on the Orin Nano over the running app:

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

`look.py` exits 1 if Qt warned about the scene or a piece of glass was not drawn. A picture is 1080 by 1080 on any screen, a Mac's own display included, and is of the scene at rest in the state asked for: `--picture` stops the scene before it sets the state, and a scene that eases into a state must not do so while stopped (`Behavior on wake { enabled: face.moving; ... }`). `--set mode=listening` sets a property of the scene, so the face can be drawn in any state without the app; a list is given as JSON (`--set 'networks=[{"name": "Alder Home", "bars": 3, "locked": true, "joined": false}]'`).

**The screen is `aura/screen/`: the watch face, drawn by the GPU and working from what the app does.** `aura.py` makes it before anything else, and the one for the networks (`device/wifi.py`) with it, since the face asks whether there is a network the moment the boot is complete. It has three parts:

- **`Face.qml`** is the look the user chose, from ten that were drawn (the other nine are in git history, in `tools/ui/scenes/`). It draws what it is told and decides nothing. While the app starts it shows her name, AURA, with a line under it that says what she is doing, and the ring draws itself round the edge from the top, clockwise, as far as she has come; when it closes, the name gives way to the clock and the controls (the first of five boot screens that were sketched, chosen by the user on 11 December). At rest it is a dark face with the time large, Aura a thin ring of light at the edge, and three controls at the bottom: files, mute (the largest) and settings. In a conversation the clock goes small to the top and the middle is the conversation: what the user said in a bubble of pale glass on the left, and under it on the right Aura's bubble (the user had them change sides on 11 December). The ring says what she is doing: thick and pulsing once in two seconds while she listens, steady while she thinks, as thick as her voice is loud while she speaks, and one dull red while the microphone is muted. Asleep the face is black. Told to shut down, it shows the seconds that are left where the clock was, large, with "Shutting down" under them and "Tap to cancel" where the controls were, and the ring goes from the edge as the seconds go, the start's ring backwards; when they are over it says "Goodbye" and goes black. The settings control opens the settings (`SettingsPage.qml`) in place of the clock, the controls and the conversation: the volume, a wide piece of glass that is light as far as the level and is tapped or dragged, in steps of five; a row for the Wi-Fi, which says the network the device is on; "Shut down"; and a control to go back, where the mute control was. The Wi-Fi row opens the Wi-Fi page (`WifiPage.qml`): the networks in a list that is moved with the finger, the one the device is on first with a check, then the strongest, each with its strength in three steps and a lock if it wants a password. A tap on one that wants none joins it. A tap on one with a lock puts a keyboard in the list's place, with the network's name and a field over it, and "Join" on it once eight signs are typed. A tap on the one the device is on shows it alone, with its address and "Forget this network". Beside the page's name is a switch that turns the Wi-Fi off and on; off, there is no list. The ring stays and goes on saying what she is doing.
- **`face.py`** works out what the face shows from the events on the bus. No Qt in it.

  | The app | The face (`mode`) |
  |---|---|
  | is starting, until `boot.complete` | `boot`: the ring as far round as she has come (`progress`), and the words under her name (`status`) |
  | waits for the wake phrase | `rest` |
  | has heard the wake phrase (`listener.state` listening) | `listening`: the user's bubble with three dots that move, then the words, once Whisper has written them (`transcript.heard`) |
  | works on the answer (`llm.started`) | `thinking`: Aura's bubble with the dots, until her first sentence sounds |
  | says a sentence (`tts.sentence`) | `speaking`: the sentence in her bubble, as the model wrote it and not as the voice is given it; each sentence takes the place of the one before |
  | has finished (`tts.finished`) | `after`: the conversation stays for 8 s (`STAYS_AFTER_AN_ANSWER_S`), or 3 s if nothing was said in answer (a command, a reply that came to nothing), then `rest` |
  | was told to sleep (`sleep.begin`) | `asleep`: black, whatever is heard or said, until `sleep.wake` |
  | counts the seconds to shutting down (`shutdown.tick`) | `shutdown`: the seconds left (`seconds`), and the ring at where it will be when the second that has begun is over (`progress`, 0.9 at ten seconds and nothing at one; the face moves it there at a tenth of the ring a second). What she says meanwhile moves the ring and is not shown. Only `shutdown.called_off` ends it, with the face at rest and "Shutdown cancelled." in her bubble |
  | powers off (`shutdown.execute`) | `off`: black, and nothing comes after it |

 Besides the mode it keeps which page is open over the face (`page`: `settings`, `wifi`, `files`, `report` or none) and how loud the loudspeaker is set (`volume`, from `volume.changed`). The user opens and closes a page. It also closes when the wake phrase is heard (what is said then is shown on the face), when she goes to sleep or is told to shut down, and after 30 s with nobody touching it (`PAGE_STAYS_S`, a guess). What she is doing goes on under it: a page opened while she answers stays, so she can be turned down while she speaks. No page opens while she starts, sleeps or shuts down; there are no controls then.

 For the Wi-Fi page it keeps the networks the app last said (`wifi.networks`), which one is being typed a password for (`choosing`) or joined (`joining`), and why the last was not joined (`refused`, in words). What it wants of the app it says in `asks()`, which `screen.py` puts on the bus: `wifi.look` when the settings or the Wi-Fi page open and every ten seconds while the list is shown (`WIFI_LOOKS_EVERY_S`), `wifi.join` with the name and the password, `wifi.forget` with the name of the network the device is on, and `wifi.switch` with whether the Wi-Fi is to be on. It also keeps whether the Wi-Fi is switched on (`radio`, as the app says it with the networks; off, it does not ask for them) and the network that is shown alone (`about`). Forgetting and switching show at once, before the app has answered. The list is in the order of the networks' bars, not of their strengths, which change a little each time they are measured: it would not stand still under the finger. The way back goes from the password, or from the network shown alone, to the list, from the list to the settings and from them to the face. **Three things differ from the other page.** The wake phrase does not close it while a password is being typed (what is said is answered, and the keyboard is there after). It does not close while a network is being joined, which NetworkManager may take longer over than a page stays. And a password that was refused stays in the field to be put right.

 **The Wi-Fi page opens by itself when she has started and the device is on no network** (the user decided so on 11 December; the screen before did the same). As she starts (`boot.complete`) the face asks for the networks, and when the app has said what NetworkManager hears after listening anew (`more` is false), with no network joined and no cable, the page opens and stays until it is touched; after that it is a page like any other. It does not open when the Wi-Fi is switched off (somebody did that), over a page the user opened, or once the wake phrase has been heard. **A device that is meant to have no network shows the page after every start until it is tapped away or spoken to**; its way back goes to the settings and then to the face.

  **How far round the ring is while she starts** (`BOOT_MARKS` and the constants beside it, at the top of `face.py`). The boot says when each thing is loaded (`boot.service_up` with `name` "voice", "whisper" or "llm"; the one for the voice was added for this), and each has its mark on the ring:

  | Loaded | The ring is then at | Under her name until then |
  |---|---|---|
  | the voice | 0.14 | "Starting" |
  | Whisper | 0.50 | "Getting ready to listen" |
  | the LLM | 0.94 | "Getting ready to answer" |
  | everything (`boot.complete`) | 1, and the face comes up | "Almost ready" |

  Between two marks the ring goes on at the pace of a usual start, once round in 42 s (`BOOT_USUALLY_S`), and stops 0.02 short of a mark until the thing is loaded; what loads sooner than usual takes the ring to its mark at once (the face eases there, a quarter of the ring a second at most). It never goes back, and the marks may come in any order. The marks and the 42 s are from two boots of the Orin Nano with the 1.5B model on 11 December (38.7 and 45.0 s from the app's start: Piper loaded after 5.6 s, Whisper after 19 to 21 s, the LLM after 36 to 42 s). **On another board or with the 7B model the ring will wait at a mark or jump to it; the constants have to be set again from that board's log.** Nothing but `boot.complete` brings the face up: if the boot never says it, the ring waits just short of the end. While she starts nothing is heard, so no conversation is shown and the controls are not there; what she says (the intro line) moves the ring.

  A recorded line (the welcome) moves the ring and shows no words. What Aura says unasked ("Shutdown cancelled.") is in her bubble alone. The 8 and the 3 seconds are guesses. Muting takes the conversation off the face at once, and while the microphone is muted nothing the listener says is shown.
- **The files page** (`FilesPage.qml`, opened by the files control) says how a document gets onto the device and which are on it: the address of the upload page ("https://192.168.1.20:8080"), the password that page asks for, and the documents in a list that is moved with the finger, each with what the ingest made of it ("Ready to be asked about", "Being read", "Cannot be used: there is no text in it"). Without a network it says "Join a network to send documents" in the address's place. The page asks the app (`files.look`, when it opens and every two seconds while it is shown, `FILES_LOOK_EVERY_S`), and `device/upload.py` answers on a thread of its own (`files.listed`, with `link`, `password` and `documents`, the same listing its web page shows). The address is the one the board would send from, found without sending anything. **The upload password is on the screen in plain type, for whoever is in the room**: a user without SSH has no other way to learn it. It is still never in the log or in git. **A document cannot be removed from the screen**; deleting the file from `data/input/` is still the only way. The page closes like the settings: by its back control, by the wake phrase, and after 30 s untouched. It has been drawn and tapped on the Mac only, with a made-up listing.
- **`screen.py`** is the only part that uses Qt (PySide6). It shows `Face.qml` on the whole display (`Screen(side=540)` is a window of that size, for a development machine), carries each event from the thread that put it on the bus over to Qt's thread, sets on the face what `face.py` says, and puts taps on the bus: on the mute control `mute.toggled`, which the listener, the LLM client and the speaker hear; anywhere on the face while she is asleep `sleep.wake`; anywhere while the seconds to shutting down are shown `shutdown.abort`. On the settings, the volume says `volume.set` with each level the finger comes to, and "Shut down" says `shutdown.begin`: the ten seconds with "Tap to cancel" are what asks the user whether it was meant. What is tapped on the Wi-Fi page it tells `face.py`, and puts on the bus what that asks for (`wifi.look`, `wifi.join`, `wifi.forget`, `wifi.switch`). At any other time a tap beside the controls does nothing. What hears these runs on Qt's thread, between two frames, so it has to be done at once. It sets `__GL_YIELD=USLEEP` on the board.

Two changes were made for it in the rest of the app. The speaker says which sentence is beginning to sound (`tts.sentence`, with the sentence as written). And the listener says `listening` again, not `waiting`, after a recording it does not answer while the wake window is still running: told `waiting`, a screen shows nothing while the question is being said.

**The bubbles stay on the face whatever is said.** The conversation has the room from under the date to above the controls. What the user said may take 250 pixels of its height, and two lines once Aura has words of her own; her bubble has the rest. Each is as wide as its words up to a limit, then on more lines, then in smaller type (44 down to 30 pixels). Of words that still do not fit, the user's bubble shows the latest after an ellipsis (what was said last is what the user is waiting to see), and Aura's the first before one (a sentence being said is read from its beginning). `tests/ui/` draws five things said, from a word to far too much, against five answers, and holds both bubbles inside the ring and above the controls. **The ring is not where its numbers say**: `Halo` draws it smaller than its `size`, by `size / (size + 128)`, because the blur of its glow takes 64 pixels of room on every side of the ring's picture and the ring is drawn from that picture. On the face its outer edge is 474 pixels from the middle of the screen, not 527, its inner edge at her loudest 448, and the glow is a band at the screen's rim. That is the look the user chose, so it is left so; the tests measure where the ring is in the picture, and the furthest point of a bubble is 447 from the middle.

**What was measured, on the Mac only** (`simulate.py --screen`: the screen in the simulation's process, as it would be in the app's; the 7B model; sixteen questions in three runs):

- The face alone, with a conversation played to it and no models in the process: 60 frames a second and no wait of over 44 ms between two frames.
- With the app in the process, 58 or 59 frames a second through nine of the sixteen questions (the other seven are the fourth point here), and **one wait of 0.13 to 0.36 s each time a sentence begins to sound**, in which nothing is drawn. It begins when Piper has made the sentence and ends when `aplay` has been started, so it is the starting of a program from this process that holds the drawing up. **It is the copy Python makes of the process to start a program (a fork), and a program started without one (`posix_spawn`) holds nothing up.** Python does that only when it is given the program's whole path and `close_fds=False`. Tried on 11 December with the voice that came after Piper, three questions each way: with `aplay` started as the speaker starts it, two and five waits of over 50 ms in a question, the longest 0.26 to 0.28 s; started the other way, none (the longest 49 ms). `speech/volume.py` starts `amixer` that way. **The speaker still starts `aplay` with a copy** (`subprocess.Popen` in `aura/speech/speaker.py`), **and whether the board does the same is not known**: on Linux Python can start a program another way that copies less (`vfork`).
- The volume dragged across the settings, at rest and while she answered, three drags a run: 58 to 60 frames a second and no wait of over 50 ms, with `amixer` run for every step (33 in a run). With `amixer` started the usual way, 48 to 50 frames a second and ten waits of 0.05 to 0.15 s in each drag.
- While the models loaded, 51 to 55 frames a second, with one or two waits of 0.4 to 0.7 s (in the first run 29 a second and a wait of 1.3 s). With the ring of the start drawn meanwhile, 56 a second and three waits, the longest 0.43 s (one run). The screen before this one was drawn four times a second while the models loaded on the board, with a wait of up to 5 s.
- Twice the face was drawn at 13 to 15 frames a second for a stretch: the last four questions of the first run, and ten seconds of the third, where every frame came 75 ms after the one before. That evenness is not the app holding the drawing up, which gives single long waits. What it was is not shown. Later that day the same Mac made `time.sleep(0.01)` take 0.05 to 0.09 s in a process started the same way, which is a hold of the same length; macOS does that to the timers of processes it counts as in the background, and the Mac was in use for other things both times. Two more questions of the first run came to 51 and 54 a second, and the waits of that run were not kept.
- Whisper took as long with the screen as without it (5.5 to 6.6 s on the Mac's processor).

What is in `aura/screen/` besides, and from where (`aura/screen/THIRD_PARTY.txt` has the versions and licences):

- `LiquidGlass/`: the glass, a Qt Quick shader from `shayann07/liquidglass` (Apache-2.0), unchanged. `GlassSurface { backdrop: ... }` bends and tints whatever item it is given. Its shaders are in git compiled (`.qsb`); after changing one, `tools/ui/setup.sh --shaders` on a development machine.
- `AuraKit/`: `Type` (text in Inter, SIL Open Font License), `Icon` (Lucide's icons, ISC, in any colour) and the pieces the face is made of: `Halo` (the ring, or with `sweep` a part of it), `Mark` (her name: the project's own wordmark, `AuraLogo.png`, which was in `assets/`, in any colour), `ColourField`, `GlassButton`, `GlassRow` and `GlassSlider` (the settings' rows), `Toggle` (a switch), `Keyboard`, `SpeechBubble` and `RoundScreen`. `Keyboard` is five rows: the digits, the letters, and at the bottom a key for the signs (all 32 of them, in the letters' place), the space and the key that enters. The up arrow makes the next letter a capital, and that one only. Its keys are 70 by 74 pixels, plain and not glass (there are forty), and the furthest corner of a key is 429 pixels from the middle of the face, inside the ring (448). What is typed is shown as it is typed, not hidden: a password of twenty signs typed blind on keys this small would be typed many times, and the screen is in the user's own room. Qt cuts text of several lines at its end only and does not say where, so `SpeechBubble` works out itself which words to leave out (`fit()`), and its `shown` is the text as it shows it. **Nothing of Apple's is in it or may be**: the San Francisco fonts and SF Symbols are licensed for Apple's own platforms. The look can be aimed at; the type and the icons have to be others.
- PySide6 at 6.8.0.2, the newest pip offers the board (later ones need a newer glibc than JetPack 6 has), and only `PySide6-Essentials`: a scene may import QtQuick, its Shapes, Effects and Layouts, and the two folders above (`tests/ui/` holds that). The version is in `setup/requirements-board.txt`; `tools/ui/setup.sh` and the simulation's setup take it from there.

**Not done, and not known:**

- **What went with the screen before and was not rebuilt**: its pages (above); the Bluetooth page, on which the server could be stopped and started (it is started with the app now, and nothing shows whether it runs); the tour after a first enrollment, with its recordings; and the readings of the board's temperature and power that fed the Alerts page (`device/system_monitor.py`). Its files were taken off both boards on 11 December with `ops/deploy.sh --delete`, run from a worktree of the commit the boards had (the folders it could not remove, `aura/gui` with nothing but `__pycache__` in it, by hand); the Orin Nano was restarted after and started as before, the Orin NX was not restarted. PyQt5 is no longer installed on a new board (`python3-pyqt5` is off the install's list) and stays on one that has it.
- **The screen is the start, the face, sleep, the shutdown countdown, the files page, and the settings with the volume, the Wi-Fi, the report of a problem and "Shut down".** The files control opens the files page (below). The look of five is not one the user has seen: black for sleep (the screen before was black too), the seconds with the ring going for the countdown, the settings, the Wi-Fi page with its keyboard, and the files page. **Changing the volume makes no sound**, so how loud it is now is heard only when she next speaks. The settings and the Wi-Fi page have been tapped, dragged and typed on with a mouse's clicks in the tests, not with a finger: whether keys of 70 pixels can be hit on the panel is not known.
- **Of the Wi-Fi page, only the list has been seen with a real NetworkManager** (on the Orin Nano: the networks, the one the board is on, its address; so `nmcli device wifi list --rescan yes` is allowed to the app's account there). Nothing was joined, forgotten or switched, which would have cut the board off. For the rest `device/wifi.py` was run with a stand-in for `nmcli` that answers as NetworkManager's manual says (`tests/aura/test_wifi.py`, and with the screen in `tests/ui/test_screen.py`). On the board these have to be seen: that `nmcli device wifi list --rescan yes` is allowed to the app's account by the polkit rule the install sets up and how long it takes; what `nmcli` writes when a password is wrong (the module takes "Secrets were required" and a refused `802-11-wireless-security.psk` for a wrong password, and says "It could not be joined." of anything else; a wrong password may also just run into the 30 s NetworkManager is given); and what the device does meanwhile if it was on another network. What it does as the page before it did: before a network is joined with a typed password, the profile NetworkManager kept for it is deleted, or the old password would be tried again. **So a wrong password typed for the network the device is on leaves it on none** until the right one is typed. The password is given to `nmcli` on its command line, where the board's other programs can read it while `nmcli` runs; it is not printed in the log. **Forgetting is for the network the device is on**: `nmcli connection delete` of the profile NetworkManager says the Wi-Fi is on (`GENERAL.CONNECTION`), which leaves the network and keeps the device from going back; a network it knows and is not on is forgotten by joining it first, or by typing a password for it, which replaces what was kept. **With the Wi-Fi switched off (`nmcli radio wifi off`) the device is reached by nothing but its screen**: no upload page and no SSH, unless it has a cable, and NetworkManager keeps it off over a restart. To be seen on the board for these: that the polkit rule allows both, how soon after switching on NetworkManager has networks to list (the face asks again after ten seconds and says "No networks found" until then), and which devices `nmcli device show` calls `ethernet` and `100 (connected)` there (the board's USB socket for a computer must not count as a cable, or the page will not open by itself). Not done: a network that hides its name, and one that asks for a user name as well (an office's). **The pages the screen has, as the user decided on 11 December: the face with the conversation, the boot screen, files, settings (Wi-Fi, volume, shut down), the shutdown countdown and sleep.** The others of the screen before were not rebuilt and went with it: Alerts, Ledger Balance, Concierge, Topics Center, Education, the colour schemes and the tour.
- **The start has been drawn on the Orin Nano twice and seen by nobody.** The ring's pace is set from those two starts (`BOOT_USUALLY_S`, 24 s); its marks are still where the voice, Whisper and the LLM came with the screen before, which is close (0.14, 0.50 and 0.94 of the ring, where they now come at 0.10, 0.41 and 0.91 of the start). On the Orin NX with the 7B model it has run twice, both times beside a build that took six cores (above), so where its marks belong there is still not known. The app's boot also plays music and says an intro line, and can hold the enrollment conversation; the new start shows nothing of that conversation, which is switched off.
- **Touch has not been tried on purpose**: the tests tap with a mouse click, and on the boards the pages were opened with the X server's pointer. The Orin NX's log has the volume dragged and the microphone muted at moments when nothing was sent to it (above), which a finger would do; nobody has said so. Whether the keyboard's keys can be hit is not known. In full screen the pointer is not drawn (a finger has none).
- **Nobody has seen it on the panel.** The pictures are read back from memory. **On the Orin NX it has not run in the app.**
- PySide6 is under the LGPL (PyQt5, which the screen before used, under the GPL or Riverbank's commercial licence). The user decided on 11 December that PySide6 is fine for the device.
- When the LLM fails nothing is said, and the face shows the question for 3 s and goes back to rest; the user is not told why.

**The panel stops showing the picture and does not find it again until its power is taken away and given back.** Seen twice on 10 December, both times after the board's signal to it had been interrupted. After a restart of the board from the Mac (`sudo reboot`, 18:48) it showed a plain blue, in three films made up to 19:41. At 19:48 the signal was switched off for four seconds and on again from the Mac (`xset dpms force off`, then `on`); after that it was black. At 20:46 the panel's USB-C plug was pulled and put back, and the picture was there again. All that time the board was sending the picture: the X server had the panel connected at 1080 by 1080, nothing was unplugged or plugged according to its log, and what was read back from its memory was the watch face. The app went on hearing and answering (a question at 20:40, while the panel was black). Taps cannot bring the picture back: the board is not what went dark. Nothing on the board switches the screen off: the session runs `xset s off -dpms` (`boot/aura_session.sh`), and the app's own sleep, which a tap does end, comes only by voice ("go to sleep", "good night"; `dialog/intents.py`) and was not asked for that day.

The panel's USB-C cable gives it power and carries the touch; it is in one of the board's USB sockets (`usb 1-2.3`, behind the board's own hub). **Not known: whether the panel goes dark with nothing interrupting the signal; whether it shows a picture after every start from power on; and whether a restart always leaves it blue.** One boot filmed earlier that day showed the picture from beginning to end; whether that was a restart or a start from power off was not noted. Nobody has watched the panel through any of these on purpose. Tried from the board, with nobody watching: `sudo uhubctl -l 1-2 -p 3 -a off` (the hub says it can switch each socket's power). The touch went away and was back 0.35 s later, without `-a on`; whether the panel lost its power in between is not known. The board's power meter cannot tell: it read 5.7 W before, during and after, so it does not measure what the USB sockets give. `uhubctl` is not installed by anything.

### Reporting a problem, and updates

**A problem is reported from the screen, and goes to a Telegram group.** "Report a problem" on the settings opens the report page (`aura/screen/ReportPage.qml`, phases in `face.py`: `handle`, `listening`, `typing`, `ready`, `missed`, `sending`, `sent`, `saved`):

1. The keys, and over them "Type your Telegram handle, so we can reply". Next takes a handle Telegram could have given (a letter, then letters, digits and underscores, five to 32 signs; a leading `@` is dropped); another gets "That is not a Telegram handle." until the next key.
2. With the handle in, the microphone listens for the report without the wake phrase (`report.arm`; the listener answers `report.heard` or `report.missed`). "Type it instead" stops the listening (`report.cancel`) and brings the keys.
3. What was heard or typed stands in a field of its own, 38 pixels down to 24 as it is longer, with "From @handle, with the device's recent log" under it, and three things to do: **Send** (light glass), **Again** (say it anew) and **Edit** (the keys, going on from the words as they stand). When nothing was heard: Again, or Type.
4. Send says `report.send` with the words and the handle, and `aura/device/report.py` posts them to the group with the board's name, the first line of `.deploy_stamp` and `log.txt`: the last 200 lines of the unit's log without what was said in the house (the `HEARD:`, `SAID`, `[mic]`, "Ignoring transcript" and "Woken by:" lines). Without a network the report is kept in `data/reports/` and sent at the app's next start, or after the next report that gets through ("Saved. It will be sent when the device is online.").

The wake phrase does not close the page and neither does time; back from the keys goes to the words as they were, or to listening when there are none.

- **The bot is the one the pucks that shipped already know.** Its token is one line, `TELEGRAM_BOT_TOKEN=...`, in `.env` in the repo's folder on the board (mode 0600; `ops/deploy.sh` leaves that file alone). It is on both boards since 11 December, and it is never in git, in the log or in a reply. Without it the page says "Saved" for every report.
- **The puck only sends** (`sendMessage`, `sendDocument`). Telegram gives a bot's incoming messages to one listener, and that is the bot's own service on the RTX; a puck that asked for them would take them from it.
- **Where it sends is `CHAT_ID` in `report.py`**: the group "Puck feedback", `-1005858985522` (the number in Telegram Web's address with `-100` before it). A bot cannot write to a handle, so the handle is words in the report: somebody reads it in the group and writes to that person.
- At each start the app posts "Aura is up." to the same group.
- **The glass of a page has its place in numbers.** The page's first rows stood in a `Column` that is nothing wide until one of them is shown; it was then moved 360 to the left with the rows, which were not told and went on bending the part of the backdrop they had been over. On the panel their right ends were a smear of the ring. `tools/ui/look.py` now fails when a piece of glass bends another part of the backdrop than the one under it (`NOT RIGHT: send: it bends the backdrop 360 to the right ...`), and `tests/ui/test_screen.py` goes through the page with taps and asks the same of every piece at every step.
- **Seen on the panel: only the page as it was first** (the user's two photographs of 11 December, which is how the smear and the missing prompt were found). The page as it is now has been drawn and tapped on the Mac. Not known: whether the keys can be hit with a finger, and whether a report typed at length is bearable on them.

**An update is one checked pack, and the puck does not run git.** `ops/pack_update.sh` writes `scratch/update/pack.tar` (the tree without `.git`, `.env`, `data`, `models`) and `manifest.json` (`commit`, `sha256`, `url`). The puck reads the manifest from the address in `data/update_url` (one line; absent on both boards) when the settings open (`update.look`), and offers a newer commit as an "Update" row there. A tap (`update.apply`, `aura/device/update.py`) downloads the pack beside the tree, checks the SHA-256, unpacks it (no links, no paths that lead out), moves `.env`, `data/` and `models/` across, puts the tree that ran aside as `LedgerAI.previous`, and ends the app; the unit starts it again ten seconds later (`Restart=always`) from the new tree. `boot/rollback_update.sh`, which the boot script runs first, puts the previous tree back when the new one was started once and did not get as far as the listener. **None of this has run on a board**, and nothing serves a manifest yet. Until 12 December the updater restarted the app with `sudo -n systemctl restart aura4.service`, which the app's account is not allowed: the pack would have been in place and the old code still running.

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
  → WAV bytes → in-process Whisper (faster-whisper, GPU float16)
  → Transcript text → in-process LLM (llama.cpp; 7B on the NX, or 1.5B if chosen at install)
  → Streamed sentence tokens → speaker.py
  → Pocket TTS (voice.py; Kyutai's program beside the app, on the CPU) → aplay (ALSA), each sentence played while it is being made
```

One thread reads the microphone and does everything up to the end of the recording. Whisper runs on a second thread (`listener-whisper`), begun before the recording is over ("Whisper is begun 0.3 s into the silence" below); when the recording has ended, the first thread waits for the transcript and does not read the microphone meanwhile. The sound card is asked to keep a second of unread audio (`BUFFER_S` in `aura/speech/alsa_mic.py`), so a busy moment anywhere in the app delays the listener instead of cutting a hole in a question; ALSA's default is an eighth of a second. The log says what the card gave and whenever audio was lost all the same:

```bash
ops/logs.sh unit aura4.service 500 | grep -e alsa_mic -e 'lost audio'
# [alsa_mic] Opened hw:1,0 (2ch, 16000Hz, period=512, keeps 0.99 s of unread audio)
# [listener] The microphone lost audio: the app did not read it in time
```

The second line is expected only right after a transcription that took longer than the card keeps (in the simulation, every one). Anywhere else, something held the app up for over a second. On the Orin Nano the card gave the 0.99 s, and the second line followed every transcription while Whisper was begun at the recording's end (it took 1.9 s there). Begun half a second sooner and given 24 s, it leaves the thread waiting 1.2 s, and the line still followed every transcription there (18 of 18). What is lost is sound from after the question, while she works on it. If the microphone stops answering (unplugged, say), the log says `[listener] The microphone cannot be read: ...` once, and the listener keeps trying.

**The loudspeaker** is the sound card named `UACDemoV10`, the puck's; on a board without it, the first USB sound card that plays and is not the microphone (`speaker_card` in `aura/core/config.py`, worked out when the app starts). Cards are named, never numbered: their numbers change from one boot to the next. The log says which card is used (`[volume] Set to 75% (PCM of hw:CARD=...)`). **The card is chosen once, when the app starts.** As the code reads, an app started while the Orin Nano's loudspeaker is unplugged finds no card that plays, aims at `UACDemoV10`, and stays mute after the loudspeaker is plugged in again, until the app is restarted; that has not been tried. What was seen, on 11 December: the loudspeaker was unplugged while the app ran (`usb 1-2.1: USB disconnect` in the kernel's log), and from then on `aplay` said `cannot find card 'Device'`.

Three things about the Orin Nano's loudspeaker (the card `Device`, "Jieli Technology USB Composite Device") decide how it is played to. They were measured on 11 December with the puck's own microphone beside it, the microphone's gain turned down so that it did not overload:

- **It brings its loudness up slowly each time its card is opened.** A tone played to the card reached its loudness after 0.9 s. Five sentences, each played by an `aplay` of its own as the speaker plays them, came 19 to 33 dB too quiet in their first tenth of a second, 7 to 15 dB between 0.2 and 0.4 s, and 1 to 3 dB between 0.7 and 1 s: every sentence began softly and grew loud, which is what the user heard. It does so when the card is opened, not when sound follows silence. **So the card is kept open**: `aura/speech/loudspeaker.py` has one `aplay` play silence to it from before the boot's first sound for as long as the app runs, and everything else is played beside it, through ALSA's "dmix" (`ALSA_PLAYBACK_DEVICE` is `plug:SLAVE='dmix:CARD=...,DEV=0'`). Played so, eight sentences were within 3.2 dB of what was played from their first tenth of a second, and a tone after 25 s with nothing played as well. The room at the microphone measured the same with the silence playing and without. **While the app runs the card itself (`plughw:CARD=...`) is busy**: whatever else plays to the loudspeaker has to use the same name. If the silence ends (the loudspeaker unplugged), the log says so once and it is started again every two seconds.
- **It gives little under 300 Hz, and what it makes of that sound is not the sound.** Against 1000 Hz it gave 27 dB less at 160 Hz, 17 dB less at 200 Hz, 6 dB less at 315 Hz, 5 dB more at 500 Hz and 4 to 16 dB less from 2000 to 4000 Hz. Of a tone of 250 Hz, what the microphone heard was 10 to 35 % overtones. The voice's strongest sound is there, its pitch, 140 to 230 Hz.
- **It stops following above half of full scale, and its volume control changes nothing.** A tone of 1000 Hz was given in step up to -6 dB of full scale; at -3 dB it came 1 to 2 dB short with 2.3 to 2.6 % of overtones, and at -1 dB 2.4 to 3.8 dB short with 6 to 7 %. That was the same with the card's volume control (`PCM`) at 50, 75 and 100 %, and a tone was heard at the same loudness at 30, 50, 75 and 100 %, played to the card itself or beside the silence. **So how loud Aura is, is decided by the samples alone** (`TTS_GAIN` and the speaker's settings, below), and on this card the app's volume setting does nothing. **The puck's own card (`UACDemoV10`) has not been measured in any of this**, and no microphone but the puck's was used: where it overloads or has a sound of its own, the numbers are its as well.

**How loud it is set** is a percentage of the card's own volume control, kept in the settings (`volume` in `data/app_settings.json`; 75, `TTS_VOLUME`, until the user sets it) and put on the card by `aura/speech/volume.py` alone: when the app starts, and whenever the screen asks (`volume.set`, answered at once with `volume.changed`). The card is set with `amixer` on a thread of its own, and only to the last level asked for. The boot's fades of its music end at the kept level. **On the Orin Nano's loudspeaker the card's control changes nothing** (above: a tone was as loud at 30 % as at 100 %), so there the setting is kept and shown and not heard, and the boot's fades of its music are no fades. A volume that is heard has to be made in the samples; that is not done. `speech/volume.py` itself has not run on a board.

Speech is made for that loudspeaker before it is played ("Speech out", "How the speech is made for the loudspeaker"): without the sound under 230 Hz, its loud moments turned down, at a loudness that keeps it under the level where the loudspeaker stops following. The recorded prompts in `assets/` were made with an older speaker, which cut the tops of the loud syllables off, and still have flat tops in the files.

**Speaking over Aura does not stop her; that is switched off** (`BARGEIN_ENABLED` in `aura/speech/listener.py`). On the Orin Nano she took her own voice for the user's and stopped mid-answer, 2 of 11 answers in one count and at least twice more after (`[listener] BARGE-IN detected` with nobody speaking). An answer is now stopped by nothing but its end; "Stop." reaches her only before she starts.

**The microphone does not take Aura's voice out of what it hears, because the app does not give it her voice.** The XVF3800 cancels the sound that is played through its own USB output (the left channel is its reference), and the app plays to another sound card, the loudspeaker's. Measured on the Orin Nano with the loudspeaker beside the microphone, while a recorded prompt played: channel 0 at -11.5 dB with its loudest samples at full scale; with the same sound played to `plughw:CARD=Array,DEV=0` at the same moment, -63 to -66 dB in three goes. Her voice reached the microphone 18 ms after the reference. Channel 1 is not the raw microphone the old rule took it for: the microphone reports it as `AUDIO_MGR_OP_R MUX_AEC_RESIDUALS[7] 3`, which XMOS's guide describes as "AEC residuals for the specified microphone, or ASR output for the specified beam". It stayed at -9.7 dB with the reference and without, which an echo canceller's residual would not; why is not known, and the microphone's `AEC_AECCONVERGED` read 0 throughout. **Not done: playing every sound to the microphone's output as well** (speech and the recorded prompts in `speech/speaker.py`, the boot music). Until then her voice is in every recording made while she speaks, at full scale, and speaking over her cannot be told from her.

After the wake phrase, whatever Whisper is sure was said is answered, a single word included ("Yes.", "Stop.", "Thank you."). Whisper is given no prompt. What is not passed on (`why_not_answered` and the constants at the top of `aura/speech/listener.py`):

- a sound too short to be a word (`MIN_SPEECH_S`), or a recording the spectral filters call noise; neither reaches Whisper;
- a transcript Whisper itself is unsure of (`WHISPER_MIN_LOG_PROB`, `WHISPER_MAX_NO_SPEECH`);
- "you", which is what this Whisper model writes for a sound that is not a voice (`NOT_SAID_TO_AURA`, with the sounds of hesitation and the video endings Whisper is known to write over music);
- one word over and over (singing).

A recording ends when the speaker has been silent for 0.8 s (`SILENCE_TIMEOUT`), and a longer pause inside a question cuts it in two: only the first part is answered. In the simulation a pause of up to 0.9 s was kept whole and one of a second was not.

**Whisper is begun 0.3 s into the silence, and does not wait for the recording's end** (`WHISPER_BEGINS_AFTER_S` in `aura/speech/listener.py`; since 11 December). It is given the recording as far as it has come, on a thread of its own, while the microphone is read on. If the silence lasts the 0.8 s, the transcript is the one that was begun, half a second sooner than it would have been. If the speaker goes on, the log says `[listener] The speaker went on after 0.7 s of silence; what Whisper was begun on is dropped`, and Whisper is begun again 0.3 s into the next silence, on the whole recording. Three things follow:

- **Whisper hears 0.3 s of the silence a question ends with, not 0.8 s.** In the simulation 12 of the 14 transcripts of the two spoken scenarios were the same as before, and two had a capital and a question mark they had not had ("What is the deductible on my home insurance?" for "what is the deductible on my home insurance"); the encoder was given 24 s in the same runs, so which of the two changes did that is not known. **On the board, 79 of the 80 recordings were heard the same** cut where the listener begins Whisper as cut where it ends the recording, half a second later (`scratch/latency/tails.py`, with the app stopped and the app's own code and speech detector); the other had a comma where it had a full stop ("The boiler is showing F1, what do I do?").
- **A transcription that was dropped cannot be stopped, and the next one waits for it.** A question with a pause of 0.3 to 0.8 s shortly before its end is therefore transcribed later than its last silence would allow, and at worst later than before this change, by about what Whisper takes less 1.1 s: a few tenths of a second on the board. On the Mac, where Whisper takes four seconds, the question with a pause of 0.7 s in it had Whisper begun 2.5 s after its last word instead of 0.5 s (and its transcript 6.7 s after, against 7.3 s before the change). On the Orin Nano what was begun was dropped in 4 of 18 questions (two with a pause of 0.75 s in the question, two where the recording began with the end of the wake phrase), and none of the four transcripts came later than the others.
- A sound too short or too quiet to be passed on is not given to Whisper early either, and muting or Aura speaking drops what was begun.

In the simulation Whisper was begun 0.37 to 0.54 s after the last word of 13 questions (the listener takes the speaker for silent a little after the last word ends), where the recording ended 0.9 to 1.0 s after it. On the Orin Nano the transcript was ready 2.3 s after the question's last word where it had been ready after 3.0 s ("Measured on the Orin Nano before and after" below).

**How long the user waits for an answer**, from the end of the question to the answer's first word, with nothing said in between. On the Orin Nano with the 1.5B model and the voice of "Speech out", on 11 December, questions played through the puck's own loudspeaker:

- **With no documents on the board**, "What is the capital of France?" was answered after 4.6 s (asked once). With the voice before (Piper) the same question took 4.8, 5.2 and 5.3 s, and one whose answer began with a long sentence (170 characters) 7.6 and 8.3 s.
- **With the 20 household documents on the board**, eight questions asked twice each waited 7.2 to 10.3 s. Where it went:

| | |
|---|---|
| Until the listener takes the question for finished (`SILENCE_TIMEOUT`) | 1.0 to 1.3 s (once 2.9 s: the recording went on after the question) |
| Whisper | 1.9 to 2.1 s |
| The search for passages | 1.4 s for the first question, 1.9 to 2.9 s for the fifteen that followed another |
| Until the model has finished its first sentence (31 to 191 characters) | 1.2 to 4.2 s |
| Until the voice's first sound is played | 0.46 to 1.02 s, 0.64 s in the middle |

**Whisper takes the same time for every recording, because its encoder is always given the same length of sound: 24 seconds since 11 December, 30 before.** faster-whisper fills every recording up to 30 s with silence, and the encoder (the large model's, which the distilled model keeps whole) then takes 1.49 s of the 1.62 s a transcription takes; the decoder takes 0.09 s. So a one-word answer costs what a long question costs. Measured on the Orin Nano on 11 December with the app stopped, in its 25 W mode (GPU at 918 MHz), on 80 recordings of 40 questions (five macOS voices, played through the puck's loudspeaker into its microphone, each twice) and three of noise:

| How the model is run | A recording took | What was heard |
|---|---|---|
| int8, as until then (CTranslate2 runs that as int8_float16 on this GPU) | 1.73 s | 4 of the 40 sentences wrong, the same both times ("insured" as "in shock", "Marta" as "Martin", "jury" as "jewelry", "residents'" as "residence") |
| int8_float32 | 1.95 s | the same as int8 for all 83 |
| float16, as the app ran it until the encoder was given less | 1.60 s | the same as int8 for all 83 |
| float32 | | does not fit in the memory, with the app stopped |
| float16, the encoder given 28 or 26 s | 1.37 s, 1.36 s | the same for all 83 |
| **float16, 24 s, as now** | **1.25 s** | the same for all 83 |
| float16, 22 s | 1.13 s | the room with nothing said is heard as "Thank you." instead of "you", which the listener does not pass on |
| float16, 20 s | 0.59 s | that, and one more sentence of the 80 wrong ("He wrote Pride and Prejudice." for "Who wrote Pride and Prejudice?") |
| float16, 15 s; 10 s | 0.46 s; 0.30 s | 16 and 49 of the sentences wrong: most are written twice |

- **float16 is what the app runs since**: `COMPUTE_TYPE` in `aura/speech/whisper_engine.py`. Inside the app it is less of a gain than alone: twelve questions took 1.73 to 1.88 s, 1.78 s in the middle, where four asked just before took 1.88 to 1.89 s. Whisper loads in 2.8 s instead of 4.5 s, the boot is two seconds shorter, and the app holds about 0.2 GB more.
- **The encoder is given 24 s, which the user chose on 11 December** (`ENCODER_WINDOW_S` in `aura/speech/whisper_engine.py`): a third of a second saved with nothing heard differently. 20 s would save a second and changed one sentence in 80, and 22 s is where the model began to hear differently. The model was trained on 30 s, so this is not how it is meant to be run. faster-whisper has no setting for it (`chunk_length` cuts the audio there and still fills each piece up to 30 s), so when the model is loaded the engine replaces the function faster-whisper fills a recording with (`pad_or_trim` in `faster_whisper.transcribe`); with a faster-whisper that has no such function the log says so and the encoder is given 30 s. The log says which at every load: `[whisper_engine] Loading ... (float16, the encoder is given 24 s)...`. A recording longer than 24 s is transcribed in pieces (the listener ends a recording at 15 s). Inside the app on the Orin Nano a transcription takes 1.38 to 1.57 s, 1.53 s in the middle, where it took 1.74 to 1.85 s (18 questions each); alone, with the app stopped, 1.25 s. On the Mac's processor six recordings took 3.8 to 4.2 s instead of 5.0 to 5.8 s, with one transcript different by its full stop ("turn yourself off.").
- **Holding the GPU's clock at its top changes little**: 1.64 s against 1.68 s for a recording that follows three seconds of rest (the clock was under 900 MHz for 7 % of the transcription).
- **What this does not show**: the voices are synthetic, and the round played quietly reached Whisper as loud as the other (the microphone evens the level out), so nothing here was hard to hear. The three recordings of noise went straight to Whisper, past the listener's own check for speech; a hum was heard as "Ah." and music as "Thank you." at every precision.

The recordings and the scripts are on the Orin Nano in `~/whisper_try`.

**The search takes 1.4 s on the board for a question, and twice that for one that follows others** (it is then searched for a second time, together with the questions before it). On the Mac a search takes 0.03 s. Until that day nothing had been asked on the board with documents on it, so the time was not known.

**The search itself takes 0.09 s on the board; it took 1.4 s inside the app because the screen was being drawn in Python by the same process.** Measured on the Orin Nano on 11 December beside the running app (`scratch/latency/search_try.py`, `gil_try.py`; on the board in `~/latency`): the app's own `Embedder` took 0.08 to 0.10 s for a question in a process of its own, with the app's settings for its threads, and the same with one thread or six. In that same process, beside one thread that does nothing but run Python, it took 2.1 to 2.4 s; beside one that runs Python half the time, 0.2 s. The embedding model is some hundreds of small steps, and after each of them the thread has to get Python's lock back from the other thread, which keeps it for 5 ms at a time (the interpreter's switch interval). The screen the app showed then (`aura/gui`) drew every frame in Python on the main thread, 81 to 90 ms a frame ("The screen"). With the switch interval at 1 ms the search beside the busy thread took 0.56 s, and at 0.2 ms 0.24 s (`sys.setswitchinterval`); that is not set anywhere. **The new screen is drawn by the GPU on a thread of Qt's own, without Python, and with it the search takes a quarter of a second in the app**: 0.21 to 0.31 s from the transcript to the passages for nine questions, eight of them searched for twice, where it had taken 2.5 to 2.9 s ("Measured on the Orin Nano before and after" below). The model's reply is made with a call into llama.cpp for every token, and was not held up to notice: from the passages to its first words it took 0.7 to 1.9 s with the new screen, about what it took with the old.

The model has to finish its first sentence before the speaker gets it, so that row grows with the sentence; since 11 December a long first sentence is given as far as a comma ("The first sentence in two parts" below). The voice's row does not: it plays a sentence while it is still making it (Piper made the whole first, 0.9 to 1.2 s for a short sentence and 1.7 to 2.4 s for a long one). **On the Orin NX with the 7B model** three questions without documents were answered 3.5 to 4.5 s after the recording's end ("New board"), and 15 with the household documents 7.3 to 15.0 s after the question's end, 9.8 s in the middle, with the old screen ("On the Orin NX the 7B is worth its wait" under "Documents and search"). Nothing covers the wait. The recorded phrases that did were removed (`dialog/conversation.py` above); with one, the phrase began about two seconds after the recording ended, and the answer began later than without, because it waits its turn behind the phrase. The times are in the log:

```bash
ops/run_remote.sh "journalctl -u aura4.service -n 300 --no-pager -o short-precise | grep -e 'Recording ended' -e 'whisper_engine.*s audio' -e Passages -e 'first sentence' -e 'Saying'"
# 10:54:40.467 [listener] Recording ended: 3.2s, 106 frames
# 10:54:42.524 [whisper_engine] 'What is the capital of France?' (1.88s, 3.4s audio, conf=-0.33, nsp=0.06)
# 10:54:45.413 [llm_engine] Passages: lisbon_trip.txt 0.50, edinburgh_weekend.md 0.62, edinburgh_weekend.md 0.60
# 10:54:46.715 [llm_client] first sentence to TTS (31 chars)                 (", as far as its first comma" when it is a first part)
# 10:54:47.175 [speaker] Saying "The capital of France is Paris.", begun 0.46 s after it was asked for
```

The question ended 1.0 to 1.3 s before `Recording ended`. Since Whisper is begun before that line, its own line follows it sooner than the time it names. The first word sounds when the first `Saying` line is written, which is when `aplay` is started with the beginning of the sentence: here 10:54:47.2, which is 7.9 s after the question ended. (The question followed others, and the search found it three passages about the trips.)

**The first sentence in two parts** (`FIRST_PART_CHARS` in `aura/llm/engine.py`, 30; since 11 December). When the reply's first sentence has a comma, a semicolon or a colon 30 characters in or further, with a word after it, the engine gives the sentence as far as that mark as soon as the model is past it, and the rest when the sentence is finished: "The deductible on your home insurance is 750 dollars for most claims," and then "except for storm damage, where it is 1,500 dollars.". A mark inside a number or a date ("1,500", "7:30", "March 14, 2026") is not one. Every later sentence is given whole: the model writes it while the one before is spoken. The speaker gives the voice the part with its comma and no full stop, plays 0.1 s of the half second of quiet the voice ends everything with (`PART_QUIET_S` in `aura/speech/speaker.py`), and tells the screen the sentence as far as she has come in it: the part, then the whole sentence when the rest begins to sound. The conversation keeps the sentence as one.

- **It makes less difference than the first sentence's length suggests.** Of the 227 answers to the household questions (7B, Mac), 29 have such a mark in their first sentence; for those the first words are given 37 characters sooner in the middle and 98 at the most, which the 7B model takes about a second and two and a half seconds to write on the Orin NX (some forty characters a second), and the 1.5B less. The first sentence of the others is 55 characters in the middle and has no comma that far in.
- **The rest has to be written by the time the part has been said**, or she stops in the middle of the sentence, and the app is told she has finished (`tts.finished`) and that she speaks again. In those 29 the rest is never twice as long as the part, and the model writes two and a half times as fast as the voice speaks, by the numbers above. With 20 characters in place of 30, five were over twice as long.
- **In the simulation** three of 14 answers began with a part (Mac, 7B): the pause between the part and the rest was 0.29, 0.31 and 0.42 s on the simulation's loudspeaker, where two sentences were 0.35 to 0.44 s apart, and the rest had been made 2 to 4 s before it was played.
- **On the Orin Nano** (1.5B) 9 of 18 answers began with a part, of 62 and 69 characters. The rest began to play 0.01 to 0.07 s after the part's sound had ended, which with the quiet that sound ends in is a pause of about 0.3 s, and the voice never fell behind. What it gained there is within what one answer differs from the next: the same sentence came to the speaker 3.8 to 5.2 s after the transcript as a part of 62 characters (eight times) and 4.9 to 5.4 s whole at 102 (four times).
- **Nobody has said how it sounds.** The voice said four sentences whole and in two parts on the Mac: in two parts three lasted as long as whole, within a quarter of a second, and one 8.3 s against 7.6 s. How the voice sounds across the cut (it begins the rest as it begins a sentence) can be judged by ear only. `FIRST_PART_CHARS = 0` gives the first sentence whole again.

**Measured on the Orin Nano before and after these three changes**, on 11 December: nine questions asked twice in a row each time, played through the puck's loudspeaker (the 1.5B model, the 20 household documents, the 25 W mode). Times are from the question's last word:

| | Before | After |
|---|---|---|
| The recording ended | 1.0 to 1.9 s, 1.1 s in the middle | 1.0 to 1.4 s, 1.1 s |
| Whisper took | 1.74 to 1.85 s, 1.80 s | 1.38 to 1.57 s, 1.53 s |
| The transcript was ready | 2.95 to 3.76 s, 3.04 s | 2.08 to 2.62 s, 2.29 s |
| From the transcript to the first words for the speaker (the search and the model) | 1.2 to 5.4 s, 4.1 s | 2.6 to 5.2 s, 4.0 s |
| From there to the first sound | 0.43 to 0.90 s, 0.70 s | 0.48 to 0.93 s, 0.69 s |
| **The answer began** | **4.9 to 9.4 s, 8.0 s** | **5.5 to 8.2 s, 6.8 s** |

The transcript was ready sooner for every question, by 0.75 s in the middle (0.4 to 1.5 s): that is the 24 s and Whisper begun early. The answer began sooner for 17 of the 18, by 0.1 to 2.7 s; how much of that beyond the 0.75 s is the first sentence in two parts and how much is the model writing something else from one go to the next cannot be told from 18 questions. The first question after the app's restart was the one answered later (5.5 s against 4.9 s; the search and the model took 2.6 s for it against 1.2 s). **What was left was mostly the search and the model: four seconds of the seven**, and the search was 1.4 to 2.9 s of that. These rounds were made with the old screen, which is what made the search slow ("The search itself takes 0.09 s on the board" above).

**With the new screen the answer began 3.7 to 5.3 s after the question's last word, 4.8 s in the middle** (the same nine questions asked once, an hour later, the board's code otherwise as after the three changes). The transcript was ready after 2.3 to 2.5 s as before, though Whisper took 1.70 to 1.76 s where it had taken 1.53 s: the GPU now draws the screen as well, and Whisper was begun sooner by as much. From the transcript to the first words for the speaker it took 0.9 to 2.2 s, 1.9 s in the middle, where it had taken 4.0 s; from there to the first sound 0.5 to 0.7 s. The face was drawn 60 times a second through every question, with no wait of over 0.03 s between two frames after the first. **What is left now is Whisper (1.7 s, begun 0.6 s after the last word) and the model's first words (0.7 to 1.9 s).**

**In these rounds the 1.5B model often answered a question that followed others with the answer to an earlier one**: "Who is the plumber?" and "What is the excess on the car insurance?" got "Before the trip to Lisbon, you need to renew Jonah's passport", and "Who wrote Pride and Prejudice?" got "The capital of France is Paris." That was 7 of the 18 answers before the changes and 8 after. Not looked into.

For these rounds the board got the four other files as they are committed, and its own `speaker.py` with only this change put in (the board's was from before the volume went to `speech/volume.py`). Since 16:56 that day it has the committed `listener.py` and `speaker.py`, with the new screen. The questions and the script that plays and times them are on the board in `~/latency` and in `scratch/latency/` (`ask_board.py`).

A rejection leaves the 8 seconds after the wake phrase running, so a door closing before the question does not cost the question. Every rejection is in the log with its reason and the text (`[listener] Rejected (...)`). These rules were set in the simulation, with synthetic voices and sounds; another voice in the room (a television) is answered like the user's. They have to be checked against the board's log once there is a real microphone.

### Speech out

**Aura speaks with Pocket TTS, in Olga's voice, since 11 December.** Pocket TTS (Kyutai; a model of 100 million parameters, on the CPU, 24 kHz) speaks with a voice copied from a recording. The user heard Olga's voice copied by it beside the voice the app had until then (Piper, trained on her recordings) and called it significantly better; that was on files made on the Mac. **The user heard it on the puck that day** (two films, the boot's lines and one answer): better than Piper, "but still somewhat distorted", "starting soft then getting excessively loud with some hiss at the end". What was found and changed for that is under "How the speech is made for the loudspeaker" below and "The loudspeaker" under "Audio Pipeline". **The user listened to the puck again after those changes, the same day, and said it "works great now"**; the work on the voice stopped there.

`aura/speech/voice.py` runs the model with Kyutai's own program, `pocket-tts` (Rust, no Python). The app starts it once, at boot, as a server that answers on this machine alone; it keeps the model loaded, is asked for the sound of each sentence (`POST /tts`), and gives the sound while it is still making the rest. The model is run in 8-bit numbers (`EIGHT_BIT`), as the user said to. If the program ends, the log says so and it is started again for the next sentence. What it is made of:

- **`models/pocket-tts/`**, on the board only: the program (version 3.3.0, from release v4.0.1 of `kyutai-labs/pocket-tts`), its licence, and the model's two files, `model.safetensors` and `tokenizer.json`, from `kyutai/pocket-tts-without-voice-cloning` on Hugging Face, which asks for no account. The install script fetches each and checks its checksum, and `--check` has the program say a word.
- **`voices/aura_olga.safetensors`**, in git (14.5 MB): Olga's voice, as the model keeps it. It was made once, on the Mac, from 24 seconds of her recordings (`pocket-tts export-voice`), with the model that can copy a voice, which Kyutai gives only to a Hugging Face account that has accepted its terms (the user's). The file fits this model only. The model on the board cannot copy a voice; it speaks with a file that was made.
- **`voices/pocket-tts.yaml`**, in git: Kyutai's config for the model, with the two files named by their names alone. The program is run in `models/pocket-tts/` and told not to look on the network (`HF_HUB_OFFLINE`), so nothing is fetched when the app runs.
- **The licences.** The model is CC BY 4.0, which asks for Kyutai to be named; nothing the device shows or comes with names anyone yet, and Kyutai is named only here and in `setup/install_board.sh`. The program is MIT, and its `LICENSE` is beside it. Kyutai's terms forbid copying a voice without the speaker's consent: the user has said that Olga consented to this use of her voice and was paid for it (11 December).
- **Piper is no longer used.** Its voice file is still in `voices/` (`aura_olga_29999.onnx`), so going back is a revert of one commit; `piper-tts` is off the install lists, and a board installed before still has it in its environment, unused.

`aura/speech/speaker.py` has two threads. One has the voice make the sound of each sentence, in the order they were asked for; the other plays the sounds, one `aplay` for each, and gives `aplay` a sentence's sound as it is made. So the first word of a sentence is heard before the voice has finished the sentence, and the next sentence is made while the one before it is played. The first part of a long first sentence ("The first sentence in two parts" under "Audio Pipeline") is a sound of its own, and so is the rest of that sentence.

Measured on the Orin Nano on 11 December while the app answered 16 spoken questions (the 1.5B model, 20 documents; 29 sentences, 169 s of speech). The middle column is the Piper speaker on the same board, measured earlier:

| | Piper | Pocket TTS |
|---|---|---|
| From a first sentence being asked for to its first sound | 0.9 to 1.2 s for a short sentence, 1.7 to 2.4 s for a long one | 0.46 to 1.02 s, 0.64 s in the middle, whatever its length |
| Making a second of speech | 0.17 to 0.18 s, with the app at rest | 0.28 to 0.40 s, 0.31 s over all, most of it while the LLM wrote the rest of the answer |
| From the end of one sentence's `aplay` to the start of the next one's | not measured | 0.00 to 0.06 s |
| Sentences in which the loudspeaker ran out of sound | | none of the 29 |
| Memory | 386 MB, in a process of its own | the program 423 to 564 MB (613 MB at the most); the app's process 4.4 GB; 2.3 GB of the board's memory left |

At boot the program starts in 0.8 to 1.2 s and has said its first word 1.2 to 1.4 s after it was asked for (`[voice] Started in ...`, `[speaker] The voice is ready (...)`); the welcome, 3.1 s of speech, was made in 0.9 s. If the program or the model is missing, the log says which file (`[speaker] The voice could not be started: ...`) and the app runs without a voice.

**The program gives its sound in lumps, so a sentence begins 0.2 s later than it could** (`LEAD_S`, 0.7 s). The program works out the sound from what it has made so far while it makes more. On the board the first of a sentence's sound was 0.03 to 0.4 s long; then nothing came for up to 0.86 s (0.46 s in the middle of 27 sentences); then a second or two at once. Played from the first lump, 9 of the 27 sentences ran out of sound before the second came, for up to 0.22 s: a word begun and broken off. The program has no setting for this. So a sentence begins to play when the sound there is of it and the time since its first sound came add up to 0.7 s. On those 27 that is 0.2 s later on average (0.36 s at the most) and none ran out; with 0.5 s it is 0.12 s later and four ran out, for 0.05 s at the most. The 29 sentences of the table were said with 0.7 s. When the voice falls behind all the same, the `Said` line of that sentence says for how long. The speaker works that out from what it had given `aplay` at each moment, because `aplay` does not say so itself when it plays to `plughw` (tried on the board).

**A sentence too long for the voice is given a comma** (`BREATH_CHARS`, 130 characters, in `spoken()`). The model is made for up to 50 of its tokens at a time. The program says a text sentence by sentence, and cuts a sentence of more than 50 tokens at its commas, semicolons and colons; where it finds none it says the whole, and loses its way. Measured on the Mac on sentences without a comma, written down again by Whisper: 65 tokens (198 characters) were said whole; of 90 (302 characters), 8 of the 61 words were lost or said twice; 139 became 48 seconds of sounds that are not words. The sentences of the household answers have 0.25 to 0.43 tokens a character, and 8 of 257 have more than 50 tokens, all but one with a comma in them. So a stretch of more than 130 characters without one of those marks gets a comma, before a word a speaker would take a breath at ("and", "which", "at") and as near its middle as there is one. Two things are left:

- Where the program cuts a sentence, the quiet at the cut is 0.58 to 0.68 s; where the voice itself pauses at a comma it is 0.3 to 0.4 s. **Nobody has listened to whether that is heard as a break.**
- A stretch of 50 to 55 tokens still reaches the program whole. It is said (65 were, in the trial), and the log has `[voice] pocket-tts: WARNING: Chunk has 51 tokens (max 50), generation may skip words`.

**How the speech is made for the loudspeaker** (`_ForTheLoudspeaker` in `speaker.py`, with the settings above it; "Audio Pipeline" has what the loudspeaker does). Until 11 December a sentence was multiplied by one figure and its loudest moments were held under full scale. The user heard it on the puck as distorted, soft at first and then far too loud. Measured on 123 sentences of the household answers as that speaker gave them: a quarter of the speech (5 ms at a time) had a sample over -3 dB of full scale, where the loudspeaker no longer follows, and a seventh of it was being held down at full scale, by up to 8 dB. A sentence now goes through four steps, piece by piece as the voice makes it:

1. **What the loudspeaker does not give is left out** (`LOUDSPEAKER_FROM_HZ`, 230 Hz: 31 dB less at 125 Hz, 19 at 160 Hz, 6 at 230 Hz, 0.6 at 315 Hz). That sound was the strongest in the voice, so it set how loud a sentence was taken to be and where its peaks were, and came out of the loudspeaker as overtones.
2. **Loud moments are turned down.** The voice's loudness moves more within a sentence than Olga's own: as the loudspeaker gives them, the loud tenth of a sentence's 50 ms stretches lay 24.2 dB over the quiet tenth, in her recordings 21.3 dB (Piper's voice: 21.0). What is louder than 3 dB under the level the voice's sentences come at is turned down by half of what it is over (`EVEN_OVER_DB`, `EVEN_RATIO`), from 15 to 25 ms before it, and let up at 60 dB a second (`EVEN_BACK_DB_S`). That brings the 24.2 dB to 19.2.
3. **Quiet stretches are made quieter** (`QUIET_UNDER_DB`, `QUIET_MOST_DB`). What the voice gives between words and after the last one is a breath of noise, not silence. A tenth of a second after a sentence's last sound it lay at -49 dB of full scale as it was played, and lies at -71 dB now.
4. **The loudness** is one figure for every sentence, the one that brings the level this voice's sentences come at after step 1 (`VOICE_LEVEL`) to `_TARGET_RMS`, times `TTS_GAIN`: 5.9 in all. Of the 123 sentences 97 came within 1.5 dB of the level of the one in the middle and all within 4.2 dB, and that is how far the loudness of two sentences can differ. The loudest moment of a sentence comes to 0.76 of full scale in the middle one; 3 of the 123 had a moment that had to be held under full scale (`_PeakHolder`, as before), by half a dB. 1.2 % of the speech is over -3 dB of full scale.

As the loudspeaker gives it, the speech is 2.5 dB quieter than it was (what goes to the card is 5 dB less, half of that sound nobody heard). A text of under 30 characters ("Okay.", "Hello!") is made whole before it is played and brought to the voice's level first (`WHOLE_UNDER`), because the voice says a word or two at any level: "Okay." came 9 dB under the others and "Hello!" 8 dB over. Such a text lasts under two seconds and is made in half a second on the board. The steps keep back the last 35 to 45 ms of the sound they have been given, and what they give piece by piece is what they make of the whole; `tests/aura/test_speaker_level.py` holds that and each step. **`VOICE_LEVEL` belongs to the voice's file**: another voice, or this one made again, has to be measured again. **The filter and the level where the loudspeaker stops following belong to the Orin Nano's loudspeaker**; the puck's own has not been measured.

**What was heard of it, by the microphone only.** Five things she says were played on the Orin Nano the way they were until now and the way they are now: the soft beginning is gone ("Audio Pipeline"), and the loudest moments of three sentences came 0.6 to 3.7 dB nearer the rest of them; in how far the loudness moves otherwise the microphone showed no difference. The app on the board said its boot lines and two answers this way, the first sound 0.56 and 0.76 s after a sentence was asked for. **The user then listened on the puck and said it "works great now"** (11 December). Nothing was said of the distortion, the loudness or the hiss one by one, and it was this board's loudspeaker. The user had also heard "a drastic change in pitch"; the voice's pitch was not found to move more than Olga's own (8.6 semitones between its low and its high twentieth, 14.8 in her recordings, 5.6 in Piper's voice), and nothing was changed for it. **The "hiss at the end" the user heard is not shown by any measurement to be gone**; the user did not speak of it again. In the user's film of "The capital of France is Paris." it is where the s of "Paris" is, 0.3 s long (0.26 to 0.29 s in three makings on the Mac), and an s of this voice is no louder against its vowels than one in Olga's recordings (12 dB under, hers 10 dB); the steps above leave an s as it is and turn down only what follows the last sound.

**What lies between two sentences** is the quiet the voice ends a sentence with (0.2 to 0.6 s) and 0.15 s of silence, so that the sound card has played the last syllable before `aplay` closes it (`END_SILENCE_S`). The quiet the voice begins a sentence with (0.3 to 0.9 s) is left out. This voice's quiet lies 55 dB under its speech; the breath of noise it ends a sentence with is turned down (step 3 above). The static the user heard on the puck after each phrase was noise the Piper speaker filled its pauses with, 35 dB under the speech; that was taken out of the Piper speaker on 11 December, hours before the voice was changed, and **whether the puck is free of it now has not been said by anyone who heard it.** The recorded prompts in `assets/` and the lines in `data/voicelines/` were made the old way, with the Piper voice and the noise. None of them is played as the app is set up today: the prompts and the tour belong to the enrollment conversation, which is off, and there are no recorded lines on the board, so the boot's two lines (the introduction and the welcome) are made by the voice at each boot. `tools/regenerate_all_wavs.py` makes the recordings again in this voice; it has not been run.

**What the voice is given** is the sentence with words in place of what it reads wrongly (`spoken()` in `speaker.py`, with the rules above it). Pocket TTS reads words well and digits badly: "180 pounds" came out as "80 pounds", "4471902" lost a digit, and "$1,250.75" was said "150.75". Written in words, every one of them came out right. So no digit reaches the voice; `aura/speech/in_words.py` writes out every number, and how a number is written decides what it is said as:

| Written | The voice is given |
|---|---|
| "180 pounds", "61,480 miles" | "one hundred and eighty pounds", "sixty-one thousand four hundred and eighty miles" |
| "$1,250.75", "£84.50" | "one thousand two hundred and fifty dollars and seventy-five cents", "eighty-four pounds and fifty pence" |
| "14 March 2031", "2026-11-09" | "the fourteenth of March twenty thirty-one", "the ninth of November twenty twenty-six" |
| "7:05", "9:00", "5:00 pm" | "seven oh five", "nine o'clock", "five pm" |
| "020 7946 0143" | "zero two zero, seven nine four six, zero one four three" |
| "HL-20-883154", "RA-22017" | "H L, two zero, eight eight three one five four", "R A, two two zero one seven" |
| "The alarm code is 2749" | "The alarm code is two seven four nine" |
| "SW1A 1AA" | "S W one A, one A A" |
| "5%", "3.5", "3/4", "10-12 people" | "five percent", "three point five", "three quarters", "ten to twelve people" |
| "1500 kWh", "2 m" | "fifteen hundred kilowatt hours", "two meters" |
| "Dr. Patel", "Ms. Arden", "8 a.m. and" | "Doctor Patel", "Miz Arden", "eight am and" |

A number is said digit by digit when it has seven digits or more and no comma or point (a telephone or account number), when it follows capital letters and has three or more (a policy or membership number; not "M25" or "Q4-2025"), or when it follows the word "code", "PIN" or "combination". Four digits from 1100 to 2099 are a year ("twenty twenty-seven") unless an amount's word follows them. The words for the titles and "a.m." were found with Piper, which read "Dr. Patel" as two sentences; this voice reads them right as they are written and as they are given.

The answers of one run of the household set were given to the voice as the speaker gives them, a sentence at a time, and written down again by Whisper (on the Mac; 208 answers, 246 sentences, 19 minutes of speech). Of the 214 facts those answers have, 171 were written down as the documents write them. Of the other 43, 25 are numbers, and every one was heard as the number it is, written another way ("5550177", "447-1902", "the 9th of November", "$9", "7.05 a.m."). The other 18 are words Whisper spells another way: twelve names ("Okafor" as "Okapur", "Elena" as "Alina", "Sintra" as "Cintra"), "grey" as "gray", "noticeboard" as two words. **So no number was lost or changed. Whether the names are said right, Whisper cannot tell, and nobody has listened.**

What is not done, or not known:

- **Nobody has listened to any of it.** The pauses between the groups of a number, "Miz", "seven oh five" and where the commas go in a long sentence are choices made from what Whisper wrote down.
- A code of four digits without the word before it ("It is 2749") is said as a quantity or a year. It cannot be told from one.
- A date written with slashes is said as three numbers ("14/03/2027": "fourteen, three, twenty twenty-seven").
- A measure before the thing it measures keeps its plural: "A 24 kW boiler" is given as "A twenty-four kilowatts boiler", and "A $3.5 million house" as "A three point five million dollars house".
- "Flight BA 2490" is said as a quantity ("two thousand four hundred and ninety"), and "No. 7" and "St." are given as written.
- When the LLM fails (`llm.error`, with `[llm_client] Generation error` in the log), nothing is said, and nothing listens to that event: the user hears no answer and is not told why.
- The recorded prompts in `assets/` are played as they are, each by its own `aplay`.
- The program works with four threads on the board's six cores (its own choice), while the LLM writes the next sentence. What each costs the other was not measured apart from the times above.

**Whether Aura is speaking** is one thing: something has been asked for and has not been played to its end. `speaker.is_playing()`, `state.playing` and the two events all say that. `tts.started` goes on the bus when a sentence is asked for and nothing else is waiting, before the voice begins, so the listener has stopped listening before the first sound; `tts.finished` when the last sound has ended, or when she is stopped. `tts.sentence` goes on the bus as the sound of each sentence begins, with the sentence as the model wrote it (not as the voice is given it), for the screen to show. An answer whose next sentence is asked for before the one before has ended is one `tts.started` and one `tts.finished`. `core/state.py` used to put `tts.finished` on the bus by itself once she had been speaking for 15 seconds, which is shorter than many answers; that is gone. What it was there for is done where it can be known: an `aplay` that is still running 5 s after its sound should have ended is killed (`APLAY_PATIENCE_S`), with a line in the log, so a sound card that has stopped taking sound does not leave her speaking and the listener deaf.

**Stopping her** (`Speaker.interrupt()`: the mute button, a new question or "Stop." that arrives while she speaks, and the `bargein` event if it is switched on again) ends the sound, drops everything asked for until then, tells the voice's program to make no more of the sentence it is on, and leaves her ready for what is asked next. Measured with the Piper speaker on the Mac by muting four seconds into an answer, six times: the sentence went on for 0.10 to 0.11 s. A word or two that reaches the conversation while she speaks ("yeah", "ok") is not taken for a question and she goes on, with the sentence and with the rest of the reply.

In the log:

```bash
ops/logs.sh unit aura4.service 300 | grep -e '\[speaker\]' -e '\[voice\]' -e '\[loudspeaker\]'
# [loudspeaker] Kept awake: silence is played to plug:SLAVE='dmix:CARD=Device,DEV=0'
# [loudspeaker] The silence that keeps the loudspeaker awake ended (exit 1); it is started again every 2 s. aplay wrote: ...
# [voice] Started in 1.1 s: pocket-tts with aura_olga.safetensors, 8-bit, on port 41873 of this machine alone
# [speaker] The voice is ready (1.4 s)
# [speaker] Saying "The capital of France is Paris.", begun 0.46 s after it was asked for
# [speaker] Said 2.4 s, made in 0.74 s
# [speaker] Said 6.4 s, made in 2.21 s; the voice fell behind, and the loudspeaker had nothing to play for 0.12 s
# [speaker] Cannot say 'The boiler is in the kitchen.': ...        the voice failed on a sentence; the rest of the answer is said
# [speaker] The voice broke off after 1.2 s of 'The boiler ...': ...   what there was of the sentence is played
# [voice] The program ended (exit 1); it is started again for the next sentence. It wrote last: ...
# [speaker] aplay failed (exit 1): ...                            with what aplay wrote about it
# [speaker] aplay was still running 5 s after the sound should have ended; killed
# [speaker] Dropped degenerate output: 'GGGGGGGGGGGG'
```

A sentence that is `made in` longer than it lasts is one the voice could not keep up with.

**How it was tried, and what it is tested with.** `tests/aura/test_voice.py` runs `voice.py` against a stand-in for the program (a small server that gives sound in pieces, late, or not at all); `tests/aura/test_speaker.py` runs the speaker with a stand-in for the voice and the simulation's loudspeaker, which now begins to play as `aplay` does, when it has been given as much as its buffer holds or all there is; `tests/aura/test_in_words.py` holds the numbers. The simulation runs the real program. **The speaker's tests of timing fail on a Mac whose timers macOS has slowed** (a process started from an editor's agent while the user works in another window: `time.sleep(0.02)` took 0.09 s on 11 December; "The screen" has the same finding). They pass on the board (`~/tts-trial/venv/bin/python -m pytest tests/aura/test_speaker.py` in a copy of the repo there), and on a Mac that is not slowed.

**Why Kyutai's program and not its Python package.** Measured on the Orin Nano on 11 December, with the app running beside it, over four sentences of 2 to 12 s, each program alone:

| | For each second of speech | First sound ready after | Memory, in a process of its own |
|---|---|---|---|
| Piper, with the speaker's processing | 0.17 to 0.18 s | 0.5 to 2.1 s (the whole sentence) | 386 MB |
| Pocket TTS 4.0.1, PyTorch 2.14.1 on the CPU | 2.5 to 2.7 s | 0.6 to 0.7 s | 1.2 GB |
| the same, the model in 8-bit numbers, four threads | 1.5 s (one sentence) | 0.45 s | not measured |
| Kyutai's `pocket-tts` program 3.3.0 (Rust, no Python), as a server, 32-bit | 0.39 to 0.42 s | 0.13 to 0.19 s | 524 MB |
| the same, 8-bit (`--quantize`) | 0.29 to 0.34 s | 0.14 to 0.35 s | 402 MB |

With the Python package the first sound comes soon and the rest comes slower than it is played; more threads changed nothing with the 32-bit model. What the program has left over, in 8-bit, with other programs keeping more of the board's six cores busy (the app at rest takes 1.7 of them): with two more busy, 0.52 to 0.56 s for a second of speech; with four more, 0.72 to 0.87 s. The board's processor ran at 1.34 GHz, the most the 25 W power mode allows. **Not tried: the GPU, another power mode, and the smaller English models the program also has** (`--language english_18m_2026-10`). The trial is in `~/tts-trial` on the board (1 GB, outside the repo and the app's environment); `tts-trial/play.sh 0` plays a sentence on the puck's loudspeaker as Piper says it and then as Pocket TTS does, at one loudness.

**How well the copy is Olga's voice**, by measurement only. Three copies were made on the Mac from references of 24, 32 and 13 seconds, each several of her clips joined; the app's is the first, the one the user heard.

- **Whose voice it is**, by the speaker embedding the app's enrollment uses (resemblyzer; 1 is the same voice), against 200 of her recordings: 100 others of her recordings 0.86, the three copies 0.85 to 0.86, the Piper voice 0.77, Pocket TTS's own voice Alba 0.58, Kokoro's Heart 0.66. What the program made on the board scored 0.80 to 0.84 in 32-bit and 0.81 to 0.84 in 8-bit. The measure hears the sound of a recording as well as the speaker, so it says the copies are hers, not how good they are.
- **Whether 8-bit sounds worse than 32-bit** is for a listener to say. The user was given both as the board made them and said to go on with 8-bit.

**Olga's recordings are 60 sentences.** `wavs/` (on a developer's machine only; git and the deploy leave it out, with its list `train.txt`) has 1,500 clips, 50 minutes, 22 kHz: 60 different sentences of 2 to 9 words, each said about 25 times ("Translate this sentence into French" 43 times); 250 of the clips have "Please," in front. If the Piper voice was trained on these, it had never heard a sentence as long as the ones it was given to say; whether it was is not written down anywhere in the repo.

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
  → device/ble_server.py on the puck (started by the app when the boot is complete)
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
- `data/app_settings.json` — Runtime settings (wake word on/off, the user's name, the volume)
- `data/upload_password.txt` — The upload page's password, on the board only
- `data/upload_cert.pem`, `data/upload_key.pem` — The upload page's certificate and private key, on the board only

## Key Conventions

- **RAG**: one mode. The embedding model runs on the CPU inside the process that uses it (the app to search, the ingest to index), and the search is one numpy matrix product. No search library and no RAG service.
- **Whisper model**: `MODEL_NAME` at the top of `aura/speech/whisper_engine.py`. **The model is fixed** (`distil-whisper/distil-large-v3.5-ct2`): the user chose it as the one that hears best in his experience, and it is not to be swapped for a smaller one to save time, though it is the largest part of the wait for an answer (about 2 s of 4.4 s on the Orin Nano). How the same model is run has been measured ("Whisper takes the same time for every recording" under "Audio Pipeline"): it runs in float16 with its encoder given 24 s instead of 30 (`ENCODER_WINDOW_S`), which the user chose.
- **No containers**: Everything runs natively on Jetson via Python virtualenv. No Docker anywhere.
