from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import pytest
from research_service import strategy_lab
from research_service.history_store import Coverage
from research_service.lab_store import LabStore
from research_service.signal_client import SignalClient, SignalUnavailable
from research_service.strategy_lab import DEVELOPMENT, FORWARD, LabRefused, forward
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle

SERVICE_ROOT = Path(__file__).resolve().parents[1]
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)


@pytest.fixture
def store(settings: DatabaseSettings) -> Iterator[LabStore]:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    engine = create_engine_from(settings)
    with engine.begin() as conn:
        conn.execute(text("delete from research.strategy_run"))
    yield LabStore(engine)
    engine.dispose()


class _History:
    """Ready daily bars instead of minutes: the same change every day in both symbols, stored up to `end`."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, end: datetime, growth: float = 1.01, missing: int = 0) -> None:
        self.end, self.growth, self.missing = end, growth, missing
        self.ranges: list[tuple[datetime, datetime]] = []
        monkeypatch.setattr(strategy_lab, "to_bars", lambda bars, length: list(bars))

    def coverage(self, symbol: str) -> Coverage:
        first = datetime(2024, 2, 15, tzinfo=UTC)
        return Coverage(symbol, first, self.end - timedelta(minutes=1), 1, self.missing, 0, [], 0, 0)

    def candles(self, symbol: str, start: datetime, end: datetime) -> Iterator[Candle]:
        self.ranges.append((start, end))
        base = datetime(2026, 11, 1, tzinfo=UTC)
        for i in range((start - base).days, (min(end, self.end) - base).days):
            opened, close = 100 * self.growth**i, 100 * self.growth ** (i + 1)
            low, high = sorted((opened, close))
            yield Candle(base + i * DAY, *(Decimal(str(p)) for p in (opened, high, low, close, 1)))

    def funding(self, symbol: str, start: datetime, end: datetime) -> dict[datetime, Decimal]:
        self.ranges.append((start, end))
        return {start + h * HOUR: Decimal("0.01") for h in range((end - start) // HOUR)}


def _paper(end: datetime, wrong: int = 0, missing: int = 0) -> list[dict[str, Any]]:
    """Paper decisions for every day traded before `end`: long all the time, except the first `wrong` ones."""
    first = FORWARD[0] - DAY  # its close decides the first day of the trial
    count = (end - FORWARD[0]).days
    return [{"day": str((first + i * DAY).date()), "target": int(i >= wrong)} for i in range(count - missing)]


def _forward(history: _History, store: LabStore, decisions: list[dict[str, Any]] | None) -> strategy_lab.ForwardReport:
    return forward(history, store, decisions, "code-1")  # type: ignore[arg-type]


def test_period_is_the_agreed_one() -> None:
    assert FORWARD == (datetime(2026, 12, 25, tzinfo=UTC), datetime(2027, 6, 25, tzinfo=UTC))


def test_before_the_end_it_shows_the_score_and_records_nothing(
    store: LabStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    end = FORWARD[0] + 10 * DAY
    report = _forward(_History(monkeypatch, end), store, _paper(end))

    assert (report.end, report.run) == (end, None)
    assert report.metrics["symbols"]["ETHUSD"]["net"] > 0
    assert report.agreement is not None
    assert (report.agreement.same, report.agreement.days, report.agreement.missing) == (10, 10, [])
    assert store.count() == 0


def test_nothing_to_show_on_the_first_day(store: LabStore, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(LabRefused, match="no full day"):
        _forward(_History(monkeypatch, FORWARD[0]), store, [])


def test_verdict_is_recorded_once_and_never_reads_past_the_end(
    store: LabStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    later = FORWARD[1] + 30 * DAY
    history = _History(monkeypatch, later)

    report = _forward(history, store, _paper(later))

    assert report.run is not None and report.run.passed and report.run.phase == "forward"
    assert report.end == max(end for _, end in history.ranges) == FORWARD[1]
    assert report.agreement is not None and report.agreement.days == 182
    with pytest.raises(LabRefused, match="already"):
        _forward(history, store, _paper(later))
    with pytest.raises(IntegrityError):
        store.record("momentum", "long_only", "forward", DEVELOPMENT, {}, {}, True, "code-1")
    assert store.count() == 1


@pytest.mark.parametrize(("wrong", "missing", "passes"), [(9, 0, True), (10, 0, False), (0, 100, True)])
def test_95_percent_of_the_targets_must_be_equal(
    store: LabStore, monkeypatch: pytest.MonkeyPatch, wrong: int, missing: int, passes: bool
) -> None:
    """182 days: 9 wrong ones are 4.9%. Days without a decision are listed, not counted: the laptop may be off."""
    report = _forward(_History(monkeypatch, FORWARD[1]), store, _paper(FORWARD[1], wrong, missing))

    assert report.run is not None and report.run.passed is passes
    assert report.agreement is not None and len(report.agreement.missing) == missing


def test_a_skipped_decision_counts_as_different(store: LabStore, monkeypatch: pytest.MonkeyPatch) -> None:
    end = FORWARD[0] + 4 * DAY
    decisions = _paper(end)
    decisions[0]["target"] = None

    report = _forward(_History(monkeypatch, end), store, decisions)

    assert report.agreement is not None
    assert (report.agreement.same, report.agreement.days) == (3, 4)


@pytest.mark.parametrize("decisions", [None, []], ids=["unreachable", "none-stored"])
def test_no_verdict_without_paper_decisions(
    store: LabStore, monkeypatch: pytest.MonkeyPatch, decisions: list[dict[str, Any]] | None
) -> None:
    report = _forward(_History(monkeypatch, FORWARD[1]), store, decisions)

    assert report.run is None
    assert report.metrics["symbols"]["BTCUSD"]["net"] > 0
    assert store.count() == 0


def test_never_long_is_no_pass(store: LabStore, monkeypatch: pytest.MonkeyPatch) -> None:
    decisions = [row | {"target": 0} for row in _paper(FORWARD[1])]
    report = _forward(_History(monkeypatch, FORWARD[1], growth=0.99), store, decisions)

    assert report.agreement is not None and report.agreement.same == 182
    assert report.run is not None and not report.run.passed


def test_history_with_holes_is_refused(store: LabStore, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(LabRefused, match="incomplete"):
        _forward(_History(monkeypatch, FORWARD[1], missing=1), store, _paper(FORWARD[1]))


def test_client_reads_the_decisions() -> None:
    seen: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=[{"day": "2026-12-24", "target": 0}])

    client = SignalClient("http://signal", transport=httpx2.MockTransport(handler))
    assert client.momentum_decisions("ETHUSD") == [{"day": "2026-12-24", "target": 0}]
    assert (seen[0].url.path, dict(seen[0].url.params)) == (
        "/api/v1/momentum/decisions",
        {"symbol": "ETHUSD", "limit": "400"},
    )
    broken = SignalClient("http://signal", transport=httpx2.MockTransport(lambda _: httpx2.Response(500)))
    with pytest.raises(SignalUnavailable):
        broken.momentum_decisions("ETHUSD")
