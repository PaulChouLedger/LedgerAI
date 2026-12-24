---
name: jetson-setup
description: One-time onboarding of a Jetson - SSH access from the Mac without password prompts, then the install script that sets up packages, the Python environment, models and systemd units. Use when connecting a new or re-flashed board, or when ops/status.sh exits with code 2.
disable-model-invocation: true
---

# Jetson setup (one time per board)

Goal: `ops/status.sh` runs from the Mac with no password prompt, `setup/install_board.sh --check` on the board reports everything in place, and `ops/deploy.sh --restart` can restart the app.

Steps marked **user** need a password typed into a real terminal. Ask the user to run them; do not attempt them yourself.

`setup/install_board.sh` has been run on the Orin NX 16 GB (CLAUDE.md, "New board", has what it did there). On any other board treat its first run as a test of the script: read its output, do not assume it worked.

Every command below is for the board in `ops/jetson.conf`, the Orin NX (the `jetson-nx` alias). For another board, give it an alias of its own and a config file like `ops/jetson.conf` with `JETSON_SSH_HOST` set to that alias, and put `OPS_CONF=ops/<file>` in front of each `ops/` script.

## 1. Collect

Ask the user for the board's address and username. Confirm the board is on the same network as the Mac.

Any account name works, and the repo can sit in any folder under that account's home; nothing in the repo names either. The board must have been flashed with JetPack 6.1 or 6.2 **including the JetPack components** (CUDA). The install script checks this and refuses otherwise.

## 2. Key and alias (Mac)

Use a key dedicated to this project. Ask the user whether it should have a passphrase; if yes, they must also run `ssh-add --apple-use-keychain ~/.ssh/ledgerai_jetson` so automated runs do not prompt.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/ledgerai_jetson -C "ledgerai-jetson"   # user, if a passphrase is wanted
ssh-copy-id -i ~/.ssh/ledgerai_jetson.pub <user>@<address>             # user: asks for the board password once
```

Append to `~/.ssh/config` (create it with mode 600 if missing):

```
Host jetson-nx
    HostName <address>
    User <user>
    IdentityFile ~/.ssh/ledgerai_jetson
    IdentitiesOnly yes
