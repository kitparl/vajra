---
number: 0046
title: "Daily database backup, copy off the VPS and restore (VPS deploy part 3)"
type: decision
created: 2026-12-24
status: current
---

# Daily database backup, copy off the VPS and restore (VPS deploy part 3)

## Why
Postgres holds the orders, fills, audit trail and all shadow and paper evidence. One lost disk on the VPS would lose weeks of data. Builds on 0045.

## The parts
| File | Runs on | Does |
|---|---|---|
| `infra/vps/backup.sh` | VPS | one dump with row counts and a hash; also used before every deploy and restore |
| `infra/vps/vajra-backup.timer` | VPS | runs it daily at 02:30 UTC; a run missed while the VPS was down is made up |
| `scripts/pull-backups.sh <ssh-host>` | laptop | copies new backups to `~/vajra-backups`; `--install` runs it daily at 10:00 |
| `scripts/check-backup.sh <dump>` | laptop | proves a backup in a throwaway Postgres |
| `infra/vps/restore.sh <version> <dump>` | VPS | the real restore |

## Decisions
- **A dump and its row counts are of the same moment.** One database session exports its snapshot, `pg_dump` uses it, and the same session counts every table. On a running system, counts taken a second later would already differ.
- **A backup counts only once restored.** `check-backup.sh` compares every table. Run it before the first deploy is called done, then monthly.
- **The laptop pulls; the VPS does not push.** A broken-into VPS then holds no way into the laptop, and cannot delete the copies.
- **A stale backup is an error even if the copy worked.** No daily file from the last 36 hours means exit 1 and a macOS notification. This also notices a dead timer on the VPS.
- **A file named `*.dump` is always complete.** It gets that name last, on both sides.
- **Kept:** 14 daily files on the VPS, 30 on the laptop. A pre-deploy dump goes after 14 days, but never while the release it leads back to is still there. The laptop never deletes pre-deploy or pre-restore dumps.
- **One lock** for deploy, backup and restore. The daily backup waits up to 15 minutes; a deploy or restore refuses at once.
- **`restore.sh` builds the restored database next to the live one** and compares counts before switching names. A failure before the switch starts the services again on the untouched database. The present data is dumped first, so rows written after the backup are still in a `pre-restore` file.

## Commands
```
/opt/vajra/current/backup.sh daily                         # VPS, by hand
scripts/pull-backups.sh <ssh-host> [--install]             # laptop
scripts/check-backup.sh ~/vajra-backups/<name>.dump        # laptop
/opt/vajra/current/restore.sh <version> <dump>             # VPS; asks to type RESTORE
```
Installing the timer: 0047, step 7. It must run as the user you log in with, not as root: dumps are readable only by their owner, and the laptop copies them as that user.

## Check (laptop, 2026-12-24)
- The whole rehearsal of 0045, with new backup, copy and restore scenarios, passed in 638 s. Among them: a failing `pg_dump`, a damaged file, a backup during a deploy, wrong row counts before the switch, and a restore over a migration (31 s, deploy included).
- A dump of the laptop's real database passed `check-backup.sh` in 6 s: 28 tables, 339,943 rows.
- `systemd-analyze verify` accepts both units. The launchd file is valid.
- Not tried: the timer and the launchd job really firing, a real SSH link, and a restore whose version then fails its checks (the previous database should stay as `vajra_old`).

## Limits
- Up to 24 hours of data is lost if the VPS dies. Enough for PAPER; look at it again before live.
- Dumps are not encrypted. They hold orders and the login audit, no passwords or API keys.
- `.env` is not in any backup. Pranshu keeps it in a password manager; without it a new VPS cannot be set up.
- Kafka and Redis are not backed up. After a restore, core can resend events that were unsent at the time of the dump; old signals are refused by age (0030).
