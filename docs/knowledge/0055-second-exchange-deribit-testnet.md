---
number: 0055
title: "Second exchange: Deribit testnet for data and paper orders"
type: decision
created: 2026-12-26
status: current
---

# Second exchange: Deribit testnet

Extends 0007 (connector design), 0022 (REST polling) and 0023 (paper venue). Part 1 of roadmap phase 7. Real testnet orders are part 2 and get their own design.

## Why
Vajra calls itself multi-exchange, but core looked up every instrument on Delta. A second exchange proves the design. It is not expected to add profit.

## Which exchange, and why
One-minute closes against Coinbase over 300 minutes (gap: median / 95th percentile, in basis points):

| Test exchange | BTC | ETH | Result |
|---|---|---|---|
| **Deribit testnet** | 7.0 / 22.6 | 2.7 / 5.4 | Chosen. No key for data, 90 days without a missing minute |
| Hyperliquid testnet | 2.9 / 6.1 | 3.8 / 7.6 | Orders need a crypto wallet signature |
| Kraken demo | - | - | Did not answer from here |
| Binance demo | 3.1 / 20.7 | 1.9 / 18.4 | Over 1000 minutes. Dropped, see below |
| Bybit testnet | 2387 / 18787 | - | Prices far from the market |

**Binance was the first choice and was dropped.** The owner's internet provider (Jio) blocks its names: `demo-fapi.binance.com` worked in the morning and pointed to a Jio address an hour later. We do not work around a block. Check that a host is reachable over several hours before choosing it.

## Decisions
- **Off by default:** `DERIBIT_TESTNET=disabled`. Any value other than `enabled` or `disabled` stops core.
- **Symbols:** `BTC_USDC-PERPETUAL` and `ETH_USDC-PERPETUAL`. Strategies stay on Delta's symbols.
- **1 contract = 0.001 BTC or 0.01 ETH, as on Delta.** Deribit's own contract is 0.0001 of either. For ETH that is about $0.16, so with risk's limit of 1 contract per order a paper trade would mean nothing. Ours are whole multiples of Deribit's.
- **Tick size and fees come from Deribit:** maker 0, taker 0.05%. Maker 0 is the testnet's value.
- **USDC counts as USD** in P&L totals.
- **Each exchange has its own scheduled jobs** (instruments, quotes, candles), so one that hangs does not delay the other.
- **Orders name only a symbol,** so a symbol may belong to one active exchange only; core refuses to start otherwise. Existing orders and positions use their stored instrument id.
- **A real venue takes only its own symbols.** With `TRADING_MODE=DELTA_TESTNET`, a Deribit symbol is refused before anything is stored.
- **Switching off** marks the exchange's instruments as not tradable at the next start.

## Rate limit
- Deribit allows about 1 ticker call per second with a small burst: 6 calls in a row passed, then came HTTP 429 (code 10028) without `Retry-After`. Calls were allowed again after 1.5 s.
- Quotes are therefore read every 4 s (Delta: 2 s), and a 429 pauses Deribit for 5 s. The 10 s stale limit still leaves room for one failed poll.
- One call that returns all quotes exists, but it is 108 KB, about 2.3 GB a day at 4 s. More symbols will need Deribit's WebSocket.
- The limit is per IP address. Two stacks on one connection share it.

## Adding a third exchange
Implement `ExchangeConnector`, extend `ExchangeConnectorContract` with recorded answers, add the `Venue`, and add its name in the terminal's watchlist.

## Limits
- **Close Deribit paper positions before switching it off.** Without quotes nothing can close them, the kill switch included.
- `infra/vps/deploy.sh` refuses a release while any quote is stale. With Deribit on, an outage there blocks a deploy, so it stays off on the VPS until that is decided.
- **Going back to a core older than 9.0.0 needs a clean-up first.** The old code does not know the venue `DERIBIT_TESTNET`, so instruments and quotes answer 500 for Delta too while its rows exist (tried on a throwaway stack). To stop using Deribit, switch it off instead of going back. The clean-up is in the 9.0.0 release doc. This is one more reason to keep Deribit off on the VPS, where `deploy.sh` goes back by itself when a check fails.
- The two exchanges' candle volumes are not comparable: Delta counts contracts, Deribit counts coins.
- Not checked: whether Deribit accepts live customers from India. Not needed for paper.

## Checked (2026-12-26)
- Throwaway stack with its own volumes: 259,202 candles loaded in about two minutes; BUY and SELL filled at the ask and the bid; order size limit and tick size respected; the kill switch closed positions of both exchanges.
- Deribit cut off at the network for 40 s: Delta quotes were fresh in 40 of 40 looks, a Deribit order was refused as `STALE_PRICE`, a Delta order filled. Quotes came back 3 s after the connection did.
- Main stack: 27 MB more data, core at 245 of 384 MB while loading, positions unchanged.
