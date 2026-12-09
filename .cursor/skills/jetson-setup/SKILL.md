---
name: jetson-setup
description: One-time onboarding of a Jetson so this repo can control it over SSH without password prompts. Use when connecting a new or re-flashed board, or when ops/status.sh exits with code 2.
disable-model-invocation: true
---

# Jetson setup (one time per board)

Goal: `ops/status.sh` runs from the Mac with no password prompt, and `ops/deploy.sh --restart` can restart the app.

Steps marked **user** need a password typed into a real terminal. Ask the user to run them; do not attempt them yourself.

## 1. Collect

Ask the user for the board's address and username. Confirm the board is on the same network as the Mac.

The unit files and `boot/start_aura.sh` are written for an account called `ledger`, with the repo at `/home/ledger/Aura4` and the Python environment at `/home/ledger/aura-env`. If the board uses another account or folder, stop and tell the user: those paths have to be changed in the repo first.

## 2. Key and alias (Mac)

Use a key dedicated to this project. Ask the user whether it should have a passphrase; if yes, they must also run `ssh-add --apple-use-keychain ~/.ssh/ledgerai_jetson` so automated runs do not prompt.

```bash
ssh-keygen -t ed25519 -f ~/.ssh/ledgerai_jetson -C "ledgerai-jetson"   # user, if a passphrase is wanted
ssh-copy-id -i ~/.ssh/ledgerai_jetson.pub ledger@<address>             # user: asks for the board password once
```

Append to `~/.ssh/config` (create it with mode 600 if missing):

```
Host jetson
    HostName <address>
    User ledger
    IdentityFile ~/.ssh/ledgerai_jetson
    IdentitiesOnly yes
```

The alias `jetson` must match `JETSON_SSH_HOST` in `ops/jetson.conf`.

## 3. Permissions on the board (user)

Automated commands fail rather than wait for a password, so the board user needs to restart the two units without one:

```bash
sudo visudo -f /etc/sudoers.d/ledgerai
```

Sudoers line, limited to what `ops/deploy.sh --restart` uses:

```
ledger ALL=(root) NOPASSWD: /usr/bin/systemctl restart aura4.service, /usr/bin/systemctl restart aura-ingest.service, /usr/bin/systemctl stop aura4.service, /usr/bin/systemctl stop aura-ingest.service, /usr/bin/systemctl start aura4.service, /usr/bin/systemctl start aura-ingest.service
```

Only widen this to `NOPASSWD: ALL` if the user explicitly asks for unrestricted control.

Reading unit logs needs membership of the journal group. If `ops/logs.sh unit aura4.service` comes back empty or with a permissions hint:

```bash
sudo usermod -aG systemd-journal ledger     # log out and back in afterwards
```

## 4. First copy, model folder and units (user for the sudo lines)

Copy the code, then install what the boot path does not create by itself:

```bash
ops/deploy.sh          # from the Mac: creates ~/Aura4 on the board
```

On the board:

```bash
mkdir -p /home/ledger/Aura4/containers/llm/models
sudo ln -s /home/ledger/Aura4/containers/llm/models /models
sudo cp /home/ledger/Aura4/aura/services/aura-v2.service     /etc/systemd/system/aura4.service
sudo cp /home/ledger/Aura4/aura/services/aura-ingest.service /etc/systemd/system/aura-ingest.service
sudo systemctl daemon-reload
sudo systemctl enable aura4.service aura-ingest.service
```

The unit files are copied, not linked: a note in `aura/core/updater.py` records that a link broke after a reboot on an earlier board. Repeat the two `cp` lines and `daemon-reload` whenever a unit file changes in the repo.

Model weights are never copied by `ops/deploy.sh`. The model file named in `aura/voice/llm_engine.py` has to be placed in `containers/llm/models/` on the board by hand.

**Not covered here:** the repo has no script that builds the Python environment at `~/aura-env` (llama.cpp with CUDA, faster-whisper, PyQt5, Piper and the rest). Until that environment exists the units cannot start and `ops/status.sh` exits 1. Tell the user this plainly instead of guessing at install commands.

## 5. Match the config

Edit `ops/jetson.conf` if the repo directory on the board or the unit names differ from the defaults.

## 6. Verify

```bash
ops/status.sh
```

- Exit 0 or 1: SSH works (1 only means a unit is not running yet).
- Exit 2: SSH still fails. Run `ssh -v jetson true` and read the error before changing anything.

Then run `ops/run_remote.sh 'sudo -n -l'` and check the output lists the `systemctl restart` commands from step 3.
