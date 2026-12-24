---
number: 0044
title: "Versioned images, amd64 builds and log rotation (VPS deploy part 1)"
type: decision
created: 2026-12-24
status: current
---

# Versioned images, amd64 builds and log rotation (VPS deploy part 1)

## Why
The live path should run 24x7 on the VPS in PAPER mode (0014). Until now own images had no version, so there was nothing to roll back to; they were built only for the laptop's arm64; and container logs could grow without limit.

## Decisions
- **Own images are `vajra/<service>:${VAJRA_VERSION:-dev}`.** `build:` stays, so laptop use is the same. A deploy sets `VAJRA_VERSION` to `current` from `docs/releases/VERSION`.
- **Build on the laptop, not on the VPS.** Maven and npm would compete with the running services and LifeOS for 4 GB.
- **Java and UI build stages run on `$BUILDPLATFORM`**, because a jar and static files are portable. Only the runtime stage is for the target. The Python image has native wheels, so all of it is built for the target under emulation.
- **Every service logs with `json-file`, 10 MB x 3 files.** Docker's default never rotates.
- `scripts/check-compose-images.sh` enforces the tag and the log limit in CI.

## Build for the VPS
Assumes the VPS is amd64; confirm with `uname -m`.
```
DOCKER_DEFAULT_PLATFORM=linux/amd64 VAJRA_VERSION=<version> \
  docker compose -f infra/compose/compose.yaml --env-file infra/compose/.env.example build
```
Part 2 puts this in a release script.

## Check (laptop, 2026-12-24)
Both sets ran in a separate compose project with throwaway passwords and volumes: all 8 containers healthy, no restarts, right architecture inside each own container, login page 200, API without login 401, mode PAPER. Building the five VPS images took about a minute with warm caches; together they are about 550 MB compressed. Speed and memory on the real VPS are not measured.

## Lessons
- **`compose up --wait` exits 1 on a full start although nothing is wrong.** It treats the one-shot `kafka-init` (exit 0) as a failure. The deploy script must wait for the health of the long-running services instead.
- **The first `up` after this change recreates every container**, because the image name and log settings changed. `SHADOW_MODEL` and `SHADOW_MODEL_HOST_DIR` must be in `.env` first, or shadow turns off (0043).
- **The laptop also loses market data while awake.** From 2026-12-21 to 24 about 43,000 quote polls failed, 88% with an untrusted TLS certificate, on each of the four working days and mostly in office hours (on 23 and 24 December about 10:30 to 18:30 IST). That looks like a network that inspects HTTPS (an office or VPN proxy); not confirmed. Do not turn off certificate checks to get around it.
