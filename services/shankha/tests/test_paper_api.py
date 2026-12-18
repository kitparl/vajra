from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from signal_service.main import create_app
from signal_service.settings import HeartbeatSettings, StrategySettings
from sqlalchemy import Engine, text
from test_shadow_model import _paper_bundle
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(Path(__file__).resolve().parents[1] / "alembic.ini", settings)
    engine = create_engine_from(settings)
    with engine.begin() as conn:
        conn.execute(text("delete from signal.paper_decision"))
        conn.execute(text("delete from signal.alert_outbox"))
    yield engine
    engine.dispose()


def _client(settings: DatabaseSettings, *, testnet: bool = False) -> TestClient:
    heartbeat = HeartbeatSettings(kafka_bootstrap="unused:9092", trading_mode="DELTA_TESTNET" if testnet else "PAPER")
    return TestClient(create_app(settings, heartbeat, StrategySettings(core_base_url="http://unused")))


def test_disabled_and_non_paper_ignore_filter(
    settings: DatabaseSettings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _client(settings) as client:
        assert client.get("/api/v1/paper/summary").json()["enabled"] is False
    monkeypatch.setenv("PAPER_MODEL", "enabled")
    with _client(settings, testnet=True) as client:
        assert client.get("/api/v1/paper/summary").json()["enabled"] is False
        assert client.get("/api/v1/paper/decisions?limit=201").status_code == 422
    with engine.connect() as conn:
        assert conn.scalar(text("select count(*) from signal.alert_outbox")) == 0


def test_missing_pin_stays_enabled_and_warns(
    settings: DatabaseSettings, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PAPER_MODEL", "enabled")
    with _client(settings) as client:
        response = client.get("/api/v1/paper/summary").json()
        assert response["enabled"] and not response["model"]["loaded"]
        assert response["model"]["reason"]
    with engine.connect() as conn:
        assert conn.execute(text("select code from signal.alert_outbox")).scalar_one() == "PAPER_MODEL_UNAVAILABLE"


def test_summary_scoped_to_pin_and_recent_across_pins(
    settings: DatabaseSettings, engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pin = _paper_bundle(tmp_path)
    monkeypatch.setenv("PAPER_MODEL", "enabled")
    monkeypatch.setenv("PAPER_MODEL_DIR", str(tmp_path))
    monkeypatch.setenv("PAPER_MODEL_MANIFEST_SHA256", pin)
    with engine.begin() as conn:
        conn.execute(
            text("""
            insert into signal.paper_decision
            (strategy,symbol,decision_time,manifest_sha256,model_version,verdict,probability,threshold)
            values ('sma_cross','BTCUSD','2026-01-01',:pin,3,'block',0.2,0.55),
                   ('sma_cross','BTCUSD','2026-01-02','old',2,'error',null,null)
        """),
            {"pin": pin},
        )
    with _client(settings) as client:
        response = client.get("/api/v1/paper/summary").json()
        assert response["model"]["loaded"] and response["model"]["version"] == 3
        assert response["counts"] == {"allow": 0, "block": 1, "error": 0, "no_features": 0}
        (newest,) = client.get("/api/v1/paper/decisions?limit=1").json()
        assert newest["model_version"] == 2 and newest["verdict"] == "error"
        assert client.get("/api/v1/paper/decisions").json()[1]["probability"] == 0.2
