from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from math import cos, pi
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx2
import pytest
from alembic import command
from alembic.config import Config
from research_service import paper_report
from research_service.backtester import Trade, run_backtest
from research_service.lab_store import LabStore
from research_service.paper_report import last_days, main, report
from research_service.signal_client import PaperSignal, SignalClient, SignalHistory, SignalUnavailable
from sqlalchemy import Engine, text
from vajra_common.core_client import CoreUnavailable, InstrumentInfo, SignalOrder
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies import Candle, SmaCross

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
T0 = datetime(2026, 12, 1, tzinfo=UTC)
NOW = datetime(2026, 12, 29, 10, 15, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
INSTRUMENT = InstrumentInfo("BTCUSD", Decimal("0.001"), Decimal("0.1"), Decimal("0.0005"))
REPORTS = "select count(*) from research.strategy_run where phase = 'paper_report'"


def test_client_reads_signals_and_crossings() -> None:
    asked: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        asked.append((request.url.path, dict(request.url.params)))
        if request.url.path == "/api/v1/signals/crossings":
            return httpx2.Response(
                200, json=[{"decision_time": "2026-12-01T00:00:00Z", "seen_at": "2026-12-01T00:02:00Z"}]
            )
        signal = {"signal_id": str(UUID(int=7)), "side": "BUY", "candle_time": "2026-12-01T00:00:00Z", "expired": False}
        return httpx2.Response(200, json={"fast": 20, "slow": 60, "signals": [signal]})

    client = SignalClient("http://signal", transport=httpx2.MockTransport(handler))

    end = T0 + timedelta(days=1)
    history = client.signals("sma_cross", "BTCUSD", T0, end)
    assert history == SignalHistory(20, 60, [PaperSignal(UUID(int=7), "BUY", T0, False)])
    assert client.crossings("BTCUSD", T0, end) == {T0: T0 + 2 * MINUTE}
    period = {"symbol": "BTCUSD", "from": T0.isoformat(), "to": end.isoformat()}
    assert asked == [("/api/v1/signals", {"strategy": "sma_cross", **period}), ("/api/v1/signals/crossings", period)]


class _Core:
    """A price that rises and falls by 10% every 12 hours, so each SMA trade earns."""

    def __init__(self) -> None:
        self.orders: dict[UUID, SignalOrder] = {}
        self.error: Exception | None = None
        self.empty = False

    def instrument(self, symbol: str) -> InstrumentInfo:
        if self.error is not None:
            raise self.error
        assert symbol == "BTCUSD"
        return INSTRUMENT

    def candles(self, symbol: str, start: datetime, end: datetime) -> list[Candle]:
        count = 0 if self.empty else (end - start) // MINUTE
        first = (start - T0) // MINUTE
        prices = [Decimal(round(50_000 - 2_500 * cos(2 * pi * i / 720), 1)) for i in range(first, first + count)]
        return [Candle(start + i * MINUTE, p, p, p, p, Decimal(1)) for i, p in enumerate(prices)]

    def signal_orders(self, ids: Sequence[UUID]) -> Mapping[UUID, SignalOrder]:
        return {signal_id: self.orders[signal_id] for signal_id in ids if signal_id in self.orders}

    def close(self) -> None:
        pass


class _Signals:
    def __init__(self) -> None:
        self.found: list[PaperSignal] = []
        self.error: Exception | None = None
        self.fast, self.slow = 20, 60

    def signals(self, strategy: str, symbol: str, start: datetime, end: datetime) -> SignalHistory:
        if self.error is not None:
            raise self.error
        assert (strategy, symbol) == ("sma_cross", "BTCUSD")
        return SignalHistory(self.fast, self.slow, self.found)

    def crossings(self, symbol: str, start: datetime, end: datetime) -> dict[datetime, datetime]:
        return {}

    def close(self) -> None:
        pass


def _trade_everything(core: _Core, signals: _Signals, start: datetime, end: datetime) -> list[Trade]:
    """Paper that does exactly what the backtest does, at the open without slippage."""
    candles = core.candles("BTCUSD", start - 60 * MINUTE, end)
    trades = run_backtest(candles, SmaCross(), Decimal("0.001"), Decimal("0.0005"), Decimal(0)).trades
    for trade in trades:
        legs = [("BUY", trade.entry_time, trade.entry_price), ("SELL", trade.exit_time, trade.exit_price)]
        for side, filled_at, price in legs[: 1 if trade.closed_at_end else 2]:
            signal_id = UUID(int=len(signals.found) + 1)
            signals.found.append(PaperSignal(signal_id, side, filled_at - MINUTE, False))
            core.orders[signal_id] = SignalOrder("FILLED", None, 1, price, price * Decimal("0.0000005"))
    return trades


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(ALEMBIC_INI, settings)
    engine = create_engine_from(settings)
    with engine.begin() as conn:
        conn.execute(text("delete from research.strategy_run"))
    yield engine
    engine.dispose()


@pytest.fixture
def core() -> _Core:
    return _Core()


@pytest.fixture
def signals() -> _Signals:
    return _Signals()


@pytest.fixture
def run_main(
    settings: DatabaseSettings, engine: Engine, core: _Core, signals: _Signals, monkeypatch: pytest.MonkeyPatch
) -> None:
    """main() with the test database and the fake services."""
    monkeypatch.setattr(paper_report, "DatabaseSettings", lambda: settings)
    monkeypatch.setattr(paper_report, "CoreClient", lambda url: core)
    monkeypatch.setattr(paper_report, "SignalClient", lambda url: signals)
    monkeypatch.setenv("CORE_BASE_URL", "http://core")
    monkeypatch.setenv("SIGNAL_BASE_URL", "http://signal")


def _count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text(REPORTS)).scalar_one())


