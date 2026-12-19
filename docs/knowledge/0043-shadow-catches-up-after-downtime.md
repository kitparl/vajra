---
number: 0043
title: "Shadow catches up on entries missed during downtime"
type: learning
created: 2026-12-19
status: current
---

# Shadow catches up on entries missed during downtime

## What happened
Found in 0042: replaying SMA 20/60 from 2026-12-16 16:50 to 2026-12-19 gave 37 BUYs, but shadow had recorded 3. At that rate the promotion gate (30 + 30 trades, 0037) would take months.

## Cause
The laptop sleeps. core backfills the missing candles afterwards, oldest first, so the data is complete. Shadow checked every candle for a SELL, but only the **newest** one for a BUY, so every entry during a sleep was lost. The same applied to a candle skipped between two ticks (0028).

## Decisions
- **While flat, shadow checks every final candle since the last one it accounted for**, in order, as `run_backtest` does. One step can close a trade and record several more.
- **The resume point needs no new column.** It is the newest `coalesce(exit_decision_time, decision_time)` of this model version's rows, or the newest candle checked in memory if that is later. So it also works across a restart.
- **A first start checks only the newest candle.** Entries from before the version was deployed are never counted as evidence.
- **No lookahead:** each decision and its features read only candles up to the decision candle. `created_at` shows when the row was written, so late rows stay recognisable.
- **Catch-up limit raised from 24 h to 7 days** (`MAX_SHADOW_HISTORY`), so a weekend is covered. An open decision older than that still becomes `history_gap`. The first 4 h of a capped window have no feature history and are skipped, not recorded as `no_features`.
- **Real and paper trading are unchanged.** A missed BUY is never traded late.

## Check on the real stack (laptop, 2026-12-19)
On the first tick shadow wrote 21 missed decisions for v3 in 0.3 s. Entry and exit candles of all 22 decisions since 2026-12-17 16:03 equal an independent replay. No signal was sent. Memory 161 MiB of 256.

## Limits
- Entries missed **before** the newest row at the time of the upgrade (2026-12-16 21:02 to 2026-12-17 16:03) are not recovered.
- A restart before a version's first row loses the entries of that downtime, because there is no resume point yet.
- Redeploying an older version replays up to 7 days since its own last row, including time when another version was running.

## Lesson: shadow settings must be in `.env`
The running container had been started with `SHADOW_MODEL=enabled` and the v3 folder from the shell, not from `infra/compose/.env`. Recreating it turned shadow off without any alert, and enabling it alone loaded v1 from `models/shadow`. Put `SHADOW_MODEL` and `SHADOW_MODEL_HOST_DIR` in `.env` (0036 runbook), and check version and `enabled` in `GET /api/v1/shadow/summary` after every recreate.
