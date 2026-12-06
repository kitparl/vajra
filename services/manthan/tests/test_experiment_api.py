import hashlib
import io
import subprocess
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx2
import joblib
import pytest
import research_service.experiment_api as experiment_api
import research_service.model_registry as model_registry
from fastapi.testclient import TestClient
from research_service.main import create_app
from research_service.model_registry import ArtifactIntegrityError, ModelVersion, code_hash, load_artifact
from research_service.regime_filter import ExperimentResult, RegimeFilterParams, run_experiment
from research_service.settings import ResearchSettings
from sqlalchemy import text
from vajra_common.core_client import CoreClient
from vajra_common.db import create_engine_from
from vajra_common.migrations import run_migrations
from vajra_common.settings import DatabaseSettings
from vajra_strategies.features import FEATURE_NAMES

SERVICE_ROOT = Path(__file__).resolve().parents[1]
START = datetime(2026, 1, 1, tzinfo=UTC)
MIN = timedelta(minutes=1)
INSTRUMENT = {"symbol": "BTCUSD", "contractValue": "1", "tickSize": "0.5", "takerFee": "0"}
# 10-minute blocks (see test_regime_filter): hours 0-11 win, hours 12-23 lose, fast=2 slow=3, fee 0
WIN = (0, 0, 0, 0, 1, 4, 4, 3, 3, 3)
LOSE = (0, 0, 0, 0, 1, -2, -2, -2, -2, -2)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _rows(minutes: int) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    base = Decimal(1000)
    prev = base
    for start in range(0, minutes, 10):
        offsets = WIN if (START + start * MIN).hour < 12 else LOSE
        for k, offset in enumerate(offsets):
            close = base + offset
            if start + k < minutes:
                rows.append(
                    {
                        "openTime": _iso(START + (start + k) * MIN),
                        "open": str(prev),
                        "high": str(max(prev, close)),
                        "low": str(min(prev, close)),
                        "close": str(close),
                        "volume": "1",
                    }
                )
            prev = close
        base += offsets[-1]
    return rows


def _core(minutes: int = 3 * 1440, status: int = 200) -> CoreClient:
    rows = _rows(minutes)

    def handler(request: httpx2.Request) -> httpx2.Response:
        if status >= 400:
            return httpx2.Response(status)
        if request.url.path == "/api/v1/instruments":
            return httpx2.Response(200, json=[INSTRUMENT])
        lo, hi = request.url.params["from"], request.url.params["to"]
        return httpx2.Response(200, json=[r for r in rows if lo <= r["openTime"] < hi])

    return CoreClient("http://core", transport=httpx2.MockTransport(handler))


@pytest.fixture(scope="module")
def migrated(settings: DatabaseSettings) -> DatabaseSettings:
    run_migrations(SERVICE_ROOT / "alembic.ini", settings)
    return settings