```

The alias `jetson-nx` must match `JETSON_SSH_HOST` in `ops/jetson.conf`. Check with `ops/status.sh`: exit 0 or 1 means SSH works; exit 2 means it does not (run `ssh -v jetson-nx true` and read the error before changing anything).

## 3. First copy (Mac)

```bash
AURA_LEAD=1 ops/deploy.sh   # the lead only; creates ~/LedgerAI on the board (JETSON_REMOTE_DIR in ops/jetson.conf)
```

## 4. Install (user)

The tree has to be on the board first (`git clone -b main … ~/LedgerAI`, or a copy). Then one command:

```bash
ssh -t jetson-nx LedgerAI/setup/install_board.sh
```

The script asks for the sudo password, so it needs a real terminal (`-t`). There is one language model, Qwen3.5-9B for the Orin NX 16 GB, and nothing to choose.

A new Orin NX starts with half its cores off (15 W). The install sets the mode that has every core on (MAXN), starts the board again, and **continues by itself** after that start (`aura-install-resume.service`). A reboot ends the running script; that is why the resume unit is there. When the check has passed it writes `data/update_url` to the release channel if that file is not there, and starts the board again so the groups and the units take effect.

It runs four stages and then a check:

| Stage | What it does |
|---|---|
| `system` | apt packages; Whisper's GPU library (`libctranslate2.so`, checksum verified) into `/usr/local/lib`; Seeed's microphone tuning tool (`xvf_host` and two libraries, from one fixed commit, each checksum verified) into `/opt/xvf_host`, and a udev rule that lets the sound group open the microphone's USB device; a second udev rule (`/etc/udev/rules.d/71-ledgerai-usb-sound.rules`) that marks every USB sound card as not PulseAudio's (`PULSE_IGNORE`), so that the loudspeaker is free when the app starts; adds the account to the sound, GPU and journal groups and to `gpio`, whose the header's lines are (the panel's light is one, driven with the `gpiod` programs, which are among the packages); installs a sudo rule limited to start/stop/restart of the two units, and `systemctl poweroff` and `systemctl reboot`, which the app runs itself: shutdown by voice, and Restart on the screen's Shut down page (checked with `visudo` before it is installed; a board installed before 14 December gets the second when this stage is run there again, and until then the app starts itself again in the board's place); installs a polkit rule letting the account change NetworkManager settings, for the Wi-Fi page, and set the board's time zone, for the Time zone page; writes `/etc/gdm3/custom.conf` so this account is logged in at boot, which is what puts the window on the screen; installs Aura's login session (`/usr/share/xsessions/aura.desktop`: a black screen and Openbox, no desktop), chooses it for the account, and moves aside the `~/.xsessionrc` NVIDIA paints its logo with (kept as `~/.xsessionrc.before-aura`); adds `quiet loglevel=0 systemd.show_status=false vt.global_cursor_default=0` to the `APPEND` line of `/boot/extlinux/extlinux.conf` and takes `console=tty0` off it, so the boot writes nothing on the screen: not the kernel, and not NVIDIA's initial RAM disk, which writes to the console (that is then the serial port alone, also when a start fails); adds `nvme_core.default_ps_max_latency_us=0` to the same line, so the disk does not save power by itself (tried against the starts in which a read of it waits 30 s, which it did not end), and `nvme_core.io_timeout=5`, so a read the disk leaves unanswered is found after five seconds instead of thirty, from the first read of a start. All of these hold from the board's next start, and a board installed before 14 December gets them when this stage is run there again (the file as it was before the first change is kept beside it as `extlinux.conf.before-aura`). A third udev rule (`/etc/udev/rules.d/72-ledgerai-nvme-wait.rules`) puts every NVMe disk's wait at the same five seconds when udev comes to it, and the stage applies it at once: that holds without a restart, and on a board whose command line lost the word. **The fan's profile** (since 17 December): a file with NVIDIA's content and a profile `aura` in it takes the place of the link `/etc/nvfancontrol.conf` (the link is kept as `/etc/nvfancontrol.conf.before-aura`, and NVIDIA's own file is not touched), and NVIDIA's daemon is started anew with its note of the profile removed, so the fan is at full speed from a mean of 86 C of the five places it goes by, a junction of about 89.5 C (NVIDIA's own speeds up to a mean of 80 C), where NVIDIA's "quiet" holds 4000 rpm of 6000 until 94 C; up to 74 C it turns as before. It holds at once; if the daemon does not stay up with it, what was there is put back and the stage fails (CLAUDE.md, "The fan follows a profile of the install's") |
| `python` | builds `~/aura-env`; `onnxruntime-gpu` and `ctranslate2` from NVIDIA's Jetson index, `torch` (CPU build) from PyTorch's index and `llama-cpp-python` built on the board with CUDA from PyPI's source (twenty minutes the first time; the wheel is kept in `~/.cache/aura/wheels/`), all at fixed versions; the rest from PyPI; then checks every import and that the LLM and Whisper can use the GPU |
| `models` | downloads the LLM (Qwen3.5-9B, 5.7 GB), checksum verified, and removes the models of before that the app does not load any more, then the wake word model, which came with the code and is held to its checksum (nothing is downloaded for it), Tesseract's data for English, which scanned PDFs are read with (4 MB, checksum verified, into `models/tessdata/`), and the Whisper, embedding and speech-detector models. |
| `units` | fills in the unit templates for this account and folder, installs and enables them; does not start the app's. Before them it copies the update's way back out of the tree, to `/usr/local/lib/aura/update_guard`, root's (`setup/update_guard.sh`): the app's unit runs it before every start, and an update cannot add it later. And `/usr/local/lib/aura/panel_light`, root's too (`setup/panel_light.py`), which makes header pin 7 an output for the panel's light. Seven units: `aura-panel-light.service`, which runs that as root once at each boot, before the login, and is run at once by this stage (nothing is seen of it: the line is put high, which is lit; `--check` says `MISSING` on a board where the pin could not be made to drive); the two the app runs as, `xvf3800-tuning.service`, which sends the microphone its settings once at each boot, `aura-clocks.service`, which holds the processor and GPU clocks at their highest from each boot (NVIDIA's `jetson_clocks`, as root), and `aura-update-guard.timer` with the `aura-update-guard.service` it runs every two minutes, which gives up a pack of the update that is not proven in time (the timer is started at once; it does nothing on a board whose tree did not come by a pack) |

How long it takes on a real board is not yet known; the downloads are several gigabytes. Everything is also written to `~/aura-install.log` on the board.

If a stage fails, the script stops and names the stage. Read the error above that line (or `ops/logs.sh file aura-install.log 200`), fix the cause, and repeat only that stage:

```bash
ssh -t jetson-nx LedgerAI/setup/install_board.sh --stage python
```

Do not work around a failed `python` stage by installing a package by hand from PyPI. PyPI's builds of `llama-cpp-python`, `onnxruntime` and `ctranslate2` run on the CPU only, which is too slow for the app, and PyPI's `torch` brings several GB of CUDA libraries the Jetson cannot use. The versions and indexes are the settings at the top of `setup/install_board.sh`, each with the reason for its source; change them there.

## 5. Verify

```bash
ops/run_remote.sh 'setup/install_board.sh --check'    # changes nothing; exit 0 = everything in place
```

Every line must read `ok`. A full install that passes the check starts the board again itself, so the groups and the units take effect. Then, once it is back:

```bash
ops/status.sh                      # both units active
ops/logs.sh unit aura4.service 200
```

Units being active does not show that the models loaded. Look in the log for `[whisper_engine] Model loaded` and `[llm_engine] Model loaded`.

Check the LLM (CLAUDE.md, "LLM and RAG"). The settings were chosen on a Mac. On the Orin NX the 7B loaded and answered, and the 4B has since 12 December (CLAUDE.md, "LLM and RAG"):

```bash
ops/status.sh                                                               # free memory with both models loaded
ops/logs.sh unit aura4.service 400 | grep -e llm_engine -e llm_client -e degenerate
```

- The model is loaded with every layer on the GPU. `[llm_engine] Failed to load` with an out-of-memory error, or very little free memory in `ops/status.sh`, means `N_GPU_LAYERS` in `aura/llm/engine.py` has to come down from -1 (it was 24 before; the rest then run on the CPU and the first word comes later).
- What the model has read is kept from one question to the next. The user asks a long question ("tell me everything about ...") and, while it is being worked out, asks another; five times. `[speaker] Dropped degenerate output` or a nonsense answer after that means keeping it is not sound on this board; tell the user rather than working around it.
- A reply that is one letter over and over (`[llm_engine] The reply reached 150 tokens; not spoken: 'GGGG...`) is the fault of NVIDIA's llama-cpp-python build that `_wait_for_each_batch` in `aura/llm/engine.py` is there for. If it comes back, `n_batch` or the build has changed.
- Aura tells the time from the board's clock. Ask "what time is it" with the network unplugged since boot.

