---
number: 0052
title: "Momentum on long history: long only passes, narrowly"
type: decision
created: 2026-12-25
status: current
---

# Momentum on long history: long only passes, narrowly

## Why
28-day momentum was the best of the seven tries in 0051 but failed the luck rule on 22 months of data. We judged it unchanged on eight older years the lab had not looked at.

## Decisions (approved by Pranshu before any result)
- **Data:** Coinbase daily prices and Binance 8-hour funding, public, no API key. Only `research_service/long_history.py` knows the addresses; a test enforces it. This extends 0050. Research only.
- **Period:** 2016-07-01 to 2024-09-01 (UTC, end not included), candles from 2016-06-01 as warm-up. Phase name `long_history`.
- **Costs per side:** fee 0.05%, slippage 0.02%.
- **Funding:** a Binance rate covers the 8 hours before its time. Before the first real rate (BTC 2019-09-10, ETH 2019-11-27) longs pay an assumed 0.01% per 8 hours and shorts receive nothing.
- **Pass:** the four development rules of 0051, plus (5) a better score in standard errors than always being long with one fixed size, which pays funding but no trading costs. Prices rose so much in those years that long only would otherwise pass by itself.
- **Changed gate:** a pass here may also open the locked period, for that mode only, once, with the same code. In 0051 only a development pass could.

## Result (2026-12-25)
Percent of one fixed position size, not compounded.

| | Long only | Long+short |
|---|---|---|
| BTC net / trades | +753.6% / 109 | +734.9% / 218 |
| ETH net / trades | +1,122.4% / 121 | +1,101.1% / 243 |
| Four parts, both symbols | +604%, +61%, +231%, +42% | +575%, +68%, +260%, +16% |
| Score | 3.07 | 2.84 |
| Always long | 3.03 | 3.03 |
| Doubled costs | +921% | +885% |
| Verdict | **passed** | **failed rule 5** |

Locked period, 2026-06-25 to 2026-12-25, opened once for long only after Pranshu's yes:

| | BTC | ETH |
|---|---|---|
| Net | +11.8% | +4.7% |
| Trades | 5 | 6 |
| Buy and hold (price only) | −19.5% | −3.8% |

Both together +8.2%, with doubled costs +7.5%: **passed**.

## How much to believe
- **Over the long run it was no better than holding.** 3.07 against 3.03 is a tie: in 1,000 random resamples of 60-day blocks, momentum beat always long 51% of the time. Without the first two years its score is 1.84 (always long 1.59). These checks were made after the result and change no verdict.
- **The locked win is one move.** The long opened on 2026-08-20 made +16.5% on BTC and +9.5% on ETH. All other trades together lost about 5% on each.
- **What it did well there was staying out.** It was long about half of the days while BTC fell.
- Shorting added trades and costs, but no profit. Long+short is closed.
- A pass means "worth a paper trial", not "profitable".

## How it is built
- Tables `research.daily_candle` and `research.funding_rate_8h`, migration `0008`.
- `public_data.py`: retries, errors and candle check shared by the Delta and the long-history client.
- A missing day or rate stops the fill and the run.
- Shorts and assumed funding: the engine runs twice, with 0.01 and with 0, and the lower result of every day counts. Exact for daily bars, which hold one position all day.

## Runbook
- Fill: `docker exec vajra-research-service-1 python -m research_service.long_history`
- Judge: `docker exec vajra-research-service-1 python -m research_service.strategy_lab long-history`

## Checked
Net results of both modes, the scores and the locked result were calculated again by separate scripts: identical. A second opening was refused.

## Limits
- That trend following did well in 2017 and 2021 is widely known, and so was BTC's fall in the locked period.
- Coinbase and Binance are not Delta.
- The locked period is used up for momentum long only. Its next evidence can only come from new days.

## Next (idea, not decided)
A paper trial of momentum long only next to SMA. The signal runner works on 1-minute candles today, so daily bars and holding for weeks need their own design.
