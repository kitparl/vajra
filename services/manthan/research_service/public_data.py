"""What the read-only clients for public market data share: retries, errors and the check of a candle."""

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx2
from vajra_strategies import Candle

_RETRY_WAITS = (1.0, 2.0, 4.0)


class HistoryUnavailable(Exception):
    """The source could not be reached or refused the request."""


class BadHistory(Exception):
    """The source answered, but the data cannot be trusted."""


def get_with_retries(
    http: httpx2.Client, url: str, params: Mapping[str, str], source: str, sleep: Callable[[float], None]
) -> httpx2.Response:
    for wait in (*_RETRY_WAITS, None):
        try:
            response = http.get(url, params=params)
        except httpx2.TransportError as error:
            problem = f"{source} unreachable: {error}"
        else:
            if response.status_code == 200:
                return response
            problem = f"{source} returned {response.status_code}"
            if response.status_code != 429 and response.status_code < 500:
                break
        if wait is not None:
            sleep(wait)
    raise HistoryUnavailable(problem)


def checked_candle(opened: int, open_: Any, high: Any, low: Any, close: Any, volume: Any) -> Candle:
    prices = [Decimal(price) for price in (open_, high, low, close)]
    traded = Decimal(volume)
    if prices[2] <= 0 or prices[2] != min(prices) or prices[1] != max(prices) or traded < 0:
        raise ValueError(f"impossible candle at {opened}: {[str(price) for price in prices]}, volume {traded}")
    return Candle(datetime.fromtimestamp(opened, UTC), *prices, traded)
