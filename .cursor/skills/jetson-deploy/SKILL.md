---
name: jetson-deploy
description: Deploy this repo to the Jetson over SSH - copy code, rebuild Docker services, restart the app and verify health. Use when the user asks to deploy, push changes to the board, rebuild a container on the Jetson, or test a fix on the device.
---

# Jetson deploy

`ops/deploy.sh` copies the working tree (committed or not) to the board and writes `.deploy_stamp` there with the commit, branch and any uncommitted files.

## Workflow

1. **Check the code**: `ops/check.sh`. Stop if it exits 1; do not deploy code that fails it.
2. **Check the board**: `ops/status.sh`. Stop if it exits 2.
3. **Preview**: `ops/deploy.sh --dry-run`. Read the list; it should contain only files you expect.
4. **Deploy** with the smallest option that makes the change take effect:

   | Change | Command |
   | --- | --- |
   | Code inside a Docker service | `ops/deploy.sh --build <service>` (repeat `--build` for several) |
   | The main app or natively run code | `ops/deploy.sh --restart` |
   | Files only, nothing running needs them yet | `ops/deploy.sh` |

5. **Verify**: with `--build` or `--restart` the script waits for every health check and exits 1 if any stays DOWN. On failure, fetch logs with `ops/logs.sh` before changing anything.
6. **Report** the deployed commit, whether it had uncommitted changes, and the health result.

## Rules

- A plain `ops/deploy.sh` does not change running services. Never report a fix as live after a copy-only deploy.
- `--delete` removes files on the board that no longer exist in the repo. Run it with `--dry-run` first and show the user the `*deleting` lines before running it for real.
- Never copied or deleted: `.env` files, model weights, `.git` (`ops/deploy.exclude`). `data/` only gains files the board lacks; the board's runtime state is never overwritten.
- Results measured on a deploy with uncommitted changes are not reproducible from git. Commit, redeploy and re-run before recording a result as final.