Check the screen (CLAUDE.md, "What is on the screen from power on"). `--check` shows the settings are in place; only eyes show what the screen does. The user watches a boot from power on and says what appears: the NVIDIA logo of the firmware is expected, then a black screen, then Aura's boot screen. Kernel text, a second NVIDIA logo, a login screen or the Ubuntu desktop are faults.

```bash
ops/run_remote.sh 'pgrep -a openbox; pgrep -c gnome-shell'             # Openbox with boot/openbox.xml, and 0: no desktop is running
ops/logs.sh unit aura4.service 300 | grep 'boot screen was drawn'      # how often, and the longest standstill
```

Check that the microphone took its settings. This has never been run against a real microphone, so read the output rather than trusting the exit code alone:

```bash
ops/logs.sh unit xvf3800-tuning.service 80                    # what the tuning did at boot; it should end with "Configuration Complete"
ops/run_remote.sh 'python3 boot/tune_xvf3800.py show'         # reads the settings back: gain control and echo cancellation should be 1
```

If the log says the microphone did not accept its settings, the usual cause is the udev rule: `ls -l /dev/bus/usb/*/*` on the board should show the microphone's device in the `audio` group. `--check` reports whether the rule, the tool and the group membership are in place, and prints a `warn` line when no Seeed device is on USB.

Check that the sound card keeps a second of unread audio for the app, and that none was lost (CLAUDE.md, "Audio Pipeline"). This has never been run on a board:

