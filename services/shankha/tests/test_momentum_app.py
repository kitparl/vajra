from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from signal_service.main import create_app
from signal_service.momentum_store import Decision, MomentumStore
from signal_service.settings import HeartbeatSettings, StrategySettings
from sqlalchemy import Engine, text
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings


@pytest.fixture
def engine(settings: DatabaseSettings, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    for name in ("MOMENTUM", "MOMENTUM_SYMBOL", "MOMENTUM_SIZE"):
        monkeypatch.delenv(name, raising=False)
    run_migrations(Path(__file__).resolve().parents[1] / "alembic.ini", settings)
    eng = create_engine_from(settings)
    with eng.begin() as conn:
        conn.execute(text("delete from signal.momentum_decision"))
        conn.execute(text("delete from signal.alert_outbox"))
    yield eng
    eng.dispose()


def _tasks(settings: DatabaseSettings, mode: str = "PAPER", strategy: str = "sma_cross") -> list[str]:
    """Names of the strategy tasks that run after start-up."""
    heartbeat = HeartbeatSettings(kafka_bootstrap="localhost:1", trading_mode=mode)  # type: ignore[arg-type]
    chosen = StrategySettings(strategy=strategy, core_base_url="http://unused")  # type: ignore[arg-type]
    app = create_app(settings, heartbeat, chosen)
    with TestClient(app):
        return [task.get_name() for task in app.state.tasks if not task.done()]


def _alerts(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        return list(conn.execute(text("select code from signal.alert_outbox")).scalars())


def test_off_by_default(settings: DatabaseSettings, engine: Engine) -> None:
    assert _tasks(settings) == ["sma_cross"]
    assert _alerts(engine) == []


def test_runs_next_to_sma(settings: DatabaseSettings, engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOMENTUM", "enabled")
    assert _tasks(settings) == ["sma_cross", "momentum"]
    assert _alerts(engine) == []


@pytest.mark.parametrize(
    ("env", "mode", "strategy"),
    [
        ({"MOMENTUM": "yes"}, "PAPER", "sma_cross"),
        ({"MOMENTUM": "enabled", "MOMENTUM_SIZE": "0"}, "PAPER", "sma_cross"),
        ({"MOMENTUM": "enabled", "MOMENTUM_SYMBOL": "BTCUSD"}, "PAPER", "sma_cross"),
        ({"MOMENTUM": "enabled"}, "DELTA_TESTNET", "sma_cross"),
        ({"MOMENTUM": "enabled"}, "PAPER", "heartbeat"),
        ({"MOMENTUM": "enabled"}, "PAPER", "none"),
    ],
    ids=["typo", "size", "same-symbol", "not-paper", "heartbeat", "none"],
)
def test_refused_with_one_alert_and_the_strategy_goes_on(
    settings: DatabaseSettings,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    env: dict[str, str],
    mode: str,
    strategy: str,
) -> None:
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert _tasks(settings, mode, strategy) == ([] if strategy == "none" else [strategy])
    assert _alerts(engine) == ["MOMENTUM_UNAVAILABLE"]


def test_decisions_endpoint(settings: DatabaseSettings, engine: Engine) -> None:
    decided = datetime(2026, 3, 1, 0, 2, tzinfo=UTC)
    MomentumStore(engine).record(
        Decision("ETHUSD", date(2026, 2, 28), decided, Decimal("90.5"), Decimal(100), 0, 0, False, "NONE", None, None),
        None,
    )
    app = create_app(settings, HeartbeatSettings(kafka_bootstrap="unused:1"), StrategySettings(strategy="none"))
    with TestClient(app) as client:
        (row,) = client.get("/api/v1/momentum/decisions").json()
        assert client.get("/api/v1/momentum/decisions?limit=401").status_code == 422
    assert (row["symbol"], row["day"], row["target"], row["action"]) == ("ETHUSD", "2026-02-28", 0, "NONE")


def _summary(settings: DatabaseSettings) -> dict[str, object]:
    app = create_app(
        settings, HeartbeatSettings(kafka_bootstrap="localhost:1"), StrategySettings(core_base_url="http://unused")
    )
    with TestClient(app) as client:
        return client.get("/api/v1/momentum/summary").json()


def test_summary_when_off(settings: DatabaseSettings, engine: Engine) -> None:
    body = _summary(settings)
    assert (body["enabled"], body["running"], body["reason"], body["symbol"]) == (False, False, None, "ETHUSD")


def test_summary_when_running(settings: DatabaseSettings, engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MOMENTUM", "enabled")
    monkeypatch.setenv("MOMENTUM_SYMBOL", "SOLUSD")
    body = _summary(settings)
    assert (body["enabled"], body["running"], body["reason"], body["symbol"]) == (True, True, None, "SOLUSD")
    trial = body["trial"]
    assert isinstance(trial, dict)
    assert (trial["start"], trial["end"], trial["days"]) == ("2026-12-25", "2027-06-25", 182)


def test_summary_says_why_it_was_refused(
    settings: DatabaseSettings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MOMENTUM", "enabled")
    monkeypatch.setenv("MOMENTUM_SYMBOL", "BTCUSD")
    body = _summary(settings)
    assert (body["enabled"], body["running"]) == (True, False)
    assert "SMA trades BTCUSD already" in str(body["reason"])


def test_summary_with_invalid_settings(
    settings: DatabaseSettings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MOMENTUM", "yes")
    body = _summary(settings)
    assert (body["enabled"], body["running"], body["reason"]) == (True, False, "invalid settings")


def test_summary_knows_a_decided_day(settings: DatabaseSettings, engine: Engine) -> None:
    day = date(2026, 12, 24)
    assert str(day) in _summary(settings)["missing_days"]  # type: ignore[operator]
    decided = datetime(2026, 12, 25, 0, 2, tzinfo=UTC)
    MomentumStore(engine).record(
        Decision("ETHUSD", day, decided, None, None, None, 0, False, "SKIPPED", None, "no candle"), None
    )
    assert str(day) not in _summary(settings)["missing_days"]  # type: ignore[operator]
