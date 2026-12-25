---
number: 0051
title: "Strategy Lab part 2: seven tries compared, none passed"
type: decision
created: 2026-12-25
status: current
---

# Strategy Lab part 2: seven tries compared, none passed

> Later: 0052 judged momentum on older data and lets a pass there open the locked period too.

## Why
SMA 20/60 has no edge after costs (0050). Before training more models on it, we compared four simple kinds of strategy on production data, with rules fixed before any result was seen.

## Rules, fixed beforehand
| Strategy | Bars | Rule |
|---|---|---|
| `sma_cross` (baseline) | 1h | 20/60 cross, long only |
| `breakout` | 4h | Long above the 20-day high, out below the 10-day low; short is the mirror |
| `momentum` | 1d | Long when the close is above the close 28 days ago, otherwise short or flat |
| `mean_reversion` | 1h | Long more than 2 standard deviations below the 48-bar mean, out at the mean; short is the mirror |

- The last three run long only and long+short: seven tries. No parameter search.
- **Development period:** 2024-09-01 to 2026-06-25. **Locked period:** 2026-06-25 to 2026-12-25 (UTC, end not included).
- **Costs per side:** taker fee 0.05% and slippage 0.02%, plus Delta's real hourly funding rate.
- **Development pass, all four:** (1) net above zero on BTC and on ETH, (2) at least 3 of 4 equal parts above zero, (3) average day at least 2 standard errors above zero, (4) still above zero with fees and slippage doubled. Rules 2 to 4 look at both symbols together.
- **Locked pass:** net above zero, also with doubled costs. Each strategy may open the locked period once, and only after passing development with the same code.

## Result (2026-12-25)
Percent of one fixed position size, not compounded.

| Strategy | Mode | BTC net | ETH net | Trades BTC / ETH | Good parts | Standard errors | Doubled costs | Failed rules |
|---|---|---|---|---|---|---|---|---|
| sma_cross | long only | +0.3% | +0.1% | 148 / 146 | 2 | 0.00 | −20.4% | 2, 3, 4 |
| breakout | long only | +25.2% | −14.2% | 11 / 13 | 2 | 0.13 | +3.8% | 1, 2, 3 |
| breakout | long+short | +1.1% | +41.4% | 25 / 23 | 2 | 0.35 | +17.9% | 2, 3 |
| momentum | long only | +29.9% | +36.4% | 34 / 30 | 3 | 0.65 | +28.6% | 3 |
| momentum | long+short | +49.7% | +83.4% | 69 / 61 | 3 | 1.02 | +57.4% | 3 |
| mean_reversion | long only | −40.1% | −47.9% | 142 / 145 | 1 | −1.05 | −64.0% | all |
| mean_reversion | long+short | −38.9% | −68.2% | 307 / 305 | 0 | −0.97 | −96.4% | all |

Buy and hold over the same time (price only): BTC +3.6%, ETH −35.5%.

**None passed, so the locked period was not opened.**

## What it says
- **Hourly rules lose to costs.** SMA made about 30% before costs; fees, slippage and funding took all of it.
- **Momentum is the only one with a hint.** It fails one rule only: 1.02 standard errors is well within luck, and it is the best of seven tries, which makes luck more likely. At the same average and swings it would need about 7 years of data to reach 2.
- **Funding is a real cost for longs:** 5% to 11% over 22 months.

## How it is built
- `vajra_strategies/targets.py`: strategies name a wanted position (−1, 0, 1) after each closed bar.
- `research_service/target_backtest.py`: fill at the next open. A missing funding hour stops the run.
- `research.funding_rate`: Delta series `FUNDING:<symbol>`, 1h, percent per 8 hours; each hour held pays one eighth. 20,280 hours per symbol, none missing.
- `research.strategy_run`: every try with its numbers and code hash, failed ones too. The database allows one locked run per strategy and mode.
- The lab refuses to start when candles are missing.

## Runbook
- Fill candles and funding: `docker exec vajra-research-service-1 python -m research_service.history_sync`
- Compare: `docker exec vajra-research-service-1 python -m research_service.strategy_lab develop`
- Open the locked period once: `... strategy_lab open-locked <strategy> <mode>`

## Checked
- The four momentum results were calculated again by a separate script straight from the database: same trades, costs, funding and net.
- `open-locked momentum long_short` was refused on the real stack.

## Limits
- 22 months is short. A modest but real edge can fail rule 3.
- BTC's fall after 30 August 2026 was already known, so the locked period is not fully unseen. A win there by a short mode only is weak evidence.
- The signal runner only goes long. A long+short winner needs its own design before paper trading.
- Do not tune these rules on the development period until one passes. A new idea is a new recorded try.

## Next (ideas, not decided)
- Test momentum, unchanged, on much longer history from another source. That adds evidence without tuning.
- Until a strategy passes, new models on top of SMA have little to gain.