```bash
ops/logs.sh unit aura4.service 500 | grep -e alsa_mic -e 'lost audio'    # "keeps 0.99 s of unread audio"; a card that gives much less needs a look at BUFFER_S
```

Check the upload page. The app makes the page's password the first time it starts:

```bash
ops/logs.sh unit aura4.service 200 | grep '\[upload\]'      # "Listening on port 8080 (HTTPS)" and the certificate's fingerprint, or "upload page NOT started" with the reason
ops/run_remote.sh 'cat data/upload_password.txt'             # the password; give it to the user, do not paste it into files or commits
```

Then the user opens `https://<board's address>:8080` in a browser on the same network (`http://` is sent on to it). The browser warns that the certificate is not trusted, because the puck made it itself; the user chooses to continue (Chrome: Advanced, then Proceed; Safari: Show Details, then visit this website). A person is let in by the QR code or the six digits on the files page; the password is for a script. At the bottom of the page the user types their own name as their documents have it and saves it; with it Aura can answer "When does my passport expire?" from documents that name several people. `ops/logs.sh unit aura-ingest.service 50` shows the ingest picking it up. To be sure the browser reached the puck, compare the SHA-256 fingerprint in the browser's certificate details with the one in the `[upload]` log lines.

Check the documents (CLAUDE.md, "Documents and search"). None of this has been run on a board; the search was measured on a Mac. After the user has dropped a document on the upload page:

```bash
ops/logs.sh unit aura-ingest.service 50                                    # "[ingest] Indexed <file>: N passages in S s", or "Cannot use <file>: <why>"
ops/logs.sh unit aura4.service 200 | grep -e '\[search\]' -e Passages      # "[search] The index has N passages of M documents", then the passages of each question
ops/status.sh                                                               # free memory while the ingest holds the embedding model too; it gives it up a minute after the last file
```

- The ingest looks every two seconds, so "Indexed" should follow the upload within a few seconds for a short file. Note the time it gives for a long PDF: the ingest is held to two cores at low priority.
- The user asks about something in the document. `[llm_engine] Passages:` names the files the model was given, with their scores; `Passages: none` for a question the document answers means the search did not find it.
- A scanned PDF. The log says `[documents] <file>: N of N pages are pictures; their text was read with Tesseract` before `Indexed`. Note the seconds: on a Mac a page took under a second, and nobody has timed the board. `--check` has already read one line from a picture ("text recognition runs"), so a failure here is about the file. Ask about something in the scan, and about something in a table in it: a table's rows are read as lines of text there.
- The user deletes the file (`ops/run_remote.sh 'rm data/input/<file>'`) and asks again: the log says `[ingest] Forgot <file>` and the answer is that it was not found. Neither unit is restarted for this.

## Not covered by the install script

The app starts without these, but each one leaves a feature not working. Tell the user about them rather than guessing at commands. The scripts that used to do this were written for the Docker-era install and one fixed account, and have been removed; what each did is recorded here.

