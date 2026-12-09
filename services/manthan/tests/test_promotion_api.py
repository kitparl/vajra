# ruff: noqa: F811  (fixtures imported from test_experiment_api are redefined by name as test arguments)
import threading
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from research_service.main import create_app
from research_service.model_registry import STATUS_PAPER, InvalidTransition, ModelRegistry
from research_service.promotion_gate import GateReport
from research_service.settings import ResearchSettings
from research_service.signal_client import SignalClient
from sqlalchemy import Engine, text

# fixtures (migrated, small_windows) and helpers come from the experiment api tests
from test_experiment_api import _body, _core, migrated, small_windows  # noqa: F401
from test_promotion_gate import make_summary
from vajra_common.db import create_engine_from
from vajra_common.settings import DatabaseSettings


class FakeSignal:
    """Stands in for signal-service: returns `summary`, or the given HTTP status."""

    def __init__(self, summary: dict[str, Any] | None = None, status: int = 200) -> None:
        self.summary = summary
        self.status = status

    def client(self) -> SignalClient:
        def handler(request: httpx2.Request) -> httpx2.Response:
            assert request.url.path == "/api/v1/shadow/summary"
            if self.status != 200:
                return httpx2.Response(self.status)
            return httpx2.Response(200, json=self.summary)

        return SignalClient("http://signal", transport=httpx2.MockTransport(handler))


@pytest.fixture
def engine(migrated: DatabaseSettings) -> Iterator[Engine]:
    eng = create_engine_from(migrated)
    with eng.begin() as conn:
        conn.execute(text("delete from research.model_promotion"))
    yield eng
    eng.dispose()


def _app(migrated: DatabaseSettings, tmp_path: Path, signal: FakeSignal | None) -> TestClient:
    research = ResearchSettings(core_base_url="http://core", artifacts_dir=tmp_path)
    return TestClient(create_app(migrated, research, _core(), signal=None if signal is None else signal.client()))


def _shadow_model(client: TestClient, engine: Engine, status: str = "shadow") -> dict[str, Any]:
    model = client.post("/api/v1/experiments/regime-filter", json=_body()).json()["model_version"]
    with engine.begin() as conn:
        conn.execute(
            text("update research.model_version set status = :s where id = :id"), {"s": status, "id": model["id"]}
        )
    return model


def _summary_for(registered: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    base = make_summary(
        model={"name": registered["name"], "version": registered["version"], "loaded": True, "reason": None}
    )
    return base | overrides


def _audit_count(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("select count(*) from research.model_promotion")).scalar_one())


def _status(client: TestClient, model: dict[str, Any]) -> str:
    return str(client.get(f"/api/v1/models/{model['id']}").json()["status"])


def test_gate_endpoint_returns_report(migrated: DatabaseSettings, engine: Engine, tmp_path: Path) -> None:
    with _app(migrated, tmp_path, None) as client:
        model = _shadow_model(client, engine)
    with _app(migrated, tmp_path, FakeSignal(_summary_for(model))) as client:
        response = client.get(f"/api/v1/models/{model['id']}/gate")

    assert response.status_code == 200
    body = response.json()
    assert body["passed"] is True
    assert len(body["checks"]) == 7
    assert set(body["checks"][0]) == {"name", "passed", "detail"}


def test_promote_success_sets_paper_and_writes_audit_row(
    migrated: DatabaseSettings, engine: Engine, tmp_path: Path
) -> None:
    with _app(migrated, tmp_path, None) as client:
        model = _shadow_model(client, engine)
    with _app(migrated, tmp_path, FakeSignal(_summary_for(model))) as client:
        response = client.post(f"/api/v1/models/{model['id']}/promote")

        assert response.status_code == 200
        assert response.json()["status"] == "paper"
        assert _status(client, model) == "paper"
    assert _audit_count(engine) == 1
    with engine.connect() as conn:
        row = conn.execute(text("select from_status, to_status, report from research.model_promotion")).one()
    assert (row.from_status, row.to_status) == ("shadow", "paper")
    assert row.report["passed"] is True


def test_promote_refused_when_gate_fails_leaves_status_shadow_and_no_audit_row(
    migrated: DatabaseSettings, engine: Engine, tmp_path: Path
) -> None:
    with _app(migrated, tmp_path, None) as client:
        model = _shadow_model(client, engine)
    with _app(migrated, tmp_path, FakeSignal(_summary_for(model, days_observed=1))) as client:
        response = client.post(f"/api/v1/models/{model['id']}/promote")

        assert response.status_code == 409
        failing = [c["name"] for c in response.json()["detail"]["checks"] if not c["passed"]]
        assert failing == ["enough_days"]
        assert _status(client, model) == "shadow"
    assert _audit_count(engine) == 0


