import json
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from signal_service.main import create_app
from signal_service.settings import HeartbeatSettings, StrategySettings
from signal_service.shadow_book import ShadowState
from sqlalchemy import Engine, text
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies.features import FEATURE_NAMES

SERVICE_ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 1, 1, 8, 0, tzinfo=UTC)


@pytest.fixture
def engine(settings: DatabaseSettings) -> Iterator[Engine]:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    eng = create_engine_from(settings)
    with eng.begin() as conn:
        conn.execute(text("delete from signal.shadow_decision"))
    yield eng
    eng.dispose()


@pytest.fixture
def client(settings: DatabaseSettings, engine: Engine) -> TestClient:
    unreachable = HeartbeatSettings(kafka_bootstrap="localhost:1")
    return TestClient(create_app(settings, unreachable, StrategySettings(strategy="none")))


def _loaded(fake_model: Any) -> ShadowState:
    return ShadowState(enabled=True, model=fake_model(), reason=None)


def _seed(
    engine: Engine,
    minute: int,
    *,
    version: int = 1,
    allow: bool | None = True,
    status: str = "closed",
    net: str | None = None,
    fees: str | None = None,
) -> None:
    sql = text(
        "insert into signal.shadow_decision (id, model_name, model_version, symbol, decision_time, created_at, "
        "probability, would_allow, status, entry_price, exit_price, fees, net_pnl) values "
        "(:id, 'tiny', :v, 'BTCUSD', :t, :t, 0.7, :allow, :status, 100, 101, :fees, :net)"
    )
    with engine.begin() as conn:
        conn.execute(
            sql,
            {
                "id": uuid.uuid4(),
                "v": version,
                "t": T0 + timedelta(minutes=minute),
                "allow": allow,
                "status": status,
                "fees": fees,
                "net": net,
            },
        )


def test_summary_groups_allowed_blocked_all(client: TestClient, engine: Engine, fake_model: Any) -> None:
    _seed(engine, 0, allow=True, net="10.5", fees="0.5")
    _seed(engine, 1, allow=True, net="-4", fees="0.5")
    _seed(engine, 2, allow=True, net="3", fees="0.5")
    _seed(engine, 3, allow=False, net="-2", fees="0.25")
    _seed(engine, 4, allow=False, net="6", fees="0.25")
    _seed(engine, 5, allow=True, status="open")
    _seed(engine, 6, allow=None, status="no_features")
    _seed(engine, 7, version=2, allow=True, net="999", fees="9")  # another version: not in the groups
    client.app.state.shadow = _loaded(fake_model)  # type: ignore[attr-defined]

    response = client.get("/api/v1/shadow/summary")

    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert body["model"] == {"name": "tiny", "version": 1, "loaded": True, "reason": None}
    assert datetime.fromisoformat(body["since"]) == T0
    assert body["counts"] == {
        "decisions": 7,
        "allowed": 4,
        "blocked": 2,
        "open": 1,
        "no_features": 1,
        "error": 0,
        "model_replaced": 0,
    }
    assert {k: Decimal(v) for k, v in body["allowed"].items() if k != "trades"} == {
        "net_pnl": Decimal("9.5"),
        "fees": Decimal("1.5"),
        "win_rate": Decimal(2) / Decimal(3),
    }
    assert body["allowed"]["trades"] == 3
    assert body["blocked"]["trades"] == 2
    assert Decimal(body["blocked"]["net_pnl"]) == Decimal("4")
    assert Decimal(body["blocked"]["win_rate"]) == Decimal("0.5")
    assert body["all"]["trades"] == 5
    assert Decimal(body["all"]["net_pnl"]) == Decimal("13.5")
    assert Decimal(body["all"]["fees"]) == Decimal("2")
    assert Decimal(body["all"]["win_rate"]) == Decimal("0.6")


