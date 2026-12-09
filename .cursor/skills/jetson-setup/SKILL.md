---
name: jetson-setup
description: One-time onboarding of a Jetson so this repo can control it over SSH without password prompts. Use when connecting a new or re-flashed board, or when ops/status.sh exits with code 2.
disable-model-invocation: true
---

# Jetson setup (one time per board)

Goal: `ops/status.sh` runs from the Mac with no password prompt.

Steps marked **user** need a password typed into a real terminal. Ask the user to run them; do not attempt them yourself.

## 1. Collect

Ask the user for the board's address and username. Confirm the board is on the same network as the Mac.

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

The alias `jetson` must match `JETSON_SSH_HOST` in `ops/jetson.conf`.

## 3. Permissions on the board (user)

Automated commands fail rather than wait for a password, so the board user needs:

```bash
sudo usermod -aG docker $USER        # run docker without sudo; log out and back in afterwards
sudo visudo -f /etc/sudoers.d/ledgerai
```

Sudoers line, limited to what `ops/deploy.sh --restart` uses:

```
<user> ALL=(root) NOPASSWD: /usr/bin/systemctl restart aura.service, /usr/bin/systemctl stop aura.service, /usr/bin/systemctl start aura.service
```

Only widen this to `NOPASSWD: ALL` if the user explicitly asks for unrestricted control.

## 4. Match the config

Edit `ops/jetson.conf` if the repo directory on the board, the systemd unit, or the service ports differ from the defaults.

## 5. Verify

```bash
ops/status.sh
```

- Exit 0 or 1: SSH works (1 only means a service is not running yet).
- Exit 2: SSH still fails. Run `ssh -v jetson true` and read the error before changing anything.

Then check `ops/run_remote.sh 'docker ps'` and `ops/run_remote.sh 'sudo -n systemctl status aura.service'` to confirm step 3.
