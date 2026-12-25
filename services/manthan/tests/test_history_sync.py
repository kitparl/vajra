from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import pytest
from research_service.delta_history import BadHistory
from research_service.history_sync import FIRST_DAY, sync
from vajra_strategies import Candle


class _Store:
    def __init__(self, last: date | None = None) -> None:
        self.days: dict[date, int] = {} if last is None else {last: 1440}

    def last_day(self, _: str) -> date | None:
        return max(self.days, default=None)

    def add_day(self, _: str, candles: list[Candle]) -> int:
        self.days[candles[0].open_time.date()] = len(candles)
        return len(candles)


class _Delta:
    def __init__(self, bad: date | None = None, short: date | None = None) -> None:
        self.bad, self.short = bad, short
        self.asked: list[date] = []

    def day(self, symbol: str, day: date) -> list[Candle]:
        self.asked.append(day)
        if day == self.bad:
            raise BadHistory(f"{symbol} {day}: no candles")
        first, one = datetime.combine(day, time(), UTC), Decimal(1)
        count = 1400 if day == self.short else 1440
        return [Candle(first + timedelta(minutes=i), one, one, one, one, one) for i in range(count)]


def _sync(store: _Store, delta: _Delta, today: date) -> int:
    return sync(store, delta, "BTCUSD", today, pause=lambda: None)  # type: ignore[arg-type]


def test_first_run_starts_at_the_first_day_and_leaves_today_out() -> None:
    store, delta = _Store(), _Delta()

    assert date(2024, 2, 15) == FIRST_DAY
    assert _sync(store, delta, FIRST_DAY + timedelta(days=3)) == 3
    assert delta.asked == [FIRST_DAY, FIRST_DAY + timedelta(days=1), FIRST_DAY + timedelta(days=2)]


def test_resumes_after_the_last_stored_day_and_then_has_nothing_to_do() -> None:
    store, delta = _Store(date(2025, 3, 1)), _Delta()

    assert _sync(store, delta, date(2025, 3, 4)) == 2
    assert delta.asked == [date(2025, 3, 2), date(2025, 3, 3)]
    assert _sync(store, delta, date(2025, 3, 4)) == 0


def test_a_bad_day_stops_the_run_and_keeps_the_days_before_it() -> None:
    store = _Store(date(2025, 3, 1))

    with pytest.raises(BadHistory):
        _sync(store, _Delta(bad=date(2025, 3, 3)), date(2025, 3, 6))

    assert max(store.days) == date(2025, 3, 2)


def test_a_short_day_is_stored() -> None:
    store = _Store(date(2025, 3, 1))

    assert _sync(store, _Delta(short=date(2025, 3, 2)), date(2025, 3, 4)) == 2
    assert store.days[date(2025, 3, 2)] == 1400
