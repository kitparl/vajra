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
