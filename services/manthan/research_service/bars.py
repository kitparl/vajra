from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from itertools import groupby

from vajra_strategies import Candle

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MINUTE = timedelta(minutes=1)


def to_bars(candles: Iterable[Candle], length: timedelta) -> list[Candle]:
    """Ascending 1-minute candles as longer bars aligned to UTC. A bar with a missing minute is left out."""
    bars = []
    for index, group in groupby(candles, key=lambda c: (c.open_time - _EPOCH) // length):
        minutes = list(group)
        if len(minutes) != length // _MINUTE:
            continue
        bars.append(
            Candle(
                _EPOCH + index * length,
                minutes[0].open,
                max(c.high for c in minutes),
                min(c.low for c in minutes),
                minutes[-1].close,
                sum((c.volume for c in minutes[1:]), minutes[0].volume),
            )
        )
    return bars
