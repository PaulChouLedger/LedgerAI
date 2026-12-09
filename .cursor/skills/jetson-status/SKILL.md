---
name: jetson-status
description: Check the Jetson's state over SSH - what commit is deployed, free memory, temperature, running containers and service health. Use before and after any deploy, benchmark or test run on the board, or when the user asks whether the Jetson or a service is up.
---

# Jetson status

```bash
ops/status.sh
```

| Exit code | Meaning |
| --- | --- |
| 0 | Board reachable, every health check passes |
| 1 | Board reachable, at least one service is DOWN |
| 2 | Board unreachable over SSH (see the `jetson-setup` skill) |

## Reading the output

- **deployed**: the commit on the board and whether it included uncommitted changes. If this does not match the local `git rev-parse HEAD`, the board is running different code than the repo; say so before interpreting any test result.
- **memory**: the board has about 15.6 GB shared between CPU and GPU. Report the `available` figure. A model load that needs more than is available will fail or push the board into swap.
- **tegrastats**: one sample with RAM use, CPU/GPU load and temperatures.
- **service health**: one line per entry in `JETSON_HEALTH_CHECKS` (`ops/jetson.conf`).

## Related commands

```bash
ops/logs.sh docker <compose-service> [lines]
ops/logs.sh unit <systemd-unit> [lines]
ops/logs.sh file <path-on-board> [lines]
ops/run_remote.sh '<command>'        # runs inside the repo directory on the board
```

Report what the commands printed. Do not describe a service as healthy unless its health line says UP in this run.
