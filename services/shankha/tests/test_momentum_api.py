from datetime import UTC, date, datetime, timedelta

import pytest
from signal_service.momentum_api import days_done, missing_days

FIRST = date(2026, 12, 24)  # its close decides the first day of the trial


@pytest.mark.parametrize(
    ("now", "done"),
    [
        (datetime(2026, 12, 20, tzinfo=UTC), 0),
        (datetime(2026, 12, 25, 12, tzinfo=UTC), 0),
        (datetime(2026, 12, 25, 23, 59, tzinfo=UTC), 0),
        (datetime(2026, 12, 26, tzinfo=UTC), 1),
        (datetime(2027, 6, 25, tzinfo=UTC), 182),
        (datetime(2027, 8, 1, tzinfo=UTC), 182),
    ],
)
def test_days_done_counts_full_days_of_the_trial(now: datetime, done: int) -> None:
    assert days_done(now) == done


def test_a_day_is_missing_only_half_an_hour_after_it_closed() -> None:
    assert missing_days(set(), datetime(2026, 12, 25, 0, 29, tzinfo=UTC)) == []
    assert missing_days(set(), datetime(2026, 12, 25, 0, 30, tzinfo=UTC)) == [FIRST]
    assert missing_days({FIRST}, datetime(2026, 12, 25, 0, 30, tzinfo=UTC)) == []


def test_nothing_is_missing_before_the_trial() -> None:
    assert missing_days(set(), datetime(2026, 12, 1, tzinfo=UTC)) == []


def test_gaps_are_listed_oldest_first() -> None:
    decided = {FIRST, date(2026, 12, 26)}
    now = datetime(2026, 12, 28, 9, tzinfo=UTC)
    assert missing_days(decided, now) == [date(2026, 12, 25), date(2026, 12, 27)]


def test_days_after_the_trial_are_never_missing() -> None:
    last = date(2027, 6, 23)  # its close decides 24 June, the last day of the trial
    missing = missing_days(set(), datetime(2027, 9, 1, tzinfo=UTC))
    assert (missing[0], missing[-1], len(missing)) == (FIRST, last, 182)
    assert missing_days({FIRST + timedelta(days=i) for i in range(182)}, datetime(2027, 9, 1, tzinfo=UTC)) == []