def test_period_is_the_last_full_utc_days() -> None:
    assert last_days(NOW, 28) == (T0, T0 + timedelta(days=28))
    assert last_days(T0, 1) == (T0 - timedelta(days=1), T0)


def test_paper_that_does_what_the_backtest_does_is_a_stored_yes(engine: Engine, core: _Core, signals: _Signals) -> None:
    period = last_days(NOW, 28)
    trades = _trade_everything(core, signals, *period)
    assert len(trades) > 50

    run = report(core, signals, LabStore(engine), period, "code-1")  # type: ignore[arg-type]

    assert run.passed
    assert run.metrics["outcomes"] == {"captured": sum(not t.closed_at_end for t in trades)}
    assert LabStore(engine).latest("sma_cross", "long_only", "paper_report") == run
    with engine.connect() as conn:
        assert conn.execute(text("select range_start, range_end from research.strategy_run")).one() == period


def test_a_short_period_is_a_stored_no_and_every_run_is_kept(engine: Engine, core: _Core, signals: _Signals) -> None:
    period = last_days(NOW, 2)
    _trade_everything(core, signals, *period)

    runs = [report(core, signals, LabStore(engine), period, "code-1") for _ in range(2)]  # type: ignore[arg-type]

    assert [c["rule"] for c in runs[0].metrics["checks"] if not c["passed"]] == ["at least 28 days"]
    assert not runs[0].passed
    assert _count(engine) == 2


def test_backtest_uses_the_sma_lengths_signal_service_runs_with(engine: Engine, core: _Core, signals: _Signals) -> None:
    signals.fast, signals.slow = 5, 15

    run = report(core, signals, LabStore(engine), last_days(NOW, 1), "code-1")  # type: ignore[arg-type]

    assert (run.params["fast"], run.params["slow"]) == (5, 15)
    assert run.metrics["missing_candles"] == 0


@pytest.mark.usefixtures("run_main")
def test_output_says_what_happened(engine: Engine, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["2"]) == 0

    out = capsys.readouterr().out
    for part in (
        "sma_cross 20/60 on BTCUSD",
        " (2 days)",
        "no signal, reason unknown",
        "captured: 0.0%",
        "fill cost: no fills",
        "matched trades: paper +0.000, backtest +0.000 USD",
        "FAIL at least 28 days: 2",
        "fit for real money: NO",
        "A YES turns nothing on.",
    ):
        assert part in out
    assert _count(engine) == 1


@pytest.mark.usefixtures("run_main")
@pytest.mark.parametrize(
    ("break_it", "message"),
    [
        (lambda core, signals: setattr(core, "error", CoreUnavailable("core is down")), "core is down"),
        (lambda core, signals: setattr(signals, "error", SignalUnavailable("signal is down")), "signal is down"),
        (lambda core, signals: setattr(core, "empty", True), "not enough candles"),
        (lambda core, signals: setattr(core, "error", KeyError("BTCUSD")), "BTCUSD"),
    ],
)
def test_a_service_that_cannot_answer_is_refused_and_nothing_is_stored(
    engine: Engine, core: _Core, signals: _Signals, capsys: pytest.CaptureFixture[str], break_it: Any, message: str
) -> None:
    break_it(core, signals)

    assert main(["1"]) == 1

    err = capsys.readouterr().err
    assert err.startswith("refused: ") and message in err and err.count("\n") == 1
    assert _count(engine) == 0


@pytest.mark.usefixtures("run_main")
def test_a_core_without_the_new_endpoint_is_refused(
    engine: Engine, core: _Core, capsys: pytest.CaptureFixture[str]
) -> None:
    request = httpx2.Request("GET", "http://core/api/v1/orders/by-signal")
    core.error = httpx2.HTTPStatusError("400 Bad Request", request=request, response=httpx2.Response(400))

    assert main(["1"]) == 1
    assert "400 Bad Request" in capsys.readouterr().err
    assert _count(engine) == 0


@pytest.mark.usefixtures("run_main")
@pytest.mark.parametrize("name", ["CORE_BASE_URL", "SIGNAL_BASE_URL"])
def test_missing_address_is_refused(
    engine: Engine, name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(name, "")

    assert main([]) == 1
    assert capsys.readouterr().err == f"refused: {name} is not set\n"
    assert _count(engine) == 0


@pytest.mark.usefixtures("run_main")
@pytest.mark.parametrize("args", [["0"], ["181"], ["-3"], ["abc"], ["2.5"], ["28", "x"]])
def test_wrong_arguments_print_the_usage(engine: Engine, args: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(args) == 2
    assert "python -m research_service.paper_report" in capsys.readouterr().err
    assert _count(engine) == 0


def test_migration_goes_down_and_up_with_a_stored_report(engine: Engine, settings: DatabaseSettings) -> None:
    LabStore(engine).record("sma_cross", "long_only", "paper_report", last_days(NOW, 1), {}, {}, False, "code-1")
    config = Config(str(ALEMBIC_INI))
    config.attributes["settings"] = settings

    command.downgrade(config, "0009")
    assert _count(engine) == 1
    command.upgrade(config, "head")

    assert _count(engine) == 1
