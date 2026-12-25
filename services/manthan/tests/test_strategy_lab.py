from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from research_service.history_store import Coverage
from research_service.lab_store import LabStore
from research_service.strategy_lab import (
    DEVELOPMENT,
    LOCKED,
    LabRefused,
    candidates,
    develop,
    judge_development,
    judge_locked,
    open_locked,
)
from research_service.target_backtest import LabResult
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


def _open(store: LabStore, code: str = "code-1") -> Any:
    return open_locked(_History(), store, "momentum", "long_only", code)  # type: ignore[arg-type]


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


def test_unknown_strategy_is_refused(store: LabStore) -> None:
    with pytest.raises(LabRefused, match="unknown"):
        open_locked(_History(), store, "magic", "long_only", "code-1")  # type: ignore[arg-type]
