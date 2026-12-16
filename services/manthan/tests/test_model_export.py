# ruff: noqa: F811  (fixtures imported from test_experiment_api are redefined by name as test arguments)
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import skops.io as sio
from fastapi.testclient import TestClient
from research_service.model_export import TRUSTED_TYPES
from research_service.model_registry import load_artifact
from sqlalchemy import text

# fixtures (client, migrated, small_windows) and helpers come from the experiment api tests
from test_experiment_api import _body, client, migrated, small_windows  # noqa: F401
from vajra_common.db import create_engine_from
from vajra_common.settings import DatabaseSettings

MANIFEST_KEYS = {
    "name",
    "version",
    "model_file",
    "model_sha256",
    "features",
    "threshold",
    "fast",
    "slow",
    "symbol",
    "slippage_bps",
    "fee_rate",
    "contract_value",
    "train_start",
    "train_end",
    "exported_at",
    "source_artifact_sha256",
    "drift_reference",
}


def _register(client: TestClient) -> dict[str, Any]:
    body = client.post("/api/v1/experiments/regime-filter", json=_body()).json()
    assert body["model_version"] is not None
    return body["model_version"]


def test_export_writes_bundle_and_sets_shadow(client: TestClient, tmp_path: Path) -> None:
    model = _register(client)

    response = client.post(f"/api/v1/models/{model['id']}/export")

    assert response.status_code == 200
    body = response.json()
    bundle = tmp_path.resolve() / "export" / f"sma_regime_filter-v{model['version']}"
    assert body["bundle_path"] == str(bundle)
    assert body["model_version"]["status"] == "shadow"
    manifest = json.loads((bundle / "manifest.json").read_text())
    assert manifest == body["manifest"]
    assert set(manifest) == MANIFEST_KEYS
    assert manifest["model_file"] == "model.skops"
    assert manifest["model_sha256"] == hashlib.sha256((bundle / "model.skops").read_bytes()).hexdigest()
    assert manifest["source_artifact_sha256"] == model["artifact_sha256"]
    assert manifest["features"] == model["features"]
    assert manifest["threshold"] == model["threshold"]
    assert (manifest["fast"], manifest["slow"], manifest["symbol"]) == (2, 3, "BTCUSD")
    assert manifest["slippage_bps"] == "0"
    assert manifest["fee_rate"] == "0"
    assert manifest["contract_value"] == "1"
    assert manifest["train_start"] == model["train_start"]
    assert manifest["train_end"] == model["train_end"]
    assert abs(datetime.fromisoformat(manifest["exported_at"]) - datetime.now(UTC)) < timedelta(minutes=1)
    assert client.get(f"/api/v1/models/{model['id']}").json()["status"] == "shadow"
    assert not list(bundle.glob("*.tmp"))


def test_export_round_trip_predicts_same(client: TestClient, tmp_path: Path, migrated: DatabaseSettings) -> None:  # noqa: F811
    model = _register(client)
    bundle = Path(client.post(f"/api/v1/models/{model['id']}/export").json()["bundle_path"])

    exported = sio.load(bundle / "model.skops", trusted=TRUSTED_TYPES)

    from research_service.model_registry import ModelRegistry

    original = load_artifact(ModelRegistry(create_engine_from(migrated), tmp_path).get_model(model["id"]))  # type: ignore[arg-type]
    rows = np.random.default_rng(0).normal(size=(50, len(model["features"])))
    assert np.array_equal(exported.predict_proba(rows), original.predict_proba(rows))


def test_export_again_is_idempotent(client: TestClient) -> None:
    model = _register(client)
    first = client.post(f"/api/v1/models/{model['id']}/export").json()
    second = client.post(f"/api/v1/models/{model['id']}/export")

    assert second.status_code == 200
    assert second.json()["bundle_path"] == first["bundle_path"]
    assert second.json()["model_version"]["status"] == "shadow"
    assert sorted(p.name for p in Path(first["bundle_path"]).iterdir()) == ["manifest.json", "model.skops"]


def test_export_retired_is_409(client: TestClient, migrated: DatabaseSettings) -> None:
    model = _register(client)
    with create_engine_from(migrated).begin() as conn:
        conn.execute(text("update research.model_version set status = 'retired' where id = :i"), {"i": model["id"]})

    response = client.post(f"/api/v1/models/{model['id']}/export")

    assert response.status_code == 409


def test_export_unknown_is_404(client: TestClient) -> None:
    assert client.post("/api/v1/models/00000000-0000-0000-0000-000000000000/export").status_code == 404