@pytest.mark.parametrize("status", ["candidate", "paper", "retired"])
def test_promote_refused_when_status_not_shadow(
    migrated: DatabaseSettings, engine: Engine, tmp_path: Path, status: str
) -> None:
    with _app(migrated, tmp_path, None) as client:
        model = _shadow_model(client, engine, status=status)
    with _app(migrated, tmp_path, FakeSignal(_summary_for(model))) as client:
        assert client.post(f"/api/v1/models/{model['id']}/promote").status_code == 409
        assert client.get(f"/api/v1/models/{model['id']}/gate").status_code == 409
        assert _status(client, model) == status
    assert _audit_count(engine) == 0


@pytest.mark.parametrize("signal", [FakeSignal(status=503), FakeSignal(status=404), None])
def test_promote_503_when_signal_unavailable_status_unchanged(
    migrated: DatabaseSettings, engine: Engine, tmp_path: Path, signal: FakeSignal | None
) -> None:
    with _app(migrated, tmp_path, None) as client:
        model = _shadow_model(client, engine)
    with _app(migrated, tmp_path, signal) as client:
        assert client.post(f"/api/v1/models/{model['id']}/promote").status_code == 503
        assert client.get(f"/api/v1/models/{model['id']}/gate").status_code == 503
        assert _status(client, model) == "shadow"
    assert _audit_count(engine) == 0


def test_promote_refused_when_summary_version_differs(
    migrated: DatabaseSettings, engine: Engine, tmp_path: Path
) -> None:
    with _app(migrated, tmp_path, None) as client:
        model = _shadow_model(client, engine)
    stale = _summary_for(
        model, model={"name": model["name"], "version": model["version"] + 1, "loaded": True, "reason": None}
    )
    with _app(migrated, tmp_path, FakeSignal(stale)) as client:
        response = client.post(f"/api/v1/models/{model['id']}/promote")

        assert response.status_code == 409
        failing = [c["name"] for c in response.json()["detail"]["checks"] if not c["passed"]]
        assert failing == ["version_matches"]
        assert _status(client, model) == "shadow"


def test_unknown_model_404(migrated: DatabaseSettings, tmp_path: Path) -> None:
    with _app(migrated, tmp_path, FakeSignal(make_summary())) as client:
        assert client.get(f"/api/v1/models/{uuid.uuid4()}/gate").status_code == 404
        assert client.post(f"/api/v1/models/{uuid.uuid4()}/promote").status_code == 404


def test_concurrent_promote_only_one_wins(migrated: DatabaseSettings, engine: Engine, tmp_path: Path) -> None:
    with _app(migrated, tmp_path, None) as client:
        model = _shadow_model(client, engine)
    registry = ModelRegistry(engine, tmp_path)
    report = GateReport(passed=True, checks=[])
    outcomes: list[str] = []
    barrier = threading.Barrier(2)

    def attempt() -> None:
        barrier.wait()
        try:
            registry.promote_to_paper(uuid.UUID(model["id"]), report)
            outcomes.append("ok")
        except InvalidTransition:
            outcomes.append("refused")

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(outcomes) == ["ok", "refused"]
    assert _audit_count(engine) == 1
    assert registry.get_model(uuid.UUID(model["id"])).status == STATUS_PAPER  # type: ignore[union-attr]


def test_promote_to_paper_unknown_model_raises_lookup_error(engine: Engine, tmp_path: Path) -> None:
    with pytest.raises(LookupError):
        ModelRegistry(engine, tmp_path).promote_to_paper(uuid.uuid4(), GateReport(passed=True, checks=[]))


def test_empty_signal_base_url_means_not_configured(migrated: DatabaseSettings, engine: Engine, tmp_path: Path) -> None:
    research = ResearchSettings(core_base_url="http://core", artifacts_dir=tmp_path, signal_base_url="")
    with TestClient(create_app(migrated, research, _core())) as client:
        model = _shadow_model(client, engine)

        response = client.get(f"/api/v1/models/{model['id']}/gate")

        assert response.status_code == 503
        assert "not configured" in response.json()["detail"]
