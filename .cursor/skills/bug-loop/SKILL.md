---
name: bug-loop
description: Fix a bug seen on the Jetson end to end - capture evidence, reproduce, fix, deploy, re-run the reproduction, commit. Use when the user reports an error, pastes a device log, or asks to debug or fix behaviour on the board.
---

# Bug loop

A bug is fixed only when the same reproduction that failed now passes on the board.

## 1. Capture

```bash
ops/status.sh                         # deployed commit, memory, which services are up
ops/logs.sh docker <service> 300      # or: unit <systemd-unit>, file <path>
```

Note the deployed commit from the status output. If it differs from local `HEAD`, the log may come from different code than you are reading.

## 2. Reproduce

Find one command that shows the failure on the board, for example:

```bash
ops/run_remote.sh "curl -s -X POST localhost:11434/chat-tts -H 'Content-Type: application/json' -d '{\"prompt\": \"...\"}'"
```

Save the failing output. If the bug cannot be reproduced, say so and stop; do not guess at a fix from the log alone without telling the user it is unverified.

## 3. Fix

Change the cause, not the symptom. Before deploying, check locally what can be checked:

```bash
python3 -m py_compile <changed files>
```

Tunable values go in constants at the top of the relevant file. Environment variables are for API keys only.

## 4. Deploy

Follow the `jetson-deploy` skill, using `--build <service>` or `--restart` so the running process picks up the change.

## 5. Verify

Re-run the exact command from step 2 and compare with the saved failing output. Then run `ops/status.sh` to confirm nothing else went down.

- Passes: continue to step 6.
- Still fails: return to step 3 with the new output. After three failed attempts, stop and report what was tried and what each attempt showed.

## 6. Commit

Commit the fix with a message that explains why the bug happened, then redeploy from the clean commit so `.deploy_stamp` shows no uncommitted changes.

## Report

State the cause, the change, and the before and after output of the reproduction. Say explicitly if any part was not run on the board.
