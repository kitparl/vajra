---
number: 0060
title: "Stop loss: every position is closed 10% beyond its average entry"
type: decision
created: 2026-12-26
status: current
---

# Stop loss

## Why
Nothing closed a single losing position. SMA leaves on its cross, momentum decides once a day, a manual position waited for a person. The only brake was the daily loss limit (0057), which stops all trading. One BTC contract had to fall about 20% to reach it, one ETH contract more than 60%.

## What happens
| Step | Detail |
|---|---|
| Stop price | Average entry minus 10% for a long, plus 10% for a short, rounded to the tick size |
| Reached | The mark price is at or beyond the stop for 10 seconds, on fresh quotes without a break |
| Action | Core cancels the open orders of that symbol, then closes the whole position with one reduce-only MARKET order, source `STOP_LOSS` |
| Message | Alert `STOP_LOSS` (CRITICAL) with the closing price, the stop and the entry |
| Not closed | Tried again every 10 seconds; alert `STOP_LOSS_NOT_CLOSED` (CRITICAL), at most once an hour per symbol |

All other positions and strategies go on. While trading is halted the stop does nothing, because the kill switch closes everything itself. The terminal shows the price in the Positions table, column "Stop".

## Why 10%
Chosen by how often it is touched, not by profit. BTC and ETH, lowest price between entry and exit:

| | Trades | 5% | 10% | 15% |
|---|---|---|---|---|
| SMA, Feb 2024 to Dec 2026 | 30,449 | 2 | 0 | 0 |
| Momentum, same period | 90 | 28 | 6 | 2 |
| Momentum, 2016 to 2024 | 230 | 86 | 42 | 17 |

At 10% it is an emergency brake, not a part of the strategy. A stop costs about 5 USD on one BTC contract and 1.6 USD on one ETH contract. Do not tune the number on P&L. It is `vajra.stop-loss.distance` in core's `application.yml`; no strategy or model can change it.

## Decisions
- **Core watches and closes, risk approves and stores.** Works on every exchange and in paper. It does nothing while core is off.
- **Ten seconds instead of one price.** Testnet prices jump, and the history has single prints of almost -100%. If no quote arrived for more than 10 seconds, the time starts again, so two false prices before and after the laptop slept are not "10 seconds".
- **Risk lets a stop order pass whatever the size, the day's loss and the order rate are,** when it is reduce-only and only closes. Otherwise a position of 3 could not be closed with a limit of 1 contract per order. It is refused while halted.
- **A second stop order waits while the first one has no final state** (`UNKNOWN` included), so nothing is closed twice.
- **A strategy SELL is reduce-only now.** A stop and a SELL at the same moment would otherwise open a short that nobody closes. A SELL on a flat position ends `REJECTED`, `REDUCE_ONLY_WOULD_INCREASE`.
- **Momentum does not buy straight back.** After a 10% stop its rule still said "long" that night in 21 of 48 cases. When its long was closed by anything but its own SELL (stop, kill switch, or a person), it waits until the rule has said "out" once. The decision is stored as `NONE` with the reason `closed by someone else, waiting for the rule to say out`. A BUY that was refused does not count as a long and is tried again. SMA waits for its next cross anyway.

## Tested on a real stack
On a separate stack with live prices and a changed entry price:
- Long 1 BTC: closed about 10 seconds later, its resting BUY cancelled, ETH and its resting BUY untouched.
- Short 3 BTC while risk-service was stopped: refused three times, 10 seconds apart, one alert. Closed by the first try after risk-service was back.
- That closing loss was above 10 USD, so the daily loss limit then pressed the kill switch as it should.

## Runbook: going back to an older version
An older core cannot read an order with the source `STOP_LOSS`: `GET /api/v1/orders` answers 500, so the terminal cannot list orders. Positions and P&L still work. If a stop has ever closed something:
1. Start the older core.
2. As the database admin, run `update core.orders set source = 'KILL_SWITCH' where source = 'STOP_LOSS';`
3. Start the older risk-service.

When you come forward again: risk first, then core (an older risk-service refuses `STOP_LOSS`), then `update core.orders set source = 'STOP_LOSS' where source = 'KILL_SWITCH' and idempotency_key like 'stop-%';`

## Limits
- **Not a guaranteed price.** In a jump the position closes at the next price, after 10 seconds or more.
- **Nothing works while core is off or without fresh prices.** An open position without a price is reported after 5 minutes (`DAILY_PNL_UNKNOWN`, 0057). Before real money a stop order must also rest at the exchange. It can use the same distance and the same source.
- Buying more moves the average entry, and with it the stop.
- A manual SELL without "Reduce-only" at the very moment of a stop can still open a short. That short then has its own stop.
- If an unanswered stop order turns out to be filled later, the terminal shows it, but there is no second alert.
- The paper report (0056) leaves out a trade that a stop closed.