def test_summary_when_disabled(client: TestClient, engine: Engine) -> None:
    response = client.get("/api/v1/shadow/summary")

    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is False
    assert body["model"] == {"name": None, "version": None, "loaded": False, "reason": None}
    assert body["since"] is None
    assert body["counts"] == {
        "decisions": 0,
        "allowed": 0,
        "blocked": 0,
        "open": 0,
        "no_features": 0,
        "error": 0,
        "model_replaced": 0,
    }
    assert body["all"] == {"trades": 0, "net_pnl": "0", "fees": "0", "win_rate": None}


def test_summary_when_rejected_shows_reason(client: TestClient, engine: Engine) -> None:
    client.app.state.shadow = ShadowState(enabled=True, model=None, reason="feature list mismatch")  # type: ignore[attr-defined]

    body = client.get("/api/v1/shadow/summary").json()

    assert body["enabled"] is True
    assert body["model"]["loaded"] is False
    assert body["model"]["reason"] == "feature list mismatch"
    assert body["allowed"]["win_rate"] is None


def test_decisions_newest_first_and_limit_422(client: TestClient, engine: Engine) -> None:
    for minute in range(3):
        _seed(engine, minute, version=minute + 1, net=str(minute), fees="0.1")

    body = client.get("/api/v1/shadow/decisions", params={"limit": 2}).json()

    assert [row["model_version"] for row in body] == [3, 2]
    assert set(body[0]) == {
        "model_version",
        "decision_time",
        "probability",
        "would_allow",
        "status",
        "reason",
        "entry_price",
        "exit_price",
        "net_pnl",
    }
    assert datetime.fromisoformat(body[0]["decision_time"]) == T0 + timedelta(minutes=2)
    assert Decimal(body[0]["net_pnl"]) == 2
    assert Decimal(body[0]["entry_price"]) == 100
    assert len(client.get("/api/v1/shadow/decisions").json()) == 3
    assert client.get("/api/v1/shadow/decisions", params={"limit": 0}).status_code == 422
    assert client.get("/api/v1/shadow/decisions", params={"limit": 201}).status_code == 422


def test_summary_has_days_observed_and_model_replaced_count(
    client: TestClient, engine: Engine, fake_model: Any
) -> None:
    now = datetime.now(UTC)
    old = (now - timedelta(days=15, hours=1) - T0) // timedelta(minutes=1)
    _seed(engine, old, allow=True, net="2", fees="0.1")
    _seed(engine, old + 5, allow=True, status="model_replaced")
    client.app.state.shadow = _loaded(fake_model)  # type: ignore[attr-defined]

    body = client.get("/api/v1/shadow/summary").json()

    assert body["days_observed"] == 15
    assert body["counts"]["model_replaced"] == 1
    assert body["allowed"]["trades"] == 1


def test_summary_days_observed_is_zero_without_decisions(client: TestClient, fake_model: Any) -> None:
    client.app.state.shadow = _loaded(fake_model)  # type: ignore[attr-defined]

    assert client.get("/api/v1/shadow/summary").json()["days_observed"] == 0


def _reference() -> dict[str, Any]:
    return {name: {"edges": [0.1 * i for i in range(1, 10)], "expected": [0.1] * 10} for name in FEATURE_NAMES}


def _seed_features(engine: Engine, minute: int, features: dict[str, float]) -> None:
    sql = text(
        "insert into signal.shadow_decision (id, model_name, model_version, symbol, decision_time, created_at, "
        "status, features) values (:id, 'tiny', 1, 'BTCUSD', :t, :t, 'closed', cast(:f as jsonb))"
    )
    with engine.begin() as conn:
        conn.execute(sql, {"id": uuid.uuid4(), "t": T0 + timedelta(minutes=minute), "f": json.dumps(features)})