@pytest.fixture(autouse=True)
def small_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real run_experiment, but 1-day train/test windows so three synthetic days are enough."""

    def run(candles: Any, params: RegimeFilterParams, start: datetime, end: datetime) -> Any:
        return run_experiment(candles, replace(params, train_days=1, test_days=1), start, end)

    monkeypatch.setattr(experiment_api, "run_experiment", run)


def _client(settings: DatabaseSettings, core: CoreClient, artifacts: Path) -> TestClient:
    research = ResearchSettings(core_base_url="http://core", artifacts_dir=artifacts)
    return TestClient(create_app(settings, research, core))


@pytest.fixture
def client(migrated: DatabaseSettings, tmp_path: Path) -> Iterator[TestClient]:
    with _client(migrated, _core(), tmp_path) as c:
        yield c


def _body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "symbol": "BTCUSD",
        "start": _iso(START),
        "end": _iso(START + timedelta(days=3)),
        "fast": 2,
        "slow": 3,
        "slippage_bps": "0",
    }
    return body | overrides


def _model(path: Path, sha: str) -> ModelVersion:
    return ModelVersion(
        id=uuid.uuid4(),
        name="x",
        version=1,
        experiment_id=uuid.uuid4(),
        created_at=START,
        train_start=START,
        train_end=START,
        features=[],
        params={},
        threshold=0.5,
        artifact_path=str(path),
        artifact_sha256=sha,
        status="candidate",
    )


def test_experiment_recorded_and_candidate_registered(
    client: TestClient, migrated: DatabaseSettings, tmp_path: Path
) -> None:
    response = client.post("/api/v1/experiments/regime-filter", json=_body())

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "ok"
    assert body["reason"] is None
    assert body["error"] is None
    assert body["symbol"] == "BTCUSD"
    assert body["params"]["fee_rate"] == "0"  # resolved from the instrument taker fee
    assert body["params"]["contract_value"] == "1"
    assert "baseline" in body["metrics"]
    assert set(body["code_hash"]) == {"git", "dirty", "strategies", "research"}
    model = body["model_version"]
    assert model["name"] == "sma_regime_filter"
    assert model["status"] == "candidate"
    assert model["experiment_id"] == body["id"]
    assert model["features"] == list(FEATURE_NAMES)
    assert model["threshold"] == 0.5
    assert datetime.fromisoformat(model["train_end"]) - datetime.fromisoformat(model["train_start"]) == timedelta(
        days=1
    )
    artifact = Path(model["artifact_path"])
    assert artifact == tmp_path.resolve() / f"sma_regime_filter-v{model['version']}.joblib"
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == model["artifact_sha256"]

    assert client.get(f"/api/v1/experiments/{body['id']}").json() == body
    assert client.get(f"/api/v1/models/{model['id']}").json() == model
    assert model in client.get("/api/v1/models").json()
    assert [e["id"] for e in client.get("/api/v1/experiments?limit=1").json()] == [body["id"]]
    with create_engine_from(migrated).connect() as conn:
        count = conn.execute(text("select count(*) from research.experiment where id = :i"), {"i": body["id"]})
        assert count.scalar() == 1


def test_failed_experiment_recorded_too(
    client: TestClient, migrated: DatabaseSettings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def boom(*_: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(experiment_api, "run_experiment", boom)

    response = client.post("/api/v1/experiments/regime-filter", json=_body())

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "failed"
    assert "boom" in body["error"]
    assert body["model_version"] is None
    assert list(tmp_path.iterdir()) == []
    with create_engine_from(migrated).connect() as conn:
        row = conn.execute(text("select status, error from research.experiment where id = :i"), {"i": body["id"]}).one()
    assert row.status == "failed"
    assert "boom" in row.error


def test_insufficient_data_recorded_no_model(client: TestClient, tmp_path: Path) -> None:
    response = client.post("/api/v1/experiments/regime-filter", json=_body(end=_iso(START + timedelta(minutes=30))))

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "failed"
    assert body["reason"] == "insufficient_data"
    assert body["model_version"] is None
    assert list(tmp_path.iterdir()) == []


def test_version_increments_per_name(client: TestClient, tmp_path: Path) -> None:
    first = client.post("/api/v1/experiments/regime-filter", json=_body()).json()["model_version"]
    second = client.post("/api/v1/experiments/regime-filter", json=_body()).json()["model_version"]

    assert second["version"] == first["version"] + 1
    assert second["artifact_path"] != first["artifact_path"]
    assert {p.name for p in tmp_path.iterdir()} == {
        Path(first["artifact_path"]).name,
        Path(second["artifact_path"]).name,
    }
    newest_first = [m["id"] for m in client.get("/api/v1/models").json()]
    assert newest_first.index(second["id"]) < newest_first.index(first["id"])


def test_artifact_round_trip_with_hash(client: TestClient) -> None:
    data = client.post("/api/v1/experiments/regime-filter", json=_body()).json()["model_version"]
    stored = client.get(f"/api/v1/models/{data['id']}").json()

    model = load_artifact(_model(Path(stored["artifact_path"]), stored["artifact_sha256"]))

    assert model.predict_proba([[0.0] * len(FEATURE_NAMES)]).shape == (1, 2)


def test_artifact_hash_mismatch_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "m.joblib"
    joblib.dump({"a": 1}, path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    path.write_bytes(path.read_bytes() + b"x")

    def never(*_: Any, **__: Any) -> Any:
        raise AssertionError("unpickled an artifact whose hash does not match")

    monkeypatch.setattr(model_registry.joblib, "load", never)

    with pytest.raises(ArtifactIntegrityError):
        load_artifact(_model(path, sha))
    with pytest.raises(ArtifactIntegrityError):
        load_artifact(_model(tmp_path / "missing.joblib", sha))


@pytest.mark.parametrize(
    "override",
    [
        {"end": _iso(START)},
        {"start": _iso(START + timedelta(days=4))},
        {"end": _iso(START + timedelta(days=181))},
        {"start": "2026-01-01T00:00:00"},
        {"fast": 5, "slow": 3},
        {"threshold": 1.5},
        {"slippage_bps": "-1"},
        {"fee_rate": "-0.1"},
        {"symbol": "NOPE"},
    ],
)
def test_validation_errors_are_422(client: TestClient, override: dict[str, Any]) -> None:
    assert client.post("/api/v1/experiments/regime-filter", json=_body(**override)).status_code == 422


def test_core_down_is_503(migrated: DatabaseSettings, tmp_path: Path) -> None:
    with _client(migrated, _core(status=503), tmp_path) as c:
        response = c.post("/api/v1/experiments/regime-filter", json=_body())

    assert response.status_code == 503


def test_unknown_experiment_and_model_404(client: TestClient) -> None:
    assert client.get(f"/api/v1/experiments/{uuid.uuid4()}").status_code == 404
    assert client.get(f"/api/v1/models/{uuid.uuid4()}").status_code == 404
    assert client.get("/api/v1/experiments?limit=0").status_code == 422
    assert client.get("/api/v1/experiments?limit=101").status_code == 422


def test_code_hash_unknown_without_git(monkeypatch: pytest.MonkeyPatch) -> None:
    def no_git(*_: Any, **__: Any) -> Any:
        raise FileNotFoundError("git")

    monkeypatch.setattr(model_registry.subprocess, "run", no_git)

    result = code_hash()

    assert result["git"] == "unknown"
    assert result["dirty"] is None
    assert len(result["strategies"]) == 64
    assert len(result["research"]) == 64  # the only code fingerprint inside the container


def test_code_hash_git_timeout_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(*_: Any, **__: Any) -> Any:
        raise subprocess.TimeoutExpired("git", 1)

    monkeypatch.setattr(model_registry.subprocess, "run", slow)

    assert code_hash()["git"] == "unknown"


def _write_partial_then_fail(model: Any, path: Path) -> None:
    Path(path).write_bytes(b"partial")
    raise OSError("disk full")


@pytest.mark.parametrize("failure", ["dump", "after_dump"])
def test_model_insert_failure_records_failed_experiment_and_removes_file(
    client: TestClient,
    migrated: DatabaseSettings,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    failure: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    if failure == "dump":
        monkeypatch.setattr(model_registry.joblib, "dump", _write_partial_then_fail)
    else:

        def broken_hash(_: Path) -> str:
            raise RuntimeError("hash failed")

        monkeypatch.setattr(model_registry, "_sha256_file", broken_hash)

    response = client.post("/api/v1/experiments/regime-filter", json=_body())

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "failed"
    assert body["error"] == f"model_registration_failed: {'OSError' if failure == 'dump' else 'RuntimeError'}"
    assert body["model_version"] is None
    assert "baseline" in body["metrics"]
    assert list(tmp_path.iterdir()) == []
    with create_engine_from(migrated).connect() as conn:
        row = conn.execute(text("select status from research.experiment where id = :i"), {"i": body["id"]}).one()
        models = conn.execute(
            text("select count(*) from research.model_version where experiment_id = :i"), {"i": body["id"]}
        ).scalar()
    assert row.status == "failed"
    assert models == 0
    logged = [r for r in caplog.records if r.name == "research_service.model_registry" and r.levelname == "ERROR"]
    assert len(logged) == 1
    assert body["id"] in logged[0].getMessage()
    assert logged[0].exc_info is not None  # message and traceback kept, not just the class name


def test_load_artifact_unpickles_the_hashed_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "m.joblib"
    joblib.dump({"a": 1}, path)
    seen: list[Any] = []
    real_load = joblib.load

    def spy(source: Any) -> Any:
        seen.append(source)
        return real_load(source)

    monkeypatch.setattr(model_registry.joblib, "load", spy)

    assert load_artifact(_model(path, hashlib.sha256(path.read_bytes()).hexdigest())) == {"a": 1}
    assert isinstance(seen[0], io.BytesIO)


def test_code_hash_never_raises_when_hashing_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_: Any, **__: Any) -> Any:
        raise OSError("unreadable")

    monkeypatch.setattr(model_registry.hashlib, "sha256", broken)

    result = code_hash()
    assert result["strategies"] == "unknown"
    assert result["research"] == "unknown"


def test_code_hash_changes_when_research_code_changes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    package = tmp_path / "research_service"
    package.mkdir()
    (package / "regime_filter.py").write_text("THRESHOLD = 0.5\n")
    monkeypatch.setattr(model_registry, "_RESEARCH_PACKAGE", package)
    before = code_hash()["research"]

    (package / "regime_filter.py").write_text("THRESHOLD = 0.6\n")

    assert code_hash()["research"] != before


def test_git_runs_without_stdin(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []

    def fake(*_: Any, **kwargs: Any) -> Any:
        seen.append(kwargs)
        raise FileNotFoundError("git")

    monkeypatch.setattr(model_registry.subprocess, "run", fake)

    code_hash()

    assert seen[0]["stdin"] == subprocess.DEVNULL
    assert seen[0]["timeout"] > 0


def test_candidate_build_failure_still_records_experiment(
    client: TestClient, migrated: DatabaseSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # ok result whose metrics lack final_model: building the candidate raises
    monkeypatch.setattr(experiment_api, "run_experiment", lambda *_: ExperimentResult("ok", None, {}, object()))  # type: ignore[arg-type]

    response = client.post("/api/v1/experiments/regime-filter", json=_body())

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "failed"
    assert "KeyError" in body["error"]
    assert body["model_version"] is None
