"""Daily prices from Coinbase and funding from Binance, from before Delta's own history (0052).

The only place that knows their addresses. Public data only: no API key, no order code.

Fill the tables, inside the container: python -m research_service.long_history
"""

import json
import sys
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx2
from vajra_common.db import create_engine_from
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle

from research_service.delta_history import SYMBOLS
from research_service.history_store import HistoryStore
from research_service.public_data import BadHistory, HistoryUnavailable, checked_candle, get_with_retries

LONG_HISTORY = (datetime(2016, 7, 1, tzinfo=UTC), datetime(2024, 9, 1, tzinfo=UTC))
WARM_UP_START = datetime(2016, 6, 1, tzinfo=UTC)
FIRST_RATE = {  # the first funding rate Binance has
    "BTCUSD": datetime(2019, 9, 10, 8, tzinfo=UTC),
    "ETHUSD": datetime(2019, 11, 27, 8, tzinfo=UTC),
}
FUNDING_STEP = timedelta(hours=8)
_CANDLES_URL = "https://api.exchange.coinbase.com/products/{product}/candles"
_FUNDING_URL = "https://fapi.binance.com/fapi/v1/fundingRate"
_PRODUCTS = {"BTCUSD": "BTC-USD", "ETHUSD": "ETH-USD"}
_CONTRACTS = {"BTCUSD": "BTCUSDT", "ETHUSD": "ETHUSDT"}
_MAX_DAYS = 300
_MAX_RATES = 1000
_MAX_DELAY_MS = 1000  # Binance stamps a rate a few milliseconds after the full hour
_ONE_DAY = timedelta(days=1)


class LongHistoryClient:
    def __init__(
        self,
        timeout_seconds: float = 20.0,
        transport: httpx2.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx2.Client(timeout=timeout_seconds, transport=transport)
        self._sleep = sleep

    def days(self, symbol: str, first: date, last: date) -> list[Candle]:
        """Every daily candle from first to last, both included, ascending."""
        candles: list[Candle] = []
        while first <= last:
            end = min(first + (_MAX_DAYS - 1) * _ONE_DAY, last)
            params = {"granularity": "86400", "start": f"{first}T00:00:00Z", "end": f"{end}T00:00:00Z"}
            url = _CANDLES_URL.format(product=_PRODUCTS[symbol])
            response = get_with_retries(self._http, url, params, "Coinbase", self._sleep)
            try:
                candles += _days(response.text, first, end)
            except (ValueError, KeyError, TypeError, InvalidOperation) as error:
                raise BadHistory(f"{symbol} {first} to {end}: {error}") from error
            first = end + _ONE_DAY
        return candles

    def funding(self, symbol: str, end: datetime) -> list[tuple[datetime, Decimal]]:
        """Every 8-hour rate in percent from the first one up to and including `end`, ascending."""
        rows: list[dict[str, Any]] = []
        start = _milliseconds(FIRST_RATE[symbol])
        while True:
            params = {
                "symbol": _CONTRACTS[symbol],
                "startTime": str(start),
                "endTime": str(_milliseconds(end) + _MAX_DELAY_MS),
                "limit": str(_MAX_RATES),
            }
            response = get_with_retries(self._http, _FUNDING_URL, params, "Binance", self._sleep)
            try:
                page = json.loads(response.text)
                rows += page
                if len(page) < _MAX_RATES:
                    return _rates(rows, FIRST_RATE[symbol], end)
                start = page[-1]["fundingTime"] + 1
            except (ValueError, KeyError, TypeError, InvalidOperation) as error:
                raise BadHistory(f"funding {symbol}: {error}") from error

    def close(self) -> None:
        self._http.close()


def _milliseconds(at: datetime) -> int:
    return int(at.timestamp() * 1000)


def _days(body: str, first: date, last: date) -> list[Candle]:
    rows = json.loads(body, parse_float=Decimal)
    candles = sorted(
        (checked_candle(opened, open_, high, low, close, volume) for opened, low, high, open_, close, volume in rows),
        key=lambda c: c.open_time,
    )
    start = datetime(first.year, first.month, first.day, tzinfo=UTC)
    if [c.open_time for c in candles] != [start + i * _ONE_DAY for i in range((last - first).days + 1)]:
        raise ValueError(f"{len(candles)} candles do not match the requested days")
    return candles


def _rates(rows: list[dict[str, Any]], first: datetime, end: datetime) -> list[tuple[datetime, Decimal]]:
    rates = []
    for row in rows:
        seconds, delay = divmod(row["fundingTime"], 1000)
        if delay >= _MAX_DELAY_MS or seconds % 3600:
            raise ValueError(f"rate not on a full hour: {row['fundingTime']}")
        rates.append((datetime.fromtimestamp(seconds, UTC), Decimal(row["fundingRate"]) * 100))
    if [at for at, _ in rates] != [first + i * FUNDING_STEP for i in range((end - first) // FUNDING_STEP + 1)]:
        raise ValueError(f"{len(rates)} rates do not match every 8 hours from {first} to {end}")
    return rates


def fill(store: HistoryStore, client: LongHistoryClient) -> None:
    """Store the whole agreed range; rows already stored stay as they are."""
    for symbol in SYMBOLS:
        candles = client.days(symbol, WARM_UP_START.date(), (LONG_HISTORY[1] - _ONE_DAY).date())
        rates = client.funding(symbol, LONG_HISTORY[1])
        new_candles, new_rates = store.add_daily(symbol, candles), store.add_funding_8h(symbol, rates)
        print(f"{symbol}: {len(candles)} days ({new_candles} new), {len(rates)} rates ({new_rates} new)", flush=True)


def main() -> int:
    engine = create_engine_from(DatabaseSettings())
    client = LongHistoryClient()
    try:
        fill(HistoryStore(engine), client)
    except (HistoryUnavailable, BadHistory) as error:
        print(f"stopped: {error}", file=sys.stderr)
        return 1
    finally:
        client.close()
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
