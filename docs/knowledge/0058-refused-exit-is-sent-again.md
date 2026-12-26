---
number: 0058
title: "A SELL that core or risk refused is sent again"
type: learning
created: 2026-12-26
status: current
---

# A refused exit is sent again

## What happened
On 2026-12-26 at 08:37:18 UTC SMA sent its SELL while risk-service was restarting for the 11.0.0 update. Core refused the order (`RISK_CHECK_FAILED`, fail closed). The paper long stayed open until it was closed by hand 16 minutes later. In total 7 strategy SELLs were refused this way since 2026-11-28. While a long is stuck, new BUYs are skipped too.

## Cause
0048 closes a long late only when the strategy's last signal is a BUY. As soon as a SELL is sent the last signal is a SELL, and nobody looked at what became of it. 0048 listed this as a limit.

## Decisions
- **Ask core what became of the SELL.** If the last signal is a SELL, the long is still open and the trend is still down, signal-service reads the order with `GET /api/v1/orders/by-signal` (0056). It sends a new SELL when the order ended as `RISK_REJECTED`, `REJECTED`, `CANCELLED` or `EXPIRED` and nothing was filled.
- **In doubt, do nothing.** No order yet, an order that can still fill (`UNKNOWN` included), a partly filled one, or no answer from core: no new SELL. Selling twice would open a short.
- **At most one try in 5 minutes.** While risk-service is down or trading is halted every try is refused as well; a try each minute would fill the order list and send an alert each time.
- **The fix is in signal-service, not in core.** Core still handles one signal once, and a refusal stays final and stored. Each try is a new signal with its own order, so the history shows all of them.
- **A refused BUY is still never sent again** (0043, 0048).

## Check on a real stack
Separate Compose stack on the laptop (PAPER, `SMA_FAST=3 SMA_SLOW=8`, live testnet candles, 2026-12-26). The strategy's long was open and risk-service was stopped. The SELL was refused at 09:44:29 UTC (`RISK_CHECK_FAILED`) and risk-service was started again. The next SELL went out at 09:48:34, was filled, and the position was 0. No repeated SELL followed: the next two orders were a normal BUY on a cross up (09:49:34) and its normal SELL on the cross down (09:50:34).

A first run proved nothing: `kafka-init` had not been started, so no signal reached core. A stack started by naming single services needs `kafka-init` as well.

## Limits
- The exit comes up to 6 minutes late, at the price of that moment.
- If a person closes the stuck long and later opens one by hand on the same symbol, the strategy may sell it while the trend is down. The same was already true after a BUY (0048). Trade by hand on another symbol.
- Momentum decides once a day, so its refused SELL is tried again on the next day (0053).
