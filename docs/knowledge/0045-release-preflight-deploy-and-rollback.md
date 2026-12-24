---
number: 0045
title: "Release, preflight, deploy and rollback on the VPS (VPS deploy part 2)"
type: decision
created: 2026-12-24
status: current
---

# Release, preflight, deploy and rollback on the VPS (VPS deploy part 2)

## Why
One command must ship a version, one must deploy it or go back, and a wrong setting must stop the deploy before anything running is touched. Builds on 0044. PAPER only: preflight refuses any other mode and any Delta key.

## The three scripts
| Script | Runs on | Does |
|---|---|---|
| `scripts/release-vps.sh <ssh-host>` | laptop | builds the committed version for the VPS's architecture, sends images and a release folder; changes nothing that runs |
| `infra/vps/preflight.py` | VPS | read-only checks; prints every problem, never a secret value |
| `infra/vps/deploy.sh <version>` | VPS | preflight, database dump, switch, checks, and going back if that is safe |

```
scripts/release-vps.sh <ssh-host>                          # laptop
/opt/vajra/releases/<version>/deploy.sh <version>          # VPS; also with an older version, to go back
```

## Layout on the VPS
```
/opt/vajra/
  .env                  secrets, mode 600, written by hand
  current               symlink to the release that runs
  active/infra/         copy of its compose files; compose runs from here
  releases/<version>/   compose files, scripts, versions.env, migrations.txt
  models/shadow/        model bundles, readable by everyone (the container is not root)
  backups/              dumps, and logs of failed deploys
  history.log           one line per deploy
```

## Decisions
- **Settings are checked as compose resolves them**, not as `.env` is written, because a variable exported in the shell wins over `.env`.
- **Image tags of Postgres, Kafka and Redis travel in `versions.env`** with the release, so `.env` on the VPS holds no versions.
- **Memory rule:** available memory plus what Vajra already uses must be at least 1,900 MB. Counting only available memory would refuse every redeploy. Swap must be about 2 GB.
- **A release folder appears only when the upload is complete.** The rename is the last step.
- **One version is one commit.** A dirty tree, or the same version from another commit, is refused.
- **Health is polled per service** instead of `up --wait` (0044). After that: topics created, PAPER mode, login page, shadow model version, fresh quotes, memory below 90% of each limit.
- **A failed deploy goes back by itself only if both versions have the same migrations.** Otherwise Vajra's own services are stopped and Postgres is kept, because old code cannot be trusted on a newer schema. Paper trading stands still until someone acts.
- **Going back over a migration is refused** until the database is restored (below).
- **Old releases:** the running one, the two before it and the one it replaced are kept. A newer one is never removed, because it may be sent but not deployed yet.

## Restore
Needed only to go back over a migration. **Everything written after the dump is lost**, orders and audit trail included. `deploy.sh` prints which dump belongs to the version. Run in `bash` on the VPS, after setting:
```
OLD=<version to go back to>
DUMP=<the dump that deploy.sh named>
```
<!-- restore -->
```
cd "${VAJRA_HOME:-/opt/vajra}"
set -euo pipefail
C="docker compose -f active/infra/compose/compose.yaml --env-file .env --env-file current/versions.env"
$C stop core-service risk-service gateway-bff signal-service ui
$C exec -T postgres psql -U postgres -v ON_ERROR_STOP=1 -c 'DROP DATABASE vajra WITH (FORCE)' -c 'CREATE DATABASE vajra'
$C exec -T postgres pg_restore -U postgres -d vajra --exit-on-error < "$DUMP"
$C exec -T postgres bash -c "$(cat active/infra/postgres/init/01-roles-and-schemas.sh)"
ln -sfn "releases/$OLD" current
```
<!-- end -->
Then run `/opt/vajra/releases/$OLD/deploy.sh $OLD`. The rehearsal runs exactly this block, so change it only together with a rehearsal.

## Rehearsal
`infra/vps/test/rehearsal.sh setup`, `release`, `deploy`, then `cleanup`; about 11 minutes. A Linux container plays the VPS and the compose project is separate, so the laptop's own stack is not touched. Do not edit the script while it runs: bash reads it as it goes.

Result on 2026-12-24 (laptop, arm64): all scenarios passed. A normal deploy or rollback took 32 to 43 s, a version whose core cannot start was replaced after 46 s, and one without Delta quotes after 159 s. The "migration fails" scenario was run on its own afterwards, on a hand-made 90.0.6.

Not proven there: the real VPS's memory and speed, a real SSH link, Tailscale, and a release sent as amd64 (0044 ran amd64 images, but not through this script). The rehearsal's swap figure is faked, because Docker Desktop's VM has less than the rule asks for.

## Lessons from the rehearsal
- **Containers stay tied to the folder they were created from.** The first design ran compose through the `current` symlink. Docker stored the real release folder, so once that release was cleaned up, `kafka-init` could not start again; Postgres would be at risk after a reboot. Hence `active/`.
- **The first clean-up rule deleted a release that was sent but not deployed yet.** It kept the newest three versions, whatever was running.
- **File modes:** the script keeps dumps private with `umask 077`, which also made the mounted files unreadable for containers. Docker Desktop hides this, Linux does not. The rehearsal now checks the modes.
- **A quote check can fail because of the network.** Then the old version comes back and may fail the same check; it is left running.
