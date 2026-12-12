---
name: bug-loop
description: Fix a bug seen on the Jetson end to end - capture evidence, reproduce, fix, deploy, re-run the reproduction, commit. Use when the user reports an error, pastes a device log, or asks to debug or fix behaviour on the board.
---

# Bug loop

**Only the lead agent deploys and restarts the app on a board** (CLAUDE.md, "One agent leads"). If you are not the lead, do the steps that read the board and the ones on the Mac, commit the fix, and ask the lead in your report (`scratch/reports/`) to deploy it and re-run the reproduction.

A bug is fixed only when the same reproduction that failed now passes on the board.

## 1. Capture

```bash
ops/status.sh                          # deployed commit, memory, which units are active
ops/logs.sh unit aura4.service 300     # or: unit aura-ingest.service, file <path>
```

Note the deployed commit from the status output. If it differs from local `HEAD`, the log may come from different code than you are reading.

## 2. Reproduce

Find one way to show the failure on the board and save the failing output. Whisper and the LLM run inside `aura.py`, so there is no HTTP endpoint to call. Use whichever applies:

- **A command.** A script run with the board's Python, for example:

  ```bash
  ops/run_remote.sh '~/aura-env/bin/python3 <script>.py'
  ```

  A script that loads the LLM or Whisper needs the memory the app is using. Stop the app first (`ops/run_remote.sh 'sudo -n systemctl stop aura4.service'`) and start it again afterwards.

- **A spoken phrase or a dropped file.** When the bug only shows in the running app, ask the user to say the exact phrase or send the exact file, then capture `ops/logs.sh unit aura4.service 300` (or `aura-ingest.service`). Record the phrase or file so it can be repeated word for word.

If the bug cannot be reproduced, say so and stop; do not guess at a fix from the log alone without telling the user it is unverified.

## 3. Fix

Change the cause, not the symptom. Before deploying, run the local checks and tests; both must pass:

```bash
ops/check.sh
.venv/bin/python -m pytest
```

Where the failing behaviour can be shown without the board, add a test for it under `tests/` first and watch it fail.

Tunable values go in constants at the top of the relevant file. Environment variables are for API keys only.

## 4. Deploy

Follow the `jetson-deploy` skill, using `--restart` so the running process picks up the change.

## 5. Verify

Repeat the exact reproduction from step 2 and compare with the saved failing output. Then run `ops/status.sh` to confirm every unit is still active.

- Passes: continue to step 6.
- Still fails: return to step 3 with the new output. After three failed attempts, stop and report what was tried and what each attempt showed.

## 6. Commit

Commit the fix with a message that explains why the bug happened, then redeploy from the clean commit so `.deploy_stamp` shows no uncommitted changes.

## Report

State the cause, the change, and the before and after output of the reproduction. Say explicitly if any part was not run on the board, and whether the reproduction was a command or a manual step by the user.
