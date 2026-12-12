---
name: jetson-deploy
description: Deploy this repo to the Jetson over SSH - copy code, restart the app's systemd units and check they stay up. Use when the user asks to deploy, push changes to the board, restart the app on the Jetson, or test a fix on the device.
---

# Jetson deploy

**Only the lead agent deploys** (CLAUDE.md, "One agent leads": you are the lead only if the user told you so in your chat). If you are not, stop here: `ops/deploy.sh` refuses anything but `--dry-run`. Write what should be deployed, and to which board, in a report in `scratch/reports/` and tell the user. The lead puts `AURA_LEAD=1` in front of the commands below.

`ops/deploy.sh` copies the working tree (committed or not) to the board and writes `.deploy_stamp` there with the commit, branch and any uncommitted files. Everything on the board runs natively under systemd; there are no containers to build.

## Workflow

1. **Check the code**: `ops/check.sh`. Stop if it exits 1; do not deploy code that fails it.
2. **Check the board**: `ops/status.sh`. Stop if it exits 2.
3. **Preview**: `ops/deploy.sh --dry-run`. Read the list; it should contain only files you expect.
4. **Deploy** with the smallest option that makes the change take effect:

   | Change | Command |
   | --- | --- |
   | Code the app or the ingest service runs | `ops/deploy.sh --restart` |
   | Files only, nothing running needs them yet | `ops/deploy.sh` |

5. **Verify**: with `--restart` the script restarts every unit in `JETSON_UNITS`, waits for all of them to be active, then checks each is still up with the same process after `JETSON_SETTLE_SECONDS`. It exits 1 if a unit is not active or was restarted by systemd in that time. On failure, fetch logs with `ops/logs.sh unit <unit>` before changing anything.
6. **Confirm the models** when the change could affect loading: `ops/logs.sh unit aura4.service 400` must show `[whisper_engine] Model loaded` and `[llm_engine] Model loaded` after the restart. The deploy check cannot see this.
7. **Report** the deployed commit, whether it had uncommitted changes, the unit lines, and whether the model log lines were seen.

## Rules

- A plain `ops/deploy.sh` does not change the running app. Never report a fix as live after a copy-only deploy.
- A unit being `active` is not proof the app works. Say which of steps 5 and 6 were done.
- `--delete` removes files on the board that no longer exist in the repo. Run it with `--dry-run` first and show the user the `*deleting` lines before running it for real.
- Never copied or deleted: `.env` files, model weights, `.git` (`ops/deploy.exclude`). `data/` only gains files the board lacks; the board's runtime state is never overwritten.
- The board keeps what was deployed. The boot script never fetches code, and the app has no update checker. A newer tree arrives only when `ops/deploy.sh` copies it over SSH, or when someone on the board runs `git pull` in a clone.
- A unit template changed in the repo (`setup/units/*.service.in`) does not take effect on the board until it is installed again: `ssh -t jetson LedgerAI/setup/install_board.sh --stage units`. The same goes for a new package in `setup/requirements-board.txt`: `--stage python`.
- The checkout may hold somebody else's unfinished work (other agents edit it at the same time), and a deploy copies it all. To put a commit on the board and nothing else, deploy from a worktree of it: `git worktree add --detach /tmp/deploy_tree HEAD`, run `ops/deploy.sh` in that folder, then `git worktree remove /tmp/deploy_tree`. On 11 December a deploy from the checkout gave the Orin NX a boot script that ran a script not yet written, and the app could not start.
- Results measured on a deploy with uncommitted changes are not reproducible from git. Commit, redeploy and re-run before recording a result as final.
