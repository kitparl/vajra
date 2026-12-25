from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from research_service.bars import to_bars
from vajra_strategies import Candle

T0 = datetime(2025, 1, 1, tzinfo=UTC)
HOUR = timedelta(hours=1)


def _minutes(first: int, count: int) -> list[Candle]:
    return [
        Candle(T0 + timedelta(minutes=m), D(m), D(m + 5), D(m - 5), D(m + 1), D(2)) for m in range(first, first + count)
    ]


def test_bar_values() -> None:
    assert to_bars(_minutes(0, 120), HOUR) == [
        Candle(T0, D(0), D(64), D(-5), D(60), D(120)),
        Candle(T0 + HOUR, D(60), D(124), D(55), D(120), D(120)),
    ]


def test_bars_with_a_missing_minute_are_dropped() -> None:
    minutes = _minutes(30, 200)  # half of the first hour, all of the second and third, part of the fourth
    del minutes[100]  # 02:10

    assert [b.open_time for b in to_bars(minutes, HOUR)] == [T0 + HOUR]


def test_bars_are_aligned_to_utc() -> None:
    assert [b.open_time.hour for b in to_bars(_minutes(60, 60 * 11), timedelta(hours=4))] == [4, 8]
