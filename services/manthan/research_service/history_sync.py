"""Fill research.market_candle and research.funding_rate with every finished UTC day not stored yet.

Safe to stop and run again.

Run inside the container: python -m research_service.history_sync
"""

import sys
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from vajra_common.db import create_engine_from
from vajra_common.settings import DatabaseSettings

from research_service.delta_history import SYMBOLS, DeltaHistoryClient
from research_service.history_store import HistoryStore
from research_service.public_data import BadHistory, HistoryUnavailable

FIRST_DAY = date(2024, 2, 15)  # the first day both symbols have full 1-minute candles from
FIRST_FUNDING_DAY = date(2024, 9, 1)  # start of the Strategy Lab's development period
FUNDING_CHUNK_DAYS = 30
PAUSE_SECONDS = 0.1
PROGRESS_DAYS = 30
_ONE_DAY = timedelta(days=1)


def sync(store: HistoryStore, client: DeltaHistoryClient, symbol: str, today: date, pause: Callable[[], None]) -> int:
    """Store the days after the last stored one up to yesterday; returns how many. A bad day raises and stops."""
    last = store.last_day(symbol)
    day = FIRST_DAY if last is None else last + _ONE_DAY
    added = 0
    while day < today:
        store.add_day(symbol, client.day(symbol, day))
        added += 1
        if added % PROGRESS_DAYS == 0:
            print(f"{symbol} stored up to {day}", flush=True)
        day += _ONE_DAY
        pause()
    return added


def sync_funding(
    store: HistoryStore, client: DeltaHistoryClient, symbol: str, today: date, pause: Callable[[], None]
) -> int:
    """Like `sync`, for hourly funding rates, in chunks of days."""
    last = store.last_funding_day(symbol)
    day = FIRST_FUNDING_DAY if last is None else last + _ONE_DAY
    added = 0
    while day < today:
        days = min(FUNDING_CHUNK_DAYS, (today - day).days)
        store.add_funding(symbol, client.funding(symbol, day, days))
        added += days
        day += days * _ONE_DAY
        pause()
    return added


def _pause() -> None:
    time.sleep(PAUSE_SECONDS)


def main() -> int:
    engine = create_engine_from(DatabaseSettings())
    client = DeltaHistoryClient()
    try:
        store, today = HistoryStore(engine), datetime.now(UTC).date()
        for symbol in SYMBOLS:
            days = sync(store, client, symbol, today, _pause)
            funding_days = sync_funding(store, client, symbol, today, _pause)
            print(f"{symbol}: {days} days of candles and {funding_days} days of funding added", flush=True)
    except (HistoryUnavailable, BadHistory) as error:
        print(f"stopped: {error}. Days before it are stored; run again to go on.", file=sys.stderr)
        return 1
    finally:
        client.close()
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
