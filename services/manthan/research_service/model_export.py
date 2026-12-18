"""Export a registry model as a self-describing bundle for shadow or paper deployment.

Bundle: `<artifacts_dir>/export/<name>-v<version>/{model.skops, manifest.json}`. The model is written in skops
format, which refuses unknown types on load, so signal-service never unpickles arbitrary code.
"""

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import skops.io as sio

from research_service.model_registry import STATUS_PAPER, ArtifactIntegrityError, ModelVersion, load_artifact

MODEL_FILE = "model.skops"
MANIFEST_FILE = "manifest.json"
# skops.io.get_untrusted_types for a fitted HistGradientBoostingClassifier (skops 0.13.0, scikit-learn 1.9.1);
# signal-service mirrors this list when loading.
TRUSTED_TYPES: list[str] = [
    "sklearn._loss.link.Interval",
    "sklearn._loss.link.LogitLink",
    "sklearn._loss.loss.HalfBinomialLoss",
    "sklearn.ensemble._hist_gradient_boosting.binning._BinMapper",
    "sklearn.ensemble._hist_gradient_boosting.predictor.TreePredictor",
]


def _write_atomic(path: Path, data: bytes) -> None:
    temp = path.with_name(path.name + ".tmp")
    try:
        temp.write_bytes(data)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _resolved(model: ModelVersion, artifacts_dir: Path) -> ModelVersion:
    """The stored path is a container path (/artifacts/...); on the laptop find the file by name in artifacts_dir."""
    stored = Path(model.artifact_path)
    if stored.exists():
        return model
    local = artifacts_dir / stored.name
    if not local.exists():
        raise ArtifactIntegrityError(f"artifact not found: {stored}")
    return ModelVersion(**{**model.__dict__, "artifact_path": str(local)})


def export_bundle(model: ModelVersion, artifacts_dir: Path) -> Path:
    """Write (or rewrite) the bundle for `model` and return its folder. The source artifact's sha256 is checked."""
    estimator = load_artifact(_resolved(model, artifacts_dir))
    payload = sio.dumps(estimator)
    unexpected = set(sio.get_untrusted_types(data=payload)) - set(TRUSTED_TYPES)
    if unexpected:
        raise ValueError(f"model contains types outside the trusted list: {sorted(unexpected)}")
    params: dict[str, Any] = model.params
    manifest = {
        "name": model.name,
        "version": model.version,
        "model_file": MODEL_FILE,
        "model_sha256": hashlib.sha256(payload).hexdigest(),
        "features": model.features,
        "threshold": model.threshold,
        "fast": params["fast"],
        "slow": params["slow"],
        "symbol": params["symbol"],
        "slippage_bps": params["slippage_bps"],
        "fee_rate": params["fee_rate"],
        "contract_value": params["contract_value"],
        "train_start": model.train_start.astimezone(UTC).isoformat(),
        "train_end": model.train_end.astimezone(UTC).isoformat(),
        "exported_at": datetime.now(UTC).isoformat(),
        "source_artifact_sha256": model.artifact_sha256,
        "drift_reference": params.get("drift_reference"),
    }
    paper = model.status == STATUS_PAPER
    if paper:
        manifest.update(status=STATUS_PAPER, model_id=str(model.id))
    bundle = artifacts_dir / ("export-paper" if paper else "export") / f"{model.name}-v{model.version}"
    bundle.mkdir(parents=True, exist_ok=True)
    _write_atomic(bundle / MODEL_FILE, payload)
    _write_atomic(bundle / MANIFEST_FILE, json.dumps(manifest, indent=2).encode())
    return bundle
