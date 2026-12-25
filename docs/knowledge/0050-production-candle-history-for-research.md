---
number: 0050
title: "Production candle history for strategy research (Strategy Lab part 1)"
type: decision
created: 2026-12-25
status: current
---

# Production candle history for strategy research

## Why
SMA 20/60 loses money after fees on 1m, 5m, 15m, 1h and 4h bars, for BTC and ETH, over the 117 days of testnet candles we had. The regime filter only makes the loss smaller. A round trip costs about 0.14% (two taker fees plus slippage). Four months, with BTC falling about 38% in the second half, is too little to judge any strategy.

## Decisions
- **research-service may read Delta India's public production candles.** This changes 0022 ("no production URL anywhere"), approved by Pranshu on 2026-12-25. Only `research_service/delta_history.py` knows the address. It sends no API key and has no order code. A test fails if the address appears in any other service source file.
- **core-service and risk-service stay on testnet.** Production candles are never used for paper or live trading.
- **Own table `research.market_candle`**, BTCUSD and ETHUSD, 1 minute, from 2024-02-15. research-service runs on the laptop only (0014).
- **Whole finished days only**, one transaction per day. The command can be stopped and run again.
- **A day that cannot be trusted is not stored** (empty, a price above high or below low, duplicates, times outside the range). The command stops with the reason.

## How Delta's candle API behaves (measured)
- `start` and `end` are both inclusive.
- Over 4,000 candles in one request, the **oldest** ones are dropped without an error.
- **A minute without trades comes back with the last price and volume 0, but only after the first trade inside the requested range.** Asking for exactly one day therefore lost quiet minutes after midnight: 927 minutes in the first BTC run. The client now asks for the day before as well and cuts it off.
- An unknown symbol gives 200 with an empty list.

## Result (laptop, 2026-12-25)
| | BTCUSD | ETHUSD |
|---|---|---|
| Range | 2024-02-15 to 2026-12-24 | same |
| Candles | 1,503,360 | 1,503,360 |
| Missing minutes | 0 | 0 |
| Minutes without a trade | 11,125 (0.7%) | 44,306 (2.9%) |

Table size 332 MB. Three stored days compared with a fresh request: no difference. The command was stopped on purpose, went on from the next day, and added 0 days when run again.

Trading was thin at first: in June 2024 23% of ETH minutes and 4% of BTC minutes had no trade, and 14% of ETH minutes in July.

## Testnet prices are not always real
Comparing every shared minute since 2026-08-30 with production:

| | BTC | ETH |
|---|---|---|
| Median difference of the close | 0.013% | 0.014% |
| Minutes more than 1% away | 4,518 (2.7%) | 2,035 (1.2%) |
| Largest difference | 50% | 46% |

On 2026-10-23 testnet BTC printed 163,116 while production was at 81,814. A first sample of 8 mornings had shown almost no difference; it was too small.

The same SMA 20/60 backtest on the same minutes:

| Net per trade, 1m | Testnet | Production |
|---|---|---|
| BTC | −0.20% | −0.15% |
| ETH | −0.27% | −0.15% |

- On production the loss is about the cost of a round trip (0.14%), so the rule has no edge before costs. It still loses.
- Models v1 to v4 were trained on testnet candles, odd prices included. Shadow and paper results are on testnet prices too. Treat them as a test of the machinery, not as proof of profit.

## Runbook
- Fill or update: `docker exec vajra-research-service-1 python -m research_service.history_sync`
- Check: `curl localhost:8092/api/v1/history` (first, last, missing minutes, minutes without trades, longest gaps)

## Limits
- Funding is not in this data.
- A candle with volume 0 has a price nobody traded at. 2024 has many of them, ETH above all, so a backtest there is too optimistic about fills.
- core-service asks for candles from the last stored one onwards, so it can lose quiet testnet minutes in the same way. Not checked or changed here.

## Next
Part 2: compare 3-4 different kinds of strategy on this data, with the last 6 months locked until the end. New models should be trained on this data as well.
