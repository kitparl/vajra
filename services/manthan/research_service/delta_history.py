"""Read-only client for Delta Exchange India's public production candles.

The only place in the repo that knows a production address (0050). It sends no API key and can only read candles.
"""

import json
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx2
from vajra_strategies import Candle

SYMBOLS = ("BTCUSD", "ETHUSD")
_BASE_URL = "https://api.india.delta.exchange"
_PATH = "/v2/history/candles"
_RETRY_WAITS = (1.0, 2.0, 4.0)
_MINUTE = timedelta(minutes=1)
_DAY = timedelta(days=1)
_HOUR = timedelta(hours=1)


class HistoryUnavailable(Exception):
    """Delta could not be reached or refused the request."""


class BadHistory(Exception):
    """Delta answered, but the candles of that day cannot be trusted."""


class DeltaHistoryClient:
    def __init__(
        self,
        timeout_seconds: float = 20.0,
        transport: httpx2.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx2.Client(base_url=_BASE_URL, timeout=timeout_seconds, transport=transport)
        self._sleep = sleep

    def day(self, symbol: str, day: date) -> list[Candle]:
        """Candles of one UTC day, ascending.

        Delta fills a minute without trades with the last price and volume 0, but only after the first trade of the
        requested range. So the day before is requested too and cut off. Not more than that: over 4,000 candles Delta
        silently drops the oldest.
        """
        first = datetime(day.year, day.month, day.day, tzinfo=UTC)
        params = {
            "resolution": "1m",
            "symbol": symbol,
            "start": str(int((first - _DAY).timestamp())),
            "end": str(int((first + _DAY - _MINUTE).timestamp())),  # Delta includes the end
        }
        response = self._get(params)
        try:
            return _candles(response.text, first)
        except (ValueError, KeyError, TypeError, InvalidOperation) as error:
            raise BadHistory(f"{symbol} {day}: {error}") from error

    def funding(self, symbol: str, first_day: date, days: int) -> list[tuple[datetime, Decimal]]:
        """Hourly funding rates in percent per 8 hours, ascending. At most 30 days, far below Delta's limit."""
        first = datetime(first_day.year, first_day.month, first_day.day, tzinfo=UTC)
        end = first + days * _DAY
        response = self._get(
            {
                "resolution": "1h",
                "symbol": f"FUNDING:{symbol}",
                "start": str(int(first.timestamp())),
                "end": str(int((end - _HOUR).timestamp())),
            }
        )
        try:
            return _funding(response.text, first, end)
        except (ValueError, KeyError, TypeError, InvalidOperation) as error:
            raise BadHistory(f"funding {symbol} {first_day}: {error}") from error

    def close(self) -> None:
        self._http.close()

    def _get(self, params: dict[str, str]) -> httpx2.Response:
        for wait in (*_RETRY_WAITS, None):
            try:
                response = self._http.get(_PATH, params=params)
            except httpx2.TransportError as error:
                problem = f"Delta unreachable: {error}"
            else:
                if response.status_code == 200:
                    return response
                problem = f"Delta returned {response.status_code}"
                if response.status_code != 429 and response.status_code < 500:
                    break
            if wait is not None:
                self._sleep(wait)
        raise HistoryUnavailable(problem)


def _rows(body: str) -> list[dict[str, Any]]:
    answer = json.loads(body, parse_float=Decimal)
    if answer["success"] is not True:
        raise ValueError("Delta reported no success")
    rows: list[dict[str, Any]] = answer["result"]
    return rows


def _funding(body: str, first: datetime, end: datetime) -> list[tuple[datetime, Decimal]]:
    rows = _rows(body)
    rates = {datetime.fromtimestamp(int(row["time"]), UTC): Decimal(row["close"]) for row in rows}
    if not rates:
        raise ValueError("no rates")
    if len(rates) != len(rows):
        raise ValueError("rate returned twice")
    if min(rates) < first or max(rates) >= end or any((at - first) % _HOUR for at in rates):
        raise ValueError("rate outside the requested hours")
    return sorted(rates.items())


def _candles(body: str, first: datetime) -> list[Candle]:
    candles = sorted((_candle(row) for row in _rows(body)), key=lambda c: c.open_time)
    if candles and (candles[0].open_time < first - _DAY or candles[-1].open_time >= first + _DAY):
        raise ValueError("candle outside the requested range")
    if len({c.open_time for c in candles}) != len(candles):
        raise ValueError("candle returned twice")
    wanted = [c for c in candles if c.open_time >= first]
    if not wanted:
        raise ValueError("no candles")
    return wanted


def _candle(row: dict[str, Any]) -> Candle:
    opened = int(row["time"])
    if opened % 60:
        raise ValueError(f"candle not on a full minute: {opened}")
    prices = [Decimal(row[name]) for name in ("open", "high", "low", "close")]
    volume = Decimal(row["volume"])
    open_, high, low, close = prices
    if low <= 0 or low != min(prices) or high != max(prices) or volume < 0:
        raise ValueError(f"impossible candle at {opened}: {row}")
    return Candle(datetime.fromtimestamp(opened, UTC), open_, high, low, close, volume)
