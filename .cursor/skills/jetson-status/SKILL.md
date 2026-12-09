---
name: jetson-status
description: Check the Jetson's state over SSH - what commit is deployed, free memory, temperature and whether the app's systemd units are running. Use before and after any deploy, benchmark or test run on the board, or when the user asks whether the Jetson or the app is up.
---

# Jetson status

```bash
ops/status.sh
```

| Exit code | Meaning |
| --- | --- |
| 0 | Board reachable, every unit in `JETSON_UNITS` is active |
| 1 | Board reachable, at least one unit is not active |
| 2 | Board unreachable over SSH (see the `jetson-setup` skill) |

## Reading the output

- **deployed**: the commit on the board and whether it included uncommitted changes. If this does not match the local `git rev-parse HEAD`, the board is running different code than the repo; say so before interpreting any test result.
- **memory**: the board has about 15.6 GB shared between CPU and GPU. Report the `available` figure. A model load that needs more than is available will fail or push the board into swap.
- **tegrastats**: one sample with RAM use, CPU/GPU load and temperatures.
- **units**: one line per unit in `JETSON_UNITS` (`ops/jetson.conf`), as `<unit> <state> pid <n>`. The state is systemd's own word: `active`, `inactive`, `failed` or `activating`.

`active` means the process is running. It does not show that Whisper and the LLM loaded, because a failed model load is logged and the app keeps running. To confirm the models, read the log and look for both `[whisper_engine] Model loaded` and `[llm_engine] Model loaded`:

```bash
ops/logs.sh unit aura4.service 400
```

## Related commands

```bash
ops/logs.sh unit <systemd-unit> [lines]
ops/logs.sh file <path-on-board> [lines]
ops/run_remote.sh '<command>'        # runs inside the repo directory on the board
```

Report what the commands printed. Do not describe a unit as running unless its line says `active` in this run, and do not describe the models as loaded unless the log lines above were seen in this run.
