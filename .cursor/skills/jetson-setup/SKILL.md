---
name: jetson-setup
description: One-time onboarding of a Jetson - SSH access from the Mac without password prompts, then the install script that sets up packages, the Python environment, models and systemd units. Use when connecting a new or re-flashed board, or when ops/status.sh exits with code 2.
disable-model-invocation: true
---

# Jetson setup (one time per board)

Goal: `ops/status.sh` runs from the Mac with no password prompt, `setup/install_board.sh --check` on the board reports everything in place, and `ops/deploy.sh --restart` can restart the app.

Steps marked **user** need a password typed into a real terminal. Ask the user to run them; do not attempt them yourself.

`setup/install_board.sh` has not yet been run on a real board (see step 4). Treat its first run as a test of the script: read its output, do not assume it worked.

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
Host jetson
    HostName <address>
    User <user>
    IdentityFile ~/.ssh/ledgerai_jetson
    IdentitiesOnly yes
```

The alias `jetson` must match `JETSON_SSH_HOST` in `ops/jetson.conf`. Check with `ops/status.sh`: exit 0 or 1 means SSH works; exit 2 means it does not (run `ssh -v jetson true` and read the error before changing anything).

## 3. First copy (Mac)

```bash
ops/deploy.sh          # creates ~/LedgerAI on the board (JETSON_REMOTE_DIR in ops/jetson.conf)
```

## 4. Install (user)

The script asks for the sudo password, so it needs a real terminal (`-t`):

```bash
ssh -t jetson LedgerAI/setup/install_board.sh
```

It runs four stages and then a check:

| Stage | What it does |
|---|---|
| `system` | apt packages; Whisper's GPU library (`libctranslate2.so`, checksum verified) into `/usr/local/lib`; adds the account to the sound, GPU and journal groups; installs a sudo rule limited to start/stop/restart of the two units (checked with `visudo` before it is installed) |
| `python` | builds `~/aura-env`; `llama-cpp-python`, `onnxruntime-gpu` and `ctranslate2` from NVIDIA's Jetson index and `torch` (CPU build) from PyTorch's index, all at fixed versions; the rest from PyPI; then checks every import and that the LLM and Whisper can use the GPU |
| `models` | downloads the LLM file (4.7 GB, checksum verified) and the Whisper, embedding and speech-detector models |
| `units` | fills in the unit templates for this account and folder, installs and enables them; does not start them |

How long it takes on a real board is not yet known; the downloads are several gigabytes. Everything is also written to `~/aura-install.log` on the board.

If a stage fails, the script stops and names the stage. Read the error above that line (or `ops/logs.sh file aura-install.log 200`), fix the cause, and repeat only that stage:

```bash
ssh -t jetson LedgerAI/setup/install_board.sh --stage python
```

Do not work around a failed `python` stage by installing a package by hand from PyPI. PyPI's `llama-cpp-python`, `onnxruntime` and `ctranslate2` run on the CPU only, which is too slow for the app, and PyPI's `torch` brings several GB of CUDA libraries the Jetson cannot use. The versions and indexes are the settings at the top of `setup/install_board.sh`, each with the reason for its source; change them there.

## 5. Verify

```bash
ops/run_remote.sh 'setup/install_board.sh --check'    # changes nothing; exit 0 = everything in place
```

Every line must read `ok`. A `warn` line is an optional feature that is unavailable (the line says which). Then:

```bash
ssh -t jetson sudo reboot          # user: the group changes need a new login, and the units start at boot
ops/status.sh                      # once the board is back: both units active
ops/logs.sh unit aura4.service 200
```

Units being active does not show that the models loaded. Look in the log for `[whisper_engine] Model loaded` and `[llm_engine] Model loaded`.

## Not covered by the install script

Tell the user about these rather than guessing at commands:

- **Wake word model.** The trained wake word file (`hey_orah*.onnx`) is not in git. Without it in `data/models/wake_words/` the app falls back to openWakeWord's stock phrases. `--check` prints a `warn` line for it. Put the file in `data/models/wake_words/` on the Mac and run `ops/deploy.sh`.
- **Microphone and speaker setup**: `setup/scripts/xvf3800-tuning.service` and `set-default-audio.service` are from the earlier Docker-based install and have not been adapted.
- **Screen**: automatic login to the desktop, which the app's window needs.
- **Bluetooth file transfer**: `setup/scripts/setup_ble_advertising.sh` still names the account `ledger`.

## After a change to a unit template

`ops/deploy.sh` copies the templates but does not install them. `--check` reports when the installed unit differs from the template; `--stage units` installs it again.
