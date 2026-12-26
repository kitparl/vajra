---
number: 0048
title: "A missed SELL now closes the long late instead of waiting for the next cross"
type: learning
created: 2026-12-25
status: current
---

# A missed SELL now closes the long late

## What happened
0028 listed a suspected bug: a candle skipped between two ticks loses its cross. Comparing every stored SMA 20/60 cross with the signals sent on the laptop (2026-11-28 to 2026-12-25) showed a bigger problem. After 16 of 46 BUYs the first cross down did not produce the SELL (one of the 16 is the 3/8 demo in 0028). The 2026-12-23 04:24 long should have closed at 05:12 but stayed open until 2026-12-24 17:09. While a long is stuck, new BUYs are skipped too, so paper results do not show the strategy.

## Cause
`decide` sells only on the **exact candle of the cross**, and the runner looks only at the newest final candle. Nothing remembers a cross nobody looked at. The laptop's sleep log covers two of these exits (2026-12-19 20:02 and 2026-12-23 05:12); it was asleep at both. The older ones have no sleep log, so their cause is not proven. No case was traced to tick drift, but the code had the same hole there.

The hole also applied to a restart, a cross down before the BUY had filled, and a SELL that expired in the outbox.

## Decisions
- **If the strategy's long is still open and fast is below slow, SELL now.** The new check is `SmaCross.trend_down`, next to `decide` and with the same gap rule. A long is opened with fast above slow, so fast below slow means its SELL candle has passed.
- **Only when this strategy's last signal that did not expire is a BUY.** So a SELL that is still filling is not repeated every minute, and a long opened by hand from the terminal is not closed just because the trend is down.
- **If the trend is up again after the downtime, the long is kept.** The strategy would be long there anyway.
- **A missed BUY is still never sent late** (0043). A late exit removes risk; a late entry adds it.
- **`decide` is unchanged**, so backtests and shadow give the same results as before.
- Replaying each missed candle (the fix proposed in 0028) was not chosen: it needs a stored resume point, and those signals would be older than the 4-minute limit after any real downtime.

## Checks
- Replay of the newest 60,000 real candles with every candle seen: 756 BUYs and no late exit, so normal running does not change.
- Separate Compose stack on the laptop (PAPER, `SMA_FAST=3 SMA_SLOW=8`, live testnet candles, 2026-12-25): the strategy bought at 07:07 UTC, signal-service was stopped, and the cross down passed. It was started again at 07:15:29 and sent one SELL at 07:16:38. Both orders were filled, the position was 0, and no second SELL came in the next two minutes.

## Limits
- The exit happens at the price after the downtime, not at the cross. While the service is down there is still no exit.
- Shadow assumes the exit at the cross, so paper and shadow P&L still differ for a trade that spans downtime.
- A SELL that core or risk **rejects** (for example with the kill switch on) is not repeated. It waits for the next cross down, as before. Superseded by: 0058.
