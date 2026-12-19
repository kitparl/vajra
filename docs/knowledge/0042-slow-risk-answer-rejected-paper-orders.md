---
number: 0042
title: "Slow risk answers rejected paper orders: 2 s read timeout and an alert"
type: learning
created: 2026-12-19
status: current
---

# Slow risk answers rejected paper orders

## What happened (laptop, PAPER)
From 2026-12-09 18:37 UTC (last fill) to 2026-12-19, six SMA BUY signals in a row became `RISK_REJECTED` / `RISK_CHECK_FAILED`. risk-service had **approved** every one of them. Nobody noticed, because core raised no alert.

## Cause
- core waited at most 500 ms for the approval (0024). risk-service recorded these approvals 0.65 to 1.2 s after the order was created, so core had already rejected the order (fail closed, as designed).
- It depends on how long the approval path was idle. Strategy orders that reached risk-service, 2026-11-28 to 2026-12-17:

  | Gap since the previous approval | Orders | `RISK_CHECK_FAILED` |
  |---|---|---|
  | under 30 min | 8 | 0 |
  | 30 to 100 min | 10 | 2 |
  | over 100 min | 19 | 12 |

- SMA 20/60 trades only a few times a day, so the idle case is the normal case.
- **Not established:** why the first answer after a gap is slow. Laptop sleep, swapped-out memory and cold connections are candidates. Nothing has been measured on the VPS.

## Decisions
- **Read timeout 500 ms to 2 s; connect timeout stays 500 ms** (`RiskClientConfig`). A dead risk-service still rejects fast. No usable answer within 2 s still rejects: fail closed is unchanged. The gateway's 10 s write budget covers it.
- **New core alert `RISK_CHECK_FAILED` (WARN, no throttle)**, written in the same transaction as the rejection. A real veto (for example `POSITION_LIMIT`) does not raise it, because gateway-bff already raises `LIMIT_BREACH` for those.
- **core logs the duration** of every risk check in ms, so the slow first answer can be studied.
- **Rejected options:** a keep-warm ping (new endpoint, and no help when the laptop sleeps) and a retry after a timeout (a late first approval plus the retry would use the 10/min rate window twice).

## Check on the real stack (laptop, PAPER, 2026-12-19)
Two far-from-market limit orders, both cancelled, no fill. The first, after risk-service's approval path had been idle for about 38 h and with core just restarted, was answered in **1002 ms** and accepted; the old timeout would have rejected it. The second took 92 ms. The alert was checked by integration test only, not on the running stack.

## Impact to remember
- SELL exits and kill-switch flattens pass the same gate, so this could also have blocked an exit.
- The cost of the change: if risk-service hangs, an order waits up to 2 s before it is rejected.

## Follow-ups
- **Shadow misses most entries.** Replaying SMA 20/60 over the stored candles from 2026-12-16 16:50 to 2026-12-19 gives 37 BUYs; shadow recorded 3. Candles missed while the laptop sleeps are backfilled later, but shadow looks for a BUY only on the newest candle (0036). At this rate the promotion gate (30 + 30 trades, 0037) takes months.
- Read the logged durations after some idle gaps, on the laptop and on the VPS, and find the cause of the slow first answer.