def test_export_finds_artifact_by_name_when_stored_path_is_gone(
    client: TestClient, migrated: DatabaseSettings, tmp_path: Path
) -> None:
    model = _register(client)
    with create_engine_from(migrated).begin() as conn:
        conn.execute(
            text("update research.model_version set artifact_path = :p where id = :i"),
            {"p": f"/artifacts/{Path(model['artifact_path']).name}", "i": model["id"]},
        )

    assert client.post(f"/api/v1/models/{model['id']}/export").status_code == 200


def test_export_manifest_carries_drift_reference_for_every_feature(client: TestClient) -> None:
    model = _register(client)

    manifest = client.post(f"/api/v1/models/{model['id']}/export").json()["manifest"]

    assert set(manifest["drift_reference"]) == set(model["features"])  # jsonb does not keep key order
    assert all(len(f["edges"]) == 9 and len(f["expected"]) == 10 for f in manifest["drift_reference"].values())


def test_export_of_model_without_reference_writes_null(client: TestClient, migrated: DatabaseSettings) -> None:  # noqa: F811
    model = _register(client)
    with create_engine_from(migrated).begin() as conn:  # a model registered before drift references existed
        conn.execute(
            text("update research.model_version set params = params - 'drift_reference' where id = :i"),
            {"i": model["id"]},
        )

    manifest = client.post(f"/api/v1/models/{model['id']}/export").json()["manifest"]

    assert manifest["drift_reference"] is None


def test_paper_export_requires_promotion_and_pins_exact_bytes(client: TestClient, migrated: DatabaseSettings) -> None:
    model = _register(client)
    url = f"/api/v1/models/{model['id']}"
    assert client.post(f"{url}/export-paper").status_code == 409
    shadow = Path(client.post(f"{url}/export").json()["bundle_path"])
    assert client.post(f"{url}/export-paper").status_code == 409
    with create_engine_from(migrated).begin() as conn:
        conn.execute(text("update research.model_version set status = 'paper' where id = :i"), {"i": model["id"]})
    for _ in range(2):
        body = client.post(f"{url}/export-paper").json()
        bundle = Path(body["bundle_path"])
        assert bundle != shadow
        raw = (bundle / "manifest.json").read_bytes()
        assert body["manifest_sha256"] == hashlib.sha256(raw).hexdigest()
        assert json.loads(raw) == body["manifest"]
        assert body["manifest"]["model_id"] == model["id"]
        assert body["manifest"]["status"] == "paper"
        assert body["manifest"]["model_sha256"] == hashlib.sha256((bundle / "model.skops").read_bytes()).hexdigest()
    assert client.post(f"{url}/export").status_code == 409
    assert client.get(url).json()["status"] == "paper"
    Path(model["artifact_path"]).write_bytes(b"bad artifact")
    assert client.post(f"{url}/export-paper").status_code == 409
    assert client.post("/api/v1/models/00000000-0000-0000-0000-000000000000/export-paper").status_code == 404


def test_shadow_export_cannot_undo_concurrent_promotion(
    client: TestClient, migrated: DatabaseSettings, monkeypatch: Any
) -> None:
    from research_service import experiment_api

    model = _register(client)
    url = f"/api/v1/models/{model['id']}"
    assert client.post(f"{url}/export").status_code == 200
    original = experiment_api.export_bundle

    def promote_during_export(*args: Any) -> Path:
        with create_engine_from(migrated).begin() as conn:
            conn.execute(text("update research.model_version set status = 'paper' where id = :i"), {"i": model["id"]})
        return original(*args)

    monkeypatch.setattr(experiment_api, "export_bundle", promote_during_export)
    assert client.post(f"{url}/export").status_code == 409
    assert client.get(url).json()["status"] == "paper"


def test_concurrent_paper_exports_return_consistent_bundles(
    client: TestClient, migrated: DatabaseSettings, monkeypatch: Any
) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from research_service import model_export

    model = _register(client)
    with create_engine_from(migrated).begin() as conn:
        conn.execute(text("update research.model_version set status = 'paper' where id = :i"), {"i": model["id"]})
    first = threading.Event()
    overlap = threading.Event()
    write = model_export._write_atomic

    def slow_write(path: Path, data: bytes) -> None:
        if path.name == "model.skops":
            if first.is_set():
                overlap.set()
            else:
                first.set()
                assert not overlap.wait(timeout=1), "second writer entered while first bundle was incomplete"
        write(path, data)

    monkeypatch.setattr(model_export, "_write_atomic", slow_write)
    url = f"/api/v1/models/{model['id']}/export-paper"
    with ThreadPoolExecutor(max_workers=2) as executor:
        a = executor.submit(client.post, url)
        assert first.wait(timeout=10)
        b = executor.submit(client.post, url)
        for request in (a, b):
            response = request.result()
            assert response.status_code == 200
            result = response.json()
            raw = json.dumps(result["manifest"], indent=2).encode()
            assert result["manifest_sha256"] == hashlib.sha256(raw).hexdigest()
