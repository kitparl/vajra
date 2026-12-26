---
number: 0056
title: "Paper versus backtest report: is SMA fit for real money?"
type: decision
created: 2026-12-26
status: current
---

# Paper versus backtest report

## Why
Phase 9 (small real money) needs proof that paper does what the backtest says. Nothing compared the two.

## How to run (laptop only)
`docker exec -e SIGNAL_BASE_URL=http://signal-service:8091 vajra-research-service-1 python -m research_service.paper_report [days]`

It covers the last full UTC days, 28 without an argument, 180 at most. It only reads from core and signal-service. Every report is a row in `research.strategy_run` (phase `paper_report`), NO as well as YES.

## The verdict, fixed before the first report
All five must hold: at least 28 days; at most 1% of the candles missing; at least 90% of the backtest's trades captured; fills on average at most 2 bps worse than the next open; paper earns after fees. A YES turns nothing on. The limits are constants in `paper_match.py` and a test pins them.

## Decisions
- **Captured means the same entry candle and the same exit candle.** The right entry with another exit has its own line.
- **Paper's net covers every closed paper trade**, so a bad late exit cannot hide behind the matched ones.
- **Only the number of days can be chosen, not the dates**, so nobody can look for a good month.
- **Downtime is proven, not guessed.** The shadow book catches up after downtime and stores when it did. A crossing first looked at more than 4 minutes after its candle opened means that the service was off. This proof is checked before "already long": a position that only stayed open because the laptop slept is not the cause.
- **Three new internal GETs**, not forwarded by the gateway: core `/api/v1/orders/by-signal`, signal-service `/api/v1/signals` and `/api/v1/signals/crossings`. Orders are asked by signal id, because asking by time would miss late ones.

## First report (28 November to 25 December 2026): NO
| | |
|---|---|
| Trades of the backtest | 485 |
| Captured | 39 (8.0%) |
| Already long | 171 |
| Service off, proven | 71 |
| Refused by risk | 9 |
| Other exit | 8 |
| No signal, reason unknown | 187 |
| Fill cost | +0.34 bps |
| Matched trades, net per contract | paper -3.05 USD, backtest -4.18 USD |
| All closed trades, net per contract | paper -3.13 USD (47), backtest -36.03 USD (485) |

- **When the service runs, paper does the right thing.** Of 51 crossings since 6 December that were looked at on time, 45 became a signal. Of 75 looked at late, none did.
- **"Already long" is mostly an old bug.** Three longs stayed open for 2 to 3 days after a SELL was refused by a failed risk check. Since 3.15.1 (0048) the exit is sent late instead of never.
- **SMA loses on both sides.** Even with every trade captured the answer would be NO. More uptime makes the evidence better, not the strategy.

A separate script over the same period gave the same trades, nets and matches.

## Lessons
- `mvn …; echo $?` in the background reports success of the `echo`. Read the printed exit code before saying that a suite passed.
- Two suites that each start a Kafka container at the same time can fail on a full laptop (container exit code 126). Run them one after the other.

## Limits
- Without a shadow model there is no proof of downtime. Before 6 December the reason stays unknown.
- Filled signal orders count whatever the trading mode was. Do not mix days in another mode into a paper report.
- The backtest uses the SMA lengths that signal-service runs with today. After a change, wait until the period has only new days.
- If the paper entry filter (0040) is turned on, blocked entries show as "no signal, reason unknown".
- Paper fills come from testnet quotes. A good fill cost here says nothing about real order book depth.
- A trade closed by the stop loss (0060) or the kill switch has no SELL signal, so its loss is not in the paper numbers. Look at `core.orders` with those sources before you trust a good result. SMA never touched a 10% stop in 30,449 past trades.
- Momentum has its own trial (0053). A terminal panel is an idea for later.