- **Wake word sensitivity.** The phrase is "Hey Aura", and its model comes with the code (`assets/wake_word/hey_aura.onnx`, made on 14 December; CLAUDE.md, "Wake word", says how, and what is known of it). The threshold in `aura/speech/wake_word.py` is 0.54, **the user's word of 15 December**, from eleven sayings of his at the Orin NX (soft, normal and loud; at the puck, at his usual distance and far; the app stopped, `tools/wake_word/measure_on_board.py`): ten reached 0.65 to 0.91, and one, soft and at the puck, 0.546. For the night before it was 0.6, his stopgap after a 3D printer and talk in the room woke her four times at the model's own 0.5 (first steps at 0.50 to 0.55). **What 0.54 lets in has not been measured**: the hour of step 3 is still to be run. To set it anew on the board, with the app running:
  1. After each of the next two steps, read the scores with `ops/logs.sh unit aura4.service 500 | grep wake_word`.
  2. The user says the phrase twenty times, from the places and distances the puck will be used at. Each time the log has either `Heard the wake phrase (score ..., level ...)` followed by `Its score went on to ..., ... s after it was heard` (or `Its score went no higher in the 0.64 s after it was heard`), or `Close to the wake phrase, under the threshold (score ..., level ...)`; no line at all means the score stayed under 0.2. **The number to go by is the one the score went on to** (or, for a near miss, the one in its line, which is its highest): the score in `Heard` is only that of the first step at or over the threshold as it is now, and says nothing of a higher one.
  3. An hour of television or conversation near the puck without the phrase. Every `Heard` line in that hour is a false wake, and the line after it says how high a threshold would have had to be to keep it out; the `Close` lines show how near other speech comes.
  4. Choose `THRESHOLD` under most of the scores from step 2 and over the scores from step 3, deploy, and repeat step 2. If the two groups overlap, the threshold cannot fix it; look at the `level` values first. On synthetic voices the model scored highest on quiet audio (loudest sample 0.003 to 0.01: every phrase 0.5 or more) and lowest at full scale (two thirds of them), so if `level` is mostly above 0.3, lowering `MIC_GAIN` in `aura/core/config.py` for the wake word is the thing to try, not the threshold.
  5. Questions in one breath. The user says the phrase and a question without a pause ten times ("Hey Aura, what time is it"), then `ops/logs.sh unit aura4.service 500 | grep '\[mic\]'` shows what Whisper heard. If the first word of the question is missing or cut, raise `WAKE_LEAD_FRAMES` in `aura/speech/listener.py`; if the end of the phrase is in front of the question, lower it. Check again after the wake word model changes: **with "Hey Aura" this has not been done**, but for the one such question of the simulation's `hearing`. On synthetic voices with the "Hey Jarvis" model, 8 frames gave 240 one-breath questions with no first word lost and no part of the phrase in front; in 3 of them the first word was misheard ("Watch is on my calendar").

  What is known without the board (CLAUDE.md, "Wake word", has all of it): by LiveKit's test of the model on speech it made, at 0.5 it heard 91 % of 500 sayings of the phrase and woke twice in an hour of other speech, and 23 % of 500 sayings of phrases one sound away woke it, "Hey Laura" 8 times of 23. So in step 3, have the names of the house said too ("Hey Laura", "Hey Nora"), and have what woke her on 14 December in it (the 3D printer running, people talking). At 0.6 the same test has 87 % of the phrase and 16 % of the phrases close to it, at 0.7, 81 % and 11 %, at 0.8, 74 % and 6 %.
- **Barge-in, and the microphone's echo cancellation.** Speaking over Aura does not stop her: it is switched off (`BARGEIN_ENABLED` in `aura/speech/listener.py`), because on an earlier board her own voice stopped her mid-answer. The microphone cancels only what is played through its own USB output, and the app plays to the loudspeaker's card alone (CLAUDE.md, "Audio Pipeline", has the measurements). To have it back: play every sound to `plughw:CARD=Array,DEV=0` as well, check that channel 0 stays quiet while she speaks (`arecord -D plughw:CARD=Array,DEV=0 -c 2` with `aura4.service` stopped, while a prompt plays to both cards), then switch it on with a rule on channel 0 alone and ask ten questions without speaking over her; the log should have no `BARGE-IN detected`.
- **The panel going blue or black.** Seen on an earlier board twice, after a restart of the board and after the signal was switched off and on, while the board went on sending the picture and the app went on answering; pulling the panel's USB-C plug (its power) and putting it back brought the picture back (CLAUDE.md, "The screen"). So when the panel is dark and the app answers, do that first. Still to be done with someone watching the panel: restart the board (`ssh -t jetson-nx sudo reboot`) and see whether the picture comes back by itself; start it from power off a few times; leave it running for an hour. If a restart always leaves the panel dark, the board has to give the panel its power back by itself after each start, and whether it can is not known (CLAUDE.md has what was tried).
- **Bluetooth file transfer is gone**, and is not to be set up: the server that took files by Bluetooth was taken out of the app on 12 December (CLAUDE.md, "Nothing comes by Bluetooth"). The install still puts `bluez` on the board, which nothing of the app uses now.
- **Power mode.** Nothing sets it; step 4 has the one thing the install asks of it. The Orin NX came in its 15 W mode and was put in MAXN (`nvpmodel -m 0`) on 11 December, because the user asked for the most it has; the 40 W mode is only on a board flashed with the Super configuration, which this one was not (CLAUDE.md, "New board"). `jetson_clocks` is run at every boot by `aura-clocks.service`, which the install's units stage installs (the user's decision of 11 December: on the NX it made Whisper 0.07 s faster and the LLM 6 % faster for 1.6 W more at rest). After the restart, `systemctl is-active aura-clocks.service` should say `active` and `sudo jetson_clocks --show` the clocks at their highest. Giving `nvpmodel` the Super file with `-f` changes the mode's name only (CLAUDE.md has both). The mode numbers are not the same on every board and JetPack release: `nvpmodel -q` shows the current mode, and `/etc/nvpmodel.conf` lists the ones that board has. A separate daemon for battery-powered pucks, which dropped to the 25 W mode when the supply voltage sagged, was never installed by anything and was removed; it is in git history as `aura/boot/power_manager.py`.
- **The NVIDIA logo at power on.** The install hides the kernel's text and the desktop; the logo is drawn by the board's firmware before any of that. Hiding it needs UEFI firmware rebuilt from NVIDIA's source with the logo switched off, then flashed. The six guides written for this were removed with `docs/` (they told the reader to run scripts that no longer exist); they are in git history under `docs/` before the commit that removed the folder, and were never checked on JetPack 6.

