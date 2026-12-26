---
number: 0057
title: "Daily loss limit: risk-service halts trading at 10 USD"
type: decision
created: 2026-12-26
status: current
---

# Daily loss limit

## Why
Risk-service limited order size, position size and order rate, but not losses. A strategy that loses all day, or a market that falls under an open position, was stopped only by a person. Real money (phase 9) needs this first.

## What happens
The limit is 10 USD per UTC day (05:30 IST to 05:30 IST) on the venue being traded: realised, open position and fees together. It is the row `max_daily_loss_usd` in `risk.risk_limit`.

| Situation | Result |
|---|---|
| Loss reaches the limit | Risk-service presses its own kill switch: orders cancelled, positions closed, trading halted, critical alert |
| A person resumes on the same day | New positions refused (`DAILY_LOSS_LIMIT`), closing allowed, no second automatic kill |
| Next UTC day | Counting starts again; trading stays halted until a person resumes |
| P&L unknown (no fresh price, or core does not answer) | New positions refused (`DAILY_PNL_UNKNOWN`), closing allowed, no kill; one warning after 5 minutes |
| Closing not confirmed after an automatic kill | Tried again every minute until confirmed. A kill pressed by a person is never retried |

`DailyLossMonitor` checks every minute and does not wait for an order. The approval rule and the monitor share one definition of "reached" (`RiskRules.lossLimitReached`).

## Decisions
- **Core works out the P&L, risk decides.** Core owns positions and quotes and keeps `core.pnl_day` (start and newest total per venue and day). Risk reads `GET /internal/v1/daily-pnl`.
- **A day starts from the newest total of an earlier day.** Losses while the laptop was off count on the day it wakes up.
- **The P&L travels in every approval request** and is stored in `risk_decision.day_pnl`, so a decision can be repeated from its row.
- **A failed P&L calculation never blocks closing.** It is sent as unknown, outside any order transaction.
- **One automatic kill per day is remembered in `kill_switch_event`**, by the day written in the reason. The event time would be wrong for a kill stored just after midnight. Do not change the reason text without changing the query.
- **Shown P&L is rounded towards zero**, so the screen never shows a limit that is not reached.
- **Why 10 USD:** SMA's worst backtest day of the last 28 lost 6.62 USD per contract, so a normal bad day passes.
- **The terminal's Risk panel is a lazy chunk now**, like Shadow and Trials; the first download had gone above 500 kB.

## Tested on a real stack
On a separate stack with a real paper position and a shifted day start:
- Halted and closed 45 seconds after the limit was passed. Refusals as in the table; no second kill after a resume and a restart.
- Core frozen at the moment of the kill, then off for almost 7 minutes: trading stayed halted, one `DAILY_PNL_UNKNOWN` event, and the position was closed on the first check after core was back.

## Limits
- **Not a hard ceiling.** Between two checks a fast market can lose more than 10 USD.
- Core off with an open position: nobody can close it or see the loss. The warning after 5 minutes is all there is.
- One limit for all symbols and strategies of the venue. A position limit over all symbols together is the next part.
- The limit is changed by a migration, not in the terminal.

## Lessons
- Restarting risk-service while signals arrive refuses the order of that moment (`RISK_CHECK_FAILED`). On 2026-12-26 this update refused SMA's exit at 08:37 UTC. A refused SELL was not sent again (0048, Limits; fixed in 0058), so the paper long stayed open. Check for an open strategy position before restarting core or risk, and look at it again afterwards.
- A running container can outlive its image. Tag rollback images right after a release, not before the next update.
- `target/` keeps classes of renamed packages, so an incremental `test-compile` can pass when it should fail. Prove a new test by switching the rule off and watching it fail.
