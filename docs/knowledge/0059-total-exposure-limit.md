---
number: 0059
title: "Total position limit: 150 USD over all symbols, unfilled orders included"
type: decision
created: 2026-12-26
status: current
---

# Total position limit

## Why
Risk-service limited each symbol to 5 contracts, but not all symbols together. With four symbols about 650 USD could be open at once. The limit per symbol also looked only at the position: resting limit orders could fill later and go past it.

## What happens
The limit is 150 USD per venue. It is the row `max_total_exposure_usd` in `risk.risk_limit`.

| Situation | Result |
|---|---|
| The order raises the exposure and the total would be above 150 USD | Refused, `TOTAL_EXPOSURE_LIMIT` |
| The order raises the exposure and a price is missing or old | Refused, `EXPOSURE_UNKNOWN` |
| The order keeps the exposure or makes it smaller | Not touched by this limit, also when the market moved the total above 150 USD |

Only that order is refused. The kill switch is not pressed, and nothing is closed.

## How it is counted
- **Worst case per symbol:** the larger of "all unfilled BUYs fill" and "all unfilled SELLs fill", in contracts, times contract value and mark price.
- **Long and short are added, not netted.** Two symbols can move against us together.
- **The limit of 5 contracts per symbol uses the same worst case now.**
- **Resting reduce-only orders do not count.** Core cancels them at the fill when they would open something.

## Decisions
- **Core counts, risk decides,** as in 0057. Core sends `openBuySize`, `openSellSize`, `contractUsd` and `otherExposureUsd` with every approval request. Risk stores them in `risk_decision`, so a decision can be repeated from its row.
- **Orders are read before positions.** A fill in between is counted twice for a moment, never missed.
- **"Closing" is judged by the worst case, not by the direction of the order.** Otherwise ten resting SELLs of 1 against a long of 1 would each pass as closing.
- **Missing fields do not make a request invalid.** The sizes count as 0 and the amounts as unknown. An older core can then still close, but not open.
- **Why 150 USD:** SMA and the momentum trial together need about 65 USD, so there is room for manual orders. Three BTC contracts were about 148 USD on this day.

## Tested on a real stack
On a separate stack with live prices:
- Two BTC filled and two ETH limit orders resting: the third BTC was refused. After cancelling the ETH orders it was filled.
- With three BTC open (147.71 USD), a new order on each of the other three symbols was refused, a short included. SELL 1 BTC worked, and then ETH was accepted.
- The kill switch closed both open positions.

| Core | Risk | Result |
|---|---|---|
| new | old | Orders work, the new limit is not applied |
| old | new | Opening refused (`EXPOSURE_UNKNOWN`), closing works |
| old | old, on the migrated database | Orders work as before |

So update core first, then risk. To go back, risk first, then core. No database step is needed.

## Limits
- Above 50,000 USD per BTC only two BTC contracts fit.
- The market can move the total above 150 USD. Nothing is closed then.
- Two orders at the same moment each count the other one, so both can be refused although one would fit.
- A SELL on a long can be refused near the limit when resting SELLs of the symbol are already larger than the long (for a short, BUYs). Cancel those orders first. The kill switch always works.
- One limit for all strategies of the venue. It is changed by a migration, not in the terminal.

## Lesson
Jackson refuses a request in which a primitive field is missing. A new `long` field in an approval request would have made every order of an older core fail, closing and kill-switch orders included. New fields in a request between services must be nullable, with a safe meaning for "missing".
