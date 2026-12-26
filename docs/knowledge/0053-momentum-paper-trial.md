---
number: 0053
title: "Momentum paper trial: daily orders on ETH, score on production prices"
type: decision
created: 2026-12-25
status: current
---

# Momentum paper trial

## Why
28-day momentum, long only, passed the lab narrowly (0052). It needs evidence from new days, and the path from a daily signal to a paper order needs a real test.

## Decisions (approved by Pranshu, fixed before the trial)
- **Momentum trades ETH, SMA keeps BTC.** Core nets all positions of a symbol, so two strategies on one symbol would sell each other's position. A position per strategy in core is a large change to money code; not done.
- **Two separate parts.** Paper orders on testnet prices prove the machinery. The score on Delta production prices, with fees, slippage and funding, is the evidence. Do not read paper P&L as profit: testnet prices can be false and paper pays no funding.
- **Period:** 2026-12-25 to 2027-06-25 (UTC, end not included).
- **Pass, all of:** net above zero, BTC and ETH together; also with doubled fees and slippage; at least 95% of the paper targets equal to the targets on production prices. Every day signal-service was up must have a decision; the command lists days without one and a person checks them.
- **A pass does not start live trading.** That is a separate decision.
- **Off by default** (`MOMENTUM=disabled`). Needs `TRADING_MODE=PAPER`, `STRATEGY=sma_cross` and another symbol than SMA's; otherwise it stays off with one alert. Signals are marked `paper_only`, so core refuses them outside PAPER.

## How a day works (signal-service, `momentum_runner.py`)
1. After 00:00 UTC, wait until core has a candle of today from the last 4 minutes. Core fills gaps oldest first, so everything before is there too, also after sleep.
2. A day's close is its last candle from 23:55 on. A missing close means no trade: `SKIPPED` and an alert.
3. Same `Momentum` class as the lab. Target long and no position: BUY 1 contract. Target flat and the long is ours: SELL.
4. Every decision goes to `signal.momentum_decision`, one per day, in one transaction with its signal. A restart never decides twice.
5. After downtime only the newest closed day is decided.
6. Since 0060: when something else closed momentum's long (stop loss, kill switch, a person), it buys again only after the rule has said "out" once.

## Lessons
- **The outbox measures age from the candle time and expires after 4 minutes.** A daily signal would always expire. Its `candle_time` stays empty, so age counts from when the signal was made.
- **A refused SELL must be tried again.** Column `owned` carries "this long is momentum's" from day to day until the position is closed. A long opened by hand is not ours and is never sold.
- **SELL is at most momentum's own size.** Risk refuses orders above 1 contract, so a larger SELL would be refused for ever.

## Checked (2026-12-25)
- Before the design: 178 daily decisions since 2026-08-30, 1 different between testnet and production closes.
- Main stack: first decision for 2026-12-24, close 1560.15 against 1688.35, flat, no order. A restart added none. SMA and both shadow models went on. Memory 154 of 256 MB.
- Throwaway stack with a changed close in its own database: BUY approved and filled, position 1; next day SELL filled, position 0.

## Runbook
- Decisions: `GET /api/v1/momentum/decisions` on signal-service (internal), or table `signal.momentum_decision`
- Score, laptop only, first `history_sync` (0051), then:
  `docker exec -e SIGNAL_BASE_URL=http://signal-service:8091 vajra-research-service-1 python -m research_service.strategy_lab forward`
- Before the end it shows the score and records nothing. After 2027-06-25 it records the verdict once.

## Limits
- About 10 to 12 trades in six months: weak evidence either way.
- If ETH is bought by hand on top of momentum's long, or on the day it sold, momentum takes that position for its own and sells it too.
- When the laptop sleeps at midnight the order comes later in the day than the score assumes.
- The terminal shows the decisions since 0054; the score is still the command only.