## Before a puck leaves

From the day a puck ships, nobody can reach it: everything it is to have after that comes by a tap on Update (CLAUDE.md, "Reporting a problem, and updates"). What follows is all a tap cannot bring, so it is done at the factory, on each puck, before it leaves:

1. **Flash JetPack 6.1 or 6.2 with the JetPack components** (CUDA 12.6). The firmware, the bootloader, the kernel and NVIDIA's L4T packages are never changed by a pack (`APT_NEVER_UPGRADED` in `setup/install_board.sh`: a puck that does not start after one cannot be reached). The Super flash, and the NVIDIA logo at power on, are the firmware's too.
2. **The panel's light**: the 2K resistor off the panel's board, and a wire from its pad to pin 7 of the 40-pin header (CLAUDE.md, "The panel's light is a wire to header pin 7").
3. **The install from nothing** (`setup/install_board.sh`). It sets a power mode with every core on, writes `data/update_url` as the release channel when there is none, and ends with `--check`, which says `MISSING` for the two Telegram tokens until the next step. A failed check also leaves the resume unit's sudo rule (`/etc/sudoers.d/90-aura-install-resume`), which an install that passes takes away.
4. **The bots' tokens, copied from the Mac after the install: `AURA_FACTORY=1 ops/put_env.sh --host <the board>`** (the user, 24 December: no editor on a shipped puck, so nothing is typed on the board). It takes `TELEGRAM_BOT_TOKEN` and `TELEGRAM_BACKUP_BOT_TOKEN` from this repo's `.env`, which git ignores, and writes them into the board's `.env` with mode 600, keeping that file's other lines; the tokens go over SSH's input and are never printed. It refuses the placeholder, a missing first token, and one token given twice; without the second it copies the first and warns. **Or typed over SSH** with `nano ~/LedgerAI/.env`, the two lines, then `chmod 600 ~/LedgerAI/.env` (the install brings nano, at the user's word of 24 December, 07:28). A pack does not carry them, and without them the puck tells the group nothing: no report and no word of a pack that stayed or was put back. The second bot sends everything again to a chat of its own, so a puck keeps reporting when one bot is lost or down. The install's last lines print this command, with the board's account and address filled in, whenever a token is missing. **Then the install again (`setup/install_board.sh`): it finds the rest in place, and its check passing is what starts the board again and takes the resume's sudo rule away. Nothing ships until it says "Everything is in place."**
5. **The puck takes one pack by a tap** before it leaves, and keeps it (`update.installed`, and the group is told). That proves the tap, the update file's signature and the group's word on this puck.

What a tap does bring, so none of it is the factory's: the code, the Python environment and the models, the units and the sudo, polkit and udev rules (and the removal of those a later install no longer has: `installed.list`), the system packages the install lists, an upgrade of those the pack asks for (`APT_UPGRADES`), the update's own way back (apply, the guard, the key, the restore page), the kernel's command line, and a new address for the update file (`--moved-to`).

## After a change to a unit template

`ops/deploy.sh` copies the templates but does not install them. `--check` reports when the installed unit differs from the template; `--stage units` installs it again.
