import hashlib
import json
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
import skops.io as sio
from signal_service import shadow_model
from signal_service.shadow_model import BundleRejected, ShadowModel, load_bundle
from sklearn.ensemble import HistGradientBoostingClassifier
from vajra_strategies.features import FEATURE_NAMES

FAST, SLOW, SYMBOL = 20, 60, "BTCUSD"


def _build_bundle(directory: Path, *, features: list[str] | None = None, slow: int = SLOW):
    rng = np.random.default_rng(7)
    x = rng.normal(size=(200, len(FEATURE_NAMES)))
    y = (x[:, 0] + rng.normal(scale=0.5, size=200) > 0).astype(int)
    model = HistGradientBoostingClassifier(max_iter=5, random_state=0).fit(x, y)
    directory.mkdir(parents=True, exist_ok=True)
    payload = sio.dumps(model)
    (directory / "model.skops").write_bytes(payload)
    manifest = {
        "name": "tiny",
        "version": 3,
        "model_file": "model.skops",
        "model_sha256": hashlib.sha256(payload).hexdigest(),
        "features": features if features is not None else list(FEATURE_NAMES),
        "threshold": 0.55,
        "fast": FAST,
        "slow": slow,
        "symbol": SYMBOL,
        "slippage_bps": "2",
        "fee_rate": "0.0005",
        "contract_value": "0.001",
        "train_start": "2026-01-01T00:00:00+00:00",
        "train_end": "2026-06-01T00:00:00+00:00",
        "exported_at": "2026-06-02T00:00:00+00:00",
        "source_artifact_sha256": "0" * 64,
    }
    (directory / "manifest.json").write_text(json.dumps(manifest))
    return model, x


def test_load_bundle_ok(tmp_path: Path) -> None:
    model, x = _build_bundle(tmp_path)
    shadow = load_bundle(tmp_path, FAST, SLOW, SYMBOL)
    assert isinstance(shadow, ShadowModel)
    assert (shadow.name, shadow.version, shadow.threshold) == ("tiny", 3, 0.55)
    assert shadow.features == tuple(FEATURE_NAMES)
    assert shadow.fee_rate == Decimal("0.0005")
    assert shadow.slippage_bps == Decimal("2")
    assert shadow.contract_value == Decimal("0.001")
    row = dict(zip(FEATURE_NAMES, x[0], strict=True))
    assert shadow.probability(row) == pytest.approx(model.predict_proba(x[:1])[0][1])


def test_bundle_rejected_hash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _build_bundle(tmp_path)
    path = tmp_path / "model.skops"
    data = bytearray(path.read_bytes())
    data[-1] ^= 0xFF
    path.write_bytes(bytes(data))

    def _fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("must not deserialise")

    monkeypatch.setattr(shadow_model.sio, "loads", _fail)
    with pytest.raises(BundleRejected, match="sha256"):
        load_bundle(tmp_path, FAST, SLOW, SYMBOL)


def test_bundle_rejected_settings_mismatch(tmp_path: Path) -> None:
    _build_bundle(tmp_path, slow=50)
    with pytest.raises(BundleRejected, match="slow"):
        load_bundle(tmp_path, FAST, SLOW, SYMBOL)


def test_bundle_rejected_features_mismatch(tmp_path: Path) -> None:
    _build_bundle(tmp_path, features=list(reversed(FEATURE_NAMES)))
    with pytest.raises(BundleRejected, match="features"):
        load_bundle(tmp_path, FAST, SLOW, SYMBOL)


def test_bundle_rejected_missing_manifest(tmp_path: Path) -> None:
    with pytest.raises(BundleRejected, match="manifest"):
        load_bundle(tmp_path, FAST, SLOW, SYMBOL)


def test_bundle_rejected_non_skops_file(tmp_path: Path) -> None:
    _build_bundle(tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    manifest["model_file"] = "model.pkl"
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(BundleRejected, match="model_file"):
        load_bundle(tmp_path, FAST, SLOW, SYMBOL)