def test_drift_endpoint_reports_per_feature_status(client: TestClient, engine: Engine, fake_model: Any) -> None:
    shifted = FEATURE_NAMES[0]
    for i in range(200):
        value = (i + 0.5) / 200
        _seed_features(engine, i, {name: 5.0 if name == shifted else value for name in FEATURE_NAMES})
    client.app.state.shadow = ShadowState(enabled=True, model=fake_model(drift_reference=_reference()), reason=None)  # type: ignore[attr-defined]

    body = client.get("/api/v1/shadow/drift").json()

    assert body["model"] == {"name": "tiny", "version": 1, "loaded": True, "reason": None}
    assert (body["status"], body["samples"], body["window"]) == ("alert", 200, 200)
    statuses = {f["name"]: f["status"] for f in body["features"]}
    assert statuses == {name: "alert" if name == shifted else "ok" for name in FEATURE_NAMES}
    assert all(isinstance(f["psi"], float) for f in body["features"])


def test_drift_endpoint_no_reference(client: TestClient, engine: Engine, fake_model: Any) -> None:
    client.app.state.shadow = _loaded(fake_model)  # type: ignore[attr-defined]

    body = client.get("/api/v1/shadow/drift").json()

    assert (body["status"], body["features"]) == ("no_reference", [])


def test_drift_endpoint_when_shadow_off(client: TestClient, engine: Engine) -> None:
    body = client.get("/api/v1/shadow/drift").json()

    assert body["model"]["loaded"] is False
    assert (body["status"], body["samples"], body["features"]) == ("no_reference", 0, [])


# --- champion vs challenger ----------------------------------------------------------------------


def _both_loaded(client: TestClient, fake_model: Any) -> None:
    client.app.state.shadow = _loaded(fake_model)  # type: ignore[attr-defined]
    client.app.state.challenger = ShadowState(enabled=True, model=fake_model(version=2), reason=None)  # type: ignore[attr-defined]


def test_comparison_counts_only_trades_closed_for_both(client: TestClient, engine: Engine, fake_model: Any) -> None:
    _seed(engine, 0, version=1, allow=False, net="2")
    _seed(engine, 0, version=2, allow=True, net="2")
    _seed(engine, 1, version=1, allow=True, net="-1")
    _seed(engine, 1, version=2, allow=True, net="-1")
    _seed(engine, 2, version=1, allow=True, net="50")  # the challenger never saw it
    _seed(engine, 3, version=1, allow=True, net="50")
    _seed(engine, 3, version=2, allow=False, status="open")
    _seed(engine, 4, version=1, allow=True, net="50")
    _seed(engine, 4, version=2, allow=None, status="error")
    _seed(engine, 5, version=1, allow=True, net="50")
    _seed(engine, 5, version=3, allow=False, net="50")  # another version
    _both_loaded(client, fake_model)

    body = client.get("/api/v1/shadow/comparison").json()

    assert (body["champion"]["version"], body["challenger"]["version"]) == (1, 2)
    assert (body["pairs"], body["disagreements"]) == (2, 1)
    assert [Decimal(body[k]) for k in ("champion_net", "challenger_net", "difference")] == [-1, 1, 2]
    assert body["verdict"] == "not_enough_data"
    assert body["needed"] == {"days": 14, "disagreements": 30}


def test_comparison_without_challenger(client: TestClient, engine: Engine, fake_model: Any) -> None:
    _seed(engine, 0, allow=True, net="2")
    client.app.state.shadow = _loaded(fake_model)  # type: ignore[attr-defined]

    body = client.get("/api/v1/shadow/comparison").json()

    assert body["challenger"] == {"name": None, "version": None, "loaded": False, "reason": None}
    assert (body["verdict"], body["pairs"], body["difference"]) == ("not_enough_data", 0, "0")


def test_challenger_rows_stay_out_of_decisions_and_summary(client: TestClient, engine: Engine, fake_model: Any) -> None:
    for version in (1, 2, 3):
        _seed(engine, version, version=version, allow=True, net="1", fees="0.1")
    _both_loaded(client, fake_model)

    assert [d["model_version"] for d in client.get("/api/v1/shadow/decisions").json()] == [3, 1]
    assert client.get("/api/v1/shadow/summary").json()["counts"]["decisions"] == 1
