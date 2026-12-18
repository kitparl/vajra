import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
import skops.io as sio
from vajra_strategies.features import FEATURE_NAMES

from signal_service.drift import BINS

MANIFEST_FILE = "manifest.json"
MODEL_FILE = "model.skops"

# Mirrors research_service.model_export.TRUSTED_TYPES (skops 0.13.0, scikit-learn 1.9.1). Nothing else may load.
TRUSTED_TYPES: list[str] = [
    "sklearn._loss.link.Interval",
    "sklearn._loss.link.LogitLink",
    "sklearn._loss.loss.HalfBinomialLoss",
    "sklearn.ensemble._hist_gradient_boosting.binning._BinMapper",
    "sklearn.ensemble._hist_gradient_boosting.predictor.TreePredictor",
]


class BundleRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ShadowModel:
    name: str
    version: int
    threshold: float
    features: tuple[str, ...]
    fee_rate: Decimal
    slippage_bps: Decimal
    contract_value: Decimal
    _model: Any
    drift_reference: dict[str, Any] | None = None

    def probability(self, features: dict[str, float]) -> float:
        row = np.array([[features[name] for name in self.features]], dtype=float)
        return float(self._model.predict_proba(row)[0][1])


def _read_manifest(directory: Path, paper_pin: str | None) -> dict[str, Any]:
    try:
        raw = (directory / MANIFEST_FILE).read_bytes()
        if paper_pin is not None and hashlib.sha256(raw).hexdigest() != paper_pin:
            raise BundleRejected("paper manifest sha256 mismatch")
        manifest = json.loads(raw)
    except (OSError, ValueError) as exc:
        raise BundleRejected(f"manifest missing or unreadable: {exc}") from exc
    if not isinstance(manifest, dict):
        raise BundleRejected("manifest is not a JSON object")
    if paper_pin is not None:
        _check_paper_manifest(manifest)
    return manifest


def _check_paper_manifest(manifest: dict[str, Any]) -> None:
    if manifest.get("status") != "paper" or manifest.get("name") != "sma_regime_filter":
        raise BundleRejected("expected a promoted sma_regime_filter")
    try:
        UUID(str(manifest.get("model_id")))
    except ValueError as exc:
        raise BundleRejected("invalid registry model_id") from exc
    version = manifest.get("version")
    if type(version) is not int or version < 1:
        raise BundleRejected("invalid model version")
    threshold = manifest.get("threshold")
    if type(threshold) not in (int, float) or not 0 <= threshold <= 1:
        raise BundleRejected("invalid model threshold")


def _verified_model_bytes(directory: Path, manifest: dict[str, Any]) -> bytes:
    if manifest.get("model_file") != MODEL_FILE:
        raise BundleRejected(f"model_file must be {MODEL_FILE}, got {manifest.get('model_file')!r}")
    try:
        payload = (directory / MODEL_FILE).read_bytes()
    except OSError as exc:
        raise BundleRejected(f"model file unreadable: {exc}") from exc
    if hashlib.sha256(payload).hexdigest() != manifest.get("model_sha256"):
        raise BundleRejected("model sha256 does not match manifest")
    return payload


def _check_settings(manifest: dict[str, Any], fast: int, slow: int, symbol: str) -> None:
    for key, expected in (("fast", fast), ("slow", slow), ("symbol", symbol)):
        if manifest.get(key) != expected:
            raise BundleRejected(f"{key} mismatch: bundle {manifest.get(key)!r}, running {expected!r}")
    if manifest.get("features") != list(FEATURE_NAMES):
        raise BundleRejected("features do not match FEATURE_NAMES")


def _floats(value: Any, count: int) -> bool:
    return (
        isinstance(value, list)
        and len(value) == count
        and all(isinstance(v, int | float) and not isinstance(v, bool) for v in value)
    )


def _drift_reference(manifest: dict[str, Any]) -> dict[str, Any] | None:
    """Optional (models exported before drift monitoring have none); when present it must cover every feature."""
    reference = manifest.get("drift_reference")
    if reference is None:
        return None
    valid = (
        isinstance(reference, dict)
        and set(reference) == set(FEATURE_NAMES)
        and all(
            isinstance(bins, dict) and _floats(bins.get("edges"), BINS - 1) and _floats(bins.get("expected"), BINS)
            for bins in reference.values()
        )
    )
    if not valid:
        raise BundleRejected("drift_reference malformed")
    return reference


def load_bundle(directory: Path, fast: int, slow: int, symbol: str, *, paper_pin: str | None = None) -> ShadowModel:
    manifest = _read_manifest(directory, paper_pin)
    payload = _verified_model_bytes(directory, manifest)
    _check_settings(manifest, fast, slow, symbol)
    drift_reference = _drift_reference(manifest)
    try:
        model = sio.loads(payload, trusted=TRUSTED_TYPES)
        return ShadowModel(
            name=str(manifest["name"]),
            version=int(manifest["version"]),
            threshold=float(manifest["threshold"]),
            features=tuple(manifest["features"]),
            fee_rate=Decimal(manifest["fee_rate"]),
            slippage_bps=Decimal(manifest["slippage_bps"]),
            contract_value=Decimal(manifest["contract_value"]),
            _model=model,
            drift_reference=drift_reference,
        )
    except Exception as exc:
        raise BundleRejected(f"model failed to load: {exc}") from exc
