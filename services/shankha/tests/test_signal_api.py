from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from signal_service.main import create_app
from signal_service.settings import HeartbeatSettings, StrategySettings
from signal_service.signal_log import SignalRow
from sqlalchemy import Engine, text
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings

T0 = datetime(2026, 12, 1, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
DAY = timedelta(days=1)


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(Path(__file__).resolve().parents[1] / "alembic.ini", settings)
    engine = create_engine_from(settings)
    with engine.begin() as conn:
        conn.execute(text("delete from signal.shadow_decision"))
        conn.execute(text("delete from signal.signal_log"))
    yield engine
    engine.dispose()


@pytest.fixture
def client(settings: DatabaseSettings, engine: Engine) -> Iterator[TestClient]:
    strategy = StrategySettings(strategy="none", sma_fast=10, sma_slow=30)
    with TestClient(create_app(settings, HeartbeatSettings(kafka_bootstrap="unused:9092"), strategy)) as client:
        yield client


def _signal(
    engine: Engine, candle: datetime | None, side: str = "BUY", strategy: str = "sma_cross", symbol: str = "BTCUSD"
) -> str:
    row = SignalRow(uuid4(), strategy, symbol, side, "MARKET", 1, T0, candle)
    with engine.begin() as conn:
        row.insert_into(conn)
    return str(row.signal_id)


def _crossing(engine: Engine, version: int, candle: datetime, seen: datetime, symbol: str = "BTCUSD") -> None:
    sql = text(
        "insert into signal.shadow_decision (id, model_name, model_version, symbol, decision_time, created_at, status) "
        "values (:id, 'tiny', :version, :symbol, :candle, :seen, 'closed')"
    )
    with engine.begin() as conn:
        conn.execute(sql, {"id": uuid4(), "version": version, "symbol": symbol, "candle": candle, "seen": seen})


def _period(start: datetime = T0, end: datetime = T0 + DAY, **more: str) -> dict[str, str]:
    return {"symbol": "BTCUSD", "from": start.isoformat(), "to": end.isoformat(), **more}


def test_signals_of_one_strategy_and_symbol_in_the_period_oldest_first(client: TestClient, engine: Engine) -> None:
    second = _signal(engine, T0 + 5 * MINUTE, side="SELL")
    first = _signal(engine, T0)
    _signal(engine, T0 - MINUTE)
    _signal(engine, T0 + DAY)
    _signal(engine, T0 + MINUTE, strategy="momentum")
    _signal(engine, T0 + MINUTE, symbol="ETHUSD")
    _signal(engine, None, strategy="heartbeat")
    with engine.begin() as conn:
        conn.execute(
            text("update signal.signal_log set expired_at = :t where signal_id = :id"), {"t": T0, "id": second}
        )

    body = client.get("/api/v1/signals", params=_period(strategy="sma_cross")).json()

    assert (body["fast"], body["slow"]) == (10, 30)
    assert [(s["signal_id"], s["side"], s["expired"]) for s in body["signals"]] == [
        (first, "BUY", False),
        (second, "SELL", True),
    ]
    assert [datetime.fromisoformat(s["candle_time"]) for s in body["signals"]] == [T0, T0 + 5 * MINUTE]


def test_a_crossing_has_the_earliest_time_any_model_saw_it(client: TestClient, engine: Engine) -> None:
    _crossing(engine, 3, T0, T0 + 90 * MINUTE)
    _crossing(engine, 4, T0, T0 + 2 * MINUTE)
    _crossing(engine, 3, T0 - MINUTE, T0)
    _crossing(engine, 3, T0 + DAY, T0 + DAY)
    _crossing(engine, 3, T0 + MINUTE, T0 + DAY, symbol="ETHUSD")

    rows: list[dict[str, Any]] = client.get("/api/v1/signals/crossings", params=_period()).json()

    assert [{k: datetime.fromisoformat(v) for k, v in row.items()} for row in rows] == [
        {"decision_time": T0, "seen_at": T0 + 2 * MINUTE}
    ]


@pytest.mark.parametrize("path", ["/api/v1/signals", "/api/v1/signals/crossings"])
def test_bad_periods_are_refused(client: TestClient, path: str) -> None:
    def status(start: datetime, end: datetime) -> int:
        return client.get(path, params=_period(start, end, strategy="sma_cross")).status_code

    assert status(T0, T0 + 180 * DAY) == 200
    assert status(T0, T0 + 180 * DAY + MINUTE) == 422
    assert status(T0, T0) == 422
    assert status(T0.replace(tzinfo=None), T0 + DAY) == 422
    assert client.get(path, params={"symbol": "BTCUSD", "strategy": "sma_cross"}).status_code == 422
