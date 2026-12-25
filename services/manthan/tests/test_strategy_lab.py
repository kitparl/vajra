from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from research_service.history_store import Coverage
from research_service.lab_store import LabStore
from research_service.long_history import FIRST_RATE, LONG_HISTORY
from research_service.strategy_lab import (
    DEVELOPMENT,
    LOCKED,
    LabRefused,
    always_long,
    candidates,
    develop,
    hourly_funding,
    judge_development,
    judge_locked,
    judge_long_history,
    long_history,
    open_locked,
)
from research_service.target_backtest import LabResult, MissingFunding
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle

SERVICE_ROOT = Path(__file__).resolve().parents[1]
DAYS = 400


def _result(values: list[float]) -> LabResult:
    first = date(2025, 1, 1)
    daily = {first + timedelta(days=i): v for i, v in enumerate(values)}
    return LabResult(daily, 10, sum(values), 0, 0, 0, sum(values))


def _both(btc: list[float], eth: list[float] | None = None) -> dict[str, LabResult]:
    return {"BTCUSD": _result(btc), "ETHUSD": _result(btc if eth is None else eth)}


GOOD = [0.002, -0.001] * (DAYS // 2)


def test_periods_are_the_agreed_ones() -> None:
    assert DEVELOPMENT == (datetime(2024, 9, 1, tzinfo=UTC), datetime(2026, 6, 25, tzinfo=UTC))
    assert LONG_HISTORY == (datetime(2016, 7, 1, tzinfo=UTC), datetime(2024, 9, 1, tzinfo=UTC))
    assert LOCKED == (datetime(2026, 6, 25, tzinfo=UTC), datetime(2026, 12, 25, tzinfo=UTC))


def test_seven_candidates() -> None:
    assert [(s.name, s.mode) for s in candidates()] == [
        ("sma_cross", "long_only"),
        ("breakout", "long_only"),
        ("breakout", "long_short"),
        ("momentum", "long_only"),
        ("momentum", "long_short"),
        ("mean_reversion", "long_only"),
        ("mean_reversion", "long_short"),
    ]


def _failed(normal: dict[str, LabResult], doubled: dict[str, LabResult] | None = None) -> list[int]:
    """Numbers of the rules that failed."""
    judgement = judge_development(normal, doubled or normal)
    failed = [i for i, check in enumerate(judgement.checks, 1) if not check.passed]
    assert judgement.passed == (not failed)
    return failed


def test_a_good_result_passes_development() -> None:
    assert _failed(_both(GOOD)) == []


def test_rule_1_both_symbols_must_earn() -> None:
    assert _failed(_both([v * 3 for v in GOOD], [-0.0001] * DAYS)) == [1]


def test_rule_2_three_of_four_parts_must_earn() -> None:
    quarter = DAYS // 4
    two_good_parts = [0.004, 0.002] * (quarter // 2) * 2 + [-0.0001] * quarter * 2
    three_good_parts = [0.004, 0.002] * (quarter // 2) * 3 + [-0.0001] * quarter
    assert _failed(_both(two_good_parts)) == [2]
    assert _failed(_both(three_good_parts)) == []


def test_rule_3_luck_is_not_enough() -> None:
    assert _failed(_both([0.021, -0.02] * (DAYS // 2))) == [3]


def test_rule_4_doubled_costs() -> None:
    assert _failed(_both(GOOD), _both([-0.0001] * DAYS)) == [4]


def test_no_trades_never_pass() -> None:
    assert not judge_development(_both([0.0] * DAYS), _both([0.0] * DAYS)).passed
    assert not judge_locked(_both([0.0] * DAYS), _both([0.0] * DAYS)).passed


def test_locked_rules() -> None:
    good, bad = _both([0.001] * 10), _both([-0.001] * 10)
    assert judge_locked(_both([0.003] * 10, [-0.001] * 10), good).passed
    assert not judge_locked(bad, good).passed
    assert not judge_locked(good, bad).passed


T0 = datetime(2019, 9, 10, tzinfo=UTC)
HOUR = timedelta(hours=1)
ASSUMED = Decimal("0.01")


def test_a_rate_covers_the_eight_hours_before_it() -> None:
    rates = {T0 + 8 * HOUR: Decimal("0.05"), T0 + 16 * HOUR: Decimal("-0.02")}

    hours = hourly_funding(rates, T0 - 2 * HOUR, T0 + 16 * HOUR, ASSUMED)

    assert len(hours) == 18
    assert [hours[T0 + h * HOUR] for h in (-2, -1)] == [ASSUMED] * 2
    assert [hours[T0 + h * HOUR] for h in (0, 7, 8, 15)] == list(map(Decimal, ("0.05", "0.05", "-0.02", "-0.02")))


def test_only_hours_before_the_first_rate_are_assumed() -> None:
    gap = hourly_funding({T0 + 8 * HOUR: ASSUMED, T0 + 24 * HOUR: ASSUMED}, T0, T0 + 32 * HOUR, ASSUMED)
    assert sorted(gap) == [T0 + h * HOUR for h in (*range(8), *range(16, 24))]
    assert hourly_funding({}, T0, T0 + 8 * HOUR, ASSUMED) == {}


def test_always_long_is_one_fixed_size_every_day_with_funding() -> None:
    price = Decimal(100)
    bars = [Candle(T0, price, price, price, Decimal(110), price), Candle(T0 + 24 * HOUR, *[price] * 5)]
    funding = {T0 + h * HOUR: Decimal("0.08") for h in range(48)}  # 0.01% an hour

    daily = always_long(bars, funding)

    assert daily == pytest.approx({T0.date(): 0.1 - 0.0024, T0.date() + timedelta(days=1): -0.0024})
    with pytest.raises(MissingFunding):
        always_long(bars, {T0: ASSUMED})


def test_long_history_adds_a_fifth_rule() -> None:
    def failed(normal: dict[str, LabResult], benchmark: dict[str, LabResult]) -> list[int]:
        checks = judge_long_history(normal, normal, {s: r.daily for s, r in benchmark.items()}).checks
        assert len(checks) == 5
        return [i for i, check in enumerate(checks, 1) if not check.passed]

    good, better = _both(GOOD), _both([0.002, 0.001] * (DAYS // 2))
    assert failed(good, _both([0.02, -0.019] * (DAYS // 2))) == []  # earns the same, with far bigger swings
    assert failed(good, better) == [5]
    assert failed(good, good) == [5]  # the same is not better
    assert failed(_both([0.021, -0.02] * (DAYS // 2)), _both([-0.001, 0.0] * (DAYS // 2))) == [3]


# --- runs ----------------------------------------------------------------------------------------


class _History:
    """Two years of minute candles are too many for a test: ranges are recorded and nothing is returned."""

    def __init__(self, last: datetime = LOCKED[1] - timedelta(minutes=1), missing: int = 0) -> None:
        self.ranges: list[tuple[datetime, datetime]] = []
        self.last, self.missing = last, missing

    def coverage(self, symbol: str) -> Coverage:
        return Coverage(symbol, datetime(2024, 2, 15, tzinfo=UTC), self.last, 1, self.missing, 0, [], 0, 0)

    def candles(self, symbol: str, start: datetime, end: datetime) -> Iterator[Candle]:
        self.ranges.append((start, end))
        return iter(())

    def funding(self, symbol: str, start: datetime, end: datetime) -> dict[datetime, Decimal]:
        self.ranges.append((start, end))
        return {}


@pytest.fixture
def store(settings: DatabaseSettings) -> Iterator[LabStore]:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    engine: Engine = create_engine_from(settings)
    with engine.begin() as conn:
        conn.execute(text("delete from research.strategy_run"))
    yield LabStore(engine)
    engine.dispose()


def _insert(store: LabStore, passed: bool, code: str = "code-1", phase: str = "development") -> None:
    store.record("momentum", "long_only", phase, DEVELOPMENT, {}, {}, passed, code)


def test_develop_records_all_tries_and_never_reads_the_locked_period(store: LabStore) -> None:
    history = _History()

    runs = develop(history, store, "code-1")  # type: ignore[arg-type]

    assert len(runs) == 7
    assert [run.passed for run in runs] == [False] * 7  # no data, no trades: recorded as failed
    assert max(end for _, end in history.ranges) == DEVELOPMENT[1]
    assert store.count() == 7


@pytest.mark.parametrize("history", [_History(last=DEVELOPMENT[1] - timedelta(days=1)), _History(missing=1)])
def test_incomplete_history_is_refused(store: LabStore, history: _History) -> None:
    with pytest.raises(LabRefused, match="history"):
        develop(history, store, "code-1")  # type: ignore[arg-type]
    assert store.count() == 0


class _LongHistory(_History):
    """Prices rise 1% a day and fall 1% a day, 100 days each."""

    def __init__(self, days_missing: int = 0, rates_missing: int = 0, rate: str = "0.01") -> None:
        super().__init__()
        self.days_missing, self.rates_missing, self.rate = days_missing, rates_missing, Decimal(rate)

    def daily(self, symbol: str, start: datetime, end: datetime) -> Iterator[Candle]:
        self.ranges.append((start, end))
        price = 100.0
        for i in range(self.days_missing, (end - start).days):
            opened, price = price, price * (1.01 if i // 100 % 2 == 0 else 0.99)
            low, high = sorted((opened, price))
            yield Candle(start + timedelta(days=i), *(Decimal(str(p)) for p in (opened, high, low, price, 1)))

    def funding_8h(self, symbol: str, start: datetime, end: datetime) -> dict[datetime, Decimal]:
        self.ranges.append((start, end))
        first = FIRST_RATE[symbol]
        steps = range(self.rates_missing, (end - first) // timedelta(hours=8) + 1)
        return {first + i * timedelta(hours=8): self.rate for i in steps}


def test_long_history_records_both_momentum_modes(store: LabStore) -> None:
    history = _LongHistory()

    runs = long_history(history, store, "code-1")  # type: ignore[arg-type]

    assert [(r.strategy, r.mode, r.phase) for r in runs] == [
        ("momentum", "long_only", "long_history"),
        ("momentum", "long_short", "long_history"),
    ]
    assert store.count() == 2
    assert (min(s for s, _ in history.ranges), max(e for _, e in history.ranges)) == (
        datetime(2016, 6, 1, tzinfo=UTC),
        datetime(2024, 9, 1, tzinfo=UTC),
    )


@pytest.mark.parametrize(("real_rate", "shorts_receive"), [("0", False), ("0.01", True)])
def test_shorts_receive_real_funding_but_never_assumed(store: LabStore, real_rate: str, shorts_receive: bool) -> None:
    long_only, both = long_history(_LongHistory(rate=real_rate), store, "code-1")  # type: ignore[arg-type]
    longs, all_trades = (run.metrics["symbols"]["BTCUSD"] for run in (long_only, both))

    for r in (longs, all_trades):
        assert r["net"] == pytest.approx(r["gross"] - r["fees"] - r["slippage"] - r["funding"])
    assert longs["funding"] > 0  # both modes hold the same longs, so the difference is what the shorts got
    if shorts_receive:
        assert all_trades["funding"] < longs["funding"] - 0.01
    else:
        assert all_trades["funding"] == pytest.approx(longs["funding"])


@pytest.mark.parametrize("history", [_LongHistory(days_missing=1), _LongHistory(rates_missing=1)])
def test_incomplete_long_history_is_refused(store: LabStore, history: _LongHistory) -> None:
    with pytest.raises(LabRefused, match="incomplete"):
        long_history(history, store, "code-1")  # type: ignore[arg-type]
    assert store.count() == 0


def _open(store: LabStore, code: str = "code-1", mode: str = "long_only") -> Any:
    return open_locked(_History(), store, "momentum", mode, code)  # type: ignore[arg-type]


def test_locked_period_needs_a_passed_development_run(store: LabStore) -> None:
    with pytest.raises(LabRefused, match="no development run"):
        _open(store)
    _insert(store, passed=True)
    _insert(store, passed=False)  # the newest one counts
    with pytest.raises(LabRefused, match="did not pass"):
        _open(store)


def test_locked_period_needs_the_same_code(store: LabStore) -> None:
    _insert(store, passed=True)
    with pytest.raises(LabRefused, match="code has changed"):
        _open(store, code="code-2")


def test_locked_period_opens_once(store: LabStore) -> None:
    _insert(store, passed=True)

    assert _open(store).phase == "locked"
    with pytest.raises(LabRefused, match="already opened"):
        _open(store)
    with pytest.raises(IntegrityError):
        _insert(store, passed=True, phase="locked")


def test_long_history_opens_the_locked_period_for_its_own_mode_only(store: LabStore) -> None:
    _insert(store, passed=False)
    _insert(store, passed=True, phase="long_history")

    with pytest.raises(LabRefused, match="no development run"):
        _open(store, mode="long_short")
    with pytest.raises(LabRefused, match="code has changed"):
        _open(store, code="code-2")
    assert _open(store).phase == "locked"
    with pytest.raises(LabRefused, match="already opened"):
        _open(store)


def test_a_newer_failed_long_history_run_counts(store: LabStore) -> None:
    _insert(store, passed=True, phase="long_history")
    _insert(store, passed=False, phase="long_history")
    with pytest.raises(LabRefused, match="did not pass"):
        _open(store)


def test_unknown_strategy_is_refused(store: LabStore) -> None:
    with pytest.raises(LabRefused, match="unknown"):
        open_locked(_History(), store, "magic", "long_only", "code-1")  # type: ignore[arg-type]
